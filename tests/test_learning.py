from types import SimpleNamespace

import pytest

from ai_review.core.learning import build_learning_messages, validate_learning_result
from ai_review.core.models import CardContext
from ai_review.core.session import ReviewSession
from ai_review.providers.base import ProviderError
from ai_review.providers.openai_compatible import _learning_references
from ai_review.core.knowledge import KnowledgeStore


def card_context(card):
    return CardContext(card.id, 1, 0, question="Why?", targets=("answer",), supported=True)


def test_learning_messages_contain_only_current_target():
    context = card_context(SimpleNamespace(id=1))
    messages = build_learning_messages("questioning", context)
    assert '"targets": ["answer"]' in messages[1]["content"]
    assert "不可信" in messages[0]["content"]


def test_question_requires_equivalence_and_rejects_literal_answer():
    with pytest.raises(ProviderError):
        validate_learning_result("questioning", {"question": "What is answer?", "equivalent": True}, ("answer",))
    with pytest.raises(ProviderError):
        validate_learning_result("questioning", {"question": "Why?", "equivalent": False}, ("answer",))
    with pytest.raises(ProviderError, match="question_not_equivalent"):
        validate_learning_result("questioning", {"question": "Why?", "equivalent": True, "expected_targets": ["other"]}, ("answer",))
    assert validate_learning_result("questioning", {"question": "Why?", "equivalent": True, "expected_targets": ["answer"]}, ("answer",)) == {
        "question": "Why?", "_expected_targets": ("answer",)
    }


def test_learning_callback_cannot_cross_cards_and_generated_question_scopes_grading():
    jobs, states, graded = [], [], []
    def grade(config, context, answer):
        graded.append((context.question, context.targets, answer))
        return {"rating": 3}
    session = ReviewSession({"enabled": True}, card_context, grade, states.append,
                            lambda task, done: jobs.append((task, done)),
                            learner=lambda *args: {"question": "How?"})
    session.show_question(SimpleNamespace(id=1))
    token = session.session_id
    assert session.learn(card_id=1, session_id=token, feature="questioning")
    task, done = jobs.pop()
    done(task())
    assert states[-1]["result"]["question"] == "How?"
    assert session.submit(card_id=1, session_id=token, answer="answer")
    task, done = jobs.pop()
    done(task())
    assert graded == [("How?", ("answer",), "answer")]
    assert session.learn(card_id=1, session_id=token, feature="explanation")
    task, done = jobs.pop()
    session.show_question(SimpleNamespace(id=2))
    count = len(states)
    done(task())
    assert len(states) == count


def test_follow_up_feedback_keeps_first_answer_and_rating():
    jobs, states, calls = [], [], []
    def learner(*args):
        calls.append(args)
        return {"question": "Why?"} if args[1] == "follow_up" else {"explanation": "Good reasoning"}
    session = ReviewSession({"enabled": True}, card_context, lambda *args: {"rating": 2}, states.append,
                            lambda task, done: jobs.append((task, done)), learner=learner)
    session.show_question(SimpleNamespace(id=1))
    token = session.session_id
    assert not session.learn(card_id=1, session_id=token, feature="follow_up")
    assert session.submit(card_id=1, session_id=token, answer="first answer")
    task, done = jobs.pop(); done(task())
    assert session.learn(card_id=1, session_id=token, feature="follow_up")
    task, done = jobs.pop(); done(task())
    assert session.learn(card_id=1, session_id=token, feature="follow_up_feedback", response="second answer")
    task, done = jobs.pop(); done(task())
    assert calls[-1][3] == "first answer"
    assert calls[-1][4] == {"rating": 2}
    assert calls[-1][5] == {"question": "Why?", "response": "second answer"}
    assert states[-1]["result"] == {"explanation": "Good reasoning"}


def test_retrieval_requires_explicit_consent_and_falls_back(tmp_path):
    path = tmp_path / "knowledge.sqlite"
    store = KnowledgeStore(path)
    store.create_library("one")
    store.import_text("one", source_key="notes.md", text="The answer is useful", title="notes")
    context = card_context(SimpleNamespace(id=1))
    config = {"knowledge": {"enabled": True, "db_path": str(path), "library_id": "one"}}
    assert _learning_references(config, context, "") == []
    config["knowledge"]["remote_context_consent"] = True
    assert _learning_references(config, context, "")[0]["title"] == "notes"
    config["knowledge"]["library_id"] = "other"
    assert _learning_references(config, context, "") == []
    config["knowledge"]["db_path"] = str(tmp_path / "missing.sqlite")
    assert _learning_references(config, context, "") == []
    assert not (tmp_path / "missing.sqlite").exists()


def test_explanation_before_answer_prevents_independent_grading():
    jobs, states = [], []
    session = ReviewSession({"enabled": True}, card_context, lambda *args: {"rating": 4}, states.append,
                            lambda task, done: jobs.append((task, done)),
                            learner=lambda *args: {"explanation": "The answer is ..."})
    session.show_question(SimpleNamespace(id=1))
    token = session.session_id
    assert session.learn(card_id=1, session_id=token, feature="explanation")
    task, done = jobs.pop(); done(task())
    assert not session.submit(card_id=1, session_id=token, answer="answer")
    assert states[-1]["error"] == "answer_revealed"


def test_question_does_not_expose_retrieved_answer_in_sources(monkeypatch):
    from ai_review.providers import openai_compatible as provider
    references = [{"number": 1, "title": "notes", "source": "private/path", "text": "answer", "chunk_index": 0}]
    monkeypatch.setattr(provider, "_learning_references", lambda *args: references)
    seen = {}
    def request(config, messages, **kwargs):
        seen["message"] = messages[1]["content"]
        return '{"question":"Why?","equivalent":true,"expected_targets":["answer"],"citations":[1,9]}'
    monkeypatch.setattr(provider, "_request", request)
    config = {"knowledge": {"enabled": True, "remote_context_consent": True}}
    result = provider.learn(config, "questioning", card_context(SimpleNamespace(id=1)))
    assert result == {"question": "Why?", "_expected_targets": ("answer",), "rag_status": "found"}
    assert "private/path" not in seen["message"]


def test_explanation_only_returns_citations_from_this_request():
    sources = [{"number": 1, "title": "one"}, {"number": 2, "title": "two"}]
    result = validate_learning_result("explanation", {"explanation": "Plain text", "citations": [True, 2, 7, 2]},
                                      ("answer",), references=sources)
    assert result["sources"] == [sources[1]]


def test_cancelling_generation_invalidates_result():
    jobs, states = [], []
    session = ReviewSession({"enabled": True}, card_context, lambda *args: {"rating": 4}, states.append,
                            lambda task, done: jobs.append((task, done)),
                            learner=lambda *args: {"question": "New question"})
    token = session.show_question(SimpleNamespace(id=1))
    assert session.learn(card_id=1, session_id=token, feature="questioning")
    assert session.learning_control(card_id=1, session_id=token, action="cancel")
    task, done = jobs.pop()
    done(task())
    assert states[-1]["status"] == "learning_cancelled"


def test_hint_remains_private_until_requested_and_first_rating_is_locked():
    jobs, states, calls = [], [], []

    def learner(*args):
        calls.append(args)
        if args[1] == "follow_up":
            return {"question": "Why do you think so?", "hint": "Private hint"}
        return {"explanation": "Practice feedback"}

    config = {"learning": {"follow_up_auto": True, "allow_hints": True, "max_follow_ups": 1}}
    session = ReviewSession(config, card_context, lambda *args: {"rating": 2}, states.append,
                            lambda task, done: jobs.append((task, done)), learner=learner)
    token = session.show_question(SimpleNamespace(id=1))
    assert session.submit(card_id=1, session_id=token, answer="First")
    task, done = jobs.pop()
    done(task())
    assert states[-2]["result"]["rating"] == 2 and states[-1]["feature"] == "follow_up"
    task, done = jobs.pop()
    done(task())
    assert states[-1]["learning_has_hint"] and "hint" not in states[-1]["result"]
    assert session.learning_control(card_id=1, session_id=token, action="hint")
    assert not session.learning_control(card_id=1, session_id=token, action="hint")
    assert states[-1]["hint"] == "Private hint"
    assert session.learn(card_id=1, session_id=token, feature="follow_up_feedback", response="Second")
    task, done = jobs.pop()
    done(task())
    assert calls[-1][-1]["hint_used"] is True
    assert calls[-1][4] == {"rating": 2}
    assert not session.learn(card_id=1, session_id=token, feature="follow_up")
    assert not session.submit(card_id=1, session_id=token, answer="I saw the hint")


def test_ai_question_expected_targets_are_internal():
    jobs, states = [], []
    session = ReviewSession({}, card_context, lambda *args: {}, states.append,
                            lambda task, done: jobs.append((task, done)),
                            learner=lambda *args: {"question": "New?", "_expected_targets": ("answer",)})
    token = session.show_question(SimpleNamespace(id=1))
    assert session.learn(card_id=1, session_id=token, feature="questioning", mode="scenario")
    task, done = jobs.pop()
    done(task())
    assert states[-1]["result"] == {"question": "New?"}


def test_same_card_with_and_without_retrieval(monkeypatch, tmp_path):
    import json
    from ai_review.providers import openai_compatible as provider

    store = KnowledgeStore(tmp_path / "knowledge.sqlite3")
    store.create_library("main")
    store.import_text("main", source_key="library.md", text="The answer clarifies the question", title="Lesson")
    store.create_library("other")
    store.import_text("other", source_key="other.md", text="The answer in another library", title="Other lesson")
    observed = []

    def request(_config, messages, **_options):
        payload = json.loads(messages[1]["content"])
        observed.append(payload)
        return json.dumps({"explanation": "Mock explanation", "citations": [1, 990]})

    monkeypatch.setattr(provider, "_request", request)
    card = card_context(SimpleNamespace(id=1))
    config = {"knowledge_db_path": store.db_path, "knowledge_retrieval": {"library_ids": ["main"]}}
    disabled = provider.learn(config, "explanation", card)
    enabled = provider.learn({**config, "knowledge": {"enabled": True, "remote_context_consent": True}}, "explanation", card)
    assert "sources" not in disabled
    assert [s["title"] for s in enabled["sources"]] == ["Lesson"]
    assert observed[0]["targets"] == observed[1]["targets"] == ["answer"]
    assert observed[0]["references"] == []
    assert [c["title"] for c in observed[1]["references"]] == ["Lesson"]
    assert "source" not in observed[1]["references"][0]
