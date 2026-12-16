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
from dataclasses import asdict, dataclass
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
    # Auto (docs/design/auto.md): a fast model answers each message and hands the hard ones to
    # the smart model, which is then this session's ``model``
    auto: bool = False

    @property
    def unread(self) -> bool:
        return self.delivered_at is not None and self.delivered_at > (self.seen_at or 0)


@dataclass(frozen=True)
class ContextRow:
    """One message as the model sees it. ``id`` is None for a compaction summary."""

    id: int | None
    role: str
    content: list[dict[str, Any]]
    # the model that wrote an assistant message (``meta.model``), "" when it was not kept
    model: str = ""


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
    """A session title from the first thing the user wrote: first line, trimmed at a word."""
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    line = re.sub(r"\s+", " ", line)
    if len(line) <= TITLE_MAX:
        return line
    cut = line[:TITLE_MAX].rsplit(" ", 1)[0] or line[:TITLE_MAX]
    return cut.rstrip(" ,.;:") + "..."


def blocks_to_text(content: list[dict[str, Any]]) -> str:
    """The searchable text of a message: what was said, which tools ran and what they returned."""
    parts: list[str] = []
    for block in content:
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


class Store:
    def __init__(self, path: Path | str) -> None:
        self.conn: sqlite3.Connection = connect(path)

    def close(self) -> None:
        self.conn.close()

    # sessions -------------------------------------------------------------------------------

    def create_session(
        self, *, model: str, cwd: str = "", profile: str = "default", auto: bool = False
    ) -> Session:
        self.prune_empty_sessions()  # chats that were opened and closed without a word
        now = time.time()
        session = Session(
            id=new_session_id(now),
            profile=profile,
            title="",
            model=model,
            cwd=cwd,
            created_at=now,
            updated_at=now,
            auto=auto,
        )
        self.conn.execute(
            "INSERT INTO sessions (id, profile, title, model, cwd, created_at, updated_at, auto)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (session.id, profile, "", model, cwd, now, now, int(auto)),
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

    def latest_session(self, profile: str | None = None) -> Session | None:
        if profile is None:
            row = self.conn.execute(
                f"SELECT * FROM sessions WHERE {HAS_MESSAGES} AND {TOP_LEVEL}"
                " ORDER BY updated_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
        else:
            row = self.conn.execute(
                f"SELECT * FROM sessions WHERE profile = ? AND {HAS_MESSAGES} AND {TOP_LEVEL}"
                " ORDER BY updated_at DESC, rowid DESC LIMIT 1",
                (profile,),
            ).fetchone()
        return _session(row) if row else None

    def list_sessions(self, limit: int = 20) -> list[Session]:
        """The sessions that have something in them: the pinned ones first (last pinned
        first), then the newest. A session is made when a chat opens, so one nobody wrote in
        stays out of every list until its first message."""
        rows = self.conn.execute(
            f"SELECT * FROM sessions WHERE {HAS_MESSAGES} AND {LISTED}"
            " ORDER BY pinned_at IS NULL, pinned_at DESC, updated_at DESC, rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_session(r) for r in rows]

    def inbox(self, limit: int = 50) -> list[Session]:
        """Job chats that a run delivered into, newest delivery first."""
        rows = self.conn.execute(
            f"SELECT * FROM sessions WHERE {IN_INBOX} ORDER BY delivered_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_session(r) for r in rows]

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

    def mark_delivered(self, session_id: str, at: float | None = None) -> None:
        """A job run delivered into this chat: it is in the Inbox and unread."""
        now = at or time.time()
        self.conn.execute(
            "UPDATE sessions SET delivered_at = ?, updated_at = MAX(updated_at, ?) WHERE id = ?",
            (now, now, session_id),
        )

    def mark_seen(self, session_id: str, at: float | None = None) -> None:
        self.conn.execute(
            "UPDATE sessions SET seen_at = ? WHERE id = ?", (at or time.time(), session_id)
        )

    def unread_count(self) -> int:
        row = self.conn.execute(
            f"SELECT COUNT(*) FROM sessions WHERE {IN_INBOX}"
            " AND delivered_at > COALESCE(seen_at, 0)"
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
            "DELETE FROM sessions WHERE id = ? AND NOT " + HAS_MESSAGES,
            (session_id,),
        )
        return cursor.rowcount > 0

    def prune_empty_sessions(self, older_than: float = 3600.0) -> int:
        """Delete sessions that never got a message and were last touched long enough ago that
        nobody has them open. Returns how many."""
        cursor = self.conn.execute(
            "DELETE FROM sessions WHERE NOT " + HAS_MESSAGES + " AND updated_at < ?",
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
        """Delete a session for good: its messages, their search index, its compactions and
        its subagents' sessions. Usage and recall rows stay, without the link, so totals over
        time do not drop. Job runs and lessons that name it keep the id. Returns the ids that
        were deleted (none when there was no such session)."""
        if self.get_session(session_id) is None:
            return []
        ids = self.family(session_id)
        with self.conn:
            self.conn.execute("BEGIN")
            for sid in ids:
                self.conn.execute("DELETE FROM messages_fts WHERE session_id = ?", (sid,))
                self.conn.execute("UPDATE usage SET session_id = NULL WHERE session_id = ?", (sid,))
                self.conn.execute(
                    "UPDATE recalls SET session_id = NULL WHERE session_id = ?", (sid,)
                )
                self.conn.execute(
                    "UPDATE trust_log SET session_id = NULL WHERE session_id = ?", (sid,)
                )
                self.conn.execute(
                    "UPDATE auto_turns SET session_id = NULL WHERE session_id = ?", (sid,)
                )
                # the gate log quotes the start of each message: it goes with the chat
                self.conn.execute("DELETE FROM recall_gates WHERE session_id = ?", (sid,))
            # children first, so no row points at a parent that is gone
            for sid in reversed(ids):
                self.conn.execute("DELETE FROM sessions WHERE id = ?", (sid,))
        return ids

    def set_title(self, session_id: str, title: str) -> None:
        self.conn.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session_id))

    def set_system_prompt(self, session_id: str, prompt: str) -> None:
        self.conn.execute(
            "UPDATE sessions SET system_prompt = ? WHERE id = ?", (prompt, session_id)
        )

    def set_cwd(self, session_id: str, cwd: str) -> None:
        self.conn.execute("UPDATE sessions SET cwd = ? WHERE id = ?", (cwd, session_id))

    def set_model(self, session_id: str, model: str) -> None:
        self.conn.execute("UPDATE sessions SET model = ? WHERE id = ?", (model, session_id))

    def set_auto(self, session_id: str, auto: bool) -> None:
        self.conn.execute("UPDATE sessions SET auto = ? WHERE id = ?", (int(auto), session_id))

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
        """Stored messages with their ids and times, oldest first (for dreaming)."""
        rows = self.conn.execute(
            "SELECT id, role, content, created_at FROM messages WHERE session_id = ?"
            " AND created_at > ? ORDER BY id",
            (session_id, after),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "role": r["role"],
                "content": json.loads(r["content"]),
                "at": r["created_at"],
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
        out = []
        for r in rows:
            message: dict[str, Any] = {"role": r["role"], "content": json.loads(r["content"])}
            if r["meta"]:
                with contextlib.suppress(ValueError):
                    message["meta"] = json.loads(r["meta"])
            out.append(message)
        return out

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
        where = " AND summary IS NOT NULL" if with_summary else ""
        row = self.conn.execute(
            f"SELECT * FROM compactions WHERE session_id = ?{where} ORDER BY id DESC LIMIT 1",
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
            "SELECT id, role, content, context,"
            " CASE WHEN json_valid(meta) THEN json_extract(meta, '$.model') END AS model"
            " FROM messages WHERE session_id = ? ORDER BY id",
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
                ContextRow(
                    row["id"],
                    row["role"],
                    json.loads(row["context"] or row["content"]),
                    row["model"] if isinstance(row["model"], str) else "",
                )
            )
        if not summary_placed and summary:
            out.append(summary)
        return out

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
            for message_id, content in overrides.items():
                self.conn.execute(
                    "UPDATE messages SET context = ? WHERE id = ? AND session_id = ?",
                    (json.dumps(content, ensure_ascii=False), message_id, session_id),
                )
            cur = self.conn.execute(
                "INSERT INTO compactions (session_id, created_at, head_last_id, tail_first_id,"
                " summary, tokens_before, tokens_after, attempts, reason, kept_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                    kept_id,
                ),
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
        if compaction and (usage is None or compaction.created_at >= usage[0]):
            return compaction.tokens_after
        return int(usage[1]) if usage else 0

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

    def search(self, query: str, limit: int = 20) -> list[SearchHit]:
        """Sessions whose title or messages match, best match first, one hit per session."""
        fts = _fts_query(query)
        hits: dict[str, SearchHit] = {}
        if fts:
            rows = self.conn.execute(
                "SELECT s.*, snippet(messages_fts, 0, '[', ']', '...', 12) AS snip"
                " FROM messages_fts JOIN sessions s ON s.id = messages_fts.session_id"
                " WHERE messages_fts MATCH ? ORDER BY rank LIMIT ?",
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
            f"SELECT * FROM sessions WHERE title LIKE ? AND {LISTED}"
            " ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (like, limit),
        ).fetchall():
            hits.setdefault(row["id"], SearchHit(_session(row), row["title"]))
        return list(hits.values())[:limit]

    # usage ----------------------------------------------------------------------------------

    # who said what, and the trust log ---------------------------------------------------------

    def owner_words(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """The messages a human typed in this session and its parents (a subagent works for
        its parent's owner), newest ``limit``, oldest first. Each is ``{id, at, speaker, text,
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
            current = row["parent_id"] if row else None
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

    def record_auto_turn(
        self,
        *,
        session_id: str,
        route: str,
        reason: str,
        fast_model: str,
        smart_model: str,
        fast: UsageTotals,
        smart: UsageTotals,
        ms: int,
    ) -> None:
        """One Auto turn (docs/design/auto.md): ``route`` fast (the fast model answered), handed
        (it handed over) or smart (it started on the smart model), why, and each model's share."""
        self.conn.execute(
            "INSERT INTO auto_turns (session_id, ts, route, reason, fast_model, smart_model,"
            " fast_requests, fast_input, fast_output, fast_cache_read, fast_cache_write,"
            " smart_requests, smart_input, smart_output, smart_cache_read, smart_cache_write, ms)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                time.time(),
                route,
                reason,
                fast_model,
                smart_model,
                fast.requests,
                fast.input_tokens,
                fast.output_tokens,
                fast.cache_read_tokens,
                fast.cache_write_tokens,
                smart.requests,
                smart.input_tokens,
                smart.output_tokens,
                smart.cache_read_tokens,
                smart.cache_write_tokens,
                ms,
            ),
        )

    def auto_since(self, since: float, session_id: str | None = None) -> dict[str, Any]:
        """What Auto did since ``since`` (of one session, or of all): turns per route and why,
        each model role's tokens, the hand-over's own cost (the fast model's tokens in turns that
        went to the smart model anyway) and the median time of a turn per route."""
        where, params = "ts >= ?", (since,)
        if session_id is not None:
            where, params = "ts >= ? AND session_id = ?", (since, session_id)
        rows = self.conn.execute(
            f"SELECT * FROM auto_turns WHERE {where} ORDER BY id", params
        ).fetchall()
        routes = {"fast": 0, "handed": 0, "smart": 0}
        reasons: dict[str, int] = {}
        roles = {role: [0, 0, 0, 0, 0] for role in ("fast", "smart")}
        overhead = [0, 0, 0, 0, 0]
        times: dict[str, list[int]] = {"fast": [], "handed": [], "smart": []}
        for row in rows:
            routes[row["route"]] = routes.get(row["route"], 0) + 1
            reasons[row["reason"]] = reasons.get(row["reason"], 0) + 1
            times.setdefault(row["route"], []).append(int(row["ms"]))
            for role in ("fast", "smart"):
                values = [
                    row[f"{role}_input"],
                    row[f"{role}_output"],
                    row[f"{role}_cache_read"],
                    row[f"{role}_cache_write"],
                    row[f"{role}_requests"],
                ]
                roles[role] = [a + int(b) for a, b in zip(roles[role], values, strict=True)]
                if role == "fast" and row["route"] != "fast":
                    overhead = [a + int(b) for a, b in zip(overhead, values, strict=True)]

        def median(values: list[int]) -> int | None:
            ordered = sorted(values)
            return ordered[len(ordered) // 2] if ordered else None

        return {
            "turns": len(rows),
            "routes": routes,
            "reasons": reasons,
            "fast": asdict(UsageTotals(*roles["fast"])),
            "smart": asdict(UsageTotals(*roles["smart"])),
            "handover_cost": asdict(UsageTotals(*overhead)),
            "median_ms": {route: median(values) for route, values in times.items()},
        }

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
        auto=bool(row["auto"]),
    )


def _json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except ValueError:
        return []
    return value if isinstance(value, list) else []
