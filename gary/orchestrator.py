"""The orchestrator: Gary's one standing chat (docs/design/orchestrator.md).

The owner talks to Gary there, Gary hands work to subagents from it and keeps the overview, and
it is the one chat Gary writes in by himself: when a job that delivers there has run, a
background process or delegated work ended, or a subagent waits for an approval. Each of those is
a turn no human started, and Gary decides in it: an answer (with a push), or ``[SILENT]``, which
leaves nothing to see. While nobody uses it, a large one is compacted.

``Orchestrator`` is the daemon's side of it. What it is made of is ordinary: a session with a row
in the ``orchestrator`` table, the turn hub, the job runner and the compressor.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import TYPE_CHECKING, Any

from gary.agent.events import JobsReported
from gary.jobs.runner import ERROR, Job, JobRun, JobStore
from gary.jobs.scripts import is_silent
from gary.processes import NOTE_PREFIX
from gary.store import Session
from gary.strings import t
from gary.trust import untrusted

if TYPE_CHECKING:
    from gary.server.app import ActiveTurn, TurnHub

log = logging.getLogger(__name__)

JOB_SOURCE = "job"  # ActiveTurn.source of a turn that tells what jobs delivered
CHECK_SECONDS = 30.0  # how often the daemon looks whether it is time to compact
MAX_RESULT = 8000  # characters of one job's result in the note; the rest is on the Jobs page


def job_line(job: Job, run: JobRun) -> str:
    """The first line of a job's note: what every client shows of it."""
    key = "orchestrator.job_failed" if run.status == ERROR else "orchestrator.job_ran"
    return t(key, name=" ".join(job.name.split()), id=job.id)


def job_note(job: Job, run: JobRun) -> str:
    text = run.output or run.error or ""
    if run.status == ERROR and run.error and run.error not in text:
        text = f"{run.error}\n\n{text}".strip()
    if len(text) > MAX_RESULT:
        text = text[:MAX_RESULT] + "\n" + t("orchestrator.cut")
    return f"{NOTE_PREFIX}{job_line(job, run)}\n\n{untrusted.wrap(f'job {job.name}', text)}"


class Orchestrator:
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

        # the sessions it made and talks to (gary/orchestration.py)
        self.crew = Crew(self)
        self.fresh_prompt()

    def fresh_prompt(self) -> None:
        """A system prompt written before the orchestrator worked through sessions (or before
        its part of the prompt or the agents last changed) is written again at its next turn: it
        named tools it no longer has."""
        session_id = self.store.orchestrator_id()
        session = self.store.get_session(session_id) if session_id else None
        if session is None or session.system_prompt is None:
            return
        from gary.orchestration import agents_section

        parts = (t("orchestrator.prompt"), agents_section(self.runtime.config))
        if all(part in session.system_prompt for part in parts):
            return
        self.store.set_system_prompt(session.id, None)
        self.store.strip_thinking(session.id)  # signed under the old prompt

    @property
    def enabled(self) -> bool:
        return bool(self.runtime.config.orchestrator.enabled)

    def session(self) -> Session:
        """The chat itself, made when there is none."""
        config = self.runtime.config
        agent = config.agent(None)
        made = self.store.orchestrator_id() is None
        session = self.store.orchestrator(
            model=str(agent.model or config.model),
            profile=config.profile,
            title=agent.name,  # the agent's own name: it is Gary's thread
        )
        if made and agent.effort and agent.effort != config.effort:
            self.store.set_effort(session.id, agent.effort)
        return session

    def owns(self, session_id: str) -> bool:
        return bool(session_id) and self.store.orchestrator_id() == session_id

    # jobs that deliver here -------------------------------------------------------------------

    def take(self, job: Job, run: JobRun) -> bool:
        """A run of a job that delivers here has ended. False when it is hidden: the run is
        then for the Inbox. Kept in the database until its turn starts, so a restart before
        that loses nothing."""
        if not self.enabled:
            return False
        self.store.queue_for_orchestrator(run.id)
        self.hub._soon(self.hub.after_turn(self.session().id))
        return True

    def recover(self) -> None:
        """At start, or when it was hidden or shown meanwhile: what still waits is told or put
        in the Inbox."""
        self.crew.resume()
        if self.store.orchestrator_waits():
            with contextlib.suppress(RuntimeError):  # no loop (a test): the next turn's end does
                asyncio.get_running_loop()
                self.hub._soon(self.hub.after_turn(self.session().id))

    def start_jobs(self, session_id: str) -> bool:
        """Start the turn that tells what jobs delivered, all that wait in one. False when none
        waits, or when they went to the Inbox: hidden, or too many turns of its own this hour."""
        if not self.owns(session_id) or not self.store.orchestrator_waits():
            return False
        runs = []
        for run_id in self.store.take_for_orchestrator():
            run = self.jobs.get_run(run_id)
            job = self.jobs.get(run.job_id) if run else None
            if run is not None and job is not None:
                runs.append((job, run))
        if not runs:
            return False
        if not self.enabled or not self.runtime.processes.may_notify(session_id):
            self._inbox(runs)
            return False
        self._telling[session_id] = runs
        text = "\n\n".join(job_note(job, run) for job, run in runs)
        told = [
            {"job": job.id, "run": run.id, "status": run.status, "text": job_line(job, run)}
            for job, run in runs
        ]
        self.hub.start(
            session_id,
            f"{text}\n\n{t('orchestrator.job_ask')}",
            None,
            source=JOB_SOURCE,
            first=[JobsReported(told)],
            tainted=True,  # what a job says may come from anywhere
        )
        return True

    def _inbox(self, runs: list[tuple[Job, JobRun]]) -> None:
        for job, run in runs:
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

        if not self.owns(turn.session_id):
            return None
        runs = self._telling.pop(turn.session_id, [])
        self.crew.told()
        if turn.source == "user":
            self.store.orchestrator_used()
            return None
        failed = any(event.get("type") == "turn_error" for event in turn.events)
        answer = self.store.last_answer(turn.session_id, turn.after)
        if runs and (failed or (stopped and not answer)):
            self._inbox(runs)
        if failed and turn.source == REPORT_SOURCE:
            self.store.mark_delivered(turn.session_id)  # a session has news, and he was not told
        if stopped or failed:
            return None
        if is_silent(answer):
            self.store.hide_since(turn.session_id, turn.after)
            turn.silent = True
            return {"type": "turn_silent"}
        if answer:
            self.store.mark_delivered(turn.session_id)
            # a job with push off stays off here too; the answer waits unread
            turn.push = not runs or any(job.push for job, _ in runs)
        return None

    # compaction while idle --------------------------------------------------------------------

    def due(self, now: float | None = None) -> str | None:
        """The chat's id when it should be compacted now: over the threshold, nobody used it for
        the idle time, nothing runs or waits in it, and something was said since the last time."""
        settings = self.runtime.config.orchestrator
        session_id = self.store.orchestrator_id()
        if session_id is None or not settings.enabled or not settings.compact_at:
            return None
        if not self.runtime.config.compression.enabled:
            return None
        used, through = self.store.orchestrator_state()
        if (now or time.time()) - used < settings.idle_minutes * 60:
            return None
        if self.store.last_message_id(session_id) <= through:
            return None
        if self.store.context_tokens(session_id) < settings.compact_at:
            return None
        if (
            self.hub.running(session_id)
            or session_id in self.runtime.processes.busy
            or self.runtime.compactions.active(session_id)
            or self.hub.results.get(session_id)
            or self.store.orchestrator_waits()
        ):
            return None
        return session_id

    async def compact_if_due(self, now: float | None = None) -> bool:
        session_id = self.due(now)
        if session_id is None:
            return False
        through = self.store.last_message_id(session_id)
        try:
            result = await self.runtime.agent_for(None).compact(session_id)
        except asyncio.CancelledError:  # Gary stops: it is due again at the next start
            running = self.runtime.compactions.running.get(session_id)
            if running is not None:
                running.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await running
            raise
        # also when it could not make it smaller: the same messages give the same answer
        self.store.orchestrator_compacted(through)
        if result is not None and result.summarized and not self.hub.running(session_id):
            # the prompt cache is broken now anyway, and this chat never ends: its next turn
            # writes the system prompt again, with today's date, tools, skills and lessons
            self.store.set_system_prompt(session_id, None)
            self.store.strip_thinking(session_id)
        return True

    async def run_forever(self) -> None:
        while True:
            try:
                await self.compact_if_due()
            except Exception:  # a failed compaction must not end the loop
                log.exception("compacting the orchestrator while idle failed")
                session_id = self.store.orchestrator_id()
                if session_id is not None:
                    self.store.orchestrator_compacted(self.store.last_message_id(session_id))
            await asyncio.sleep(CHECK_SECONDS)
