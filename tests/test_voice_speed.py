"""A spoken turn is a person waiting in silence: it is told to answer or hand over, its tools
stop when its time is up, and the model knows which one it is (gary/agent/voice.py)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from gary.agent import voice
from gary.strings import t
from gary.tools import search
from gary.tools.base import ToolContext
from tests import test_serve as serve
from tests.conftest import text_turn, tool_turn
from tests.test_serve import new_session, run_turn
from tests.test_voice_turns import results, set_voice, texts

provider = serve.provider
daemon = serve.daemon
api = serve.api

HURRY = voice.hurry()
UP = t("voice.time_up", hand=t("voice.hand"))


def kept_messages(api, session):
    return api.get(f"/v1/sessions/{session}?messages=1").json()["messages"]


def read(path, call_id="r1"):
    return tool_turn((call_id, "read_file", {"path": str(path)}))


@pytest.fixture
def note(tmp_path):
    path = tmp_path / "note.txt"
    path.write_text("the note says hello")
    return path


def test_a_quick_spoken_turn_is_left_alone(api, provider, note):
    provider.turns = [read(note), text_turn("Hello.")]
    run_turn(api, new_session(api), "hva står det", voice=True)
    last = provider.requests[-1]
    assert "the note says hello" in str(results(last)[0])
    assert HURRY not in str(last["messages"])


def test_a_slow_spoken_turn_is_told_once_to_answer_or_hand_over(api, provider, note, monkeypatch):
    monkeypatch.setattr(voice, "HURRY_SECONDS", 0.0)
    provider.turns = [read(note), read(note, "r2"), text_turn("Hello.")]
    session = new_session(api)
    run_turn(api, session, "hva står det", voice=True)
    assert str(provider.requests[1]["messages"]).count(HURRY) == 1
    assert str(provider.requests[2]["messages"]).count(HURRY) == 1
    # Gary's words, not his: the clients hide them
    kept = kept_messages(api, session)
    marked = [m for m in kept if HURRY in str(m["content"])]
    assert [m["meta"]["auto"] for m in marked] == ["progress"]


def test_when_the_time_is_up_nothing_runs_but_the_hand_over(api, provider, note, monkeypatch):
    monkeypatch.setattr(voice, "LIMIT_SECONDS", -1.0)
    provider.turns = [read(note), text_turn("I could not find out.")]
    run_turn(api, new_session(api), "hva står det", voice=True)
    result = results(provider.requests[-1])[0]
    assert result["is_error"] and UP in str(result) and "says hello" not in str(result)
    for name in ("delegate", "sessions", "clarify"):
        assert voice.time_up(name) is None


def test_a_typed_turn_has_no_clock(api, provider, note, monkeypatch):
    monkeypatch.setattr(voice, "HURRY_SECONDS", 0.0)
    monkeypatch.setattr(voice, "LIMIT_SECONDS", -1.0)
    provider.turns = [read(note), text_turn("Hello.")]
    run_turn(api, new_session(api), "hva står det")
    last = provider.requests[-1]
    assert "the note says hello" in str(results(last)[0]) and HURRY not in str(last["messages"])


def test_the_model_is_told_which_one_it_is(api, provider):
    set_voice(api, model="fake/voice-1")
    provider.turns = [text_turn("Voice one."), text_turn("Typed.")]
    session = new_session(api)
    run_turn(api, session, "hvilken modell er du", voice=True)
    run_turn(api, session, "og nå")
    spoken, typed = provider.requests
    assert t("voice.model_note", model="fake/voice-1") in texts(spoken)
    assert "fake/voice-1" not in str(typed["messages"])
    kept = kept_messages(api, session)
    assert [m["meta"]["model"] for m in kept if m["role"] == "assistant"] == [
        "fake/voice-1",
        "fake/fake-1",
    ]


def test_a_call_that_takes_too_long_is_stopped_only_when_it_reads(
    api, provider, tmp_path, monkeypatch
):
    monkeypatch.setattr(voice, "CALL_SECONDS", 0.3)
    slow = tool_turn(("s1", "terminal", {"command": "sleep 2; echo late"}))
    provider.turns = [slow, text_turn("Too slow."), slow, text_turn("Done.")]
    session = new_session(api)
    run_turn(api, session, "vent", voice=True)
    first = results(provider.requests[1])[0]
    assert first["is_error"] and voice.too_slow(0.3) in str(first)
    run_turn(api, session, "vent")
    assert "late" in str(results(provider.requests[3])[-1])
    # what may change something is never cut off, and the hand-over has its own time
    terminal = SimpleNamespace(name="terminal", reads_only=lambda args: False)
    delegate = SimpleNamespace(name="delegate", reads_only=lambda args: False)
    assert voice.call_limit(terminal, {}, {"voice": True}) is None
    assert voice.call_limit(terminal, {}, {"voice": True, "read_only": True}) == 0.3
    assert voice.call_limit(delegate, {}, {"voice": True, "read_only": True}) is None


def test_a_wide_search_stops_and_gives_what_it_has(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("needle\n")
    slow = tmp_path / "bin" / "rg"
    slow.parent.mkdir()
    slow.write_text("#!/bin/sh\necho 'a.txt:1:needle'\nprintf 'b.txt:1:nee'\nexec sleep 5\n")
    slow.chmod(0o755)
    monkeypatch.setattr(search.shutil, "which", lambda name: str(slow))
    monkeypatch.setattr(search, "SPOKEN_SECONDS", 0.5)
    # the slow search in Python must never follow one that ran out of time
    monkeypatch.setattr(search, "_python_search", lambda *a: pytest.fail("searched again"))
    context = ToolContext(cwd=tmp_path, state={"voice": True})
    out = search.search_files({"pattern": "needle"}, context).output
    assert "a.txt:1:needle" in out and "b.txt" not in out and "narrower path" in out


def test_the_search_without_ripgrep_has_a_limit_too(tmp_path):
    (tmp_path / "a.txt").write_text("needle\n")
    assert search._python_search("needle", tmp_path, None, False, 5) == (["a.txt:1:needle"], False)
    assert search._python_search("needle", tmp_path, None, False, 5, -1.0) == ([], True)
