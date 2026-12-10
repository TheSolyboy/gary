from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from gary.agent.approval import DENY, ApprovalPolicy
from gary.cli.main import main
from gary.jobs import cron
from gary.jobs.runner import ERROR, OK, JobStore, Scheduler, run_job, slug
from gary.providers import registry
from gary.providers.base import ProviderError
from gary.store import Store
from tests.conftest import FAKE_MODEL, FakeProvider, Recorder, make_agent, text_turn, tool_turn

FRIDAY = datetime(2026, 11, 20, 15, 30, 45)  # a Friday


def after(expression: str, start: datetime = FRIDAY) -> datetime:
    return cron.next_run(cron.parse(expression), start)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("* * * * *", datetime(2026, 11, 20, 15, 31)),
        ("*/15 * * * *", datetime(2026, 11, 20, 15, 45)),
        ("0 7 * * *", datetime(2026, 11, 21, 7, 0)),
        ("0 7 * * 1-5", datetime(2026, 11, 23, 7, 0)),  # next weekday is Monday
        ("0 7 * * mon-fri", datetime(2026, 11, 23, 7, 0)),
        ("30 8 1 * *", datetime(2026, 12, 1, 8, 30)),
        ("0 9 * jan mon", datetime(2027, 1, 4, 9, 0)),
        ("0 0 * * 0", datetime(2026, 11, 22, 0, 0)),
        ("0 0 * * 7", datetime(2026, 11, 22, 0, 0)),  # 7 is Sunday as well
        ("0 0 13 * fri", datetime(2026, 11, 27, 0, 0)),  # the 13th OR a Friday, whichever is first
        ("0 0 29 2 *", datetime(2028, 2, 29, 0, 0)),  # waits for the leap year
        ("0 8-18/5 * * *", datetime(2026, 11, 20, 18, 0)),
        ("5,35 * * * *", datetime(2026, 11, 20, 15, 35)),
        ("@daily", datetime(2026, 11, 21, 0, 0)),
        ("@hourly", datetime(2026, 11, 20, 16, 0)),
        ("@weekly", datetime(2026, 11, 22, 0, 0)),
        ("@monthly", datetime(2026, 12, 1, 0, 0)),
        ("59 23 31 12 *", datetime(2026, 12, 31, 23, 59)),
    ],
)
def test_next_run(expression: str, expected: datetime):
    assert after(expression) == expected


def test_next_run_is_strictly_after_the_given_time():
    assert after("30 15 * * *", datetime(2026, 11, 20, 15, 30)) == datetime(2026, 11, 21, 15, 30)
    assert after("0 0 1 1 *", datetime(2026, 12, 31, 23, 59, 59)) == datetime(2027, 1, 1, 0, 0)


@pytest.mark.parametrize(
    "expression",
    [
        "",
        "* * * *",
        "* * * * * *",
        "60 * * * *",
        "* 24 * * *",
        "* * 0 * *",
        "* * * 13 *",
        "*/0 * * * *",
        "5-1 * * * *",
        "a * * * *",
        "* * * * someday",
        "@sometimes",
    ],
)
def test_bad_schedules_are_rejected(expression: str):
    with pytest.raises(ValueError):
        cron.parse(expression)


def test_a_date_that_never_comes_is_rejected():
    with pytest.raises(ValueError, match="never matches"):
        after("0 0 30 2 *")


# storage -------------------------------------------------------------------------------------


def test_jobs_are_stored_listed_and_scheduled(store: Store):
    jobs = JobStore(store)
    job = jobs.add(name="Morgenrapport!", schedule="0 7 * * *", prompt="Lag rapport", now=FRIDAY)
    twin = jobs.add(name="morgenrapport", schedule="@daily", prompt="x", cwd="/srv", now=FRIDAY)

    assert (job.id, twin.id) == ("morgenrapport", "morgenrapport-2")
    assert job.enabled and job.next_run_at == datetime(2026, 11, 21, 7, 0).timestamp()
    assert [j.id for j in jobs.every()] == ["morgenrapport", "morgenrapport-2"]
    assert slug("  Æ Ø Å ") == "jobb" and slug("Ukes-backup 2") == "ukes-backup-2"

    assert jobs.due(datetime(2026, 11, 21, 6, 59)) == [twin]  # @daily fired at midnight
    assert [j.id for j in jobs.due(datetime(2026, 11, 21, 7, 0))] == [twin.id, job.id]

    assert jobs.set_enabled(job.id, False) and jobs.get(job.id).next_run_at is None
    assert jobs.due(datetime(2027, 1, 1)) == [twin]
    assert jobs.set_enabled(job.id, True, now=FRIDAY) and jobs.get(job.id).enabled
    assert jobs.remove(twin.id) and not jobs.remove(twin.id) and not jobs.set_enabled("x", True)

    with pytest.raises(ValueError):
        jobs.add(name="feil", schedule="hver dag", prompt="x")
    assert len(jobs.every()) == 1


# running -------------------------------------------------------------------------------------


def unattended(config, store, provider, tools=None):
    return make_agent(config, store, provider, tools, ApprovalPolicy(mode=DENY))


async def test_a_job_runs_and_its_result_is_stored(config, store: Store):
    jobs = JobStore(store)
    job = jobs.add(name="Rapport", schedule="@daily", prompt="Lag dagens rapport")
    provider = FakeProvider([text_turn("Alt er i orden.")])

    run = await run_job(unattended(config, store, provider), jobs, job, default_model=FAKE_MODEL)

    assert (run.status, run.output, run.error) == (OK, "Alt er i orden.", None)
    assert run.finished_at >= run.started_at
    assert jobs.get_run(run.id) == run and jobs.runs(job.id) == [run]
    assert jobs.get(job.id).last_run_at is not None
    # the run is the job's chat: a session that can be read (and answered) afterwards, in the
    # Inbox because the run delivered into it
    session = store.get_session(run.session_id)
    assert session.title == "Rapport" and session.model == FAKE_MODEL
    assert (session.kind, session.job_id, session.unread) == ("job", job.id, True)
    assert run.delivered and run.note == ""
    first = store.messages(session.id)[0]["content"]
    assert first[0]["text"].startswith("[Gary job] Rapport · agent run · ")
    assert first[-1]["text"] == "Lag dagens rapport"


async def test_a_job_cannot_do_what_needs_approval(config, store: Store):
    jobs = JobStore(store)
    job = jobs.add(name="Rydd", schedule="@daily", prompt="rydd opp")
    recorder = Recorder()
    provider = FakeProvider(
        [
            tool_turn(("t1", "terminal", {"command": "rm -rf /srv/data"})),
            text_turn("Fikk ikke lov."),
        ]
    )
    agent = unattended(config, store, provider, [recorder.tool])

    run = await run_job(agent, jobs, job, default_model=FAKE_MODEL)

    assert recorder.calls == [] and run.status == OK and run.output == "Fikk ikke lov."


async def test_a_failing_job_is_stored_as_an_error(config, store: Store):
    jobs = JobStore(store)
    job = jobs.add(name="Feiler", schedule="@daily", prompt="x", model="fake/annen")
    provider = FakeProvider([[ProviderError("kvoten er brukt opp")]])

    run = await run_job(unattended(config, store, provider), jobs, job, default_model=FAKE_MODEL)

    assert (run.status, run.error) == (ERROR, "kvoten er brukt opp")
    assert store.get_session(run.session_id).model == "fake/annen"


async def test_the_scheduler_runs_what_is_due_and_plans_the_next_run(config, store: Store):
    jobs = JobStore(store)
    job = jobs.add(name="Hver time", schedule="@hourly", prompt="sjekk", now=FRIDAY)
    later = jobs.add(name="I morgen", schedule="0 7 * * *", prompt="x", now=FRIDAY)
    provider = FakeProvider([text_turn("Første."), text_turn("Andre.")])
    scheduler = Scheduler(unattended(config, store, provider), jobs, default_model=FAKE_MODEL)

    assert scheduler.tick(datetime(2026, 11, 20, 15, 59)) == []  # nothing is due yet
    started = scheduler.tick(datetime(2026, 11, 20, 16, 0, 5))
    assert len(started) == 1
    assert jobs.get(job.id).next_run_at == datetime(2026, 11, 20, 17, 0).timestamp()
    assert (await started[0]).output == "Første."
    assert scheduler.tick(datetime(2026, 11, 20, 16, 30)) == []

    (again,) = scheduler.tick(datetime(2026, 11, 20, 17, 0))
    assert (await again).output == "Andre."
    assert [run.output for run in jobs.runs(job.id)] == ["Andre.", "Første."]
    assert jobs.runs(later.id) == []


async def test_a_job_that_is_still_running_is_not_started_again(config, store: Store):
    jobs = JobStore(store)
    job = jobs.add(name="Treg", schedule="* * * * *", prompt="x", now=FRIDAY)
    release = asyncio.Event()
    provider = FakeProvider([[release.wait, *text_turn("Ferdig.")]])
    scheduler = Scheduler(unattended(config, store, provider), jobs, default_model=FAKE_MODEL)

    (first,) = scheduler.tick(datetime(2026, 11, 20, 15, 31))
    await asyncio.sleep(0.05)
    assert scheduler.tick(datetime(2026, 11, 20, 15, 32)) == []  # skipped, not queued
    release.set()
    assert (await first).status == OK
    assert len(jobs.runs(job.id)) == 1


async def test_after_a_restart_missed_runs_are_skipped_and_stale_runs_closed(config, store: Store):
    jobs = JobStore(store)
    job = jobs.add(name="Natt", schedule="0 3 * * *", prompt="x", now=FRIDAY)
    stale = jobs.start_run(job, "en-okt")  # Gary died in the middle of this one

    jobs.skip_missed(datetime(2026, 11, 25, 12, 0))  # back up five days later

    assert jobs.due(datetime(2026, 11, 25, 12, 0)) == []
    assert jobs.get(job.id).next_run_at == datetime(2026, 11, 26, 3, 0).timestamp()
    closed = jobs.get_run(stale)
    assert closed.status == ERROR and "stopped" in closed.error


# cli -----------------------------------------------------------------------------------------


def test_jobs_from_the_command_line(home, capsys, monkeypatch):
    home.mkdir(parents=True)
    (home / "config.toml").write_text(
        'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\n', encoding="utf-8"
    )
    provider = FakeProvider([text_turn("Rapporten er klar.")])
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: provider)

    assert main(["jobs"]) == 0
    assert "No jobs yet." in capsys.readouterr().out
    assert main(["jobs", "add", "Morgenrapport", "--schedule", "0 7 * * *", "--prompt", "Lag"]) == 0
    assert "Added job morgenrapport." in capsys.readouterr().out
    assert main(["jobs", "add", "Feil", "--schedule", "hver dag", "--prompt", "x"]) == 2
    assert "Invalid job: schedule" in capsys.readouterr().err

    assert main(["jobs"]) == 0
    listed = capsys.readouterr().out
    assert "morgenrapport" in listed and "0 7 * * *" in listed and "on" in listed

    assert main(["jobs", "run", "morgenrapport"]) == 0
    assert capsys.readouterr().out.strip() == "Rapporten er klar."
    assert main(["jobs", "runs"]) == 0
    assert "morgenrapport" in capsys.readouterr().out
    assert main(["jobs", "show", "1"]) == 0
    assert "Rapporten er klar." in capsys.readouterr().out

    assert main(["jobs", "disable", "morgenrapport"]) == 0
    assert main(["jobs", "enable", "morgenrapport"]) == 0
    assert main(["jobs", "remove", "morgenrapport"]) == 0
    assert main(["jobs", "remove", "morgenrapport"]) == 1
    assert main(["jobs", "run", "finnes-ikke"]) == 1
    assert main(["jobs", "show", "99"]) == 1
    capsys.readouterr()


def test_every_kind_that_needs_a_script_runs_one_and_the_app_asks_for_all_of_them():
    """The app asks before a trusted job's script runs outside the sandbox (apps/desktop,
    lib/jobkind.ts `runsScript`: every kind but agent). The daemon's own rule and the steps'
    code must say the same, so a kind added later cannot slip past that question."""
    import inspect

    from gary.jobs import runner
    from gary.jobs.runner import JobError, check

    steps = {
        "script": runner._Run.script_job,
        "gate": runner._Run.gate_job,
        "watch": runner._Run.watch_job,
        "agent": runner._Run.agent_turn,
    }
    assert set(steps) == set(runner.KINDS)  # a new kind: add its step here, then the app's rule
    runs_a_script = {
        kind for kind, step in steps.items() if "self.script()" in inspect.getsource(step)
    }
    needs_a_script = set()
    for kind in runner.KINDS:
        try:
            check({"kind": kind, "prompt": "p", "schedule": "0 7 * * *"})
        except JobError as exc:
            assert "needs a script" in str(exc)
            needs_a_script.add(kind)
    assert runs_a_script == needs_a_script == set(runner.KINDS) - {"agent"}
