"""Hooks connecting the AI Review panel to Anki's reviewer webview."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from ..core.session import ReviewSession, future_outcome
from ..ui.settings import load_locale, normalize_config, normalize_panel_layout, open_settings


class ReviewerController:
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
        self.reviewer = getattr(self.mw, "reviewer", None)
        self.rating_button_count = None
        self.session.show_question(card)

    def on_answer(self, card):
        # Do not copy the rendered answer into the plugin panel. The card's own
        # native back side is still shown by Anki as usual.
        return None

    def on_review_end(self):
        self.session.end()
        self.reviewer = None

    def on_answer_buttons(self, buttons_tuple, reviewer, card):
        if (self.session.session_id and self.session.card_id == getattr(card, "id", None)
                and reviewer is self.reviewer):
            self.rating_button_count = len(buttons_tuple)
            self._render_state({"status": "rating_buttons"})
        return buttons_tuple

    def _render_state(self, state):
        reviewer = self.reviewer or getattr(self.mw, "reviewer", None)
        web = getattr(reviewer, "web", None)
        if web is None:
            return
        display_state = {
            **state,
            "locale": self.locale(),
            "expanded": self.config["expanded"],
            "show_explanation": self.config["show_explanation"],
            "show_missing": self.config["show_missing"],
            "shortcut": self.config["shortcut"],
            "rating_button_count": self.rating_button_count,
            "panel_mode": self.config["panel_mode"],
            "panel_layout": self.config["panel_layout"],
        }
        payload = json.dumps(display_state, ensure_ascii=False, separators=(",", ":"))
        web.eval(f"window.AIReview && window.AIReview.receive({payload});")

    def on_js_message(self, handled, message, context):
        if not self._is_reviewer(context) or not isinstance(message, str):
            return handled
        if message == "ai-review:clear":
            # Rotate the session token so an in-flight result cannot reappear.
            self.session.update_config(self._runtime_config())
            return (True, None)
        learn_prefix = "ai-review:learn:"
        if message.startswith(learn_prefix):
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
        prefix = "ai-review:submit:"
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
        self.session.submit(
            card_id=payload["card_id"],
            session_id=payload["session_id"],
            answer=payload["answer"],
        )
        return (True, None)

    def settings_saved(self, config):
        self.config = normalize_config(config)
        self.session.update_config(self._runtime_config())
        if getattr(self, "menu_action", None) is not None:
            self.menu_action.setText(self.locale()["settings"])

    def open_settings(self):
        return open_settings(self.mw, self.addon_name, self.settings_saved, self.session, self.knowledge_db_path)

    def locale(self):
        return load_locale(self.config["language"])
