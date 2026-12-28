"""Lessons, the learning log and dreams, on Gary's SQLite database (migration 9).

A lesson is a short rule for one agent, with the session and message that taught it. Every
change to a lesson, a skill or a memory that learning makes is one entry in the log, with what
was there before and after, so a person can see it and undo it. What a person decided wins: a
lesson they edited, retired or brought back is ``locked``, and dreaming cannot change it.
"""

from __future__ import annotations

import difflib
import json
import re
import shutil
import sqlite3
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from gary.memory.client import MemoryClient

type MemoryLookup = Callable[[str], MemoryClient | None | Awaitable[MemoryClient | None]]

MAX_TEXT = 300
LIVE, DREAMING, YOU = "live", "dreaming", "you"
ACTIVE, RETIRED, EDITED = "active", "retired", "edited"
IN_PROMPT = (ACTIVE, EDITED)
SIMILAR = 0.85  # a new rule this close to an active one is the same rule
FIRST_DREAM_DAYS = 7  # the first dream reads at most this far back

LESSONS_HEADER = (
    "## Lessons learned\n"
    "Rules from earlier corrections. Follow them unless the user says otherwise now."
)

UNDO_YES, UNDO_PARTIAL, UNDO_NO = "yes", "partial", "no"
MEMORY_UNDO_NOTE = (
    "Undo makes the facts valid again if the memory engine still has them in its archive and "
    "writes the old text back. Observations made from them are made again by the engine, and "
    "links it pruned may not all come back."
)


class LearningError(Exception):
    """A change learning cannot make. The message is for whoever asked (a person or a model)."""


class Locked(LearningError):
    pass


@dataclass(frozen=True)
class Lesson:
    id: int
    agent: str
    text: str
    kind: str
    source: str
    session_id: str | None
    message_id: int | None
    evidence: list[dict[str, Any]]
    created_at: float
    updated_at: float
    times_shown: int
    times_used: int
    last_used_at: float | None
    status: str
    locked: bool

    def json(self) -> dict[str, Any]:
        return asdict(self)

    def snapshot(self) -> dict[str, Any]:
        return {"id": self.id, "text": self.text, "status": self.status}


@dataclass(frozen=True)
class Entry:
    id: int
    at: float
    agent: str
    source: str
    action: str
    target: str
    before: Any
    after: Any
    session_id: str | None
    dream_id: int | None
    note: str
    undo: str
    undone_at: float | None
    undone_by: int | None

    def json(self) -> dict[str, Any]:
        data = asdict(self)
        if self.undo == UNDO_PARTIAL:
            data["undo_note"] = MEMORY_UNDO_NOTE
        return data


@dataclass(frozen=True)
class Dream:
    id: int
    agent: str
    started_at: float
    finished_at: float | None
    status: str
    since: float
    until: float
    sessions: int
    requests: int
    tokens: int
    session_id: str | None
    summary: str
    error: str | None

    def json(self) -> dict[str, Any]:
        return asdict(self)


def normalise(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def clean_text(text: Any) -> str:
    value = " ".join(str(text or "").split())
    if not value:
        raise LearningError("the rule is empty")
    if len(value) > MAX_TEXT:
        raise LearningError(f"keep a rule under {MAX_TEXT} characters; it has {len(value)}")
    return value


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False)


def _load(raw: str | None) -> Any:
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _lesson(row: sqlite3.Row) -> Lesson:
    evidence = _load(row["evidence"])
    return Lesson(
        id=row["id"],
        agent=row["agent"],
        text=row["text"],
        kind=row["kind"],
        source=row["source"],
        session_id=row["session_id"],
        message_id=row["message_id"],
        evidence=evidence if isinstance(evidence, list) else [],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        times_shown=row["times_shown"],
        times_used=row["times_used"],
        last_used_at=row["last_used_at"],
        status=row["status"],
        locked=bool(row["locked"]),
    )


def _entry(row: sqlite3.Row) -> Entry:
    return Entry(
        id=row["id"],
        at=row["at"],
        agent=row["agent"],
        source=row["source"],
        action=row["action"],
        target=row["target"],
        before=_load(row["before"]),
        after=_load(row["after"]),
        session_id=row["session_id"],
        dream_id=row["dream_id"],
        note=row["note"],
        undo=row["undo"],
        undone_at=row["undone_at"],
        undone_by=row["undone_by"],
    )


def prompt_section(lessons: list[Lesson]) -> str:
    if not lessons:
        return ""
    return LESSONS_HEADER + "\n" + "\n".join(f"- {lesson.text}" for lesson in lessons)


class LearningStore:
    """Lessons, the log and dreams. Shares the connection of a ``gary.store.Store``."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    # lessons -------------------------------------------------------------------------------

    def get(self, lesson_id: int, agent: str | None = None) -> Lesson | None:
        row = self.conn.execute("SELECT * FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
        if row is None or (agent is not None and row["agent"] != agent):
            return None
        return _lesson(row)

    def _need(self, lesson_id: Any, agent: str | None) -> Lesson:
        try:
            number = int(str(lesson_id).lstrip("#"))
        except ValueError:
            raise LearningError(f"'{lesson_id}' is not a lesson id") from None
        lesson = self.get(number, agent)
        if lesson is None:
            raise LearningError(f"there is no lesson #{number}")
        return lesson

    def lessons(self, agent: str, *, retired: bool = True) -> list[Lesson]:
        where = "" if retired else " AND status IN ('active', 'edited')"
        rows = self.conn.execute(
            f"SELECT * FROM lessons WHERE agent = ?{where} ORDER BY id", (agent,)
        ).fetchall()
        return [_lesson(r) for r in rows]

    def for_prompt(self, agent: str, *, max_rules: int, max_chars: int) -> list[Lesson]:
        """The lessons a new session's prompt holds: the person's own first, then the most used,
        then the most recently used or added; cut at ``max_rules`` and ``max_chars``, so the
        oldest unused go first. Returned in id order."""
        active = self.lessons(agent, retired=False)

        def rank(lesson: Lesson) -> tuple[Any, ...]:
            recent = max(lesson.last_used_at or 0.0, lesson.created_at)
            return (lesson.locked or lesson.status == EDITED, lesson.times_used, recent)

        chosen: list[Lesson] = []
        used = 0
        for lesson in sorted(active, key=rank, reverse=True):
            if len(chosen) >= max_rules:
                break
            if used + len(lesson.text) + 3 > max_chars:
                continue
            chosen.append(lesson)
            used += len(lesson.text) + 3
        return sorted(chosen, key=lambda lesson: lesson.id)

    def mark_shown(self, ids: list[int]) -> None:
        if ids:
            marks = ",".join("?" * len(ids))
            self.conn.execute(
                f"UPDATE lessons SET times_shown = times_shown + 1 WHERE id IN ({marks})", ids
            )

    def mark_used(self, agent: str, ids: list[int]) -> int:
        now = time.time()
        count = 0
        for lesson_id in ids:
            count += self.conn.execute(
                "UPDATE lessons SET times_used = times_used + 1, last_used_at = ?"
                " WHERE id = ? AND agent = ?",
                (now, int(lesson_id), agent),
            ).rowcount
        return count

    def similar(self, agent: str, text: str) -> Lesson | None:
        """An active lesson that says the same thing, if there is one."""
        wanted = normalise(text)
        for lesson in self.lessons(agent, retired=False):
            have = normalise(lesson.text)
            if have == wanted or difflib.SequenceMatcher(None, have, wanted).ratio() >= SIMILAR:
                return lesson
        return None

    def added_in_session(self, session_id: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM lessons WHERE session_id = ? AND source = ?",
            (session_id, LIVE),
        ).fetchone()
        return int(row[0])

    def add(
        self,
        agent: str,
        text: Any,
        *,
        source: str,
        session_id: str | None,
        message_id: int | None = None,
        note: str = "",
        dream_id: int | None = None,
    ) -> tuple[Lesson, bool]:
        """Add a rule. Returns the lesson and True, or the lesson that already says it and
        False (it is counted as used)."""
        value = clean_text(text)
        same = self.similar(agent, value)
        if same is not None:
            self.mark_used(agent, [same.id])
            return self._need(same.id, agent), False
        now = time.time()
        with self.conn:
            self.conn.execute("BEGIN")
            cur = self.conn.execute(
                "INSERT INTO lessons (agent, text, source, session_id, message_id, created_at,"
                " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (agent, value, source, session_id, message_id, now, now),
            )
            lesson_id = int(cur.lastrowid or 0)
            self._log(
                agent,
                source,
                "lesson_added",
                f"#{lesson_id}",
                None,
                [{"id": lesson_id, "text": value, "status": ACTIVE}],
                session_id=session_id,
                dream_id=dream_id,
                note=note,
            )
        return self._need(lesson_id, agent), True

    def _write(self, lesson: Lesson, *, text: str, status: str, locked: bool) -> bool:
        """Change one lesson, unless it got locked meanwhile (when the change is not the
        person's own). True when it was written."""
        guard = "" if locked else " AND locked = 0"
        cur = self.conn.execute(
            f"UPDATE lessons SET text = ?, status = ?, locked = ?, updated_at = ?"
            f" WHERE id = ?{guard}",
            (text, status, int(locked or lesson.locked), time.time(), lesson.id),
        )
        return cur.rowcount > 0

    def _unlocked(self, lessons: list[Lesson]) -> None:
        for lesson in lessons:
            if lesson.locked:
                raise Locked(f"lesson #{lesson.id} was set by the user; leave it")

    def change(
        self,
        agent: str,
        lesson_id: Any,
        text: Any,
        *,
        source: str,
        note: str = "",
        dream_id: int | None = None,
        session_id: str | None = None,
    ) -> Lesson:
        """Rewrite a lesson. By the person (``source=you``) it becomes ``edited`` and locked."""
        lesson = self._need(lesson_id, agent)
        value = clean_text(text)
        mine = source == YOU
        if not mine:
            self._unlocked([lesson])
        if lesson.status == RETIRED and not mine:
            raise LearningError(f"lesson #{lesson.id} is retired")
        status = EDITED if mine else lesson.status
        if mine and lesson.status == RETIRED:
            status = RETIRED
        with self.conn:
            self.conn.execute("BEGIN")
            if not self._write(lesson, text=value, status=status, locked=mine):
                raise Locked(f"lesson #{lesson.id} was set by the user; leave it")
            self._log(
                agent,
                source,
                "lesson_changed",
                f"#{lesson.id}",
                [lesson.snapshot()],
                [{"id": lesson.id, "text": value, "status": status}],
                session_id=session_id or lesson.session_id,
                dream_id=dream_id,
                note=note,
            )
        return self._need(lesson.id, agent)

    def set_status(
        self,
        agent: str,
        lesson_id: Any,
        status: str,
        *,
        source: str,
        note: str = "",
        dream_id: int | None = None,
    ) -> Lesson:
        """Retire a lesson, or (the person only) bring it back."""
        lesson = self._need(lesson_id, agent)
        mine = source == YOU
        if not mine:
            self._unlocked([lesson])
        if status not in (ACTIVE, RETIRED):
            raise LearningError("status is active or retired")
        if status == ACTIVE:
            if not mine:
                raise LearningError("only the user brings a retired lesson back")
            if lesson.status != RETIRED:
                raise LearningError(f"lesson #{lesson.id} is not retired")
            new = EDITED if self._was_edited(lesson.id) else ACTIVE
            action = "lesson_restored"
        else:
            if lesson.status == RETIRED:
                raise LearningError(f"lesson #{lesson.id} is retired already")
            new = RETIRED
            action = "lesson_retired"
        with self.conn:
            self.conn.execute("BEGIN")
            if not self._write(lesson, text=lesson.text, status=new, locked=mine):
                raise Locked(f"lesson #{lesson.id} was set by the user; leave it")
            self._log(
                agent,
                source,
                action,
                f"#{lesson.id}",
                [lesson.snapshot()],
                [{"id": lesson.id, "text": lesson.text, "status": new}],
                session_id=lesson.session_id,
                dream_id=dream_id,
                note=note,
            )
        return self._need(lesson.id, agent)

    def _was_edited(self, lesson_id: int) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM learning_log WHERE source = ? AND action = 'lesson_changed'"
            " AND target = ? LIMIT 1",
            (YOU, f"#{lesson_id}"),
        ).fetchone()
        return row is not None

    def merge(
        self,
        agent: str,
        ids: list[Any],
        text: Any,
        *,
        source: str,
        note: str = "",
        dream_id: int | None = None,
    ) -> Lesson:
        """One lesson from several: the first keeps the new text and every lesson's evidence,
        the others are retired."""
        lessons = [self._need(lesson_id, agent) for lesson_id in ids]
        if len({lesson.id for lesson in lessons}) < 2:
            raise LearningError("merge needs two or more different lessons")
        self._unlocked(lessons)
        if any(lesson.status == RETIRED for lesson in lessons):
            raise LearningError("a retired lesson cannot be merged")
        value = clean_text(text)
        keep, rest = lessons[0], lessons[1:]
        evidence = list(keep.evidence)
        for other in rest:
            evidence += [
                *(
                    [{"session_id": other.session_id, "message_id": other.message_id}]
                    if other.session_id
                    else []
                ),
                *other.evidence,
            ]
        used = sum(lesson.times_used for lesson in lessons)
        with self.conn:
            self.conn.execute("BEGIN")
            for lesson in lessons:
                text_now = value if lesson is keep else lesson.text
                status = keep.status if lesson is keep else RETIRED
                if not self._write(lesson, text=text_now, status=status, locked=False):
                    raise Locked(f"lesson #{lesson.id} was set by the user; leave it")
            self.conn.execute(
                "UPDATE lessons SET evidence = ?, times_used = ? WHERE id = ?",
                (_json(evidence), used, keep.id),
            )
            self._log(
                agent,
                source,
                "lesson_merged",
                ", ".join(f"#{lesson.id}" for lesson in lessons),
                [lesson.snapshot() for lesson in lessons],
                [{"id": keep.id, "text": value, "status": keep.status}]
                + [{"id": o.id, "text": o.text, "status": RETIRED} for o in rest],
                session_id=keep.session_id,
                dream_id=dream_id,
                note=note,
            )
        return self._need(keep.id, agent)

    # the log -------------------------------------------------------------------------------

    def _log(
        self,
        agent: str,
        source: str,
        action: str,
        target: str,
        before: Any,
        after: Any,
        *,
        session_id: str | None = None,
        dream_id: int | None = None,
        note: str = "",
        undo: str = UNDO_YES,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO learning_log (at, agent, source, action, target, before, after,"
            " session_id, dream_id, note, undo) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                time.time(),
                agent,
                source,
                action,
                target,
                _json(before),
                _json(after),
                session_id,
                dream_id,
                " ".join(str(note or "").split())[:500],
                undo,
            ),
        )
        return int(cur.lastrowid or 0)

    def log(self, agent: str, source: str, action: str, target: str, before: Any, after: Any,
            **more: Any) -> int:  # fmt: skip
        """Write one entry (skills and memory call this; lessons log themselves)."""
        return self._log(agent, source, action, target, before, after, **more)

    def entries(
        self, agent: str | None = None, *, limit: int = 50, before: int | None = None
    ) -> list[Entry]:
        where, params = [], []
        if agent is not None:
            where.append("agent = ?")
            params.append(agent)
        if before is not None:
            where.append("id < ?")
            params.append(before)
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        rows = self.conn.execute(
            f"SELECT * FROM learning_log{clause} ORDER BY id DESC LIMIT ?", (*params, limit)
        ).fetchall()
        return [_entry(r) for r in rows]

    def entry(self, entry_id: int) -> Entry | None:
        row = self.conn.execute("SELECT * FROM learning_log WHERE id = ?", (entry_id,)).fetchone()
        return _entry(row) if row else None

    def entries_for_lesson(self, lesson_id: int) -> list[Entry]:
        rows = self.conn.execute(
            "SELECT * FROM learning_log WHERE action LIKE 'lesson_%' AND (target = ?"
            " OR target LIKE ? OR target LIKE ?) ORDER BY id",
            (f"#{lesson_id}", f"#{lesson_id},%", f"%, #{lesson_id}%"),
        ).fetchall()
        return [e for e in map(_entry, rows) if lesson_id in _lesson_ids(e)]

    # undo ----------------------------------------------------------------------------------

    async def undo(
        self,
        entry_id: int,
        *,
        agent: str | None = None,
        home: Path,
        skills_root: Path,
        memory: MemoryLookup | None = None,
    ) -> Entry:
        """Undo one entry. ``memory(bank)`` gives a MemoryClient for a bank, or None when the
        memory engine is off. Returns the new ``undo`` entry."""
        entry = self.entry(entry_id)
        if entry is None or (agent is not None and entry.agent != agent):
            raise LearningError(f"there is no log entry {entry_id}")
        if entry.undone_at is not None:
            raise LearningError(f"entry {entry.id} was undone already")
        if entry.undo == UNDO_NO:
            raise LearningError(f"entry {entry.id} cannot be undone")
        if entry.action.startswith("lesson_"):
            self._undo_lessons(entry)
        elif entry.action.startswith("skill_"):
            self._undo_skill(entry, home=home, skills_root=skills_root)
        elif entry.action.startswith("memory_"):
            await self._undo_memory(entry, memory)
        else:
            raise LearningError(f"entry {entry.id} cannot be undone")
        with self.conn:
            self.conn.execute("BEGIN")
            undo_id = self._log(
                entry.agent,
                YOU,
                "undo",
                f"{entry.id}",
                None,
                None,
                session_id=entry.session_id,
                note=f"Undid entry {entry.id} ({entry.action})",
                undo=UNDO_NO,
            )
            self.conn.execute(
                "UPDATE learning_log SET undone_at = ?, undone_by = ? WHERE id = ?",
                (time.time(), undo_id, entry.id),
            )
        found = self.entry(undo_id)
        assert found is not None
        return found

    def _later(self, entry: Entry, what: str) -> LearningError:
        later = self.conn.execute(
            "SELECT id FROM learning_log WHERE id > ? AND undone_at IS NULL AND action != 'undo'"
            " AND target LIKE ? ORDER BY id DESC LIMIT 1",
            (entry.id, f"%{entry.target.split(',')[0]}%"),
        ).fetchone()
        hint = f"undo entry {later[0]} first, or " if later else ""
        return LearningError(f"{what} changed after entry {entry.id}; {hint}edit it by hand")

    def _undo_lessons(self, entry: Entry) -> None:
        after = {item["id"]: item for item in entry.after or []}
        before = {item["id"]: item for item in entry.before or []}
        current = {}
        for lesson_id in after:
            lesson = self.get(lesson_id, entry.agent)
            if lesson is None:
                raise LearningError(f"lesson #{lesson_id} is gone")
            left = after[lesson_id]
            if (lesson.text, lesson.status) != (left["text"], left["status"]):
                raise self._later(entry, f"lesson #{lesson_id}")
            current[lesson_id] = lesson
        with self.conn:
            self.conn.execute("BEGIN")
            for lesson_id, lesson in current.items():
                old = before.get(lesson_id)
                text = old["text"] if old else lesson.text
                status = old["status"] if old else RETIRED
                self._write(lesson, text=text, status=status, locked=True)

    def _undo_skill(self, entry: Entry, *, home: Path, skills_root: Path) -> None:
        after = entry.after or {}
        before = entry.before or {}
        name = str(after.get("name") or before.get("name") or "")
        relative = str(after.get("file") or "SKILL.md")
        folder = (skills_root / name).resolve()
        if not name or not folder.is_relative_to(skills_root.resolve()):
            raise LearningError("the skill is not in this Gary's skills folder")
        path = (folder / relative).resolve()
        if not path.is_relative_to(folder):
            raise LearningError("that file is not in the skill's folder")
        now_text = path.read_text(encoding="utf-8") if path.is_file() else None
        if now_text != after.get("content"):
            raise self._later(entry, f"the skill {name}")
        if entry.action == "skill_created":
            place = home / "learning" / "undone" / f"{name}-{int(time.time())}"
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(folder), str(place))
            return
        old = before.get("content")
        if old is None:
            path.unlink()
        else:
            path.write_text(old, encoding="utf-8")

    async def _undo_memory(self, entry: Entry, memory: MemoryLookup | None) -> None:
        before = entry.before or {}
        after = entry.after or {}
        bank = str(before.get("bank") or after.get("bank") or "")
        client = memory(bank) if memory is not None else None
        if isinstance(client, Awaitable):
            client = await client
        if client is None:
            raise LearningError("the memory engine is off; turn memory on to undo this")
        from gary.memory.client import MemoryEngineError

        olds = {item["id"]: item for item in before.get("items") or []}
        try:
            for item in after.get("items") or []:
                old = olds.get(item["id"])
                if old is None:
                    continue
                if item.get("state") == "invalidated" and old.get("state") != "invalidated":
                    await client.update_memory(item["id"], {"state": "valid"})
                if old.get("text") and old.get("text") != item.get("text"):
                    await client.update_memory(item["id"], {"text": old["text"]})
        except MemoryEngineError as exc:
            raise LearningError(f"the memory engine refused: {exc}") from exc

    # dreams --------------------------------------------------------------------------------

    def start_dream(self, agent: str, *, since: float, until: float, status: str) -> Dream:
        cur = self.conn.execute(
            "INSERT INTO dreams (agent, started_at, status, since, until) VALUES (?, ?, ?, ?, ?)",
            (agent, time.time(), status, since, until),
        )
        found = self.dream(int(cur.lastrowid or 0))
        assert found is not None
        return found

    def update_dream(self, dream_id: int, **fields: Any) -> None:
        if not fields:
            return
        names = ", ".join(f"{key} = ?" for key in fields)
        self.conn.execute(f"UPDATE dreams SET {names} WHERE id = ?", (*fields.values(), dream_id))

    def dream(self, dream_id: int) -> Dream | None:
        row = self.conn.execute("SELECT * FROM dreams WHERE id = ?", (dream_id,)).fetchone()
        return Dream(**dict(row)) if row else None

    def dreams(self, agent: str | None = None, limit: int = 5) -> list[Dream]:
        if agent is None:
            rows = self.conn.execute("SELECT * FROM dreams ORDER BY id DESC LIMIT ?", (limit,))
        else:
            rows = self.conn.execute(
                "SELECT * FROM dreams WHERE agent = ? ORDER BY id DESC LIMIT ?", (agent, limit)
            )
        return [Dream(**dict(r)) for r in rows]

    def window_start(self, agent: str, now: float) -> float:
        """Where the next dream starts reading: the end of the last dream that finished."""
        row = self.conn.execute(
            "SELECT MAX(until) FROM dreams WHERE agent = ? AND status IN ('done', 'partial',"
            " 'skipped')",
            (agent,),
        ).fetchone()
        first = now - FIRST_DREAM_DAYS * 86400
        return max(float(row[0]), first) if row and row[0] else first

    def fail_stale_dreams(self, agent: str | None = None) -> int:
        """Dreams left running by a process that stopped: they failed."""
        where = "status = 'running'" + (" AND agent = ?" if agent else "")
        cur = self.conn.execute(
            f"UPDATE dreams SET status = 'failed', finished_at = ?,"
            f" error = 'Gary stopped while this dream ran.' WHERE {where}",
            (time.time(), *([agent] if agent else [])),
        )
        return cur.rowcount


def _lesson_ids(entry: Entry) -> set[int]:
    ids = set()
    for side in (entry.before, entry.after):
        if isinstance(side, list):
            ids |= {int(item["id"]) for item in side if isinstance(item, dict) and "id" in item}
    return ids
