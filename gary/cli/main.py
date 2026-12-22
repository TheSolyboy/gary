"""The ``gary`` command.

``gary``                       interactive chat in a new session
``gary -c`` / ``gary -r ID``   continue the latest session, or a named one
``gary -p "..."``              one turn, answer on stdout, then exit (also reads piped stdin)
``gary -p "..." --format stream-json``   the same turn as JSON events, one per line (programs)
``gary sessions [search Q | show ID | rm ID | pin ID | unpin ID]``
``gary usage``

Only the chat path loads the agent, tools and providers; the other commands touch SQLite alone
so they stay instant.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Container
from datetime import datetime

from gary import __version__
from gary.config import EFFORTS, ConfigError, gary_home, load_config
from gary.store import Session, Store, UsageTotals, week_start
from gary.strings import t


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def number(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def usage_line(totals: UsageTotals) -> str:
    return t(
        "usage.line",
        input=number(totals.input_tokens),
        output=number(totals.output_tokens),
        cache_read=number(totals.cache_read_tokens),
        cache_write=number(totals.cache_write_tokens),
        requests=number(totals.requests),
    )


def print_week_usage(store: Store) -> None:
    start = week_start()
    print(t("usage.week", start=start.strftime("%d.%m"), line=usage_line(store.usage_this_week())))


def sessions_text(
    sessions: list[Session], made: Container[str] = frozenset(), name: str = "Gary"
) -> str:
    """The chats, then the Inbox: job chats a run delivered into, the unread ones marked.
    ``made``: those the orchestrator made, marked with the name it goes by."""
    lines = [
        t(
            "sessions.header",
            id=t("sessions.col_id"),
            when=t("sessions.col_when"),
            title=t("sessions.col_title"),
        )
    ]
    chats = [s for s in sessions if s.kind != "job"]
    inbox = [s for s in sessions if s.kind == "job"]
    for session in chats:
        when = datetime.fromtimestamp(session.updated_at).strftime("%d.%m %H:%M")
        title = _title(session, made, name)
        lines.append(t("sessions.header", id=session.id, when=when, title=title))
    if inbox:
        unread = sum(1 for s in inbox if s.unread)
        lines += ["", t("sessions.jobs_group", unread=unread) if unread else t("sessions.jobs")]
        for session in inbox:
            when = datetime.fromtimestamp(session.delivered_at or session.updated_at)
            title = ("● " if session.unread else "  ") + (session.title or t("sessions.untitled"))
            lines.append(
                t("sessions.header", id=session.id, when=when.strftime("%d.%m %H:%M"), title=title)
            )
    return "\n".join(lines)


def _title(session: Session, made: Container[str], name: str) -> str:
    title = session.title or t("sessions.untitled")
    return t("sessions.made", title=title, name=name) if session.id in made else title


def print_sessions(sessions: list[Session], made: Container[str], name: str) -> None:
    print(sessions_text(sessions, made, name))


def sessions_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="gary sessions")
    sub = parser.add_subparsers(dest="action")
    listing = sub.add_parser("list")
    listing.add_argument("-n", "--limit", type=int, default=20)
    search = sub.add_parser("search")
    search.add_argument("query", nargs="+")
    show = sub.add_parser("show")
    show.add_argument("id")
    for name in ("rm", "pin", "unpin"):
        sub.add_parser(name).add_argument("id")
    args = parser.parse_args(argv)

    config = load_config()
    store = Store(config.db_path)
    store.hide_orchestrator = not config.orchestrator.enabled
    name = config.agent(None).name  # what the orchestrator goes by
    try:
        if args.action == "search":
            query = " ".join(args.query)
            hits = store.search(query)
            if not hits:
                print(t("sessions.no_hits", query=query))
                return 0
            made = store.made_by(h.session.id for h in hits)
            for hit in hits:
                title = _title(hit.session, made, name)
                print(f"{hit.session.id}  {title}\n    {hit.snippet}")
            return 0
        if args.action in ("show", "rm", "pin", "unpin"):
            session = store.resolve_session(args.id)
            if session is None:
                print(t("cli.session_not_found", ref=args.id), file=sys.stderr)
                return 1
            if args.action == "show":
                print_transcript(store, session, name)
                if session.kind == "job":
                    store.mark_seen(session.id)
            elif args.action == "rm":
                return remove_session(store, session)
            else:
                store.set_pinned(session.id, args.action == "pin")
                print(t(f"sessions.{args.action}ned", id=session.id))
            return 0
        sessions = store.list_sessions(getattr(args, "limit", 20))
        if not sessions:
            print(t("sessions.none"))
            return 0
        print_sessions(sessions, store.made_by(s.id for s in sessions), name)
        return 0
    finally:
        store.close()


def remove_session(store: Store, session: Session) -> int:
    """``gary sessions rm``: through the daemon when one runs (it knows whether a turn is
    running), else straight in the database."""
    from gary.attachments import Uploads
    from gary.cli.backend import RemoteBackend, find_daemon
    from gary.config import load_config as load

    config = load()
    found = find_daemon(config)
    if found is not None:

        async def through_daemon() -> list[str]:
            remote = RemoteBackend(config, *found)
            try:
                return await remote.delete_session(session.id)
            finally:
                await remote.aclose()

        try:
            deleted = asyncio.run(through_daemon())
        except ConfigError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    else:
        deleted = store.delete_session(session.id)
        for sid in deleted:
            Uploads(config.home).remove_session(sid)
    print(t("sessions.removed", id=session.id, count=len(deleted)))
    return 0


def print_transcript(store: Store, session: Session, name: str = "Gary") -> None:
    print(f"{session.id}  {session.title or t('sessions.untitled')}  ({session.model})")
    for message in store.messages(session.id):
        role = t(f"sessions.role_{message['role']}")
        if message.get("meta", {}).get("from") == "orchestrator":  # its words, not the owner's
            role = t("sessions.role_orchestrator", name=name)
        label = message.get("meta", {}).get("label")
        if label:  # a next step the owner tapped: what they chose, not the prompt behind it
            print(f"\n{role}> {label}")
            continue
        for block in message["content"]:
            kind = block.get("type")
            if kind == "text" and block.get("text", "").strip():
                print(f"\n{role}> {block['text'].strip()}")
            elif kind == "tool_use":
                print(f"  {block['name']}  {_compact(block.get('input', {}))}")


def _compact(value: object, limit: int = 120) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def usage_command(argv: list[str]) -> int:
    argparse.ArgumentParser(prog="gary usage").parse_args(argv)
    store = Store(load_config().db_path)
    try:
        since = week_start().timestamp()
        print_week_usage(store)
        by_model = store.usage_by_model_since(since)
        if by_model:
            print(t("usage.by_model"))
            for model, totals in by_model:
                print(f"  {model}: {usage_line(totals)}")
        median, count = store.latency_since(since)
        if median is None:
            print(t("usage.no_latency"))
        else:
            print(t("usage.latency", ms=number(median), count=number(count)))
        recall = store.recall_latency_since(since)
        if recall["median_ms"] is not None or recall["too_late"]:
            print(
                t(
                    "usage.recall",
                    ms=number(recall["median_ms"] or 0),
                    count=number(recall["answered"] or 0),
                    late=number(recall["too_late"] or 0),
                )
            )
        return 0
    finally:
        store.close()


def chat_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gary",
        description=t("args.description"),
        epilog=t("args.epilog"),
    )
    from gary.cli.update import version_note

    parser.add_argument(
        "--version", action="version", version=f"gary {__version__}{version_note()}"
    )
    parser.add_argument("-m", "--model", help=t("args.model"))
    parser.add_argument("-r", "--resume", metavar="ID", help=t("args.resume"))
    parser.add_argument(
        "-c", "--continue", dest="continue_latest", action="store_true", help=t("args.continue")
    )
    parser.add_argument("-p", "--print", dest="prompt", help=t("args.print"))
    parser.add_argument("-a", "--agent", metavar="NAME", help=t("args.agent"))
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "stream-json"),
        default="text",
        help=t("args.format"),
    )
    parser.add_argument("--effort", choices=EFFORTS, help=t("args.effort"))
    parser.add_argument(
        "--skill", dest="skills", action="append", metavar="NAME", default=[], help=t("args.skill")
    )
    parser.add_argument(
        "--attach",
        dest="attach",
        action="append",
        metavar="FILE",
        default=[],
        help=t("args.attach"),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv and argv[0] == "sessions":
            return sessions_command(argv[1:])
        if argv and argv[0] == "usage":
            return usage_command(argv[1:])
        if argv and argv[0] == "jobs":
            from gary.cli.jobs import jobs_command

            return jobs_command(argv[1:])
        if argv and argv[0] == "agents":
            from gary.cli.agents import agents_command

            return agents_command(argv[1:])
        if argv and argv[0] == "lessons":
            from gary.cli.lessons import lessons_command

            return lessons_command(argv[1:])
        if argv and argv[0] == "dream":
            from gary.cli.lessons import dream_command

            return dream_command(argv[1:])
        if argv and argv[0] == "memory":
            from gary.cli.memory import memory_command

            return memory_command(argv[1:])
        if argv and argv[0] == "vault":
            from gary.cli.vault import vault_command

            return vault_command(argv[1:])
        if argv and argv[0] == "artifacts":
            from gary.cli.artifacts import artifacts_command

            return artifacts_command(argv[1:])
        if argv and argv[0] == "trust":
            from gary.cli.trust import trust_command

            return trust_command(argv[1:])
        if argv and argv[0] == "update":
            from gary.cli.update import update_command

            return update_command(argv[1:])
        if argv and argv[0] == "setup":
            from gary.cli.setup import setup_command

            return setup_command(argv[1:])
        if argv and argv[0] == "login":
            from gary.cli.setup import login_command

            return login_command(argv[1:])
        if argv and argv[0] == "logout":
            from gary.cli.setup import logout_command

            return logout_command(argv[1:])
        if not argv and sys.stdin.isatty() and sys.stdout.isatty():
            from gary.cli.setup import needs_setup, setup_command

            if needs_setup(gary_home()):
                print(t("setup.first_run"))
                return setup_command([])
        if argv and argv[0] == "serve":
            from gary.cli.serve import serve_command

            return serve_command(argv[1:])
        args = chat_parser().parse_args(argv)
        from gary.cli.chat import run_chat

        return run_chat(args)
    except ConfigError as exc:
        print(t("error.config", error=exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
