"""Delegation that does not block the chat (docs/design/agentic.md, gary/agent/delegations.py),
over the daemon's API with the fake provider: the delegate call returns at once, the chat takes
the owner's messages while the subagents work, one report turn per call comes when the last one
is done (after a turn that runs then), a subagent can be stopped on its own or with the chat's
Stop, and a restart that cut them off is told in the chat."""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx2

from tests import test_serve as base
from tests.conftest import text_turn, tool_turn
from tests.test_serve import Daemon, events, new_session, run_turn
from tests.test_serve_agentic import _last_answer, _slow, _wait_for, _watch

provider = base.provider
daemon = base.daemon
api = base.api

DELEGATE_TWO = tool_turn(
    (
        "d1",
        "delegate",
        {"tasks": [{"goal": "look at A", "name": "alpha"}, {"goal": "look at B", "name": "beta"}]},
    )
)


def _messages(api: httpx2.Client, session: str) -> list[dict[str, Any]]:
    return api.get(f"/v1/sessions/{session}?messages=1").json()["messages"]


def _text(message: dict[str, Any]) -> str:
    return "".join(b.get("text", "") for b in message["content"] if b.get("type") == "text")


def _notes(api: httpx2.Client, session: str) -> list[str]:
    """The report messages of delegate turns in the chat."""
    return [
        _text(m)
        for m in _messages(api, session)
        if m["role"] == "user" and _text(m).startswith("[Gary note] ")
    ]


def _child_ids(api: httpx2.Client, session: str) -> list[str]:
    return [c["id"] for c in api.get(f"/v1/sessions/{session}").json()["children"]]


def test_the_call_returns_at_once_and_the_chat_talks_while_the_children_work(api, provider):
    provider.turns = [
        DELEGATE_TWO,
        text_turn("Handed both off."),
        text_turn("Hello again, they are still at it."),
        text_turn("Both are done: A and B look fine."),
    ]
    provider.child_turns = [
        [_slow(2.5), *text_turn("A looks fine.")],
        [_slow(2.5), *text_turn("B looks fine.")],
    ]
    session = new_session(api)
    started = time.monotonic()
    first = run_turn(api, session, "look at A and B")
    assert time.monotonic() - started < 2.0  # it did not wait for the children
    assert first[-1]["type"] == "stream_end"
    assert [e["name"] for e in first if e["type"] == "subagent_started"] == ["alpha", "beta"]
    assert not any(e["type"] == "subagent_finished" for e in first)
    detail = api.get(f"/v1/sessions/{session}").json()
    assert detail["running"] is False
    assert {c["run_state"] for c in detail["children"]} <= {"queued", "running"}

    # the owner talks to Gary while the children work
    second = run_turn(api, session, "anything else?")
    assert second[-1]["type"] == "stream_end"
    assert _last_answer(api, session) == "Hello again, they are still at it."
    assert {c["run_state"] for c in api.get(f"/v1/sessions/{session}").json()["children"]} <= {
        "queued",
        "running",
    }

    # one report turn for the call, with both reports, after both are done
    _wait_for(lambda: _last_answer(api, session) == "Both are done: A and B look fine.")
    notes = _notes(api, session)
    assert len(notes) == 1
    assert notes[0].startswith(
        "[Gary note] The subagents you delegated to are done: alpha (done), beta (done)."
    )
    assert "A looks fine." in notes[0] and "B looks fine." in notes[0]
    with api.stream("GET", f"/v1/sessions/{session}/events") as r:
        replay = list(events(r))
    assert replay[0]["type"] == "subagents_reported" and replay[0]["call_id"] == "d1"
    assert [c["state"] for c in replay[0]["children"]] == ["done", "done"]
    assert {c["run_state"] for c in api.get(f"/v1/sessions/{session}").json()["children"]} == {
        "done"
    }
    # the parent model got the report as the message of that turn
    assert "A looks fine." in str(provider.requests[-1]["messages"][-1])


def test_the_report_waits_for_a_turn_that_runs_then(api, provider):
    provider.turns = [
        tool_turn(("d1", "delegate", {"tasks": [{"goal": "quick", "name": "quick"}]})),
        text_turn("Handed off."),
        [_slow(2.0), *text_turn("A slow answer.")],
        text_turn("The quick one is done."),
    ]
    provider.child_turns = [[_slow(0.5), *text_turn("Quick and done.")]]
    session = new_session(api)
    run_turn(api, session, "do the quick thing")
    run_turn(api, session, "and tell me something slow")  # the child ends while this runs
    _wait_for(lambda: _last_answer(api, session) == "The quick one is done.")
    said = [(m["role"], _text(m)) for m in _messages(api, session) if _text(m)]
    slow = said.index(("assistant", "A slow answer."))
    note = next(i for i, (role, text) in enumerate(said) if text.startswith("[Gary note] "))
    assert note > slow  # it waited for the running turn
    assert len(_notes(api, session)) == 1


def test_stopping_one_child_and_the_chats_stop(api, provider):
    provider.turns = [
        DELEGATE_TWO,
        text_turn("Handed off."),
        text_turn("Alpha was stopped; beta too."),
    ]
    provider.child_turns = [
        [_slow(30), *text_turn("never")],
        [_slow(30), *text_turn("never")],
    ]
    session = new_session(api)
    run_turn(api, session, "look at A and B")
    alpha, beta = _child_ids(api, session)
    _wait_for(lambda: api.get(f"/v1/sessions/{alpha}").json()["run_state"] == "running")
    # Stop on alpha's card: only alpha
    stopped = api.post(f"/v1/sessions/{alpha}/interrupt").json()
    assert stopped["interrupted"] is True
    _wait_for(lambda: api.get(f"/v1/sessions/{alpha}").json()["run_state"] == "stopped")
    assert api.get(f"/v1/sessions/{beta}").json()["run_state"] in ("queued", "running")
    # the chat's Stop with no turn running: the rest
    assert api.post(f"/v1/sessions/{session}/interrupt").json() == {
        "interrupted": True,
        "stopped": 1,
    }
    _wait_for(lambda: _last_answer(api, session) == "Alpha was stopped; beta too.")
    notes = _notes(api, session)
    assert len(notes) == 1
    assert "alpha (stopped), beta (stopped)" in notes[0]
    assert "## alpha: was stopped" in notes[0]
    # nothing left to stop
    assert api.post(f"/v1/sessions/{session}/interrupt").json()["interrupted"] is False


def test_a_chat_with_children_working_is_not_deleted(api, provider):
    provider.turns = [
        tool_turn(("d1", "delegate", {"tasks": [{"goal": "slow", "name": "slow"}]})),
        text_turn("Handed off."),
        text_turn("Stopped."),
    ]
    provider.child_turns = [[_slow(30), *text_turn("never")]]
    session = new_session(api)
    run_turn(api, session, "go")
    assert api.delete(f"/v1/sessions/{session}").status_code == 409
    api.post(f"/v1/sessions/{session}/interrupt")
    _wait_for(lambda: _last_answer(api, session) == "Stopped.")
    assert api.delete(f"/v1/sessions/{session}").status_code == 200


def test_the_cards_stay_live_while_the_chat_is_idle(api, provider, daemon, home):
    provider.turns = [
        tool_turn(("d1", "delegate", {"tasks": [{"goal": "look", "name": "looker"}]})),
        text_turn("Handed off."),
        text_turn("It looked."),
    ]
    provider.child_turns = [
        [_slow(1.0), *tool_turn(("r1", "read_file", {"path": "/etc/hostname"}))],
        [_slow(0.5), *text_turn("Looked.")],
    ]
    session = new_session(api)
    token = (home / "serve.token").read_text().strip()
    watcher = httpx2.Client(
        base_url=f"http://127.0.0.1:{daemon.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    seen: list[dict[str, Any]] = []
    stop = threading.Event()
    _watch(watcher, session, seen, stop)
    run_turn(api, session, "look")
    _wait_for(lambda: _last_answer(api, session) == "It looked.")
    kinds = [e["type"] for e in seen]
    # with no turn running, the child's progress and end went to the chat's watchers
    assert "subagent_update" in kinds and "subagent_finished" in kinds
    assert ("turn_started", "delegate") in [(e["type"], e.get("source")) for e in seen]
    stop.set()
    watcher.close()


def test_a_restart_that_cuts_the_children_off_is_told_in_the_chat(home, provider):
    provider.turns = [
        tool_turn(("d1", "delegate", {"tasks": [{"goal": "long job", "name": "longjob"}]})),
        text_turn("Handed off."),
    ]
    provider.child_turns = [[_slow(60), *text_turn("never")]]
    first = Daemon().start()
    token = (home / "serve.token").read_text().strip()
    client = httpx2.Client(
        base_url=f"http://127.0.0.1:{first.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )
    session = new_session(client)
    run_turn(client, session, "start the long job")
    (child,) = _child_ids(client, session)
    _wait_for(lambda: client.get(f"/v1/sessions/{child}").json()["run_state"] == "running")
    client.close()
    first.close()  # Gary stops while the child works

    provider.turns = [text_turn("The long job was cut off by the restart.")]
    second = Daemon().start()
    client = httpx2.Client(
        base_url=f"http://127.0.0.1:{second.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )
    try:
        _wait_for(
            lambda: _last_answer(client, session) == "The long job was cut off by the restart."
        )
        notes = _notes(client, session)
        assert len(notes) == 1
        assert notes[0].startswith(
            "[Gary note] Gary restarted while subagents you delegated to were working: longjob."
        )
        assert client.get(f"/v1/sessions/{child}").json()["run_state"] == "stopped"
        with client.stream("GET", f"/v1/sessions/{session}/events") as r:
            replay = list(events(r))
        assert replay[0]["type"] == "subagents_reported" and replay[0]["interrupted"] is True
    finally:
        client.close()
        second.close()
    # told once: a third start says nothing more
    third = Daemon().start()
    client = httpx2.Client(
        base_url=f"http://127.0.0.1:{third.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )
    try:
        time.sleep(0.5)
        assert len(_notes(client, session)) == 1
        assert client.get(f"/v1/sessions/{session}").json()["running"] is False
    finally:
        client.close()
        third.close()


def test_where_nobody_is_talking_the_call_still_waits(config, store, tmp_path):
    """Jobs and other turns nobody answers (``interactive`` false), and an agent with no
    daemon to run children after the call (the standalone terminal): the call waits for the
    reports and returns them, as before."""
    import asyncio

    from tests.test_agentic import _delegate_agent

    class Router:
        name = "fake"

        def __init__(self) -> None:
            self.requests: list[Any] = []

        async def stream(self, **request: Any):
            self.requests.append(request)
            system = str(request.get("system") or "")
            if "## You are a subagent" in system:
                for item in text_turn("child report"):
                    yield item
                return
            done = any(
                b.get("type") == "tool_result"
                for m in request["messages"]
                for b in (m["content"] if isinstance(m["content"], list) else [])
            )
            turn = (
                text_turn("got it")
                if done
                else tool_turn(("d1", "delegate", {"tasks": [{"goal": "g", "name": "kid"}]}))
            )
            for item in turn:
                yield item

        async def aclose(self) -> None:
            pass

    session = store.create_session(model="fake/fake-1", cwd=str(tmp_path))

    async def main() -> list[Any]:
        agent = _delegate_agent(config, store, Router())
        agent.interactive = False
        agent.delegations = object()  # there, but nobody is talking: not used
        return [e async for e in agent.run_turn(session.id, "go", cwd=tmp_path)]

    seen = asyncio.run(main())
    finished = [e for e in seen if type(e).__name__ == "ToolFinished" and e.name == "delegate"]
    assert finished[0].preview.startswith("## kid: done")
    assert any(type(e).__name__ == "SubagentFinished" for e in seen)
    results = [
        b["content"]
        for m in store.messages(session.id)
        for b in m["content"]
        if b.get("type") == "tool_result"
    ]
    assert "child report" in str(results[0])


def test_an_approval_asked_during_a_turn_outlives_it(api, provider, tmp_path):
    """A child asks while the owner's own turn runs: the approval shows in that turn, the end
    of the turn does not refuse it, and a delegate turn holds it until it is answered."""
    target = tmp_path / "scratch"
    target.mkdir()
    provider.turns = [
        tool_turn(("d1", "delegate", {"tasks": [{"goal": "wipe", "name": "wiper"}]})),
        text_turn("Handed off."),
        [_slow(2.0), *text_turn("A slow answer.")],
        text_turn("Wiped."),
    ]
    provider.child_turns = [
        [_slow(0.8), *tool_turn(("a1", "terminal", {"command": f"rm -rf {target}"}))],
        text_turn("Wiped it."),
    ]
    session = new_session(api)
    run_turn(api, session, "wipe scratch")
    asked = run_turn(api, session, "and something slow")  # the child asks meanwhile
    in_turn = [e for e in asked if e["type"] == "approval_needed"]
    assert in_turn and in_turn[0]["child"] == "wiper"
    assert target.exists()  # not refused, not run: still waiting
    held = _wait_for(lambda: _child_approval_in_new_turn(api, session))
    assert held["id"] == in_turn[0]["id"]
    api.post(f"/v1/sessions/{session}/approvals/{held['id']}", json={"approved": True})
    _wait_for(lambda: _last_answer(api, session) == "Wiped.")
    assert not target.exists()


def _child_approval_in_new_turn(api: httpx2.Client, session: str) -> dict[str, Any] | None:
    from tests.test_serve_agentic import _child_approval

    return _child_approval(api, session)


def test_api_level_35(api):
    assert api.get("/v1/health").json()["api"] == 35


def test_the_terminal_names_whose_reports_a_delegate_turn_brings():
    from gary.agent.events import SubagentsReported, from_wire, to_wire
    from gary.cli.chat import subagents_reported_text

    event = SubagentsReported(
        "d1",
        [
            {"child_id": "c1", "name": "alpha", "state": "done"},
            {"name": "beta", "state": "stopped"},
        ],
    )
    assert from_wire(to_wire(event)) == event
    assert subagents_reported_text(event) == "Subagents reported: alpha, beta (stopped)"
    cut = SubagentsReported("d1", [{"name": "alpha", "state": "stopped"}], True)
    assert subagents_reported_text(cut) == "Subagents cut off by a restart: alpha (stopped)"
