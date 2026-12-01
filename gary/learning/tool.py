"""The ``learn`` tool: a correction becomes a rule that new sessions carry in their prompt."""

from __future__ import annotations

from typing import Any

from gary.learning.store import LIVE, LearningError, LearningStore
from gary.tools.base import Tool, ToolContext, ToolResult

LEARN_TOOL = "learn"
MAX_PER_SESSION = 3

DESCRIPTION = (
    "Save a short general rule that later sessions follow, when the user corrected you or you "
    "found out you were wrong and found what works. Write the rule itself, in one sentence, so "
    'it makes sense without this conversation ("Dates in notes are written DD.MM.YYYY."). '
    "Not for one-off wishes about this task only, not for steps of a procedure (use "
    "skill_manage) and not for facts about the user (memory). The conversation is kept as the "
    "evidence."
)


def _agent_id(ctx: ToolContext) -> str:
    agent = getattr(ctx, "agent", None)
    return str(getattr(agent, "agent_id", None) or "gary")


async def _run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    if ctx.store is None or not ctx.session_id:
        return ToolResult("Lessons cannot be saved here.", True)
    learning = LearningStore(ctx.store.conn)
    if learning.added_in_session(ctx.session_id) >= MAX_PER_SESSION:
        return ToolResult(
            f"Not saved: {MAX_PER_SESSION} lessons came from this session already. Keep only "
            "rules that will matter again.",
            True,
        )
    try:
        lesson, added = learning.add(
            _agent_id(ctx),
            args.get("rule"),
            source=LIVE,
            session_id=ctx.session_id,
            message_id=ctx.store.last_user_message_id(ctx.session_id),
            note=str(args.get("why") or ""),
        )
    except LearningError as exc:
        return ToolResult(f"Not saved: {exc}.", True)
    if not added:
        return ToolResult(f"Already known as lesson #{lesson.id}: {lesson.text}")
    return ToolResult(f"Saved lesson #{lesson.id}. New sessions follow it.")


LEARN = Tool(
    name=LEARN_TOOL,
    description=DESCRIPTION,
    input_schema={
        "type": "object",
        "properties": {
            "rule": {"type": "string", "description": "The rule, one sentence."},
            "why": {"type": "string", "description": "What happened, in a few words."},
        },
        "required": ["rule"],
        "additionalProperties": False,
    },
    run=_run,
    summarize=lambda args: str(args.get("rule", ""))[:160],
)
