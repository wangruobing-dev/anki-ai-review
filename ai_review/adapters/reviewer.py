"""Hooks connecting the AI Review panel to Anki's reviewer webview."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from ..core.session import ReviewSession, future_outcome
from ..ui.settings import load_locale, normalize_config, normalize_panel_layout, open_settings


class ReviewerController:
    _voice = None

    def _remove_voice(self):
        if self._voice is not None:
            self._voice.dispose()
            self._voice = None

    def _sync_voice(self, state):
        if state["status"] in ("ready", "unsupported"):
            self._remove_voice()
            if (state["status"] == "ready" and self.reviewer and self.config.get("voice_enabled")
                    and self.config["enabled"]):
                from ..ui.voice import VoiceButton
                self._voice = VoiceButton(self)
        if self._voice and "learning_busy" in state:
            if state["learning_busy"]:
                self._voice.cancel()
            self._voice.setEnabled(not state["learning_busy"])

    _countdown = None
    _rating = None
    _token = None
    _available = ()
    _flip_pending = False

    def _cancel_rating(self):
        button, self._countdown = self._countdown, None
        self._rating = self._token = None
        self._flip_pending = False
        if button is not None:
            button.stop()

    def before_rating(self, decision, reviewer, card):
        if self._voice:
            self._voice.cancel()
        self._cancel_rating()
        return decision

    def _current(self):
        reviewer = self.reviewer
        return (reviewer is not None and reviewer is self.mw.reviewer
                and self.mw.state == "review" and self.mw.isActiveWindow()
                and getattr(reviewer.card, "id", None) == self.session.card_id
                and self.session.session_id == self._token
                and self.config["enabled"] and self.config["auto_rate"]
                and not getattr(reviewer, "auto_advance_enabled", False))

    def _reveal_for_rating(self):
        if self._flip_pending:
            return
        reviewer, button = self.reviewer, self._countdown
        self._flip_pending = True

        # Match Anki's typed-answer flow, checking the card again after the web callback.
        def reveal(value):
            if self._countdown is not button:
                return
            self._flip_pending = False
            if not self._current():
                self._cancel_rating()
            elif reviewer.state == "question":
                reviewer._onTypedAnswer(value)

        reviewer.web.evalWithCallback("getTypedAnswer();", reveal)

    def _start_if_ready(self):
        if self._countdown is None or self._rating is None:
            return
        if not self._current():
            self._cancel_rating()
        elif self.reviewer.state == "question":
            self._reveal_for_rating()
        elif self.reviewer.state == "answer" and self.rating_button_count is not None:
            if self._rating in self._available:
                delay = self.config["rating_delays"].get(str(self._rating), self.config["rate_delay"])
                self._countdown.start(self._rating, delay)
            else:
                self._cancel_rating()

    def _finish_rating(self, button):
        if self._countdown is not button or button is None:
            return
        rating = self._rating
        valid = (self._current() and self.reviewer.state == "answer"
                 and rating in self._available and self._countdown.isVisible())
        self._cancel_rating()
        if valid:
            self.reviewer._answerCard(rating)

    def __init__(self, mw, addon_name):
        from ..adapters.card_context import extract_card_context
        from ..providers.openai_compatible import grade, learn

        self.mw = mw
        self.addon_name = addon_name
        self.addon_id = mw.addonManager.addonFromModule(addon_name)
        self.config = normalize_config(mw.addonManager.getConfig(addon_name))
        self.reviewer = None
        self.rating_button_count = None
        self.knowledge_db_path = Path(mw.addonManager.addonsFolder(self.addon_id)) / "user_files" / "knowledge.sqlite3"

        def snapshot(card, mappings):
            captured = extract_card_context(card, mappings)
            try:
                deck = card.col.decks.name(card.odid or card.did)
                tags = tuple(card.note().tags)
                return replace(captured, deck=deck, tags=tags)
            except (AttributeError, KeyError, TypeError):
                return captured

        self.session = ReviewSession(
            self._runtime_config(),
            snapshot,
            grade,
            self._render_state,
            self._dispatch,
            learner=learn,
        )

    def _runtime_config(self):
        path = getattr(self, "knowledge_db_path", None)
        return {**self.config, "knowledge_db_path": str(path)} if path else self.config

    def _panel_layout(self):
        return {"mode": self.config["panel_mode"], **self.config["panel_layout"]}

    def _dispatch(self, task, done):
        return self.mw.taskman.run_in_background(task, lambda future: done(future_outcome(future)))

    @staticmethod
    def _is_reviewer(context):
        try:
            from aqt.reviewer import Reviewer
            return isinstance(context, Reviewer)
        except (ImportError, AttributeError):
            return False

    def on_webview_will_set_content(self, web_content, context):
        if not self._is_reviewer(context):
            return
        package = self.addon_id
        web_content.css.append(f"/_addons/{package}/web/reviewer.css")
        web_content.js.append(f"/_addons/{package}/web/reviewer.js")
        locale_data = json.dumps(self.locale(), ensure_ascii=False, separators=(",", ":"))
        expanded = "true" if self.config["expanded"] else "false"
        layout_data = json.dumps(self._panel_layout(), ensure_ascii=False, separators=(",", ":"))
        web_content.head += (
            f"<script>window.AIReviewLocale={locale_data};window.AIReviewInitialExpanded={expanded};"
            f"window.AIReviewLayout={layout_data};</script>"
        )
        web_content.body += (
            '<section id="ai-review-panel" class="ai-review" aria-live="polite">'
            '<header class="ai-review__header">'
            '<button type="button" class="ai-review__toggle" data-ai-action="toggle" aria-expanded="true">'
            '<span data-ai-label="title">AI Review</span><span class="ai-review__chevron" aria-hidden="true">⌄</span>'
            '</button><label class="ai-review__enabled"><input type="checkbox" data-ai-action="enabled">'
            '<span data-ai-label="enabled">Enabled</span></label></header>'
            '<div class="ai-review__content" data-ai-content>'
            '<div class="ai-review__actions"><button type="button" data-ai-action="questioning" data-ai-label="learning_questioning">AI question</button>'
            '<button type="button" data-ai-action="follow_up" data-ai-label="learning_follow_up">Follow-up</button>'
            '<button type="button" data-ai-action="explanation" data-ai-label="learning_explanation">Explain</button>'
            '<button type="button" data-ai-action="original" data-ai-label="learning_original">Original question</button>'
            '<button type="button" data-ai-action="cancel" data-ai-label="learning_cancel" hidden>Cancel</button></div>'
            '<div class="ai-review__actions"><label><span data-ai-label="question_mode"></span> '
            '<select data-ai-question-mode></select></label><label><span data-ai-label="explanation_mode"></span> '
            '<select data-ai-explanation-mode></select></label></div>'
            '<p data-ai-rag role="status"></p><div data-ai-question hidden></div><div data-ai-learning hidden></div>'
            '<div class="ai-review__actions" data-ai-learning-actions hidden>'
            '<button type="button" data-ai-action="hint" hidden></button>'
            '<button type="button" data-ai-action="copy" hidden></button>'
            '<button type="button" data-ai-action="ask" hidden></button></div>'
            '<textarea data-ai-answer rows="3" maxlength="50000" autocomplete="off" spellcheck="true"></textarea>'
            '<div class="ai-review__actions"><button type="button" data-ai-action="submit" data-ai-label="submit">Submit</button>'
            '<button type="button" data-ai-action="clear" data-ai-label="clear">Clear</button></div>'
            '<p class="ai-review__status" data-ai-status role="status"></p>'
            '<div class="ai-review__result" data-ai-result hidden></div>'
            '<button type="button" data-ai-action="retry" data-ai-label="retry" hidden>Retry</button>'
            '</div></section>'
        )

    def on_question(self, card):
        self._remove_voice()
        self._cancel_rating()
        self._available = ()
        self.reviewer = getattr(self.mw, "reviewer", None)
        self.rating_button_count = None
        self.session.show_question(card)

    def on_answer(self, card):
        # Do not copy the rendered answer into the plugin panel. The card's own
        # native back side is still shown by Anki as usual.
        self._start_if_ready()

    def on_review_end(self):
        self._remove_voice()
        self._cancel_rating()
        self.session.end()
        self.reviewer = None

    def on_answer_buttons(self, buttons_tuple, reviewer, card):
        if (self.session.session_id and self.session.card_id == getattr(card, "id", None)
                and reviewer is self.reviewer):
            self._available = tuple(button[0] for button in buttons_tuple)
            self.rating_button_count = len(buttons_tuple)
            self._start_if_ready()
            self._render_state({"status": "rating_buttons"})
        return buttons_tuple

    def _render_state(self, state):
        reviewer = self.reviewer or getattr(self.mw, "reviewer", None)
        web = getattr(reviewer, "web", None)
        if web is None:
            return
        self._sync_voice(state)
        display_state = {
            **state,
            "locale": self.locale(),
            "expanded": self.config["expanded"],
            "show_explanation": self.config["show_explanation"],
            "show_missing": self.config["show_missing"],
            "shortcut": self.config["shortcut"],
            "enter_flip": self.config["enter_flip"],
            "auto_rate": self.config["auto_rate"],
            "rating_button_count": self.rating_button_count,
            "panel_mode": self.config["panel_mode"],
            "panel_layout": self.config["panel_layout"],
        }
        payload = json.dumps(display_state, ensure_ascii=False, separators=(",", ":"))
        web.eval(f"window.AIReview && window.AIReview.receive({payload});")

        if state["status"] == "complete" and self._countdown is not None:
            rating = state["result"].get("rating")
            if type(rating) is int and 1 <= rating <= 4:
                self._rating = rating
                self._countdown.show_ready()
                self._start_if_ready()
            else:
                self._cancel_rating()
        elif state["status"] in ("error", "unsupported"):
            self._cancel_rating()

    def on_js_message(self, handled, message, context):
        if not self._is_reviewer(context) or not isinstance(message, str):
            return handled
        if self._voice and message.startswith(("ai-review:learn:", "ai-review:submit:", "ai-review:enter:",
                                               "ai-review:voice-cancel", "ai-review:clear")):
            self._voice.cancel()
        if message == "ai-review:voice-cancel":
            return (True, None)
        if message == "ai-review:stop-rating":
            self._cancel_rating()
            return (True, None)
        if message == "ai-review:clear":
            self._cancel_rating()
            # Rotate the session token so an in-flight result cannot reappear.
            self.session.update_config(self._runtime_config())
            return (True, None)
        learn_prefix = "ai-review:learn:"
        if message.startswith(learn_prefix):
            self._cancel_rating()
            try:
                payload = json.loads(message[len(learn_prefix):])
            except (TypeError, ValueError):
                return (True, None)
            if isinstance(payload, dict) and {"card_id", "session_id", "feature"} <= set(payload) <= {"card_id", "session_id", "feature", "response", "mode"}:
                feature = payload["feature"]
                if feature in ("cancel", "original", "hint"):
                    self.session.learning_control(card_id=payload["card_id"], session_id=payload["session_id"], action=feature)
                else:
                    self.session.learn(card_id=payload["card_id"], session_id=payload["session_id"], feature=feature,
                                       response=payload.get("response", ""), mode=payload.get("mode", ""))
            return (True, None)
        if message in ("ai-review:toggle:0", "ai-review:toggle:1"):
            updated = dict(self.config)
            updated["enabled"] = message.endswith(":1")
            self.mw.addonManager.writeConfig(self.addon_name, updated)
            self.settings_saved(updated)
            return (True, None)
        layout_prefix = "ai-review:layout:"
        if message.startswith(layout_prefix):
            try:
                payload = json.loads(message[len(layout_prefix):])
            except (TypeError, ValueError):
                return (True, None)
            # Only geometry keys are accepted; out-of-range values fall back to defaults.
            if isinstance(payload, dict) and set(payload) <= {"x", "y", "width", "height", "opacity"}:
                updated = dict(self.config)
                updated["panel_layout"] = normalize_panel_layout({**self.config["panel_layout"], **payload})
                self.mw.addonManager.writeConfig(self.addon_name, updated)
                # Moving or resizing the panel must not reset the review session.
                self.config = updated
            return (True, None)
        flip = message.startswith("ai-review:enter:") and self.config["enter_flip"]
        prefix = "ai-review:enter:" if flip else "ai-review:submit:"
        if not message.startswith(prefix):
            return handled
        try:
            payload = json.loads(message[len(prefix):])
        except (TypeError, ValueError):
            return (True, None)
        if not isinstance(payload, dict) or set(payload) != {"card_id", "session_id", "answer"}:
            return (True, None)
        # Context and target are derived from the current Card in Python;
        # JS-supplied card contents are never accepted.
        self._cancel_rating()
        reviewer = self.reviewer
        question = (reviewer is not None and context is reviewer and reviewer is self.mw.reviewer
                    and self.mw.state == "review" and reviewer.state == "question"
                    and self.mw.isActiveWindow() and getattr(reviewer.card, "id", None) == payload["card_id"]
                    and self.session.session_id == payload["session_id"])
        if question and self.config["auto_rate"]:
            self._token = payload["session_id"]
            if self._current():
                from ..ui.countdown import RatingCountdown
                self._countdown = RatingCountdown(
                    reviewer, self._cancel_rating, self._finish_rating, self.locale()
                )
        accepted = self.session.submit(
            card_id=payload["card_id"],
            session_id=payload["session_id"],
            answer=payload["answer"],
        )
        if not accepted:
            self._cancel_rating()
        elif flip and question and reviewer.state == "question" and self.session.session_id == payload["session_id"]:
            if self._countdown is not None:
                self._reveal_for_rating()
            else:
                reviewer._getTypedAnswer()
        return (True, None)

    def settings_saved(self, config):
        self._cancel_rating()
        self.config = normalize_config(config)
        self.session.update_config(self._runtime_config())
        if getattr(self, "menu_action", None) is not None:
            self.menu_action.setText(self.locale()["settings"])

    def open_settings(self):
        if self._voice:
            self._voice.cancel()
        self._cancel_rating()
        return open_settings(self.mw, self.addon_name, self.settings_saved, self.session, self.knowledge_db_path)

    def locale(self):
        return load_locale(self.config["language"])
