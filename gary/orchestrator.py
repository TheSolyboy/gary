"""The orchestrators (docs/design/orchestrator.md): one standing chat for each project.

The owner talks to one there, it hands the work to sessions of its own (gary/orchestration.py) and
keeps the overview. It is also a chat Gary writes in by himself: when a job that delivers there has
run, or when its sessions have news. Each of those is a turn no human started, and Gary decides in
it: an answer (with a push), or ``[SILENT]``, which leaves nothing to see. While nobody uses it, a
large one is compacted.

``Orchestrators`` is the daemon's side of them. What one is made of is ordinary: a session with a
row in the ``orchestrators`` table, the turn hub, the job runner and the compressor. Nothing is
shared between two of them.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gary.agent.events import JobsReported
from gary.config import EFFORTS
from gary.jobs.runner import ERROR, SESSION, Job, JobRun, JobStore
from gary.jobs.scripts import is_silent
from gary.processes import NOTE_PREFIX
from gary.store import OrchestratorRow
from gary.strings import t
from gary.trust import untrusted

if TYPE_CHECKING:
    from gary.server.app import ActiveTurn, TurnHub

log = logging.getLogger(__name__)

JOB_SOURCE = "job"  # ActiveTurn.source of a turn that tells what jobs delivered
CHECK_SECONDS = 30.0  # how often the daemon looks whether it is time to compact
MAX_RESULT = 8000  # characters of one job's result in the note; the rest is on the Jobs page
MAX_NAME = 80
MAX_INSTRUCTIONS = 16_000
# what `to` in the jobs tool means already
TAKEN_NAMES = ("main", "inbox", "silent", "here")


class SettingsError(ValueError):
    """A setting of an orchestrator that can't be: why, for the owner or the model.
    ``status``: the HTTP status of the answer."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def check_settings(
    store: Any, body: dict[str, Any], check_model: Any, *, row: OrchestratorRow | None = None
) -> dict[str, Any]:
    """The settings in ``body`` (POST and PATCH /v1/orchestrators, the terminal), checked. A
    setting that is not there is not in the answer; a name is needed for a new one (no ``row``).
    ``model`` and ``effort`` are the orchestrator's own, null for the default."""
    known = {
        "name",
        "instructions",
        "folder",
        "session_model",
        "session_effort",
        "model",
        "effort",
        *(("archived",) if row is not None else ()),
    }
    if not isinstance(body, dict):
        raise SettingsError("send the settings as a JSON object")
    unknown = set(body) - known
    if unknown:
        raise SettingsError(f"unknown settings: {', '.join(sorted(unknown))}")
    out: dict[str, Any] = {}
    if row is None or "name" in body:
        name = body.get("name")
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not name:
            raise SettingsError("name must be a non-empty string")
        if len(name) > MAX_NAME:
            raise SettingsError(f"the name is longer than {MAX_NAME} characters")
        if name.casefold() in TAKEN_NAMES:
            raise SettingsError(f"'{name}' cannot be a name: jobs use that word")
        other = store.orchestrator_named(name)
        if other is not None and (row is None or other.id != row.id):
            where = ", archived" if other.archived else ""
            raise SettingsError(
                f"there is already an orchestrator named '{other.name}'{where}", 409
            )
        out["name"] = name
    if "instructions" in body:
        text = body["instructions"]
        text = "" if text is None else text
        if not isinstance(text, str):
            raise SettingsError("instructions must be text")
        if len(text) > MAX_INSTRUCTIONS:
            raise SettingsError(
                f"the instructions are {len(text)} characters; the most is {MAX_INSTRUCTIONS}"
            )
        out["instructions"] = text.strip()
    if "folder" in body:
        folder = body["folder"]
        if folder is not None and not isinstance(folder, str):
            raise SettingsError("folder must be a path, or null")
        out["folder"] = None
        if folder and folder.strip():
            path = Path(folder.strip()).expanduser()
            if not path.is_absolute():
                raise SettingsError("folder must be an absolute path")
            if not path.is_dir():
                raise SettingsError(f"{path} is not a folder on Gary's machine")
            out["folder"] = str(path)
    for key in ("session_model", "model"):
        if key in body:
            model = body[key] or None
            if model is not None:
                if not isinstance(model, str):
                    raise SettingsError(f"{key} must be a model, or null")
                check_model(model)
            out[key] = model
    for key in ("session_effort", "effort"):
        if key in body:
            effort = body[key] or None
            if effort is not None and effort not in EFFORTS:
                raise SettingsError(f"{key} must be one of {', '.join(EFFORTS)}, or null")
            out[key] = effort
    if "archived" in body:
        if not isinstance(body["archived"], bool):
            raise SettingsError("archived must be true or false")
        out["archived"] = body["archived"]
    return out


def create(store: Any, config: Any, fields: dict[str, Any]) -> OrchestratorRow:
    """A new orchestrator from checked settings. It is Gary's: his profile, model and memory."""
    fields = dict(fields)
    agent = config.agent(None)
    model = fields.pop("model", None) or str(agent.model or config.model)
    effort = fields.pop("effort", None)
    if effort is None and agent.effort and agent.effort != config.effort:
        effort = agent.effort
    row = store.create_orchestrator(model=model, profile=config.profile, **fields)
    if effort is not None:
        store.set_effort(row.id, effort)
    return row


def job_line(job: Job, run: JobRun) -> str:
    """The first line of a job's note: what every client shows of it."""
    key = "orchestrator.job_failed" if run.status == ERROR else "orchestrator.job_ran"
    return t(key, name=" ".join(job.name.split()), id=job.id)


def job_note(job: Job, run: JobRun, chat: str = "") -> str:
    """``chat``: where it is told, when that may not be where the job delivers."""
    text = run.output or run.error or ""
    if run.status == ERROR and run.error and run.error not in text:
        text = f"{run.error}\n\n{text}".strip()
    if len(text) > MAX_RESULT:
        text = text[:MAX_RESULT] + "\n" + t("orchestrator.cut")
    moved = ""
    if chat and job.deliver == SESSION and job.deliver_to != chat:
        moved = "\n" + t("orchestrator.job_moved", title=job.deliver_name)
    data = untrusted.wrap(f"job {job.name}", text)
    return f"{NOTE_PREFIX}{job_line(job, run)}{moved}\n\n{data}"


class Orchestrators:
    def __init__(self, runtime: Any, hub: TurnHub, jobs: JobStore) -> None:
        self.runtime = runtime
        self.store = runtime.store
        self.hub = hub
        self.jobs = jobs
        # puts a run in the job's own chat in the Inbox instead (the app: marks it and pushes)
        self.to_inbox: Any = None
        # the runs a turn that is going now tells about, by chat
        self._telling: dict[str, list[tuple[Job, JobRun]]] = {}
        from gary.orchestration import Crew

        self.store.adopt_orchestrator()  # what an older Gary did here after a rollback
        # the sessions they made and talk to (gary/orchestration.py)
        self.crew = Crew(self)

    def fresh_prompt(self, session_id: str) -> None:
        """Before a turn: a system prompt written before the orchestrator's settings, the agents,
        the models or its part of the prompt last changed is written again."""
        session = self.store.get_session(session_id)
        if session is None or session.system_prompt is None:
            return
        from gary.orchestration import main_sections

        parts = main_sections(self.store, self.runtime.config, session_id)
        if all(part in session.system_prompt for part in parts):
            return
        self.store.set_system_prompt(session.id, None)
        self.store.strip_thinking(session.id)  # signed under the old prompt

    @property
    def enabled(self) -> bool:
        return bool(self.runtime.config.orchestrator.enabled)

    def last_used(self) -> OrchestratorRow | None:
        """The one an app from before there were several opens (POST /v1/orchestrator)."""
        return next(iter(self.store.orchestrators()), None)

    def owns(self, session_id: str) -> bool:
        return bool(session_id) and self.store.is_orchestrator(session_id)

    def awake(self, session_id: str) -> bool:
        """Whether something may start by itself in this orchestrator: shown, not archived."""
        row = self.store.orchestrator(session_id)
        return self.enabled and row is not None and not row.archived

    def archived(self, session_id: str) -> bool:
        """The chat is an archived orchestrator, or a session of one: nothing starts there."""
        row = self.store.orchestrator(self.crew.main_of(session_id) or session_id)
        return row is not None and row.archived

    # the settings, and what the apps show ------------------------------------------------------

    def describe(self, row: OrchestratorRow) -> dict[str, Any]:
        session = self.store.get_session(row.id)
        assert session is not None
        states = self.crew.states(row.id)
        unread = self.store.unread([row.id])
        waiting_on, status = self.crew.doing(row.id)
        members = self.store.members(row.id)
        return {
            "id": row.id,
            "name": row.name,
            "archived": row.archived,
            "instructions": row.instructions,
            "folder": row.folder,
            "session_model": row.session_model,
            "session_effort": row.session_effort,
            "model": session.model,
            "effort": session.effort,
            "counts": {
                name: sum(1 for state in states.values() if state == name)
                for name in ("waiting", "working", "idle", "resolved")
            },
            "unread": row.id in unread,
            "unread_error": unread.get(row.id, False),
            "running": self.hub.running(row.id) is not None,
            "waiting_on": waiting_on,
            "last_activity": max([session.updated_at, *(m.updated_at for m in members)]),
            "status": status,
            "created_at": row.created_at,
        }

    def listed(self, *, archived: bool = False) -> list[dict[str, Any]]:
        found = [self.describe(row) for row in self.store.orchestrators(archived=archived)]
        return sorted(found, key=lambda one: -one["last_activity"])

    def waiting(self) -> int:
        """How many sessions of the orchestrators wait on the owner."""
        if not self.enabled:
            return 0
        return sum(
            sum(1 for state in self.crew.states(row.id).values() if state == "waiting")
            for row in self.store.orchestrators()
        )

    async def change(self, row: OrchestratorRow, fields: dict[str, Any]) -> OrchestratorRow:
        """Checked settings of one that exists. Its sessions keep what they started with."""
        fields = dict(fields)
        if "model" in fields:
            config = self.runtime.config
            default = str(config.agent(None).model or config.model)
            self.store.set_model(row.id, fields.pop("model") or default)
        if "effort" in fields:
            self.store.set_effort(row.id, fields.pop("effort"))
        archived = fields.pop("archived", row.archived)
        self.store.change_orchestrator(row.id, **fields)
        if archived and not row.archived:
            await self.archive(row.id)
        elif row.archived and not archived:
            self.store.change_orchestrator(row.id, archived_at=None)
            self.recover()
            for session_id in (row.id, *self.crew.ids_of(row.id)):
                self.hub._soon(self.hub.after_turn(session_id))
        found = self.store.orchestrator(row.id)
        assert found is not None
        return found

    async def archive(self, session_id: str) -> None:
        """Hidden from the lists, and at rest: its turns and those of its sessions stop, what
        waited to be sent there is dropped, and its jobs deliver to the Inbox."""
        self.store.change_orchestrator(session_id, archived_at=time.time())
        await self.crew.halt(session_id)
        members = self.crew.ids_of(session_id)
        for member in members:
            await self.crew.halt(member)
        for chat in (session_id, *members):
            self._inbox(self._runs(chat), t("jobs.went_archived"))

    # jobs that deliver here -------------------------------------------------------------------

    def take(self, job: Job, run: JobRun) -> bool:
        """A run of a job that delivers to an orchestrator or a session has ended. False when they
        are hidden, or it is archived or gone: the run is then for the Inbox. Kept in the database
        until its turn starts, so a restart before that loses nothing."""
        if job.deliver == SESSION:
            return self._take_for_session(job, run)
        if not job.deliver_to or not self.awake(job.deliver_to):
            return False
        self.store.queue_for_orchestrator(run.id)
        self.hub._soon(self.hub.after_turn(job.deliver_to))
        return True

    def _take_for_session(self, job: Job, run: JobRun) -> bool:
        """The session, resolved or not (it is open again when the turn starts); a deleted one's
        orchestrator instead, else the Inbox. The run's note says when it is not the session."""
        chat = job.deliver_to or ""
        main = self.crew.main_of(chat)
        if self.store.get_session(chat) is not None:
            if main is not None and not self.awake(main):
                archived = self.archived(chat)
                self._went(job, run, t("jobs.went_archived" if archived else "jobs.went_hidden"))
                return False
        elif job.deliver_main and self.awake(job.deliver_main):
            chat = job.deliver_main
            name = self.crew.name(chat)
            self.jobs.set_note(run.id, t("jobs.went_main", title=job.deliver_name, name=name))
        else:
            self._went(job, run, t("jobs.went_deleted"))
            return False
        self.store.queue_delivery(run.id, chat)
        self.hub._soon(self.hub.after_turn(chat))
        return True

    def _went(self, job: Job, run: JobRun, why: str) -> None:
        """A run for a session is in the Inbox instead: the run and its chat there say why."""
        if job.deliver != SESSION:
            return
        self.jobs.set_note(run.id, t("jobs.went", title=job.deliver_name, why=why))
        if run.session_id and self.store.get_session(run.session_id) is not None:
            self.store.add_message(
                run.session_id,
                "assistant",
                [{"type": "text", "text": t("jobs.went_inbox", why=why, title=job.deliver_name)}],
            )

    def waits(self, session_id: str) -> bool:
        """Whether a job's result waits to be told in this chat."""
        return self.store.deliveries_wait(session_id) or (
            self.owns(session_id) and self.store.orchestrator_waits(session_id)
        )

    def rehome(self) -> None:
        """A chat was deleted, or Gary starts: what waited for one that is gone goes where its
        job's results go now."""
        for chat in self.store.delivery_chats():
            if self.store.get_session(chat) is None:
                for job, run in self._runs(chat):
                    if not self.take(job, run):
                        self._inbox([(job, run)])

    def telling(self, session_id: str) -> bool:
        """Whether the turn that runs in this chat is one a job's result started."""
        return session_id in self._telling

    def _runs(self, session_id: str | None) -> list[tuple[Job, JobRun]]:
        """The runs that wait to be told there (None: that no orchestrator is told), taken."""
        runs = []
        waiting = self.store.take_for_orchestrator(session_id)
        if session_id is not None:
            waiting += self.store.take_deliveries(session_id)
        for run_id in waiting:
            run = self.jobs.get_run(run_id)
            job = self.jobs.get(run.job_id) if run else None
            if run is not None and job is not None:
                runs.append((job, run))
        return runs

    def recover(self) -> None:
        """At start, or when they were hidden or shown meanwhile: what still waits is told or put
        in the Inbox."""
        self._inbox(self._runs(None))
        self.rehome()
        for row in self.store.orchestrators():
            self.crew.resume(row.id)
        chats = [row.id for row in self.store.orchestrators()] + self.store.delivery_chats()
        for chat in dict.fromkeys(chats):
            if self.waits(chat):
                with contextlib.suppress(RuntimeError):  # no loop (a test): the next turn does
                    asyncio.get_running_loop()
                    self.hub._soon(self.hub.after_turn(chat))

    def start_jobs(self, session_id: str) -> bool:
        """Start the turn that tells what jobs delivered, all that wait in one. False when none
        waits, or when they went to the Inbox: hidden, or too many turns of its own this hour."""
        if not self.waits(session_id):
            return False
        mine = self.owns(session_id)
        if not mine and self.runtime.compactions.active(session_id):
            return False  # its end starts what waits (TurnHub.compaction)
        runs = self._runs(session_id)
        if not runs:
            return False
        main = session_id if mine else self.crew.main_of(session_id)
        if main is not None and not self.awake(main):
            self._inbox(runs, t("jobs.went_hidden"))
            return False
        if not self.runtime.processes.may_notify(session_id):
            self._inbox(runs, t("jobs.went_too_many"))
            return False
        self._telling[session_id] = runs
        text = "\n\n".join(job_note(job, run, session_id) for job, run in runs)
        ask = "orchestrator.job_ask"
        if not mine:
            failed = any(run.status == ERROR for _, run in runs)
            ask = "jobs.session_ask_failed" if failed else "jobs.session_ask"
        told = [
            {"job": job.id, "run": run.id, "status": run.status, "text": job_line(job, run)}
            for job, run in runs
        ]
        self.hub.start(
            session_id,
            f"{text}\n\n{t(ask)}",
            None,
            source=JOB_SOURCE,
            first=[JobsReported(told)],
            tainted=True,  # what a job says may come from anywhere
        )
        return True

    def _inbox(self, runs: list[tuple[Job, JobRun]], why: str = "") -> None:
        for job, run in runs:
            if why:
                self._went(job, run, why)
            if self.to_inbox is not None and run.session_id:
                with contextlib.suppress(Exception):
                    self.to_inbox(job, run)

    # turns nobody asked for -------------------------------------------------------------------

    def hint(self, session_id: str, source: str) -> str:
        """What the note of a turn Gary starts here says on top: silence is allowed."""
        from gary.orchestration import REPORT_SOURCE

        if source in ("user", JOB_SOURCE, REPORT_SOURCE) or not self.owns(session_id):
            return ""
        return "\n\n" + t("orchestrator.may_be_silent")

    def ended(self, turn: ActiveTurn, *, stopped: bool) -> dict[str, Any] | None:
        """A turn here is over. One a person started counts as use. In one Gary started, his
        silence hides the turn (the event for the clients that follow it is returned), and an
        answer makes the chat unread. A job turn that failed puts its runs in the Inbox."""
        from gary.orchestration import REPORT_SOURCE

        mine = self.owns(turn.session_id)
        if not mine and turn.source != JOB_SOURCE:
            return None
        runs = self._telling.pop(turn.session_id, [])
        if mine:
            self.crew.told(turn.session_id)
        if turn.source == "user":
            self.store.orchestrator_used(turn.session_id)
            return None
        failed = turn.failed
        answer = self.store.last_answer(turn.session_id, turn.after)
        if runs and (failed or (stopped and not answer)):
            self._inbox(runs, t("jobs.went_failed"))
        if failed and turn.source == REPORT_SOURCE:
            # a session has news, and he was not told
            self.store.mark_delivered(turn.session_id, error=True)
        if stopped or failed:
            return None
        if is_silent(answer):
            # a job that failed is never kept quiet: with a condition, or for a session, it is
            # told in the Inbox when it is not told here
            self._inbox(
                [
                    (job, run)
                    for job, run in runs
                    if run.status == ERROR and (job.only_if or job.deliver == SESSION)
                ]
            )
            self.store.hide_since(turn.session_id, turn.after)
            turn.silent = True
            return {"type": "turn_silent"}
        if answer:
            if mine:
                self.store.mark_delivered(turn.session_id)
            # a job with push off stays off here too; the answer waits unread. What a session of
            # an orchestrator answers goes to that one, which decides
            made = self.crew.made(turn.session_id)
            turn.push = not made and (not runs or any(job.push for job, _ in runs))
        return None

    # compaction while idle --------------------------------------------------------------------

    def due(self, now: float | None = None) -> list[str]:
        """Those that should be compacted now: over the threshold, nobody used it for the idle
        time, nothing runs or waits in it, and something was said since the last time."""
        settings = self.runtime.config.orchestrator
        if not settings.enabled or not settings.compact_at:
            return []
        if not self.runtime.config.compression.enabled:
            return []
        latest = (now or time.time()) - settings.idle_minutes * 60
        return [
            row.id
            for row in self.store.orchestrators()
            if row.used_at <= latest
            and self.store.last_message_id(row.id) > row.compacted_through
            and self.store.context_tokens(row.id) >= settings.compact_at
            and not (
                self.hub.running(row.id)
                or row.id in self.runtime.processes.busy
                or self.runtime.compactions.active(row.id)
                or self.hub.results.get(row.id)
                or self.store.orchestrator_waits(row.id)
            )
        ]

    async def compact(self, session_id: str) -> None:
        through = self.store.last_message_id(session_id)
        try:
            session = self.store.get_session(session_id)
            result = await self.runtime.agent_of(session).compact(session_id)
        except asyncio.CancelledError:  # Gary stops: it is due again at the next start
            running = self.runtime.compactions.running.get(session_id)
            if running is not None:
                running.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await running
            raise
        except Exception:  # a failed compaction must not end the loop, nor stop the others
            log.exception("compacting an orchestrator while idle failed")
            self.store.orchestrator_compacted(session_id, through)
            return
        # also when it could not make it smaller: the same messages give the same answer
        self.store.orchestrator_compacted(session_id, through)
        if result is not None and result.summarized and not self.hub.running(session_id):
            # the prompt cache is broken now anyway, and this chat never ends: its next turn
            # writes the system prompt again, with today's date, tools, skills and lessons
            self.store.set_system_prompt(session_id, None)
            self.store.strip_thinking(session_id)

    async def run_forever(self) -> None:
        while True:
            try:
                for session_id in self.due():
                    if session_id in self.due():  # one before it took a while
                        await self.compact(session_id)
            except Exception:
                log.exception("looking for orchestrators to compact failed")
            await asyncio.sleep(CHECK_SECONDS)
