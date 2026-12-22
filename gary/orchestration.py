"""The orchestrator's sessions (docs/design/orchestrator.md): how it works without doing work.

The orchestrator (gary/orchestrator.py) has no terminal, files or web. When there is work it
starts an ordinary session with an agent and writes to it as the owner writes to Gary (the
``sessions`` tool, gary/tools/sessions.py). ``Crew`` is the daemon's side of that:

- it makes the session, marks it as the orchestrator's (``orchestrator_sessions``) and starts its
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
from gary.config import DEFAULT_AGENT, Config
from gary.processes import NOTE_PREFIX
from gary.store import Session
from gary.strings import t
from gary.tools.base import ToolResult
from gary.trust import untrusted

if TYPE_CHECKING:
    from gary.orchestrator import Orchestrator
    from gary.server.app import ActiveTurn

SOURCE = "orchestrator"  # ActiveTurn.source of a turn the orchestrator started in a session
REPORT_SOURCE = "sessions"  # ActiveTurn.source of the turn that tells it what came back
MADE_BY = "orchestrator"
REPORT_WAIT = 2.0  # seconds to gather the reports of turns that end close together
PANEL_WAIT = 0.2  # seconds to gather changes before the panel is sent again
MAX_WORKING = 8  # its sessions working at once
MAX_ANSWER = 6000  # characters of one answer in a report or a read
STATUS_CHARS = 120
REPORT_CHARS = 200  # a session's answer on its card in the apps
WAITING, WORKING, IDLE = "waiting", "working", "idle"


def agents_section(config: Config) -> str:
    """The agents it can start sessions with, for its system prompt."""
    known = {DEFAULT_AGENT: config.agent(None), **config.agents}
    lines = [
        f"- {agent_id}: {agent.name}"
        + (f", tools: {', '.join(agent.tools)}" if agent.tools is not None else "")
        for agent_id, agent in known.items()
    ]
    return t("orchestration.agents", agents="\n".join(lines))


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
    def __init__(self, main: Orchestrator) -> None:
        self.main = main
        self.runtime = main.runtime
        self.store = main.store
        self.hub = main.hub
        self.ids = self.store.made_ids()  # the sessions it made (a delete leaves a stale id)
        self._timer: asyncio.Task[None] | None = None
        self._stopping: set[str] = set()  # sessions whose turn it stops itself: no report
        self._panel_due = False
        self._telling: list[int] = []  # the reports a turn that runs now tells
        # approvals and questions reported already: one that still waits when a turn ends is
        # shown again in a turn of its own (TurnHub.hold)
        self._asked: deque[tuple[str, str]] = deque(maxlen=200)

    def made(self, session_id: str) -> bool:
        return session_id in self.ids

    @property
    def name(self) -> str:
        return self.runtime.config.agent(None).name

    # the tool's actions -----------------------------------------------------------------------

    def start(
        self, *, agent: str, title: str, cwd: str, message: str, tainted: bool, here: Path
    ) -> ToolResult:
        config = self.runtime.config
        agent_id = agent or DEFAULT_AGENT
        if agent_id not in config.agents:  # its name does as well as its id
            named = [k for k, a in config.agents.items() if a.name.lower() == agent_id.lower()]
            if agent_id.lower() == config.agent(None).name.lower():
                named.insert(0, DEFAULT_AGENT)
            agent_id = named[0] if named else agent_id
        if agent_id not in config.agents and agent_id != DEFAULT_AGENT:
            known = ", ".join(dict.fromkeys([DEFAULT_AGENT, *config.agents]))
            return ToolResult(f"There is no agent '{agent_id}'. Agents: {known}", is_error=True)
        working = [s for s in self.ids if self._busy(s)]
        if len(working) >= MAX_WORKING:
            return ToolResult(t("orchestration.too_many", count=len(working)), is_error=True)
        folder = Path(cwd).expanduser() if cwd else here
        if not folder.is_absolute():
            folder = here / folder
        if not folder.is_dir():
            return ToolResult(f"cwd: {folder} is not a folder.", is_error=True)
        settings = config.agent(agent_id)
        profile = config.profile if agent_id == DEFAULT_AGENT else agent_id
        session = self.store.create_session(
            model=str(settings.model or config.model), cwd=str(folder), profile=profile
        )
        self.store.set_title(session.id, title[:200])
        self.store.mark_made(session.id, MADE_BY)
        self.ids.add(session.id)
        self._begin(session.id, message, folder, tainted)
        return ToolResult(
            t("orchestration.started", title=title[:200], id=session.id, agent=settings.name)
        )

    def send(self, ref: str, message: str, *, tainted: bool) -> ToolResult:
        session = self.store.resolve_session(ref)
        if session is None:
            return self._unknown(ref)
        if not self.made(session.id):
            return ToolResult(t("orchestration.not_yours"), is_error=True)
        if self._busy(session.id) or self.store.queued_sends(session.id):
            self.store.queue_send(session.id, message, tainted=tainted)
            count = self.store.queued_sends(session.id).get(session.id, 0)
            self.changed(session.id)
            return ToolResult(
                t("orchestration.queued", title=session.title, id=session.id, count=count)
            )
        self._begin(session.id, message, None, tainted)
        return ToolResult(t("orchestration.sent", title=session.title, id=session.id))

    def read(self, ref: str, last: int = 1) -> ToolResult:
        session = self.store.resolve_session(ref)
        if session is None:
            return self._unknown(ref)
        entry = self.entry(session)
        made = "you" if self.made(session.id) else "the user"
        lines = [
            f'"{session.title or "untitled"}" ({session.id}), agent {entry["agent"]}, made by '
            f"{made}. It {self._state_word(entry['state'])}: {entry['status']}. Last active "
            f"{_when(session.updated_at)}.",
        ]
        request = self.store.last_request(session.id)
        if request is not None:
            if request["from"] == MADE_BY:
                lines.append("The last message to it was yours.")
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

    def list_text(self) -> str:
        sessions = self.store.made_sessions(30)
        if not sessions:
            return t("orchestration.none")
        lines = []
        for session in sessions:
            entry = self.entry(session)
            lines.append(
                f'- {session.id}: "{session.title}" · {entry["agent"]} · '
                f"{self._state_word(entry['state'])} · {entry['status']} · last active "
                f"{_when(session.updated_at)}"
            )
        return "\n".join(lines)

    async def stop(self, ref: str) -> ToolResult:
        session = self.store.resolve_session(ref)
        if session is None:
            return self._unknown(ref)
        if not self.made(session.id):
            return ToolResult(t("orchestration.not_yours"), is_error=True)
        dropped = self.store.drop_sends(session.id)
        self._stopping.add(session.id)
        try:
            answer = await self.hub.stop(session.id)
        finally:
            if not self.hub.running(session.id):
                self._stopping.discard(session.id)
        self.changed(session.id)
        extra = t("orchestration.stopped_dropped", count=dropped) if dropped else ""
        if not answer.get("interrupted"):
            return ToolResult(
                t("orchestration.not_running", title=session.title, id=session.id) + extra
            )
        return ToolResult(t("orchestration.stopped", title=session.title, id=session.id) + extra)

    def _unknown(self, ref: str) -> ToolResult:
        known = ", ".join(s.id for s in self.store.made_sessions(10)) or "none"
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
            first=[FromOrchestrator(self.name, text)],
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
                self._soon()
        self.changed(turn.session_id)

    def ended(self, turn: ActiveTurn, closing: str) -> None:
        """A turn in one of its sessions ended: what it answered goes back to the orchestrator
        (not when the orchestrator stopped that turn itself)."""
        session_id = turn.session_id
        if not self.made(session_id) or turn.source == "subagent":
            return
        self.changed(session_id)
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
        error = next(
            (str(e.get("message") or "") for e in turn.events if e.get("type") == "turn_error"),
            "",
        )
        self.store.add_report(
            session_id, "ended", by=by, state=state, after=turn.after, until=until, detail=error
        )
        self._soon()

    def recover(self, cut_off: list[str]) -> None:
        """At start: the turns of its sessions that a restart cut off are reported, and what
        waited (reports, queued messages) goes on."""
        noted = {r["session_id"] for r in self.store.reports() if r["kind"] == "restarted"}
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
        self.resume()
        with contextlib.suppress(RuntimeError):  # no loop (a test): the next turn's end does it
            asyncio.get_running_loop()
            for session_id in self.store.queued_sends():
                self.hub._soon(self.hub.after_turn(session_id))

    def resume(self) -> None:
        """What waits to be told goes on: at start, and when the orchestrator is shown again."""
        if self.main.enabled and self.store.reports_wait():
            self._soon()

    # what came back ---------------------------------------------------------------------------

    def _soon(self) -> None:
        """The reports go to the orchestrator a moment from now, together with those that come
        meanwhile."""
        if self._timer is not None and not self._timer.done():
            return
        with contextlib.suppress(RuntimeError):
            self._timer = asyncio.get_running_loop().create_task(self._after_wait())

    async def _after_wait(self) -> None:
        await asyncio.sleep(REPORT_WAIT)
        self._timer = None
        if not self.main.enabled or not self.store.reports_wait():
            return  # hidden: they wait until it is shown again
        await self.hub.after_turn(self.main.session().id)

    def start_reports(self, session_id: str) -> bool:
        """In the idle orchestrator: one turn that tells everything that came back. False when
        nothing waits, when it is hidden, or when it had its 10 turns this hour (then it goes
        with the owner's next message there)."""
        if not self.main.owns(session_id) or not self.main.enabled:
            return False
        if not self.store.reports_wait():
            return False
        if self._timer is not None and not self._timer.done():
            return False  # more may come in a moment: the timer starts it
        rows = self.store.reports()
        text, told, tainted = self._report(rows)
        if not told:  # answered or deleted meanwhile: nothing is news any more
            self.store.drop_reports(r["id"] for r in rows)
            return False
        if not self.runtime.processes.may_notify(session_id):
            return False
        self._telling = [r["id"] for r in rows]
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

    def for_owner(self) -> tuple[str, bool] | None:
        """What came back and was not told yet, for the owner's own next message in the
        orchestrator (a note before it): (the note, whether it carries outside content)."""
        rows = self.store.reports()
        if not rows:
            return None
        self._telling = [r["id"] for r in rows]
        text, told, tainted = self._report(rows)
        return (text, tainted) if told else None

    def told(self) -> None:
        """The turn in the orchestrator that told the waiting reports is over. One that Gary's
        stop cut off tells them again after the start."""
        ids, self._telling = self._telling, []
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
        state, waiting_on, status = self._state(session)
        unread = self.store.unread([session.id])
        return {
            "id": session.id,
            "title": session.title,
            "agent": self.runtime.config.agent(session.profile).id,
            "made_by": MADE_BY if self.made(session.id) else "owner",
            "state": state,
            "waiting_on": waiting_on,
            "status": status,
            "last_activity": session.updated_at,
            "queued": self.store.queued_sends(session.id).get(session.id, 0),
            "unread": session.id in unread,
            "unread_error": unread.get(session.id, False),
        }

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

    def _state(self, session: Session) -> tuple[str, str | None, str]:
        session_id = session.id
        turn = self.hub.running(session_id)
        waits = self._waits(session_id)
        if waits:
            kind, what = waits[0]
            return WAITING, kind, _line(t(f"orchestration.status_{kind}", what=what))
        children = self.hub.delegations.of_session(session_id)
        if turn is not None or self._busy(session_id) or children:
            return WORKING, None, _line(_doing(turn))
        queued = self.store.queued_sends(session_id).get(session_id, 0)
        if queued:
            return WORKING, None, t("orchestration.status_queued", count=queued)
        if self.store.last_notice(session_id) == "restarted":
            return IDLE, None, t("orchestration.status_restarted")
        answers = self.store.answers(session_id, 0, 1)
        if self.store.ended_in_error(session_id):
            return IDLE, None, t("orchestration.status_failed")
        answer = answers[0] if answers else ""
        # its first line, or more of it when that is only a mark (a fence, a rule)
        line = plain_line(_line(answer, 4000), STATUS_CHARS) or plain_line(answer, STATUS_CHARS)
        return IDLE, None, line or t("orchestration.status_empty")

    def panel(self, limit: int = 50) -> dict[str, list[dict[str, Any]]]:
        groups: dict[str, list[dict[str, Any]]] = {WAITING: [], WORKING: [], IDLE: []}
        for session in self.store.made_sessions(limit):
            entry = self.entry(session)
            groups[entry["state"]].append(entry)
        return groups

    def changed(self, session_id: str) -> None:
        """One of its sessions changed: the clients that watch the orchestrator get the panel
        again (changes close together are sent once)."""
        if not self.made(session_id) or self._panel_due:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._panel_due = True
        loop.call_later(PANEL_WAIT, self._send_panel)

    def _send_panel(self) -> None:
        self._panel_due = False
        main = self.store.orchestrator_id()
        if main is None or not self.hub.watchers.get(main):
            return
        with contextlib.suppress(Exception):  # a broken panel must never break a turn
            self.hub.tell(main, {"type": "orchestrator_sessions", **self.panel()})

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
