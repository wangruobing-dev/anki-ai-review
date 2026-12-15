from types import SimpleNamespace
from concurrent.futures import Future

from ai_review.core.session import ReviewSession, future_outcome


def context(card_id, *, supported=True):
    return SimpleNamespace(
        card_id=card_id,
        note_id=card_id + 100,
        ord=0,
        question="Question",
        targets=("Target",) if supported else (),
        context="",
        supported=supported,
        reason="" if supported else "unsupported_card",
    )


class DeferredDispatcher:
    def __init__(self):
        self.jobs = []

    def __call__(self, task, done):
        self.jobs.append((task, done))


def make_session(*, supported=True, config=None):
    dispatcher = DeferredDispatcher()
    states = []
    session = ReviewSession(
        config or {"enabled": True, "model": "test"},
        lambda card: context(card.id, supported=supported),
        lambda config, ctx, answer: {"rating": 3, "answer": answer},
        states.append,
        dispatcher,
    )
    return session, dispatcher, states


def test_corrected_answer_publishes_new_grade_on_same_card():
    session, dispatcher, states = make_session()
    session.show_question(SimpleNamespace(id=10))
    for answer in ("wrong", "corrected"):
        assert session.submit(card_id=10, session_id=session.session_id, answer=answer)
        task, done = dispatcher.jobs.pop()
        done(task())
        assert states[-1]["result"]["answer"] == answer


def test_submit_runs_in_background_and_publishes_only_current_result():
    session, dispatcher, states = make_session()
    card = SimpleNamespace(id=10)
    session.show_question(card)
    token = session.session_id

    assert session.submit(card_id=10, session_id=token, answer="My answer") is True
    assert states[-1]["status"] == "loading"
    assert len(dispatcher.jobs) == 1

    task, done = dispatcher.jobs[0]
    outcome = task()
    assert outcome == ({"rating": 3, "answer": "My answer"}, None)
    done(outcome)

    assert states[-1]["status"] == "complete"
    assert states[-1]["result"]["rating"] == 3


def test_result_from_previous_card_is_ignored():
    session, dispatcher, states = make_session()
    session.show_question(SimpleNamespace(id=10))
    assert session.submit(card_id=10, session_id=session.session_id, answer="A")
    _, finish_old = dispatcher.jobs[0]

    session.show_question(SimpleNamespace(id=11))
    before = list(states)
    finish_old(({"rating": 1}, None))

    assert states == before
    assert session.card_id == 11


def test_newer_request_invalidates_older_request_for_same_card():
    session, dispatcher, states = make_session()
    session.show_question(SimpleNamespace(id=10))
    token = session.session_id
    assert session.submit(card_id=10, session_id=token, answer="first")
    _, finish_old = dispatcher.jobs[0]
    assert session.submit(card_id=10, session_id=token, answer="second")
    _, finish_new = dispatcher.jobs[1]

    before = len(states)
    finish_old(({"rating": 1}, None))
    assert len(states) == before
    finish_new(({"rating": 4}, None))
    assert states[-1]["result"]["rating"] == 4


def test_config_change_invalidates_inflight_request_and_rotates_session():
    session, dispatcher, states = make_session()
    session.show_question(SimpleNamespace(id=10))
    old_token = session.session_id
    assert session.submit(card_id=10, session_id=old_token, answer="A")
    _, finish_old = dispatcher.jobs[0]

    session.update_config({"enabled": True, "model": "changed"})
    before = len(states)
    finish_old(({"rating": 3}, None))

    assert session.session_id != old_token
    assert len(states) == before
    assert not session.submit(card_id=10, session_id=old_token, answer="forged")


def test_config_change_reextracts_context_with_latest_note_type_mapping():
    mappings_seen = []
    dispatcher = DeferredDispatcher()
    states = []

    def extract(card, field_mappings):
        mappings_seen.append(field_mappings)
        return SimpleNamespace(
            supported=True,
            question="Question",
            targets=(field_mappings.get("Basic", {}).get("answer", "auto"),),
            context="",
            reason="",
        )

    session = ReviewSession(
        {"enabled": True, "field_mappings": {}}, extract,
        lambda config, ctx, answer: {"rating": 3, "target": ctx.targets[0]},
        states.append, dispatcher,
    )
    card = SimpleNamespace(id=10)
    session.show_question(card)
    old_token = session.session_id
    assert session.context.targets == ("auto",)

    session.update_config({"enabled": True, "field_mappings": {
        "Basic": {"answer": "Back", "context": ["Notes"]},
    }})

    assert mappings_seen == [
        {}, {"Basic": {"answer": "Back", "context": ["Notes"]}},
    ]
    assert session.context.targets == ("Back",)
    assert session.session_id != old_token
    assert states[-1]["status"] == "ready"


def test_untrusted_ui_message_cannot_supply_context_or_target():
    session, dispatcher, states = make_session()
    session.show_question(SimpleNamespace(id=10))

    accepted = session.submit(
        card_id=10,
        session_id=session.session_id,
        answer="answer",
        question="forged question",
        targets=["forged target"],
    )

    assert accepted is False
    assert dispatcher.jobs == []
    assert states[-1]["status"] == "error"


def test_unsupported_context_never_calls_provider():
    session, dispatcher, states = make_session(supported=False)
    session.show_question(SimpleNamespace(id=10))

    assert not session.submit(card_id=10, session_id=session.session_id, answer="A")
    assert dispatcher.jobs == []
    assert states[-1]["status"] == "unsupported"


def test_debug_logging_keeps_only_diagnostic_events_and_can_be_cleared():
    session, dispatcher, _ = make_session(config={"enabled": True, "debug": True})
    session.show_question(SimpleNamespace(id=10))
    session.submit(card_id=10, session_id=session.session_id, answer="private answer")

    assert any("grading_request_started" in entry for entry in session.logs())
    assert all("private answer" not in entry for entry in session.logs())
    session.clear_logs()
    assert session.logs() == ()


def test_future_outcome_unwraps_anki_taskman_future_and_reports_worker_errors():
    success = Future()
    success.set_result((123.0, None))
    failed = Future()
    failed.set_exception(TimeoutError())

    assert future_outcome(success) == (123.0, None)
    assert future_outcome(failed) == (None, "provider_error")
