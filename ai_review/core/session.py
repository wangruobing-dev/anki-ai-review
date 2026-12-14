"""Per-review-card state and background grading coordination."""

from __future__ import annotations

from copy import deepcopy
from inspect import signature
from threading import RLock
from time import monotonic
from uuid import uuid4


def future_outcome(future):
    """Unwrap the Future passed by Anki's taskman completion callback."""
    try:
        return future.result()
    except Exception as exc:
        code = getattr(exc, "code", "provider_error")
        return None, code if isinstance(code, str) else "provider_error"


class ReviewSession:
    """Keep grading requests tied to the card and settings that created them.

    ``dispatcher`` must schedule the task off the GUI thread and invoke its
    callback on the GUI thread. Anki's task manager has that contract.
    """

    def __init__(self, config, context_extractor, grader, on_state, dispatcher):
        self._config = deepcopy(config)
        self._context_extractor = context_extractor
        try:
            signature(context_extractor).bind(None, {})
            self._extractor_accepts_mappings = True
        except (TypeError, ValueError):
            self._extractor_accepts_mappings = False
        self._grader = grader
        self._on_state = on_state
        self._dispatcher = dispatcher
        self._lock = RLock()
        self.card_id = None
        self._current_card = None
        self.context = None
        self.session_id = None
        self._request_id = None
        self._logs = []

    def _log(self, event):
        if not self._config.get("debug", False):
            return
        self._logs.append(f"{monotonic():.3f} {event}")
        del self._logs[:-200]

    def logs(self):
        with self._lock:
            return tuple(self._logs)

    def clear_logs(self):
        with self._lock:
            self._logs.clear()

    def _emit(self, state):
        try:
            self._on_state(state)
        except Exception:
            # A UI/webview teardown must not break Anki's review flow.
            pass

    def show_question(self, card):
        """Start a fresh session for the shown card; never expose its answer."""
        card_id = getattr(card, "id", None)
        try:
            context = self._extract_context(card, self._config)
        except Exception:
            context = None
        with self._lock:
            self.card_id = card_id if type(card_id) is int else None
            self._current_card = card
            self.context = context
            self.session_id = uuid4().hex
            self._request_id = None
            token = self.session_id
        supported = bool(context and getattr(context, "supported", False))
        state = {
            "status": "ready" if supported else "unsupported",
            "card_id": self.card_id,
            "session_id": token,
            "enabled": bool(self._config.get("enabled", True)),
        }
        if not supported:
            state["error"] = getattr(context, "reason", "card_context_error") if context else "card_context_error"
        self._emit(state)
        return token

    def _extract_context(self, card, config):
        if self._extractor_accepts_mappings:
            return self._context_extractor(card, config.get("field_mappings", {}))
        return self._context_extractor(card)

    def submit(self, *, card_id, session_id, answer, **untrusted_fields):
        """Queue grading only for the active card and server-held context."""
        if untrusted_fields:
            self._emit({"status": "error", "error": "invalid_request"})
            return False
        with self._lock:
            context = self.context
            if (
                type(card_id) is not int
                or card_id != self.card_id
                or not isinstance(session_id, str)
                or session_id != self.session_id
            ):
                return False
            if not self._config.get("enabled", True):
                self._emit({"status": "error", "error": "disabled"})
                return False
            if context is None or not getattr(context, "supported", False):
                self._emit({"status": "unsupported", "error": getattr(context, "reason", "unsupported_card")})
                return False
            if not isinstance(answer, str) or not answer.strip() or len(answer) > 50_000:
                self._emit({"status": "error", "error": "invalid_answer"})
                return False

            request_id = uuid4().hex
            self._request_id = request_id
            config = deepcopy(self._config)
            answer = answer.strip()
            self._log("grading_request_started")
            self._emit({"status": "loading"})

        def task():
            try:
                return self._grader(config, context, answer), None
            except Exception as exc:
                code = getattr(exc, "code", "provider_error")
                return None, code if isinstance(code, str) else "provider_error"

        def done(outcome):
            try:
                result, error = outcome
            except (TypeError, ValueError):
                result, error = None, "provider_error"
            with self._lock:
                if (
                    self.card_id != card_id
                    or self.session_id != session_id
                    or self._request_id != request_id
                ):
                    return
                self._request_id = None
            if error:
                self._log("grading_request_failed")
                self._emit({"status": "error", "error": error})
            elif isinstance(result, dict):
                self._log("grading_request_completed")
                self._emit({"status": "complete", "result": result})
            else:
                self._log("grading_request_invalid_response")
                self._emit({"status": "error", "error": "invalid_response"})

        try:
            self._dispatcher(task, done)
        except Exception as exc:
            with self._lock:
                if self.session_id == session_id and self._request_id == request_id:
                    self._request_id = None
            self._emit({"status": "error", "error": getattr(exc, "code", "provider_error")})
            return False
        return True

    def update_config(self, config):
        """Invalidate all in-flight results after a settings change."""
        with self._lock:
            self._config = deepcopy(config)
            if self._current_card is not None:
                try:
                    self.context = self._extract_context(self._current_card, self._config)
                except Exception:
                    self.context = None
            self.session_id = uuid4().hex if self.card_id is not None else None
            self._request_id = None
            token = self.session_id
            enabled = bool(self._config.get("enabled", True))
            supported = bool(self.context and getattr(self.context, "supported", False))
            card_id = self.card_id
        if token:
            state = {
                "status": "ready" if supported else "unsupported",
                "card_id": card_id,
                "session_id": token,
                "enabled": enabled,
            }
            if not supported:
                state["error"] = getattr(self.context, "reason", "card_context_error") if self.context else "card_context_error"
            self._emit(state)

    def end(self):
        """Invalidate active work when the reviewer closes."""
        with self._lock:
            self.card_id = None
            self._current_card = None
            self.context = None
            self.session_id = None
            self._request_id = None
