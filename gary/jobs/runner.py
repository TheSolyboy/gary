"""Scheduled jobs, at Hermes parity: four kinds, every run stored, deliveries in the Inbox.

- ``agent``: a prompt the job's agent answers on a schedule.
- ``script``: a script in ``$GARY_HOME/scripts`` runs and its stdout is delivered (Hermes'
  ``no_agent``); empty output, or ``{"wakeAgent": false}`` on its last line, delivers nothing.
- ``gate``: the script runs first; its output goes to the agent as data, and empty output (or
  ``wakeAgent: false``) means no agent run and no delivery.
- ``watch``: the script runs every tick; the agent runs only when the output differs from the
  last run that woke it (Hermes' monitor jobs), with a diff of what changed.

A run that delivers lands in the job's chat: a session of kind ``job`` with the job's agent,
listed in the Inbox (the session lists' Jobs group) and unread until opened. The owner can
reply there, and the job's agent answers in the same session. ``continue`` jobs append every
run to one session. ``deliver = "silent"`` keeps a run's answer on the job only (failures are
delivered all the same: a broken job must never be invisible). ``deliver = "main"`` gives the
run to an orchestrator (docs/design/orchestrator.md) instead of the Inbox: a turn there, where
Gary decides whether to tell the owner; without one (hidden, or no daemon) and for a failure the
run is in the Inbox too. ``deliver = "session"`` gives it to a session the same way, whose agent may
act on it; when that session is gone, to the orchestrator it belonged to, else the Inbox, and the
run's note says so. ``only_if``: tell only when that is true, else the run is silent; when the job
could not find out, it failed. Nobody is there to approve
anything during a run, so actions that need approval are refused. The scheduler lives in
``gary serve``; ``gary jobs run`` runs one job right away. Script rules and the silence markers
are in ``gary.jobs.scripts``.
"""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import hashlib
import json
import re
import shutil
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from gary import sandbox
from gary.agent.events import TurnError
from gary.agent.loop import Agent
from gary.config import DEFAULT_AGENT, EFFORTS
from gary.jobs import cron
from gary.jobs import scripts as job_scripts
from gary.store import Session, Store
from gary.trust import untrusted

POLL_SECONDS = 20.0
RUNNING, OK, ERROR = "running", "ok", "error"
KINDS = ("agent", "script", "gate", "watch")
MAIN = "main"
SESSION = "session"
DELIVERIES = ("inbox", "silent", MAIN, SESSION)
MAX_ONLY_IF = 500
ONCE = "once"  # the schedule of a one-time job (its time is ``once_at``)
ONCE_GRACE = 120.0  # seconds a missed one-time job may still start late (Hermes)
RUNS_KEPT = 500  # runs kept per job
ARCHIVES_KEPT = 500  # answer files kept per job in jobs/output/<id>
NOTE_PREFIX = "[Gary job] "
MAX_DIFF = 4000
MAX_SHOWN = 8000

# what a run that delivered nothing says on the Jobs page
NO_OUTPUT = "no output"
GATE_SLEPT = "gate said no"
UNCHANGED = "no change"
SILENT = "silent"


@dataclass(frozen=True)
class Job:
    id: str
    name: str
    schedule: str
    prompt: str
    model: str | None
    cwd: str
    enabled: bool
    created_at: float
    next_run_at: float | None
    last_run_at: float | None
    # "owner" (the app, the API, `gary jobs add` in the owner's own shell) or "agent" (made
    # from inside a command Gary ran). Only an owner job's prompt counts as the owner's words.
    created_by: str = "owner"
    kind: str = "agent"
    script: str = ""
    trusted: bool = False
    agent: str | None = None  # None: Gary
    timeout: int | None = None  # seconds for the whole run; None: no limit (scripts: 1 h)
    env_file: str = ""
    timezone: str = ""  # the schedule's wall clock; "" is this machine's
    once_at: float | None = None
    skills: list[str] = field(default_factory=list)
    effort: str | None = None
    deliver: str = "inbox"
    # deliver "main" or "session": the orchestrator or session it delivers to, its id and name
    deliver_to: str | None = None
    deliver_name: str | None = None
    # deliver "session": that session is deleted; the orchestrator it belongs (or belonged) to
    deliver_gone: bool = False
    deliver_main: str | None = None
    only_if: str = ""  # tell only when this is true; "" is always
    push: bool = True
    continue_session: bool = False
    session_id: str | None = None
    watch_hash: str | None = None
    watch_output: str | None = None
    source: str = ""  # where an imported job came from, e.g. hermes:default/87eaead6c0b7

    @property
    def once(self) -> bool:
        return self.once_at is not None


@dataclass(frozen=True)
class JobRun:
    id: int
    job_id: str
    session_id: str | None
    started_at: float
    finished_at: float | None
    status: str
    output: str
    error: str | None
    delivered: bool = False
    note: str = ""


class JobError(ValueError):
    """A job's fields don't make a job that can run; the message says which and why."""


def slug(name: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return text[:40] or "jobb"


def check(fields: dict[str, Any]) -> dict[str, Any]:
    """Check a whole job's fields (after defaults) the same way for the API, the terminal and
    the importer. Returns them with the schedule normalized. Raises JobError."""
    out = dict(fields)
    kind = out.get("kind") or "agent"
    if kind not in KINDS:
        raise JobError(f"kind must be one of {', '.join(KINDS)}")
    out["kind"] = kind
    if kind != "script" and not str(out.get("prompt") or "").strip():
        raise JobError(f"a {kind} job needs a prompt")
    if kind != "agent" and not str(out.get("script") or "").strip():
        raise JobError(f"a {kind} job needs a script")
    if out.get("deliver", "inbox") not in DELIVERIES:
        raise JobError(f"deliver must be one of {', '.join(DELIVERIES)}")
    effort = out.get("effort")
    if effort is not None and effort not in EFFORTS:
        raise JobError(f"effort must be one of {', '.join(EFFORTS)}, or unset")
    timeout = out.get("timeout")
    if timeout is not None and (not isinstance(timeout, int) or timeout < 1):
        raise JobError("timeout must be a whole number of seconds, at least 1")
    try:
        cron.zone(str(out.get("timezone") or ""))
    except ValueError as exc:
        raise JobError(str(exc)) from exc
    cwd = str(out.get("cwd") or "")
    if cwd and not Path(cwd).is_absolute():
        raise JobError("cwd must be an absolute path")
    if out.get("once_at") is not None:
        out["schedule"] = ONCE
    else:
        try:
            schedule = cron.normalize(str(out.get("schedule") or ""))
            cron.parse(schedule)
        except ValueError as exc:
            raise JobError(f"schedule: {exc}") from exc
        out["schedule"] = schedule
    skills = out.get("skills") or []
    if not isinstance(skills, list) or not all(isinstance(s, str) and s for s in skills):
        raise JobError("skills must be a list of skill names")
    return out


_COLUMNS = [
    "name",
    "schedule",
    "prompt",
    "model",
    "cwd",
    "kind",
    "script",
    "trusted",
    "agent",
    "timeout",
    "env_file",
    "timezone",
    "once_at",
    "skills",
    "effort",
    "deliver",
    "push",
    "continue_session",
    "source",
]
_BOOLS = {"trusted", "push", "continue_session", "enabled"}


def _db(name: str, value: Any) -> Any:
    if name in _BOOLS:
        return int(bool(value))
    if name == "skills":
        return json.dumps(list(value or []))
    if name == "deliver" and value in (MAIN, SESSION):
        # what an older Gary knows; ``orchestrator_jobs`` and ``job_sessions`` say the rest
        return "inbox"
    return value


class JobStore:
    def __init__(self, store: Store, default_zone: str = "") -> None:
        self.store = store
        self.conn: sqlite3.Connection = store.conn
        # The owner's time zone (config timezone) for jobs that don't pin their own.
        self.default_zone = default_zone

    def upcoming(self, job: Job | dict[str, Any], now: datetime) -> float | None:
        """When a job (or checked job fields) would next run after ``now``."""
        return self._upcoming(job, now)

    def _load(self, query: str, values: tuple[Any, ...] = ()) -> list[Job]:
        """Jobs by the end of a SELECT, with ``deliver`` as chosen: "main" is kept beside the
        table (``orchestrator_targets`` says which orchestrator), as "inbox" in it. An older
        Gary's change to "silent" wins over that."""
        which = "FROM orchestrator_targets d WHERE d.job_id = jobs.id"
        name = "SELECT o.name FROM orchestrators o WHERE o.session_id"
        extra = (
            f"(SELECT d.orchestrator_id {which}) AS deliver_to,"
            f" ({name} = (SELECT d.orchestrator_id {which})) AS deliver_name,"
            " js.session_id AS to_session, COALESCE(NULLIF(s.title, ''), js.title) AS to_title,"
            " s.id IS NULL AS deliver_gone, js.orchestrator_id AS deliver_main,"
            " COALESCE(jc.only_if, '') AS only_if"
        )
        joins = (
            "LEFT JOIN job_sessions js ON js.job_id = jobs.id"
            " LEFT JOIN sessions s ON s.id = js.session_id"
            " LEFT JOIN job_conditions jc ON jc.job_id = jobs.id"
        )
        return [
            _job(row)
            for row in self.conn.execute(
                f"SELECT jobs.*, {extra} FROM jobs {joins} {query}", values
            )
        ]

    def _set_session(self, job_id: str, session: Session | None) -> None:
        self.conn.execute("DELETE FROM job_sessions WHERE job_id = ?", (job_id,))
        if session is not None:
            self.conn.execute(
                "INSERT INTO job_sessions (job_id, session_id, title, orchestrator_id)"
                " VALUES (?, ?, ?, (SELECT orchestrator_id FROM orchestrator_members"
                " WHERE session_id = ?))",
                (job_id, session.id, session.title, session.id),
            )

    def _set_only_if(self, job_id: str, only_if: str) -> None:
        self.conn.execute("DELETE FROM job_conditions WHERE job_id = ?", (job_id,))
        if only_if:
            self.conn.execute("INSERT INTO job_conditions VALUES (?, ?)", (job_id, only_if))

    def _session(self, wanted: str | None) -> Session:
        """The session a ``deliver = "session"`` job delivers to, by its id."""
        if not wanted:
            raise JobError("deliver to a session needs deliver_to: the session's id")
        session = self.store.get_session(wanted)
        if session is None:
            raise JobError(f"there is no session '{wanted}'")
        if not self.store.can_take_jobs(session):
            raise JobError("a job can't deliver to a subagent's session or a job's own chat")
        return session

    def _place(self, deliver: str, wanted: str | None) -> tuple[str, str | None, Session | None]:
        """(deliver, the orchestrator's id, the session): an orchestrator named as a session is
        an orchestrator."""
        if deliver == SESSION:
            session = self._session(wanted)
            if not self.store.is_orchestrator(session.id):
                return deliver, None, session
            deliver, wanted = MAIN, session.id
        return deliver, self._target(wanted) if deliver == MAIN else None, None

    def _set_main(self, job_id: str, main: str | None) -> None:
        """``orchestrator_jobs`` has the job too, for an older Gary, which has one of them."""
        if main is None:
            for table in ("orchestrator_jobs", "orchestrator_targets"):
                self.conn.execute(f"DELETE FROM {table} WHERE job_id = ?", (job_id,))
            return
        self.conn.execute("INSERT OR IGNORE INTO orchestrator_jobs VALUES (?)", (job_id,))
        self.conn.execute(
            "INSERT OR REPLACE INTO orchestrator_targets (job_id, orchestrator_id) VALUES (?, ?)",
            (job_id, main),
        )

    def _target(self, wanted: str | None) -> str:
        """The orchestrator a ``deliver = "main"`` job delivers to: the one ``wanted`` names (its
        id or its name), else the one used last."""
        rows = self.conn.execute(
            "SELECT session_id, name, archived_at FROM orchestrators"
            " ORDER BY archived_at IS NOT NULL, used_at DESC, rowid DESC"
        ).fetchall()
        if not rows or (not wanted and rows[0][2] is not None):
            raise JobError("there is no orchestrator to deliver to; make one first")
        if not wanted:
            return str(rows[0][0])
        name = " ".join(str(wanted).split()).casefold()
        for row in rows:
            if row[0] == wanted or str(row[1]).casefold() == name:
                return str(row[0])
        known = ", ".join(str(row[1]) for row in rows)
        raise JobError(f"there is no orchestrator '{wanted}'. Orchestrators: {known}")

    def _upcoming(self, job: Job | dict[str, Any], now: datetime) -> float | None:
        data = job if isinstance(job, dict) else job.__dict__
        if data.get("once_at") is not None:
            return float(data["once_at"])
        parsed = cron.parse(str(data["schedule"]))
        zone = str(data.get("timezone") or "") or self.default_zone
        return cron.next_in_zone(parsed, now, zone).timestamp()

    def add(
        self,
        *,
        name: str,
        schedule: str = "",
        prompt: str = "",
        model: str | None = None,
        cwd: str = "",
        now: datetime | None = None,
        created_by: str = "owner",
        enabled: bool = True,
        job_id: str | None = None,
        **extra: Any,
    ) -> Job:
        """Store a new job (the schedule is checked first). ``extra``: any of the columns in
        ``_COLUMNS`` (kind, script, agent, ...). ``job_id`` picks the id (the importer)."""
        wanted = extra.pop("deliver_to", None)
        only_if = _condition(extra.pop("only_if", ""), str(extra.get("kind") or "agent"))
        unknown = set(extra) - set(_COLUMNS)
        if unknown:
            raise JobError(f"unknown job fields: {', '.join(sorted(unknown))}")
        fields = check(
            {"name": name, "schedule": schedule, "prompt": prompt, "model": model, "cwd": cwd}
            | extra
        )
        place, main, session = self._place(str(fields.get("deliver") or "inbox"), wanted)
        if "deliver" in fields:
            fields["deliver"] = place
        now = now or datetime.now()
        if job_id is None:
            base = slug(name)
            job_id, suffix = base, 1
            while self.get(job_id) is not None:
                suffix += 1
                job_id = f"{base}-{suffix}"
        elif self.get(job_id) is not None:
            raise JobError(f"there is already a job '{job_id}'")
        upcoming = self._upcoming(fields, now) if enabled else None
        columns = [c for c in _COLUMNS if c in fields]
        self.conn.execute(
            f"INSERT INTO jobs (id, {', '.join(columns)}, enabled, created_at, next_run_at,"
            f" created_by) VALUES (?, {', '.join('?' for _ in columns)}, ?, ?, ?, ?)",
            (
                job_id,
                *(_db(c, fields[c]) for c in columns),
                int(enabled),
                now.timestamp(),
                upcoming,
                "agent" if created_by == "agent" else "owner",
            ),
        )
        self._set_main(job_id, main)
        self._set_session(job_id, session)
        self._set_only_if(job_id, only_if)
        job = self.get(job_id)
        assert job is not None
        return job

    def get(self, job_id: str) -> Job | None:
        return next(iter(self._load("WHERE jobs.id = ?", (job_id,))), None)

    def by_source(self, source: str) -> Job | None:
        return next(iter(self._load("WHERE jobs.source = ?", (source,))), None)

    def every(self) -> list[Job]:
        return self._load("ORDER BY jobs.created_at, jobs.id")

    def remove(self, job_id: str) -> bool:
        return self.conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,)).rowcount > 0

    def update(self, job_id: str, *, now: datetime | None = None, **changes: Any) -> Job | None:
        """Change a job in place; the id stays. The whole job is checked again before anything
        is stored, and a new schedule plans the next run from now. ``model=None`` means the
        default model."""
        job = self.get(job_id)
        if job is None:
            return None
        wanted = changes.pop("deliver_to", None)
        kind = str(changes.get("kind") or job.kind)
        only_if = _condition(changes.pop("only_if", job.only_if), kind)
        unknown = set(changes) - set(_COLUMNS)
        if unknown:
            raise JobError(f"unknown job fields: {', '.join(sorted(unknown))}")
        if "once_at" in changes and changes["once_at"] is None and "schedule" not in changes:
            raise JobError("a job that stops being one-time needs a schedule")
        merged = {c: getattr(job, c) for c in _COLUMNS} | changes
        if merged.get("once_at") is None and merged.get("schedule") == ONCE:
            raise JobError("a job that stops being one-time needs a schedule")
        fields = check(merged)
        # a session that is not named again stays, also when it is deleted: the runs say so
        kept = fields["deliver"] == SESSION == job.deliver and wanted in (None, job.deliver_to)
        main: str | None = None
        session: Session | None = None
        if not kept:
            same = fields["deliver"] == job.deliver
            fields["deliver"], main, session = self._place(
                fields["deliver"], wanted or (job.deliver_to if same else None)
            )
        upcoming = job.next_run_at
        timing = {"schedule", "once_at", "timezone"}
        if job.enabled and timing & set(changes):
            upcoming = self._upcoming(fields, now or datetime.now())
        sets = ", ".join(f"{c} = ?" for c in _COLUMNS)
        self.conn.execute(
            f"UPDATE jobs SET {sets}, next_run_at = ? WHERE id = ?",
            (*(_db(c, fields[c]) for c in _COLUMNS), upcoming, job_id),
        )
        self._set_main(job_id, main)
        if not kept:
            self._set_session(job_id, session)
        self._set_only_if(job_id, only_if)
        return self.get(job_id)

    def last_runs(self) -> dict[str, JobRun]:
        """The newest run of every job that has run, by job id."""
        rows = self.conn.execute(
            "SELECT * FROM job_runs WHERE id IN (SELECT MAX(id) FROM job_runs GROUP BY job_id)"
        )
        return {row["job_id"]: _run(row) for row in rows}

    def set_enabled(self, job_id: str, enabled: bool, now: datetime | None = None) -> bool:
        job = self.get(job_id)
        if job is None:
            return False
        upcoming = None
        if enabled:
            now = now or datetime.now()
            upcoming = self._upcoming(job, now)
            if job.once and upcoming is not None and upcoming < now.timestamp() - ONCE_GRACE:
                raise JobError("its one-time run is in the past: give it a new time first")
        self.conn.execute(
            "UPDATE jobs SET enabled = ?, next_run_at = ? WHERE id = ?",
            (int(enabled), upcoming, job_id),
        )
        return True

    def due(self, now: datetime) -> list[Job]:
        return self._load(
            "WHERE jobs.enabled = 1 AND jobs.next_run_at IS NOT NULL AND jobs.next_run_at <= ?"
            " ORDER BY jobs.next_run_at",
            (now.timestamp(),),
        )

    def schedule_next(self, job: Job, now: datetime) -> None:
        if job.once:  # done after this run: off, like a completed Hermes one-shot
            self.conn.execute(
                "UPDATE jobs SET enabled = 0, next_run_at = NULL WHERE id = ?", (job.id,)
            )
            return
        upcoming = self._upcoming(job, now)
        self.conn.execute("UPDATE jobs SET next_run_at = ? WHERE id = ?", (upcoming, job.id))

    def skip_missed(self, now: datetime) -> None:
        """After a restart, plan every job from now instead of firing what was missed. A
        one-time job still starts if it is less than two minutes late; else it is switched off
        with a run that says it was missed."""
        for job in self.due(now):
            if job.once and (job.once_at or 0) >= now.timestamp() - ONCE_GRACE:
                continue
            if job.once:
                missed = self.start_run(job, None)
                self.finish_run(
                    missed, ERROR, "", "Gary was not running at its time, so it did not run."
                )
            self.schedule_next(job, now)
        self.conn.execute(
            "UPDATE job_runs SET status = ?, finished_at = ?, error = ? WHERE status = ?",
            (ERROR, now.timestamp(), "Gary was stopped while this job was running.", RUNNING),
        )

    def start_run(self, job: Job, session_id: str | None) -> int:
        now = time.time()
        cur = self.conn.execute(
            "INSERT INTO job_runs (job_id, session_id, started_at, status) VALUES (?, ?, ?, ?)",
            (job.id, session_id, now, RUNNING),
        )
        self.conn.execute("UPDATE jobs SET last_run_at = ? WHERE id = ?", (now, job.id))
        return int(cur.lastrowid or 0)

    def finish_run(
        self,
        run_id: int,
        status: str,
        output: str,
        error: str | None,
        *,
        session_id: str | None = None,
        delivered: bool = False,
        note: str = "",
    ) -> JobRun:
        self.conn.execute(
            "UPDATE job_runs SET status = ?, finished_at = ?, output = ?, error = ?,"
            " session_id = COALESCE(?, session_id), delivered = ?, note = ? WHERE id = ?",
            (status, time.time(), output, error, session_id, int(delivered), note, run_id),
        )
        run = self.get_run(run_id)
        assert run is not None
        self.conn.execute(
            "DELETE FROM job_runs WHERE job_id = ? AND id NOT IN"
            " (SELECT id FROM job_runs WHERE job_id = ? ORDER BY id DESC LIMIT ?)",
            (run.job_id, run.job_id, RUNS_KEPT),
        )
        return run

    def get_run(self, run_id: int) -> JobRun | None:
        row = self.conn.execute("SELECT * FROM job_runs WHERE id = ?", (run_id,)).fetchone()
        return _run(row) if row else None

    def runs(self, job_id: str | None = None, limit: int = 20) -> list[JobRun]:
        if job_id is None:
            rows = self.conn.execute("SELECT * FROM job_runs ORDER BY id DESC LIMIT ?", (limit,))
        else:
            rows = self.conn.execute(
                "SELECT * FROM job_runs WHERE job_id = ? ORDER BY id DESC LIMIT ?", (job_id, limit)
            )
        return [_run(r) for r in rows]

    def set_note(self, run_id: int, note: str) -> None:
        """Where a run went, when that is not where its job delivers."""
        self.conn.execute("UPDATE job_runs SET note = ? WHERE id = ?", (note, run_id))

    def set_session(self, job_id: str, session_id: str | None) -> None:
        self.conn.execute("UPDATE jobs SET session_id = ? WHERE id = ?", (session_id, job_id))

    def set_watch(self, job_id: str, digest: str, output: str) -> None:
        self.conn.execute(
            "UPDATE jobs SET watch_hash = ?, watch_output = ? WHERE id = ?",
            (digest, output, job_id),
        )


def _condition(text: Any, kind: str) -> str:
    """``only_if`` as it is kept: one line. A script job has none: its script decides, by
    printing nothing."""
    line = " ".join(str(text or "").split())
    if len(line) > MAX_ONLY_IF:
        raise JobError(f"only_if is longer than {MAX_ONLY_IF} characters")
    return "" if kind == "script" else line


def _job(row: sqlite3.Row) -> Job:
    data = dict(row)
    session, title = data.pop("to_session"), data.pop("to_title")
    data["deliver_gone"] = bool(data["deliver_gone"])
    if data["deliver_to"] and data["deliver"] == "inbox":
        data["deliver"] = MAIN
    elif session and data["deliver"] == "inbox":
        data |= {"deliver": SESSION, "deliver_to": session, "deliver_name": title or "untitled"}
    else:
        data["deliver_to"] = data["deliver_name"] = None
    if data["deliver"] != SESSION:
        data["deliver_gone"], data["deliver_main"] = False, None
    for name in _BOOLS:
        data[name] = bool(data[name])
    try:
        skills = json.loads(data.get("skills") or "[]")
    except ValueError:
        skills = []
    data["skills"] = [s for s in skills if isinstance(s, str)] if isinstance(skills, list) else []
    return Job(**data)


def _run(row: sqlite3.Row) -> JobRun:
    data = dict(row)
    data["delivered"] = bool(data["delivered"])
    return JobRun(**data)


def _last_answer(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message["role"] == "assistant":
            return "\n".join(
                b.get("text", "") for b in message["content"] if b.get("type") == "text"
            ).strip()
    return ""


# --- what a run needs from the Gary it runs in --------------------------------------------------


AgentSource = Agent | Callable[[str | None], Agent]


@dataclass
class JobContext:
    """What a run needs besides the agent: Gary's home and sandbox, the skills, which session
    profile an agent's chats carry, and who to tell about a delivery (the phone)."""

    home: Path
    sandbox_on: bool = True
    protect: tuple[str, ...] = ()
    skills: Any = None  # a SkillSet
    profile_for: Callable[[str | None], str] = lambda agent: "default"
    # told about every delivery: (job, run, session id, title, first line)
    on_delivered: Callable[[Job, JobRun, str], None] | None = None
    # takes a run of a ``deliver = "main"`` or "session" job; False: it is for the Inbox
    to_main: Callable[[Job, JobRun], bool] | None = None

    @classmethod
    def from_agent(cls, agent: Agent) -> JobContext:
        on, home, protect = sandbox.settings(agent.config)
        return cls(home=home, sandbox_on=on, protect=protect)

    @classmethod
    def for_runtime(cls, runtime: Any) -> JobContext:
        """The context for jobs in a running Gary (the daemon, or `gary jobs run`)."""
        on, home, protect = sandbox.settings(runtime.config)

        def profile_for(agent: str | None) -> str:
            # Gary's chats keep the profile they always had; other agents' carry their id
            if agent in (None, "", DEFAULT_AGENT) or agent not in runtime.config.agents:
                return str(runtime.config.profile)
            return agent

        return cls(
            home=home,
            sandbox_on=on,
            protect=protect,
            skills=runtime.skills,
            profile_for=profile_for,
        )


def _agent_of(agents: AgentSource, job: Job) -> Agent:
    if isinstance(agents, Agent):
        return agents
    return agents(job.agent)


def _local_now(job: Job) -> datetime:
    where = cron.zone(job.timezone) if job.timezone else None
    return datetime.now(where).astimezone(where) if where else datetime.now().astimezone()


def run_note(job: Job, when: datetime | None = None) -> str:
    """The first line of every run's message in the job's chat (the apps show it as a row)."""
    when = when or _local_now(job)
    return f"{NOTE_PREFIX}{job.name} · {job.kind} run · {when.strftime('%Y-%m-%d %H:%M %Z')}"


def job_hint(job: Job, when: datetime | None = None) -> str:
    when = when or _local_now(job)
    where = (
        "kept in the job's history only; nobody is notified"
        if job.deliver == "silent"
        else f'given to the orchestrator "{job.deliver_name}", which decides whether to tell the '
        "owner"
        if job.deliver == MAIN
        else f'given to the session "{job.deliver_name}", whose agent may act on it'
        if job.deliver == SESSION
        else "delivered to the owner's Inbox in the Gary apps, with a push to his phone"
    )
    only_if = (
        f'Report only if this is true: "{job.only_if}". Find out in this run. If it is not true, '
        "answer exactly [SILENT] and nothing else, whatever else you saw. If you could not find "
        "out (something failed, or was blocked), that is not silence: the run failed, so say so "
        "as described above. "
        if job.only_if
        else ""
    )
    return (
        f'[You are running as the scheduled Gary job "{job.name}". Your final answer is '
        f"{where}: do not try to deliver it yourself or through any other channel. If there "
        "is genuinely nothing new to report, answer exactly [SILENT] and nothing else (a "
        "literal token: never translate it, never combine it with content). If this run must "
        "count as failed, put [CRON_FAILURE] alone on the first line, then why. This is a run "
        "of an existing job: do the task now, and never create or change jobs because the "
        "task talks about schedules. The owner can reply to your answer in this chat. "
        f"{only_if}"
        f"Current time: {when.strftime('%A %Y-%m-%d %H:%M %Z')}.]"
    )


def _skill_blocks(job: Job, ctx: JobContext) -> list[str]:
    if not job.skills:
        return []
    found: list[str] = []
    missing: list[str] = []
    known = getattr(ctx.skills, "skills", {}) if ctx.skills is not None else {}
    for name in job.skills:
        skill = known.get(name)
        if skill is None:
            missing.append(name)
            continue
        try:
            text = skill.file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            missing.append(name)
            continue
        found.append(f'[The job loads the skill "{name}". Its SKILL.md follows.]\n\n{text}')
    if missing:
        found.insert(
            0,
            f"[IMPORTANT: the skill(s) {', '.join(missing)} named by this job could not be "
            "found. Start your answer with a short notice so the owner knows.]",
        )
    return found


def _data_block(heading: str, intro: str, source: str, body: str) -> str:
    return f"## {heading}\n{intro}\n\n{untrusted.wrap(source, body)}"


def watch_block(job: Job, output: str) -> str:
    """What a watch job's agent is told: the first output, or what changed and the output."""
    shown = output if len(output) <= MAX_SHOWN else output[:MAX_SHOWN] + "\n... [output cut]"
    source = f"job {job.name}: output of {job.script}"
    if job.watch_hash is None:
        return _data_block(
            "Watch baseline (first run)",
            "This is the first look at the watched source: there is no earlier output.",
            source,
            shown,
        )
    diff = "\n".join(
        difflib.unified_diff(
            (job.watch_output or "").splitlines(),
            output.splitlines(),
            fromfile="previous",
            tofile="current",
            lineterm="",
        )
    )
    if len(diff) > MAX_DIFF:
        diff = diff[:MAX_DIFF] + "\n... [diff cut]"
    return _data_block(
        "WATCH CHANGE DETECTED",
        "The watched source's output changed since the run that last woke you. The diff "
        "(previous to current) comes first, then the whole current output.",
        source,
        f"--- diff ---\n{diff}\n\n--- current ---\n{shown}",
    )


def digest(output: str) -> str:
    return hashlib.sha256(output.encode("utf-8", errors="replace")).hexdigest()


def delete_answers(home: Path, job_id: str) -> None:
    """The kept answers of a job that is deleted with its chats (``_archive``)."""
    folder = home / "jobs" / "output" / job_id
    if folder.parent == home / "jobs" / "output" and folder.name not in ("", ".", ".."):
        shutil.rmtree(folder, ignore_errors=True)


def _archive(ctx: JobContext, job: Job, prompt: str, answer: str) -> None:
    """The run in the Hermes layout (``## Prompt``, ``## Response``) under
    ``jobs/output/<id>/``, for scripts that read earlier answers (a gate that collects them)."""
    folder = ctx.home / "jobs" / "output" / job.id
    with contextlib.suppress(OSError):
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        text = (
            f"# Cron Job: {job.name}\n\n**Job ID:** {job.id}\n"
            f"**Run Time:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"**Schedule:** {job.schedule}\n\n"
            f"**Prompt Characters:** {len(prompt)}\n## Prompt\n\n{prompt}\n\n"
            f"**Response Characters:** {len(answer)}\n## Response\n\n{answer}\n"
        )
        (folder / f"{stamp}.md").write_text(text, encoding="utf-8")
        files = sorted(folder.glob("*.md"))
        for old in files[: max(0, len(files) - ARCHIVES_KEPT)]:
            old.unlink(missing_ok=True)


@dataclass
class _Outcome:
    status: str = OK
    output: str = ""
    error: str | None = None
    session_id: str | None = None
    delivered: bool = False
    note: str = ""


class _Run:
    """One run of one job, from its script (if any) to its delivery."""

    def __init__(
        self,
        agents: AgentSource,
        jobs: JobStore,
        job: Job,
        *,
        default_model: str,
        ctx: JobContext,
        run_id: int,
    ) -> None:
        self.agents = agents
        self.jobs = jobs
        self.job = job
        self.default_model = default_model
        self.ctx = ctx
        self.run_id = run_id
        self.store: Store | None = None

    async def script(self) -> job_scripts.ScriptResult:
        job, ctx = self.job, self.ctx
        try:
            path = job_scripts.resolve(ctx.home, job.script)
            env = job_scripts.read_env_file(job.env_file)
        except job_scripts.ScriptError as exc:
            return job_scripts.ScriptResult(False, str(exc))
        env |= {
            "GARY_HOME": str(ctx.home),
            "GARY_JOB_ID": job.id,
            "GARY_JOB_NAME": job.name,
            "GARY_JOB_RUN": str(self.run_id),
            "GARY_JOB_OUTPUT_DIR": str(ctx.home / "jobs" / "output" / job.id),
        }
        return await job_scripts.run(
            path,
            home=ctx.home,
            cwd=job.cwd,
            timeout=job.timeout,
            trusted=job.trusted,
            sandbox_on=ctx.sandbox_on,
            protect=ctx.protect,
            env=env,
        )

    def _session(self, agent: Agent) -> str:
        job, store = self.job, agent.store
        model = job.model or (
            agent.config.model if job.agent not in (None, DEFAULT_AGENT) else self.default_model
        )
        if job.continue_session and job.session_id:
            existing = store.get_session(job.session_id)
            if existing is not None:
                if existing.model != model:
                    store.set_model(existing.id, model)
                return existing.id
        session = store.create_job_session(
            job_id=job.id,
            title=job.name,
            model=model,
            cwd=job.cwd,
            profile=self.ctx.profile_for(job.agent),
        )
        if job.effort:
            store.set_effort(session.id, job.effort)
        if job.continue_session:
            self.jobs.set_session(job.id, session.id)
        return session.id

    def _deliver(self, store: Store, session_id: str, *, failed: bool) -> bool:
        if self.job.deliver == "silent" and not failed:
            return False
        if self.job.deliver in (MAIN, SESSION) and not failed:
            return True  # ``run_job`` hands it to that chat, or else to the Inbox
        store.mark_delivered(session_id, error=failed)
        return True

    async def script_job(self) -> _Outcome:
        job = self.job
        result = await self.script()
        agent = _agent_of(self.agents, job)
        store = agent.store
        if result.ok and not job_scripts.wakes(result.output):
            return _Outcome(note=GATE_SLEPT)
        if result.ok and not result.output.strip():
            return _Outcome(note=NO_OUTPUT)
        text = (
            result.output
            if result.ok
            else f'⚠ The script of the job "{job.name}" failed.\n\n{result.output}'
        )
        session_id = self._session(agent)
        store.add_message(session_id, "user", [{"type": "text", "text": run_note(job)}])
        store.add_message(session_id, "assistant", [{"type": "text", "text": text}])
        _archive(self.ctx, job, run_note(job), text)
        delivered = self._deliver(store, session_id, failed=not result.ok)
        return _Outcome(
            status=OK if result.ok else ERROR,
            output=text,
            error=None if result.ok else result.output,
            session_id=session_id,
            delivered=delivered,
        )

    async def gate_job(self) -> _Outcome:
        job = self.job
        result = await self.script()
        if result.ok and not job_scripts.wakes(result.output):
            return _Outcome(note=GATE_SLEPT)
        if result.ok and not result.output.strip():
            return _Outcome(note=NO_OUTPUT)
        source = f"job {job.name}: output of {job.script}"
        block = (
            _data_block(
                "Script Output",
                "The following data was collected by a pre-run script. Use it as context "
                "for your analysis.",
                source,
                result.output,
            )
            if result.ok
            else _data_block(
                "Script Error",
                "The data-collection script failed. Report this to the owner.",
                source,
                result.output,
            )
        )
        outcome = await self.agent_turn([block])
        if job.only_if and not result.ok and outcome.note == SILENT and outcome.session_id:
            # the check itself failed: with a condition, silence would say that all is well
            store = _agent_of(self.agents, job).store
            delivered = self._deliver(store, outcome.session_id, failed=True)
            return _Outcome(ERROR, result.output, result.output, outcome.session_id, delivered)
        return outcome

    async def watch_job(self) -> _Outcome:
        job = self.job
        result = await self.script()
        agent = _agent_of(self.agents, job)
        if not result.ok:
            # a source that fails is an error, never a change: the stored output stays
            session_id = self._session(agent)
            text = f'⚠ The watched script of the job "{job.name}" failed.\n\n{result.output}'
            agent.store.add_message(session_id, "user", [{"type": "text", "text": run_note(job)}])
            agent.store.add_message(session_id, "assistant", [{"type": "text", "text": text}])
            delivered = self._deliver(agent.store, session_id, failed=True)
            return _Outcome(ERROR, text, result.output, session_id, delivered)
        seen = digest(result.output)
        if job.watch_hash is not None and seen == job.watch_hash:
            return _Outcome(note=UNCHANGED)
        block = watch_block(job, result.output)
        # what woke the agent is remembered now, so a failed agent run doesn't alert again
        self.jobs.set_watch(job.id, seen, result.output)
        return await self.agent_turn([block])

    async def agent_turn(self, data: list[str] | None = None) -> _Outcome:
        job = self.job
        agent = _agent_of(self.agents, job)
        store = agent.store
        session_id = self._session(agent)
        self.jobs.conn.execute(
            "UPDATE job_runs SET session_id = ? WHERE id = ?", (session_id, self.run_id)
        )
        when = _local_now(job)
        preface = [run_note(job, when), job_hint(job, when), *_skill_blocks(job, self.ctx)]
        preface += data or []
        error: str | None = None
        cwd = Path(job.cwd) if job.cwd else None
        try:
            # the prompt counts as the owner's words only when a human created the job
            async for event in agent.run_turn(
                session_id,
                job.prompt,
                cwd=cwd,
                speaker=f"job:{job.id}",
                preface=[{"type": "text", "text": text} for text in preface],
                tainted=bool(data),
                auto_memory=False,
            ):
                if isinstance(event, TurnError):
                    error = event.message
        finally:
            # A job is over when its turn is: what it left running in the background goes too.
            if agent.processes is not None:
                with contextlib.suppress(Exception):
                    await asyncio.shield(agent.processes.kill_session(session_id))
        answer = _last_answer(store.messages(session_id))
        _archive(self.ctx, job, "\n\n".join([*preface, job.prompt]), answer)
        if error is None:
            error = job_scripts.failure(answer)
        if error is not None:
            if store.messages(session_id)[-1]["role"] == "user":
                note = f"⚠ The job failed: {error}"
                store.add_message(session_id, "assistant", [{"type": "text", "text": note}])
            delivered = self._deliver(store, session_id, failed=True)
            return _Outcome(ERROR, answer, error, session_id, delivered)
        if job_scripts.is_silent(answer):
            return _Outcome(OK, answer, None, session_id, False, SILENT)
        answer = job_scripts.strip_trailing_marker(answer)
        delivered = self._deliver(store, session_id, failed=False)
        return _Outcome(OK, answer, None, session_id, delivered)


def _deliver_failure(
    agents: AgentSource, jobs: JobStore, work: _Run, run_id: int, error: str | None
) -> str:
    agent = _agent_of(agents, work.job)
    store = agent.store
    started = jobs.get_run(run_id)
    session_id = (started.session_id if started else None) or work._session(agent)
    messages = store.messages(session_id)
    if not messages or messages[-1]["role"] != "user":
        store.add_message(session_id, "user", [{"type": "text", "text": run_note(work.job)}])
    store.add_message(
        session_id, "assistant", [{"type": "text", "text": f"⚠ The job failed: {error}"}]
    )
    store.mark_delivered(session_id, error=True)
    return session_id


async def run_job(
    agents: AgentSource,
    jobs: JobStore,
    job: Job,
    *,
    default_model: str,
    ctx: JobContext | None = None,
) -> JobRun:
    """Run one job to the end and store what it did. ``agents`` is the agent to run it with,
    or a function from the job's agent id to one; either must refuse approvals."""
    first = agents if isinstance(agents, Agent) else agents(None)
    ctx = ctx or JobContext.from_agent(first)
    run_id = jobs.start_run(job, None)
    work = _Run(agents, jobs, job, default_model=default_model, ctx=ctx, run_id=run_id)
    steps = {
        "script": work.script_job,
        "gate": work.gate_job,
        "watch": work.watch_job,
        "agent": work.agent_turn,
    }
    try:
        outcome = await asyncio.wait_for(steps[job.kind](), job.timeout or None)
    except asyncio.CancelledError:
        session = jobs.get_run(run_id)
        sid = session.session_id if session else None
        output = _last_answer(first.store.messages(sid)) if sid else ""
        jobs.finish_run(run_id, ERROR, output, "Interrupted.")
        raise
    except TimeoutError:
        outcome = _Outcome(ERROR, "", f"The run took longer than its {job.timeout} s limit.")
    except Exception as exc:  # a job must never take the scheduler down
        outcome = _Outcome(ERROR, "", f"{type(exc).__name__}: {exc}")
    if outcome.status == ERROR and not outcome.delivered:
        # a failure outside the run's own steps (a time limit, a crash) goes to the Inbox too
        with contextlib.suppress(Exception):
            outcome.session_id = _deliver_failure(agents, jobs, work, run_id, outcome.error)
            outcome.delivered = True
    run = jobs.finish_run(
        run_id,
        outcome.status,
        outcome.output,
        outcome.error,
        session_id=outcome.session_id,
        delivered=outcome.delivered,
        note=outcome.note,
    )
    if run.delivered and run.session_id:
        taken = False
        if job.deliver in (MAIN, SESSION) and ctx.to_main is not None:
            with contextlib.suppress(Exception):
                taken = ctx.to_main(job, run)
        if not taken:
            if job.deliver in (MAIN, SESSION):
                first.store.mark_delivered(run.session_id, error=run.status == ERROR)
            if ctx.on_delivered is not None:
                with contextlib.suppress(Exception):  # a listener must never fail a run
                    ctx.on_delivered(job, run, run.session_id)
        run = jobs.get_run(run_id) or run  # with where it went, if not to that chat
    return run


class Scheduler:
    """Runs due jobs. One job never runs twice at the same time."""

    def __init__(
        self,
        agent: AgentSource,
        jobs: JobStore,
        *,
        default_model: str,
        ctx: JobContext | None = None,
    ) -> None:
        self.agent = agent
        self.jobs = jobs
        self.default_model = default_model
        self.ctx = ctx
        self._running: dict[str, asyncio.Task[JobRun]] = {}
        # called with each run that finished
        self.on_finished: Callable[[Job, JobRun], None] | None = None

    def running(self, job_id: str) -> bool:
        return job_id in self._running

    def start(self, job: Job) -> asyncio.Task[JobRun] | None:
        """Start one run now, unless that job is running already."""
        if job.id in self._running:
            return None
        task = asyncio.create_task(
            run_job(self.agent, self.jobs, job, default_model=self.default_model, ctx=self.ctx)
        )
        self._running[job.id] = task
        task.add_done_callback(lambda done, job=job: self._finished(job, done))
        return task

    def tick(self, now: datetime | None = None) -> list[asyncio.Task[JobRun]]:
        """Start everything that is due. Returns the tasks that were started."""
        now = now or datetime.now()
        started = []
        for job in self.jobs.due(now):
            self.jobs.schedule_next(job, now)
            task = self.start(job)  # None: the previous run is still going; skip this slot
            if task is not None:
                started.append(task)
        return started

    def _finished(self, job: Job, task: asyncio.Task[JobRun]) -> None:
        self._running.pop(job.id, None)
        if self.on_finished is None or task.cancelled() or task.exception() is not None:
            return
        with contextlib.suppress(Exception):  # a listener must never take the scheduler down
            self.on_finished(job, task.result())

    async def run_forever(self) -> None:
        self.jobs.skip_missed(datetime.now())
        try:
            while True:
                self.tick()
                await asyncio.sleep(POLL_SECONDS)
        finally:
            for task in list(self._running.values()):
                task.cancel()
            for task in list(self._running.values()):
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
