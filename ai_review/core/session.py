"""Per-review-card state and background grading coordination."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from inspect import signature
from threading import RLock
from time import monotonic
from uuid import uuid4

from .learning import EXPLANATION_MODES, QUESTION_MODES, learning_options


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

    def __init__(self, config, context_extractor, grader, on_state, dispatcher, learner=None):
        self._config = deepcopy(config)
        self._context_extractor = context_extractor
        try:
            signature(context_extractor).bind(None, {})
            self._extractor_accepts_mappings = True
        except (TypeError, ValueError):
            self._extractor_accepts_mappings = False
        self._grader = grader
        self._learner = learner
        self._on_state = on_state
        self._dispatcher = dispatcher
        self._lock = RLock()
        self.card_id = None
        self._current_card = None
        self.context = None
        self.session_id = None
        self._request_id = None
        self._task_handle = None
        self._logs = []
        self._reset_learning()

    def _reset_learning(self, *, keep_reveal=False):
        self._first_answer = ""
        self._first_result = None
        self._first_question = None
        self._generated_question = None
        self._generated_targets = None
        self._follow_up_count = 0
        self._follow_up_question = None
        self._follow_up_hint = ""
        self._hint_used = False
        self._extended = False
        self._history = []
        if not keep_reveal:
            self._answer_revealed = False

    def _invalidate_request(self):
        self._request_id = None
        handle, self._task_handle = self._task_handle, None
        if handle is not None and callable(getattr(handle, "cancel", None)):
            handle.cancel()

    def _schedule(self, task, done, request_id):
        handle = self._dispatcher(task, done)
        with self._lock:
            if self._request_id == request_id:
                self._task_handle = handle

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
            if self._learner is None:
                self._on_state(state)
                return
            options = learning_options(self._config)
            self._on_state({**state,
                            "learning_busy": self._request_id is not None,
                            "learning_graded": self._first_result is not None,
                            "learning_follow_up_enabled": options["follow_up_enabled"],
                            "learning_follow_ups": self._follow_up_count,
                            "learning_follow_up_max": options["max_follow_ups"],
                            "learning_awaiting": bool(self._follow_up_question),
                            "learning_has_hint": bool(self._follow_up_hint) and not self._hint_used,
                            "learning_question_mode": options["question_mode"],
                            "learning_explanation_mode": options["explanation_mode"]})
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
            self._invalidate_request()
            self._reset_learning()
            token = self.session_id
        supported = bool(context and getattr(context, "supported", False))
        state = {
            "status": "ready" if supported else "unsupported",
            "card_id": self.card_id,
            "session_id": token,
            "enabled": bool(self._config.get("enabled", True)),
        }
        if supported and getattr(context, "retelling", False):
            state["retelling"] = True
        if supported and getattr(context, "images", ()):
            state["image_count"] = len(context.images)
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
            if self._answer_revealed:
                self._emit({"status": "error", "error": "answer_revealed"})
                return False
            if not isinstance(answer, str) or not answer.strip() or len(answer) > 50_000:
                self._emit({"status": "error", "error": "invalid_answer"})
                return False

            request_id = uuid4().hex
            self._invalidate_request()
            self._request_id = request_id
            config = deepcopy(self._config)
            answer = answer.strip()
            if self._generated_question:
                context = replace(context, retelling=False, original_cloze=False, question=self._generated_question, targets=self._generated_targets or context.targets)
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
                self._request_id = self._task_handle = None
            if error:
                self._log("grading_request_failed")
                self._emit({"status": "error", "error": error})
            elif isinstance(result, dict):
                with self._lock:
                    first = self._first_result is None
                    if first:
                        self._first_answer, self._first_result = answer, deepcopy(result)
                        self._first_question = getattr(context, "question", None)
                self._log("grading_request_completed")
                # Follow-ups retain the first attempt. The panel shows this submission.
                self._emit({"status": "complete", "result": deepcopy(result)})
                if first and learning_options(config)["follow_up_auto"]:
                    self.learn(card_id=card_id, session_id=session_id, feature="follow_up")
            else:
                self._log("grading_request_invalid_response")
                self._emit({"status": "error", "error": "invalid_response"})

        try:
            self._schedule(task, done, request_id)
        except Exception as exc:
            with self._lock:
                if self.session_id == session_id and self._request_id == request_id:
                    self._invalidate_request()
            self._emit({"status": "error", "error": getattr(exc, "code", "provider_error")})
            return False
        return True

    def learning_control(self, *, card_id, session_id, action):
        """Apply a local control only to the card that originated it."""
        with self._lock:
            if type(card_id) is not int or card_id != self.card_id or session_id != self.session_id:
                return False
            if action == "cancel":
                self._invalidate_request()
                self._emit({"status": "learning_cancelled"})
            elif action == "original":
                self._invalidate_request()
                self._generated_question = None
                self._generated_targets = None
                self._follow_up_question = None
                self._follow_up_hint = ""
                self._emit({"status": "learning_original", "result": deepcopy(self._first_result)})
            elif action == "hint" and self._follow_up_question and self._follow_up_hint and not self._hint_used:
                self._hint_used = True
                self._answer_revealed = True
                self._emit({"status": "learning_hint", "hint": self._follow_up_hint})
            else:
                return False
            return True

    def learn(self, *, card_id, session_id, feature, response="", mode=""):
        """Run a learning operation without trusting card content from the webview."""
        if feature not in ("questioning", "follow_up", "explanation", "follow_up_feedback") or self._learner is None:
            return False
        if not isinstance(response, str) or len(response) > 50000 or not isinstance(mode, str):
            return False
        with self._lock:
            if (card_id != self.card_id or session_id != self.session_id or type(card_id) is not int
                    or not self._config.get("enabled", True) or not self.context
                    or not getattr(self.context, "supported", False)):
                return False
            options = learning_options(self._config)
            if self._request_id is not None:
                return False
            if feature == "follow_up" and (not options["follow_up_enabled"] or self._first_result is None
                    or self._follow_up_question or self._follow_up_count >= options["max_follow_ups"]):
                return False
            if feature == "follow_up_feedback" and (not self._follow_up_question or not response.strip()):
                return False
            request_id = uuid4().hex
            self._request_id = request_id
            context, config = self.context, deepcopy(self._config)
            if feature in ("follow_up", "follow_up_feedback") and self._first_question:
                context = replace(context, question=self._first_question)
            elif feature != "questioning" and self._generated_question:
                context = replace(context, question=self._generated_question)
            if feature == "questioning" and mode in QUESTION_MODES or feature == "explanation" and mode in EXPLANATION_MODES:
                config["_learning_mode"] = mode
            answer, first_result = self._first_answer, deepcopy(self._first_result)
            follow_up = {"question": self._follow_up_question, "response": response.strip()} if feature == "follow_up_feedback" else None
            if self._history:
                follow_up = {**(follow_up or {}), "history": deepcopy(self._history[-20:])}
            if response.strip() and feature == "explanation":
                follow_up = {**(follow_up or {}), "user_question": response.strip()[:4000]}
            if follow_up is not None and feature == "follow_up_feedback":
                if self._hint_used:
                    follow_up["hint_used"] = True
                if self._extended:
                    follow_up["extended"] = True
            rag = config.get("knowledge", {})
            flags = rag.get("features", {})
            rag_feature = "follow_up" if feature == "follow_up_feedback" else feature
            rag_status = ("searching" if rag.get("enabled") is True and rag.get("remote_context_consent") is True
                          and isinstance(flags, dict) and flags.get(rag_feature, True) else "disabled")
            self._emit({"status": "learning_loading", "feature": feature, "rag_status": rag_status})

        def task():
            try:
                if follow_up is None:
                    return self._learner(config, feature, context, answer, first_result), None
                return self._learner(config, feature, context, answer, first_result, follow_up), None
            except Exception as exc:
                return None, getattr(exc, "code", "provider_error")

        def done(outcome):
            try:
                result, error = outcome
            except (TypeError, ValueError):
                result, error = None, "provider_error"
            with self._lock:
                if self.card_id != card_id or self.session_id != session_id or self._request_id != request_id:
                    return
                self._request_id = self._task_handle = None
                if not error and isinstance(result, dict):
                    if feature == "questioning":
                        self._generated_question = result.get("question")
                        self._generated_targets = result.get("_expected_targets", self.context.targets)
                        result = {key: value for key, value in result.items() if key != "_expected_targets"}
                        self._follow_up_question = None
                        self._follow_up_hint = ""
                    elif feature == "follow_up":
                        self._follow_up_count += 1
                        self._follow_up_question = result.get("question")
                        self._follow_up_hint = result.get("hint", "")
                        self._hint_used = False
                        self._extended = result.get("extended") is True
                        result = {key: value for key, value in result.items() if key != "hint"}
                    elif feature == "follow_up_feedback":
                        self._history.append({"question": self._follow_up_question, "response": response.strip()[:4000],
                                              "hint_used": self._hint_used, "extended": self._extended,
                                              "feedback": result.get("explanation", "")[:4000]})
                        self._follow_up_question = None
                        self._follow_up_hint = ""
                    elif feature == "explanation":
                        self._answer_revealed = True
                        self._history.append({"user_question": response.strip()[:4000],
                                              "explanation": result.get("explanation", "")[:4000]})
                elif feature == "questioning" and error == "question_not_equivalent":
                    self._generated_question = None
                    self._generated_targets = None
            if error or not isinstance(result, dict):
                self._emit({"status": "error", "error": error or "invalid_response", "feature": feature})
            else:
                self._emit({"status": "learning_complete", "feature": feature, "result": result})

        try:
            self._schedule(task, done, request_id)
        except Exception:
            with self._lock:
                if self.session_id == session_id and self._request_id == request_id:
                    self._invalidate_request()
            self._emit({"status": "error", "error": "provider_error"})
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
            self._invalidate_request()
            self._reset_learning(keep_reveal=True)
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
            self._invalidate_request()
            self._reset_learning()
