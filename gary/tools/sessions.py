"""The ``sessions`` tool: the orchestrator's way to work (docs/design/orchestrator.md).

It does no work itself. It starts ordinary sessions with an agent and talks to them as the owner
talks to Gary: ``start`` one with a first message, ``send`` it more, ``read`` what it wrote,
``list`` its sessions, ``stop`` a running turn, ``resolve`` one that is finished. A turn
there starts at once and the call returns at once; the answer comes back to the
orchestrator as a note when the turn ends (gary/orchestration.py). It may only write in sessions
it made itself, never in another orchestrator's; it may read any session the owner names by id.
``instructions`` replaces the orchestrator's own instructions, and is the one action that goes to
the trust check after outside content (gary/agent/loop.py), since they reach every later session.

One tool with actions, like ``jobs``: one schema in every request instead of seven, and the
checks (which session, whose it is) in one place.
"""

from __future__ import annotations

from typing import Any

from gary.config import EFFORTS
from gary.strings import t
from gary.tools.base import Tool, ToolContext, ToolResult

SESSIONS_TOOL = "sessions"
ACTIONS = ("start", "send", "read", "list", "stop", "resolve", "instructions")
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
    main = ctx.session_id
    if ctx.store is None or not ctx.store.is_orchestrator(main):
        return ToolResult(t("orchestration.no_daemon"), is_error=True)
    if action == "list":
        return ToolResult(crew.list_text(main))
    if action == "instructions":
        text = args.get("message")
        if not isinstance(text, str) or not text.strip():
            return ToolResult(
                "instructions needs the whole new text in message (it replaces the old one).",
                is_error=True,
            )
        return crew.instruct(main, text.strip())
    ref = str(args.get("session") or "").strip()
    if action == "start":
        title = " ".join(str(args.get("title") or "").split())
        message = str(args.get("message") or "").strip()
        if not title or not message:
            return ToolResult("start needs a title and a message.", is_error=True)
        return crew.start(
            main,
            agent=str(args.get("agent") or "").strip(),
            title=title,
            cwd=str(args.get("cwd") or "").strip(),
            message=message,
            tainted=tainted,
            here=ctx.cwd,
            model=str(args.get("model") or "").strip(),
            effort=str(args.get("effort") or "").strip(),
        )
    if not ref:
        return ToolResult(f"{action} needs the session's id.", is_error=True)
    if action == "send":
        message = str(args.get("message") or "").strip()
        if not message:
            return ToolResult("send needs a message.", is_error=True)
        return crew.send(main, ref, message, tainted=tainted)
    if action == "read":
        last = args.get("last") or 1
        if not isinstance(last, int) or not 1 <= last <= 5:
            return ToolResult("last is a number from 1 to 5.", is_error=True)
        return crew.read(main, ref, last)
    if action == "resolve":
        return crew.resolve(main, ref)
    return await crew.stop(main, ref)


def _summary(args: dict[str, Any]) -> str:
    action = str(args.get("action") or "")
    if action == "start":
        agent = str(args.get("agent") or "").strip()
        who = f" ({agent})" if agent and agent != "gary" else ""
        return f'start "{_short(args.get("title"), 40)}"{who}: {_short(args.get("message"))}'
    if action == "instructions":
        return f"new instructions: {_short(args.get('message'), 400)}"
    if action == "send":
        return f"send {args.get('session') or '?'}: {_short(args.get('message'))}"
    if action in ("read", "stop", "resolve"):
        return f"{action} {args.get('session') or '?'}"
    return action


SESSIONS = Tool(
    name=SESSIONS_TOOL,
    description=(
        "Your way to get work done: sessions with an agent. send: new work, or more, to one you "
        "have: it knows what it did before, and while it works the message waits its turn. "
        "start: a new one, when none you have knows the area. read: a session's state and latest "
        "answers. list: yours. stop: its running turn. resolve: it is finished. instructions: "
        "replace your own. A turn starts at once and the call returns; the answer comes back as "
        "a note."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "session": {
                "type": "string",
                "description": "send, read, stop, resolve: its id or its title.",
            },
            "agent": {
                "type": "string",
                "description": "start: an agent's id from your agents; gary unless said.",
            },
            "title": {"type": "string", "description": "start: a short title for the session."},
            "cwd": {
                "type": "string",
                "description": "start: the working directory; your folder unless said.",
            },
            "model": {
                "type": "string",
                "description": "start: provider/model for the session, see your instructions.",
            },
            "effort": {"type": "string", "enum": list(EFFORTS), "description": "start: optional."},
            "message": {
                "type": "string",
                "description": "start, send: what you write to the agent, complete in itself. "
                "instructions: the whole new text.",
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
