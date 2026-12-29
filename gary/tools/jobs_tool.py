"""``jobs``: the model's door to Gary's scheduled jobs (list, runs, add, pause, resume, remove,
run now, where one delivers).

The jobs live in ``gary.db``, which the terminal sandbox keeps out of reach (P8/P9 in
docs/design/security.md). This tool runs inside the Gary process and uses the job store directly,
so it is the one proper way in for the model:

- ``list``, ``runs`` and ``show`` only read and never ask.
- ``add``, ``pause``, ``resume``, ``remove`` and ``run`` change something. Each one needs the
  owner's word (``Tool.confirm``), whatever the approval mode: he asked for it himself (the trust
  check finds it in what he wrote), or he says yes on an approval card. It is blocked when nobody
  is there (a job, a dream, ``gary -p``, a subagent of one). The tool itself refuses to change
  anything without that (``ToolContext.approved``).
- ``deliver`` says where a job's results go: an orchestrator (docs/design/orchestrator.md), a
  session, the job's chat in the Inbox, or nowhere. It never asks, but after outside content it
  goes to the trust check like any call that isn't read-only.
- A job made here is always ``created_by = "agent"``: its prompt never counts as the owner's
  words, so when it runs, every action that needs approval is blocked. Gary wrote those words,
  and a card the owner approved once is not a standing permission (docs/design/security.md §3).
- ``trusted`` (a script outside the sandbox) and ``env_file`` can't be set from here.

The running scheduler (``gary serve``) reads due jobs from the database on every tick, so a
change here takes effect without a restart.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from gary.config import DEFAULT_AGENT, EFFORTS
from gary.strings import t
from gary.tools.base import Tool, ToolContext, ToolResult, truncate

JOBS_TOOL = "jobs"
READS = ("list", "runs", "show")
CHANGES = ("add", "pause", "resume", "remove", "run")
DELIVER = "deliver"
MAIN = "main"
HERE = "here"
SESSION = "session"
PLACES = {
    "inbox": "its chat in the Inbox",
    "silent": "nowhere (kept on the job; a failure goes to the Inbox)",
}
KINDS = ("agent", "script", "gate", "watch")
# A tool-made job's prompt is shown whole on the approval card, and a chat channel's message
# (Telegram: 4,096 characters) has to hold it.
MAX_PROMPT_CHARS = 3000
MAX_RUNS = 50
MIN_ID = 6  # letters of a session's id that name one
MAX_OUTPUT_CHARS = 8000
# The fields ``add`` takes, beyond name, schedule and once_at (the same as ``gary jobs add``,
# without --trusted and --env-file).
_ADD_FIELDS = (
    "name",
    "schedule",
    "once_at",
    "prompt",
    "kind",
    "script",
    "agent",
    "model",
    "effort",
    "skills",
    "timezone",
    "timeout",
    "cwd",
    "silent",
    "to",
    "only_if",
    "push",
    "continue",
    "paused",
)


class _Refused(ValueError):
    """The call can't do what it asks; the message says why (for the model)."""


def _store(ctx: ToolContext) -> Any:
    from gary.jobs.runner import JobStore

    if ctx.store is None:
        raise _Refused(t("jobs_tool.no_store"))
    return JobStore(ctx.store, _zone_name(ctx))


def _config(ctx: ToolContext) -> Any:
    return getattr(getattr(ctx, "agent", None), "config", None)


def _zone_name(ctx: ToolContext) -> str:
    config = _config(ctx)
    return str(getattr(config, "timezone", "") or "")


def _when(timestamp: float | None, zone_name: str = "") -> str | None:
    """A time as the owner reads it: on the job's (or Gary's) clock."""
    if timestamp is None:
        return None
    from gary.jobs import cron

    try:
        zone = cron.zone(zone_name)
    except ValueError:
        zone = None
    if zone is None:
        return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")
    return datetime.fromtimestamp(timestamp, zone).strftime("%Y-%m-%d %H:%M %Z")


def _job_id(args: dict[str, Any]) -> str:
    job_id = str(args.get("id") or "").strip()
    if not job_id:
        raise _Refused(t("jobs_tool.needs_id", action=args.get("action")))
    return job_id


def _job(ctx: ToolContext, args: dict[str, Any]) -> Any:
    job_id = _job_id(args)
    job = _store(ctx).get(job_id)
    if job is None:
        raise _Refused(t("jobs_tool.not_found", id=job_id))
    return job


def _place(to: Any, ctx: ToolContext) -> tuple[str, str | None]:
    """(deliver, the orchestrator's or session's id) of ``to``: main (this orchestrator), here
    (this chat), inbox, silent, an orchestrator's name or a session's id; not given, this
    orchestrator, or the Inbox in any other chat."""
    store = ctx.store
    here = bool(ctx.session_id) and store.is_orchestrator(ctx.session_id)
    to = " ".join(str(to or (MAIN if here else "inbox")).split())
    if to in PLACES:
        return to, None
    if to in (MAIN, HERE) and here:
        return MAIN, ctx.session_id
    if to == HERE and ctx.session_id:
        # a subagent's work is its chat's
        return _session_place(store.get_session(_chat(ctx)), ctx)
    hidden = store.hide_orchestrator
    found = None if hidden else store.orchestrator_named(to)
    if found is not None and not found.archived:
        return MAIN, found.id
    session = store.resolve_session(to) if len(to) >= MIN_ID else None
    if session is not None:
        return _session_place(session, ctx)
    names = [] if hidden else [row.name for row in store.orchestrators()]
    known = ", ".join([*([MAIN] if here else []), *PLACES, HERE, *names])
    raise _Refused(t("jobs_tool.bad_place", known=known))


def _chat(ctx: ToolContext) -> str:
    """The chat this call belongs to: a subagent's is the one it works for."""
    session = ctx.store.get_session(ctx.session_id)
    return str((session.parent_id if session else None) or ctx.session_id)


def _session_place(session: Any, ctx: ToolContext) -> tuple[str, str]:
    """A session as a job's place. One an orchestrator made only from itself or from that
    orchestrator: nobody else writes there but the owner."""
    store = ctx.store
    if session is None or not store.can_take_jobs(session):
        raise _Refused(t("jobs_tool.bad_session", why="a job can't deliver to that session"))
    if store.is_orchestrator(session.id):
        if store.hide_orchestrator or store.orchestrator(session.id).archived:
            raise _Refused(t("jobs_tool.bad_session", why="that orchestrator is archived or off"))
        return MAIN, session.id
    member = store.member(session.id)
    if member is not None and _chat(ctx) not in (session.id, member.main):
        why = "another orchestrator made that session; the user can choose it under Jobs"
        raise _Refused(t("jobs_tool.bad_session", why=why))
    return SESSION, session.id


def _told(job: Any, ctx: ToolContext) -> str:
    """Where a job delivers, in words."""
    if job.deliver == SESSION:
        here = "this session" if job.deliver_to == ctx.session_id else "the session"
        gone = ", which was deleted" if job.deliver_gone else ""
        return f'{here} "{job.deliver_name}" ({job.deliver_to}{gone})'
    if job.deliver != MAIN:
        return PLACES[job.deliver]
    here = "this orchestrator" if job.deliver_to == ctx.session_id else "the orchestrator"
    return f"{here} ({job.deliver_name})"


def _once_at(text: str, zone_name: str) -> float:
    from gary.jobs import cron

    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise _Refused(t("jobs_tool.bad_once_at", value=text)) from exc
    if moment.tzinfo is None:
        try:
            zone = cron.zone(zone_name)
        except ValueError as exc:
            raise _Refused(str(exc)) from exc
        if zone is not None:
            moment = moment.replace(tzinfo=zone)
    return moment.timestamp()


def job_fields(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """The keyword arguments for ``JobStore.add`` from an ``add`` call, checked the way the
    store checks them. Raises _Refused. Never sets ``trusted`` or ``env_file``, and the job is
    always the agent's."""
    from gary.jobs.runner import MAX_ONLY_IF, ONCE_GRACE, JobError, check

    stray = sorted(k for k in args if k not in (*_ADD_FIELDS, "action"))
    if stray:
        raise _Refused(t("jobs_tool.not_for_add", fields=", ".join(stray)))
    name = " ".join(str(args.get("name") or "").split())
    if not name:
        raise _Refused(t("jobs_tool.needs_name"))
    schedule = str(args.get("schedule") or "").strip()
    once_text = str(args.get("once_at") or "").strip()
    if bool(schedule) == bool(once_text):
        raise _Refused(t("jobs_tool.schedule_or_once"))
    prompt = str(args.get("prompt") or "")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise _Refused(t("jobs_tool.prompt_too_long", limit=MAX_PROMPT_CHARS))
    timezone = str(args.get("timezone") or "").strip()
    once_at = _once_at(once_text, timezone or _zone_name(ctx)) if once_text else None
    if once_at is not None and once_at < datetime.now().timestamp() - ONCE_GRACE:
        raise _Refused(t("jobs_tool.once_in_past", value=once_text))
    agent = str(args.get("agent") or "").strip() or None
    config = _config(ctx)
    if agent == DEFAULT_AGENT:
        agent = None
    if agent is not None and agent not in getattr(config, "agents", {}):
        raise _Refused(t("jobs.no_agent", agent=agent))
    model = str(args.get("model") or "").strip() or None
    if model is not None:
        _check_model(model, ctx)
    cwd_text = str(args.get("cwd") or "").strip()
    cwd = Path(cwd_text).expanduser() if cwd_text else ctx.cwd
    if not cwd.is_absolute():
        cwd = ctx.cwd / cwd
    skills = args.get("skills") or []
    if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
        raise _Refused(t("jobs_tool.bad_skills"))
    deliver, main = _place("silent" if args.get("silent") else args.get("to"), ctx)
    only_if = " ".join(str(args.get("only_if") or "").split())
    if only_if and args.get("kind") == "script":
        raise _Refused(t("jobs_tool.no_condition"))
    if len(only_if) > MAX_ONLY_IF:
        raise _Refused(f"only_if is longer than {MAX_ONLY_IF} characters.")
    fields: dict[str, Any] = {
        "name": name,
        "schedule": "" if once_at is not None else schedule,
        "once_at": once_at,
        "prompt": prompt,
        "kind": str(args.get("kind") or "agent"),
        "script": str(args.get("script") or "").strip(),
        "agent": agent,
        "model": model,
        "effort": args.get("effort") or None,
        "skills": [s.strip() for s in skills if s.strip()],
        "timezone": timezone,
        "timeout": args.get("timeout"),
        "cwd": str(cwd.resolve()),
        "deliver": deliver,
        "push": bool(args.get("push", True)),
        "continue_session": bool(args.get("continue", False)),
    }
    try:
        # the schedule comes back normalized ("once" for a one-time job)
        return {**check(fields), "deliver_to": main, "only_if": only_if}
    except JobError as exc:
        raise _Refused(t("jobs.bad_job", error=exc)) from exc


def _check_model(model: str, ctx: ToolContext) -> None:
    from gary.config import ConfigError
    from gary.providers.registry import parse_model

    try:
        parse_model(model)
        providers = getattr(getattr(ctx, "agent", None), "providers", None)
        if providers is not None:
            providers.resolve(model)
    except ConfigError as exc:
        raise _Refused(t("jobs.bad_job", error=exc)) from exc


def _plan(job: Any) -> str:
    return "once" if job.once else job.schedule


def _job_json(job: Any, zone_name: str, ctx: ToolContext) -> dict[str, Any]:
    zone = job.timezone or zone_name
    data: dict[str, Any] = {
        "id": job.id,
        "name": job.name,
        "kind": job.kind,
        "schedule": None if job.once else job.schedule,
        "once_at": _when(job.once_at, zone),
        "timezone": job.timezone or None,
        "enabled": job.enabled,
        "next_run": _when(job.next_run_at, zone),
        "last_run": _when(job.last_run_at, zone),
        "agent": job.agent or DEFAULT_AGENT,
        "delivers_to": _told(job, ctx),
        "created_by": job.created_by,
        "prompt": job.prompt,
    }
    if job.only_if:
        data["only_if"] = job.only_if
    if job.kind != "agent":
        data["script"] = job.script
        data["trusted"] = job.trusted
    return data


def _run_json(run: Any, zone_name: str, *, output: bool = False) -> dict[str, Any]:
    seconds = None if run.finished_at is None else round(run.finished_at - run.started_at)
    data: dict[str, Any] = {
        "run": run.id,
        "job": run.job_id,
        "started": _when(run.started_at, zone_name),
        "status": run.status,
        "seconds": seconds,
        "delivered": run.delivered,
        "note": run.note or None,
        "session": run.session_id,
    }
    if output:
        data["error"] = run.error
        data["output"] = truncate(run.output or "", MAX_OUTPUT_CHARS)
    return data


def _list(ctx: ToolContext) -> ToolResult:
    jobs = _store(ctx).every()
    if not jobs:
        return ToolResult(t("jobs_tool.none"))
    zone = _zone_name(ctx)
    return ToolResult(
        json.dumps([_job_json(j, zone, ctx) for j in jobs], ensure_ascii=False, indent=1)
    )


def _runs(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = _store(ctx)
    job_id = str(args.get("id") or "").strip() or None
    if job_id is not None and store.get(job_id) is None:
        raise _Refused(t("jobs_tool.not_found", id=job_id))
    limit = args.get("limit")
    limit = 10 if not isinstance(limit, int) or limit < 1 else min(limit, MAX_RUNS)
    runs = store.runs(job_id, limit)
    if not runs:
        return ToolResult(t("jobs.no_runs"))
    zone = _zone_name(ctx)
    return ToolResult(json.dumps([_run_json(r, zone) for r in runs], ensure_ascii=False, indent=1))


def _show(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    number = args.get("run")
    if not isinstance(number, int) or isinstance(number, bool):
        raise _Refused(t("jobs_tool.needs_run"))
    run = _store(ctx).get_run(number)
    if run is None:
        raise _Refused(t("jobs.run_not_found", run=number))
    text = json.dumps(_run_json(run, _zone_name(ctx), output=True), ensure_ascii=False, indent=1)
    # What a run delivered can carry what its job read (a page, a script's output): it reaches
    # the model as data, and the turn counts as one with outside content from here on.
    return ToolResult(text, source=f"jobs show {run.id}")


def _add(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = _store(ctx)
    fields = job_fields(args, ctx)
    from gary.jobs.runner import JobError

    try:
        job = store.add(**fields, created_by="agent", enabled=not args.get("paused", False))
    except JobError as exc:
        raise _Refused(t("jobs.bad_job", error=exc)) from exc
    zone = job.timezone or _zone_name(ctx)
    return ToolResult(
        t("jobs_tool.added", id=job.id, next=_when(job.next_run_at, zone) or t("jobs.never"))
        + "\n"
        + json.dumps(_job_json(job, _zone_name(ctx), ctx), ensure_ascii=False, indent=1)
    )


def _switch(args: dict[str, Any], ctx: ToolContext, enabled: bool) -> ToolResult:
    from gary.jobs.runner import JobError

    job = _job(ctx, args)
    store = _store(ctx)
    try:
        store.set_enabled(job.id, enabled)
    except JobError as exc:
        raise _Refused(t("jobs.bad_job", error=exc)) from exc
    if not enabled:
        return ToolResult(t("jobs.disabled", id=job.id))
    now = store.get(job.id)
    zone = job.timezone or _zone_name(ctx)
    return ToolResult(t("jobs.enabled", id=job.id, next=_when(now.next_run_at, zone)))


def _remove(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    job = _job(ctx, args)
    chats = ctx.store.job_chat_counts().get(job.id, 0) if ctx.store is not None else 0
    _store(ctx).remove(job.id)
    kept = " " + t("jobs.chats_kept", count=chats) if chats else ""
    return ToolResult(t("jobs.removed", id=job.id) + kept)


def _deliver(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    if not args.get("to"):
        raise _Refused(t("jobs_tool.needs_to"))
    deliver, main = _place(args.get("to"), ctx)
    job = _job(ctx, args)
    changed = _store(ctx).update(job.id, deliver=deliver, deliver_to=main)
    return ToolResult(
        t("jobs_tool.delivers", name=job.name, to=_told(changed, ctx), before=_told(job, ctx))
    )


def _starter(ctx: ToolContext) -> Any:
    return getattr(getattr(ctx, "agent", None), "start_job", None)


def _run_now(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    job = _job(ctx, args)
    start = _starter(ctx)
    if start is None:
        raise _Refused(t("jobs_tool.run_needs_serve"))
    telling = getattr(ctx.agent, "job_telling", None)
    if telling is not None and job.deliver_to == _chat(ctx) and telling(_chat(ctx)):
        raise _Refused(t("jobs_tool.run_loop"))
    if not start(job):
        raise _Refused(t("jobs_tool.run_busy", id=job.id))
    return ToolResult(t("jobs_tool.started", id=job.id))


async def _run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    action = str(args.get("action") or "")
    try:
        if action == "list":
            return _list(ctx)
        if action == "runs":
            return _runs(args, ctx)
        if action == "show":
            return _show(args, ctx)
        if action == DELIVER:
            return _deliver(args, ctx)
        if action not in CHANGES:
            raise _Refused(
                t("jobs_tool.bad_action", actions=", ".join((*READS, *CHANGES, DELIVER)))
            )
        # Validate first: a call that can't work says why, whether or not it was approved.
        if action == "add":
            job_fields(args, ctx)
        else:
            _job(ctx, args)
            if action == "run" and _starter(ctx) is None:
                raise _Refused(t("jobs_tool.run_needs_serve"))
        if not ctx.approved:
            # The loop asks before a changing call runs (confirm); this is the second lock.
            return ToolResult(t("jobs_tool.not_approved"), is_error=True)
        if action == "add":
            return _add(args, ctx)
        if action in ("pause", "resume"):
            return _switch(args, ctx, action == "resume")
        if action == "remove":
            return _remove(args, ctx)
        return _run_now(args, ctx)
    except _Refused as exc:
        return ToolResult(str(exc), is_error=True)


def _confirm(args: dict[str, Any], ctx: ToolContext) -> str | None:
    """The approval card's reason for a call that changes the jobs; None when the call only
    reads, or can't work (it then changes nothing and says why)."""
    action = str(args.get("action") or "")
    if action not in CHANGES:
        return None
    try:
        if action == "add":
            fields = job_fields(args, ctx)
            if args.get("paused"):
                first = t("jobs_tool.card_paused")
            else:
                upcoming = _store(ctx).upcoming(fields, datetime.now())
                zone = fields["timezone"] or _zone_name(ctx)
                first = t("jobs_tool.card_first", when=_when(upcoming, zone))
            text = t("jobs_tool.card_add", first=first)
            if fields["deliver"] == SESSION:
                session = ctx.store.get_session(fields["deliver_to"])
                text += t("jobs_tool.card_to", to=f'the session "{session.title or "untitled"}"')
            return text
        job = _job(ctx, args)
        if action == "run" and _starter(ctx) is None:
            return None  # it can't start here: the tool says so and nothing changes
    except _Refused:
        return None
    except Exception:  # a broken check must not let a change through: ask
        return t("jobs_tool.card_generic")
    zone = job.timezone or _zone_name(ctx)
    plan = _when(job.once_at, zone) if job.once else job.schedule
    who = t("jobs_tool.card_by_owner") if job.created_by == "owner" else t("jobs_tool.card_by_gary")
    return t(f"jobs_tool.card_{action}", name=job.name, plan=plan, who=who)


def _flag(args: dict[str, Any], key: str, text: str) -> list[str]:
    return [text] if args.get(key) else []


def _words(to: Any) -> str:
    return {
        "": "the inbox",
        "inbox": "the inbox",
        MAIN: "this orchestrator",
        HERE: "this chat",
    }.get(str(to or ""), str(to))


def _summary(args: dict[str, Any]) -> str:
    """The call as the owner reads it on the row and the approval card. For ``add``: every
    field that shapes the job, and the whole prompt."""
    action = str(args.get("action") or "")
    if action == "list":
        return "list"
    if action == "runs":
        return f"runs {args.get('id') or ''}".strip()
    if action == "show":
        return f"show run {args.get('run')}"
    if action == DELIVER:
        return f"deliver {args.get('id') or '?'} to {args.get('to') or '?'}"
    if action != "add":
        return f"{action} {args.get('id') or ''}".strip()
    when = (
        f"once at {args.get('once_at')}"
        if args.get("once_at")
        else f"schedule {args.get('schedule') or '?'}"
    )
    if args.get("timezone"):
        when += f" ({args['timezone']})"
    kind = str(args.get("kind") or "agent")
    details = [
        f"agent {args.get('agent') or DEFAULT_AGENT}",
        *_flag(args, "model", f"model {args.get('model')}"),
        *_flag(args, "effort", f"effort {args.get('effort')}"),
        *_flag(args, "skills", f"skills {', '.join(map(str, args.get('skills') or []))}"),
        *_flag(args, "timeout", f"timeout {args.get('timeout')} s"),
        *_flag(args, "cwd", f"in {args.get('cwd')}"),
        "silent" if args.get("silent") else f"to {_words(args.get('to'))}",
        "push on" if args.get("push", True) else "push off",
        *_flag(args, "continue", "continues its chat"),
        *_flag(args, "paused", "paused"),
    ]
    lines = [f'add "{args.get("name") or ""}": {kind} job, {when}', ", ".join(details)]
    if kind != "agent":
        lines.append(f"script {args.get('script') or '?'} (in the sandbox)")
    if args.get("only_if"):
        lines.append(f"tells only if: {args.get('only_if')}")
    if args.get("prompt"):
        lines.append(f"prompt: {args.get('prompt')}")
    return "\n".join(lines)


def _reads_only(args: dict[str, Any]) -> bool:
    return str(args.get("action") or "") in READS


JOBS = Tool(
    name=JOBS_TOOL,
    description=(
        "Gary's scheduled jobs. list, runs (the latest; id for one job) and show (run: what it "
        "delivered) only read. add, pause, resume, remove and run (now) change them: only what "
        "the user asked for, else a card asks them. deliver: where its results go (to). A job you "
        "add is yours, not the user's: when it runs, actions that need approval are blocked."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": [*READS, *CHANGES, DELIVER]},
            "id": {"type": "string", "description": "A job's id (runs, pause, resume, ...)."},
            "run": {"type": "integer", "description": "A run's number (show)."},
            "limit": {"type": "integer", "description": f"How many runs, up to {MAX_RUNS}."},
            "name": {"type": "string"},
            "schedule": {"type": "string", "description": "Cron line, @daily, or 'every 10m'."},
            "once_at": {
                "type": "string",
                "description": "One run at this ISO date-time, the user's clock unless it has an "
                "offset. With push: a reminder.",
            },
            "prompt": {"type": "string", "description": "What the job's agent gets each run."},
            "kind": {"type": "string", "enum": list(KINDS)},
            "script": {"type": "string", "description": "A file in $GARY_HOME/scripts."},
            "agent": {"type": "string", "description": "Which agent runs it (default gary)."},
            "model": {"type": "string", "description": "provider/model; default: the agent's."},
            "effort": {"type": "string", "enum": list(EFFORTS)},
            "skills": {"type": "array", "items": {"type": "string"}},
            "timezone": {"type": "string", "description": "Like Europe/Oslo."},
            "timeout": {"type": "integer", "description": "Seconds for a whole run."},
            "cwd": {"type": "string", "description": "Working folder (default: this one)."},
            "silent": {"type": "boolean", "description": "Keep answers on the job only."},
            "to": {
                "type": "string",
                "description": "deliver, add: main (this orchestrator), here (this chat), an "
                "orchestrator's name, a session's id (its agent gets the result and can act on "
                "it), inbox or silent. add: main in an orchestrator, else inbox.",
            },
            "only_if": {
                "type": "string",
                "description": "add: the job tells only when this is true, else nothing is seen "
                "of the run. Say exactly what must be true. A failure is always told.",
            },
            "push": {"type": "boolean", "description": "Push to the phone (default true)."},
            "continue": {"type": "boolean", "description": "Each run continues one chat."},
            "paused": {"type": "boolean", "description": "Add it switched off."},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
    run=_run,
    summarize=_summary,
    read_only=_reads_only,
    confirm=_confirm,
)
