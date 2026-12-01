"""The ``clarify`` tool: ask the user a question and wait for the answer.

The question goes to the turn as a ``ClarifyNeeded`` event; the terminal, the desktop app, the
web UI or a chat channel answers it. Where nobody can answer (``gary -p``, jobs, subagents) the
tool returns at once and the model decides for itself.
"""

from __future__ import annotations

from typing import Any

from gary.agent.events import ClarifyNeeded
from gary.tools.base import Tool, ToolContext, ToolResult

CLARIFY_TOOL = "clarify"
MAX_CHOICES = 4
MAX_CHARS = 500
NOBODY = "Nobody can answer now; decide yourself and say what you assumed."
NO_ANSWER = "The user gave no answer and left it to you; decide yourself and say what you assumed."


def choice_answer(typed: str, choices: list[str]) -> str:
    """What the user typed at a question: a choice's number stands for the choice."""
    typed = typed.strip()
    if typed.isdigit() and 1 <= int(typed) <= len(choices):
        return choices[int(typed) - 1]
    return typed


def _choices(raw: Any) -> list[str] | str:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_CHOICES:
        return f"choices must be a list of at most {MAX_CHOICES} short strings"
    out = [" ".join(str(c).split())[:MAX_CHARS] for c in raw if str(c).strip()]
    return out


async def _run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    question = " ".join(str(args.get("question") or "").split()) or ""
    if not question:
        return ToolResult("Ask a question.", True)
    choices = _choices(args.get("choices"))
    if isinstance(choices, str):
        return ToolResult(choices, True)
    if not ctx.interactive or ctx.emit is None:
        return ToolResult(NOBODY)
    request = ClarifyNeeded(ctx.call_id, question[: MAX_CHARS * 2], choices)
    ctx.send(request)
    answer = await request.wait()
    if answer is None:
        return ToolResult(NOBODY)
    answer = answer.strip()
    if not answer:
        return ToolResult(NO_ANSWER)
    return ToolResult(f"The user answered: {answer}")


CLARIFY = Tool(
    name=CLARIFY_TOOL,
    description=(
        "Ask the user one question and wait for the answer, with up to four choices to pick "
        "from (they can also type their own answer). Only when you cannot go on without a "
        "choice only the user can make; otherwise decide and say what you assumed. Where "
        "nobody can answer, it returns at once and tells you to decide."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "One short, clear question."},
            "choices": {
                "type": "array",
                "items": {"type": "string"},
                "description": f"Up to {MAX_CHOICES} answers to pick from, best first.",
            },
        },
        "required": ["question"],
        "additionalProperties": False,
    },
    run=_run,
    summarize=lambda args: str(args.get("question", "")),
)
