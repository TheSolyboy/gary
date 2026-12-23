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
from gary.tools.base import Tool, ToolResult
from tests.conftest import text_turn, tool_turn
from tests.test_compacting import eventually
from tests.test_orchestrator import listed, main_id, messages, provider, pushes, start, text
from tests.test_serve import events, new_session, run_turn
from tests.test_serve_agentic import _slow, _watch

__all__ = ["provider", "pushes", "start"]  # fixtures

MAIN = "## You are an orchestrator"  # in the orchestrator's system prompt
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


def silent() -> list[Any]:
    return text_turn("[SILENT]")


def started_id(request: dict[str, Any]) -> str:
    """The id of the session the orchestrator started, from its tool's result in the request
    (a scripted turn runs inside the daemon: it cannot ask the API)."""
    found = re.search(r'Started the session "[^"]*" \(([^)]+)\)', str(request["messages"]))
    assert found, "no session was started"
    return found.group(1)


def made(api) -> list[dict[str, Any]]:
    """The sessions the orchestrators made, as each says of itself: they are in no list."""
    found = []
    for one in api.get("/v1/orchestrators").json()["orchestrators"]:
        panel = api.get(f"/v1/orchestrators/{one['id']}/sessions").json()
        for state in ("waiting", "working", "idle", "resolved"):
            found += [api.get(f"/v1/sessions/{e['id']}").json() for e in panel[state]]
    return found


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
        for message in reversed(request["messages"]):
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


def test_it_keeps_the_name_the_owner_gave_it(start, provider):
    api = start()
    main = main_id(api, "Lighthouse")
    provider.turns = [text_turn("Hi.")]
    run_turn(api, main, "write me a poem about the sea and the old lighthouse keeper")
    assert api.get(f"/v1/sessions/{main}").json()["title"] == "Lighthouse"  # the model never
    renamed = api.post(f"/v1/sessions/{main}/title", json={"title": " The  tower "})
    assert renamed.status_code == 200 and renamed.json()["title"] == "The tower"
    assert api.get(f"/v1/orchestrators/{main}").json()["name"] == "The tower"
    api = start('\n[agents.gary]\nname = "Alfred"\n')
    assert api.get(f"/v1/sessions/{main}").json()["title"] == "The tower"


def test_it_sees_its_sessions_and_gives_new_work_to_one_it_has(api, provider, routed):
    """With every message it gets the list of them, for its eyes only, and send takes a title."""
    send = tool_turn(
        ("s2", "sessions", {"action": "send", "session": "login page", "message": "Make it blue"})
    )
    routed[MAIN] += [start_call("Login page", "Fix the button"), text_turn("On it.")]
    routed[MAIN] += [text_turn("Fixed."), send, text_turn("Sent."), text_turn("Blue now.")]
    routed[MADE] += [text_turn("Fixed it."), text_turn("It is blue.")]
    main = main_id(api)
    run_turn(api, main, "fix the login button")
    session = one_made(api)["id"]
    reported(api, main)
    run_turn(api, main, "make it blue")
    reported(api, main, 2)
    assert [m["id"] for m in made(api)] == [session]  # the same one, not a second
    asked = [str(r["messages"]) for r in provider.requests if MAIN in str(r["system"])]
    assert "You have none yet" in asked[0]
    lines = [x for x in asked[-1].split("\\n") if x.startswith(f'- {session} "Login page"')]
    assert "you gave it: Fix the button; Make it blue" in lines[-1]
    # nobody else sees that list: not the clients, not a search
    assert "[Your sessions]" not in str(messages(api, main))
    found = api.get("/v1/sessions?q=gave").json()["sessions"]
    assert main not in [s["id"] for s in found]


def test_a_second_session_with_the_same_title_is_not_made(api, provider, routed):
    routed[MAIN] += [start_call("Servers"), text_turn("On it."), text_turn("Done.")]
    again = tool_turn(
        ("s9", "sessions", {"action": "start", "title": "servers", "message": "check the disks"})
    )
    routed[MAIN] += [again, text_turn("I have one.")]
    routed[MADE] += [text_turn("All well.")]
    main = main_id(api)
    run_turn(api, main, "check the servers")
    session = one_made(api)["id"]
    reported(api, main)
    run_turn(api, main, "and the disks")
    assert session in tool_result(provider, "s9") and "send" in tool_result(provider, "s9")
    assert len(made(api)) == 1


def test_the_orchestrator_has_no_working_tools(api, provider):
    provider.turns = [text_turn("Hi."), text_turn("Hello.")]
    main = main_id(api)
    run_turn(api, main, "hello")
    tools = {t["name"] for t in provider.requests[-1]["tools"]}
    assert "sessions" in tools and "jobs" in tools and "todo" in tools
    assert not tools & {*WORK_TOOLS, "read_file", "search_files"}  # it does not even read
    assert not any(n.startswith("mcp_") for n in tools)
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
    assert session["running"] and session["orchestrator_ref"] == {"id": main, "name": "Gary"}
    assert listed(api) == []  # it lives only with its orchestrator
    chat = api.get(f"/v1/sessions/{new_session(api)}").json()  # the owner's own say so too
    assert chat["made_by"] == "owner" and chat["orchestrator_ref"] is None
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


def test_each_report_carries_its_own_turns_answer(api, routed, provider, monkeypatch):
    """Two turns of one session that end before the orchestrator is told: two answers, and the
    owner's words with his own only."""
    routed[MAIN] += [start_call(), text_turn("On it."), silent(), silent()]
    routed[MADE] += [text_turn("First answer."), text_turn("Second answer.")]
    main = main_id(api)
    monkeypatch.setattr(gary.orchestration, "REPORT_WAIT", 2.0)
    run_turn(api, main, "build it")
    session = one_made(api)["id"]
    eventually(lambda: idle(api, session))
    run_turn(api, session, "and in blue")
    note = text(reported(api, main)[0])
    first, second = note.split("\n\n## ")[1:]
    assert "First answer." in first and "It answered your message." in first
    assert "Second answer." in second and "Their words: and in blue" in second
    assert "and in blue" not in first and "First answer." not in second


def test_over_the_cap_reports_go_with_the_owners_next_message(api, routed, provider, monkeypatch):
    monkeypatch.setattr("gary.processes.ProcessRegistry.may_notify", lambda *a, **k: False)
    routed[MAIN] += [start_call(), text_turn("On it."), text_turn("It is built.")]
    routed[MADE] += [text_turn("Built it.")]
    main = main_id(api)
    run_turn(api, main, "build it")
    session = one_made(api)["id"]
    eventually(lambda: idle(api, session))
    time.sleep(1)
    assert len(users(api, main)) == 1  # no turn of its own
    run_turn(api, main, "how is it going?")
    said = text(users(api, main)[-1])
    assert "Built it." in said and "how is it going?" in said


def test_a_message_sent_while_the_session_is_compacted_goes_after_it(
    api, routed, provider, monkeypatch
):
    """The turn that lets a queued message go is not the only thing it waits for."""
    routed[MAIN] += [start_call(), text_turn("On it."), silent()]
    routed[MADE] += [text_turn("Built it."), text_turn("Docs too.")]
    main = main_id(api)
    run_turn(api, main, "build it")
    reported(api, main)
    session = one_made(api)["id"]
    from gary.agent.compacting import CompactionTracker

    held = {session}
    active = CompactionTracker.active
    monkeypatch.setattr(
        CompactionTracker, "active", lambda self, sid: sid in held or active(self, sid)
    )
    routed[MAIN] += [
        tool_turn(("s2", "sessions", {"action": "send", "session": session, "message": "docs"})),
        text_turn("Asked."),
        silent(),
    ]
    run_turn(api, main, "docs too")
    assert "Queued for" in tool_result(provider, "s2")
    held.clear()
    api.post(f"/v1/sessions/{session}/compact")  # one that ends (here with nothing to do)
    reported(api, main, 2)
    assert [text(m) for m in users(api, session)] == ["build the thing", "docs"]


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


def test_an_approval_answered_before_it_is_told_is_no_news(
    api, routed, provider, tmp_path, monkeypatch
):
    monkeypatch.setattr(gary.orchestration, "REPORT_WAIT", 2.0)
    (tmp_path / "old").mkdir()
    routed[MAIN] += [start_call(cwd=str(tmp_path)), text_turn("On it."), text_turn("Cleaned.")]
    routed[MADE] += [
        tool_turn(("t1", "terminal", {"command": "rm -rf old && sleep 1.5"})),
        [_slow(1.5), *text_turn("Deleted.")],
    ]
    main = main_id(api)
    run_turn(api, main, "clean up")
    session = one_made(api)["id"]
    panel = lambda: api.get("/v1/orchestrator/sessions").json()  # noqa: E731
    eventually(lambda: panel()["waiting"], 10)
    ok = api.post(f"/v1/sessions/{session}/approvals/t1", json={"approved": True})
    assert ok.status_code == 200
    assert panel()["waiting"] == [] and panel()["working"][0]["id"] == session
    note = text(reported(api, main)[0])
    assert "waits for the user" not in note and "Deleted." in note
    assert len(reported(api, main)) == 1


def test_a_question_there_is_told_and_answered_there(api, routed):
    routed[MAIN] += [start_call(), text_turn("On it."), text_turn("It asks which."), silent()]
    routed[MADE] += [
        tool_turn(("q1", "clarify", {"question": "Blue or red?", "choices": ["Blue", "Red"]})),
        text_turn("Blue it is."),
    ]
    main = main_id(api)
    run_turn(api, main, "paint it")
    note = text(reported(api, main)[0])
    assert "It asks the user: Blue or red?" in note
    session = one_made(api)["id"]
    waiting = api.get("/v1/orchestrator/sessions").json()["waiting"]
    assert waiting[0]["waiting_on"] == "question" and "Blue or red?" in waiting[0]["status"]
    ok = api.post(f"/v1/sessions/{session}/questions/q1", json={"answer": "Blue"})
    assert ok.status_code == 200
    assert "Blue it is." in text(reported(api, main, 2)[-1])


# what the orchestrator may do, and the trust check ------------------------------------------------


def test_the_agents_it_can_start_are_named_in_its_prompt(start, provider, routed):
    api = start('\n[agents.coder]\nname = "Ada"\n')
    routed[MAIN] += [start_call(agent="Ada"), text_turn("Ada has it."), silent()]
    routed[MADE] += [text_turn("Done.")]
    main = main_id(api)
    run_turn(api, main, "let Ada build it")
    system = str(provider.requests[0]["system"])
    assert "- gary: Gary" in system and "- coder: Ada" in system
    assert one_made(api)["agent"] == "coder"  # the name does as well as the id
    reported(api, main)
    # another agent there after a restart: the prompt is written again
    api = start('\n[agents.writer]\nname = "Bo"\n')
    routed[MAIN] += [start_call(agent="nobody"), text_turn("There is no such agent.")]
    run_turn(api, main, "let nobody do it")
    assert "- writer: Bo" in str(provider.requests[-1]["system"])
    assert "Agents: gary, writer" in tool_result(provider, "s1")


def test_a_spoken_turn_there_hands_work_to_a_session(api, routed, provider):
    """Voice may only read by default: the hand-over is the way to work, here with sessions."""
    routed[MAIN] += [start_call(), text_turn("I handed it over."), silent()]
    routed[MADE] += [text_turn("Done.")]
    main = main_id(api)
    with api.stream(
        "POST", f"/v1/sessions/{main}/turns", json={"text": "build it", "voice": True}
    ) as r:
        assert list(events(r))[-1]["type"] == "stream_end"
    assert tool_result(provider, "s1").startswith("Started the session")
    asked = str(provider.requests[0]["messages"])
    assert "sessions tool" in asked and "call delegate" not in asked
    reported(api, main)


def test_outside_content_follows_into_the_session_and_back(home, start, routed, provider):
    """What the orchestrator writes after outside content is not the owner's words and does not
    wash it clean: every later turn there is checked, and its answer comes back as data."""
    api = start()
    provider.turns = [text_turn("Hi.")]
    routed[MAIN] += [start_call(), text_turn("On it."), silent()]
    routed[MADE] += [text_turn("Read it."), text_turn("Fine.")]
    main = main_id(api)
    store = Store(home / "gary.db")
    try:
        # a job's result there, from a turn before this one
        store.add_message(
            main, "user", [{"type": "text", "text": "[Gary note] a job"}], meta={"outside": True}
        )
        store.add_message(main, "assistant", [{"type": "text", "text": "Seen."}])
        run_turn(api, main, "go on")
        session = one_made(api)["id"]
        note = reported(api, main)[0]
        assert users(api, session)[0]["meta"] == {"from": "orchestrator", "outside": True}
        assert store.came_from_outside(session)
        assert "<untrusted_data" in text(note) and note["meta"]["outside"] is True
        # the check there sees the owner's own words from the orchestrator, never its words
        words = [w["text"] for w in store.owner_words(session)]
        assert words == ["go on"]
        mine = new_session(api)
        run_turn(api, mine, "hello")
        assert not store.came_from_outside(mine)
        assert [w["text"] for w in store.owner_words(mine)] == ["hello"]
    finally:
        store.close()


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
    assert set(working) == {"waiting", "working", "idle", "resolved", "artifacts"}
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
    assert hello and set(hello[0]["sessions"]) == {
        "waiting",
        "working",
        "idle",
        "resolved",
        "artifacts",
    }
    stop.set()
    watcher_api.close()


def test_the_panel_shows_plain_text_and_says_when_a_session_failed(api, routed):
    from gary.providers.base import ProviderError

    routed[MAIN] += [start_call(), text_turn("On it."), text_turn("Seen.")]
    routed[MADE] += [
        text_turn("**Works again.** The `disk` was renamed."),
        [ProviderError("no credit left")],
        text_turn("Fine now."),
    ]
    main = main_id(api)
    run_turn(api, main, "build")

    def status() -> str:
        panel = api.get("/v1/orchestrator/sessions").json()
        found = panel["waiting"] or panel["idle"]
        return found[0]["status"] if found else ""

    eventually(lambda: status() == "Works again. The disk was renamed.")
    session = one_made(api)["id"]
    routed[MAIN] += [text_turn("Seen."), text_turn("Seen.")]
    run_turn(api, session, "and now?")
    eventually(lambda: status() == "Failed: no credit left")
    failed = api.get("/v1/orchestrator/sessions").json()["waiting"][0]  # until he has seen it
    assert failed["waiting_on"] is None and failed["unread_error"] is True
    api.post(f"/v1/sessions/{session}/seen")
    assert api.get("/v1/orchestrator/sessions").json()["waiting"] == []
    assert status() == "Failed: no credit left"  # seen, and still what happened
    run_turn(api, session, "again")
    eventually(lambda: status() == "Fine now.")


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
    assert note.count("## Build it") == 1  # told once, not as stopped too
    detail = api.get(f"/v1/sessions/{session}").json()
    assert detail["made_by"] == "orchestrator" and not detail["running"]
    panel = api.get("/v1/orchestrator/sessions").json()
    assert panel["waiting"][0]["status"] == "Cut off by a restart"


def test_a_restart_in_the_turn_that_tells_loses_no_report(start, home, provider, routed):
    api = start()
    routed[MAIN] += [start_call(), text_turn("On it."), [_slow(30), *text_turn("never")]]
    routed[MADE] += [text_turn("Built it.")]
    main = main_id(api)
    run_turn(api, main, "build")
    eventually(lambda: len(users(api, main)) == 2)  # the report's turn runs
    start.stop()
    routed[MAIN] += [text_turn("It is built.")]
    api = start()
    notes = reported(api, main, 2)
    assert "Built it." in text(notes[-1])
    assert messages(api, main)[-1]["content"][0]["text"] == "It is built."


def test_what_waits_while_it_is_hidden_is_told_when_it_is_shown(api, routed):
    routed[MAIN] += [start_call(), text_turn("On it."), text_turn("It is built.")]
    routed[MADE] += [[_slow(1.0), *text_turn("Built it.")]]
    main = main_id(api)
    run_turn(api, main, "build")
    session = made(api)[0]["id"]
    api.patch("/v1/config", json={"orchestrator": {"enabled": False}})
    assert listed(api) == []
    eventually(lambda: idle(api, session))
    time.sleep(1)
    assert len(users(api, main)) == 1
    api.patch("/v1/config", json={"orchestrator": {"enabled": True}})
    assert "Built it." in text(reported(api, main)[0])


def test_a_report_it_could_not_read_leaves_the_chat_unread(api, routed):
    from gary.providers.base import ProviderError

    routed[MAIN] += [start_call(), text_turn("On it."), [ProviderError("no credit left")]]
    routed[MADE] += [text_turn("Built it.")]
    main = main_id(api)
    run_turn(api, main, "build it")
    assert "Built it." in text(reported(api, main)[0])
    eventually(lambda: api.get(f"/v1/sessions/{main}").json()["unread"])


# memory and learning ------------------------------------------------------------------------------


def test_only_the_orchestrator_has_memory(start, home, provider, routed, monkeypatch):
    """What its sessions need it tells them; what they reported is saved once, by it."""
    from types import SimpleNamespace

    from gary.learning.dream import session_lines
    from gary.runtime import Runtime

    said: list[str] = []

    class Memory:
        settings = SimpleNamespace(recall_timeout_ms=0, auto_retain=True)

        def retain_turn(self, session_id, text, answer, speaker="User") -> None:
            said.append(f"{speaker}: {text} => {answer}")

        def prompt_section(self) -> str:
            return "## Memory\nYou have one."

        def gary_tools(self) -> list[Any]:
            return [recall]

        def __getattr__(self, name: str) -> Any:
            return lambda *a, **k: None

    async def nothing(args: dict[str, Any], ctx: Any) -> ToolResult:
        return ToolResult("nothing")

    recall = Tool("memory_recall", "test", {"type": "object", "properties": {}}, nothing)
    built, one = Runtime._build_agents, Memory()

    def with_memory(self) -> None:
        self.memory = one
        if self.tools.get("memory_recall") is None:
            self.tools.register(recall)
        self.agent.memory = one
        built(self)
        self.agent.prompt_sections = [one.prompt_section()]
        for agent in (self.orchestrator_agent, *self.agents.values()):
            agent.prompt_sections = [one.prompt_section()]

    monkeypatch.setattr(Runtime, "_build_agents", with_memory)
    api = start()
    routed[MAIN] += [start_call(), text_turn("On it."), text_turn("It is built.")]
    routed[MADE] += [text_turn("Built it."), text_turn("Blue now.")]
    main = main_id(api)
    run_turn(api, main, "build it")
    reported(api, main)
    session = one_made(api)["id"]
    run_turn(api, session, "make it blue")
    # its own turns, and what came back; nothing from the session itself, whoever wrote there
    eventually(lambda: len(said) >= 2)
    assert said[0] == "User: build it => On it."
    assert said[1] == (
        "Sessions of the user's agent reported (not the user): "
        '"Build it" (done): Built it. => It is built.'
    )
    assert not any("build the thing" in x or x.startswith("User: make it blue") for x in said)
    asked = [(str(r["system"]), {t["name"] for t in r["tools"]}) for r in provider.requests]
    main_asked = [a for a in asked if MAIN in a[0]]
    made_asked = [a for a in asked if MADE in a[0]]
    assert all("## Memory" in s and "memory_recall" in t for s, t in main_asked)
    assert made_asked and not any("## Memory" in s or "memory_recall" in t for s, t in made_asked)
    assert all("terminal" in t for _, t in made_asked)  # only that is gone
    run_turn(api, new_session(api), "hello")  # an ordinary chat has it as before
    assert "memory_recall" in {t["name"] for t in provider.requests[-1]["tools"]}
    store = Store(home / "gary.db")
    try:
        lines = session_lines(store, store.get_session(session), 0, time.time() + 1)
    finally:
        store.close()
    assert lines[0].startswith("[orchestrator, not the user msg ") and "build the thing" in lines[0]
    assert any(ln.startswith("[user msg ") and "make it blue" in ln for ln in lines)


# the terminal ------------------------------------------------------------------------------------


def draw(api, home, session: str, *, say: str = "") -> str:
    """What ``gary chat`` prints of a turn in a session: its own (``say``) or the latest there."""
    import asyncio
    import io

    from gary.cli.backend import RemoteBackend
    from gary.cli.chat import Console, render_turn
    from gary.config import load_config

    async def go() -> str:
        out = io.StringIO()
        token = api.headers["authorization"].removeprefix("Bearer ")
        backend = RemoteBackend(load_config(home), str(api.base_url).rstrip("/"), token)
        try:
            stream = None if say else backend.attach_turn(session)
            console = Console(out, out, color=False)
            await render_turn(backend, session, say, console, interactive=False, stream=stream)
            return out.getvalue()
        finally:
            await backend.aclose()

    return asyncio.run(go())


def test_the_terminal_shows_the_calls_the_reports_and_who_wrote(
    api, home, routed, provider, monkeypatch, capsys
):
    from gary.cli.main import main as gary

    routed[MAIN] += [start_call(), text_turn("On it."), text_turn("It is built.")]
    routed[MADE] += [text_turn("Built it.")]
    main = main_id(api)
    shown = draw(api, home, main, say="build it")
    assert 'sessions  start "Build it": build the thing' in shown
    session = one_made(api)["id"]
    assert f'Started the session "Build it" ({session}) with' in shown
    reported(api, main)
    # the turn the orchestrator started there, and the one its answer started here
    assert "Gary (orchestrator) > build the thing" in draw(api, home, session)
    assert "Sessions reported: Build it (done)" in draw(api, home, main)
    # a list and a transcript in the terminal tell them apart too
    monkeypatch.setenv("GARY_HOME", str(home))
    capsys.readouterr()
    assert gary(["sessions"]) == 0
    assert "Build it" not in capsys.readouterr().out
    assert gary(["sessions", "show", session]) == 0
    assert "Gary (orchestrator)> build the thing" in capsys.readouterr().out


def test_the_terminal_says_what_came_back():
    from gary.agent.events import FromOrchestrator, SessionsReported, from_wire, to_wire
    from gary.cli.chat import from_orchestrator_text, sessions_reported_text

    rows = [
        {"title": "One", "kind": "ended", "state": "done", "by": "owner"},
        {"title": "Two", "kind": "waits", "state": "waits", "by": ""},
        {"title": "Three", "kind": "restarted", "state": "stopped", "by": "orchestrator"},
        {"title": "", "kind": "ended", "state": "failed", "by": "orchestrator"},
    ]
    event = SessionsReported(rows)
    assert from_wire(to_wire(event)) == event
    assert sessions_reported_text(event) == (
        "Sessions reported: One (done, your message), Two (waits for you), "
        "Three (cut off by a restart), (untitled) (failed)"
    )
    wrote = FromOrchestrator("Gary", "x" * 3000)
    assert from_wire(to_wire(wrote)) == wrote
    assert from_orchestrator_text(wrote).startswith("Gary (orchestrator) > xxx")
    assert len(from_orchestrator_text(wrote)) < 2100
    # the styled chat draws both
    from tests.test_rolig import Stage

    styled = Stage()
    styled.console.from_orchestrator(FromOrchestrator("Gary", "build the thing"))
    styled.console.sessions_reported(SessionsReported(rows[:1]))
    assert "Gary (orchestrator) > build the thing" in styled.screen.written
    assert "One (done, your message)" in styled.screen.written


# what the database keeps ------------------------------------------------------------------------


def test_the_marks_live_in_tables_of_their_own(home, provider):
    store = Store(home / "gary.db")
    columns = {r[1] for r in store.conn.execute("PRAGMA table_info(sessions)")}
    assert "made_by" not in columns
    row = store.create_orchestrator(name="App", model="fake/fake-1", profile="default")
    session = store.create_session(model="fake/fake-1")
    store.mark_made(session.id, row.id)
    assert store.made_by([session.id, "nope"]) == {session.id: (row.id, "App")}
    store.queue_send(session.id, "hello", tainted=True)
    assert store.queued_sends() == {session.id: 1}
    assert store.take_send(session.id) == ("hello", True) and store.take_send(session.id) is None
    store.delete_session(session.id)
    assert store.made_by([session.id]) == {}
    store.close()
