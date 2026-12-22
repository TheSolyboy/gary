"""The ``jobs`` tool: Gary looks at his scheduled jobs, says where one delivers, and makes one.

A job delivers to an orchestrator (docs/design/orchestrator.md), to its own chat in the Inbox, or
nowhere (kept on the job). In an orchestrator ``main`` is that one, and the default; in any chat
one is named by its name. A job made here is a prompt, on a schedule or once (a reminder), and it
is the agent's: its prompt never counts as the owner's words (docs/design/security.md). ``gary jobs
add`` can't do it for Gary, since a command he runs can't open the database. Changing and deleting
jobs stays in the apps and ``gary jobs``. The tool is there while the orchestrators are on, for Gary
himself in a chat: a job's run and other agents can't use it.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from gary.tools.base import Tool, ToolContext, ToolResult

JOBS_TOOL = "jobs"
ACTIONS = ("list", "deliver", "add")
PLACES = {
    "inbox": "its chat in the Inbox",
    "silent": "nowhere (kept on the job; a failure goes to the Inbox)",
}


MAIN = "main"


def _place(to: Any, ctx: ToolContext) -> tuple[str, str | None] | ToolResult:
    """(deliver, the orchestrator's id) of ``to``: main, inbox, silent or an orchestrator's
    name; not given, this orchestrator, or the Inbox in any other chat."""
    here = ctx.store.is_orchestrator(ctx.session_id)
    to = " ".join(str(to or (MAIN if here else "inbox")).split())
    if to in PLACES:
        return to, None
    if to == MAIN and here:
        return MAIN, ctx.session_id
    found = ctx.store.orchestrator_named(to)
    if found is not None and not found.archived:
        return MAIN, found.id
    names = [row.name for row in ctx.store.orchestrators()]
    known = ", ".join([*([MAIN] if here else []), *PLACES, *names])
    return ToolResult(f"to must be one of {known}", is_error=True)


def _told(job: Any, ctx: ToolContext) -> str:
    """Where a job delivers, in words."""
    if job.deliver != MAIN:
        return PLACES[job.deliver]
    here = "this orchestrator" if job.deliver_to == ctx.session_id else "the orchestrator"
    return f"{here} ({job.deliver_name})"


def _when(timestamp: float | None, zone: str = "") -> str:
    if not timestamp:
        return "never"
    clock = ZoneInfo(zone) if zone else None
    return datetime.fromtimestamp(timestamp, clock).strftime("%Y-%m-%d %H:%M")


def _at(value: str, zone: str) -> float:
    """An ISO date-time as a timestamp; without an offset it is the owner's clock."""
    when = datetime.fromisoformat(value.strip())
    if when.tzinfo is None and zone:
        when = when.replace(tzinfo=ZoneInfo(zone))
    return when.timestamp()


def _add(args: dict[str, Any], ctx: ToolContext, jobs: Any) -> ToolResult:
    from gary.jobs.runner import JobError

    name, prompt = str(args.get("name") or "").strip(), str(args.get("prompt") or "").strip()
    schedule, at = str(args.get("schedule") or "").strip(), str(args.get("at") or "").strip()
    if not name or not prompt or bool(schedule) == bool(at):
        return ToolResult(
            "add needs a name, a prompt, and either a schedule or at, not both.", is_error=True
        )
    place = _place(args.get("to"), ctx)
    if isinstance(place, ToolResult):
        return place
    once_at = None
    if at:
        try:
            once_at = _at(at, jobs.default_zone)
        except ValueError:
            return ToolResult(
                f"at: '{at}' is not a date and time like 2027-01-31 09:00", is_error=True
            )
        if once_at <= time.time():
            return ToolResult(
                f"at: {at} has passed; it is {_when(time.time(), jobs.default_zone)} now",
                is_error=True,
            )
    try:
        job = jobs.add(
            name=name,
            prompt=prompt,
            schedule=schedule,
            once_at=once_at,
            deliver=place[0],
            deliver_to=place[1],
            cwd=str(ctx.cwd),
            created_by="agent",
        )
    except JobError as exc:
        return ToolResult(str(exc), is_error=True)
    return ToolResult(
        f'Made the job "{job.name}" ({job.id}). It runs '
        f"{'once, ' if job.once else ''}next {_when(job.next_run_at, jobs.default_zone)}, and "
        f"delivers to {_told(job, ctx)}. Tell the user."
    )


async def _run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from gary.jobs.runner import JobStore

    if ctx.store is None or not ctx.interactive:
        return ToolResult("The jobs tool works only in a chat, not in a job's run.", is_error=True)
    # his clock for the schedules, as the daemon's scheduler has it
    zone = ctx.agent.config.timezone if ctx.agent is not None else ""
    jobs = JobStore(ctx.store, zone)
    action = args.get("action")
    if action == "list":
        last = jobs.last_runs()
        lines = []
        for job in jobs.every():
            run = last.get(job.id)
            where = _told(job, ctx) if job.deliver == MAIN else job.deliver
            lines.append(
                f"- {job.id}: {job.name} · {job.kind} · "
                f"{'once' if job.once else job.schedule} · {'on' if job.enabled else 'off'} · "
                f"next {_when(job.next_run_at, zone)} · delivers to {where} · last run "
                f"{_when(job.last_run_at, zone)}"
                + (f" ({run.status}{', ' + run.note if run.note else ''})" if run else "")
            )
        return ToolResult("\n".join(lines) or "There are no jobs.")
    if action == "add":
        return _add(args, ctx, jobs)
    if action != "deliver":
        return ToolResult(f"action must be one of {', '.join(ACTIONS)}", is_error=True)
    if not args.get("to"):
        return ToolResult("deliver needs to: where the job's results go.", is_error=True)
    place = _place(args.get("to"), ctx)
    if isinstance(place, ToolResult):
        return place
    job = jobs.get(str(args.get("job") or ""))
    if job is None:
        known = ", ".join(j.id for j in jobs.every()) or "none"
        return ToolResult(f"There is no job with that id. Jobs: {known}", is_error=True)
    changed = jobs.update(job.id, deliver=place[0], deliver_to=place[1])
    return ToolResult(
        f'"{job.name}" now delivers to {_told(changed, ctx)} (before: {_told(job, ctx)}). '
        "Tell the user."
    )


def _summary(args: dict[str, Any]) -> str:
    if args.get("action") == "deliver":
        return f"{args.get('job') or '?'} → {args.get('to') or '?'}"
    if args.get("action") == "add":
        return f"new: {args.get('name') or '?'} ({args.get('at') or args.get('schedule') or '?'})"
    return str(args.get("action") or "")


JOBS = Tool(
    name=JOBS_TOOL,
    description=(
        "Your scheduled jobs. list: all, with schedule, delivery and last run. deliver: where one "
        "job's results go: main (this orchestrator), an orchestrator's name, inbox or silent, when "
        "the user says or implies it. add: a new job (a prompt run in a chat of its own, nobody "
        "there), on a schedule or once with at, which is how to remind the user; only when asked. "
        "Tell the user what you changed."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "job": {"type": "string", "description": "deliver: the job's id, from list."},
            "to": {
                "type": "string",
                "description": "deliver, add: main, inbox, silent or an orchestrator's name. "
                "add: main in an orchestrator, else inbox.",
            },
            "name": {"type": "string", "description": "add: a short name."},
            "prompt": {
                "type": "string",
                "description": "add: what to do in each run, complete in itself.",
            },
            "schedule": {
                "type": "string",
                "description": "add: five cron fields, or @hourly, @daily, @weekly, @monthly.",
            },
            "at": {
                "type": "string",
                "description": "add: run once then, like 2027-01-31 09:00 (the user's clock).",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
    run=_run,
    summarize=_summary,
    read_only=lambda args: args.get("action") == "list",
)
