"""Dreaming: an unattended pass over an agent's recent sessions that tidies what it learned.

Once a night (``[learning] dream_at``, local time) and on ``gary dream``, for each agent: read
the messages since the last dream, then let a model with only the tools below add, merge,
rewrite and retire lessons, write or patch skills, and tidy the agent's own memory bank. Every
change is one learning log entry. It never announces anything; see docs/design/learning.md.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gary.agent.approval import ApprovalPolicy
from gary.agent.events import StepUsage, TextDelta, TurnDone, TurnError
from gary.config import DEFAULT_AGENT, Config
from gary.learning.store import (
    DREAMING,
    EDITED,
    RETIRED,
    Dream,
    LearningError,
    LearningStore,
    Lesson,
)
from gary.store import Session, Store
from gary.strings import t
from gary.tools.base import Tool, ToolContext, ToolRegistry, ToolResult

if TYPE_CHECKING:
    from gary.memory.client import MemoryClient

try:
    import fcntl
except ImportError:  # Windows: only the in-process guard
    fcntl = None  # type: ignore[assignment]

QUIET_SECONDS = 600  # a message newer than this is left for the next dream
SESSION_CHARS = 6000  # of one session in the digest
DIGEST_CHARS = 40_000  # of the whole digest
READ_CHARS = 12_000  # one read_session answer
USER_CHARS, ANSWER_CHARS, TOOL_CHARS = 800, 400, 160
MAX_LESSON_ADDS, MAX_SKILL_CHANGES, MAX_MEMORY_CHANGES = 5, 3, 20
POLL_SECONDS = 60.0
DREAM_KIND = "dream"

DONE, PARTIAL, SKIPPED, FAILED, BUSY, RUNNING = (
    "done",
    "partial",
    "skipped",
    "failed",
    "busy",
    "running",
)

SYSTEM = """\
You are the dreaming pass of {name}, a personal AI agent. Nobody is watching and nobody reads \
your answer except in a log. You look over the agent's recent sessions and keep what it learned \
tidy.

What goes where:
- Lessons: short general rules in the prompt of every new session (at most {max_rules} fit). \
Only for something the user corrected or asked to keep doing, or a way of working that failed \
next to one that worked. Never a one-off wish about a single task. Each lesson needs evidence: \
the session (and message) where it was taught.
- Skills: procedures with steps. When the same multi-step work, or the same lesson about a \
procedure, keeps coming back, write a skill with skill_manage or patch one, not a lesson.
- Memory (only when memory tools are given): facts about the user and his systems.

Do this:
1. Read the digest. For each correction or failed approach decide: a new lesson, a change to an \
existing one (lesson_change, lesson_merge), a skill, or nothing.
2. Mark lessons that clearly applied in a session with lesson_used.
3. Retire lessons a session contradicted, and lessons shown in many sessions (10 or more) that \
were never used.
4. Merge lessons that say the same thing.
5. With memory tools: list the facts saved from these sessions, merge duplicates, and delete a \
fact only when a session shows it is wrong or outdated.
6. Change nothing when nothing is worth changing. Few good changes beat many.

Lessons marked "set by the user" are his decisions: never change, merge or retire them. Never \
add back a lesson the user retired. End with two or three plain lines on what you changed and \
why."""

_running: set[tuple[str, str]] = set()  # (home, agent) dreaming in this process


@dataclass(frozen=True)
class Outcome:
    agent: str
    status: str
    dream: Dream | None
    message: str


def next_dream_at(dream_at: str, now: datetime, zone: str = "") -> datetime:
    """The next time of day ``HH:MM`` after ``now`` on the wall clock of ``zone`` (the owner's
    time zone; "" is this machine's). Answers in the machine's local time, naive like ``now``."""
    from gary.jobs import cron

    hour, minute = (int(part) for part in dream_at.split(":"))
    return cron.next_in_zone(cron.parse(f"{minute} {hour} * * *"), now, zone)


def agent_ids(config: Config) -> list[str]:
    ids = list(config.agents) or [DEFAULT_AGENT]
    return [DEFAULT_AGENT, *(a for a in ids if a != DEFAULT_AGENT)]


class DreamLock:
    """One dream per agent per Gary home: a flock on a file, plus a guard in this process."""

    def __init__(self, home: Path, agent: str) -> None:
        self.key = (str(home), agent)
        self.path = home / "learning" / f"dream-{agent}.lock"
        self._handle: Any = None

    def acquire(self) -> bool:
        if self.key in _running:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a")
        if fcntl is not None:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                handle.close()
                return False
        self._handle = handle
        _running.add(self.key)
        return True

    def release(self) -> None:
        _running.discard(self.key)
        if self._handle is not None:
            if fcntl is not None:
                with contextlib.suppress(OSError):
                    fcntl.flock(self._handle, fcntl.LOCK_UN)
            self._handle.close()
            self._handle = None


def is_dreaming(home: Path, agent: str) -> bool:
    return (str(home), agent) in _running


# reading sessions ------------------------------------------------------------------------------


def sessions_in_window(
    store: Store, config: Config, agent: str, since: float, until: float, busy: Any = None
) -> list[Session]:
    """Top-level chat and job sessions of ``agent`` with messages in (since, until], oldest
    first, leaving out any with a turn running now."""
    rows = store.conn.execute(
        "SELECT DISTINCT s.id FROM sessions s JOIN messages m ON m.session_id = s.id"
        " WHERE s.parent_id IS NULL AND s.kind IS NULL AND m.created_at > ? AND m.created_at <= ?",
        (since, until),
    ).fetchall()
    found = []
    for row in rows:
        session = store.get_session(row["id"])
        if session is None or config.agent(session.profile).id != agent:
            continue
        if busy is not None and busy(session.id):
            continue
        found.append(session)
    return sorted(found, key=lambda s: s.created_at)


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split()) if limit <= TOOL_CHARS else text.strip()
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def session_lines(store: Store, session: Session, since: float, until: float) -> list[str]:
    """A session as plain lines for the dreaming model: what the user said (with message
    ids), what the agent said, one line per tool call, and failures."""
    lines: list[str] = []
    names: dict[str, str] = {}
    for message in store.message_rows(session.id, after=since):
        if message["at"] > until:
            break
        for block in message["content"]:
            kind = block.get("type")
            if kind == "text" and str(block.get("text", "")).strip():
                text = str(block["text"])
                if message["role"] == "user":
                    if text.startswith(("[Memories from", "[Context compaction]")):
                        continue
                    # an orchestrator's words in a session it made teach nothing about the user
                    who = "orchestrator, not the user" if message["ours"] else "user"
                    lines.append(f"[{who} msg {message['id']}] {_clip(text, USER_CHARS)}")
                else:
                    lines.append(f"[agent] {_clip(text, ANSWER_CHARS)}")
            elif kind == "tool_use":
                names[str(block.get("id"))] = str(block.get("name"))
                args = json.dumps(block.get("input") or {}, ensure_ascii=False)
                lines.append(f"[tool {block.get('name')}] {_clip(args, TOOL_CHARS)}")
            elif kind == "tool_result" and block.get("is_error"):
                inner = block.get("content")
                text = inner if isinstance(inner, str) else json.dumps(inner)
                name = names.get(str(block.get("tool_use_id")), "tool")
                lines.append(f"[{name} failed] {_clip(text, TOOL_CHARS)}")
    return lines


def session_header(session: Session) -> str:
    when = datetime.fromtimestamp(session.updated_at).strftime("%d.%m %H:%M")
    lessons = ", ".join(f"#{i}" for i in session.lessons or []) or "none"
    title = session.title or "untitled"
    return f"### Session {session.id} ({when}): {title}\nLessons in its prompt: {lessons}"


def lesson_line(lesson: Lesson) -> str:
    mark = "set by the user" if lesson.locked or lesson.status == EDITED else lesson.source
    evidence = f", from session {lesson.session_id}" if lesson.session_id else ""
    return (
        f"#{lesson.id} [{mark}] shown {lesson.times_shown}, used {lesson.times_used}"
        f"{evidence}: {lesson.text}"
    )


def digest(
    store: Store,
    learning: LearningStore,
    agent: str,
    sessions: list[Session],
    since: float,
    until: float,
    *,
    memory: bool,
    can_tidy: bool = True,
) -> str:
    lessons = learning.lessons(agent)
    active = [lesson for lesson in lessons if lesson.status != RETIRED]
    turned_down = [lesson for lesson in lessons if lesson.status == RETIRED and lesson.locked]
    parts = ["## Current lessons"]
    parts += [lesson_line(lesson) for lesson in active] or ["(none yet)"]
    if turned_down:
        parts.append("## Retired by the user (never add these again)")
        parts += [f"#{lesson.id}: {lesson.text}" for lesson in turned_down]
    if not memory:
        note = "The memory engine is off: leave memory alone."
    elif can_tidy:
        note = "Memory tools are given: memory_list, memory_merge, memory_delete."
    else:
        note = t("memory.tidy_unsupported")
    parts.append("## Memory\n" + note)
    parts.append(f"## Sessions since the last dream ({len(sessions)})")
    used = sum(len(part) for part in parts)
    for session in sessions:
        header = session_header(session)
        body = "\n".join(session_lines(store, session, since, until))
        if len(body) > SESSION_CHARS:
            body = body[:SESSION_CHARS] + "\n[... more: read_session]"
        if used + len(header) + len(body) > DIGEST_CHARS:
            parts.append(header + "\n[not shown here: read it with read_session]")
            used += len(header)
            continue
        parts.append(f"{header}\n{body}")
        used += len(header) + len(body)
    return "\n\n".join(parts)


# memory tidying --------------------------------------------------------------------------------


class MemoryTidy:
    """Merging and deleting facts in one agent's bank, through its own MemoryClient. Only
    world and experience facts: observations are the engine's own."""

    def __init__(
        self, client: MemoryClient, learning: LearningStore, agent: str, dream_id: int
    ) -> None:
        self.client = client
        self.bank = str(client.bank)
        self.learning = learning
        self.agent = agent
        self.dream_id = dream_id
        self.changes = 0

    def _budget(self) -> None:
        if self.changes >= MAX_MEMORY_CHANGES:
            raise LearningError(f"no more than {MAX_MEMORY_CHANGES} memory changes per dream")

    async def facts(self, *, query: str | None = None, session_id: str | None = None) -> str:
        from gary.memory.client import session_tag

        tags = [session_tag(session_id)] if session_id else None
        page = await self.client.list_memories(query=query, tags=tags, limit=40)
        items = [i for i in page.get("items") or [] if i.get("fact_type") != "observation"]
        if not items:
            return "[no facts match]"
        return "\n".join(
            f"{i.get('id')} ({str(i.get('date') or '')[:10]}): {i.get('text')}" for i in items
        )

    async def _fact(self, memory_id: str) -> dict[str, Any]:
        fact = await self.client.memory(memory_id)
        if fact.get("state") == "invalidated":
            raise LearningError(f"{memory_id} is deleted already")
        return fact

    async def merge(
        self, keep: str, drop: list[str], text: str | None, why: str, session_id: str | None
    ) -> str:
        self._budget()
        if not drop or keep in drop:
            raise LearningError("give the fact to keep and one or more others to merge into it")
        kept = await self._fact(keep)
        dropped = [await self._fact(memory_id) for memory_id in drop]
        before = [{"id": keep, "text": kept.get("text"), "state": "valid"}] + [
            {"id": f["id"], "text": f.get("text"), "state": "valid"} for f in dropped
        ]
        new_text = (text or "").strip() or str(kept.get("text") or "")
        if new_text != kept.get("text"):
            await self.client.update_memory(keep, {"text": new_text})
        for fact in dropped:
            await self.client.update_memory(
                str(fact["id"]), {"state": "invalidated", "reason": f"merged into {keep}"}
            )
        after = [{"id": keep, "text": new_text, "state": "valid"}] + [
            {"id": f["id"], "text": f.get("text"), "state": "invalidated"} for f in dropped
        ]
        self.changes += 1
        self.learning.log(
            self.agent,
            DREAMING,
            "memory_merged",
            ", ".join([keep, *drop]),
            {"bank": self.bank, "items": before},
            {"bank": self.bank, "items": after},
            session_id=session_id,
            dream_id=self.dream_id,
            note=why,
            undo="partial",
        )
        return f"Merged {len(drop)} into {keep}."

    async def delete(self, memory_id: str, why: str, session_id: str | None) -> str:
        self._budget()
        fact = await self._fact(memory_id)
        await self.client.update_memory(
            memory_id, {"state": "invalidated", "reason": why[:200] or "dreaming"}
        )
        self.changes += 1
        self.learning.log(
            self.agent,
            DREAMING,
            "memory_deleted",
            memory_id,
            {
                "bank": self.bank,
                "items": [{"id": memory_id, "text": fact.get("text"), "state": "valid"}],
            },
            {
                "bank": self.bank,
                "items": [{"id": memory_id, "text": fact.get("text"), "state": "invalidated"}],
            },
            session_id=session_id,
            dream_id=self.dream_id,
            note=why,
            undo="partial",
        )
        return f"Deleted {memory_id}."


# the dream's tools ---------------------------------------------------------------------------


def _schema(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


STR = {"type": "string"}
INT = {"type": "integer"}


class DreamTools:
    """The tools of one dream, bound to its agent, its window and its dream row."""

    def __init__(
        self,
        *,
        store: Store,
        learning: LearningStore,
        agent: str,
        dream_id: int,
        sessions: list[Session],
        since: float,
        until: float,
        memory: MemoryTidy | None,
        skill_tools: list[Tool],
    ) -> None:
        self.store = store
        self.learning = learning
        self.agent = agent
        self.dream_id = dream_id
        self.sessions = {s.id: s for s in sessions}
        self.since, self.until = since, until
        self.memory = memory
        self.skill_tools = skill_tools
        self.added = 0
        self.skill_changes = 0

    def _evidence(self, session_id: str) -> str:
        session = self.store.resolve_session(str(session_id))
        if session is None or (
            session.id not in self.sessions and session.profile not in self._profiles()
        ):
            raise LearningError(f"no session {session_id} of this agent")
        return session.id

    def _profiles(self) -> set[str]:
        return {s.profile for s in self.sessions.values()}

    def _wrap(self, fn: Any) -> Any:
        async def run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
            try:
                result = fn(args)
                if asyncio.iscoroutine(result):
                    result = await result
                return ToolResult(str(result))
            except LearningError as exc:
                return ToolResult(f"Refused: {exc}.", True)
            except Exception as exc:  # the memory engine, mostly
                return ToolResult(f"Failed: {type(exc).__name__}: {exc}", True)

        return run

    def read_session(self, args: dict[str, Any]) -> str:
        session = self.sessions.get(str(args.get("id")))
        if session is None:
            raise LearningError("that session is not in this dream's window")
        text = "\n".join(session_lines(self.store, session, self.since, self.until))
        offset = max(int(args.get("offset") or 0), 0)
        part = text[offset : offset + READ_CHARS]
        more = offset + READ_CHARS < len(text)
        tail = f"\n[more from offset {offset + READ_CHARS}]" if more else ""
        return (part or "[nothing more]") + tail

    def lesson_add(self, args: dict[str, Any]) -> str:
        if self.added >= MAX_LESSON_ADDS:
            raise LearningError(f"no more than {MAX_LESSON_ADDS} new lessons per dream")
        session_id = self._evidence(str(args.get("session_id") or ""))
        lesson, added = self.learning.add(
            self.agent,
            args.get("text"),
            source=DREAMING,
            session_id=session_id,
            message_id=args.get("message_id"),
            note=str(args.get("why") or ""),
            dream_id=self.dream_id,
        )
        if not added:
            return f"Already there as #{lesson.id} (counted as used)."
        self.added += 1
        return f"Added #{lesson.id}."

    def lesson_change(self, args: dict[str, Any]) -> str:
        lesson = self.learning.change(
            self.agent,
            args.get("id"),
            args.get("text"),
            source=DREAMING,
            note=str(args.get("why") or ""),
            dream_id=self.dream_id,
        )
        return f"Changed #{lesson.id}."

    def lesson_merge(self, args: dict[str, Any]) -> str:
        ids = args.get("ids") or []
        lesson = self.learning.merge(
            self.agent,
            list(ids),
            args.get("text"),
            source=DREAMING,
            note=str(args.get("why") or ""),
            dream_id=self.dream_id,
        )
        return f"Merged into #{lesson.id}."

    def lesson_retire(self, args: dict[str, Any]) -> str:
        lesson = self.learning.set_status(
            self.agent,
            args.get("id"),
            RETIRED,
            source=DREAMING,
            note=str(args.get("why") or ""),
            dream_id=self.dream_id,
        )
        return f"Retired #{lesson.id}."

    def lesson_used(self, args: dict[str, Any]) -> str:
        ids = [int(str(i).lstrip("#")) for i in args.get("ids") or []]
        count = self.learning.mark_used(self.agent, ids)
        return f"Counted {count} as used."

    async def memory_list(self, args: dict[str, Any]) -> str:
        assert self.memory is not None
        return await self.memory.facts(
            query=args.get("query") or None, session_id=args.get("session_id") or None
        )

    async def memory_merge(self, args: dict[str, Any]) -> str:
        assert self.memory is not None
        return await self.memory.merge(
            str(args.get("keep")),
            [str(i) for i in args.get("drop") or []],
            args.get("text"),
            str(args.get("why") or ""),
            args.get("session_id"),
        )

    async def memory_delete(self, args: dict[str, Any]) -> str:
        assert self.memory is not None
        return await self.memory.delete(
            str(args.get("id")), str(args.get("why") or ""), args.get("session_id")
        )

    def _skill(self, tool: Tool) -> Tool:
        if tool.name != "skill_manage":
            return tool

        async def run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
            if self.skill_changes >= MAX_SKILL_CHANGES:
                return ToolResult(f"Refused: no more than {MAX_SKILL_CHANGES} skill changes.", True)
            result = await tool.run(args, ctx)
            if not result.is_error:
                self.skill_changes += 1
            return result

        return replace(tool, run=run)

    def tools(self) -> list[Tool]:
        why = {"type": "string", "description": "One line: what in the sessions shows this."}
        out = [
            Tool(
                "read_session",
                "More of a session in this dream's window (the digest is cut short).",
                _schema({"id": STR, "offset": INT}, ["id"]),
                self._wrap(self.read_session),
                read_only=True,
            ),
            Tool(
                "lesson_add",
                "Add a lesson: one general rule, with the session (and user message) that "
                "taught it.",
                _schema(
                    {"text": STR, "session_id": STR, "message_id": INT, "why": why},
                    ["text", "session_id", "why"],
                ),
                self._wrap(self.lesson_add),
            ),
            Tool(
                "lesson_change",
                "Rewrite a lesson's text.",
                _schema({"id": INT, "text": STR, "why": why}, ["id", "text", "why"]),
                self._wrap(self.lesson_change),
            ),
            Tool(
                "lesson_merge",
                "Merge lessons that say the same: the first id keeps the new text, the rest "
                "are retired.",
                _schema(
                    {"ids": {"type": "array", "items": INT}, "text": STR, "why": why},
                    ["ids", "text", "why"],
                ),
                self._wrap(self.lesson_merge),
            ),
            Tool(
                "lesson_retire",
                "Retire a lesson that was contradicted or is never used.",
                _schema({"id": INT, "why": why}, ["id", "why"]),
                self._wrap(self.lesson_retire),
            ),
            Tool(
                "lesson_used",
                "Count lessons as used: they clearly applied in that session.",
                _schema({"ids": {"type": "array", "items": INT}, "session_id": STR}, ["ids"]),
                self._wrap(self.lesson_used),
            ),
            *(self._skill(tool) for tool in self.skill_tools),
        ]
        if self.memory is not None:
            out += [
                Tool(
                    "memory_list",
                    "Facts in the agent's memory with their ids, newest first: those saved "
                    "from one session (session_id), or matching a query.",
                    _schema({"query": STR, "session_id": STR}, []),
                    self._wrap(self.memory_list),
                    read_only=True,
                ),
                Tool(
                    "memory_merge",
                    "Merge duplicate facts: keep one (optionally with a better text) and "
                    "delete the others.",
                    _schema(
                        {
                            "keep": STR,
                            "drop": {"type": "array", "items": STR},
                            "text": STR,
                            "why": why,
                            "session_id": STR,
                        },
                        ["keep", "drop", "why"],
                    ),
                    self._wrap(self.memory_merge),
                ),
                Tool(
                    "memory_delete",
                    "Delete a fact a session showed to be wrong or outdated.",
                    _schema({"id": STR, "why": why, "session_id": STR}, ["id", "why"]),
                    self._wrap(self.memory_delete),
                ),
            ]
        return out


# running a dream -------------------------------------------------------------------------------


async def dream(
    runtime: Any,
    agent: str = DEFAULT_AGENT,
    *,
    busy: Any = None,
    now: float | None = None,
) -> Outcome:
    """One dream for one agent. ``runtime`` is a ``gary.runtime.Runtime``; ``busy(session_id)``
    says whether a turn runs in that session now."""
    config: Config = runtime.config
    agent = config.agent(agent).id
    store: Store = runtime.store
    learning = LearningStore(store.conn)
    lock = DreamLock(config.home, agent)
    if not lock.acquire():
        return Outcome(agent, BUSY, None, "A dream is already running for this agent.")
    try:
        learning.fail_stale_dreams(agent)
        clock = time.time() if now is None else now
        since = learning.window_start(agent, clock)
        until = clock - QUIET_SECONDS
        sessions = sessions_in_window(store, config, agent, since, until, busy)
        if not sessions:
            row = learning.start_dream(agent, since=since, until=until, status=SKIPPED)
            learning.update_dream(row.id, finished_at=time.time(), summary="No new sessions.")
            return Outcome(agent, SKIPPED, learning.dream(row.id), "No new sessions.")
        row = learning.start_dream(agent, since=since, until=until, status=RUNNING)
        return await _run(runtime, learning, agent, row, sessions, since, until)
    finally:
        lock.release()


async def _run(
    runtime: Any,
    learning: LearningStore,
    agent: str,
    row: Dream,
    sessions: list[Session],
    since: float,
    until: float,
) -> Outcome:
    from gary.agent.loop import Agent

    config: Config = runtime.config
    store: Store = runtime.store
    settings = config.learning
    agent_config = config.agent(agent)
    model = settings.dream_model or str(agent_config.model)
    memory = None
    owner = runtime.agent_for(agent)
    if owner.memory is not None and owner.memory.client is not None:
        memory = MemoryTidy(owner.memory.client, learning, agent, row.id)
    skill_tools = [
        tool for tool in runtime.tools.tools() if tool.name in ("skill_view", "skill_manage")
    ]
    tools = DreamTools(
        store=store,
        learning=learning,
        agent=agent,
        dream_id=row.id,
        sessions=sessions,
        since=since,
        until=until,
        memory=memory,
        skill_tools=skill_tools,
    )
    profile = sessions[0].profile
    session = store.create_session(model=model, cwd=str(config.home), profile=profile)
    store.set_kind(session.id, DREAM_KIND)
    stamp = datetime.fromtimestamp(row.started_at).strftime("%d.%m %H:%M")
    store.set_title(session.id, f"Dream {stamp}")
    store.set_system_prompt(
        session.id, SYSTEM.format(name=agent_config.name, max_rules=settings.max_rules)
    )
    learning.update_dream(row.id, session_id=session.id, sessions=len(sessions))
    dreamer = Agent(
        config=replace(config, model=model, max_steps=settings.dream_requests),
        store=store,
        providers=runtime.providers,
        tools=ToolRegistry(tools.tools()),
        policy=ApprovalPolicy("allow", ()),
        memory=None,
        agent_id=agent,
    )
    dreamer.interactive = False
    dreamer.learning_source = DREAMING
    dreamer.dream_id = row.id
    text = digest(
        store,
        learning,
        agent,
        sessions,
        since,
        until,
        memory=owner.memory is not None,
        can_tidy=memory is not None,
    )
    requests = tokens = 0
    status, error, answer, said = DONE, None, [], ""
    turn = dreamer.run_turn(session.id, text, cwd=config.home)
    try:
        async for event in turn:
            if isinstance(event, StepUsage):
                requests += 1
                usage = event.usage
                tokens += (
                    usage.input_tokens
                    + usage.output_tokens
                    + usage.cache_read_tokens
                    + usage.cache_write_tokens
                )
                learning.update_dream(row.id, requests=requests, tokens=tokens)
                if answer:  # the text of the step that just ended
                    said, answer = "".join(answer), []
                if tokens > settings.dream_tokens:
                    status, error = PARTIAL, "Stopped at the token budget."
                    break
            elif isinstance(event, TextDelta):
                answer.append(event.text)
            elif isinstance(event, TurnError):
                if "steps" in event.message.lower():
                    status, error = PARTIAL, "Stopped at the request budget."
                else:
                    status, error = FAILED, event.message
            elif isinstance(event, TurnDone):
                break
    except asyncio.CancelledError:
        learning.update_dream(
            row.id, status=FAILED, finished_at=time.time(), error="Stopped.", requests=requests
        )
        raise
    except Exception as exc:  # a dream must never take the daemon down
        status, error = FAILED, f"{type(exc).__name__}: {exc}"
    finally:
        await turn.aclose()  # type: ignore[attr-defined]
    summary = (said or "".join(answer)).strip()[:2000]
    learning.update_dream(
        row.id,
        status=status,
        finished_at=time.time(),
        requests=requests,
        tokens=tokens,
        summary=summary,
        error=error,
    )
    changes = learning.conn.execute(
        "SELECT COUNT(*) FROM learning_log WHERE dream_id = ?", (row.id,)
    ).fetchone()[0]
    message = (
        f"Read {len(sessions)} sessions, made {changes} changes"
        f" ({requests} requests, {tokens // 1000}k tokens)."
    )
    if error:
        message += f" {error}"
    return Outcome(agent, status, learning.dream(row.id), message)


async def dream_all(runtime: Any, *, busy: Any = None) -> list[Outcome]:
    """Every agent, one after another."""
    outcomes = []
    for agent in agent_ids(runtime.config):
        outcomes.append(await dream(runtime, agent, busy=busy))
    return outcomes


class DreamScheduler:
    """In ``gary serve``: dreams at ``[learning] dream_at`` every night while ``dream`` is on.
    A night missed while the daemon was down is skipped, like jobs."""

    def __init__(self, runtime: Any, busy: Any = None) -> None:
        self.runtime = runtime
        self.busy = busy
        self.next_at: datetime | None = None
        self._planned_for: tuple[str, str] | None = None
        self.tasks: dict[str, asyncio.Task[Outcome]] = {}

    def plan(self, now: datetime | None = None) -> datetime | None:
        settings = self.runtime.config.learning
        if not settings.dream:
            self.next_at, self._planned_for = None, None
            return None
        if self.next_at is None or self._planned_for != (
            settings.dream_at,
            self.runtime.config.timezone,
        ):
            zone = self.runtime.config.timezone
            self.next_at = next_dream_at(settings.dream_at, now or datetime.now(), zone)
            self._planned_for = (settings.dream_at, zone)
        return self.next_at

    def running(self, agent: str) -> bool:
        task = self.tasks.get(agent)
        return (task is not None and not task.done()) or is_dreaming(
            self.runtime.config.home, agent
        )

    def start(self, agent: str) -> asyncio.Task[Outcome] | None:
        """Run one agent's dream now, in the background. None when one runs already."""
        if self.running(agent):
            return None
        task = asyncio.create_task(dream(self.runtime, agent, busy=self.busy))
        self.tasks[agent] = task
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        return task

    async def tick(self, now: datetime | None = None) -> list[Outcome]:
        moment = now or datetime.now()
        planned = self.plan(moment)
        if planned is None or moment < planned:
            return []
        config = self.runtime.config
        self.next_at = next_dream_at(config.learning.dream_at, moment, config.timezone)
        outcomes = []
        for agent in agent_ids(self.runtime.config):
            if self.running(agent):
                continue
            task = self.start(agent)
            if task is not None:
                outcomes.append(await task)
        return outcomes

    async def run_forever(self) -> None:
        self.plan()
        try:
            while True:
                await asyncio.sleep(POLL_SECONDS)
                try:
                    await self.tick()
                except Exception:  # never let a dream stop the scheduler
                    continue
        finally:
            for task in self.tasks.values():
                task.cancel()
            for task in self.tasks.values():
                with contextlib.suppress(BaseException):
                    await task
