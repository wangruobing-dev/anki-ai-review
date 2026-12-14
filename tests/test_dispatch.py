"""Contract tests for the controller adapter and real review session."""
from types import SimpleNamespace
import pytest

from ai_review.adapters.reviewer import ReviewerController
from ai_review.core.session import ReviewSession
from ai_review.providers.base import ProviderError


class FakeFuture:
    def __init__(self, value=None, error=None):
        self.value = value
        self.error = error

    def result(self):
        if self.error is not None:
            raise self.error
        return self.value


class FakeTaskManager:
    def __init__(self):
        self.jobs = []

    def run_in_background(self, task, callback):
        self.jobs.append((task, callback))

    def finish(self, index=0, *, future_error=None):
        task, callback = self.jobs[index]
        future = FakeFuture(error=future_error) if future_error else FakeFuture(value=task())
        callback(future)


def setup_session(grader=None):
    taskman = FakeTaskManager()
    controller = ReviewerController.__new__(ReviewerController)
    controller.mw = SimpleNamespace(taskman=taskman)
    states = []
    ctx = lambda card: SimpleNamespace(supported=True, card_id=card.id)
    grader = grader or (lambda config, context, answer: {"rating": 3, "answer": answer})
    session = ReviewSession({"enabled": True}, ctx, grader, states.append, controller._dispatch)
    session.show_question(SimpleNamespace(id=10))
    return session, taskman, states


def submit(session, answer="answer"):
    return session.submit(card_id=session.card_id, session_id=session.session_id, answer=answer)


def test_dispatch_success_runs_through_future_and_session():
    session, taskman, states = setup_session()
    assert submit(session)
    assert states[-1]["status"] == "loading"
    taskman.finish()
    assert states[-1] == {"status": "complete", "result": {"rating": 3, "answer": "answer"}}


def test_grader_failure_reaches_session_as_error():
    def fail(*args):
        raise ProviderError("timeout")
    session, taskman, states = setup_session(fail)
    assert submit(session)
    taskman.finish()
    assert states[-1] == {"status": "error", "error": "timeout"}


@pytest.mark.parametrize("failure,expected", [(RuntimeError("private message"), "provider_error"), (ProviderError("network_error"), "network_error")])
def test_future_failure_is_translated_without_error_details(failure, expected):
    session, taskman, states = setup_session()
    assert submit(session)
    taskman.finish(future_error=failure)
    assert states[-1] == {"status": "error", "error": expected}


@pytest.mark.parametrize("invalidate", ["card", "settings", "end", "newer"])
def test_future_completion_ignored_after_invalidation(invalidate):
    session, taskman, states = setup_session()
    assert submit(session, "old")
    if invalidate == "card":
        session.show_question(SimpleNamespace(id=11))
    elif invalidate == "settings":
        session.update_config({"enabled": True, "model": "other"})
    elif invalidate == "end":
        session.end()
    else:
        assert submit(session, "new")
    before = list(states)
    taskman.finish(0)
    assert states == before
    if invalidate == "newer":
        taskman.finish(1)
        assert states[-1]["result"]["answer"] == "new"
