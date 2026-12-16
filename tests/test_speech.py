import base64
import json

import pytest

from ai_review.providers.speech import PREFIX, Turn
from ai_review.ui.settings import normalize_config


def make_turn():
    sent, updates = [], []
    turn = Turn(lambda raw: sent.append(json.loads(raw)), lambda *args: updates.append(args))
    turn.connected()
    return turn, sent, updates


def test_release_before_connect_preserves_audio_and_order():
    turn, sent, updates = make_turn()
    pcm = b"ab" * 1750
    turn.feed(pcm)
    turn.release()
    turn.release()
    turn.feed(b"ignored")
    assert len(sent) == 1
    turn.receive('{"type":"session.updated"}')
    assert [msg["type"] for msg in sent] == [
        "session.update", "input_audio_buffer.append", "input_audio_buffer.append", "session.finish"]
    assert b"".join(base64.b64decode(msg["audio"]) for msg in sent[1:3]) == pcm
    turn.receive('{"type":"session.finished"}')
    assert updates == [("empty", "")]


def test_live_revisions_and_silence_do_not_submit_until_finished():
    turn, sent, updates = make_turn()
    turn.receive('{"type":"session.updated"}')
    turn.feed(bytes(3200))
    assert sent[-1]["type"] == "input_audio_buffer.append"
    for item, draft, final in (("a", "牌主", "牌组"), ("b", "弟", "D")):
        turn.receive(json.dumps(dict(type=PREFIX+"text", item_id=item, text="", stash=draft)))
        assert updates[-1][1].endswith(draft)
        turn.receive(json.dumps(dict(type=PREFIX+"completed", item_id=item, transcript=final)))
    assert all(kind == "partial" for kind, _ in updates)
    turn.release()
    turn.receive('{"type":"session.finished"}')
    turn.receive('{"type":"session.finished"}')
    assert updates[-1] == ("final", "牌组D")
    assert sum(kind == "final" for kind, _ in updates) == 1


@pytest.mark.parametrize("event", ["cancel", "{}", "bad", '{"type":"error"}', '{"type":"session.finished"}'])
def test_failed_or_cancelled_turn_never_grades_drafts(event):
    turn, _, updates = make_turn()
    turn.receive(json.dumps(dict(type=PREFIX+"text", item_id="1", stash="草稿")))
    turn.release()
    if event == "cancel":
        turn.finish("cancel")
    else:
        turn.receive(event)
    turn.receive(json.dumps(dict(type=PREFIX+"completed", item_id="1", transcript="late")))
    turn.receive('{"type":"session.finished"}')
    assert updates[-1][0] in ("cancel", "error")
    assert not any(kind == "final" for kind, _ in updates)


def test_voice_requires_opt_in_and_has_independent_key():
    config = normalize_config({"voice_enabled": "yes", "api_key": "grading",
                               "voice_region": "unknown", "voice_shortcut": "Enter"})
    assert not config["voice_enabled"]
    assert config["voice_region"] == "Beijing"
    assert config["voice_shortcut"] == "F2"
    assert config["voice_api_key"] == ""
