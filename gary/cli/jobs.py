"""``gary jobs``: scheduled jobs (agent, script, gate and watch) and their runs.

``gary jobs``                                  list the jobs
``gary jobs add NAME --schedule S --prompt P``  add one (cron, @daily, "every 10m"; or --once-at)
    [--kind agent|script|gate|watch] [--script FILE] [--trusted] [--agent ID] [--model M]
    [--cwd DIR] [--timeout SECONDS] [--env-file FILE] [--timezone ZONE] [--skill NAME]...
    [--effort E] [--silent | --main | --to NAME | --session ID] [--only-if TEXT]
    [--push/--no-push] [--continue] [--paused]
``gary jobs remove ID [--chats]``              delete it, and with --chats its chats
``gary jobs enable|disable ID``
``gary jobs chats``                            chats of deleted jobs that are in no list
``gary jobs run ID``                           run it now, in the foreground
``gary jobs runs [ID]``                        the latest runs
``gary jobs show RUN``                         what a run delivered
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

from gary.config import load_config
from gary.jobs.runner import (
    ERROR,
    RUNNING,
    JobContext,
    JobError,
    JobRun,
    JobStore,
    delete_answers,
    run_job,
)
from gary.store import Store
from gary.strings import t


def _when(timestamp: float | None) -> str:
    if timestamp is None:
        return t("jobs.never")
    return datetime.fromtimestamp(timestamp).strftime("%d.%m %H:%M")


def _print_runs(runs: list[JobRun]) -> None:
    for run in runs:
        seconds = "" if run.finished_at is None else f"{run.finished_at - run.started_at:.0f}"
        print(
            t(
                "jobs.run_row",
                run=run.id,
                job=run.job_id,
                when=_when(run.started_at),
                status=t(f"jobs.status_{run.status}"),
                seconds=seconds,
                session=run.session_id or "",
            )
            + (f"  ({run.note})" if run.note else "")
            + ("  → delivered" if run.delivered else "")
        )


def _once_at(text: str) -> float:
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "+00:00")).timestamp()
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"'{text}' is not an ISO date-time") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gary jobs")
    sub = parser.add_subparsers(dest="action")
    sub.add_parser("list")
    add = sub.add_parser("add")
    add.add_argument("name")
    when = add.add_mutually_exclusive_group(required=True)
    when.add_argument("--schedule", help='cron line, @daily, or "every 10m"')
    when.add_argument("--once-at", type=_once_at, help="one run at this ISO date-time")
    add.add_argument("--prompt", default="")
    add.add_argument("--kind", choices=("agent", "script", "gate", "watch"), default="agent")
    add.add_argument("--script", default="", help="a file in $GARY_HOME/scripts")
    add.add_argument("--trusted", action="store_true", help="run the script outside the sandbox")
    add.add_argument("--agent")
    add.add_argument("--model")
    add.add_argument("--cwd")
    add.add_argument("--timeout", type=int)
    add.add_argument("--env-file", default="")
    add.add_argument("--timezone", default="")
    add.add_argument("--skill", action="append", default=[], dest="skills")
    add.add_argument("--effort")
    where = add.add_mutually_exclusive_group()
    where.add_argument("--silent", action="store_true", help="keep answers on the job only")
    where.add_argument(
        "--main", action="store_true", help="give answers to the orchestrator used last"
    )
    where.add_argument("--to", metavar="NAME", help="give answers to the orchestrator NAME")
    where.add_argument("--session", metavar="ID", help="give answers to this session")
    add.add_argument("--only-if", default="", help="tell only when this is true")
    add.add_argument("--push", action=argparse.BooleanOptionalAction, default=True)
    add.add_argument("--continue", action="store_true", dest="continue_session")
    add.add_argument("--paused", action="store_true")
    remove = sub.add_parser("remove")
    remove.add_argument("id")
    remove.add_argument("--chats", action="store_true", help="delete the chats of its runs too")
    for action in ("enable", "disable", "run"):
        sub.add_parser(action).add_argument("id")
    chats = sub.add_parser("chats")
    chats.add_argument("-n", "--limit", type=int, default=50)
    runs = sub.add_parser("runs")
    runs.add_argument("id", nargs="?")
    runs.add_argument("-n", "--limit", type=int, default=20)
    sub.add_parser("show").add_argument("run", type=int)
    return parser


def _remove(store: Store, jobs: JobStore, job_id: str, *, chats: bool) -> int:
    from gary.cli.main import remove_session

    job = jobs.get(job_id)
    if job is None:
        print(t("jobs.not_found", id=job_id), file=sys.stderr)
        return 1
    count = store.job_chat_counts().get(job.id, 0)
    if chats:
        last = jobs.last_runs().get(job.id)
        if last is not None and last.status == RUNNING:
            print(t("jobs.chats_running"), file=sys.stderr)
            return 1
        for chat in store.job_chats(job.id):
            session = store.get_session(chat)
            if session is not None and remove_session(store, session, quiet=True) != 0:
                return 1  # it said why; the job stays, so this can be done again
        delete_answers(load_config().home, job.id)
    jobs.remove(job.id)
    print(t("jobs.removed", id=job.id))
    if count:
        print(t("jobs.chats_removed" if chats else "jobs.chats_kept_cli", count=count))
    return 0


def jobs_command(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    config = load_config()
    if args.action == "run":
        return _run_now(args.id)

    store = Store(config.db_path)
    jobs = JobStore(store, config.timezone)
    try:
        if args.action == "add":
            if args.agent and args.agent != "gary" and args.agent not in config.agents:
                print(t("jobs.no_agent", agent=args.agent), file=sys.stderr)
                return 2
            try:
                job = jobs.add(
                    name=args.name,
                    schedule=args.schedule or "",
                    once_at=args.once_at,
                    prompt=args.prompt,
                    # a job made from inside a command Gary ran is the agent's, never the
                    # owner's: its prompt gives no permission (docs/design/security.md)
                    created_by="agent" if os.environ.get("GARY_AGENT_CALL") else "owner",
                    model=args.model,
                    cwd=str(Path(args.cwd).resolve()) if args.cwd else str(Path.cwd()),
                    kind=args.kind,
                    script=args.script,
                    trusted=args.trusted,
                    agent=None if args.agent in (None, "gary") else args.agent,
                    timeout=args.timeout,
                    env_file=args.env_file,
                    timezone=args.timezone,
                    skills=args.skills,
                    effort=args.effort,
                    deliver="silent"
                    if args.silent
                    else "main"
                    if args.main or args.to
                    else "session"
                    if args.session
                    else "inbox",
                    deliver_to=args.to or args.session,
                    only_if=args.only_if,
                    push=args.push,
                    continue_session=args.continue_session,
                    enabled=not args.paused,
                )
            except JobError as exc:
                print(t("jobs.bad_job", error=exc), file=sys.stderr)
                return 2
            print(t("jobs.added", id=job.id, next=_when(job.next_run_at)))
            print(t("jobs.needs_serve"))
            return 0
        if args.action == "chats":
            left, total = store.left_job_chats(args.limit)
            for chat in left:
                print(f"{chat.id}  {_when(chat.updated_at)}  {chat.title or chat.job_id}")
            if total > len(left):
                print(t("jobs.chats_more", count=total - len(left), total=total))
            elif not left:
                print(t("jobs.no_chats"))
            return 0
        if args.action == "remove":
            return _remove(store, jobs, args.id, chats=args.chats)
        if args.action in ("enable", "disable"):
            try:
                found = jobs.set_enabled(args.id, args.action == "enable")
                job = jobs.get(args.id)
                message = (
                    t("jobs.enabled", id=args.id, next=_when(job.next_run_at if job else None))
                    if args.action == "enable"
                    else t("jobs.disabled", id=args.id)
                )
            except JobError as exc:
                print(t("jobs.bad_job", error=exc), file=sys.stderr)
                return 2
            if not found:
                print(t("jobs.not_found", id=args.id), file=sys.stderr)
                return 1
            print(message)
            return 0
        if args.action == "runs":
            runs = jobs.runs(args.id, args.limit)
            if not runs:
                print(t("jobs.no_runs"))
                return 0
            _print_runs(runs)
            return 0
        if args.action == "show":
            run = jobs.get_run(args.run)
            if run is None:
                print(t("jobs.run_not_found", run=args.run), file=sys.stderr)
                return 1
            _print_runs([run])
            if run.error:
                print(t("jobs.error", error=run.error))
            if run.output:
                print(f"\n{run.output}")
            return 0

        listed = jobs.every()
        if not listed:
            print(t("jobs.none"))
            return 0
        for job in listed:
            print(
                t(
                    "jobs.row",
                    id=job.id,
                    kind=job.kind,
                    schedule="once" if job.once else job.schedule,
                    state=t("jobs.on") if job.enabled else t("jobs.off"),
                    next=_when(job.next_run_at),
                    agent=job.agent or "gary",
                    name=job.name,
                )
                + ("" if job.deliver == "inbox" else f"  → {job.deliver_name or 'kept on the job'}")
                + (" (deleted)" if job.deliver_gone else "")
            )
        return 0
    finally:
        store.close()


def _run_now(job_id: str) -> int:
    from gary.runtime import Runtime

    config = load_config()
    runtime = Runtime(config, can_ask=False)
    jobs = JobStore(runtime.store, runtime.config.timezone)
    try:
        job = jobs.get(job_id)
        if job is None:
            print(t("jobs.not_found", id=job_id), file=sys.stderr)
            return 1
        print(t("jobs.running", id=job.id), file=sys.stderr)

        async def go() -> JobRun:
            await runtime.start()
            try:
                return await run_job(
                    runtime.unattended_for,
                    jobs,
                    job,
                    default_model=config.model,
                    ctx=JobContext.for_runtime(runtime),
                )
            finally:
                await runtime.aclose()

        run = asyncio.run(go())
        if run.error:
            print(t("jobs.error", error=run.error), file=sys.stderr)
        if run.note:
            print(t("jobs.nothing_delivered", note=run.note), file=sys.stderr)
        if run.output:
            print(run.output)
        return 1 if run.status == ERROR else 0
    finally:
        runtime.close()
