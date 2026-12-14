"""Hooks connecting the AI Review panel to Anki's reviewer webview."""

from __future__ import annotations

import json

from ..core.session import ReviewSession, future_outcome
from ..ui.settings import load_locale, normalize_config, open_settings


class ReviewerController:
    def __init__(self, mw, addon_name):
        from ..adapters.card_context import extract_card_context
        from ..providers.openai_compatible import grade

        self.mw = mw
        self.addon_name = addon_name
        self.addon_id = mw.addonManager.addonFromModule(addon_name)
        self.config = normalize_config(mw.addonManager.getConfig(addon_name))
        self.reviewer = None
        self.rating_button_count = None
        self.session = ReviewSession(
            self.config,
            extract_card_context,
            grade,
            self._render_state,
            self._dispatch,
        )

    def _dispatch(self, task, done):
        self.mw.taskman.run_in_background(task, lambda future: done(future_outcome(future)))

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
        web_content.head += f"<script>window.AIReviewLocale={locale_data};window.AIReviewInitialExpanded={expanded};</script>"
        web_content.body += (
            '<section id="ai-review-panel" class="ai-review" aria-live="polite">'
            '<header class="ai-review__header">'
            '<button type="button" class="ai-review__toggle" data-ai-action="toggle" aria-expanded="true">'
            '<span data-ai-label="title">AI Review</span><span class="ai-review__chevron" aria-hidden="true">⌄</span>'
            '</button><label class="ai-review__enabled"><input type="checkbox" data-ai-action="enabled">'
            '<span data-ai-label="enabled">Enabled</span></label></header>'
            '<div class="ai-review__content" data-ai-content>'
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
        }
        payload = json.dumps(display_state, ensure_ascii=False, separators=(",", ":"))
        web.eval(f"window.AIReview && window.AIReview.receive({payload});")

    def on_js_message(self, handled, message, context):
        if not self._is_reviewer(context) or not isinstance(message, str):
            return handled
        if message == "ai-review:clear":
            # Rotate the session token so an in-flight result cannot reappear.
            self.session.update_config(self.config)
            return (True, None)
        if message in ("ai-review:toggle:0", "ai-review:toggle:1"):
            updated = dict(self.config)
            updated["enabled"] = message.endswith(":1")
            self.mw.addonManager.writeConfig(self.addon_name, updated)
            self.settings_saved(updated)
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
        self.session.update_config(self.config)
        if getattr(self, "menu_action", None) is not None:
            self.menu_action.setText(self.locale()["settings"])

    def open_settings(self):
        return open_settings(self.mw, self.addon_name, self.settings_saved, self.session)

    def locale(self):
        return load_locale(self.config["language"])
