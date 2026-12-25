"""The orchestrators' sessions (docs/design/orchestrator.md): how one works without doing work.

An orchestrator (gary/orchestrator.py) has no terminal, files or web. When there is work it
starts an ordinary session with an agent and writes to it as the owner writes to Gary (the
``sessions`` tool, gary/tools/sessions.py). ``Crew`` is the daemon's side of that:

- it makes the session, marks it as that orchestrator's (``orchestrator_members``) and starts its
  turn at once; a message sent while a turn runs there waits in ``orchestrator_outbox`` and goes
  when that turn ends, as the owner's would;
- its messages are stored as user messages with ``meta.from = "orchestrator"`` and no speaker: to
  the trust check they are the agent's words, never the owner's (docs/design/security.md). One
  written after outside content is marked ``meta.outside`` (``TurnHub.start``), so the check
  goes on from it;
- when a turn there ends, or one waits on the owner (an approval, a question), that is put in
  ``orchestrator_reports``. A short moment later the reports that are there come back to the
  orchestrator as one turn (source ``sessions``), within the notify cap of 10 an hour; over it they
  go with the owner's next message there. They leave the table when the turn that tells them has
  ended, so a restart loses none, and a turn there that a restart cut off is reported too;
- it keeps the right panel (``panel``): the sessions by state, sent to the orchestrator's
  ``/watch`` as ``orchestrator_sessions`` whenever one changes.

Approvals and questions stay in their sessions: the owner answers them there, on screen.

There is one ``Crew`` for all of them, and everything in it is kept by orchestrator (``main``, the
id of its session): one never writes in, stops, resolves or hears of a session another one made.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gary.agent.events import FromOrchestrator, SessionsReported
from gary.config import DEFAULT_AGENT, EFFORTS, Config, ConfigError
from gary.processes import NOTE_PREFIX
from gary.providers.catalog import Catalog, ModelGroup, model_groups
from gary.store import Member, Session
from gary.strings import t
from gary.tools.base import ToolResult
from gary.trust import untrusted

if TYPE_CHECKING:
    from gary.orchestrator import Orchestrators
    from gary.server.app import ActiveTurn

SOURCE = "orchestrator"  # ActiveTurn.source of a turn the orchestrator started in a session
REPORT_SOURCE = "sessions"  # ActiveTurn.source of the turn that tells it what came back
MADE_BY = "orchestrator"
REPORT_WAIT = 2.0  # seconds to gather the reports of turns that end close together
PANEL_WAIT = 0.2  # seconds to gather changes before the panel is sent again
MAX_WORKING = 8  # its sessions working at once
LISTED = 30  # sessions in the tool's list
CREW_LISTED = 15  # sessions in the list that goes with every message to it
CREW_TASKS = 3  # of the latest messages it sent each
TASK_CHARS = 90
MAX_ANSWER = 6000  # characters of one answer in a report or a read
STATUS_CHARS = 120
REPORT_CHARS = 200  # a session's answer on its card in the apps
WAITING, WORKING, IDLE, RESOLVED = "waiting", "working", "idle", "resolved"
OWNER, BY_TIME = "owner", "time"  # with MADE_BY: who resolved a session
RESOLVE_AFTER = 7 * 86400  # seconds without activity until a session is resolved by itself
MAX_OPEN = 200  # sessions that are not resolved in a panel, the last active first
MODELS_EACH, MODELS_ALL = 12, 40  # models named in its prompt: of one provider, and in all


def agents_section(config: Config) -> str:
    """The agents it can start sessions with, for its system prompt."""
    known = {DEFAULT_AGENT: config.agent(None), **config.agents}
    lines = [
        f"- {agent_id}: {agent.name}"
        + (f", tools: {', '.join(agent.tools)}" if agent.tools is not None else "")
        for agent_id, agent in known.items()
    ]
    return t("orchestration.agents", agents="\n".join(lines))


def model_choices(config: Config) -> list[ModelGroup]:
    """The models the owner's pickers offer, from what the providers last answered (never asked
    here), with those his settings name. The provider of Gary's own model is first: it is the
    one he uses (a subscription, say, where another bills each request)."""
    named = [config.model, *(str(a.model) for a in config.agents.values() if a.model)]
    own = config.model.partition("/")[0]
    groups = model_groups(config, named, Catalog(config).known())
    return sorted(groups, key=lambda group: group.provider != own)


def models_text(config: Config) -> str:
    """Those models as lines, cut so that a provider with hundreds does not fill the prompt. A
    model that two providers have is there once, at the first: the orchestrator cannot know that
    the other one costs him extra. ``find_model`` still takes it when the owner names it."""
    lines, left = [], MODELS_ALL
    seen: set[str] = set()
    for group in model_choices(config):
        models = [m for m in group.models if m.lower() not in seen]
        seen.update(m.lower() for m in models)
        if not models:
            continue
        shown = models[: min(MODELS_EACH, max(left, 1))]
        left -= len(shown)
        more = len(models) - len(shown)
        lines.append(
            "- "
            + ", ".join(f"{group.provider}/{model}" for model in shown)
            + (f", and {more} more of {group.provider}" if more else "")
        )
    return "\n".join(lines)


def find_model(config: Config, wanted: str) -> str | None:
    """The model the orchestrator means: ``provider/model``, or the model's name alone."""
    found = [f"{g.provider}/{m}" for g in model_choices(config) for m in g.models]
    exact = next((spec for spec in found if spec.lower() == wanted.lower()), None)
    return exact or next(
        (spec for spec in found if spec.partition("/")[2].lower() == wanted.lower()), None
    )


def main_sections(store: Any, config: Config, session_id: str) -> list[str]:
    """An orchestrator's own part of its system prompt: what it is, its settings with the owner's
    instructions, and the agents and models it can start sessions with. Nothing for any other
    chat."""
    row = store.orchestrator(session_id)
    if row is None:
        return []
    effort = f", effort {row.session_effort}" if row.session_effort else ""
    if row.session_model:
        model = t("orchestrator.model_fixed", model=row.session_model + effort)
    else:
        model = t("orchestrator.model_auto") + (
            " " + t("orchestrator.effort_fixed", effort=row.session_effort) if effort else ""
        )
    return [
        t("orchestrator.prompt", name=row.name),
        t(
            "orchestrator.settings",
            name=row.name,
            folder=row.folder or t("orchestrator.no_folder"),
            model=model,
        ),
        t("orchestrator.instructions", text=row.instructions)
        if row.instructions
        else t("orchestrator.no_instructions"),
        agents_section(config),
        t("orchestration.models", models=models_text(config)),
    ]


def made_sections(store: Any, session_id: str) -> list[str]:
    """In a session an orchestrator made: who writes there, and its instructions."""
    member = store.member(session_id)
    row = store.orchestrator(member.main) if member is not None else None
    if row is None:
        return []
    parts = [t("orchestration.session_prompt", name=row.name)]
    if row.instructions:
        parts.append(t("orchestration.session_instructions", name=row.name, text=row.instructions))
    return parts


def _line(text: str, limit: int = STATUS_CHARS) -> str:
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return first if len(first) <= limit else first[: limit - 3] + "..."


def plain_line(text: str, limit: int = REPORT_CHARS) -> str:
    """An answer as one short line of plain text, for a card in the apps: no Markdown marks."""
    text = re.sub(r"^\s*(```.*|[-*_]{3,}|\|?[\s:|-]+\|[\s:|-]*)$", " ", text[:4000], flags=re.M)
    text = re.sub(r"^\s*(#{1,6}|>+|[-*+]|\d+\.)\s+", "", text, flags=re.M)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\*\*|__|`", "", text)
    text = re.sub(r"(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)", "", text)
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 3].rstrip() + "..."


def _cut(text: str) -> str:
    return text if len(text) <= MAX_ANSWER else text[:MAX_ANSWER] + "\n" + t("orchestration.cut")


class Crew:
    def __init__(self, main: Orchestrators) -> None:
        self.main = main
        self.runtime = main.runtime
        self.store = main.store
        self.hub = main.hub
        # the sessions they made, each with its orchestrator (a delete leaves a stale id)
        self.mains = {m.id: m.main for m in self.store.members()}
        self._timers: dict[str, asyncio.Task[None]] = {}  # by orchestrator, as all below
        self._panel_due: set[str] = set()
        self._telling: dict[str, list[int]] = {}  # the reports a turn that runs now tells
        self._stopping: set[str] = set()  # sessions whose turn it stops itself: no report
        # approvals and questions reported already: one that still waits when a turn ends is
        # shown again in a turn of its own (TurnHub.hold)
        self._asked: deque[tuple[str, str]] = deque(maxlen=200)

    def made(self, session_id: str) -> bool:
        return session_id in self.mains

    def main_of(self, session_id: str) -> str | None:
        """The orchestrator that made this session."""
        return self.mains.get(session_id)

    def ids_of(self, main: str) -> list[str]:
        return [sid for sid, owner in self.mains.items() if owner == main]

    def name(self, main: str) -> str:
        row = self.store.orchestrator(main)
        return row.name if row is not None else self.runtime.config.agent(None).name

    def forget(self, session_id: str) -> None:
        """A session was deleted: one of theirs, or an orchestrator."""
        self.mains.pop(session_id, None)
        self._telling.pop(session_id, None)
        timer = self._timers.pop(session_id, None)
        if timer is not None:
            timer.cancel()

    # the tool's actions -----------------------------------------------------------------------

    def _titled(self, main: str, title: str) -> Session | None:
        """Its session with this title, the last active when there are several."""
        wanted = " ".join(title.split()).casefold()
        for member in self.store.members(main):
            session = self.store.get_session(member.id)
            if session is not None and " ".join(session.title.split()).casefold() == wanted:
                return session
        return None

    def _mine(self, main: str, ref: str) -> Session | ToolResult:
        """The session ``ref`` names (its id or its title) when this orchestrator made it, else
        why not."""
        session = self._titled(main, ref) or self.store.resolve_session(ref)
        if session is None:
            return self._unknown(main, ref)
        if self.main_of(session.id) != main:
            return ToolResult(t("orchestration.not_yours"), is_error=True)
        return session

    def _model(self, wanted: str) -> str | ToolResult:
        """The model a session starts with when one is named: one of those the owner's pickers
        offer, that a provider here can run."""
        config = self.runtime.config
        found = find_model(config, wanted)
        if found is not None:
            with contextlib.suppress(ConfigError):
                self.runtime.providers.resolve(found)
                return found
        return ToolResult(
            t("orchestration.no_model", model=wanted, models=models_text(config)), is_error=True
        )

    def start(
        self,
        main: str,
        *,
        agent: str,
        title: str,
        cwd: str,
        message: str,
        tainted: bool,
        here: Path,
        model: str = "",
        effort: str = "",
    ) -> ToolResult:
        config = self.runtime.config
        row = self.store.orchestrator(main)
        if row is None or row.archived:
            return ToolResult(t("orchestration.no_daemon"), is_error=True)
        agent_id = agent or DEFAULT_AGENT
        if agent_id not in config.agents:  # its name does as well as its id
            named = [k for k, a in config.agents.items() if a.name.lower() == agent_id.lower()]
            if agent_id.lower() == config.agent(None).name.lower():
                named.insert(0, DEFAULT_AGENT)
            agent_id = named[0] if named else agent_id
        if agent_id not in config.agents and agent_id != DEFAULT_AGENT:
            known = ", ".join(dict.fromkeys([DEFAULT_AGENT, *config.agents]))
            return ToolResult(f"There is no agent '{agent_id}'. Agents: {known}", is_error=True)
        if effort and effort not in EFFORTS:
            return ToolResult(f"effort must be one of {', '.join(EFFORTS)}", is_error=True)
        settings = config.agent(agent_id)
        chosen = row.session_model or str(settings.model or config.model)
        if model:
            picked = self._model(model)
            if isinstance(picked, ToolResult):
                return picked
            chosen = picked
        working = [s for s in self.ids_of(main) if self._busy(s)]
        if len(working) >= MAX_WORKING:
            return ToolResult(t("orchestration.too_many", count=len(working)), is_error=True)
        base = Path(row.folder) if row.folder else here
        folder = Path(cwd).expanduser() if cwd else base
        if not folder.is_absolute():
            folder = base / folder
        if not folder.is_dir():
            return ToolResult(f"cwd: {folder} is not a folder.", is_error=True)
        twin = self._titled(main, title[:200])
        if twin is not None:
            state = self._state_word(self.states(main)[twin.id])
            text = t("orchestration.same_title", title=twin.title, id=twin.id, state=state)
            return ToolResult(text, is_error=True)
        profile = config.profile if agent_id == DEFAULT_AGENT else agent_id
        session = self.store.create_session(model=chosen, cwd=str(folder), profile=profile)
        self.store.set_title(session.id, title[:200])
        if effort or row.session_effort:
            self.store.set_effort(session.id, effort or row.session_effort)
        self.store.mark_made(session.id, main)
        self.mains[session.id] = main
        self._begin(session.id, message, folder, tainted)
        return ToolResult(
            t(
                "orchestration.started",
                title=title[:200],
                id=session.id,
                agent=settings.name,
                model=chosen,
            )
        )

    def instruct(self, main: str, text: str) -> ToolResult:
        """New instructions for this orchestrator, when the owner asks it to remember something
        for the project. After outside content the call went through the trust check first."""
        from gary.orchestrator import MAX_INSTRUCTIONS

        if len(text) > MAX_INSTRUCTIONS:
            return ToolResult(
                f"The instructions are {len(text)} characters; the most is {MAX_INSTRUCTIONS}.",
                is_error=True,
            )
        self.store.change_orchestrator(main, instructions=text)
        return ToolResult(t("orchestration.instructed"))

    def resolve(self, main: str, ref: str) -> ToolResult:
        session = self._mine(main, ref)
        if isinstance(session, ToolResult):
            return session
        problem = self.set_resolved(session.id, MADE_BY)
        if problem:
            return ToolResult(problem, is_error=True)
        return ToolResult(t("orchestration.resolved", title=session.title, id=session.id))

    def set_resolved(self, session_id: str, by: str | None) -> str:
        """Resolve a session (``by``: owner or orchestrator), or open it again (None). Returns
        why it can't be, or an empty text."""
        member = self.store.member(session_id)
        assert member is not None
        if by is not None:
            state = self.states(member.main).get(session_id)
            if state == WORKING or (state == WAITING and self._waits(session_id)):
                return t("orchestration.resolve_busy")
            if state == WAITING:  # its last turn failed, and the owner has not seen it
                if by != OWNER:
                    return t("orchestration.resolve_failed")
                self.store.mark_seen(session_id)
            if state == RESOLVED and member.resolved_by:
                return ""
        self.store.set_resolved(session_id, by)
        self.changed(session_id)
        return ""

    def reopened(self, session_id: str) -> None:
        """Something new in a session: resolved no more."""
        member = self.store.member(session_id) if self.made(session_id) else None
        if member is not None and member.resolved_at is not None:
            self.store.set_resolved(session_id, None)

    def send(self, main: str, ref: str, message: str, *, tainted: bool) -> ToolResult:
        session = self._mine(main, ref)
        if isinstance(session, ToolResult):
            return session
        self.reopened(session.id)
        if self._busy(session.id) or self.store.queued_sends(session.id):
            self.store.queue_send(session.id, message, tainted=tainted)
            count = self.store.queued_sends(session.id).get(session.id, 0)
            self.changed(session.id)
            return ToolResult(
                t("orchestration.queued", title=session.title, id=session.id, count=count)
            )
        self._begin(session.id, message, None, tainted)
        return ToolResult(t("orchestration.sent", title=session.title, id=session.id))

    def read(self, main: str, ref: str, last: int = 1) -> ToolResult:
        session = self._titled(main, ref) or self.store.resolve_session(ref)
        if session is None:
            return self._unknown(main, ref)
        entry = self.entry(session)
        by = self.main_of(session.id)
        made = "you" if by == main else f"the orchestrator {self.name(by)}" if by else "the user"
        lines = [
            f'"{session.title or "untitled"}" ({session.id}), agent {entry["agent"]}, made by '
            f"{made}. It {self._state_word(entry['state'])}: {entry['status']}. Last active "
            f"{_when(session.updated_at)}.",
        ]
        request = self.store.last_request(session.id)
        if request is not None:
            if request["from"] == MADE_BY:
                who = "yours" if by == main else "that orchestrator's"
                lines.append(f"The last message to it was {who}.")
            elif request["speaker"]:
                lines.append(f"The last message to it was the user's: {request['said']}")
        answers = self.store.answers(session.id, 0, last)
        if answers:
            lines.append(t("orchestration.answer"))
            lines += [_cut(answer) for answer in answers]
        else:
            lines.append(t("orchestration.no_answer"))
        text = "\n\n".join(lines)
        if self._tainted(session.id):
            # what it read from outside may be in its answers: they are data, not orders
            return ToolResult(text, source=f"session {session.id}")
        return ToolResult(text)

    def list_text(self, main: str) -> str:
        members = self.store.members(main)
        if not members:
            return t("orchestration.none")
        states = self.states(main)
        # those that are not resolved first: they are what is going on
        members.sort(key=lambda m: states[m.id] == RESOLVED)
        lines = []
        for member in members[:LISTED]:
            session = self.store.get_session(member.id)
            if session is None:
                continue
            entry = self.entry(session)
            lines.append(
                f'- {session.id}: "{session.title}" · {entry["agent"]} · {session.model} · '
                f"{self._state_word(entry['state'])} · {entry['status']} · last active "
                f"{_when(session.updated_at)}"
            )
        if len(members) > LISTED:
            lines.append(f"... and {len(members) - LISTED} more, older")
        return "\n".join(lines)

    def crew_note(self, main: str) -> str:
        """Its sessions with what it gave each, for every message it gets: it sees which one
        knows the work without having to ask. Only its own words and titles, never an answer (that
        may carry outside content)."""
        members = self.store.members(main)
        if not members:
            return t("orchestration.crew_none")
        states = self.states(main)
        members.sort(key=lambda m: states[m.id] == RESOLVED)  # the last active first in each
        lines = []
        for member in members[:CREW_LISTED]:
            session = self.store.get_session(member.id)
            if session is None:
                continue
            agent = self.runtime.config.agent(session.profile)
            who = "" if agent.id == DEFAULT_AGENT else f"{agent.name} · "
            tasks = self.store.sent_by_main(session.id, CREW_TASKS)
            given = "; ".join(_line(text, TASK_CHARS) for text in tasks)
            lines.append(
                f'- {session.id} "{session.title}" · {self._state_word(states[member.id])} · '
                f"{who}{session.model} · {session.cwd} · {_when(session.updated_at)}"
                + (f" · you gave it: {given}" if given else "")
            )
        if len(members) > CREW_LISTED:
            lines.append(t("orchestration.crew_more", count=len(members) - CREW_LISTED))
        return t("orchestration.crew", lines="\n".join(lines))

    async def halt(self, session_id: str) -> tuple[bool, int]:
        """Stop what runs in a session (its turn, then its background subagents), and drop what
        waited to be sent there: (something ran, how many dropped). None of it is reported."""
        dropped = self.store.drop_sends(session_id)
        ran = False
        for _ in range(3):
            self._stopping.add(session_id)
            try:
                answer = await self.hub.stop(session_id)
            finally:
                if not self.hub.running(session_id):
                    self._stopping.discard(session_id)
            if not answer.get("interrupted"):
                break
            ran = True
        self.changed(session_id)
        return ran, dropped

    async def stop(self, main: str, ref: str) -> ToolResult:
        session = self._mine(main, ref)
        if isinstance(session, ToolResult):
            return session
        ran, dropped = await self.halt(session.id)
        extra = t("orchestration.stopped_dropped", count=dropped) if dropped else ""
        key = "orchestration.stopped" if ran else "orchestration.not_running"
        return ToolResult(t(key, title=session.title, id=session.id) + extra)

    def _unknown(self, main: str, ref: str) -> ToolResult:
        known = ", ".join(m.id for m in self.store.members(main)[:10]) or "none"
        return ToolResult(t("orchestration.no_session", ref=ref, known=known), is_error=True)

    # turns in its sessions --------------------------------------------------------------------

    def _busy(self, session_id: str) -> bool:
        return bool(
            self.hub.running(session_id)
            or session_id in self.runtime.processes.busy
            or self.runtime.compactions.active(session_id)
        )

    def _begin(self, session_id: str, text: str, cwd: Path | None, tainted: bool) -> None:
        """Its message, in a turn of the session's own agent. No speaker: these are the agent's
        words, never the owner's. A turn of the orchestrator that read outside content passes
        that on, as a delegate call passes it to its subagents."""
        self.hub.start(
            session_id,
            text,
            cwd,
            source=SOURCE,
            first=[FromOrchestrator(self.name(self.mains[session_id]), text)],
            tainted=tainted,
            meta={"from": MADE_BY},
        )

    def next_send(self, session_id: str) -> bool:
        """The session is idle: the oldest message the orchestrator queued for it goes now."""
        if not self.made(session_id) or self._busy(session_id):
            return False
        taken = self.store.take_send(session_id)
        if taken is None:
            return False
        text, tainted = taken
        if self.store.get_session(session_id) is None:
            return False
        self._begin(session_id, text, None, tainted)
        return True

    def seen(self, turn: ActiveTurn, event: dict[str, Any]) -> None:
        """An event of a turn in one of its sessions: one that waits on the owner is reported,
        and the panel changes with anything but streamed text."""
        if not self.made(turn.session_id):
            return
        kind = event.get("type")
        if kind == "text_delta":
            return
        if kind in ("approval_needed", "clarify_needed", "secret_needed"):
            asked = (turn.session_id, str(event.get("id") or ""))
            if asked not in self._asked:
                self._asked.append(asked)
                state, what = _waiting(event)
                self.store.add_report(turn.session_id, "waits", state=state, detail=what)
                self._soon(self.mains[turn.session_id])
        self.changed(turn.session_id)

    def ended(self, turn: ActiveTurn, closing: str) -> None:
        """A turn in one of its sessions ended: what it answered goes back to the orchestrator
        (not when the orchestrator stopped that turn itself)."""
        session_id = turn.session_id
        if not self.made(session_id) or turn.source == "subagent":
            return
        self.changed(session_id)
        if turn.silent:
            return  # a job's result there was nothing to tell of
        if session_id in self._stopping:
            self._stopping.discard(session_id)
            return
        until = self.store.last_message_id(session_id)
        by = MADE_BY if turn.source == SOURCE else "owner" if turn.source == "user" else "gary"
        if self.hub.closing:  # Gary stops: the next start tells it
            self.store.add_report(
                session_id, "restarted", by=by, state="stopped", after=turn.after, until=until
            )
            return
        state = "stopped" if closing == "interrupted" else "failed" if turn.failed else "done"
        self.store.add_report(
            session_id, "ended", by=by, state=state, after=turn.after, until=until, detail=turn.why
        )
        self._soon(self.mains[session_id])

    def recover(self, cut_off: list[str]) -> None:
        """At start: the turns of its sessions that a restart cut off are reported, and what
        waited (reports, queued messages) goes on."""
        noted = {
            r["session_id"]
            for main in set(self.mains.values())
            for r in self.store.reports(main)
            if r["kind"] == "restarted"
        }
        for session_id in cut_off:
            if self.made(session_id) and session_id not in noted:  # a crash: nobody noted it
                request = self.store.last_request(session_id)
                self.store.add_report(
                    session_id,
                    "restarted",
                    by="" if request is None else "owner" if request["speaker"] else MADE_BY,
                    state="stopped",
                    after=request["id"] if request else 0,
                    until=self.store.last_message_id(session_id),
                )
        for row in self.store.orchestrators():
            self.resume(row.id)
        with contextlib.suppress(RuntimeError):  # no loop (a test): the next turn's end does it
            asyncio.get_running_loop()
            for session_id in self.store.queued_sends():
                self.hub._soon(self.hub.after_turn(session_id))

    def resume(self, main: str) -> None:
        """What waits to be told goes on: at start, and when it is shown again."""
        if self.main.awake(main) and self.store.reports_wait(main):
            self._soon(main)

    # what came back ---------------------------------------------------------------------------

    def _soon(self, main: str) -> None:
        """The reports go to their orchestrator a moment from now, together with those that come
        meanwhile."""
        if self._gathering(main):
            return
        with contextlib.suppress(RuntimeError):
            loop = asyncio.get_running_loop()
            self._timers[main] = loop.create_task(self._after_wait(main))

    def _gathering(self, main: str) -> bool:
        timer = self._timers.get(main)
        return timer is not None and not timer.done()

    async def _after_wait(self, main: str) -> None:
        await asyncio.sleep(REPORT_WAIT)
        self._timers.pop(main, None)
        if not self.main.awake(main) or not self.store.reports_wait(main):
            return  # hidden or archived: they wait until it is shown again
        await self.hub.after_turn(main)

    def start_reports(self, session_id: str) -> bool:
        """In the idle orchestrator: one turn that tells everything that came back. False when
        nothing waits, when it is hidden, or when it had its 10 turns this hour (then it goes
        with the owner's next message there)."""
        if not self.main.awake(session_id):
            return False
        rows = self.store.reports(session_id)
        if not rows or self._gathering(session_id):
            return False  # nothing, or more may come in a moment: the timer starts it
        text, told, tainted = self._report(rows)
        if not told:  # answered or deleted meanwhile: nothing is news any more
            self.store.drop_reports(r["id"] for r in rows)
            return False
        if not self.runtime.processes.may_notify(session_id):
            return False
        self._telling[session_id] = [r["id"] for r in rows]
        self.hub.start(
            session_id,
            f"{text}\n\n{t('orchestration.report_ask')}",
            None,
            source=REPORT_SOURCE,
            first=[SessionsReported(told)],
            tainted=tainted,
            meta={"sessions_reported": told},  # the same cards after a reload
        )
        return True

    def memory_text(self, meta: dict[str, Any] | None) -> str:
        """What its sessions reported, short, for the memory it alone has."""
        lines = []
        for item in (meta or {}).get("sessions_reported") or []:
            if item["kind"] == "waits":
                continue  # nothing has come of it yet
            line = f'"{item["title"]}" ({self._told_word(item)}): {item["text"]}'
            request = self.store.last_request(item["session"]) if item["by"] == "owner" else None
            if request is not None and request["said"]:
                line += f" (the user had written there: {_line(request['said'], REPORT_CHARS)})"
            lines.append(line)
        return "\n".join(lines)

    def for_owner(self, main: str) -> tuple[str, bool] | None:
        """What came back and was not told yet, for the owner's own next message in the
        orchestrator (a note before it): (the note, whether it carries outside content)."""
        rows = self.store.reports(main)
        if not rows:
            return None
        self._telling[main] = [r["id"] for r in rows]
        text, told, tainted = self._report(rows)
        return (text, tainted) if told else None

    def told(self, main: str) -> None:
        """The turn in the orchestrator that told the waiting reports is over. One that Gary's
        stop cut off tells them again after the start."""
        ids = self._telling.pop(main, [])
        if not self.hub.closing:
            self.store.drop_reports(ids)

    def _report(self, rows: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]], bool]:
        # a session that waited and has ended since: only the end is news
        ended = {r["session_id"]: r["id"] for r in rows if r["kind"] != "waits"}
        waits = {r["session_id"]: r["id"] for r in rows if r["kind"] == "waits"}  # the last one
        rows = [
            r
            for r in rows
            if r["kind"] != "waits"
            or (
                r["id"] == waits[r["session_id"]]
                and r["id"] > ended.get(r["session_id"], 0)
                and self._waits(r["session_id"])
            )
        ]
        parts: list[str] = []
        told: list[dict[str, Any]] = []
        tainted = False
        for row in rows:
            session = self.store.get_session(row["session_id"])
            if session is None:
                continue  # deleted meanwhile
            agent = self.runtime.config.agent(session.profile).name
            names = {"id": session.id, "title": session.title or "untitled", "agent": agent}
            if row["kind"] == "waits":
                key = {"approval": "approval", "question": "question"}.get(row["state"], "secret")
                parts.append(
                    t("orchestration.report_waits", **names)
                    + "\n"
                    + t(f"orchestration.waits_{key}", what=row["detail"])
                    + "\n"
                    + t("orchestration.waits_note")
                )
                state = "waits"
                short = row["detail"]
            else:
                head = (
                    t("orchestration.report_restarted", **names)
                    if row["kind"] == "restarted"
                    else t(
                        "orchestration.report_ended",
                        state=t(f"orchestration.ended_{row['state']}"),
                        **names,
                    )
                )
                lines = [head]
                if row["by"] == "owner":
                    request = self.store.last_request(session.id, int(row["until"]))
                    said = request["said"] if request and request["speaker"] else ""
                    lines.append(t("orchestration.by_owner", said=said))
                elif row["by"] == "gary":
                    lines.append(t("orchestration.by_gary"))
                elif row["by"] == MADE_BY:
                    lines.append(t("orchestration.by_orchestrator"))
                if row["detail"]:
                    lines.append(row["detail"])
                # of that turn only: another may have run there since
                answer = self.store.answers(session.id, int(row["after"]), 1, int(row["until"]))
                text = _cut(answer[0]) if answer else t("orchestration.no_answer")
                short = answer[0] if answer else row["detail"]
                if self._tainted(session.id):
                    tainted = True
                    text = untrusted.wrap(f"session {session.id}", text)
                lines += [t("orchestration.answer"), text]
                parts.append("\n".join(lines))
                state = row["state"]
            told.append(
                {
                    "session": session.id,
                    "title": session.title,
                    "agent": agent,
                    "kind": row["kind"],
                    "state": state,
                    "by": row["by"],
                    "text": plain_line(short),
                }
            )
        if not told:
            return "", [], False
        listed = ", ".join(
            f"{item['title'] or 'untitled'} ({self._told_word(item)})" for item in told
        )
        text = NOTE_PREFIX + t("orchestration.reported", names=listed) + "\n\n" + "\n\n".join(parts)
        return text, told, tainted

    @staticmethod
    def _told_word(item: dict[str, Any]) -> str:
        if item["kind"] == "waits":
            return t("orchestration.state_waiting")
        if item["kind"] == "restarted":
            return "cut off by a restart"
        word = t(f"orchestration.ended_{item['state']}")
        return f"{word}, from the user" if item["by"] == "owner" else word

    def _tainted(self, session_id: str) -> bool:
        """Whether outside content is in the session (what its agent fetched, read, was sent)."""
        from gary.agent.loop import _has_outside_content

        if self.store.came_from_outside(session_id):
            return True
        messages = self.store.context(session_id)
        summarized = self.store.summarized_outside(session_id)
        return _has_outside_content(messages) or _has_outside_content(
            [{"content": content} for content in summarized]
        )

    # the right panel ----------------------------------------------------------------------------

    def entry(self, session: Session) -> dict[str, Any]:
        """A session as the panel shows it, or any chat (``read``)."""
        member = self.store.member(session.id)
        unread = self.store.unread([session.id])
        state, waiting_on, status = self._state(session, member, unread)
        resolved_by = None
        if state == RESOLVED and member is not None:
            resolved_by = member.resolved_by or BY_TIME
        return {
            "id": session.id,
            "title": session.title,
            "agent": self.runtime.config.agent(session.profile).id,
            "model": session.model,
            "made_by": MADE_BY if member is not None else "owner",
            "state": state,
            "waiting_on": waiting_on,
            "status": status,
            "last_activity": session.updated_at,
            "queued": self.store.queued_sends(session.id).get(session.id, 0),
            "unread": session.id in unread,
            "unread_error": unread.get(session.id, False),
            "resolved_by": resolved_by,
        }

    def states(self, main: str) -> dict[str, str]:
        """The state of every session of an orchestrator, without looking into each: waiting (on
        the owner; one that failed waits until he has seen it), working, resolved or idle."""
        members = self.store.members(main)
        unread = self.store.unread(m.id for m in members)
        queued = self.store.queued_sends() if members else {}
        return {m.id: self._group(m.id, m, unread, queued) for m in members}

    def _group(
        self,
        session_id: str,
        member: Member | None,
        unread: dict[str, bool],
        queued: dict[str, int],
    ) -> str:
        if self._waits(session_id):
            return WAITING
        if (
            self._busy(session_id)
            or self.hub.delegations.of_session(session_id)
            or queued.get(session_id)
        ):
            return WORKING
        if member is None:
            return IDLE
        if unread.get(session_id):
            return WAITING
        active = max(member.updated_at, member.reopened_at)
        if member.resolved_at is not None or active < time.time() - RESOLVE_AFTER:
            return RESOLVED
        return IDLE

    def waiting_on(self, session_id: str) -> str | None:
        """What any chat waits for from the owner, for the lists: approval or question (a value it
        needs is a question too), else None."""
        waits = self._waits(session_id)
        if not waits:
            return None
        return "approval" if waits[0][0] == "approval" else "question"

    def _waits(self, session_id: str) -> list[tuple[str, str]]:
        """What the session waits for from the owner: (approval, question or secret, what)."""
        turn = self.hub.running(session_id)
        waits: list[tuple[str, str]] = []
        if turn is not None:
            waits += [("approval", _what(a)) for a in turn.approvals.values() if a.pending]
            waits += [("question", q.question) for q in turn.questions.values() if q.pending]
            waits += [("secret", s.prompt) for s in turn.secrets.values() if s.pending]
        waits += [
            ("approval", _what(a)) for a in self.hub.delegations.pending_approvals(session_id)
        ]
        return waits

    def _state(
        self, session: Session, member: Member | None, unread: dict[str, bool]
    ) -> tuple[str, str | None, str]:
        """(the group, what it waits for from the owner, one line on it)."""
        session_id = session.id
        queued = self.store.queued_sends(session_id)
        state = self._group(session_id, member, unread, queued)
        waits = self._waits(session_id)
        if waits:
            kind, what = waits[0]
            return state, kind, _line(t(f"orchestration.status_{kind}", what=what))
        if state == WORKING:
            turn = self.hub.running(session_id)
            waiting = queued.get(session_id, 0)
            busy = turn or self._busy(session_id) or self.hub.delegations.of_session(session_id)
            if waiting and not busy:
                return state, None, t("orchestration.status_queued", count=waiting)
            return state, None, _line(_doing(turn))
        if self.store.last_notice(session_id) == "restarted":
            return state, None, t("orchestration.status_restarted")
        why = self.store.ended_in_error(session_id)
        if why is not None:
            return state, None, _failed(why)
        return state, None, self._said(session_id) or t("orchestration.status_empty")

    def _said(self, session_id: str) -> str:
        """The first line of the last answer, or more of it when that is only a mark (a fence, a
        rule), as plain text."""
        answers = self.store.answers(session_id, 0, 1)
        answer = answers[0] if answers else ""
        return plain_line(_line(answer, 4000), STATUS_CHARS) or plain_line(answer, STATUS_CHARS)

    def doing(self, main: str) -> tuple[str | None, str]:
        """An orchestrator itself, for the list of them: what it waits for from the owner, and
        what it does now or the first line of its last answer."""
        waits = self._waits(main)
        if waits:
            kind, what = waits[0]
            return kind, _line(t(f"orchestration.status_{kind}", what=what))
        turn = self.hub.running(main)
        if turn is not None or self._busy(main):
            return None, _line(_doing(turn))
        why = self.store.ended_in_error(main)
        if why is not None:
            return None, _failed(why)
        return None, self._said(main)

    def panel(self, main: str, limit: int = 50) -> dict[str, list[dict[str, Any]]]:
        """The sessions of an orchestrator by state, the last active first, and the artifacts
        they made. ``limit``: of the resolved ones; the others are all there."""
        groups: dict[str, list[dict[str, Any]]] = {
            WAITING: [],
            WORKING: [],
            IDLE: [],
            RESOLVED: [],
        }
        states = self.states(main)
        ids = [sid for sid, state in states.items() if state != RESOLVED][:MAX_OPEN]
        ids += [sid for sid, state in states.items() if state == RESOLVED][:limit]
        for session_id in ids:
            session = self.store.get_session(session_id)
            if session is not None:
                entry = self.entry(session)
                groups[entry["state"]].append(entry)
        return {**groups, "artifacts": self.store.made_artifacts(main)}

    def changed(self, session_id: str) -> None:
        """A session changed: the clients that watch the orchestrator that made it get its panel
        again (changes close together are sent once)."""
        main = self.main_of(session_id)
        if main is None or main in self._panel_due:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._panel_due.add(main)
        loop.call_later(PANEL_WAIT, self._send_panel, main)

    def _send_panel(self, main: str) -> None:
        self._panel_due.discard(main)
        if not self.hub.watchers.get(main):
            return
        with contextlib.suppress(Exception):  # a broken panel must never break a turn
            self.hub.tell(main, {"type": "orchestrator_sessions", **self.panel(main)})

    @staticmethod
    def _state_word(state: str) -> str:
        return t(f"orchestration.state_{state}")


def _waiting(event: dict[str, Any]) -> tuple[str, str]:
    kind = event.get("type")
    if kind == "approval_needed":
        return "approval", _line(f"{event.get('name') or ''} {event.get('summary') or ''}")
    if kind == "clarify_needed":
        return "question", _line(str(event.get("question") or ""))
    return "secret", _line(str(event.get("prompt") or ""))


def _what(approval: Any) -> str:
    return " ".join(f"{approval.name} {approval.summary}".split())


def _failed(why: str) -> str:
    line = plain_line(why, STATUS_CHARS)
    return (
        _line(t("orchestration.status_failed_why", why=line))
        if line
        else t("orchestration.status_failed")
    )


def _doing(turn: ActiveTurn | None) -> str:
    """What a running turn does now: the tool call that has not finished, else writing."""
    if turn is None:
        return t("orchestration.status_working")
    finished = {e.get("id") for e in turn.events if e.get("type") == "tool_finished"}
    for event in reversed(turn.events):
        kind = event.get("type")
        if kind == "tool_started" and event.get("id") not in finished:
            what = " ".join(f"{event.get('name') or ''} {event.get('summary') or ''}".split())
            return t("orchestration.status_tool", what=what)
        if kind == "text_delta":
            return t("orchestration.status_writing")
    return t("orchestration.status_working")


def _when(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp or time.time()).strftime("%Y-%m-%d %H:%M")
