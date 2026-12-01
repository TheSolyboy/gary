"""The ``process`` tool: look after the background processes ``terminal`` started."""

from __future__ import annotations

import time
from typing import Any

from gary.processes import READ_BYTES, Process
from gary.tools.base import Tool, ToolContext, ToolResult

PROCESS_TOOL = "process"
ACTIONS = ("list", "read", "wait", "write", "kill")
DEFAULT_WAIT = 30
MAX_WAIT = 300


def _age(seconds: float) -> str:
    seconds = int(max(seconds, 0))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min {seconds % 60} s"
    return f"{seconds // 3600} h {seconds % 3600 // 60} min"


def describe(process: Process) -> str:
    if process.running:
        state = f"running for {_age(time.time() - process.started)}"
    elif process.killed:
        state = "stopped"
    else:
        state = f"exited with code {process.exit_code}"
    return f"{process.id}  {state}  `{process.command}`"


def _new_output(process: Process) -> str:
    text, skipped = process.take_new(READ_BYTES)
    if skipped:
        text = f"[... {skipped} bytes left out; this is the newest output ...]\n{text}"
    return text.rstrip() or "[no new output]"


async def _run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    registry = ctx.processes
    if registry is None:
        return ToolResult("Background processes are not available here.", is_error=True)
    action = args["action"]
    if action == "list":
        found = registry.of_session(ctx.session_id)
        if not found:
            return ToolResult("No background processes in this session.")
        return ToolResult("\n".join(describe(p) for p in found))
    ref = str(args.get("id") or "").strip()
    if not ref:
        return ToolResult(f"Give the id of the process (from terminal) to {action}.", True)
    process = registry.get(ref, ctx.session_id)
    if process is None:
        return ToolResult(
            f"There is no process {ref} in this session. Background processes end when Gary "
            "stops, so it may be gone after a restart. Use action list to see what runs.",
            True,
        )
    if action == "read":
        return ToolResult(f"{describe(process)}\n\n{_new_output(process)}")
    if action == "wait":
        timeout = max(1, min(int(args.get("timeout") or DEFAULT_WAIT), MAX_WAIT))
        ended = await registry.wait(process, timeout)
        head = describe(process)
        if not ended:
            head += f" (still running after {timeout} s)"
        return ToolResult(f"{head}\n\n{_new_output(process)}")
    if action == "write":
        try:
            await registry.write(process, str(args.get("input") or ""), bool(args.get("eof")))
        except (RuntimeError, OSError) as exc:
            return ToolResult(str(exc), True)
        closed = " Closed its input." if args.get("eof") else ""
        return ToolResult(f"Sent to {process.id}.{closed}")
    if action == "kill":
        if not process.running:
            return ToolResult(f"{describe(process)}; nothing to stop.")
        await registry.kill(process)
        return ToolResult(f"Stopped {process.id}.\n\n{_new_output(process)}")
    return ToolResult(f"Unknown action '{action}'.", True)


def _summary(args: dict[str, Any]) -> str:
    action = str(args.get("action", ""))
    parts = [action, str(args.get("id") or "")]
    if action == "wait" and args.get("timeout"):
        parts.append(f"{args['timeout']} s")
    return " ".join(p for p in parts if p)


PROCESS = Tool(
    name=PROCESS_TOOL,
    description=(
        "Look after background processes started with terminal background: true. "
        "list: every process of this session. read: its new output since the last read. "
        f"wait: until it ends or timeout seconds pass (default {DEFAULT_WAIT}, max {MAX_WAIT}). "
        "write: send input to its stdin (eof closes it). kill: stop it and everything it "
        "started. Kill what you started when you no longer need it."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "id": {"type": "string", "description": "The process id, such as p1."},
            "timeout": {"type": "integer", "description": "Seconds, for wait."},
            "input": {"type": "string", "description": "Text for write. Add \\n for Enter."},
            "eof": {"type": "boolean", "description": "For write: close its input after."},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
    run=_run,
    summarize=_summary,
    read_only=lambda args: args.get("action") in ("list", "read"),
)
