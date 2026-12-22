"""Many orchestrators (docs/design/orchestrator.md, API 40), over the daemon's API with the fake
provider: the routes and their shapes, the settings and what they do, two at work at once that know
nothing of each other, resolved sessions, archive and delete, a restart, the upgrade of the one that
was there before, and the way back to an older Gary."""

from __future__ import annotations

import re
import time
from typing import Any

import pytest

import gary.orchestration
from gary.store import Store
from tests.conftest import text_turn, tool_turn
from tests.test_compacting import Gate, eventually
from tests.test_orchestration import idle, reported, start_call, tool_result, users
from tests.test_orchestrator import (  # noqa: F401
    add_job,
    listed,
    messages,
    provider,
    pushes,
    run_job,
    start,
    text,
)
from tests.test_serve import new_session, run_turn
from tests.test_serve_agentic import _last_answer, _slow

OBJECT = {
    "id",
    "name",
    "archived",
    "instructions",
    "folder",
    "session_model",
    "session_effort",
    "model",
    "effort",
    "counts",
    "unread",
    "unread_error",
    "running",
    "waiting_on",
    "last_activity",
    "status",
    "created_at",
}
ENTRY = {
    "id",
    "title",
    "agent",
    "model",
    "made_by",
    "state",
    "waiting_on",
    "status",
    "last_activity",
    "queued",
    "unread",
    "unread_error",
    "resolved_by",
}
NONE = {"waiting": 0, "working": 0, "idle": 0, "resolved": 0}


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(gary.orchestration, "REPORT_WAIT", 0.3)
    monkeypatch.setattr(gary.orchestration, "PANEL_WAIT", 0.05)


@pytest.fixture
def api(start):  # noqa: F811
    return start()


def main_of(name: str) -> str:
    """In an orchestrator's system prompt, and in no other."""
    return f'This chat is the orchestrator "{name}"'


def made_of(name: str) -> str:
    """In the system prompt of the sessions it made."""
    return f'The orchestrator "{name}" started this session'


def create(api, name: str, **settings: Any) -> str:
    made = api.post("/v1/orchestrators", json={"name": name, **settings})
    assert made.status_code == 201, made.text
    return made.json()["id"]


def two(api, provider) -> tuple[str, str]:  # noqa: F811
    provider.routes = {k: [] for n in ("App", "Site") for k in (main_of(n), made_of(n))}
    return create(api, "App"), create(api, "Site")


def panel(api, main: str) -> dict[str, list[dict[str, Any]]]:
    return api.get(f"/v1/orchestrators/{main}/sessions").json()


def sessions(api, main: str) -> list[dict[str, Any]]:
    found = panel(api, main)
    return [e for state in ("waiting", "working", "idle", "resolved") for e in found[state]]


def work(api, provider, name: str, main: str, title: str, answer: str) -> str:  # noqa: F811
    """One session of the orchestrator ``name`` that has answered, and its report told."""
    provider.routes[main_of(name)] += [
        start_call(title),
        text_turn("On it."),
        text_turn("Told."),
    ]
    provider.routes[made_of(name)] += [text_turn(answer)]
    before = len([m for m in users(api, main) if "Your sessions reported" in text(m)])
    known = {e["id"] for e in sessions(api, main)}
    run_turn(api, main, "do it")
    reported(api, main, before + 1)
    return next(e["id"] for e in sessions(api, main) if e["id"] not in known)


# the routes ---------------------------------------------------------------------------------------


def test_the_list_the_object_and_its_settings(api, provider, tmp_path):  # noqa: F811
    folder = tmp_path / "app"
    folder.mkdir()
    made = api.post(
        "/v1/orchestrators",
        json={
            "name": "  Lamp   app ",
            "instructions": "Use tabs.",
            "folder": str(folder),
            "session_model": "fake/small",
            "session_effort": "low",
            "model": "fake/big",
            "effort": "high",
        },
    )
    assert made.status_code == 201
    one = made.json()
    assert set(one) == OBJECT
    assert one["name"] == "Lamp app" and one["archived"] is False
    assert one["instructions"] == "Use tabs." and one["folder"] == str(folder)
    assert (one["session_model"], one["session_effort"]) == ("fake/small", "low")
    assert (one["model"], one["effort"]) == ("fake/big", "high")
    assert one["counts"] == NONE and one["running"] is False and one["status"] == ""
    assert one["waiting_on"] is None and one["unread"] is one["unread_error"] is False
    assert api.get(f"/v1/orchestrators/{one['id']}").json() == one

    plain = api.post("/v1/orchestrators", json={"name": "Plain"}).json()
    assert (plain["session_model"], plain["session_effort"], plain["folder"]) == (None,) * 3
    assert plain["instructions"] == "" and plain["model"] == "fake/fake-1"
    # the last active first
    provider.turns = [text_turn("**Hello** there.\nMore.")]
    run_turn(api, one["id"], "hi")
    found = api.get("/v1/orchestrators").json()["orchestrators"]
    assert [o["name"] for o in found] == ["Lamp app", "Plain"]
    assert found[0]["status"] == "Hello there." and found[0]["unread"] is True

    url = f"/v1/orchestrators/{plain['id']}"
    changed = api.patch(url, json={"name": "Renamed", "session_model": "fake/x", "folder": None})
    assert changed.status_code == 200 and changed.json()["name"] == "Renamed"
    assert changed.json()["session_model"] == "fake/x"
    assert api.get(f"/v1/sessions/{plain['id']}").json()["title"] == "Renamed"
    back = api.patch(url, json={"session_model": None, "model": None, "effort": None}).json()
    assert back["session_model"] is None and back["effort"] is None
    assert back["model"] == "fake/fake-1"
    assert api.patch(url, json={"name": "RENAMED"}).json()["name"] == "RENAMED"  # its own


@pytest.mark.parametrize(
    ("body", "status", "says"),
    [
        ({}, 400, "name"),
        ({"name": "  "}, 400, "name"),
        ({"name": 3}, 400, "name"),
        ({"name": "x" * 81}, 400, "longer than 80"),
        ({"name": "Inbox"}, 400, "jobs use that word"),
        ({"name": "app"}, 409, "already an orchestrator named 'App'"),
        ({"name": "B", "folder": "/nope/nowhere"}, 400, "is not a folder"),
        ({"name": "B", "folder": "code"}, 400, "absolute path"),
        ({"name": "B", "instructions": "x" * 16_001}, 400, "16000"),
        ({"name": "B", "instructions": 5}, 400, "text"),
        ({"name": "B", "session_model": "nowhere/x"}, 400, "nowhere"),
        ({"name": "B", "model": "x"}, 400, "x"),
        ({"name": "B", "session_effort": "huge"}, 400, "session_effort must be one of"),
        ({"name": "B", "colour": "red"}, 400, "unknown settings: colour"),
        ({"name": "B", "archived": True}, 400, "unknown settings: archived"),
    ],
)
def test_a_setting_that_cannot_be_says_why(api, body, status, says):
    create(api, "App")
    answer = api.post("/v1/orchestrators", json=body)
    assert answer.status_code == status and says in answer.json()["error"]
    if "name" not in body or status == 409:
        return
    other = create(api, "Other")
    if body["name"] != "B":
        answer = api.patch(f"/v1/orchestrators/{other}", json={"name": body["name"]})
        assert answer.status_code == status and says in answer.json()["error"]
    one = api.get(f"/v1/orchestrators/{other}").json()
    assert one["name"] == "Other"  # nothing was changed


def test_the_limits_themselves_are_allowed(api):
    one = create(api, "x" * 80, instructions="y" * 16_000)
    assert len(api.get(f"/v1/orchestrators/{one}").json()["instructions"]) == 16_000


def test_what_is_not_there_and_what_an_older_app_gets(api, provider):  # noqa: F811
    chat = new_session(api)
    assert api.get("/v1/orchestrators/nope").status_code == 404
    assert api.get(f"/v1/orchestrators/{chat}").status_code == 404
    assert api.put("/v1/orchestrators").status_code in (404, 405)
    assert api.post("/v1/orchestrator").status_code == 409  # Home starts a new chat then
    assert api.get("/v1/orchestrator/sessions").status_code == 409
    app, site = two(api, provider)
    provider.routes[main_of("App")] = [text_turn("Hi.")]
    run_turn(api, app, "hello")
    old = api.post("/v1/orchestrator").json()  # the one used last, as a session
    assert old["id"] == app and old["orchestrator"] is True and old["title"] == "App"
    api.post(f"/v1/sessions/{site}/seen")
    assert api.post("/v1/orchestrator").json()["id"] == site
    assert set(api.get("/v1/orchestrator/sessions").json()) >= {"waiting", "working", "idle"}


def test_off_every_route_answers_409_and_the_list_is_empty(api, provider):  # noqa: F811
    app, _ = two(api, provider)
    session = work(api, provider, "App", app, "Fix it", "Fixed the zebra.")
    api.patch("/v1/config", json={"orchestrator": {"enabled": False}})
    assert api.get("/v1/orchestrators?archived=1").json() == {"orchestrators": []}
    url = f"/v1/orchestrators/{app}"
    answers = [
        api.post("/v1/orchestrators", json={"name": "New"}),
        api.get(url),
        api.patch(url, json={"name": "New"}),
        api.delete(url),
        api.get(url + "/sessions"),
        api.post(f"/v1/sessions/{session}/resolve", json={"resolved": True}),
        api.post("/v1/orchestrator"),
        api.get("/v1/orchestrator/sessions"),
    ]
    assert [a.status_code for a in answers] == [409] * 8
    assert api.get("/v1/status").json()["orchestrators_waiting"] == 0
    assert listed(api) == [] and api.get("/v1/sessions?q=zebra").json()["sessions"] == []


def test_a_tool_of_garys_cannot_change_them(api):
    one = create(api, "App")
    mark = {"x-gary-agent": "1"}
    url = f"/v1/orchestrators/{one}"
    assert api.post("/v1/orchestrators", json={"name": "B"}, headers=mark).status_code == 403
    assert api.patch(url, json={"instructions": "x"}, headers=mark).status_code == 403
    assert api.delete(url, headers=mark).status_code == 403


# their sessions -----------------------------------------------------------------------------------


def test_two_at_work_at_once_know_nothing_of_each_other(api, provider):  # noqa: F811
    app, site = two(api, provider)
    gate = Gate()  # both work until it opens
    for name, title in (("App", "Paint it"), ("Site", "Move it")):
        provider.routes[main_of(name)] += [
            start_call(title),
            text_turn("On it."),
            text_turn(f"{name} is done."),
        ]
        provider.routes[made_of(name)] += [[gate.wait, *text_turn(f"{title}: done.")]]
    run_turn(api, app, "paint")
    run_turn(api, site, "move")
    both = [panel(api, main) for main in (app, site)]
    assert [[e["title"] for e in p["working"]] for p in both] == [["Paint it"], ["Move it"]]
    assert set(both[0]["working"][0]) == ENTRY
    counts = [o["counts"] for o in api.get("/v1/orchestrators").json()["orchestrators"]]
    assert counts == [NONE | {"working": 1}] * 2
    gate.open.set()

    notes = [text(reported(api, main)[0]) for main in (app, site)]
    assert "Paint it: done." in notes[0] and "Move it" not in notes[0]
    assert "Move it: done." in notes[1] and "Paint it" not in notes[1]
    eventually(lambda: _last_answer(api, app) == "App is done.")
    eventually(lambda: _last_answer(api, site) == "Site is done.")
    assert [len(panel(api, main)["idle"]) for main in (app, site)] == [1, 1]


def test_a_session_is_in_no_list_and_a_search_labels_it(api, provider):  # noqa: F811
    app, _ = two(api, provider)
    session = work(api, provider, "App", app, "Paint it", "The zebra is blue.")
    chat = new_session(api)
    provider.turns = [text_turn("A zebra too.")]
    run_turn(api, chat, "hello")
    assert [s["id"] for s in listed(api)] == [chat]
    assert listed(api)[0]["orchestrator"] is False and listed(api)[0]["orchestrator_ref"] is None
    assert api.get("/v1/sessions/latest").json()["id"] == chat
    found = {s["id"]: s for s in api.get("/v1/sessions?q=zebra").json()["sessions"]}
    assert set(found) >= {session, chat}
    ref = {"id": app, "name": "App"}
    assert found[session]["orchestrator_ref"] == ref and found[chat]["orchestrator_ref"] is None
    assert found[session]["made_by"] == "orchestrator" and not found[session]["orchestrator"]
    own = api.get(f"/v1/sessions/{app}").json()
    assert own["orchestrator"] is True and own["orchestrator_ref"] is None
    # a fork of it is an ordinary chat of the owner's
    fork = api.post(f"/v1/sessions/{session}/fork").json()
    assert fork["orchestrator_ref"] is None and fork["made_by"] == "owner"
    provider.turns = [text_turn("ok")]
    run_turn(api, fork["id"], "go on")
    assert made_of("App") not in provider.requests[-1]["system"]
    assert fork["id"] in [s["id"] for s in listed(api)]


def test_one_cannot_write_in_stop_or_resolve_anothers(api, provider):  # noqa: F811
    app, site = two(api, provider)
    theirs = work(api, provider, "App", app, "Paint it", "Blue now.")
    calls = [
        {"action": "send", "session": theirs, "message": "make it red"},
        {"action": "stop", "session": theirs},
        {"action": "resolve", "session": theirs},
        {"action": "list"},
        {"action": "read", "session": theirs},
    ]
    provider.routes[main_of("Site")] += [
        *(tool_turn((f"x{i}", "sessions", call)) for i, call in enumerate(calls)),
        text_turn("I cannot."),
    ]
    run_turn(api, site, "take over")
    refused = [tool_result(provider, f"x{i}") for i in range(3)]
    assert all("not one you started" in r for r in refused)
    assert "started no sessions" in tool_result(provider, "x3")
    assert "the orchestrator App" in tool_result(provider, "x4")  # looked at, when pointed to it
    assert len(users(api, theirs)) == 1
    assert panel(api, app)["idle"][0]["id"] == theirs and sessions(api, site) == []


# resolved -----------------------------------------------------------------------------------------


def test_the_owner_resolves_a_session_and_opens_it_again(api, provider):  # noqa: F811
    app, _ = two(api, provider)
    session = work(api, provider, "App", app, "Paint it", "Blue now.")
    url = f"/v1/sessions/{session}/resolve"
    entry = api.post(url, json={"resolved": True}).json()
    assert set(entry) == ENTRY and entry["state"] == "resolved"
    assert panel(api, app)["resolved"][0]["resolved_by"] == "owner"
    assert api.get(f"/v1/orchestrators/{app}").json()["counts"] == NONE | {"resolved": 1}
    assert api.post(url, json={"resolved": False}).json()["state"] == "idle"
    assert panel(api, app)["idle"][0]["resolved_by"] is None
    # anything new in it opens it too
    api.post(url, json={"resolved": True})
    provider.routes[main_of("App")] += [text_turn("[SILENT]")]
    provider.routes[made_of("App")] += [text_turn("Red now.")]
    run_turn(api, session, "red please")
    assert panel(api, app)["idle"][0]["id"] == session

    assert api.post(url, json={}).status_code == 400
    chat = new_session(api)
    assert api.post(f"/v1/sessions/{chat}/resolve", json={"resolved": True}).status_code == 409


def test_one_that_works_cannot_be_resolved(api, provider):  # noqa: F811
    app, _ = two(api, provider)
    provider.routes[main_of("App")] += [start_call(), text_turn("On it."), text_turn("Told.")]
    provider.routes[made_of("App")] += [[_slow(0.8), *text_turn("Done.")]]
    run_turn(api, app, "go")
    session = panel(api, app)["working"][0]["id"]
    answer = api.post(f"/v1/sessions/{session}/resolve", json={"resolved": True})
    assert answer.status_code == 409 and "A turn runs" in answer.json()["error"]
    reported(api, app)


def test_a_failed_one_waits_on_the_owner_until_he_has_seen_it(api, provider):  # noqa: F811
    from gary.providers.base import ProviderError

    app, _ = two(api, provider)
    provider.routes[main_of("App")] += [
        start_call(),
        text_turn("On it."),
        lambda request: tool_turn(
            ("r1", "sessions", {"action": "resolve", "session": _reported_id(request)})
        ),
        text_turn("It failed."),
    ]
    provider.routes[made_of("App")] += [[ProviderError("no credit left")]]
    run_turn(api, app, "go")
    reported(api, app)
    assert "error the user has not seen" in tool_result(provider, "r1")
    waiting = panel(api, app)["waiting"]
    assert len(waiting) == 1 and waiting[0]["unread_error"] and waiting[0]["waiting_on"] is None
    assert api.get("/v1/status").json()["orchestrators_waiting"] == 1
    api.post(f"/v1/sessions/{waiting[0]['id']}/seen")
    assert panel(api, app)["waiting"] == [] and len(panel(api, app)["idle"]) == 1
    assert api.get("/v1/status").json()["orchestrators_waiting"] == 0


def _reported_id(request: dict[str, Any]) -> str:
    """From the note: a scripted turn runs inside the daemon, so it cannot ask the API."""
    found = re.findall(r"## [^(]+ \((\d{8}-\d{6}-[0-9a-f]{4}),", str(request["messages"]))
    assert found
    return found[-1]


def test_the_orchestrator_resolves_what_is_finished(api, provider):  # noqa: F811
    app, _ = two(api, provider)
    session = work(api, provider, "App", app, "Paint it", "Blue now.")
    provider.routes[main_of("App")] += [
        tool_turn(("r1", "sessions", {"action": "resolve", "session": session})),
        tool_turn(("r2", "sessions", {"action": "list"})),
        text_turn("All done."),
    ]
    run_turn(api, app, "is that all?")
    assert "Resolved" in tool_result(provider, "r1")
    assert "resolved" in tool_result(provider, "r2")
    assert panel(api, app)["resolved"][0]["resolved_by"] == "orchestrator"
    # more work there opens it
    provider.routes[main_of("App")] += [
        tool_turn(("r3", "sessions", {"action": "send", "session": session, "message": "red"})),
        text_turn("Asked."),
        text_turn("Told."),
    ]
    provider.routes[made_of("App")] += [text_turn("Red now.")]
    run_turn(api, app, "make it red")
    reported(api, app, 2)
    assert panel(api, app)["idle"][0]["id"] == session


def test_after_seven_days_without_activity_it_is_resolved(api, provider, home):  # noqa: F811
    app, _ = two(api, provider)
    session = work(api, provider, "App", app, "Paint it", "Blue now.")
    store = Store(home / "gary.db")
    store.conn.execute(
        "UPDATE sessions SET updated_at = ? WHERE id = ?", (time.time() - 6.9 * 86400, session)
    )
    assert len(panel(api, app)["idle"]) == 1
    store.conn.execute(
        "UPDATE sessions SET updated_at = ? WHERE id = ?", (time.time() - 7.1 * 86400, session)
    )
    store.close()
    assert panel(api, app)["resolved"][0]["resolved_by"] == "time"
    opened = api.post(f"/v1/sessions/{session}/resolve", json={"resolved": False}).json()
    assert opened["state"] == "idle"  # and the days count from now


def test_the_artifacts_its_sessions_made(api, provider, home):  # noqa: F811
    app, site = two(api, provider)
    page = {"action": "create", "title": "Plan", "kind": "markdown", "content": "# Plan"}
    provider.routes[main_of("App")] += [start_call(), text_turn("On it."), text_turn("Told.")]
    provider.routes[made_of("App")] += [tool_turn(("a1", "artifact", page)), text_turn("Made.")]
    run_turn(api, app, "make a plan")
    reported(api, app)
    found = panel(api, app)["artifacts"]
    session = panel(api, app)["idle"][0]["id"]
    assert len(found) == 1 and set(found[0]) == {"id", "title", "kind", "session", "updated_at"}
    assert found[0]["title"] == "Plan" and found[0]["session"] == session
    assert panel(api, site)["artifacts"] == []


# archive and delete -------------------------------------------------------------------------------


def test_archived_it_rests_and_comes_back(api, provider, pushes):  # noqa: F811
    app, site = two(api, provider)
    job = add_job(api, deliver_to=app)
    provider.routes[main_of("App")] += [start_call(), text_turn("On it.")]
    provider.routes[made_of("App")] += [[_slow(30), *text_turn("never")]]
    run_turn(api, app, "go")
    session = panel(api, app)["working"][0]["id"]
    url = f"/v1/orchestrators/{app}"
    assert api.patch(url, json={"archived": "yes"}).status_code == 400
    assert api.patch(url, json={"archived": True}).json()["archived"] is True
    assert idle(api, session)  # its turn was stopped
    names = [o["name"] for o in api.get("/v1/orchestrators").json()["orchestrators"]]
    assert names == ["Site"]
    every = api.get("/v1/orchestrators?archived=1").json()["orchestrators"]
    assert {o["name"]: o["archived"] for o in every} == {"App": True, "Site": False}
    assert api.post("/v1/orchestrator").json()["id"] == site
    # nothing runs in it or its sessions, and its jobs are in the Inbox
    turn = api.post(f"/v1/sessions/{app}/turns", json={"text": "hi"})
    assert turn.status_code == 409 and "archived" in turn.json()["error"]
    assert api.post(f"/v1/sessions/{session}/turns", json={"text": "hi"}).status_code == 409
    provider.turns = [text_turn("Backup is fine.")]
    run_job(api, job)
    eventually(lambda: api.get("/v1/status").json()["inbox_unread"] == 1)
    assert [p["kind"] for p in pushes] == ["job"]

    assert api.patch(url, json={"archived": False}).json()["archived"] is False
    provider.routes[main_of("App")] += [text_turn("Back.")]
    run_turn(api, app, "hello again")
    assert _last_answer(api, app) == "Back."
    assert len([m for m in users(api, app) if "sessions reported" in text(m)]) == 0


def test_deleted_its_sessions_go_with_it(api, provider, home):  # noqa: F811
    app, site = two(api, provider)
    job = add_job(api, deliver_to=app)
    done = work(api, provider, "App", app, "Paint it", "Blue now.")
    kept = work(api, provider, "Site", site, "Move it", "Moved.")
    provider.routes[main_of("App")] += [start_call("Long one"), text_turn("On it.")]
    provider.routes[made_of("App")] += [[_slow(30), *text_turn("never")]]
    run_turn(api, app, "go")
    assert api.delete(f"/v1/sessions/{app}").status_code == 409  # only where the count is said
    assert api.delete(f"/v1/orchestrators/{app}").json() == {"deleted": True, "sessions": 2}
    assert api.get(f"/v1/sessions/{app}").status_code == 404
    assert api.get(f"/v1/sessions/{done}").status_code == 404
    assert [e["id"] for e in sessions(api, site)] == [kept]
    changed = api.get(f"/v1/jobs/{job}").json()
    assert changed["deliver"] == "inbox" and changed["deliver_to"] is None
    store = Store(home / "gary.db")
    # an older Gary finds the one that is left
    assert store.conn.execute("SELECT session_id FROM orchestrator").fetchone()[0] == site
    store.close()
    assert create(api, "App") != app  # the name is free again


# jobs ---------------------------------------------------------------------------------------------


def test_a_job_delivers_to_the_one_it_names(api, provider):  # noqa: F811
    app, site = two(api, provider)
    job = add_job(api, deliver_to=site)
    assert api.get(f"/v1/jobs/{job}").json()["deliver_to"] == {"id": site, "name": "Site"}
    provider.turns = [text_turn("Night report.")]
    provider.routes[main_of("Site")] += [text_turn("All well at night.")]
    run_job(api, job)
    eventually(lambda: _last_answer(api, site) == "All well at night.")
    assert messages(api, app) == []
    moved = api.patch(f"/v1/jobs/{job}", json={"deliver": "main", "deliver_to": {"id": app}})
    assert moved.json()["deliver_to"]["name"] == "App"
    kept = api.patch(f"/v1/jobs/{job}", json={"name": "Renamed"}).json()
    assert kept["deliver_to"]["name"] == "App"
    bad = api.patch(f"/v1/jobs/{job}", json={"deliver": "main", "deliver_to": "nope"})
    assert bad.status_code == 400 and "App" in bad.json()["error"]
    gone = api.patch(f"/v1/jobs/{job}", json={"deliver": "inbox"}).json()
    assert gone["deliver"] == "inbox" and gone["deliver_to"] is None
    # an older app says only "main": the one used last
    api.post(f"/v1/sessions/{site}/seen")
    assert api.get(f"/v1/jobs/{add_job(api, 'Old')}").json()["deliver_to"]["id"] == site


def test_the_jobs_tool_names_them(api, provider):  # noqa: F811
    app, site = two(api, provider)
    job = add_job(api, deliver="inbox")
    provider.routes[main_of("App")] += [
        tool_turn(("j1", "jobs", {"action": "deliver", "job": job, "to": "main"})),
        tool_turn(("j2", "jobs", {"action": "deliver", "job": job, "to": "site"})),
        tool_turn(("j3", "jobs", {"action": "deliver", "job": job, "to": "nowhere"})),
        text_turn("Moved."),
    ]
    run_turn(api, app, "put the backup check here, no, in Site")
    assert "now delivers to this orchestrator (App)" in tool_result(provider, "j1")
    assert "now delivers to the orchestrator (Site)" in tool_result(provider, "j2")
    assert "must be one of main, inbox, silent" in tool_result(provider, "j3")
    assert api.get(f"/v1/jobs/{job}").json()["deliver_to"]["id"] == site
    # in an ordinary chat a job goes to the Inbox unless one is named, and there is no "main"
    add = {"action": "add", "name": "Brief", "schedule": "@daily", "prompt": "x"}
    provider.turns = [
        tool_turn(("j4", "jobs", add)),
        tool_turn(("j5", "jobs", add | {"to": "main"})),
        text_turn("ok"),
    ]
    run_turn(api, new_session(api), "brief me")
    assert "its chat in the Inbox" in tool_result(provider, "j4")
    assert "must be one of inbox, silent, " in tool_result(provider, "j5")
