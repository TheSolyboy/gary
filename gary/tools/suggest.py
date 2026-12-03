"""The ``suggest`` tool: next steps the owner can tap instead of typing.

The model calls it near the end of a turn with at most three steps. Nothing runs: the steps are
kept for the turn (a second call replaces the first), and the loop sends the last set as a
``suggestions`` event when the turn ends. A client shows them as buttons under the last answer;
a tap sends the step's prompt as a new message, with its label as what the owner sees.
"""

from __future__ import annotations

from typing import Any

from gary.agent.gate import ACTIONS
from gary.tools.base import Tool, ToolContext, ToolResult

SUGGEST_TOOL = "suggest"
MAX_STEPS = 3
MAX_LABEL = 40
MAX_PROMPT = 4000
STATE_KEY = "suggestions"  # where the turn keeps the last set (ToolContext.state)

# One paragraph for the system prompt, only when the tool is there ([suggestions] enabled).
PROMPT_LINE = (
    "- When a task is done and there is an obvious, concrete next step the user likely wants, "
    "offer it with suggest (at most 3). After building or fixing something headed for "
    "production that has not been through the quality gate, offer the quality_gate step. "
    "Never on small talk or plain answers."
)


def check_steps(raw: Any) -> list[dict[str, str]] | str:
    """The steps as kept, or what is wrong with them."""
    if not isinstance(raw, list) or not raw:
        return "steps must be a list of 1 to 3 {label, prompt} objects"
    if len(raw) > MAX_STEPS:
        return f"offer at most {MAX_STEPS} steps"
    steps: list[dict[str, str]] = []
    for index, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict):
            return f"step {index} must be an object with label and prompt"
        label = " ".join(str(entry.get("label") or "").split())
        prompt = str(entry.get("prompt") or "").strip()
        action = str(entry.get("action") or "")
        if not label:
            return f"step {index} has no label"
        if len(label) > MAX_LABEL:
            return f"step {index}: keep the label to {MAX_LABEL} characters"
        if not prompt:
            return f"step {index} has no prompt"
        if action not in ACTIONS:
            return f"step {index}: action must be quality_gate or empty"
        steps.append({"label": label, "prompt": prompt[:MAX_PROMPT], "action": action})
    return steps


async def _run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    steps = check_steps(args.get("steps"))
    if isinstance(steps, str):
        return ToolResult(steps, is_error=True)
    ctx.state[STATE_KEY] = steps  # a later call in the same turn replaces this set
    return ToolResult("shown")


def _summary(args: dict[str, Any]) -> str:
    steps = args.get("steps")
    if not isinstance(steps, list):
        return ""
    return ", ".join(str(s.get("label") or "") for s in steps if isinstance(s, dict))[:120]


SUGGEST = Tool(
    name=SUGGEST_TOOL,
    description=(
        "Offer the user up to 3 next steps as buttons under your answer. A tap sends the "
        "step's prompt as their next message. Call it last; a new call replaces the set."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string", "description": "Button text, max 40 chars."},
                        "prompt": {"type": "string", "description": "The message it sends."},
                        "action": {
                            "type": "string",
                            "enum": list(ACTIONS),
                            "description": "quality_gate: gate what the prompt names.",
                        },
                    },
                    "required": ["label", "prompt"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["steps"],
        "additionalProperties": False,
    },
    run=_run,
    summarize=_summary,
    read_only=True,
)
