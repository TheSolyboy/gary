"""``gary lessons`` and ``gary dream``: what Gary learned, and the learning log, in the terminal.

``gary lessons``                      active lessons (``*`` = in the prompt of new sessions)
``gary lessons all``                  with the retired ones
``gary lessons log [-n N]``           the learning log, newest first
``gary lessons show ID``              one lesson, its evidence and its log entries
``gary lessons edit ID TEXT``         your own text (the lesson is then yours: dreaming leaves it)
``gary lessons retire ID`` / ``restore ID``
``gary lessons undo ENTRY``           undo one log entry where that can be done
``gary dream``                        dream now (every agent, or ``--agent X``)

They work on the database directly, like ``gary sessions`` and ``gary jobs``.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime
from typing import TYPE_CHECKING, Any

from gary.config import Config, load_config
from gary.learning.store import ACTIVE, RETIRED, YOU, Entry, LearningError, LearningStore
from gary.store import Store
from gary.strings import t

if TYPE_CHECKING:
    from gary.memory.client import MemoryClient


def _when(timestamp: float | None) -> str:
    if not timestamp:
        return ""
    return datetime.fromtimestamp(timestamp).strftime("%d.%m %H:%M")


def describe(entry: Entry) -> str:
    """One line for a log entry, as a person would say it."""
    target = entry.target
    return {
        "lesson_added": f"Added lesson {target}",
        "lesson_changed": f"Changed lesson {target}",
        "lesson_merged": f"Merged lessons {target}",
        "lesson_retired": f"Retired lesson {target}",
        "lesson_restored": f"Brought back lesson {target}",
        "skill_created": f"Created the skill {target}",
        "skill_patched": f"Patched the skill {target}",
        "skill_file": f"Wrote {target}",
        "memory_changed": f"Changed memory {target}",
        "memory_merged": f"Merged memories {target}",
        "memory_deleted": f"Deleted memory {target}",
        "undo": f"Undid entry {target}",
    }.get(entry.action, f"{entry.action} {target}")


def _short(text: Any, limit: int = 90) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 3] + "..."


def _sides(entry: Entry) -> tuple[str, str] | None:
    if entry.action.startswith("lesson_"):
        before = "; ".join(f"{i['text']} ({i['status']})" for i in entry.before or [])
        after = "; ".join(f"{i['text']} ({i['status']})" for i in entry.after or [])
        return _short(before or "(none)"), _short(after)
    if entry.action.startswith("memory_"):
        before = "; ".join(str(i.get("text")) for i in (entry.before or {}).get("items", []))
        after = "; ".join(
            f"{i.get('text')} ({i.get('state')})" for i in (entry.after or {}).get("items", [])
        )
        return _short(before), _short(after)
    return None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gary lessons")
    parser.add_argument("-a", "--agent", default=None)
    sub = parser.add_subparsers(dest="action")
    sub.add_parser("list")
    sub.add_parser("all")
    log = sub.add_parser("log")
    log.add_argument("-n", "--limit", type=int, default=20)
    sub.add_parser("show").add_argument("id")
    edit = sub.add_parser("edit")
    edit.add_argument("id")
    edit.add_argument("text", nargs="+")
    for action in ("retire", "restore"):
        sub.add_parser(action).add_argument("id")
    sub.add_parser("undo").add_argument("entry", type=int)
    return parser


def _session_title(store: Store, session_id: str | None) -> str:
    session = store.get_session(session_id) if session_id else None
    return f' "{_short(session.title, 50)}"' if session and session.title else ""


def lessons_command(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    config = load_config()
    agent = config.agent(args.agent).id
    store = Store(config.db_path)
    learning = LearningStore(store.conn)
    try:
        if args.action in (None, "list", "all"):
            _list(config, store, learning, agent, retired=args.action == "all")
            return 0
        if args.action == "log":
            _log(store, learning, agent, args.limit)
            return 0
        if args.action == "show":
            return _show(store, learning, agent, args.id)
        try:
            if args.action == "edit":
                lesson = learning.change(agent, args.id, " ".join(args.text), source=YOU)
                print(t("lessons.edited", id=lesson.id, text=lesson.text))
            elif args.action == "retire":
                lesson = learning.set_status(agent, args.id, RETIRED, source=YOU)
                print(t("lessons.retired", id=lesson.id))
            elif args.action == "restore":
                lesson = learning.set_status(agent, args.id, ACTIVE, source=YOU)
                print(t("lessons.restored", id=lesson.id))
            elif args.action == "undo":
                asyncio.run(_undo(config, learning, agent, args.entry))
                print(t("lessons.undid", id=args.entry))
        except LearningError as exc:
            print(t("lessons.error", error=exc), file=sys.stderr)
            return 1
        return 0
    finally:
        store.close()


async def _undo(config: Config, learning: LearningStore, agent: str, entry_id: int) -> None:
    clients: list[MemoryClient] = []

    def memory(bank: str) -> MemoryClient | None:
        if not config.memory.enabled:
            return None
        from gary.memory.client import MemoryClient
        from gary.memory.service import MemoryService

        service = MemoryService(config)
        if not service.installed:
            return None
        client = MemoryClient(service.base_url, bank)
        clients.append(client)
        return client

    try:
        await learning.undo(
            entry_id,
            agent=agent,
            home=config.home,
            skills_root=config.home / "skills",
            memory=memory,
        )
    finally:
        for client in clients:
            await client.aclose()


def _list(
    config: Config, store: Store, learning: LearningStore, agent: str, *, retired: bool
) -> None:
    lessons = learning.lessons(agent, retired=retired)
    settings = config.learning
    chosen = {
        lesson.id
        for lesson in learning.for_prompt(
            agent, max_rules=settings.max_rules, max_chars=settings.max_chars
        )
    }
    active = [lesson for lesson in lessons if lesson.status != RETIRED]
    name = config.agent(agent).name
    print(t("lessons.header", agent=name, active=len(active), shown=len(chosen)))
    if not lessons:
        print(t("lessons.none"))
    for lesson in lessons:
        print(
            t(
                "lessons.row",
                mark="*" if lesson.id in chosen else " ",
                id=lesson.id,
                status=lesson.status,
                # a lesson the person edited, retired or brought back is theirs: dreaming
                # leaves it alone
                source="yours" if lesson.locked else lesson.source,
                used=lesson.times_used,
                shown=lesson.times_shown,
                text=lesson.text,
            )
        )
        if lesson.session_id:
            title = _session_title(store, lesson.session_id)
            print(t("lessons.from", session=lesson.session_id, title=title))
    if lessons:
        print(t("lessons.legend"))
    dreams = learning.dreams(agent, 3)
    if dreams:
        print(t("lessons.dreams"))
        for dream in dreams:
            print(
                t(
                    "lessons.dream_row",
                    when=_when(dream.started_at),
                    status=dream.status,
                    sessions=dream.sessions,
                    requests=dream.requests,
                    tokens=dream.tokens // 1000,
                )
            )


def _print_entry(store: Store, entry: Entry) -> None:
    print(
        t(
            "lessons.log_row",
            id=entry.id,
            when=_when(entry.at),
            source=entry.source,
            what=describe(entry),
            undone=t("lessons.undone") if entry.undone_at else "",
        )
    )
    sides = _sides(entry)
    if sides:
        print(t("lessons.log_change", before=sides[0], after=sides[1]))
    if entry.note and entry.action != "undo":
        print(t("lessons.log_note", note=_short(entry.note, 110)))
    if entry.session_id and entry.action != "undo":
        title = _session_title(store, entry.session_id)
        print(t("lessons.log_session", session=entry.session_id, title=title))
    if entry.undo == "partial" and not entry.undone_at:
        print(t("lessons.undo_partial", note=entry.json().get("undo_note", "")))


def _log(store: Store, learning: LearningStore, agent: str, limit: int) -> None:
    entries = learning.entries(agent, limit=limit)
    if not entries:
        print(t("lessons.log_none"))
    for entry in entries:
        _print_entry(store, entry)


def _show(store: Store, learning: LearningStore, agent: str, ref: str) -> int:
    try:
        lesson = learning._need(ref, agent)
    except LearningError as exc:
        print(t("lessons.error", error=exc), file=sys.stderr)
        return 1
    print(
        t(
            "lessons.row",
            mark=" ",
            id=lesson.id,
            status=lesson.status,
            source="yours" if lesson.locked else lesson.source,
            used=lesson.times_used,
            shown=lesson.times_shown,
            text=lesson.text,
        )
    )
    for evidence in [
        {"session_id": lesson.session_id, "message_id": lesson.message_id},
        *lesson.evidence,
    ]:
        if evidence.get("session_id"):
            title = _session_title(store, evidence["session_id"])
            print(t("lessons.from", session=evidence["session_id"], title=title))
    for entry in learning.entries_for_lesson(lesson.id):
        _print_entry(store, entry)
    return 0


def dream_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="gary dream")
    parser.add_argument("-a", "--agent", default=None)
    args = parser.parse_args(argv)
    from gary.learning.dream import BUSY, dream, dream_all
    from gary.runtime import Runtime

    config = load_config()
    runtime = Runtime(config, can_ask=False)

    async def go() -> list[Any]:
        await runtime.start()
        try:
            if args.agent:
                return [await dream(runtime, config.agent(args.agent).id)]
            return await dream_all(runtime)
        finally:
            await runtime.aclose()

    try:
        outcomes = asyncio.run(go())
    finally:
        runtime.close()
    changed = False
    for outcome in outcomes:
        name = config.agent(outcome.agent).name
        if outcome.status == BUSY:
            print(t("dream.busy", agent=name))
            continue
        print(t("dream.result", agent=name, status=outcome.status, message=outcome.message))
        changed = changed or outcome.status not in ("skipped",)
    if changed:
        print(t("dream.see_log"))
    return 1 if any(o.status == "failed" for o in outcomes) else 0
