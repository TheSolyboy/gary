"""Sessions, messages and token usage on top of SQLite.

Messages are stored in one neutral shape for every provider: a role (``user`` or ``assistant``)
and a list of content blocks. Blocks follow the Anthropic Messages layout (``text``, ``tool_use``,
``tool_result``), and blocks we do not interpret (for example ``thinking``) are stored verbatim so
they can be sent back unchanged.
"""

from __future__ import annotations

import contextlib
import json
import re
import secrets
import sqlite3
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from gary.db import connect

TITLE_MAX = 60
GATE_EXCERPT = 160  # characters of a message kept in the recall gate log
GATE_KEEP_DAYS = 30
# What a model thought, kept beside its answer: Anthropic's signed blocks, and ``reasoning`` from
# an OpenAI-compatible model that wants its reasoning_content sent back. Both only make sense in
# the conversation that produced them, so they are taken out together (compaction, a rejected
# request, a spoken turn on another model).
THINKING_BLOCKS = frozenset({"thinking", "redacted_thinking", "reasoning"})


@dataclass(frozen=True)
class Session:
    id: str
    profile: str
    title: str
    model: str
    cwd: str
    created_at: float
    updated_at: float
    system_prompt: str | None = None
    effort: str | None = None  # chosen with /effort; None means the config's
    # the task list the model keeps with the todo tool: [{content, status}]
    todos: list[dict[str, str]] | None = None
    # project instruction files read into the session: [{path, where}], where is system or
    # message (read when the working directory changed)
    context_files: list[dict[str, str]] | None = None
    # a subagent's session: the session and the delegate call that made it, and how its run
    # went (running, done, failed, timeout, stopped)
    parent_id: str | None = None
    parent_call: str | None = None
    run_state: str | None = None
    # skills the model created or changed in this session: [{name, action, file, at}]
    skill_changes: list[dict[str, Any]] | None = None
    # None for a chat (or a job); "dream" for a dream's own session, which no list shows
    kind: str | None = None
    # the ids of the lessons that were put in its system prompt
    lessons: list[int] | None = None
    # when it was pinned to the top of the lists; None when it is not
    pinned_at: float | None = None
    # a job's chat (kind "job"): the job, when a run last delivered into it (then it is in
    # the Inbox), and when the owner last opened it (unread while delivered_at is later)
    job_id: str | None = None
    delivered_at: float | None = None
    seen_at: float | None = None

    @property
    def unread(self) -> bool:
        """A delivery (a job's, or Gary's own turn in the orchestrator) he has not opened. Whether
        any chat has something unseen, a finished turn too: ``Store.unread``."""
        return self.delivered_at is not None and self.delivered_at > (self.seen_at or 0)


@dataclass(frozen=True)
class ContextRow:
    """One message as the model sees it. ``id`` is None for a compaction summary."""

    id: int | None
    role: str
    content: list[dict[str, Any]]


@dataclass(frozen=True)
class Compaction:
    id: int
    session_id: str
    created_at: float
    head_last_id: int
    tail_first_id: int
    summary: str | None
    tokens_before: int
    tokens_after: int
    attempts: int
    reason: str
    # the user's message that opened the turn the cut fell inside of, kept as it is
    kept_id: int | None = None


SUMMARY_PREFIX = (
    "[Context compaction] Earlier turns of this conversation were summarized to save space. "
    "The summary below is a record of what happened, not a new request. The full original "
    "history is still stored and searchable.\n\n"
)


# After the prefix when the compaction fell inside a turn: the message before the summary is
# the one the turn is working on, and the messages after it go on with that work.
IN_TURN_NOTE = (
    "The message before this one is the user's request for the turn that is still running, "
    "exactly as they wrote it. The summary includes the work done on it so far in this turn; "
    "the messages after this one continue that work.\n\n"
)


def summary_message(summary: str, *, in_turn: bool = False) -> list[dict[str, Any]]:
    note = IN_TURN_NOTE if in_turn else ""
    return [{"type": "text", "text": SUMMARY_PREFIX + note + summary}]


@dataclass(frozen=True)
class SearchHit:
    session: Session
    snippet: str


@dataclass(frozen=True)
class UsageTotals:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    requests: int = 0

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )


def new_session_id(now: float | None = None) -> str:
    """Sortable by time and short enough to type: ``20261120-143000-a1b2``."""
    stamp = datetime.fromtimestamp(now or time.time()).strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{secrets.token_hex(2)}"


def title_from_text(text: str) -> str:
    """A session title from the first thing the user wrote: its first line when that fits.
    A longer line is not cut into a half sentence that looks like a title: its first words go
    in quotes with an ellipsis, so it reads as a quote of what was written."""
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    line = re.sub(r"\s+", " ", line)
    if len(line) <= TITLE_MAX:
        return line
    room = TITLE_MAX - 3  # the quotes and the ellipsis
    cut = line[:room].rsplit(" ", 1)[0] or line[:room]
    return "\u201c" + cut.rstrip(" ,.;:") + "\u2026\u201d"


def _old_title_from_text(text: str) -> str:
    """The same before 18 December 2026: a long line was cut without quotes. Only to know the
    titles that were made that way."""
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    line = re.sub(r"\s+", " ", line)
    if len(line) <= TITLE_MAX:
        return line
    cut = line[:TITLE_MAX].rsplit(" ", 1)[0] or line[:TITLE_MAX]
    return cut.rstrip(" ,.;:") + "..."


# The list of its sessions that goes with every message to an orchestrator (``crew_note``). It is
# for the model only: no client draws it and no search finds it.
CREW_PREFIX = "[Your sessions] "


def without_crew(content: Any) -> Any:
    """A message's content without that list."""
    if not isinstance(content, list):
        return content
    return [b for b in content if not str(b.get("text") or "").startswith(CREW_PREFIX)]


def _message(row: Any) -> dict[str, Any]:
    message: dict[str, Any] = {"role": row["role"], "content": json.loads(row["content"])}
    if row["meta"]:
        with contextlib.suppress(ValueError):
            message["meta"] = json.loads(row["meta"])
    return message


def begins_turn(message: dict[str, Any]) -> bool:
    """A message a turn starts with: words or a file, not results of calls, and not the fix
    message of a review, which is a part of the turn it reviews."""
    content = message.get("content")
    if message.get("role") != "user" or (message.get("meta") or {}).get("auto"):
        return False
    if isinstance(content, str):
        return bool(content)
    kinds = {b.get("type") for b in content or [] if isinstance(b, dict)}
    return "tool_result" not in kinds and bool(kinds & {"text", "attachment"})


def blocks_to_text(content: list[dict[str, Any]]) -> str:
    """The searchable text of a message: what was said, which tools ran and what they returned."""
    parts: list[str] = []
    for block in without_crew(content):
        kind = block.get("type")
        if kind == "text":
            parts.append(block.get("text", ""))
        elif kind == "tool_use":
            parts.append(f"{block.get('name', '')} {json.dumps(block.get('input', {}))}")
        elif kind == "tool_result":
            inner = block.get("content", "")
            parts.append(inner if isinstance(inner, str) else json.dumps(inner))
        elif kind == "attachment":
            parts.append(f"[attached {block.get('kind', 'file')}: {block.get('name', '')}]")
    return "\n".join(p for p in parts if p)


def week_start(now: datetime | None = None) -> datetime:
    """Monday 00:00 local time of the current week."""
    now = now or datetime.now()
    monday = now - timedelta(days=now.weekday())
    return monday.replace(hour=0, minute=0, second=0, microsecond=0)


def month_start(now: datetime | None = None) -> datetime:
    """The first of the current month, 00:00 local time."""
    now = now or datetime.now()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _fts_query(query: str) -> str:
    """Turn free text into an FTS5 query: every word must match, the last one as a prefix."""
    words = re.findall(r"\w+", query, flags=re.UNICODE)
    if not words:
        return ""
    quoted = [f'"{w}"' for w in words]
    quoted[-1] += "*"
    return " ".join(quoted)


# A session someone wrote in. Sessions are made when a chat opens, before anything is said.
HAS_MESSAGES = "EXISTS (SELECT 1 FROM messages m WHERE m.session_id = sessions.id)"
# Subagents' sessions are reached from their parent, and dreams' from the learning log, never
# from lists, -c or search.
TOP_LEVEL = "sessions.parent_id IS NULL AND sessions.kind IS NULL"
# A job's chat is in the lists (their Jobs group, the Inbox) once a run delivered into it.
JOB_KIND = "job"
IN_INBOX = "(sessions.kind = 'job' AND sessions.delivered_at IS NOT NULL)"
LISTED = f"(({TOP_LEVEL}) OR {IN_INBOX})"
# Wiping deleted chats out of the search index (``Store.wipe``): the empty row that says it is not
# done, how many rows and index pages one step takes, and how often the log is tried
WIPE_MARK = -1
WIPE_ROWS, WIPE_PAGES, WIPE_TRIES = 5, 100, 50
# Finished, not seen yet: a turn that ended (``session_ends`` e, migration 25), or a delivery,
# after the owner last saw the chat; and whether what he did not see last is an error.
UNSEEN = (
    "MAX(COALESCE(e.ended_at, 0), COALESCE(sessions.delivered_at, 0))"
    " > COALESCE(sessions.seen_at, 0)"
)
UNSEEN_ERROR = (
    "COALESCE(e.error AND e.ended_at > COALESCE(sessions.seen_at, 0)"
    " AND e.ended_at >= COALESCE(sessions.delivered_at, 0), 0)"
)
# The orchestrators (docs/design/orchestrator.md), and the sessions they made: neither is among
# the chats.
IS_MAIN = "sessions.id IN (SELECT session_id FROM orchestrators)"
IS_MADE = "sessions.id IN (SELECT session_id FROM orchestrator_members)"
AMONG_CHATS = f"NOT ({IS_MAIN}) AND NOT ({IS_MADE})"


@dataclass(frozen=True)
class OrchestratorRow:
    """What makes a session an orchestrator: its settings, and its state."""

    id: str
    name: str
    instructions: str
    folder: str | None
    session_model: str | None  # None: Auto, the orchestrator picks for each piece of work
    session_effort: str | None
    created_at: float
    used_at: float  # when a person last used it
    compacted_through: int  # the newest message when it was last compacted while idle
    archived_at: float | None

    @property
    def archived(self) -> bool:
        return self.archived_at is not None


@dataclass(frozen=True)
class Member:
    """A session an orchestrator made."""

    id: str
    main: str  # the orchestrator's id
    updated_at: float
    resolved_at: float | None
    resolved_by: str | None
    reopened_at: float


def _orchestrator_row(row: sqlite3.Row) -> OrchestratorRow:
    data = dict(row)
    return OrchestratorRow(id=data.pop("session_id"), **data)


class Store:
    def __init__(self, path: Path | str) -> None:
        self.conn: sqlite3.Connection = connect(path)
        # [orchestrator] enabled = false: they are in no search either (Runtime sets it)
        self.hide_orchestrator = False

    def close(self) -> None:
        self.conn.close()

    # sessions -------------------------------------------------------------------------------

    def create_session(self, *, model: str, cwd: str = "", profile: str = "default") -> Session:
        self.prune_empty_sessions()  # chats that were opened and closed without a word
        now = time.time()
        # an id is the second and four random digits: two made in one second may draw the same
        session_id = new_session_id(now)
        while self.get_session(session_id) is not None:
            session_id = new_session_id(now)
        session = Session(
            id=session_id,
            profile=profile,
            title="",
            model=model,
            cwd=cwd,
            created_at=now,
            updated_at=now,
        )
        self.conn.execute(
            "INSERT INTO sessions (id, profile, title, model, cwd, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (session.id, profile, "", model, cwd, now, now),
        )
        return session

    def get_session(self, session_id: str) -> Session | None:
        row = self.conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return _session(row) if row else None

    def resolve_session(self, ref: str) -> Session | None:
        """Find a session by full id or by a prefix or suffix that matches exactly one."""
        exact = self.get_session(ref)
        if exact:
            return exact
        escaped = ref.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = self.conn.execute(
            "SELECT * FROM sessions WHERE id LIKE ? ESCAPE '\\' OR id LIKE ? ESCAPE '\\' LIMIT 2",
            (f"{escaped}%", f"%{escaped}"),
        ).fetchall()
        return _session(rows[0]) if len(rows) == 1 else None

    def find_session(self, ref: str) -> Session | None:
        """``resolve_session``, or the orchestrator with that name (the terminal)."""
        found = self.resolve_session(ref)
        if found is None and not self.hide_orchestrator:
            row = self.orchestrator_named(ref)
            found = self.get_session(row.id) if row is not None else None
        return found

    def latest_session(self, profile: str | None = None) -> Session | None:
        if profile is None:
            row = self.conn.execute(
                f"SELECT * FROM sessions WHERE {HAS_MESSAGES} AND {TOP_LEVEL} AND {AMONG_CHATS}"
                " ORDER BY updated_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
        else:
            row = self.conn.execute(
                f"SELECT * FROM sessions WHERE profile = ? AND {HAS_MESSAGES} AND {TOP_LEVEL}"
                f" AND {AMONG_CHATS}"
                " ORDER BY updated_at DESC, rowid DESC LIMIT 1",
                (profile,),
            ).fetchone()
        return _session(row) if row else None

    def list_sessions(self, limit: int = 20) -> list[Session]:
        """The chats that have something in them: the pinned ones (last pinned first), then the
        newest. A session is made when a chat opens, so one nobody wrote in stays out of every
        list until its first message. The orchestrators and the sessions they made are not among
        the chats (``orchestrators``, ``members``)."""
        rows = self.conn.execute(
            f"SELECT * FROM sessions WHERE {HAS_MESSAGES} AND {LISTED}"
            f" AND {AMONG_CHATS} ORDER BY"
            " pinned_at IS NULL, pinned_at DESC, updated_at DESC, rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_session(r) for r in rows]

    def fork_roots(self) -> dict[str, str]:
        """Each fork with the chat its family began with: a fork of a fork belongs to the first
        one too. A fork whose original was deleted, or is no chat of its own (an orchestrator, a
        session one made), has none, and begins a family of its own."""
        sources = {
            str(r[0]): str(r[1])
            for r in self.conn.execute(
                "SELECT f.session_id, f.source_id FROM session_forks f"
                f" JOIN sessions ON sessions.id = f.source_id WHERE {LISTED} AND {AMONG_CHATS}"
            )
        }
        roots = {}
        for fork in sources:
            root, seen = fork, {fork}
            while (above := sources.get(root)) is not None and above not in seen:
                root = above
                seen.add(root)
            roots[fork] = root
        return roots

    def with_families(self, listed: list[Session]) -> list[Session]:
        """``list_sessions`` with every chat's forks, and every fork's original, also those too
        old to be in it, in the same order: a list can keep a family together."""
        roots = self.fork_roots()
        here = {s.id for s in listed}
        families = {roots.get(i, i) for i in here}
        ids = {i for pair in roots.items() if pair[1] in families for i in pair} - here
        if not ids:
            return listed
        marks = ",".join("?" * len(ids))
        rows = self.conn.execute(
            f"SELECT * FROM sessions WHERE id IN ({marks}) AND {HAS_MESSAGES} AND {LISTED}"
            f" AND {AMONG_CHATS}",
            tuple(ids),
        ).fetchall()
        return sorted(
            [*listed, *(_session(r) for r in rows)],
            key=lambda s: (s.pinned_at is None, -(s.pinned_at or 0), -s.updated_at),
        )

    def inbox(self, limit: int = 50) -> list[Session]:
        """Job chats that a run delivered into, newest delivery first."""
        rows = self.conn.execute(
            f"SELECT * FROM sessions WHERE {IN_INBOX} ORDER BY delivered_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_session(r) for r in rows]

    def job_chats(self, job_id: str) -> list[str]:
        """Every chat a job's runs made, in a list or not."""
        rows = self.conn.execute(
            "SELECT id FROM sessions WHERE kind = ? AND job_id = ? ORDER BY rowid",
            (JOB_KIND, job_id),
        )
        return [str(row[0]) for row in rows]

    def job_chat_counts(self) -> dict[str, int]:
        rows = self.conn.execute(
            f"SELECT job_id, COUNT(*) FROM sessions WHERE kind = ? AND {HAS_MESSAGES}"
            " GROUP BY job_id",
            (JOB_KIND,),
        )
        return {str(row[0]): int(row[1]) for row in rows}

    def left_job_chats(self, limit: int = 50) -> tuple[list[Session], int]:
        """Job chats nothing else leads to, the newest first, and how many there are: never
        delivered, so in no list, and of a run no job lists any more (the job was deleted, or
        the run is too old)."""
        where = (
            f"kind = ? AND delivered_at IS NULL AND {HAS_MESSAGES} AND id NOT IN"
            " (SELECT session_id FROM job_runs WHERE session_id IS NOT NULL"
            " UNION SELECT session_id FROM jobs WHERE session_id IS NOT NULL)"
        )
        rows = self.conn.execute(
            f"SELECT * FROM sessions WHERE {where} ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (JOB_KIND, limit),
        ).fetchall()
        total = self.conn.execute(f"SELECT COUNT(*) FROM sessions WHERE {where}", (JOB_KIND,))
        return [_session(row) for row in rows], int(total.fetchone()[0])

    def create_job_session(
        self, *, job_id: str, title: str, model: str, cwd: str, profile: str
    ) -> Session:
        """A job run's chat: out of every list until a run delivers into it."""
        session = self.create_session(model=model, cwd=cwd, profile=profile)
        self.conn.execute(
            "UPDATE sessions SET kind = ?, job_id = ?, title = ? WHERE id = ?",
            (JOB_KIND, job_id, title, session.id),
        )
        found = self.get_session(session.id)
        assert found is not None
        return found

    def mark_delivered(
        self, session_id: str, at: float | None = None, *, error: bool = False
    ) -> None:
        """A job run delivered into this chat: it is in the Inbox and unread. ``error``: the run
        failed."""
        now = at or time.time()
        self.conn.execute(
            "UPDATE sessions SET delivered_at = ?, updated_at = MAX(updated_at, ?) WHERE id = ?",
            (now, now, session_id),
        )
        self.mark_ended(session_id, error=error, at=now)

    def mark_seen(self, session_id: str, at: float | None = None) -> None:
        self.conn.execute(
            "UPDATE sessions SET seen_at = ? WHERE id = ?", (at or time.time(), session_id)
        )

    def mark_ended(
        self, session_id: str, *, error: bool = False, why: str = "", at: float | None = None
    ) -> None:
        """A turn in this chat ended by itself, with an answer or an error (``why``): unread
        until the owner sees it. Only chats that lists show, so never a subagent's or a dream's."""
        self.conn.execute(
            "INSERT INTO session_ends (session_id, ended_at, error, why)"
            f" SELECT id, ?, ?, ? FROM sessions WHERE id = ? AND {LISTED}"
            " ON CONFLICT (session_id) DO UPDATE SET ended_at = excluded.ended_at,"
            " error = excluded.error, why = excluded.why",
            (at or time.time(), int(error), why[:500] if error else "", session_id),
        )

    def mark_stopped(self, session_id: str) -> None:
        """Someone stopped the turn there: nothing to see, and what was unseen before stays so."""
        self.conn.execute(
            "INSERT INTO session_ends (session_id, stopped_at)"
            f" SELECT id, ? FROM sessions WHERE id = ? AND {LISTED}"
            " ON CONFLICT (session_id) DO UPDATE SET stopped_at = excluded.stopped_at",
            (time.time(), session_id),
        )

    def ended_in_error(self, session_id: str) -> str | None:
        """Why the last turn there failed, seen or not ("" when that is not known); None when it
        did not fail."""
        row = self.conn.execute(
            "SELECT why FROM session_ends WHERE session_id = ? AND error"
            " AND ended_at >= stopped_at",
            (session_id,),
        ).fetchone()
        return str(row[0]) if row else None

    def was_stopped(self, session_id: str, before: float) -> bool:
        """Whether the last turn there ``before`` that time was stopped: no message came later."""
        row = self.conn.execute(
            "SELECT e.stopped_at >= COALESCE((SELECT MAX(created_at) FROM messages"
            " WHERE session_id = e.session_id AND created_at < ?), 0) AND e.stopped_at > 0"
            " FROM session_ends e WHERE e.session_id = ?",
            (before, session_id),
        ).fetchone()
        return bool(row and row[0])

    def unread(self, session_ids: Iterable[str]) -> dict[str, bool]:
        """Those of these chats with something the owner has not seen, and whether the turn he
        did not see ended with an error."""
        ids = list(dict.fromkeys(session_ids))
        out: dict[str, bool] = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                f"SELECT id, {UNSEEN_ERROR} FROM sessions LEFT JOIN session_ends e"
                f" ON e.session_id = id WHERE id IN ({marks}) AND {UNSEEN} AND {LISTED}",
                chunk,
            )
            out.update({str(r[0]): bool(r[1]) for r in rows})
        return out

    def unread_count(self) -> int:
        """Unread job chats (the Inbox)."""
        row = self.conn.execute(
            "SELECT COUNT(*) FROM sessions LEFT JOIN session_ends e ON e.session_id = id"
            f" WHERE {IN_INBOX} AND {UNSEEN}"
        ).fetchone()
        return int(row[0])

    def is_empty(self, session_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM messages WHERE session_id = ? LIMIT 1", (session_id,)
        ).fetchone()
        return row is None

    def discard_if_empty(self, session_id: str) -> bool:
        """Delete a session nobody wrote in. True when it was deleted."""
        cursor = self.conn.execute(
            f"DELETE FROM sessions WHERE id = ? AND NOT {HAS_MESSAGES} AND NOT {IS_MAIN}",
            (session_id,),
        )
        return cursor.rowcount > 0

    def prune_empty_sessions(self, older_than: float = 3600.0) -> int:
        """Delete sessions that never got a message and were last touched long enough ago that
        nobody has them open. Returns how many."""
        cursor = self.conn.execute(
            f"DELETE FROM sessions WHERE NOT {HAS_MESSAGES} AND NOT {IS_MAIN} AND updated_at < ?",
            (time.time() - older_than,),
        )
        return cursor.rowcount

    def set_pinned(self, session_id: str, pinned: bool) -> None:
        """Pin a session to the top of the lists, or take it down. Pinning one that already is
        keeps its place."""
        if pinned:
            self.conn.execute(
                "UPDATE sessions SET pinned_at = ? WHERE id = ? AND pinned_at IS NULL",
                (time.time(), session_id),
            )
        else:
            self.conn.execute("UPDATE sessions SET pinned_at = NULL WHERE id = ?", (session_id,))

    def family(self, session_id: str) -> list[str]:
        """The session and every subagent session under it, at any depth, the session first."""
        out = [session_id]
        for current in out:
            out.extend(
                row[0]
                for row in self.conn.execute(
                    "SELECT id FROM sessions WHERE parent_id = ? ORDER BY rowid", (current,)
                )
                if row[0] not in out
            )
        return out

    def delete_session(self, session_id: str) -> list[str]:
        """Delete a session for good: its messages, its compactions and its subagents' sessions,
        and what other tables quote of them. Usage, recall and log rows stay, without the link and
        the words, so totals over time do not drop. Job runs and lessons that name it keep the id,
        and memories made from it stay. Returns the ids that were deleted (none when there was no
        such session).

        The words are still in the search index's file pages after this (no search finds them):
        ``wipe`` takes them out, in small steps, since a long chat's take seconds."""
        if self.get_session(session_id) is None:
            return []
        ids = self.family(session_id)
        with self.conn:
            self.conn.execute("BEGIN")
            for sid in ids:
                # a job that delivers there says which session it was
                self.conn.execute(
                    "UPDATE job_sessions SET title = COALESCE((SELECT title FROM sessions"
                    " WHERE id = job_sessions.session_id), title) WHERE session_id = ?",
                    (sid,),
                )
                self.conn.execute("UPDATE usage SET session_id = NULL WHERE session_id = ?", (sid,))
                self.conn.execute(
                    "UPDATE recalls SET session_id = NULL WHERE session_id = ?", (sid,)
                )
                self.conn.execute(
                    "UPDATE trust_log SET session_id = NULL, action = '', reason = '',"
                    " quotes = '[]' WHERE session_id = ?",
                    (sid,),
                )
                self.conn.execute(
                    "UPDATE computer_log SET session_id = NULL, action = '{}', url = ''"
                    " WHERE session_id = ?",
                    (sid,),
                )
                self.conn.execute(
                    "UPDATE job_runs SET output = '', error = NULL WHERE session_id = ?", (sid,)
                )
                # the gate log quotes the start of each message: it goes with the chat
                self.conn.execute("DELETE FROM recall_gates WHERE session_id = ?", (sid,))
            # children first, so no row points at a parent that is gone
            for sid in reversed(ids):
                self.conn.execute("DELETE FROM sessions WHERE id = ?", (sid,))
            if not self.wipe_waits():
                self.conn.execute(
                    "INSERT INTO messages_fts (rowid, body, session_id) VALUES (?, '', '')",
                    (WIPE_MARK,),
                )
        return ids

    def wipe_waits(self) -> bool:
        """Whether words of deleted chats may still be in the file (``wipe``)."""
        mark = "SELECT 1 FROM messages_fts WHERE rowid = ?"
        return self.conn.execute(mark, (WIPE_MARK,)).fetchone() is not None

    def wipe(self) -> Iterator[None]:
        """Take the words of deleted chats out of the search index and the write-ahead log. Each
        step is a short transaction of its own: run it to the end, resting between the steps
        where others wait for the database. Nothing is lost when it stops halfway: the mark in the
        index stays until the end, and the next run starts over."""
        while self.wipe_waits():
            gone = [
                row[0]
                for row in self.conn.execute(
                    "SELECT rowid FROM messages_fts WHERE rowid != ?"
                    " AND session_id NOT IN (SELECT id FROM sessions)",
                    (WIPE_MARK,),
                )
            ]
            yield
            for start in range(0, len(gone), WIPE_ROWS):
                some = gone[start : start + WIPE_ROWS]
                marks = ",".join("?" * len(some))
                self.conn.execute(f"DELETE FROM messages_fts WHERE rowid IN ({marks})", some)
                yield
            # The index only notes that a row is gone; its words go when the parts of the index
            # are merged. The first step (negative) takes every part into one merge.
            pages = -WIPE_PAGES
            while True:
                before = self.conn.total_changes
                self.conn.execute(
                    "INSERT INTO messages_fts (messages_fts, rank) VALUES ('merge', ?)", (pages,)
                )
                if self.conn.total_changes - before < 2:
                    break
                pages = WIPE_PAGES
                yield
            left = self.conn.execute(
                "SELECT 1 FROM messages_fts WHERE rowid != ?"
                " AND session_id NOT IN (SELECT id FROM sessions) LIMIT 1",
                (WIPE_MARK,),
            ).fetchone()
            if left is None:  # else a chat was deleted meanwhile: once more
                self.conn.execute("DELETE FROM messages_fts WHERE rowid = ?", (WIPE_MARK,))
            yield
        # The log holds the pages as they were. It is emptied when nobody reads from it just now;
        # this never waits for them.
        wait = self.conn.execute("PRAGMA busy_timeout").fetchone()[0]
        for _ in range(WIPE_TRIES):
            self.conn.execute("PRAGMA busy_timeout = 0")
            try:
                busy = self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
            except sqlite3.OperationalError:
                busy = 1
            finally:
                self.conn.execute(f"PRAGMA busy_timeout = {int(wait)}")
            if not busy:
                return
            yield

    # the orchestrators (docs/design/orchestrator.md) -------------------------------------------

    def _shown(self) -> str:
        """For a search, which finds the orchestrators and their sessions too."""
        return AMONG_CHATS if self.hide_orchestrator else "1"

    def orchestrators(self, *, archived: bool = False) -> list[OrchestratorRow]:
        """The one used last first; with ``archived``, those too."""
        where = "" if archived else "WHERE archived_at IS NULL"
        rows = self.conn.execute(
            f"SELECT * FROM orchestrators {where} ORDER BY used_at DESC, rowid DESC"
        )
        return [_orchestrator_row(r) for r in rows]

    def orchestrator(self, session_id: str) -> OrchestratorRow | None:
        row = self.conn.execute(
            "SELECT * FROM orchestrators WHERE session_id = ?", (session_id,)
        ).fetchone()
        return _orchestrator_row(row) if row else None

    def is_orchestrator(self, session_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM orchestrators WHERE session_id = ?", (session_id,)
        ).fetchone()
        return row is not None

    def orchestrator_named(self, name: str) -> OrchestratorRow | None:
        """By its name, whatever the case; an archived one too, since names are unique."""
        wanted = " ".join(name.split()).casefold()
        return next(
            (o for o in self.orchestrators(archived=True) if o.name.casefold() == wanted), None
        )

    def create_orchestrator(
        self,
        *,
        name: str,
        model: str,
        profile: str,
        instructions: str = "",
        folder: str | None = None,
        session_model: str | None = None,
        session_effort: str | None = None,
    ) -> OrchestratorRow:
        """A new orchestrator: its chat and its row. The caller checks the fields."""
        made = self.create_session(model=model, profile=profile, cwd=folder or "")
        self.set_title(made.id, name)
        self.conn.execute(
            "INSERT INTO orchestrators (session_id, name, instructions, folder, session_model,"
            " session_effort, created_at, used_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                made.id,
                name,
                instructions,
                folder,
                session_model,
                session_effort,
                made.created_at,
                made.created_at,
            ),
        )
        self._first_orchestrator()
        found = self.orchestrator(made.id)
        assert found is not None
        return found

    def change_orchestrator(self, session_id: str, **changes: Any) -> None:
        """Set any of name, instructions, folder, session_model, session_effort, archived_at."""
        allowed = {
            "name",
            "instructions",
            "folder",
            "session_model",
            "session_effort",
            "archived_at",
        }
        assert set(changes) <= allowed
        if not changes:
            return
        self.conn.execute(
            f"UPDATE orchestrators SET {', '.join(f'{k} = ?' for k in changes)}"
            " WHERE session_id = ?",
            (*changes.values(), session_id),
        )
        if "name" in changes:
            self.set_title(session_id, str(changes["name"]))
        if changes.get("folder"):
            self.set_cwd(session_id, str(changes["folder"]))

    def _first_orchestrator(self) -> None:
        """The one an older Gary would find (table ``orchestrator``, room for one row): the
        first; when it is deleted, the one used last of those that are left."""
        self.conn.execute(
            "INSERT OR IGNORE INTO orchestrator"
            " (one, session_id, created_at, used_at, compacted_through)"
            " SELECT 1, session_id, created_at, used_at, compacted_through FROM orchestrators"
            " ORDER BY archived_at IS NOT NULL, used_at DESC LIMIT 1"
        )

    def adopt_orchestrator(self) -> None:
        """At start: what an older Gary changed while it ran on this database (a rollback). It
        knows one orchestrator, may have made it anew, renamed it to the agent's name, started
        sessions with it and had jobs deliver there."""
        row = self.conn.execute(
            "SELECT o.*, s.title FROM orchestrator o JOIN sessions s ON s.id = o.session_id"
        ).fetchone()
        if row is not None and not self.is_orchestrator(row["session_id"]):
            base = name = str(row["title"]).strip() or "Gary"
            number = 1
            while self.orchestrator_named(name) is not None:
                number += 1
                name = f"{base} {number}"
            self.conn.execute(
                "INSERT INTO orchestrators (session_id, name, created_at, used_at,"
                " compacted_through) VALUES (?, ?, ?, ?, ?)",
                (
                    row["session_id"],
                    name,
                    row["created_at"],
                    row["used_at"],
                    row["compacted_through"],
                ),
            )
        self.conn.execute(  # a job it moved away from its orchestrator
            "DELETE FROM orchestrator_targets"
            " WHERE job_id NOT IN (SELECT job_id FROM orchestrator_jobs)"
        )
        if row is not None:
            self.conn.execute(
                "INSERT OR IGNORE INTO orchestrator_members (session_id, orchestrator_id)"
                " SELECT session_id, ? FROM orchestrator_sessions WHERE session_id != ?",
                (row["session_id"], row["session_id"]),
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO orchestrator_targets (job_id, orchestrator_id)"
                " SELECT job_id, ? FROM orchestrator_jobs",
                (row["session_id"],),
            )
        self._first_orchestrator()
        self.conn.execute(
            "UPDATE sessions SET title = (SELECT name FROM orchestrators o"
            f" WHERE o.session_id = sessions.id) WHERE {IS_MAIN}"
        )

    def orchestrator_used(self, session_id: str, at: float | None = None) -> None:
        """A person wrote in it, got an answer there or opened it."""
        for table in ("orchestrators", "orchestrator"):
            self.conn.execute(
                f"UPDATE {table} SET used_at = ? WHERE session_id = ?",
                (at or time.time(), session_id),
            )

    def orchestrator_compacted(self, session_id: str, through: int) -> None:
        for table in ("orchestrators", "orchestrator"):
            self.conn.execute(
                f"UPDATE {table} SET compacted_through = ? WHERE session_id = ?",
                (through, session_id),
            )

    def forget_orchestrator(self) -> None:
        """After its session is deleted: jobs that delivered there deliver to the Inbox, also for
        an older Gary, which gets another of the orchestrators as its one."""
        self.conn.execute(
            "DELETE FROM orchestrator_jobs"
            " WHERE job_id NOT IN (SELECT job_id FROM orchestrator_targets)"
        )
        self._first_orchestrator()

    def last_message_id(self, session_id: str) -> int:
        row = self.conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM messages WHERE session_id = ?", (session_id,)
        ).fetchone()
        return int(row[0])

    def last_answer(self, session_id: str, after: int = 0) -> str:
        """The text of the newest message Gary wrote after message ``after``."""
        row = self.conn.execute(
            "SELECT content FROM messages WHERE session_id = ? AND id > ? AND role = 'assistant'"
            " ORDER BY id DESC LIMIT 1",
            (session_id, after),
        ).fetchone()
        if row is None:
            return ""
        blocks = json.loads(row["content"])
        return "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()

    def hide_since(self, session_id: str, after: int) -> None:
        """Mark every message after ``after`` as part of a turn Gary chose to say nothing in
        (``meta.silent``): the model keeps it, the apps draw nothing."""
        rows = self.conn.execute(
            "SELECT id, meta FROM messages WHERE session_id = ? AND id > ?", (session_id, after)
        ).fetchall()
        for row in rows:
            meta: dict[str, Any] = {}
            if row["meta"]:
                with contextlib.suppress(ValueError):
                    meta = json.loads(row["meta"])
            meta["silent"] = True
            self.conn.execute(
                "UPDATE messages SET meta = ? WHERE id = ?",
                (json.dumps(meta, ensure_ascii=False), row["id"]),
            )

    def queue_for_orchestrator(self, run_id: int) -> None:
        self.conn.execute("INSERT OR IGNORE INTO orchestrator_queue VALUES (?)", (run_id,))

    def _queued_runs(self, session_id: str | None) -> list[int]:
        """The job runs that wait to be told in this orchestrator, oldest first; None: those
        whose job delivers to none of them any more."""
        rows = self.conn.execute(
            "SELECT q.run_id FROM orchestrator_queue q LEFT JOIN job_runs r ON r.id = q.run_id"
            " LEFT JOIN orchestrator_targets t ON t.job_id = r.job_id"
            " WHERE t.orchestrator_id IS ? ORDER BY q.run_id",
            (session_id,),
        )
        return [int(row[0]) for row in rows.fetchall()]

    def take_for_orchestrator(self, session_id: str | None) -> list[int]:
        """``_queued_runs``, taken, so each is told once."""
        ids = self._queued_runs(session_id)
        self.conn.executemany(
            "DELETE FROM orchestrator_queue WHERE run_id = ?", [(i,) for i in ids]
        )
        return ids

    def orchestrator_waits(self, session_id: str | None) -> bool:
        return bool(self._queued_runs(session_id))

    # job runs that wait for a session (``job_deliveries``) --------------------------------------

    def queue_delivery(self, run_id: int, session_id: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO job_deliveries (run_id, session_id) VALUES (?, ?)",
            (run_id, session_id),
        )

    def deliveries_wait(self, session_id: str) -> bool:
        return (
            self.conn.execute(
                "SELECT 1 FROM job_deliveries WHERE session_id = ? LIMIT 1", (session_id,)
            ).fetchone()
            is not None
        )

    def delivery_chats(self) -> list[str]:
        """The chats a job's result waits for, also those that are deleted."""
        rows = self.conn.execute("SELECT DISTINCT session_id FROM job_deliveries")
        return [str(r[0]) for r in rows.fetchall()]

    def take_deliveries(self, session_id: str) -> list[int]:
        """The runs that wait for this chat, oldest first, taken, so each is told once."""
        rows = self.conn.execute(
            "SELECT run_id FROM job_deliveries WHERE session_id = ? ORDER BY run_id", (session_id,)
        ).fetchall()
        self.conn.execute("DELETE FROM job_deliveries WHERE session_id = ?", (session_id,))
        return [int(r[0]) for r in rows]

    def can_take_jobs(self, session: Session) -> bool:
        """Whether a job may deliver into it: a chat of the owner's or an orchestrator's, never
        a subagent's, a dream's or a job's own."""
        return session.parent_id is None and session.kind is None

    # the sessions the orchestrators made (gary/orchestration.py) -------------------------------

    def mark_made(self, session_id: str, main: str) -> None:
        """The orchestrator ``main`` made this session."""
        self.conn.execute(
            "INSERT OR IGNORE INTO orchestrator_sessions (session_id, created_at) VALUES (?, ?)",
            (session_id, time.time()),
        )
        self.conn.execute(
            "INSERT OR IGNORE INTO orchestrator_members (session_id, orchestrator_id)"
            " VALUES (?, ?)",
            (session_id, main),
        )

    def made_by(self, session_ids: Iterable[str]) -> dict[str, tuple[str, str]]:
        """Which orchestrator made each of these sessions, for those one did: (id, name)."""
        ids = list(dict.fromkeys(session_ids))
        out: dict[str, tuple[str, str]] = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                "SELECT m.session_id, o.session_id, o.name FROM orchestrator_members m"
                " JOIN orchestrators o ON o.session_id = m.orchestrator_id"
                f" WHERE m.session_id IN ({marks})",
                chunk,
            )
            out.update({str(r[0]): (str(r[1]), str(r[2])) for r in rows})
        return out

    def members(self, main: str | None = None) -> list[Member]:
        """The sessions the orchestrator ``main`` (None: any) made, the last active first."""
        where, params = ("WHERE m.orchestrator_id = ?", (main,)) if main else ("", ())
        rows = self.conn.execute(
            "SELECT s.id, m.orchestrator_id, s.updated_at, m.resolved_at, m.resolved_by,"
            " m.reopened_at FROM orchestrator_members m JOIN sessions s ON s.id = m.session_id"
            f" {where} ORDER BY s.updated_at DESC, s.rowid DESC",
            params,
        )
        return [Member(*tuple(r)) for r in rows]

    def member(self, session_id: str) -> Member | None:
        row = self.conn.execute(
            "SELECT s.id, m.orchestrator_id, s.updated_at, m.resolved_at, m.resolved_by,"
            " m.reopened_at FROM orchestrator_members m JOIN sessions s ON s.id = m.session_id"
            " WHERE m.session_id = ?",
            (session_id,),
        ).fetchone()
        return Member(*tuple(row)) if row else None

    def set_resolved(self, session_id: str, by: str | None) -> None:
        """``by``: owner or orchestrator; None: it is open again, and the days without activity
        count from now."""
        now = time.time()
        if by is None:
            self.conn.execute(
                "UPDATE orchestrator_members SET resolved_at = NULL, resolved_by = NULL,"
                " reopened_at = ? WHERE session_id = ?",
                (now, session_id),
            )
        else:
            self.conn.execute(
                "UPDATE orchestrator_members SET resolved_at = ?, resolved_by = ?"
                " WHERE session_id = ?",
                (now, by, session_id),
            )

    def made_artifacts(self, main: str, limit: int = 12) -> list[dict[str, Any]]:
        """The artifacts the sessions of an orchestrator made (their subagents' too, under the
        session), the last changed first."""
        rows = self.conn.execute(
            "SELECT a.id, a.title, a.kind, m.session_id AS session, a.updated_at"
            " FROM artifacts a JOIN sessions s ON s.id = a.session_id"
            " JOIN orchestrator_members m ON m.session_id = COALESCE(s.parent_id, s.id)"
            " WHERE m.orchestrator_id = ? ORDER BY a.updated_at DESC, a.rowid DESC LIMIT ?",
            (main, limit),
        )
        return [dict(r) for r in rows]

    def queue_send(self, session_id: str, text: str, *, tainted: bool) -> None:
        self.conn.execute(
            "INSERT INTO orchestrator_outbox (session_id, text, tainted, created_at)"
            " VALUES (?, ?, ?, ?)",
            (session_id, text, int(tainted), time.time()),
        )

    def take_send(self, session_id: str) -> tuple[str, bool] | None:
        """The oldest message the orchestrator queued for this session, taken."""
        row = self.conn.execute(
            "SELECT id, text, tainted FROM orchestrator_outbox WHERE session_id = ?"
            " ORDER BY id LIMIT 1",
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        self.conn.execute("DELETE FROM orchestrator_outbox WHERE id = ?", (row["id"],))
        return str(row["text"]), bool(row["tainted"])

    def queued_sends(self, session_id: str | None = None) -> dict[str, int]:
        """How many messages wait, by session."""
        where, params = ("WHERE session_id = ?", (session_id,)) if session_id else ("", ())
        rows = self.conn.execute(
            f"SELECT session_id, COUNT(*) FROM orchestrator_outbox {where} GROUP BY session_id",
            params,
        )
        return {str(r[0]): int(r[1]) for r in rows}

    def drop_sends(self, session_id: str) -> int:
        cursor = self.conn.execute(
            "DELETE FROM orchestrator_outbox WHERE session_id = ?", (session_id,)
        )
        return cursor.rowcount

    def add_report(
        self,
        session_id: str,
        kind: str,
        *,
        by: str = "",
        state: str = "",
        after: int = 0,
        until: int = 0,
        detail: str = "",
    ) -> None:
        self.conn.execute(
            "INSERT INTO orchestrator_reports"
            " (session_id, kind, by, state, after, until, detail, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, kind, by, state, after, until, detail, time.time()),
        )

    def reports_wait(self, main: str) -> bool:
        return bool(self.reports(main))

    def reports(self, main: str) -> list[dict[str, Any]]:
        """What came back from this orchestrator's sessions and was not told yet, oldest first.
        They stay until ``drop_reports``, so a restart in the turn that tells them loses none."""
        rows = self.conn.execute(
            "SELECT r.* FROM orchestrator_reports r"
            " JOIN orchestrator_members m ON m.session_id = r.session_id"
            " WHERE m.orchestrator_id = ? ORDER BY r.id",
            (main,),
        ).fetchall()
        return [dict(r) for r in rows]

    def drop_reports(self, ids: Iterable[int]) -> None:
        self.conn.executemany("DELETE FROM orchestrator_reports WHERE id = ?", [(i,) for i in ids])

    def came_from_outside(self, session_id: str) -> bool:
        """Whether a message in the session was written after outside content without holding it
        as a data block: the orchestrator's into one of its sessions, a report or a job's result
        in the orchestrator (``meta.outside``, set by the daemon). The trust check goes on from
        there in every later turn, after a compaction too."""
        row = self.conn.execute(
            "SELECT 1 FROM messages WHERE session_id = ? AND meta LIKE '%\"outside\": true%'"
            " LIMIT 1",
            (session_id,),
        ).fetchone()
        return row is not None

    def answers(self, session_id: str, after: int = 0, limit: int = 1, until: int = 0) -> list[str]:
        """The texts of the newest ``limit`` messages Gary wrote after message ``after`` and up
        to ``until`` (0: the last), those with text, oldest first. A note a client draws (a
        restart's) is not an answer, nor is a turn he said nothing in."""
        rows = self.conn.execute(
            "SELECT content, meta FROM messages WHERE session_id = ? AND id > ?"
            " AND (? = 0 OR id <= ?) AND role = 'assistant' ORDER BY id DESC",
            (session_id, after, until, until),
        )
        out: list[str] = []
        for row in rows:
            if len(out) >= limit:
                break
            if row["meta"] and ('"notice"' in row["meta"] or '"silent"' in row["meta"]):
                continue
            blocks = json.loads(row["content"])
            text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
            if text:
                out.append(text)
        return list(reversed(out))

    def last_notice(self, session_id: str) -> str | None:
        """``meta.notice`` of the session's newest message (``restarted``: a restart cut its
        turn off), or None."""
        row = self.conn.execute(
            "SELECT meta FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        if row is None or not row["meta"]:
            return None
        with contextlib.suppress(ValueError):
            notice = json.loads(row["meta"]).get("notice")
            return str(notice) if notice else None
        return None

    def last_request(self, session_id: str, until: int = 0) -> dict[str, Any] | None:
        """The newest message to the session's agent that someone wrote (not a tool round, not
        a note), up to message ``until`` (0: the last): ``{id, said, speaker, from}``; ``said``
        is what a human typed, ``from`` is "orchestrator" for the orchestrator's."""
        rows = self.conn.execute(
            "SELECT id, speaker, said, meta FROM messages WHERE session_id = ?"
            " AND (? = 0 OR id <= ?)"
            " AND role = 'user' AND (speaker IS NOT NULL OR meta LIKE '%\"from\"%')"
            " ORDER BY id DESC LIMIT 1",
            (session_id, until, until),
        ).fetchone()
        if rows is None:
            return None
        meta: dict[str, Any] = {}
        if rows["meta"]:
            with contextlib.suppress(ValueError):
                meta = json.loads(rows["meta"])
        return {
            "id": int(rows["id"]),
            "said": str(rows["said"] or "").strip(),
            "speaker": rows["speaker"],
            "from": meta.get("from"),
        }

    def sent_by_main(self, session_id: str, limit: int) -> list[str]:
        """The newest ``limit`` messages an orchestrator sent this session, oldest first."""
        rows = self.conn.execute(
            "SELECT content FROM messages WHERE session_id = ? AND role = 'user'"
            ' AND meta LIKE \'%"from": "orchestrator"%\' ORDER BY id DESC LIMIT ?',
            (session_id, limit),
        ).fetchall()
        out = []
        for row in rows:
            texts = [str(b.get("text") or "") for b in json.loads(row["content"])]
            # not what Gary put beside it: a note, a new directory, memories
            text = next((x for x in texts if x.strip() and not x.startswith("[")), "")
            if text:
                out.append(text)
        return list(reversed(out))

    # forks (docs/design/fork.md) ---------------------------------------------------------------

    def fork_session(
        self,
        source_id: str,
        through_id: int,
        *,
        title: str,
        todos: list[dict[str, str]] | None,
    ) -> Session:
        """A new chat with a copy of ``source_id`` up to and including message ``through_id``:
        the messages (new ids, same order, searchable), the compactions the original had made
        by the time its next message was stored (ids mapped), and the chat's settings. Nothing
        in the original changes. The caller checks the point and copies the files."""
        source = self.get_session(source_id)
        if source is None:
            raise KeyError(source_id)
        now = time.time()
        fork_id = new_session_id(now)
        while self.get_session(fork_id) is not None:
            fork_id = new_session_id(now)
        with self.conn:
            self.conn.execute("BEGIN")
            self.conn.execute(
                "INSERT INTO sessions (id, profile, title, model, cwd, created_at, updated_at,"
                " system_prompt, effort, todos, context_files, lessons)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    fork_id,
                    source.profile,
                    title,
                    source.model,
                    source.cwd,
                    now,
                    now,
                    source.system_prompt,
                    source.effort,
                    json.dumps(todos, ensure_ascii=False) if todos else None,
                    json.dumps(source.context_files, ensure_ascii=False)
                    if source.context_files
                    else None,
                    json.dumps(source.lessons) if source.lessons else None,
                ),
            )
            rows = self.conn.execute(
                "SELECT id, role, content, context, created_at, speaker, said, meta"
                " FROM messages WHERE session_id = ? AND id <= ? ORDER BY id",
                (source_id, through_id),
            ).fetchall()
            following = self.conn.execute(
                "SELECT created_at FROM messages WHERE session_id = ? AND id > ?"
                " ORDER BY id LIMIT 1",
                (source_id, through_id),
            ).fetchone()
            until = following[0] if following else float("inf")
            # what was sent then: a compaction made after the fork point changed `context` of
            # earlier messages; undo those changes, the latest first
            sent: dict[int, str | None] = {int(r["id"]): r["context"] for r in rows}
            for undo in self.conn.execute(
                "SELECT u.message_id, u.context FROM compaction_undo u"
                " JOIN compactions c ON c.id = u.compaction_id"
                " WHERE c.session_id = ? AND c.created_at >= ? AND u.message_id <= ?"
                " ORDER BY c.id DESC",
                (source_id, until, through_id),
            ):
                sent[int(undo["message_id"])] = undo["context"]
            mapped: list[tuple[int, int]] = []  # (original id, fork id), in order
            for row in rows:
                cur = self.conn.execute(
                    "INSERT INTO messages (session_id, role, content, context, created_at,"
                    " speaker, said, meta) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        fork_id,
                        row["role"],
                        row["content"],
                        sent[int(row["id"])],
                        row["created_at"],
                        row["speaker"],
                        row["said"],
                        row["meta"],
                    ),
                )
                new_id = int(cur.lastrowid or 0)
                mapped.append((int(row["id"]), new_id))
                body = blocks_to_text(json.loads(row["content"]))
                if body:
                    self.conn.execute(
                        "INSERT INTO messages_fts (body, session_id, message_id) VALUES (?, ?, ?)",
                        (body, fork_id, new_id),
                    )
            compactions = self.conn.execute(
                "SELECT c.*, k.kept_id FROM compactions c"
                " LEFT JOIN compaction_kept k ON k.compaction_id = c.id"
                " WHERE c.session_id = ? AND c.created_at < ? AND c.head_last_id <= ?"
                " ORDER BY c.id",
                (source_id, until, through_id),
            ).fetchall()
            for c in compactions:
                kept = c["kept_id"]
                if kept is not None and not any(old == kept for old, _ in mapped):
                    continue  # it kept a message the copy does not have: not this history
                cur = self.conn.execute(
                    "INSERT INTO compactions (session_id, created_at, head_last_id, tail_first_id,"
                    " summary, tokens_before, tokens_after, attempts, reason)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        fork_id,
                        c["created_at"],
                        _map_below(mapped, c["head_last_id"]),
                        _map_above(mapped, c["tail_first_id"]),
                        c["summary"],
                        c["tokens_before"],
                        c["tokens_after"],
                        c["attempts"],
                        c["reason"],
                    ),
                )
                if kept is not None:
                    self.conn.execute(
                        "INSERT INTO compaction_kept (compaction_id, kept_id) VALUES (?, ?)",
                        (cur.lastrowid, dict(mapped)[kept]),
                    )
            # how full the original's context was then: its last request before the next
            # message, or the last of those compactions when that is newer
            last = self.conn.execute(
                "SELECT ts, input_tokens + output_tokens + cache_read_tokens + cache_write_tokens"
                " FROM usage WHERE session_id = ? AND side = 0 AND ts < ? ORDER BY id DESC LIMIT 1",
                (source_id, until),
            ).fetchone()
            counts = [(float(last[0]), int(last[1]))] if last else []
            counts += [(float(c["created_at"]), int(c["tokens_after"])) for c in compactions]
            size = max(counts)[1] if counts else 0
            self.conn.execute(
                "INSERT INTO session_forks (session_id, source_id, source_message, created_at,"
                " context_tokens) VALUES (?, ?, ?, ?, ?)",
                (fork_id, source_id, through_id, now, size),
            )
        fork = self.get_session(fork_id)
        assert fork is not None
        return fork

    def forked_from(self, session_id: str) -> dict[str, Any] | None:
        """Where a fork came from: {id, message} (the original's id and message id), or None
        for a chat that is not a fork."""
        row = self.conn.execute(
            "SELECT source_id, source_message FROM session_forks WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        return {"id": row["source_id"], "message": int(row["source_message"])}

    def message_ids(self, session_id: str) -> list[int]:
        """The ids of a session's messages, oldest first: the n-th is the n-th of ``messages``."""
        return [
            int(r[0])
            for r in self.conn.execute(
                "SELECT id FROM messages WHERE session_id = ? ORDER BY id", (session_id,)
            )
        ]

    def set_title(self, session_id: str, title: str) -> None:
        self.conn.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session_id))

    def replace_title(self, session_id: str, old: str, new: str) -> bool:
        """Set a title only where ``old`` still stands, in one step: a name the owner gave the
        chat meanwhile is never written over."""
        cursor = self.conn.execute(
            "UPDATE sessions SET title = ? WHERE id = ? AND title = ?", (new, session_id, old)
        )
        return cursor.rowcount > 0

    def first_exchange(self, session_id: str) -> tuple[str, str, str] | None:
        """What the first message of a human in a chat said, the names of its files, and Gary's
        first answer to it ("" when there is none). None when no human began the chat."""
        rows = self.conn.execute(
            "SELECT role, content, speaker, said, meta FROM messages WHERE session_id = ?"
            " ORDER BY id LIMIT 40",
            (session_id,),
        ).fetchall()
        if not rows or rows[0]["speaker"] is None or rows[0]["speaker"].startswith("job:"):
            return None
        names = ", ".join(
            str(b.get("name"))
            for b in json.loads(rows[0]["content"])
            if b.get("type") == "attachment"
        )
        answer = ""
        for row in rows[1:]:
            if row["speaker"] is not None:
                break
            if row["role"] == "assistant":
                said = [b for b in json.loads(row["content"]) if b.get("type") == "text"]
                answer = "\n".join(str(b.get("text") or "") for b in said).strip() or answer
        return str(rows[0]["said"] or ""), names, answer

    def unnamed_chats(self) -> list[tuple[Session, str, str]]:
        """The chats that still have the title Gary took from their first message: each with
        that message (and its files' names) and his first answer, newest first. A chat whose
        title is anything else was named by a model or by the owner, and is not here."""
        rows = self.conn.execute(
            f"SELECT * FROM sessions WHERE {HAS_MESSAGES} AND {TOP_LEVEL} AND {AMONG_CHATS}"
            " ORDER BY updated_at DESC, rowid DESC"
        ).fetchall()
        return [(s, *found) for s in map(_session, rows) if (found := self.unnamed(s)) is not None]

    def unnamed(self, session: Session) -> tuple[str, str] | None:
        """The first message and answer of a chat that still has its first-line title. An
        orchestrator and the sessions it made are named by others."""
        among = self.conn.execute(
            f"SELECT 1 FROM sessions WHERE id = ? AND {AMONG_CHATS}", (session.id,)
        ).fetchone()
        found = self.first_exchange(session.id) if session.title and among else None
        if found is None:
            return None
        said, names, answer = found
        line = said if said.strip() else names
        if session.title not in (title_from_text(line), _old_title_from_text(line)):
            return None
        return "\n".join(part for part in (said, names) if part.strip()), answer

    def set_system_prompt(self, session_id: str, prompt: str | None) -> None:
        """``None``: the next turn writes it again."""
        self.conn.execute(
            "UPDATE sessions SET system_prompt = ? WHERE id = ?", (prompt, session_id)
        )

    def set_cwd(self, session_id: str, cwd: str) -> None:
        self.conn.execute("UPDATE sessions SET cwd = ? WHERE id = ?", (cwd, session_id))

    def set_model(self, session_id: str, model: str) -> None:
        self.conn.execute("UPDATE sessions SET model = ? WHERE id = ?", (model, session_id))

    def set_effort(self, session_id: str, effort: str | None) -> None:
        self.conn.execute("UPDATE sessions SET effort = ? WHERE id = ?", (effort, session_id))

    def set_todos(self, session_id: str, todos: list[dict[str, str]]) -> None:
        self.conn.execute(
            "UPDATE sessions SET todos = ? WHERE id = ?",
            (json.dumps(todos, ensure_ascii=False), session_id),
        )

    def todos(self, session_id: str) -> list[dict[str, str]]:
        row = self.conn.execute("SELECT todos FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return _json_list(row["todos"]) if row else []

    def add_context_files(self, session_id: str, files: list[dict[str, str]]) -> None:
        """Remember project instruction files read into the session, after those before."""
        row = self.conn.execute(
            "SELECT context_files FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return
        known = _json_list(row["context_files"])
        self.conn.execute(
            "UPDATE sessions SET context_files = ? WHERE id = ?",
            (json.dumps(known + files, ensure_ascii=False), session_id),
        )

    def set_kind(self, session_id: str, kind: str | None) -> None:
        self.conn.execute("UPDATE sessions SET kind = ? WHERE id = ?", (kind, session_id))

    def set_lessons(self, session_id: str, ids: list[int]) -> None:
        """The lessons that went into the session's system prompt."""
        self.conn.execute(
            "UPDATE sessions SET lessons = ? WHERE id = ?", (json.dumps(ids), session_id)
        )

    def last_user_message_id(self, session_id: str) -> int | None:
        row = self.conn.execute(
            "SELECT id FROM messages WHERE session_id = ? AND role = 'user'"
            ' AND content NOT LIKE \'[{"type": "tool_result"%\' ORDER BY id DESC LIMIT 1',
            (session_id,),
        ).fetchone()
        return int(row[0]) if row else None

    def message_rows(self, session_id: str, *, after: float = 0.0) -> list[dict[str, Any]]:
        """Stored messages with their ids and times, oldest first (for dreaming). ``ours``: the
        orchestrator wrote it, not the user."""
        rows = self.conn.execute(
            'SELECT id, role, content, created_at, meta LIKE \'%"from": "orchestrator"%\' AS ours'
            " FROM messages WHERE session_id = ? AND created_at > ? ORDER BY id",
            (session_id, after),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "role": r["role"],
                "content": json.loads(r["content"]),
                "at": r["created_at"],
                "ours": bool(r["ours"]),
            }
            for r in rows
        ]

    def add_skill_change(self, session_id: str, change: dict[str, str]) -> None:
        row = self.conn.execute(
            "SELECT skill_changes FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return
        known = _json_list(row["skill_changes"])
        known.append({**change, "at": time.time()})
        self.conn.execute(
            "UPDATE sessions SET skill_changes = ? WHERE id = ?",
            (json.dumps(known, ensure_ascii=False), session_id),
        )

    # subagents ------------------------------------------------------------------------------

    def create_child(
        self, *, parent: Session, call_id: str, model: str, cwd: str, title: str
    ) -> Session:
        """A session for one subagent of ``parent``, made by its delegate call ``call_id``."""
        child = self.create_session(model=model, cwd=cwd, profile=parent.profile)
        self.conn.execute(
            "UPDATE sessions SET parent_id = ?, parent_call = ?, run_state = ?, title = ?"
            " WHERE id = ?",
            (parent.id, call_id, "running", title, child.id),
        )
        if parent.effort:
            self.set_effort(child.id, parent.effort)
        found = self.get_session(child.id)
        assert found is not None
        return found

    def set_run_state(self, session_id: str, state: str) -> None:
        self.conn.execute("UPDATE sessions SET run_state = ? WHERE id = ?", (state, session_id))

    def children(self, parent_id: str) -> list[Session]:
        rows = self.conn.execute(
            "SELECT * FROM sessions WHERE parent_id = ? ORDER BY created_at, rowid", (parent_id,)
        ).fetchall()
        return [_session(r) for r in rows]

    def close_interrupted_turns(self, notice: str, result: str, since: float) -> list[str]:
        """Chats whose turn was cut off when Gary stopped (a restart, a crash): their history
        ends in the middle of a turn. Each gets results for calls left open and ``notice`` as
        Gary's last words, so the chat says why it stopped. Only chats changed since ``since``,
        and never a subagent's. Returns the session ids."""
        rows = self.conn.execute(
            "SELECT s.id, m.role, m.content, m.meta FROM sessions s JOIN messages m"
            " ON m.id = (SELECT MAX(id) FROM messages WHERE session_id = s.id)"
            " WHERE s.updated_at >= ? AND s.parent_id IS NULL",
            (since,),
        ).fetchall()
        closed: list[str] = []
        for row in rows:
            try:
                content = json.loads(row["content"])
            except ValueError:
                continue
            if not isinstance(content, list):
                continue
            calls = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]
            if row["role"] == "assistant" and not calls:
                continue  # it ended with an answer
            if row["role"] == "assistant":
                self.add_message(
                    row["id"],
                    "user",
                    [
                        {
                            "type": "tool_result",
                            "tool_use_id": c.get("id"),
                            "content": result,
                            "is_error": True,
                        }
                        for c in calls
                    ],
                )
            self.add_message(
                row["id"],
                "assistant",
                [{"type": "text", "text": notice}],
                meta={"notice": "restarted"},
            )
            closed.append(row["id"])
        return closed

    # delegation in the background (gary/agent/delegations.py) ------------------------------------

    def open_delegation(self, call_id: str, session_id: str) -> None:
        """A delegate call's children run on after its turn: noted until their result is given."""
        self.conn.execute(
            "INSERT OR REPLACE INTO delegate_runs (call_id, session_id, started_at, ended_at)"
            " VALUES (?, ?, ?, NULL)",
            (call_id, session_id, time.time()),
        )

    def close_delegation(self, call_id: str) -> None:
        self.conn.execute(
            "UPDATE delegate_runs SET ended_at = ? WHERE call_id = ?", (time.time(), call_id)
        )

    def open_delegations(self) -> list[tuple[str, str]]:
        """(call id, chat id) of background delegations that never gave their result: a
        restart cut them off. Oldest first."""
        rows = self.conn.execute(
            "SELECT call_id, session_id FROM delegate_runs WHERE ended_at IS NULL"
            " ORDER BY started_at, rowid"
        ).fetchall()
        return [(str(r[0]), str(r[1])) for r in rows]

    def children_of_call(self, session_id: str, call_id: str) -> list[Session]:
        """The subagents one delegate call of a chat made, in the order they were made."""
        rows = self.conn.execute(
            "SELECT * FROM sessions WHERE parent_id = ? AND parent_call = ? ORDER BY rowid",
            (session_id, call_id),
        ).fetchall()
        return [_session(r) for r in rows]

    def stop_stale_children(self) -> int:
        """Subagents that were running when Gary stopped: they are not any more."""
        cursor = self.conn.execute(
            "UPDATE sessions SET run_state = 'stopped' WHERE run_state = 'running'"
        )
        return cursor.rowcount

    # messages -------------------------------------------------------------------------------

    def add_message(
        self,
        session_id: str,
        role: str,
        content: list[dict[str, Any]],
        *,
        speaker: str | None = None,
        said: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> int:
        """Store a message. ``speaker`` and ``said`` only for a message a human typed: who it
        was and exactly what they typed (see docs/design/security.md, provenance). ``meta``:
        what a client shows besides the content, never sent to the model (see ``annotate``)."""
        now = time.time()
        if speaker is None:
            said = None
        extra = json.dumps(meta, ensure_ascii=False) if meta else None
        with self.conn:
            self.conn.execute("BEGIN")
            cur = self.conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at, speaker, said, meta)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    role,
                    json.dumps(content, ensure_ascii=False),
                    now,
                    speaker,
                    said,
                    extra,
                ),
            )
            message_id = int(cur.lastrowid or 0)
            body = blocks_to_text(content)
            if body:
                self.conn.execute(
                    "INSERT INTO messages_fts (body, session_id, message_id) VALUES (?, ?, ?)",
                    (body, session_id, message_id),
                )
            self.conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))
        return message_id

    def messages(self, session_id: str) -> list[dict[str, Any]]:
        """Stored messages, oldest first, with ``meta`` on those that have it (for clients)."""
        rows = self.conn.execute(
            "SELECT role, content, meta FROM messages WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()
        return [_message(r) for r in rows]

    def newest_messages(
        self, session_id: str, last: int, before: int | None = None
    ) -> tuple[list[dict[str, Any]], int]:
        """The end of a chat, or of what is before message number ``before``: at least ``last``
        messages (or all there are), oldest first, and the number of the first. It begins where a
        turn does, so every tool result has its call and an answer is whole."""
        ids = self.message_ids(session_id)
        end = len(ids) if before is None else min(before, len(ids))
        start = max(0, end - last)
        rows = self._messages(session_id, ids[start:end])
        while start > 0 and not begins_turn(rows[0]):
            back = max(0, start - 50)
            older = self._messages(session_id, ids[back:start])
            at = next((i for i in reversed(range(len(older))) if begins_turn(older[i])), 0)
            rows, start = older[at:] + rows, back + at
        return rows, start

    def _messages(self, session_id: str, ids: list[int]) -> list[dict[str, Any]]:
        """Those of its messages, which follow each other."""
        if not ids:
            return []
        rows = self.conn.execute(
            "SELECT role, content, meta FROM messages WHERE session_id = ? AND id BETWEEN ? AND ?"
            " ORDER BY id",
            (session_id, ids[0], ids[-1]),
        ).fetchall()
        return [_message(r) for r in rows]

    def annotate(self, session_id: str, key: str, value: Any, *, append: bool = False) -> None:
        """Note something a client draws after the session's last message (a review card,
        next-step buttons): ``meta[key] = value``, or added to the list ``meta[key]`` with
        ``append``. Nothing of it goes to the model."""
        row = self.conn.execute(
            "SELECT id, meta FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        if row is None:
            return
        meta: dict[str, Any] = {}
        if row["meta"]:
            with contextlib.suppress(ValueError):
                meta = json.loads(row["meta"])
        if append:
            listed = meta.get(key)
            meta[key] = [*(listed if isinstance(listed, list) else []), value]
        else:
            meta[key] = value
        self.conn.execute(
            "UPDATE messages SET meta = ? WHERE id = ?",
            (json.dumps(meta, ensure_ascii=False), row["id"]),
        )

    # context: what the model is sent ----------------------------------------------------------

    def latest_compaction(
        self, session_id: str, *, with_summary: bool = False
    ) -> Compaction | None:
        where = " AND c.summary IS NOT NULL" if with_summary else ""
        row = self.conn.execute(
            "SELECT c.*, k.kept_id FROM compactions c"
            " LEFT JOIN compaction_kept k ON k.compaction_id = c.id"
            f" WHERE c.session_id = ?{where} ORDER BY c.id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        return Compaction(**dict(row)) if row else None

    def context_rows(self, session_id: str) -> list[ContextRow]:
        """The conversation as it goes to the model.

        Without a compaction this is every message. After one, the messages between the
        protected head and the tail are replaced by the summary. A compaction inside a long turn
        keeps that turn's opening message (``kept_id``) from among them, just before the summary.
        """
        rows = self.conn.execute(
            "SELECT id, role, content, context FROM messages WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()
        compaction = self.latest_compaction(session_id, with_summary=True)
        out: list[ContextRow] = []
        summary_placed = compaction is None
        summary = (
            ContextRow(
                None,
                "user",
                summary_message(compaction.summary or "", in_turn=compaction.kept_id is not None),
            )
            if compaction
            else None
        )
        for row in rows:
            if (
                compaction
                and compaction.head_last_id < row["id"] < compaction.tail_first_id
                and row["id"] != compaction.kept_id
            ):
                continue
            if not summary_placed and summary and row["id"] >= compaction.tail_first_id:
                out.append(summary)
                summary_placed = True
            out.append(
                ContextRow(row["id"], row["role"], json.loads(row["context"] or row["content"]))
            )
        if not summary_placed and summary:
            out.append(summary)
        return out

    def summarized_outside(self, session_id: str) -> list[list[dict[str, Any]]]:
        """The stored messages the summary stands in for that may hold outside content (a data
        block, an attached file), as they were stored. The summary says what they said, so a
        chat stays marked by them after they have left the context (the trust check)."""
        compaction = self.latest_compaction(session_id, with_summary=True)
        if compaction is None:
            return []
        rows = self.conn.execute(
            "SELECT content FROM messages WHERE session_id = ? AND id > ? AND id < ?"
            " AND (content LIKE '%untrusted_data%' OR content LIKE '%\"kind\"%') ORDER BY id",
            (session_id, compaction.head_last_id, compaction.tail_first_id),
        ).fetchall()
        return [json.loads(row["content"]) for row in rows]

    def context(self, session_id: str) -> list[dict[str, Any]]:
        return [{"role": r.role, "content": r.content} for r in self.context_rows(session_id)]

    def apply_compaction(
        self,
        session_id: str,
        *,
        head_last_id: int,
        tail_first_id: int,
        summary: str | None,
        overrides: dict[int, list[dict[str, Any]]],
        tokens_before: int,
        tokens_after: int,
        attempts: int,
        reason: str,
        kept_id: int | None = None,
    ) -> Compaction:
        """Record a compaction in one transaction. ``overrides`` maps message ids to the content
        the model should see from now on; the stored original is left as it is. ``kept_id`` is a
        message between head and tail that stays as it is (see ``context_rows``)."""
        now = time.time()
        with self.conn:
            self.conn.execute("BEGIN")
            cur = self.conn.execute(
                "INSERT INTO compactions (session_id, created_at, head_last_id, tail_first_id,"
                " summary, tokens_before, tokens_after, attempts, reason)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    now,
                    head_last_id,
                    tail_first_id,
                    summary,
                    tokens_before,
                    tokens_after,
                    attempts,
                    reason,
                ),
            )
            for message_id, content in overrides.items():
                # what it sent before, for a fork from before this compaction (fork_session)
                self.conn.execute(
                    "INSERT OR REPLACE INTO compaction_undo (compaction_id, message_id, context)"
                    " SELECT ?, id, context FROM messages WHERE id = ? AND session_id = ?",
                    (cur.lastrowid, message_id, session_id),
                )
                self.conn.execute(
                    "UPDATE messages SET context = ? WHERE id = ? AND session_id = ?",
                    (json.dumps(content, ensure_ascii=False), message_id, session_id),
                )
            if kept_id is not None:
                self.conn.execute(
                    "INSERT INTO compaction_kept (compaction_id, kept_id) VALUES (?, ?)",
                    (cur.lastrowid, kept_id),
                )
        return Compaction(
            int(cur.lastrowid or 0),
            session_id,
            now,
            head_last_id,
            tail_first_id,
            summary,
            tokens_before,
            tokens_after,
            attempts,
            reason,
            kept_id,
        )

    def spoken_ids(self, session_id: str) -> set[int]:
        """The ids of the messages a person spoke (``meta.voice``, set by a spoken turn)."""
        return set(self.spoken_languages(session_id))

    def spoken_languages(self, session_id: str) -> dict[int, str]:
        """The messages a person spoke, by id, each with the language it was heard in
        (``meta.language``, "" when none was given)."""
        rows = self.conn.execute(
            "SELECT id, CASE WHEN json_valid(meta) THEN json_extract(meta, '$.language') END"
            " FROM messages WHERE session_id = ? AND meta IS NOT NULL AND"
            " (CASE WHEN json_valid(meta) THEN json_extract(meta, '$.voice') END) = 1",
            (session_id,),
        ).fetchall()
        return {int(row[0]): row[1] if isinstance(row[1], str) else "" for row in rows}

    def last_spoken_language(self, session_id: str = "") -> str:
        """The language the newest spoken message was heard in ("" when none): of one chat, or
        with no id of any chat, among the last few thousand messages."""
        heard = "(CASE WHEN json_valid(meta) THEN json_extract(meta, '$.language') END)"
        where, args = (
            ("session_id = ?", (session_id,))
            if session_id
            else (
                "id > (SELECT COALESCE(MAX(id), 0) FROM messages) - 5000",
                (),
            )
        )
        row = self.conn.execute(
            f"SELECT {heard} FROM messages WHERE {where} AND meta IS NOT NULL"
            f" AND COALESCE({heard}, '') != '' ORDER BY id DESC LIMIT 1",
            args,
        ).fetchone()
        return row[0] if row and isinstance(row[0], str) else ""

    def strip_thinking(self, session_id: str, *, since_id: int = 0) -> int:
        """Remove thinking blocks from what the model is sent. The originals are kept.

        Used when the API says the blocks no longer belong to this conversation, and (with
        ``since_id``, the messages from that id on) after a spoken turn on another model than
        the chat's. Returns the number of messages that changed.
        """
        changed = 0
        with self.conn:
            self.conn.execute("BEGIN")
            rows = self.conn.execute(
                "SELECT id, content, context FROM messages WHERE session_id = ? AND id >= ?",
                (session_id, since_id),
            ).fetchall()
            for row in rows:
                blocks = json.loads(row["context"] or row["content"])
                kept = [b for b in blocks if b.get("type") not in THINKING_BLOCKS]
                if len(kept) == len(blocks):
                    continue
                kept = kept or [{"type": "text", "text": "[reasoning left out]"}]
                self.conn.execute(
                    "UPDATE messages SET context = ? WHERE id = ?",
                    (json.dumps(kept, ensure_ascii=False), row["id"]),
                )
                changed += 1
        return changed

    def context_tokens(self, session_id: str) -> int:
        """How full the context was at the last count: the provider's own numbers from the
        latest request of the conversation itself (not a trust check's or a summary's), or the
        estimate made by a compaction if that is newer."""
        usage = self.conn.execute(
            "SELECT ts, input_tokens + output_tokens + cache_read_tokens + cache_write_tokens"
            " FROM usage WHERE session_id = ? AND side = 0 ORDER BY id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        compaction = self.latest_compaction(session_id)
        counts = [(compaction.created_at, compaction.tokens_after)] if compaction else []
        if usage:
            counts.append((float(usage[0]), int(usage[1])))
        fork = self.conn.execute(
            "SELECT created_at, context_tokens FROM session_forks WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if fork:  # the original's count at the answer, until the fork has one of its own
            counts.append((float(fork[0]), int(fork[1])))
        # the newest; on a tie the first (a compaction over a request), as before
        return max(counts, key=lambda c: c[0])[1] if counts else 0

    def messages_since(self, session_id: str, since: float) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM messages WHERE session_id = ? AND created_at > ?",
            (session_id, since),
        ).fetchone()
        return int(row[0])

    def message_count(self, session_id: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM messages WHERE session_id = ?", (session_id,)
        ).fetchone()
        return int(row[0])

    def answered(self, session_ids: Iterable[str]) -> set[str]:
        """Of these sessions, those with an answer of Gary's that a fork can start from: one of
        his messages with no tool call in it (gary/forks.py ``is_answer``)."""
        ids = list(dict.fromkeys(session_ids))
        if not ids:
            return set()
        content = "(CASE WHEN json_valid(m.content) THEN m.content END)"
        rows = self.conn.execute(
            "SELECT s.value FROM json_each(?) s WHERE EXISTS (SELECT 1 FROM messages m"
            " WHERE m.session_id = s.value AND m.role = 'assistant'"
            f" AND json_type({content}) = 'array'"
            f" AND NOT EXISTS (SELECT 1 FROM json_each(COALESCE({content}, '[]')) b"
            "  WHERE b.type = 'object' AND json_extract(b.value, '$.type') = 'tool_use'))",
            (json.dumps(ids),),
        ).fetchall()
        return {str(r[0]) for r in rows}

    def search(self, query: str, limit: int = 20) -> list[SearchHit]:
        """Sessions whose title or messages match, best match first, one hit per session."""
        fts = _fts_query(query)
        hits: dict[str, SearchHit] = {}
        if fts:
            rows = self.conn.execute(
                "SELECT s.*, snippet(messages_fts, 0, '[', ']', '...', 12) AS snip"
                " FROM messages_fts JOIN sessions s ON s.id = messages_fts.session_id"
                f" WHERE messages_fts MATCH ? AND {self._shown().replace('sessions.id', 's.id')}"
                " ORDER BY rank LIMIT ?",
                (fts, limit * 5),
            ).fetchall()
            for row in rows:
                listed = row["kind"] is None or (
                    row["kind"] == JOB_KIND and row["delivered_at"] is not None
                )
                if row["id"] not in hits and row["parent_id"] is None and listed:
                    snippet = re.sub(r"\s+", " ", row["snip"]).strip()
                    hits[row["id"]] = SearchHit(_session(row), snippet)
        like = f"%{query.strip()}%"
        for row in self.conn.execute(
            f"SELECT * FROM sessions WHERE title LIKE ? AND {LISTED} AND {self._shown()}"
            " ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (like, limit),
        ).fetchall():
            hits.setdefault(row["id"], SearchHit(_session(row), row["title"]))
        return list(hits.values())[:limit]

    # usage ----------------------------------------------------------------------------------

    # who said what, and the trust log ---------------------------------------------------------

    def owner_words(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """The messages a human typed in this session and its parents (a subagent works for
        its parent's owner, and a session an orchestrator made for the owner of that one), newest
        ``limit``, oldest first. What the orchestrator itself wrote there has no speaker and is
        never here, nor are its instructions. Each is ``{id, at, speaker, text,
        answered}``; ``answered`` is Gary's text right before it in the same session (what the
        human was replying to), or None. A job's prompt counts only when a human created the
        job. Tool results, text Gary added and turns no human started are never here."""
        chain: list[str] = []
        current: str | None = session_id
        while current and current not in chain and len(chain) < 10:
            chain.append(current)
            row = self.conn.execute(
                "SELECT parent_id FROM sessions WHERE id = ?", (current,)
            ).fetchone()
            above = row["parent_id"] if row else None
            if above is None:
                above = self.made_by([current]).get(current, (None, ""))[0]
            current = above
        marks = ",".join("?" for _ in chain)
        rows = self.conn.execute(
            f"SELECT id, session_id, created_at, speaker, said FROM messages"
            f" WHERE session_id IN ({marks}) AND speaker IS NOT NULL AND said IS NOT NULL"
            f" ORDER BY id DESC LIMIT ?",
            (*chain, limit * 2),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            speaker = str(row["speaker"])
            if speaker.startswith("job:"):
                job = self.conn.execute(
                    "SELECT created_by FROM jobs WHERE id = ?", (speaker[4:],)
                ).fetchone()
                if job is None or job["created_by"] != "owner":
                    continue
            elif speaker != "owner" and not speaker.startswith("channel:"):
                continue
            out.append(
                {
                    "id": int(row["id"]),
                    "at": float(row["created_at"]),
                    "speaker": speaker,
                    "text": str(row["said"]),
                    "answered": self._answered(str(row["session_id"]), int(row["id"])),
                }
            )
            if len(out) >= limit:
                break
        out.reverse()
        return out

    def _answered(self, session_id: str, message_id: int) -> str | None:
        """Gary's last text before a message: what a reply like "looks good, send it" was
        about."""
        rows = self.conn.execute(
            "SELECT role, content, speaker FROM messages WHERE session_id = ? AND id < ?"
            " ORDER BY id DESC LIMIT 12",
            (session_id, message_id),
        ).fetchall()
        for row in rows:
            if row["role"] == "user" and row["speaker"] is not None:
                return None  # the human spoke before Gary answered: nothing answered
            if row["role"] != "assistant":
                continue
            text = "\n".join(
                b.get("text", "")
                for b in json.loads(row["content"])
                if isinstance(b, dict) and b.get("type") == "text"
            ).strip()
            if text:
                return text
        return None

    def log_trust(
        self,
        *,
        session_id: str,
        call_id: str,
        tool: str,
        action: str,
        decision: str,
        reason: str = "",
        quotes: list[dict[str, Any]] | None = None,
        model: str = "",
        ms: int | None = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO trust_log (ts, session_id, call_id, tool, action, decision, reason,"
            " quotes, model, ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                time.time(),
                session_id or None,
                call_id,
                tool,
                action[:2000],
                decision,
                reason[:500],
                json.dumps(quotes or [], ensure_ascii=False),
                model,
                ms,
            ),
        )
        return int(cur.lastrowid or 0)

    def trust_outcome(self, entry_id: int, outcome: str) -> None:
        self.conn.execute("UPDATE trust_log SET outcome = ? WHERE id = ?", (outcome, entry_id))

    def trust_log(
        self, *, session_id: str | None = None, limit: int = 100, before: int | None = None
    ) -> list[dict[str, Any]]:
        where, params = [], []
        if session_id:
            where.append("session_id = ?")
            params.append(session_id)
        if before:
            where.append("id < ?")
            params.append(before)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        rows = self.conn.execute(
            f"SELECT * FROM trust_log {clause} ORDER BY id DESC LIMIT ?", (*params, limit)
        ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["quotes"] = json.loads(item["quotes"] or "[]")
            out.append(item)
        return out

    def record_usage(
        self,
        *,
        session_id: str | None,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        first_token_ms: int | None = None,
        total_ms: int | None = None,
        side: bool = False,
    ) -> None:
        """``side``: a request beside the conversation (the trust check, a summary). It counts
        in what the session cost, not in how full its context is (``context_tokens``)."""
        self.conn.execute(
            "INSERT INTO usage (session_id, ts, model, input_tokens, output_tokens,"
            " cache_read_tokens, cache_write_tokens, first_token_ms, total_ms, side)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                time.time(),
                model,
                input_tokens,
                output_tokens,
                cache_read_tokens,
                cache_write_tokens,
                first_token_ms,
                total_ms,
                int(side),
            ),
        )

    def _totals(self, where: str, params: tuple[Any, ...]) -> UsageTotals:
        row = self.conn.execute(
            "SELECT COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0),"
            " COALESCE(SUM(cache_read_tokens), 0), COALESCE(SUM(cache_write_tokens), 0),"
            f" COUNT(*) FROM usage WHERE {where}",
            params,
        ).fetchone()
        return UsageTotals(*(int(v) for v in row))

    def models_used(self, session_id: str) -> list[str]:
        """The models that answered in a session, the first first (a fallback shows up here)."""
        rows = self.conn.execute(
            "SELECT model FROM usage WHERE session_id = ? GROUP BY model ORDER BY MIN(id)",
            (session_id,),
        ).fetchall()
        return [row["model"] for row in rows]

    def usage_for_session(self, session_id: str) -> UsageTotals:
        return self._totals("session_id = ?", (session_id,))

    def usage_since(self, since: float) -> UsageTotals:
        return self._totals("ts >= ?", (since,))

    def usage_this_week(self, now: datetime | None = None) -> UsageTotals:
        return self.usage_since(week_start(now).timestamp())

    def usage_by_day_since(self, since: float) -> list[tuple[str, UsageTotals]]:
        """Totals per local calendar day (``YYYY-MM-DD``) from ``since``, oldest first. Days
        without requests are left out."""
        rows = self.conn.execute(
            "SELECT date(ts, 'unixepoch', 'localtime') AS day, SUM(input_tokens),"
            " SUM(output_tokens), SUM(cache_read_tokens), SUM(cache_write_tokens), COUNT(*)"
            " FROM usage WHERE ts >= ? GROUP BY day ORDER BY day",
            (since,),
        ).fetchall()
        return [(r[0], UsageTotals(*(int(v) for v in r[1:]))) for r in rows]

    def usage_by_model_since(self, since: float) -> list[tuple[str, UsageTotals]]:
        rows = self.conn.execute(
            "SELECT model, SUM(input_tokens), SUM(output_tokens), SUM(cache_read_tokens),"
            " SUM(cache_write_tokens), COUNT(*) FROM usage WHERE ts >= ?"
            " GROUP BY model ORDER BY SUM(input_tokens + output_tokens) DESC",
            (since,),
        ).fetchall()
        return [(r[0], UsageTotals(*(int(v) for v in r[1:]))) for r in rows]

    def record_recall(
        self,
        *,
        session_id: str,
        ms: int,
        results: int,
        outcome: str,
        tokens: int = 0,
        source: str = "auto",
    ) -> None:
        """One recall: the automatic one before a turn (``auto``) or the model's memory_recall
        (``tool``), and about how many tokens its memories added to the context."""
        self.conn.execute(
            "INSERT INTO recalls (session_id, ts, ms, results, outcome, tokens, source)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (session_id, time.time(), ms, results, outcome, tokens, source),
        )

    def record_gate(
        self,
        *,
        session_id: str | None,
        excerpt: str,
        decision: str,
        score: float | None,
        ms: int,
        provider: str,
        error: str = "",
    ) -> None:
        """One recall gate decision (skipped, searched or error), with the first
        ``GATE_EXCERPT`` characters of the message. Rows older than ``GATE_KEEP_DAYS`` go."""
        now = time.time()
        text = " ".join(excerpt.split())
        if len(text) > GATE_EXCERPT:
            text = text[: GATE_EXCERPT - 1].rstrip() + "\u2026"
        self.conn.execute(
            "INSERT INTO recall_gates (ts, session_id, excerpt, decision, score, ms, provider,"
            " error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (now, session_id, text, decision, score, ms, provider, error or None),
        )
        self.conn.execute("DELETE FROM recall_gates WHERE ts < ?", (now - GATE_KEEP_DAYS * 86400,))

    def gate_log(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """The newest recall gate decisions first, with their session's title."""
        rows = self.conn.execute(
            "SELECT g.id, g.ts, g.session_id, g.excerpt, g.decision, g.score, g.ms,"
            " g.provider, g.error, s.title AS session_title FROM recall_gates g"
            " LEFT JOIN sessions s ON s.id = g.session_id ORDER BY g.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def memory_tokens(self, session_id: str) -> int:
        """About how many tokens recall (automatic and the model's own) put into a session."""
        row = self.conn.execute(
            "SELECT COALESCE(SUM(tokens), 0) FROM recalls WHERE session_id = ?", (session_id,)
        ).fetchone()
        return int(row[0])

    def recall_latency_since(self, since: float) -> dict[str, int | None]:
        """Median recall time for recalls before a turn that answered, and how many did and
        did not. The model's own memory_recall calls are left out: nothing waits on those."""
        rows = self.conn.execute(
            "SELECT ms, outcome FROM recalls WHERE ts >= ? AND source = 'auto' ORDER BY ms",
            (since,),
        ).fetchall()
        answered = [int(r["ms"]) for r in rows if r["outcome"] == "ok"]
        return {
            "median_ms": answered[len(answered) // 2] if answered else None,
            "answered": len(answered),
            "too_late": sum(1 for r in rows if r["outcome"] == "timeout"),
            "failed": sum(1 for r in rows if r["outcome"] == "error"),
        }

    def latency_since(self, since: float) -> tuple[int | None, int]:
        """Median first-token latency in ms and the number of measured requests."""
        values = [
            int(r[0])
            for r in self.conn.execute(
                "SELECT first_token_ms FROM usage WHERE ts >= ? AND first_token_ms IS NOT NULL"
                " ORDER BY first_token_ms",
                (since,),
            )
        ]
        if not values:
            return None, 0
        return values[len(values) // 2], len(values)


def _session(row: sqlite3.Row) -> Session:
    return Session(
        id=row["id"],
        profile=row["profile"],
        title=row["title"],
        model=row["model"],
        cwd=row["cwd"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        system_prompt=row["system_prompt"],
        effort=row["effort"],
        todos=_json_list(row["todos"]) or None,
        context_files=_json_list(row["context_files"]) or None,
        parent_id=row["parent_id"],
        parent_call=row["parent_call"],
        run_state=row["run_state"],
        skill_changes=_json_list(row["skill_changes"]) or None,
        kind=row["kind"],
        lessons=_json_list(row["lessons"]) or None,
        pinned_at=row["pinned_at"],
        job_id=row["job_id"],
        delivered_at=row["delivered_at"],
        seen_at=row["seen_at"],
    )


def _map_below(mapped: list[tuple[int, int]], old: int) -> int:
    """A fork's id for a lower bound (``head_last_id``): the fork id of the last copied
    message at or before ``old``, 0 when there is none."""
    found = 0
    for original, new in mapped:
        if original > old:
            break
        found = new
    return found


def _map_above(mapped: list[tuple[int, int]], old: int) -> int:
    """A fork's id for an upper bound (``tail_first_id``): the fork id of the first copied
    message at or after ``old``, or one past the last when there is none (0 stays 0)."""
    if old <= 0:
        return old
    for original, new in mapped:
        if original >= old:
            return new
    return (mapped[-1][1] + 1) if mapped else 0


def _json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except ValueError:
        return []
    return value if isinstance(value, list) else []
