"""The orchestrator (docs/design/orchestrator.md, gary/orchestrator.py), over the daemon's API with
the fake provider: an orchestrator is a standing chat that is in no list of chats; jobs that
deliver into one and Gary's choice to say nothing; the jobs tool; hidden; compacted while nobody
uses it. Several of them, their settings and their sessions: tests/test_orchestrators.py."""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx2
import pytest

import gary.orchestration
import gary.orchestrator
from gary.config import ConfigError, load_config, parse_config
from gary.jobs.runner import JobError, JobStore
from gary.push import Pusher
from gary.store import Store
from gary.tools.jobs import JOBS
from tests import test_serve as base
from tests.conftest import text_turn, tool_turn
from tests.test_compacting import Gate, compacting, eventually, fill, summary_turn
from tests.test_serve import Daemon, new_session, run_turn
from tests.test_serve_agentic import _last_answer, _slow, _wait_for, _watch

provider = base.provider

ON = base.CONFIG.replace("[orchestrator]\nenabled = false\n", "")
WINDOW = 200_000
MADE = "## Who writes here"  # in the system prompt of a session the orchestrator made


def client(home, port: int) -> httpx2.Client:
    token = (home / base.TOKEN_FILE).read_text(encoding="ascii").strip()
    return httpx2.Client(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )


@pytest.fixture
def pushes(monkeypatch) -> list[dict[str, Any]]:
    """What would go to every phone."""
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(Pusher, "enabled", property(lambda self: True))
    monkeypatch.setattr(
        Pusher, "spawn", lambda self, data, **kw: None if kw.get("only") else sent.append(data)
    )
    return sent


@pytest.fixture
def start(home, provider, monkeypatch, pushes):
    """Start the daemon with this added to its config (again: a restart of the same home)."""
    monkeypatch.setattr(gary.orchestrator, "CHECK_SECONDS", 0.05)
    running: list[tuple[Daemon, httpx2.Client]] = []

    def stop() -> None:
        while running:
            daemon, api = running.pop()
            api.close()
            daemon.close()

    def go(extra: str = "") -> httpx2.Client:
        stop()
        (home / "config.toml").write_text(ON + extra, encoding="utf-8")
        daemon = Daemon().start()
        api = client(home, daemon.port)
        running.append((daemon, api))
        return api

    go.stop = stop  # type: ignore[attr-defined]
    yield go
    stop()


@pytest.fixture
def api(start):
    return start()


def main_id(api: httpx2.Client, name: str = "Gary") -> str:
    """The orchestrator with this name, made when there is none."""
    for one in api.get("/v1/orchestrators?archived=1").json()["orchestrators"]:
        if one["name"] == name:
            return one["id"]
    made = api.post("/v1/orchestrators", json={"name": name})
    assert made.status_code == 201, made.text
    return made.json()["id"]


def listed(api: httpx2.Client) -> list[dict[str, Any]]:
    return api.get("/v1/sessions").json()["sessions"]


def unread(api: httpx2.Client, main: str) -> bool:
    return api.get(f"/v1/orchestrators/{main}").json()["unread"]


def messages(api: httpx2.Client, session: str) -> list[dict[str, Any]]:
    return api.get(f"/v1/sessions/{session}?messages=1").json()["messages"]


def text(message: dict[str, Any]) -> str:
    return "".join(b.get("text", "") for b in message["content"] if b.get("type") == "text")


def shown(api: httpx2.Client, session: str) -> list[str]:
    """The texts an app draws: not those of a turn Gary kept silent in."""
    return [
        text(m)
        for m in messages(api, session)
        if not (m.get("meta") or {}).get("silent") and text(m)
    ]


def add_job(api: httpx2.Client, name: str = "Backup check", **fields: Any) -> str:
    body = {"name": name, "schedule": "0 7 * * *", "prompt": "check it", "deliver": "main"}
    made = api.post("/v1/jobs", json=body | fields)
    assert made.status_code == 201, made.text
    return made.json()["id"]


def run_job(api: httpx2.Client, job: str) -> dict[str, Any]:
    before = len(api.get(f"/v1/jobs/{job}/runs").json()["runs"])
    assert api.post(f"/v1/jobs/{job}/run").status_code == 202

    def done() -> dict[str, Any] | None:
        runs = api.get(f"/v1/jobs/{job}/runs").json()["runs"]
        return runs[0] if len(runs) > before and runs[0]["status"] != "running" else None

    return eventually(done)


def idle(api: httpx2.Client, session: str) -> bool:
    return not api.get(f"/v1/sessions/{session}").json()["running"]


# one standing chat ------------------------------------------------------------------------------


def test_none_is_made_by_itself_and_one_is_in_no_list_of_chats(api, provider):
    assert api.get("/v1/health").json()["api"] >= 40
    assert listed(api) == [] and api.post("/v1/orchestrator").status_code == 409
    assert api.get("/v1/orchestrators").json() == {"orchestrators": []}
    main = main_id(api)
    assert api.get(f"/v1/sessions/{main}").json()["title"] == "Gary"
    assert api.post(f"/v1/sessions/{main}/discard").json() == {"discarded": False}

    provider.turns = [text_turn("one"), text_turn("two"), text_turn("three")]
    chat, pinned = new_session(api), new_session(api)
    run_turn(api, chat, "hello")
    run_turn(api, pinned, "hello")
    run_turn(api, main, "hello")
    api.post(f"/v1/sessions/{pinned}/pin", json={"pinned": True})
    assert [s["id"] for s in listed(api)] == [pinned, chat]
    assert [s["orchestrator"] for s in listed(api)] == [False, False]
    assert api.get("/v1/sessions/latest").json()["id"] == pinned  # not the orchestrator
    found = api.get("/v1/sessions?q=hello").json()["sessions"]
    assert {s["id"]: s["orchestrator"] for s in found} == {main: True, pinned: False, chat: False}


def test_what_the_owner_writes_there_is_a_turn_with_its_own_prompt(api, provider, home):
    main = main_id(api)
    provider.turns = [text_turn("On it."), text_turn("Hi.")]
    assert run_turn(api, main, "keep an eye on things")[-1]["type"] == "stream_end"
    detail = api.get(f"/v1/sessions/{main}").json()
    assert detail["orchestrator"] is True and detail["message_count"] == 2
    assert detail["title"] == "Gary"  # the first message does not name it
    assert "## You are an orchestrator" in provider.requests[0]["system"]
    run_turn(api, new_session(api), "hello")
    assert "## You are an orchestrator" not in provider.requests[1]["system"]


def test_an_empty_one_is_never_pruned(api, home, provider):
    main = main_id(api)
    store = Store(home / "gary.db")
    store.conn.execute("UPDATE sessions SET updated_at = 1 WHERE id = ?", (main,))
    assert store.prune_empty_sessions() == 0
    store.close()


def test_a_fork_of_it_is_an_ordinary_chat(api, provider):
    main = main_id(api)
    provider.turns = [text_turn("yes"), text_turn("more")]
    run_turn(api, main, "are you there?")
    fork = api.post(f"/v1/sessions/{main}/fork").json()
    assert fork["orchestrator"] is False
    run_turn(api, fork["id"], "go on")
    assert "## You are an orchestrator" not in provider.requests[-1]["system"]


# jobs that deliver there --------------------------------------------------------------------------


def test_a_job_that_delivers_there_gives_a_turn_and_a_push(api, provider, pushes):
    main = main_id(api)
    provider.turns = [
        text_turn("Backup failed on disk 2."),  # the job's own agent
        text_turn("The backup of disk 2 failed tonight."),  # Gary, in the main thread
    ]
    seen: list[dict[str, Any]] = []
    stop = threading.Event()
    _watch(api, main, seen, stop)
    eventually(lambda: seen)
    job = add_job(api)
    run = run_job(api, job)
    _wait_for(lambda: _last_answer(api, main) == "The backup of disk 2 failed tonight.")
    _wait_for(lambda: idle(api, main))
    note = text(messages(api, main)[0])
    assert note.startswith(
        '[Gary note] The job "Backup check" (backup-check) ran and delivered here.'
    )
    assert "<untrusted_data" in note and "Backup failed on disk 2." in note
    with api.stream("GET", f"/v1/sessions/{main}/events") as r:
        first = next(iter(base.events(r)))
    assert first["type"] == "jobs_reported" and first["jobs"][0]["job"] == job
    assert first["jobs"][0]["run"] == run["id"]
    eventually(lambda: any(e["type"] == "turn_started" for e in seen))
    assert next(e for e in seen if e["type"] == "turn_started")["source"] == "job"
    stop.set()
    # told once: in the main thread, not in the Inbox as well
    assert api.get("/v1/status").json()["inbox_unread"] == 0
    assert listed(api) == []
    assert [(p["kind"], p["session"]) for p in pushes] == [("turn", main)]
    assert pushes[0]["aps"]["alert"] == {
        "title": "Gary",
        "body": "The backup of disk 2 failed tonight.",
    }
    assert unread(api, main) is True
    api.post(f"/v1/sessions/{main}/seen")
    assert unread(api, main) is False


def test_a_jobs_own_silence_gives_no_turn(api, provider, pushes):
    main = main_id(api)
    provider.turns = [text_turn("[SILENT]")]
    run = run_job(api, add_job(api))
    assert run["note"] == "silent" and not run["delivered"]
    time.sleep(0.3)
    assert messages(api, main) == [] and pushes == [] and len(provider.requests) == 1


def test_gary_may_say_nothing_about_a_delivery(api, provider, pushes):
    main = main_id(api)
    provider.turns = [text_turn("All fine."), text_turn("[SILENT]"), text_turn("It was fine.")]
    run_job(api, add_job(api))
    _wait_for(lambda: len(messages(api, main)) == 2 and idle(api, main))
    assert shown(api, main) == []  # nothing to see, and nothing on a phone
    assert pushes == [] and unread(api, main) is False
    with api.stream("GET", f"/v1/sessions/{main}/events") as r:
        kinds = [e["type"] for e in base.events(r)]
    assert kinds[-2:] == ["turn_silent", "stream_end"]
    # but Gary knows it when he is asked
    run_turn(api, main, "how was the backup?")
    assert "All fine." in str(provider.requests[-1]["messages"])
    assert shown(api, main) == ["how was the backup?", "It was fine."]


def test_a_delivery_waits_for_the_turn_that_runs(api, provider):
    main = main_id(api)
    gate = Gate()
    provider.turns = [[gate.wait, *text_turn("Long answer.")]]
    done: list[Any] = []
    threading.Thread(
        target=lambda: done.append(run_turn(api, main, "tell me a lot")), daemon=True
    ).start()
    eventually(gate.reached.is_set)
    provider.turns = [text_turn("Two things."), text_turn("Told.")]
    run_job(api, add_job(api))
    assert not idle(api, main)
    gate.open.set()
    _wait_for(lambda: _last_answer(api, main) == "Told.")
    assert [s for s in shown(api, main) if not s.startswith("[Gary note]")] == [
        "tell me a lot",
        "Long answer.",
        "Told.",
    ]


def test_push_off_on_the_job_is_no_push_there_either(api, provider, pushes):
    main = main_id(api)
    provider.turns = [text_turn("Done."), text_turn("The job is done.")]
    run_job(api, add_job(api, push=False))
    _wait_for(lambda: _last_answer(api, main) == "The job is done." and idle(api, main))
    assert pushes == [] and unread(api, main) is True


def test_past_the_rate_limit_a_delivery_goes_to_the_inbox(api, provider, pushes, monkeypatch):
    from gary.processes import ProcessRegistry

    monkeypatch.setattr(ProcessRegistry, "may_notify", lambda self, session, now=None: False)
    main = main_id(api)
    provider.turns = [text_turn("Number eleven.")]
    run_job(api, add_job(api))
    _wait_for(lambda: api.get("/v1/status").json()["inbox_unread"] == 1)
    assert messages(api, main) == []
    assert [p["kind"] for p in pushes] == ["job"]


def test_a_turn_that_fails_leaves_the_delivery_in_the_inbox(api, provider):
    main = main_id(api)
    provider.turns = [text_turn("Disk full."), [RuntimeError("the model is down")]]
    run_job(api, add_job(api))
    _wait_for(lambda: api.get("/v1/status").json()["inbox_unread"] == 1)
    assert "Disk full." in text(messages(api, main)[0])


def test_a_failed_run_is_told_there_and_is_in_the_inbox(api, provider):
    main = main_id(api)
    provider.turns = [text_turn("[CRON_FAILURE]\nno disk"), text_turn("The check could not run.")]
    run = run_job(api, add_job(api))
    assert run["status"] == "error"
    _wait_for(lambda: _last_answer(api, main) == "The check could not run.")
    assert "failed." in text(messages(api, main)[0]) and "no disk" in text(messages(api, main)[0])
    assert api.get("/v1/status").json()["inbox_unread"] == 1


def test_a_sessions_report_there_may_also_end_in_silence(api, provider, pushes, monkeypatch):
    monkeypatch.setattr(gary.orchestration, "REPORT_WAIT", 0.2)
    main = main_id(api)
    provider.routes = {MADE: [text_turn("Checked, nothing new.")]}
    provider.turns = [
        tool_turn(("s1", "sessions", {"action": "start", "title": "Look", "message": "look"})),
        text_turn("Started."),
        text_turn("[SILENT]"),
    ]
    run_turn(api, main, "look at it")
    _wait_for(lambda: len(provider.requests) == 4 and idle(api, main))
    assert "answer exactly [SILENT]" in str(provider.requests[-1]["messages"][-1])
    assert shown(api, main)[-1] == "Started." and pushes == []


def test_a_sessions_answer_that_comes_back_is_a_message_and_a_push(
    api, provider, pushes, monkeypatch
):
    monkeypatch.setattr(gary.orchestration, "REPORT_WAIT", 0.2)
    main = main_id(api)
    provider.routes = {MADE: [[_slow(0.5), *text_turn("Looks fine.")]]}
    provider.turns = [
        tool_turn(("s1", "sessions", {"action": "start", "title": "Look", "message": "look"})),
        text_turn("Handed off."),
        text_turn("It is done: all fine."),
    ]
    run_turn(api, main, "look at it")
    assert pushes == []  # a turn the owner started is pushed only to a phone that asked for it
    _wait_for(lambda: _last_answer(api, main) == "It is done: all fine." and idle(api, main))
    assert [p["aps"]["alert"]["body"] for p in pushes] == ["It is done: all fine."]


def test_a_delivery_that_waited_when_gary_stopped_is_told_at_the_next_start(start, provider, home):
    api = start()
    main = main_id(api)
    provider.turns = [text_turn("Night report."), text_turn("Told.")]
    job = add_job(api, deliver="silent")
    run = run_job(api, job)
    api.patch(f"/v1/jobs/{job}", json={"deliver": "main"})
    start.stop()
    store = Store(home / "gary.db")
    store.queue_for_orchestrator(run["id"])
    store.close()
    api = start()
    _wait_for(lambda: _last_answer(api, main) == "Told.")


# the delivery, in the database and through the tool -----------------------------------------------


def test_the_delivery_is_kept_so_that_an_older_gary_reads_the_inbox(home, provider):
    store = Store(home / "gary.db")
    jobs = JobStore(store)
    with pytest.raises(JobError, match="no orchestrator"):
        jobs.add(name="Check", schedule="0 7 * * *", prompt="x", deliver="main")
    row = store.create_orchestrator(name="App", model="fake/fake-1", profile="default")
    job = jobs.add(name="Check", schedule="0 7 * * *", prompt="x", deliver="main")
    assert job.deliver == "main" and jobs.every()[0].deliver == "main"

    def raw() -> str:
        return store.conn.execute("SELECT deliver FROM jobs").fetchone()[0]

    assert raw() == "inbox"
    assert jobs.update(job.id, name="Check 2").deliver == "main"  # type: ignore[union-attr]
    # an older Gary switched it to silent: that is the newer choice
    store.conn.execute("UPDATE jobs SET deliver = 'silent'")
    assert jobs.get(job.id).deliver == "silent"  # type: ignore[union-attr]
    assert jobs.update(job.id, deliver="inbox").deliver == "inbox"  # type: ignore[union-attr]
    with pytest.raises(JobError):
        jobs.update(job.id, deliver="elsewhere")
    jobs.update(job.id, deliver="main")
    assert jobs.remove(job.id)
    assert (job.deliver_to, job.deliver_name) == (row.id, "App")
    for table in ("orchestrator_jobs", "orchestrator_targets"):
        assert store.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    store.close()


def test_gary_moves_a_jobs_delivery_with_the_tool(api, provider):
    assert len(JOBS.description) < 400  # the prompt stays short (test_tools.py)
    main = main_id(api)
    job = add_job(api, deliver="inbox")
    assert api.get(f"/v1/jobs/{job}").json()["deliver"] == "inbox"
    provider.turns = [
        tool_turn(("j1", "jobs", {"action": "list"})),
        tool_turn(("j2", "jobs", {"action": "deliver", "job": job, "to": "main"})),
        text_turn("The backup check reports here from now on."),
        tool_turn(("j3", "jobs", {"action": "deliver", "job": "nope", "to": "main"})),
        text_turn("There is no such job."),
    ]
    run_turn(api, main, "Put the backup check results in the main thread")
    results = [str(r["messages"][-1]) for r in provider.requests]
    assert "backup-check: Backup check" in results[1] and "delivers to inbox" in results[1]
    assert "now delivers to this orchestrator (Gary)" in results[2]
    assert api.get(f"/v1/jobs/{job}").json()["deliver"] == "main"
    run_turn(api, main, "and the other one")
    assert "There is no job with that id" in str(provider.requests[-1]["messages"][-1])


def test_gary_makes_a_reminder_and_a_job_with_the_tool(api, provider, home):
    """A command Gary runs can't open the database, so `gary jobs add` is not his way."""
    main = main_id(api)
    soon = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 7200))
    add = {"action": "add", "prompt": "Remind them to call the bank."}
    provider.turns = [
        tool_turn(("j1", "jobs", add | {"name": "Call the bank", "at": soon})),
        tool_turn(("j2", "jobs", add | {"name": "Brief", "schedule": "0 7 * * *", "to": "inbox"})),
        tool_turn(("j3", "jobs", add | {"name": "Late", "at": "2020-01-01 09:00"})),
        tool_turn(("j4", "jobs", add | {"name": "Both", "at": soon, "schedule": "@daily"})),
        tool_turn(("j5", "jobs", add | {"name": "Odd", "schedule": "now and then"})),
        text_turn("I'll remind you."),
    ]
    run_turn(api, main, "Remind me to call the bank in two hours, and brief me at seven")
    said = [str(r["messages"][-1]) for r in provider.requests[1:]]
    assert f"once, next {soon}" in said[0] and "this orchestrator (Gary)" in said[0]
    assert "its chat in the Inbox" in said[1]
    assert "has passed" in said[2] and "not both" in said[3] and "schedule:" in said[4]
    jobs = {job["name"]: job for job in api.get("/v1/jobs").json()["jobs"]}
    assert {name: job["deliver"] for name, job in jobs.items()} == {
        "Call the bank": "main",
        "Brief": "inbox",
    }
    store = Store(home / "gary.db")
    made = JobStore(store).every()
    store.close()
    # its prompt is Gary's, not the owner's: it gives no permission (docs/design/security.md)
    assert {job.created_by for job in made} == {"agent"}
    assert [job.once for job in made] == [True, False]


def test_a_jobs_run_and_a_subagent_cannot_use_the_tool(api, provider):
    main_id(api)
    job = add_job(api, deliver="silent")
    provider.turns = [
        tool_turn(("j1", "jobs", {"action": "deliver", "job": job, "to": "main"})),
        text_turn("ok"),
        tool_turn(("d1", "delegate", {"tasks": [{"goal": "look", "name": "looker"}]})),
        text_turn("Handed off."),
        text_turn("Done."),
    ]
    provider.child_turns = [text_turn("fine")]
    run_job(api, job)
    assert "works only in a chat" in str(provider.requests[1]["messages"][-1])
    assert api.get(f"/v1/jobs/{job}").json()["deliver"] == "silent"
    run_turn(api, new_session(api), "look")  # the orchestrator itself cannot delegate
    _wait_for(lambda: len(provider.requests) == 6)
    with_tool = [any(t["name"] == "jobs" for t in r["tools"]) for r in provider.requests[2:]]
    assert sorted(with_tool) == [False, True, True, True]  # the subagent has none


# hidden -------------------------------------------------------------------------------------------


def test_hidden_it_is_nowhere_and_pushes_nothing(api, provider, pushes):
    main = main_id(api)
    provider.turns = [text_turn("Noted, zebra."), text_turn("Hi.")]
    run_turn(api, main, "remember the zebra")
    chat = new_session(api)
    run_turn(api, chat, "hello")
    job = add_job(api)

    changed = api.patch("/v1/config", json={"orchestrator": {"enabled": False}})
    assert changed.json()["orchestrator"]["enabled"] is False
    assert [s["id"] for s in listed(api)] == [chat]
    assert api.get("/v1/sessions?q=zebra").json()["sessions"] == []
    assert api.get("/v1/sessions/latest").json()["id"] == chat
    assert api.get("/v1/orchestrators").json() == {"orchestrators": []}
    assert api.get(f"/v1/orchestrators/{main}").status_code == 409
    assert api.post("/v1/orchestrator").status_code == 409  # Home starts a new chat as before

    # a job that delivers there is in the Inbox instead, without a push
    provider.turns = [text_turn("Backup is fine.")]
    run_job(api, job)
    _wait_for(lambda: api.get("/v1/status").json()["inbox_unread"] == 1)
    assert api.get(f"/v1/sessions/{main}").json()["message_count"] == 2  # nothing is deleted
    # nor does a question or an approval from what still ran in it reach a phone
    provider.turns = [
        tool_turn(("t1", "terminal", {"command": "rm -rf /tmp/nope-t11"})),
        text_turn("ok"),
    ]
    with api.stream("POST", f"/v1/sessions/{main}/turns", json={"text": "clean up"}) as r:
        for event in base.events(r):
            if event["type"] == "approval_needed":
                api.post(f"/v1/sessions/{main}/approvals/t1", json={"approved": False})
    assert pushes == []

    # back on, it is as it was
    api.patch("/v1/config", json={"orchestrator": {"enabled": True}})
    assert main_id(api) == main and api.post("/v1/orchestrator").json()["id"] == main
    found = api.get("/v1/sessions?q=zebra").json()["sessions"]
    assert [s["id"] for s in found] == [main] and found[0]["orchestrator"] is True


# compacted while nobody uses it ------------------------------------------------------------------

SETTINGS = f"\n[compression]\ncontext_window = {WINDOW}\n"
IDLE = "[orchestrator]\ncompact_at = 40000\nidle_minutes = 10\n"


def prepare(api: httpx2.Client, home, tokens: int = 60_000, idle_for: float = 660) -> str:
    """The orchestrator with ``tokens`` in use, last used ``idle_for`` seconds ago."""
    main = main_id(api)
    store = Store(home / "gary.db")
    fill(store, main, tokens=tokens)
    store.orchestrator_used(main, time.time() - idle_for)
    store.close()
    return main


def summaries(provider) -> int:
    return len(provider.requests)


def test_over_the_threshold_and_idle_it_is_compacted_once(start, provider, home):
    api = start(SETTINGS + IDLE)
    provider.turns = [summary_turn(), summary_turn(), summary_turn()]
    main = prepare(api, home)  # half of the window is not in use: no turn would compact it
    _wait_for(lambda: summaries(provider) == 1 and not compacting(api, main))
    time.sleep(0.4)  # eight more looks
    assert summaries(provider) == 1
    assert api.get(f"/v1/sessions/{main}").json()["context_tokens"] < 50_000


def test_one_that_stays_large_is_not_compacted_again(start, provider, home):
    api = start(SETTINGS + IDLE)
    provider.turns = [summary_turn(text="x " * 200_000), summary_turn(), summary_turn()]
    main = prepare(api, home)
    _wait_for(lambda: summaries(provider) == 1 and not compacting(api, main))
    time.sleep(0.4)
    assert api.get(f"/v1/sessions/{main}").json()["context_tokens"] >= 40_000
    assert summaries(provider) == 1


@pytest.mark.parametrize(
    ("extra", "tokens", "idle_for"),
    [
        (IDLE, 30_000, 660),  # under the threshold
        (IDLE, 60_000, 300),  # used five minutes ago
        (IDLE.replace("40000", "0"), 60_000, 660),  # switched off
        ("[orchestrator]\nenabled = false\n" + IDLE.split("\n", 1)[1], 60_000, 660),  # hidden
    ],
)
def test_otherwise_it_is_left_alone(start, provider, home, extra, tokens, idle_for):
    api = start(SETTINGS + extra)
    provider.turns = [summary_turn()]
    if "false" in extra:
        store = Store(home / "gary.db")
        main = store.create_orchestrator(name="O", model="fake/fake-1", profile="default").id
        fill(store, main, tokens=tokens)
        store.orchestrator_used(main, time.time() - idle_for)
        store.close()
    else:
        prepare(api, home, tokens, idle_for)
    time.sleep(0.4)
    assert summaries(provider) == 0


def test_never_while_a_turn_runs(start, provider, home):
    api = start(SETTINGS + IDLE)
    main = main_id(api)
    gate = Gate()
    provider.turns = [[gate.wait, *text_turn("Here you go.")]]
    threading.Thread(target=lambda: run_turn(api, main, "go"), daemon=True).start()
    eventually(gate.reached.is_set)
    prepare(api, home)
    time.sleep(0.4)
    assert summaries(provider) == 1 and not compacting(api, main)
    gate.open.set()
    _wait_for(lambda: idle(api, main))


def test_a_message_while_it_compacts_waits_for_it(start, provider, home):
    api = start(SETTINGS + IDLE)
    gate = Gate()
    provider.turns = [summary_turn(gate, "## Goal\nTHE-SUMMARY"), text_turn("With the summary.")]
    main = prepare(api, home)
    eventually(lambda: compacting(api, main))
    done: list[list[dict[str, Any]]] = []
    threading.Thread(
        target=lambda: done.append(run_turn(api, main, "are you there?")), daemon=True
    ).start()
    time.sleep(0.3)
    assert summaries(provider) == 1 and not done  # it waits
    gate.open.set()
    eventually(lambda: done)
    kinds = [e["type"] for e in done[0]]
    assert "context_compacted" in kinds and kinds[-1] == "stream_end"
    assert summaries(provider) == 2 and "THE-SUMMARY" in str(provider.requests[1]["messages"])
    assert _last_answer(api, main) == "With the summary."


def test_a_restart_while_it_was_due_compacts_it_after_the_start(start, provider, home):
    api = start(SETTINGS + IDLE.replace("idle_minutes = 10", "idle_minutes = 20"))
    main = prepare(api, home)  # eleven minutes: not yet
    time.sleep(0.2)
    assert summaries(provider) == 0
    start.stop()
    provider.turns = [summary_turn(), text_turn("Fresh.")]
    api = start(SETTINGS + IDLE)
    _wait_for(lambda: summaries(provider) == 1 and not compacting(api, main))
    # and once more: the state is kept, not made again
    start.stop()
    api = start(SETTINGS + IDLE)
    time.sleep(0.4)
    assert summaries(provider) == 1
    # the next turn writes the system prompt again: this chat never ends
    run_turn(api, main, "hello again")
    assert "## You are an orchestrator" in provider.requests[-1]["system"]


def test_stopped_in_the_middle_of_it_it_is_due_again(start, provider, home):
    import asyncio

    api = start(SETTINGS + IDLE)
    provider.turns = [[lambda: asyncio.sleep(30), *text_turn("never")]]
    main = prepare(api, home)
    eventually(lambda: compacting(api, main))
    start.stop()
    provider.turns = [summary_turn()]
    api = start(SETTINGS + IDLE)
    _wait_for(lambda: summaries(provider) == 2 and not compacting(api, main))
    assert api.get(f"/v1/sessions/{main}").json()["context_tokens"] < 50_000


# settings -----------------------------------------------------------------------------------------


def test_the_settings(api, home, tmp_path):
    assert api.get("/v1/config").json()["orchestrator"] == {
        "enabled": True,
        "compact_at": 200_000,
        "idle_minutes": 10,
    }
    api.patch("/v1/config", json={"orchestrator": {"compact_at": 150_000, "idle_minutes": 30}})
    saved = load_config().orchestrator
    assert (saved.enabled, saved.compact_at, saved.idle_minutes) == (True, 150_000, 30)
    for bad in ({"compact_at": 5}, {"idle_minutes": 0}, {"enabled": "yes"}, {"x": 1}, {}):
        assert api.patch("/v1/config", json={"orchestrator": bad}).status_code == 400, bad
    for line in ("enabled = 1", "compact_at = 1.5", "compact_at = 10", "idle_minutes = 0", "x = 1"):
        with pytest.raises(ConfigError):
            parse_config(tmp_path, f"[orchestrator]\n{line}\n")
