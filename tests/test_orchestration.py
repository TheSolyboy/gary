"""The orchestrator works through sessions (docs/design/orchestrator.md, gary/orchestration.py,
gary/tools/sessions.py), over the daemon's API with the fake provider: it has no working tools,
it starts sessions with an agent and writes to them, their answers come back to it as one turn,
the owner's own words there are labelled, approvals stay where they are, and every session says
who made it."""

from __future__ import annotations

import re
import threading
import time
from typing import Any

import pytest

import gary.orchestration
from gary.runtime import ORCHESTRATOR_TOOLS
from gary.store import Store
from tests.conftest import text_turn, tool_turn
from tests.test_compacting import eventually
from tests.test_orchestrator import listed, main_id, messages, provider, pushes, start, text
from tests.test_serve import events, new_session, run_turn
from tests.test_serve_agentic import _slow, _watch

__all__ = ["provider", "pushes", "start"]  # fixtures

MAIN = "## This is the main thread"  # in the orchestrator's system prompt
MADE = "## Who writes here"  # in the system prompt of a session it made
WORK_TOOLS = {
    "terminal",
    "process",
    "write_file",
    "patch_file",
    "web_fetch",
    "web_search",
    "computer",
    "delegate",
    "mcp_call",
    "artifact",
    "skill_manage",
}


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(gary.orchestration, "REPORT_WAIT", 0.3)
    monkeypatch.setattr(gary.orchestration, "PANEL_WAIT", 0.05)


@pytest.fixture
def api(start):
    return start()


@pytest.fixture
def routed(provider):
    """The orchestrator's turns and those of its sessions, each from a list of its own."""
    provider.routes = {MAIN: [], MADE: []}
    return provider.routes


def start_call(title: str = "Build it", message: str = "build the thing", **more: Any):
    return tool_turn(
        ("s1", "sessions", {"action": "start", "title": title, "message": message, **more})
    )


def started_id(request: dict[str, Any]) -> str:
    """The id of the session the orchestrator started, from its tool's result in the request
    (a scripted turn runs inside the daemon: it cannot ask the API)."""
    found = re.search(r'Started the session "[^"]*" \(([^)]+)\)', str(request["messages"]))
    assert found, "no session was started"
    return found.group(1)


def made(api) -> list[dict[str, Any]]:
    return [s for s in listed(api) if s.get("made_by") == "orchestrator"]


def one_made(api) -> dict[str, Any]:
    return eventually(lambda: made(api)[0] if made(api) else None)


def idle(api, session: str) -> bool:
    return not api.get(f"/v1/sessions/{session}").json()["running"]


def users(api, session: str) -> list[dict[str, Any]]:
    """The messages someone wrote (no tool rounds)."""
    return [
        m
        for m in messages(api, session)
        if m["role"] == "user" and any(b.get("type") == "text" for b in m["content"])
    ]


def tool_result(provider, call: str) -> str:
    for request in reversed(provider.requests):
        for message in request["messages"]:
            for block in message.get("content") or []:
                if isinstance(block, dict) and block.get("tool_use_id") == call:
                    content = block.get("content")
                    if isinstance(content, list):
                        return "".join(b.get("text", "") for b in content)
                    return str(content)
    return ""


def reported(api, main: str, count: int = 1) -> list[dict[str, Any]]:
    """The orchestrator's user messages that carry reports from its sessions."""

    def found() -> list[dict[str, Any]] | None:
        notes = [m for m in users(api, main) if "Your sessions reported" in text(m)]
        return notes if len(notes) >= count and idle(api, main) else None

    return eventually(found, 15)


# its name and its tools -------------------------------------------------------------------------


def test_it_is_shown_under_the_agents_own_name(start, provider):
    api = start()
    main = main_id(api)
    assert listed(api)[0]["title"] == "Gary"
    assert api.post(f"/v1/sessions/{main}/title", json={"title": "Boss"}).status_code == 409
    provider.turns = [text_turn("Hi.")]
    run_turn(api, main, "write me a poem about the sea and the old lighthouse keeper")
    assert api.get(f"/v1/sessions/{main}").json()["title"] == "Gary"  # never renamed
    api = start('\n[agents.gary]\nname = "Alfred"\n')
    assert api.get(f"/v1/sessions/{main}").json()["title"] == "Alfred"


def test_the_orchestrator_has_no_working_tools(api, provider):
    provider.turns = [text_turn("Hi."), text_turn("Hello.")]
    main = main_id(api)
    run_turn(api, main, "hello")
    tools = {t["name"] for t in provider.requests[-1]["tools"]}
    assert "sessions" in tools and "jobs" in tools and "todo" in tools
    assert not tools & WORK_TOOLS and not any(n.startswith("mcp_") for n in tools)
    assert tools <= {*ORCHESTRATOR_TOOLS, "sessions"}  # only what orchestrating needs
    system = str(provider.requests[-1]["system"])
    assert MAIN in system and "You do no work yourself" in system
    assert "Do the work instead of describing it" not in system
    # an ordinary chat keeps them, delegate included
    run_turn(api, new_session(api), "hello")
    ordinary = {t["name"] for t in provider.requests[-1]["tools"]}
    assert {"terminal", "write_file", "delegate"} <= ordinary and "sessions" not in ordinary


# starting a session and talking to it -----------------------------------------------------------


def test_a_session_starts_at_once_and_its_answer_comes_back(api, routed, provider, tmp_path):
    routed[MAIN] += [
        start_call(cwd=str(tmp_path)),
        text_turn("On it."),
        text_turn("The thing is built."),  # the turn the answer starts
    ]
    routed[MADE] += [[_slow(1.5), *text_turn("Built it. All tests pass.")]]
    main = main_id(api)
    began = time.time()
    seen = run_turn(api, main, "build the thing")
    assert seen[-1]["type"] == "stream_end" and time.time() - began < 1.4  # did not wait
    session = one_made(api)
    assert session["made_by"] == "orchestrator" and session["agent"] == "gary"
    assert session["title"] == "Build it" and session["cwd"] == str(tmp_path)
    assert api.get(f"/v1/sessions/{session['id']}").json()["running"]
    # the owner's own chats say so too
    assert {s["made_by"] for s in listed(api) if s["id"] != session["id"]} == {"owner"}
    first = users(api, session["id"])[0]
    assert text(first) == "build the thing"
    assert first["meta"]["from"] == "orchestrator" and first.get("speaker") is None

    note = reported(api, main)[0]
    assert "Build it" in text(note) and "Built it. All tests pass." in text(note)
    assert "It answered your message." in text(note)
    assert messages(api, main)[-1]["content"][0]["text"] == "The thing is built."
    assert tool_result(provider, "s1").startswith('Started the session "Build it"')


def test_a_further_message_waits_behind_a_running_turn(api, routed, provider):
    def send(request: dict[str, Any]) -> list[Any]:
        sid = started_id(request)
        return tool_turn(
            ("s2", "sessions", {"action": "send", "session": sid, "message": "and docs"})
        )

    routed[MAIN] += [start_call(), send, text_turn("Both are with it."), text_turn("[SILENT]")]
    routed[MADE] += [
        [_slow(1.5), *text_turn("Built.")],
        text_turn("Docs written."),
    ]
    main = main_id(api)
    run_turn(api, main, "build it and write docs")
    assert "Queued for" in tool_result(provider, "s2")
    session = one_made(api)["id"]
    assert api.get("/v1/orchestrator/sessions").json()["working"][0]["queued"] == 1

    def both() -> bool:
        said = [text(m) for m in users(api, session)]
        return said == ["build the thing", "and docs"] and idle(api, session)

    eventually(both, 15)
    answers = [text(m) for m in messages(api, session) if m["role"] == "assistant"]
    assert answers == ["Built.", "Docs written."]  # the second only after the first


def test_two_answers_close_together_come_back_as_one_turn(api, routed, monkeypatch):
    monkeypatch.setattr(gary.orchestration, "REPORT_WAIT", 1.0)
    routed[MAIN] += [
        tool_turn(
            ("a", "sessions", {"action": "start", "title": "One", "message": "do one"}),
            ("b", "sessions", {"action": "start", "title": "Two", "message": "do two"}),
        ),
        text_turn("Two are working."),
        text_turn("Both done."),
    ]
    routed[MADE] += [text_turn("One done."), [_slow(0.3), *text_turn("Two done.")]]
    main = main_id(api)
    run_turn(api, main, "do one and two")
    note = text(reported(api, main)[0])
    assert "One done." in note and "Two done." in note
    time.sleep(1.5)
    assert len([m for m in users(api, main) if "Your sessions reported" in text(m)]) == 1
    assert routed[MAIN] == []  # the report turn was the only one


def test_the_owners_own_message_there_is_labelled_when_it_comes_back(api, routed, provider):
    routed[MAIN] += [start_call(), text_turn("On it."), text_turn("[SILENT]"), text_turn("Noted.")]
    routed[MADE] += [text_turn("Built."), text_turn("Renamed it to blue.")]
    main = main_id(api)
    run_turn(api, main, "build it")
    reported(api, main)
    session = one_made(api)["id"]
    run_turn(api, session, "call it blue instead")  # the owner, in that session directly
    assert users(api, session)[-1].get("meta", {}).get("from") is None
    note = text(reported(api, main, 2)[-1])
    assert "The user wrote this turn's message in that session directly, not you" in note
    assert "call it blue instead" in note and "Renamed it to blue." in note
    assert "from the user" in note


def test_it_cannot_write_in_the_owners_own_chats_but_may_read_them(api, routed, provider):
    provider.turns = [text_turn("Private answer.")]
    mine = new_session(api)
    run_turn(api, mine, "my own question")
    routed[MAIN] += [
        tool_turn(("s1", "sessions", {"action": "send", "session": mine, "message": "hi"})),
        tool_turn(("s2", "sessions", {"action": "read", "session": mine})),
        tool_turn(("s3", "sessions", {"action": "stop", "session": mine})),
        text_turn("I may only read it."),
    ]
    run_turn(api, main_id(api), "what did I ask there?")
    assert "not one you started" in tool_result(provider, "s1")
    assert "Private answer." in tool_result(provider, "s2")
    assert "not one you started" in tool_result(provider, "s3")
    assert [text(m) for m in users(api, mine)] == ["my own question"]


def test_it_lists_and_stops_its_sessions(api, routed, provider):
    def stop(request: dict[str, Any]) -> list[Any]:
        sid = started_id(request)
        return tool_turn(
            ("l", "sessions", {"action": "list"}),
            ("x", "sessions", {"action": "stop", "session": sid}),
        )

    routed[MAIN] += [start_call(), stop, text_turn("Stopped it.")]
    routed[MADE] += [[_slow(5), *text_turn("never")]]
    main = main_id(api)
    run_turn(api, main, "start then stop")
    assert "Build it" in tool_result(provider, "l") and "working" in tool_result(provider, "l")
    assert tool_result(provider, "x").startswith('Stopped the turn in "Build it"')
    session = one_made(api)["id"]
    assert idle(api, session)
    time.sleep(0.8)  # a turn it stopped itself is not reported back
    assert not [m for m in users(api, main) if "Your sessions reported" in text(m)]


# approvals stay where they are -------------------------------------------------------------------


def test_an_approval_stays_in_the_session_and_the_orchestrator_is_told(
    api,
    routed,
    provider,
    tmp_path,
    pushes,  # noqa: F811
):
    (tmp_path / "old").mkdir()
    routed[MAIN] += [
        start_call(cwd=str(tmp_path)),
        text_turn("On it."),
        text_turn("It waits for you to approve a delete."),
        text_turn("[SILENT]"),
    ]
    routed[MADE] += [
        tool_turn(("t1", "terminal", {"command": "rm -rf old"})),
        text_turn("Deleted."),
    ]
    main = main_id(api)
    run_turn(api, main, "clean up")
    session = one_made(api)["id"]
    note = text(reported(api, main)[0])
    assert "waits for the user" in note and "rm -rf old" in note
    assert "Only the user can answer it" in note
    # the approval is in the session's own turn, on the owner's screen and phone
    approval = None
    with api.stream("GET", f"/v1/sessions/{session}/events", timeout=5) as r:
        for event in events(r):
            if event["type"] == "approval_needed":
                approval = event
                break
    assert approval is not None and approval["summary"] == "rm -rf old"
    assert any(p.get("session") == session or session in str(p) for p in pushes)
    panel = api.get("/v1/orchestrator/sessions").json()
    assert [s["id"] for s in panel["waiting"]] == [session]
    assert panel["waiting"][0]["waiting_on"] == "approval"
    # the orchestrator's turn never held it
    assert not any(e["type"] == "approval_needed" for e in run_events(api, main))
    ok = api.post(f"/v1/sessions/{session}/approvals/{approval['id']}", json={"approved": True})
    assert ok.status_code == 200
    eventually(lambda: idle(api, session) and not (tmp_path / "old").exists(), 10)
    reported(api, main, 2)


def run_events(api, session: str) -> list[dict[str, Any]]:
    with api.stream("GET", f"/v1/sessions/{session}/events", timeout=5) as r:
        return list(events(r))


# the right panel ----------------------------------------------------------------------------------


def test_the_panel_groups_its_sessions_and_watch_sends_changes(api, routed):
    routed[MAIN] += [start_call(), text_turn("On it."), text_turn("Done there.")]
    routed[MADE] += [[_slow(1.0), *text_turn("Finished the build.\nMore lines.")]]
    main = main_id(api)
    seen: list[dict[str, Any]] = []
    stop = threading.Event()
    watcher_api = client_like(api)
    _watch(watcher_api, main, seen, stop)
    eventually(lambda: any("sessions" in e for e in seen))  # hello came, with the panel
    run_turn(api, main, "build")
    working = api.get("/v1/orchestrator/sessions").json()
    assert set(working) == {"waiting", "working", "idle"}
    entry = working["working"][0]
    assert entry["title"] == "Build it" and entry["agent"] == "gary"
    assert entry["made_by"] == "orchestrator" and entry["last_activity"] > 0
    assert entry["status"]
    session = entry["id"]

    def idle_now() -> dict[str, Any] | None:
        panel = api.get("/v1/orchestrator/sessions").json()
        return panel["idle"][0] if panel["idle"] else None

    done = eventually(idle_now, 10)
    assert done["id"] == session and done["status"] == "Finished the build."
    live = eventually(
        lambda: [
            e
            for e in seen
            if e.get("type") == "orchestrator_sessions"
            and e["idle"]
            and e["idle"][0]["id"] == session
        ],
        10,
    )
    assert live[-1]["working"] == []
    assert any(e.get("type") == "orchestrator_sessions" and e["working"] for e in seen)
    hello = [e for e in seen if "sessions" in e and "processes" in e]
    assert hello and set(hello[0]["sessions"]) == {"waiting", "working", "idle"}
    stop.set()
    watcher_api.close()


def client_like(api):
    import httpx2

    return httpx2.Client(base_url=api.base_url, headers=dict(api.headers), timeout=20)


# a restart ----------------------------------------------------------------------------------------


def test_a_restart_while_its_session_runs_is_told_there(start, home, provider, routed):
    api = start()
    routed[MAIN] += [start_call(), text_turn("On it.")]
    routed[MADE] += [[_slow(30), *text_turn("never")]]
    main = main_id(api)
    run_turn(api, main, "build")
    session = one_made(api)["id"]
    eventually(lambda: len(users(api, session)) == 1)
    start.stop()  # Gary stops while that turn runs
    routed[MAIN] += [text_turn("The build was cut off by a restart; shall I start it again?")]
    api = start()
    note = text(reported(api, main)[0])
    assert "cut off by a restart" in note and "Build it" in note
    detail = api.get(f"/v1/sessions/{session}").json()
    assert detail["made_by"] == "orchestrator" and not detail["running"]
    panel = api.get("/v1/orchestrator/sessions").json()
    assert panel["idle"][0]["status"] == "Cut off by a restart"


# what the database keeps ------------------------------------------------------------------------


def test_the_marks_live_in_tables_of_their_own(home, provider):
    store = Store(home / "gary.db")
    columns = {r[1] for r in store.conn.execute("PRAGMA table_info(sessions)")}
    assert "made_by" not in columns
    session = store.create_session(model="fake/fake-1")
    store.mark_made(session.id)
    assert store.made_by([session.id, "nope"]) == {session.id: "orchestrator"}
    store.queue_send(session.id, "hello", tainted=True)
    assert store.queued_sends() == {session.id: 1}
    assert store.take_send(session.id) == ("hello", True) and store.take_send(session.id) is None
    store.delete_session(session.id)
    assert store.made_by([session.id]) == {}
    store.close()
