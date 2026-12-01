"""The ``todo`` tool: the model's task list for a bigger job.

The model writes the whole list each time (the steps and where each one stands), and Gary keeps
the latest list on the session. The UIs draw it as a checklist, and it outlives compaction: the
summary prompt sees it, and the summary carries it on (see ``gary.agent.compression``).
"""

from __future__ import annotations

from typing import Any

from gary.tools.base import Tool, ToolContext, ToolResult

TODO_TOOL = "todo"
STATUSES = ("pending", "in_progress", "completed")
MAX_ITEMS = 30
MAX_ITEM_CHARS = 300
MARKS = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}


def check_items(raw: Any) -> list[dict[str, str]] | str:
    """The list as stored, or what is wrong with it."""
    if not isinstance(raw, list):
        return "todos must be a list of {content, status} objects"
    if len(raw) > MAX_ITEMS:
        return f"keep the list to {MAX_ITEMS} steps or fewer"
    items: list[dict[str, str]] = []
    for index, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict):
            return f"step {index} must be an object with content and status"
        content = " ".join(str(entry.get("content") or "").split())
        status = entry.get("status", "pending")
        if not content:
            return f"step {index} has no content"
        if status not in STATUSES:
            return f"step {index}: status must be one of {', '.join(STATUSES)}"
        items.append({"content": content[:MAX_ITEM_CHARS], "status": str(status)})
    return items


def render(items: list[dict[str, str]]) -> str:
    """The list as plain text, one step per line, for the model and for summaries."""
    return "\n".join(f"{MARKS.get(i['status'], '[ ]')} {i['content']}" for i in items)


def progress(items: list[dict[str, str]]) -> str:
    done = sum(1 for item in items if item["status"] == "completed")
    return f"{done} of {len(items)} done"


async def _run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    items = check_items(args.get("todos"))
    if isinstance(items, str):
        return ToolResult(items, is_error=True)
    if ctx.store is not None and ctx.session_id:
        ctx.store.set_todos(ctx.session_id, items)
    if not items:
        return ToolResult("The task list is empty now.")
    return ToolResult(f"Task list saved ({progress(items)}):\n{render(items)}")


def _summary(args: dict[str, Any]) -> str:
    items = check_items(args.get("todos"))
    if isinstance(items, str) or not items:
        return ""
    current = next((i["content"] for i in items if i["status"] == "in_progress"), "")
    return f"{progress(items)}" + (f": {current}" if current else "")


TODO = Tool(
    name=TODO_TOOL,
    description=(
        "Keep a task list for a job with three or more steps. Send the whole list every time: "
        "write it before you start, mark one step in_progress while you work on it, and mark "
        "each step completed as soon as it is done. The user sees the list as a checklist. "
        "Skip it for small jobs."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "todos": {
                "type": "array",
                "description": "Every step, in order.",
                "items": {
                    "type": "object",
                    "properties": {
                        "content": {"type": "string", "description": "The step, briefly."},
                        "status": {"type": "string", "enum": list(STATUSES)},
                    },
                    "required": ["content", "status"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["todos"],
        "additionalProperties": False,
    },
    run=_run,
    summarize=_summary,
)
