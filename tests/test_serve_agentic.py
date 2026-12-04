"""The agentic round over the daemon's API: questions, background processes and notify turns,
subagents followed live, and the session watch stream."""

from __future__ import annotations

import contextlib
import json
import threading
import time
from typing import Any

import httpx2

from tests import test_serve as base
from tests.conftest import text_turn, tool_turn
from tests.test_serve import events, new_session

# The real daemon and a client for it, shared with test_serve.
provider = base.provider
daemon = base.daemon
api = base.api


def _slow(seconds: float):
    import asyncio

    async def wait() -> None:
        await asyncio.sleep(seconds)

    return wait


def test_api_level_8(api):
    assert api.get("/v1/health").json()["api"] >= 8


def test_a_question_is_answered_over_the_api(api, provider):
    provider.turns = [
        tool_turn(("q1", "clarify", {"question": "Which colour?", "choices": ["red", "blue"]})),
        text_turn("Blue."),
    ]
    session = new_session(api)
    seen: list[dict[str, Any]] = []
    with api.stream("POST", f"/v1/sessions/{session}/turns", json={"text": "paint"}) as r:
        for event in events(r):
            seen.append(event)
            if event["type"] == "clarify_needed":
                assert event["choices"] == ["red", "blue"]
                assert (
                    api.post(f"/v1/sessions/{session}/questions/nope", json={}).status_code == 404
                )
                bad = api.post(f"/v1/sessions/{session}/questions/q1", json={"answer": 3})
                assert bad.status_code == 400
                ok = api.post(f"/v1/sessions/{session}/questions/q1", json={"answer": "blue"})
                assert ok.status_code == 200
                again = api.post(f"/v1/sessions/{session}/questions/q1", json={"answer": "red"})
                assert again.status_code == 404  # the first answer won
    assert seen[-1]["type"] == "stream_end"
    sent = provider.requests[1]["messages"][-1]["content"][0]["content"]
    assert sent == "The user answered: blue"


def test_background_processes_are_listed_read_and_stopped(api, provider, tmp_path):
    provider.turns = [
        tool_turn(("c1", "terminal", {"command": "echo up; sleep 60", "background": True})),
        text_turn("Started."),
    ]
    session = new_session(api)
    with api.stream(
        "POST", f"/v1/sessions/{session}/turns", json={"text": "serve", "cwd": str(tmp_path)}
    ) as r:
        list(events(r))
    listed = api.get(f"/v1/sessions/{session}/processes").json()["processes"]
    assert [(p["id"], p["state"]) for p in listed] == [("p1", "running")]
    one = api.get(f"/v1/sessions/{session}/processes/p1?tail=100").json()
    assert "up" in one["tail"]
    assert api.get(f"/v1/sessions/{session}").json()["processes"][0]["id"] == "p1"
    other = new_session(api)
    assert api.get(f"/v1/sessions/{other}/processes/p1").status_code == 404
    stopped = api.post(f"/v1/sessions/{session}/processes/p1/kill").json()
    assert stopped["state"] == "killed"


def _watch(client: httpx2.Client, session: str, seen: list[dict[str, Any]], stop: threading.Event):
    def run() -> None:
        with (
            contextlib.suppress(httpx2.HTTPError),
            client.stream("GET", f"/v1/sessions/{session}/watch", timeout=30) as r,
        ):
            for line in r.iter_lines():
                if line.startswith("data:"):
                    seen.append(json.loads(line[5:]))
                if stop.is_set():
                    return

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def test_a_process_that_ends_while_the_session_is_idle_starts_a_notify_turn(
    api, provider, daemon, home, tmp_path
):
    provider.turns = [
        tool_turn(
            (
                "c1",
                "terminal",
                {"command": "sleep 2.5; echo built; exit 2", "background": True, "notify": True},
            )
        ),
        text_turn("Building in the background."),
        text_turn("The build failed with 2."),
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
    with api.stream(
        "POST", f"/v1/sessions/{session}/turns", json={"text": "build", "cwd": str(tmp_path)}
    ) as r:
        list(events(r))
    deadline = time.time() + 15
    while time.time() < deadline and not any(e.get("source") == "notify" for e in seen):
        time.sleep(0.2)
    kinds = [(e["type"], e.get("source")) for e in seen]
    assert kinds[0][0] == "hello" and ("turn_started", "notify") in kinds
    assert any(e["type"] == "processes" for e in seen)
    with api.stream("GET", f"/v1/sessions/{session}/events") as r:
        replay = list(events(r))
    assert replay[0]["type"] == "process_note" and replay[0]["exit_code"] == 2
    assert replay[-1]["type"] == "stream_end"
    stored = api.get(f"/v1/sessions/{session}?messages=1").json()["messages"]
    assert stored[-2]["content"][0]["text"].startswith("[Gary note] Background process p1")
    stop.set()
    watcher.close()


def test_a_subagent_is_followed_live_and_its_approval_goes_through_the_parent(
    api, provider, tmp_path
):
    target = tmp_path / "scratch"
    target.mkdir()
    provider.turns = [
        tool_turn(("d1", "delegate", {"tasks": [{"goal": "wipe scratch", "name": "wiper"}]})),
        tool_turn(("a1", "terminal", {"command": f"rm -rf {target}"})),
        [_slow(0.5), *text_turn("Wiped it.")],
        text_turn("The subagent wiped it."),
    ]
    session = new_session(api)
    seen: list[dict[str, Any]] = []
    child = None
    with api.stream(
        "POST", f"/v1/sessions/{session}/turns", json={"text": "go", "cwd": str(tmp_path)}
    ) as r:
        for event in events(r):
            seen.append(event)
            if event["type"] == "subagent_started":
                child = event["child_id"]
                detail = api.get(f"/v1/sessions/{session}").json()
                assert detail["children"][0]["id"] == child
                assert detail["children"][0]["run_state"] == "running"
                assert api.get(f"/v1/sessions/{child}").json()["running"] is True
            if event["type"] == "approval_needed":
                assert event["child"] == "wiper" and event["child_id"] == child
                answer = api.post(
                    f"/v1/sessions/{session}/approvals/{event['id']}", json={"approved": True}
                )
                assert answer.status_code == 200
    kinds = [e["type"] for e in seen]
    assert "subagent_finished" in kinds and kinds[-1] == "stream_end"
    assert not target.exists()
    assert child is not None
    with api.stream("GET", f"/v1/sessions/{child}/events") as r:
        child_events = [e["type"] for e in events(r)]
    assert "tool_started" in child_events and child_events[-1] == "stream_end"
    assert api.get(f"/v1/sessions/{child}").json()["run_state"] == "done"
    listed = [s["id"] for s in api.get("/v1/sessions").json()["sessions"]]
    assert child not in listed


def test_two_subagents_asking_under_the_same_call_id_are_answered_one_by_one(
    api, provider, tmp_path
):
    """A backend that repeats tool-call ids: each waiting card still has its own answer."""
    a, b = tmp_path / "build-a", tmp_path / "build-b"
    a.mkdir()
    b.mkdir()
    tasks = [{"goal": "wipe a", "name": "one"}, {"goal": "wipe b", "name": "two"}]
    provider.turns = [
        tool_turn(("d1", "delegate", {"tasks": tasks})),
        tool_turn(("call_0", "terminal", {"command": f"rm -rf {a}"})),
        tool_turn(("call_0", "terminal", {"command": f"rm -rf {b}"})),
        text_turn("Done."),
        text_turn("Done."),
        text_turn("Both reported."),
    ]
    session = new_session(api)
    asked: list[dict[str, Any]] = []
    with api.stream(
        "POST", f"/v1/sessions/{session}/turns", json={"text": "go", "cwd": str(tmp_path)}
    ) as r:
        for event in events(r):
            if event["type"] != "approval_needed":
                continue
            asked.append(event)
            if len(asked) < 2:
                continue
            first, second = asked
            assert first["id"] != second["id"]
            assert first["child_id"] != second["child_id"]
            url = f"/v1/sessions/{session}/approvals/"
            assert api.post(url + first["id"], json={"approved": True}).status_code == 200
            assert api.post(url + first["id"], json={"approved": True}).status_code == 404
            assert api.post(url + second["id"], json={"approved": False}).status_code == 200
    assert len(asked) == 2
    # the card that was approved is the call that ran, and only that one
    approved, denied = (a, b) if str(a) in asked[0]["summary"] else (b, a)
    assert not approved.exists() and denied.exists()
