"""Voice, second round (phase 11) through the daemon: a spoken turn's own model and effort, the
read-only rule with the same call allowed in a typed turn, the hand-over to a subagent on the
chat's model (with an approval reaching the client), thinking blocks when two models share a
chat, the three settings, and a session resumed after a restart."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx2
import pytest

from gary import sandbox
from gary.config import ConfigError, parse_config
from gary.providers.base import Completed, TextDelta, Usage
from gary.server.info import TOKEN_FILE
from gary.strings import t
from tests import test_serve as serve
from tests.conftest import text_turn, tool_turn
from tests.test_serve import Daemon, events, new_session, run_turn

provider = serve.provider
daemon = serve.daemon
api = serve.api

NOTE = t("voice.turn_note")
READ_ONLY = t("voice.read_only_note")


def texts(request: dict[str, Any]) -> list[str]:
    return [
        b["text"]
        for m in request["messages"]
        if isinstance(m["content"], list)
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "text"
    ]


def results(request: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        b
        for m in request["messages"]
        if isinstance(m["content"], list)
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "tool_result"
    ]


def said_then(text: str, *calls: tuple[str, str, dict[str, Any]]) -> list[Any]:
    """A step that says ``text`` and then makes tool calls."""
    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    content += [{"type": "tool_use", "id": i, "name": n, "input": a} for i, n, a in calls]
    return [TextDelta(text), Completed(content, "tool_use", Usage(20, 8), "fake-1")]


def thinking_turn(signature: str, *, text: str = "", call: tuple | None = None) -> list[Any]:
    content: list[dict[str, Any]] = [
        {"type": "thinking", "thinking": f"thought by {signature}", "signature": signature}
    ]
    if text:
        content.append({"type": "text", "text": text})
    if call:
        content.append({"type": "tool_use", "id": call[0], "name": call[1], "input": call[2]})
    stop = "tool_use" if call else "end_turn"
    deltas = [TextDelta(text)] if text else []
    return [*deltas, Completed(content, stop, Usage(9, 9), "x")]


def thinking_in(request: dict[str, Any]) -> list[str]:
    return [
        b["signature"]
        for m in request["messages"]
        if isinstance(m["content"], list)
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "thinking"
    ]


def set_voice(api: httpx2.Client, **values: Any) -> dict[str, Any]:
    answer = api.patch("/v1/config", json={"voice": values})
    assert answer.status_code == 200, answer.text
    return answer.json()["voice"]


# the voice model and effort ------------------------------------------------------------------


def test_a_spoken_turn_runs_on_the_voice_model_and_effort_a_typed_one_on_the_chats(api, provider):
    set_voice(api, model="fake/voice-1", effort="low")
    session = new_session(api)
    assert api.post(f"/v1/sessions/{session}/effort", json={"effort": "high"}).status_code == 200
    provider.turns = [text_turn("Spoken.")] * 4 + [text_turn("Typed.")]
    run_turn(api, session, "si noe", voice=True)
    run_turn(api, session, "skriv noe")
    spoken, typed = provider.requests
    assert (spoken["model"], spoken["effort"]) == ("voice-1", "low")
    assert (typed["model"], typed["effort"]) == ("fake-1", "high")
    # the session's own model never changed
    assert api.get(f"/v1/sessions/{session}").json()["model"] == "fake/fake-1"
    # empty effort: the chat's; empty model: the chat's
    set_voice(api, effort=None)
    run_turn(api, session, "igjen", voice=True)
    assert (provider.requests[-1]["model"], provider.requests[-1]["effort"]) == ("voice-1", "high")
    set_voice(api, model="", effort="")
    run_turn(api, session, "og igjen", voice=True)
    assert (provider.requests[-1]["model"], provider.requests[-1]["effort"]) == ("fake-1", "high")
    # usage is kept under the model that ran
    by_model = {row["model"] for row in api.get("/v1/usage").json()["by_model"]}
    assert {"fake/voice-1", "fake/fake-1"} <= by_model


def test_a_voice_model_that_cannot_be_used_says_where_to_change_it(api, provider):
    set_voice(api, model="nowhere/model-x")
    session = new_session(api)
    provider.turns = [text_turn("Typed works.")]
    spoken = run_turn(api, session, "hallo", voice=True)
    error = next(e for e in spoken if e["type"] == "turn_error")["message"]
    assert "nowhere/model-x" in error and "Settings > Voice" in error
    typed = run_turn(api, session, "hallo")
    assert not [e for e in typed if e["type"] == "turn_error"]


def test_a_typed_turn_is_untouched_by_the_voice_settings(api, provider, tmp_path):
    provider.turns = [text_turn("A."), text_turn("B.")]
    first = new_session(api)
    run_turn(api, first, "hei", cwd=str(tmp_path))
    set_voice(api, model="fake/voice-1", effort="max", read_only=False)
    second = new_session(api)
    run_turn(api, second, "hei", cwd=str(tmp_path))
    before, after = provider.requests
    assert before == after  # model, effort, system, tools and messages, byte for byte


# read only -------------------------------------------------------------------------------------


def test_a_refused_write_and_the_same_call_typed(api, provider, tmp_path):
    target = tmp_path / "note.txt"
    call = ("w1", "write_file", {"path": str(target), "content": "hello"})
    provider.turns = [
        tool_turn(call),
        text_turn("I could not."),
        tool_turn(call),
        text_turn("Written."),
    ]
    session = new_session(api)
    spoken = run_turn(api, session, "skriv en fil", voice=True)
    assert not target.exists()
    finished = next(e for e in spoken if e["type"] == "tool_finished")
    assert finished["is_error"] is True
    assert not [e for e in spoken if e["type"] == "approval_needed"]
    refused = results(provider.requests[1])[-1]
    assert refused["is_error"] is True
    assert refused["content"].startswith("Refused: this is a spoken turn")
    assert "delegate" in refused["content"]
    # the voice model was told before it tried
    assert READ_ONLY in texts(provider.requests[0]) and NOTE in texts(provider.requests[0])

    typed = run_turn(api, session, "skriv en fil")
    assert target.read_text() == "hello"
    assert not next(e for e in typed if e["type"] == "tool_finished")["is_error"]
    assert READ_ONLY not in texts(provider.requests[2])


def test_a_command_that_needs_an_approval_is_refused_before_anyone_is_asked(
    api, provider, tmp_path
):
    """In a read-only spoken turn the person is never asked to approve what could not run."""
    target = tmp_path / "scratch"
    target.mkdir()
    call = ("t1", "terminal", {"command": f"rm -rf {target}"})
    provider.turns = [tool_turn(call), text_turn("I could not.")]
    session = new_session(api)
    spoken = run_turn(api, session, "tøm scratch", voice=True)
    assert target.exists()
    assert not [e for e in spoken if e["type"] == "approval_needed"]
    refused = results(provider.requests[1])[-1]
    assert refused["is_error"] is True
    assert refused["content"].startswith("Refused: this is a spoken turn")
    assert "asks the person about first" in refused["content"] and "delegate" in refused["content"]


def test_reading_is_allowed_in_a_spoken_turn(api, provider, tmp_path):
    (tmp_path / "a.txt").write_text("innhold")
    provider.turns = [
        tool_turn(("r1", "read_file", {"path": str(tmp_path / "a.txt")})),
        text_turn("Det står innhold."),
    ]
    session = new_session(api)
    run_turn(api, session, "les fila", voice=True)
    result = results(provider.requests[1])[-1]
    assert not result.get("is_error") and "innhold" in str(result["content"])


@pytest.mark.skipif(not sandbox.can_read_only(), reason="needs Landlock on x86_64 or aarch64")
def test_the_terminal_in_a_spoken_turn_reads_only_even_with_the_sandbox_setting_off(
    api, provider, tmp_path
):
    # the test config has [security] sandbox = false: a spoken turn is held to reading anyway
    target = tmp_path / "made.txt"
    call = ("c1", "terminal", {"command": f"echo x > {target} && cat /etc/hostname"})
    provider.turns = [tool_turn(call), text_turn("No."), tool_turn(call), text_turn("Yes.")]
    session = new_session(api)
    run_turn(api, session, "lag fila", voice=True, cwd=str(tmp_path))
    assert not target.exists()
    assert t("voice.terminal_hint") in results(provider.requests[1])[-1]["content"]
    run_turn(api, session, "lag fila", cwd=str(tmp_path))
    assert target.read_text() == "x\n"


def test_read_only_off_gives_a_spoken_turn_the_tools_a_typed_turn_has(api, provider, tmp_path):
    set_voice(api, model="fake/voice-1", read_only=False)
    target = tmp_path / "note.txt"
    provider.turns = [
        tool_turn(("w1", "write_file", {"path": str(target), "content": "spoken"})),
        text_turn("Written."),
    ]
    session = new_session(api)
    run_turn(api, session, "skriv", voice=True)
    assert target.read_text() == "spoken"
    first = provider.requests[0]
    assert first["model"] == "voice-1"
    assert NOTE in texts(first) and READ_ONLY not in texts(first)


def test_one_spoken_turn_starts_where_the_last_one_ended(api, provider, tmp_path):
    """The prompt cache: each request of a spoken turn begins with the last request of the spoken
    turn before it, word for word, so the provider reads its cache instead of writing it all
    again. A typed turn in between has no notes at all."""
    (tmp_path / "a.txt").write_text("x")
    set_voice(api, model="fake/voice-1")
    provider.turns = [
        tool_turn(("r1", "read_file", {"path": str(tmp_path / "a.txt")})),
        text_turn("One."),
        text_turn("Two."),
        text_turn("Typed."),
        text_turn("Three."),
    ]
    session = new_session(api)
    run_turn(api, session, "en", voice=True)
    run_turn(api, session, "to", voice=True)
    run_turn(api, session, "skrevet")
    run_turn(api, session, "tre", voice=True)
    first_end, second, typed, third = provider.requests[1:]
    assert second["messages"][: len(first_end["messages"])] == first_end["messages"]
    assert third["messages"][: len(second["messages"])] == second["messages"]
    assert NOTE not in texts(typed) and READ_ONLY not in texts(typed)


# the hand-over ---------------------------------------------------------------------------------


def test_a_spoken_turn_hands_over_to_a_subagent_on_the_chats_model(api, provider, tmp_path):
    """The voice model says it hands over and delegates (asking for its own model, which is
    ignored). The call returns at once, so the spoken turn ends and the conversation goes on
    (API 36). The child runs on the chat's model and effort with every tool, its approval reaches
    the client on screen (a delegate turn holds it: the chat is idle by then), and its report
    comes back in a turn of its own, typed, on the chat's model."""
    from tests.test_serve_agentic import _child_approval, _last_answer, _slow, _wait_for

    set_voice(api, model="fake/voice-1", effort="low")
    target = tmp_path / "scratch"
    target.mkdir()
    (target / "old.log").write_text("x")
    task = {"goal": "wipe the scratch folder", "name": "wiper", "model": "fake/voice-1"}
    provider.turns = [
        said_then("I'll hand that to a helper.", ("d1", "delegate", {"tasks": [task]})),
        text_turn("A helper is on it."),
        text_turn("Done. The scratch folder is gone."),
    ]
    provider.child_turns = [
        [_slow(1.0), *tool_turn(("a1", "terminal", {"command": f"rm -rf {target}"}))],
        text_turn("Wiped the scratch folder."),
    ]
    session = new_session(api)
    assert api.post(f"/v1/sessions/{session}/effort", json={"effort": "high"}).status_code == 200
    seen: list[dict[str, Any]] = []
    with api.stream(
        "POST",
        f"/v1/sessions/{session}/turns",
        json={"text": "tøm scratch", "voice": True, "cwd": str(tmp_path)},
    ) as r:
        seen = list(events(r))
    kinds = [e["type"] for e in seen]
    # said first, then handed over, and the spoken turn ended without waiting
    assert kinds.index("text_delta") < kinds.index("subagent_started")
    assert "subagent_finished" not in kinds and seen[-1]["type"] == "stream_end"
    assert target.exists()
    started = next(e for e in seen if e["type"] == "subagent_started")
    assert started["model"] == "fake/fake-1"
    # asked on screen, in the chat, while it is idle
    approval = _wait_for(lambda: _child_approval(api, session))
    assert approval["child"] == "wiper"
    answer = api.post(f"/v1/sessions/{session}/approvals/{approval['id']}", json={"approved": True})
    assert answer.status_code == 200
    _wait_for(lambda: _last_answer(api, session) == "Done. The scratch folder is gone.")
    assert not target.exists()
    child_requests = [q for q in provider.requests if "## You are a subagent" in str(q["system"])]
    chat_requests = [q for q in provider.requests if q not in child_requests]
    voice_first, voice_second, report = chat_requests
    assert (voice_first["model"], voice_first["effort"]) == ("voice-1", "low")
    assert voice_second["model"] == "voice-1"
    assert all((q["model"], q["effort"]) == ("fake-1", "high") for q in child_requests)
    # the child is a normal child: no voice notes, every tool
    assert NOTE not in texts(child_requests[0]) and READ_ONLY not in texts(child_requests[0])
    assert {s["name"] for s in child_requests[0]["tools"]} >= {"terminal", "write_file"}
    # the report came as a typed turn on the chat's model
    assert (report["model"], report["effort"]) == ("fake-1", "high")
    assert "Wiped the scratch folder." in str(report["messages"][-1])
    child = api.get(f"/v1/sessions/{started['child_id']}").json()
    assert child["model"] == "fake/fake-1" and child["run_state"] == "done"


def test_a_typed_turn_s_delegate_still_takes_the_model_it_asks_for(api, provider):
    from tests.test_serve_agentic import _last_answer, _wait_for

    task = {"goal": "look", "name": "looker", "model": "fake/voice-1"}
    provider.turns = [
        tool_turn(("d1", "delegate", {"tasks": [task]})),
        text_turn("Handed off."),
        text_turn("It looked."),
    ]
    provider.child_turns = [text_turn("Looked.")]
    session = new_session(api)
    run_turn(api, session, "se")
    _wait_for(lambda: _last_answer(api, session) == "It looked.")
    child = [q for q in provider.requests if "## You are a subagent" in str(q["system"])]
    assert child[0]["model"] == "voice-1"


# thinking with two models in one chat --------------------------------------------------------


def test_thinking_stays_with_the_model_that_wrote_it(api, provider, tmp_path):
    (tmp_path / "a.txt").write_text("x")
    set_voice(api, model="fake/voice-1")
    read = ("r1", "read_file", {"path": str(tmp_path / "a.txt")})
    provider.turns = [
        thinking_turn("chat-1", text="Typed answer."),
        thinking_turn("voice-1", call=read),
        thinking_turn("voice-2", text="Spoken answer."),
        thinking_turn("chat-2", text="Typed again."),
    ]
    session = new_session(api)
    run_turn(api, session, "skriv")
    run_turn(api, session, "snakk", voice=True)
    run_turn(api, session, "skriv igjen")
    _, spoken_first, spoken_second, typed_again = provider.requests
    # the voice model never gets the chat's thinking; inside its own turn it keeps its own
    assert thinking_in(spoken_first) == []
    assert thinking_in(spoken_second) == ["voice-1"]
    # the chat's model gets its own thinking back, never the voice model's
    assert thinking_in(typed_again) == ["chat-1"]
    # the stored originals are all there
    stored = str(api.get(f"/v1/sessions/{session}", params={"messages": 1}).json()["messages"])
    for signature in ("chat-1", "voice-1", "voice-2", "chat-2"):
        assert signature in stored


def test_one_model_for_both_keeps_thinking_as_before(api, provider):
    provider.turns = [
        thinking_turn("chat-1", text="Typed."),
        thinking_turn("chat-2", text="Spoken."),
        thinking_turn("chat-3", text="Typed."),
    ]
    session = new_session(api)
    run_turn(api, session, "a")
    run_turn(api, session, "b", voice=True)
    run_turn(api, session, "c")
    assert thinking_in(provider.requests[1]) == ["chat-1"]
    assert thinking_in(provider.requests[2]) == ["chat-1", "chat-2"]


# the settings ----------------------------------------------------------------------------------


def test_the_three_settings_are_read_and_changed(api):
    voice = api.get("/v1/voice").json()
    assert (voice["model"], voice["effort"], voice["read_only"]) == ("", "", True)
    changed = set_voice(api, model="fake/voice-1", effort="medium", read_only=False)
    assert (changed["model"], changed["effort"], changed["read_only"]) == (
        "fake/voice-1",
        "medium",
        False,
    )
    assert api.get("/v1/voice").json() == changed == api.get("/v1/config").json()["voice"]
    cleared = set_voice(api, model=None, effort="", read_only=True)
    assert (cleared["model"], cleared["effort"], cleared["read_only"]) == ("", "", True)
    for bad in (
        {"model": "no-slash"},
        {"model": 3},
        {"effort": "extreme"},
        {"effort": 2},
        {"read_only": "yes"},
        {"read_only": None},
    ):
        answer = api.patch("/v1/config", json={"voice": bad})
        assert answer.status_code == 400, bad
    assert api.get("/v1/voice").json() == cleared


def test_the_settings_are_checked_when_the_config_loads(tmp_path):
    base = 'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\n[voice]\n'
    good = parse_config(tmp_path, base + 'model = "fake/v"\neffort = "low"\nread_only = false\n')
    assert (good.voice.model, good.voice.effort, good.voice.read_only) == ("fake/v", "low", False)
    assert parse_config(tmp_path, base).voice.read_only is True
    for line, words in (
        ('model = "v"', "[voice] model must be written provider/model"),
        ("model = 1", "[voice] model"),
        ('effort = "huge"', "[voice] effort must be one of"),
        ('read_only = "no"', "[voice] read_only must be true or false"),
    ):
        with pytest.raises(ConfigError, match=words.replace("[", r"\[").replace("]", r"\]")):
            parse_config(tmp_path, base + line + "\n")


def test_the_config_file_keeps_its_comments(api, home):
    path = home / "config.toml"
    path.write_text(path.read_text() + "\n# my voice\n[voice]\n# fast one\nenabled = false\n")
    set_voice(api, model="fake/voice-1", read_only=False)
    text = path.read_text()
    assert "# my voice" in text and "# fast one" in text
    assert 'model = "fake/voice-1"' in text and "read_only = false" in text


# a restart -------------------------------------------------------------------------------------


def _client(port: int, home: Path) -> httpx2.Client:
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    return httpx2.Client(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )


def test_a_session_resumed_after_a_restart(provider, home, tmp_path):
    target = tmp_path / "note.txt"
    call = ("w1", "write_file", {"path": str(target), "content": "x"})
    provider.turns = [
        tool_turn(call),
        text_turn("Refused."),
        tool_turn(("w2", "write_file", {"path": str(target), "content": "x"})),
        text_turn("Refused again."),
        text_turn("Typed."),
    ]
    first = Daemon().start()
    try:
        with _client(first.port, home) as client:
            set_voice(client, model="fake/voice-1")
            session = new_session(client)
            run_turn(client, session, "skriv", voice=True)
    finally:
        first.close()
    second = Daemon().start()
    try:
        with _client(second.port, home) as client:
            assert client.get("/v1/voice").json()["model"] == "fake/voice-1"
            run_turn(client, session, "skriv igjen", voice=True)
            run_turn(client, session, "takk")
            messages = client.get(f"/v1/sessions/{session}", params={"messages": 1}).json()
    finally:
        second.close()
    assert not target.exists()
    spoken_again, typed = provider.requests[2], provider.requests[4]
    assert spoken_again["model"] == "voice-1" and READ_ONLY in texts(spoken_again)
    assert results(provider.requests[3])[-1]["content"].startswith("Refused")
    assert typed["model"] == "fake-1" and NOTE not in texts(typed)
    assert NOTE not in str(messages) and READ_ONLY not in str(messages)


def test_the_note_says_the_words_may_be_heard_wrong():
    """In noise a name comes back as something that sounds like it: the model is told, and asks
    before it does something hard to undo on a word that may be wrong."""
    assert "speech to text" in NOTE and "heard wrong" in NOTE
    assert "hard to undo" in NOTE
