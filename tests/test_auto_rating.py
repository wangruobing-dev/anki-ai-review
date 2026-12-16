from types import SimpleNamespace as NS
from unittest.mock import Mock
import sys

import pytest

from ai_review.adapters.reviewer import ReviewerController
from ai_review.ui.settings import normalize_config


@pytest.fixture
def review(monkeypatch):
    c = ReviewerController.__new__(ReviewerController)
    c.config = normalize_config({"enter_flip": True, "auto_rate": True})
    c._is_reviewer = lambda obj: obj is c.reviewer
    c.locale = lambda: {}
    c.rating_button_count = None
    c.session = NS(session_id="s", card_id=1, submit=Mock(return_value=True))
    c.reviewer = NS(state="question", card=NS(id=1), web=Mock(), _onTypedAnswer=Mock(), _getTypedAnswer=Mock(), _answerCard=Mock())
    c.mw = NS(reviewer=c.reviewer, state="review", isActiveWindow=lambda: True)
    monkeypatch.setitem(sys.modules, "ai_review.ui.countdown", NS(RatingCountdown=Mock()))
    return c


def enter(c):
    c.on_js_message((False, None), 'ai-review:enter:{"card_id":1,"session_id":"s","answer":"x"}', c.reviewer)
    return c._countdown


def reveal(c):
    c.reviewer.state = "answer"
    c.on_answer(c.reviewer.card)
    c.on_answer_buttons(((1, "Again"), (3, "Good")), c.reviewer, c.reviewer.card)


def complete(c, rating=3):
    c._render_state({"status": "complete", "result": {"rating": rating}})


@pytest.mark.parametrize("early", [False, True])
def test_wait_for_both_and_submit_once(review, early):
    c = review
    button = enter(c)
    c.reviewer.web.evalWithCallback.assert_called_once()
    first, second = (complete, reveal) if early else (reveal, complete)
    first(c)
    button.start.assert_not_called()
    second(c)
    c.reviewer.web.evalWithCallback.assert_called_once()
    button.start.assert_called_once_with(3, 3)
    c._finish_rating(button)
    c._finish_rating(button)
    c.reviewer._answerCard.assert_called_once_with(3)


@pytest.mark.parametrize("action", ["cancel", "manual", "card", "session", "inactive", "error", "missing", "invalid"])
def test_user_and_state_changes_win(review, action):
    c = review
    button = enter(c)
    reveal(c)
    if action == "cancel":
        c.on_js_message(None, "ai-review:stop-rating", c.reviewer)
    if action == "error":
        c._render_state({"status": "error"})
    complete(c, {"missing": 2, "invalid": True}.get(action, 3))
    if action == "manual":
        assert c.before_rating((True, 1), c.reviewer, c.reviewer.card) == (True, 1)
    if action == "card":
        c.reviewer.card.id = 2
    if action == "session":
        c.session.session_id = "other"
    if action == "inactive":
        c.mw.isActiveWindow = lambda: False
    c._finish_rating(button)
    c.reviewer._answerCard.assert_not_called()


def test_opt_in_and_rejected_submission(review):
    c = review
    defaults = normalize_config({"auto_rate": 1, "rate_delay": 0})
    assert not defaults["auto_rate"] and not defaults["enter_flip"] and defaults["rate_delay"] == 3
    c.session.submit.return_value = False
    assert enter(c) is None
    c.reviewer._getTypedAnswer.assert_not_called()
    c.config["auto_rate"] = False
    c.session.submit.return_value = True
    assert enter(c) is None
    c.reviewer._getTypedAnswer.assert_called_once()


@pytest.mark.parametrize("action", ["normal", "already_open", "manual_flip", "cancel", "changed", "manual_grade", "late"])
def test_auto_reveal_after_regular_submit(review, action):
    c = review
    c.config.update(enter_flip=False, shortcut="Enter")
    c.on_js_message(None, 'ai-review:submit:{"card_id":1,"session_id":"s","answer":"x"}', c.reviewer)
    button = c._countdown
    web = c.reviewer.web
    web.evalWithCallback.assert_not_called()
    if action == "already_open":
        reveal(c)
    if action == "late":
        c._cancel_rating()
    complete(c)
    if action in ("already_open", "late"):
        web.evalWithCallback.assert_not_called()
        if action == "already_open":
            button.start.assert_called_once_with(3, 3)
        else:
            button.start.assert_not_called()
        return
    button.start.assert_not_called()
    web.evalWithCallback.assert_called_once()
    callback = web.evalWithCallback.call_args.args[1]
    if action == "cancel":
        c._cancel_rating()
    elif action == "changed":
        c.session.session_id = "next"
    elif action == "manual_flip":
        reveal(c)
    elif action == "manual_grade":
        c.before_rating((True, 2), c.reviewer, c.reviewer.card)
    callback("typed")
    if action == "normal":
        c.reviewer._onTypedAnswer.assert_called_once_with("typed")
        reveal(c)
    else:
        c.reviewer._onTypedAnswer.assert_not_called()
    if action in ("normal", "manual_flip"):
        button.start.assert_called_once_with(3, 3)
        c._finish_rating(button)
        c.reviewer._answerCard.assert_called_once_with(3)
    else:
        button.start.assert_not_called()
        c.reviewer._answerCard.assert_not_called()


@pytest.mark.parametrize("rating,delay", [(1, 8), (2, 6), (3, 4), (4, 0)])
def test_individual_delays(review, rating, delay):
    c = review
    c.config = normalize_config({**c.config, "rate_delay": 4,
                                 "rating_delays": {"1": 8, "2": 6, "4": 0}})
    button = enter(c)
    complete(c, rating)
    button.start.assert_not_called()
    c.reviewer.state = "answer"
    c.on_answer_buttons(tuple((i, str(i)) for i in range(1, 5)), c.reviewer, c.reviewer.card)
    button.start.assert_called_once_with(rating, delay)
    c.before_rating((True, 2), c.reviewer, c.reviewer.card)
    c._finish_rating(button)
    c.reviewer._answerCard.assert_not_called()


def test_invalid_delays_never_enable_immediate_rating():
    cfg = normalize_config({"rating_delays": {"1": False, "2": -1, "3": 61, "4": "0"}})
    assert cfg["rating_delays"] == {}
