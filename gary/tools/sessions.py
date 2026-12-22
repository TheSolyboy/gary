"""The ``sessions`` tool: the orchestrator's way to work (docs/design/orchestrator.md).

It does no work itself. It starts ordinary sessions with an agent and talks to them as the owner
talks to Gary: ``start`` one with a first message, ``send`` it more, ``read`` what it wrote,
``list`` its sessions, ``stop`` a running turn. A turn there starts at once and the call returns
at once; the answer comes back to the main thread as a note when the turn ends
(gary/orchestration.py). It may only write in sessions it made; it may read any session the owner
names by id.

One tool with actions, like ``jobs``: one schema in every request instead of five, and the
checks (which session, whose it is) in one place.
"""

from __future__ import annotations

from typing import Any

from gary.strings import t
from gary.tools.base import Tool, ToolContext, ToolResult

SESSIONS_TOOL = "sessions"
ACTIONS = ("start", "send", "read", "list", "stop")
SUMMARY_CHARS = 70


def _short(text: Any, limit: int = SUMMARY_CHARS) -> str:
    line = " ".join(str(text or "").split())
    return line if len(line) <= limit else line[: limit - 3] + "..."


async def _run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    crew = getattr(ctx.agent, "orchestration", None)
    if crew is None:
        return ToolResult(t("orchestration.no_daemon"), is_error=True)
    action = args.get("action")
    if action not in ACTIONS:
        return ToolResult(f"action must be one of {', '.join(ACTIONS)}", is_error=True)
    tainted = bool(ctx.state.get("tainted"))
    if action == "list":
        return ToolResult(crew.list_text())
    ref = str(args.get("session") or "").strip()
    if action == "start":
        title = " ".join(str(args.get("title") or "").split())
        message = str(args.get("message") or "").strip()
        if not title or not message:
            return ToolResult("start needs a title and a message.", is_error=True)
        return crew.start(
            agent=str(args.get("agent") or "").strip(),
            title=title,
            cwd=str(args.get("cwd") or "").strip(),
            message=message,
            tainted=tainted,
            here=ctx.cwd,
        )
    if not ref:
        return ToolResult(f"{action} needs the session's id.", is_error=True)
    if action == "send":
        message = str(args.get("message") or "").strip()
        if not message:
            return ToolResult("send needs a message.", is_error=True)
        return crew.send(ref, message, tainted=tainted)
    if action == "read":
        last = args.get("last") or 1
        if not isinstance(last, int) or not 1 <= last <= 5:
            return ToolResult("last is a number from 1 to 5.", is_error=True)
        return crew.read(ref, last)
    return await crew.stop(ref)


def _summary(args: dict[str, Any]) -> str:
    action = str(args.get("action") or "")
    if action == "start":
        agent = str(args.get("agent") or "").strip()
        who = f" ({agent})" if agent and agent != "gary" else ""
        return f'start "{_short(args.get("title"), 40)}"{who}: {_short(args.get("message"))}'
    if action == "send":
        return f"send {args.get('session') or '?'}: {_short(args.get('message'))}"
    if action in ("read", "stop"):
        return f"{action} {args.get('session') or '?'}"
    return action


SESSIONS = Tool(
    name=SESSIONS_TOOL,
    description=(
        "Your way to get work done: sessions with an agent. start: a new one (agent, title, cwd, "
        "message). send: more to one of yours, queued while it works. read: a session's state "
        "and latest answers, any id. list: yours. stop: its running turn. A turn starts at once "
        "and the call returns; the answer comes back here as a note."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "session": {"type": "string", "description": "send, read, stop: the session's id."},
            "agent": {
                "type": "string",
                "description": "start: an agent's id from your agents; gary unless said.",
            },
            "title": {"type": "string", "description": "start: a short title for the session."},
            "cwd": {
                "type": "string",
                "description": "start: the working directory; this chat's unless said.",
            },
            "message": {
                "type": "string",
                "description": "start, send: what you write to the agent, complete in itself.",
            },
            "last": {
                "type": "integer",
                "description": "read: how many of the latest answers, 1 to 5 (1).",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
    run=_run,
    summarize=_summary,
    read_only=lambda args: args.get("action") in ("read", "list"),
)
