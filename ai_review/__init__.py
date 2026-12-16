"""AI Review Anki add-on entry point."""

from __future__ import annotations

_controller = None


def _install():
    global _controller
    from aqt import gui_hooks, mw
    from aqt.qt import QAction

    from .adapters.reviewer import ReviewerController

    if mw is None:
        return
    _controller = ReviewerController(mw, __name__)
    mw.addonManager.setWebExports(__name__, r"web/.*\.(js|css)")
    mw.addonManager.setConfigAction(__name__, _controller.open_settings)

    action = QAction(_controller.locale()["settings"], mw)
    action.triggered.connect(_controller.open_settings)
    mw.form.menuTools.addAction(action)
    _controller.menu_action = action

    gui_hooks.webview_will_set_content.append(_controller.on_webview_will_set_content)
    gui_hooks.webview_did_receive_js_message.append(_controller.on_js_message)
    gui_hooks.reviewer_did_show_question.append(_controller.on_question)
    gui_hooks.reviewer_did_show_answer.append(_controller.on_answer)
    gui_hooks.reviewer_will_init_answer_buttons.append(_controller.on_answer_buttons)
    gui_hooks.reviewer_will_answer_card.append(_controller.before_rating)
    gui_hooks.reviewer_will_end.append(_controller.on_review_end)


try:
    import aqt  # noqa: F401
except ModuleNotFoundError:
    # Keep pure Python helpers importable outside Anki for unit tests.
    pass
else:
    _install()
