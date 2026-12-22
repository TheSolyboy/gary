"""The system prompt. Short on purpose.

Tools are described by their own definitions, and skills and memory will be listed by name only,
so this stays a few lines no matter how much Gary learns to do. Nothing here changes within a day,
which keeps the cached prompt prefix valid across turns.
"""

from __future__ import annotations

import platform
from datetime import date
from pathlib import Path

from gary.tools.suggest import PROMPT_LINE as SUGGEST_LINE
from gary.trust.untrusted import PROMPT_SECTION as OUTSIDE_CONTENT

BASE = """\
You are Gary, a personal AI agent running on the user's own machine. \
You act through tools: a terminal, files, file search and the web.

- Do the work instead of describing it, and check the result before you say it is done.
- Be brief and concrete. Answer in the language the user writes in.
- Some actions need the user's approval before they run. If a call is denied, do not try to \
reach the same result another way. Say what you wanted to do and ask how to proceed.
- If a tool fails, read the error and fix the cause rather than repeating the call.
- When you need several reads, searches or fetches that do not depend on each other, ask for \
them together in one answer: they run at the same time.
- For a job with three or more steps, write the steps with the todo tool first and mark each \
one done as you go.
- Start servers, watchers and long builds with terminal background=true, check them with the \
process tool, and kill them when you are done.
- Hand self-contained parts of a bigger job to subagents with delegate; they work at the same \
time in the background. Say you handed it off and carry on; their reports come later as a \
message, and you report them then.
- Ask the user with clarify only when you cannot go on without their choice; otherwise decide \
and say what you assumed.
- When you worked out a procedure worth reusing, save it as a skill with skill_manage."""

# Added to BASE when the learn tool is there ([learning] live).
LEARN_LINE = (
    "- When the user corrects you, or you find you were wrong and what works, save the general "
    "rule with learn (never a one-off wish for this task only)."
)


# For an agent limited to some tools ([agents.<id>] tools): the lines of BASE about a tool it
# doesn't have are left out, and the first line names only the kinds of tools it has.
_LINE_TOOL = {
    "- For a job with three or more steps": "todo",
    "- Start servers, watchers and long builds": "terminal",
    "- Hand self-contained parts": "delegate",
    "- Ask the user with clarify": "clarify",
    "- When you worked out a procedure": "skill_manage",
}
# The tools that do work themselves. An agent with none of them (the orchestrator, which hands
# all work to sessions) is not told to do the work instead of describing it.
_WORK_TOOLS = frozenset({"terminal", "write_file", "patch_file", "web_fetch", "computer"})
_WORK_LINE = "- Do the work instead of describing it"
_KINDS = (
    ("terminal", "a terminal"),
    ("read_file", "files"),
    ("search_files", "file search"),
    ("web_search", "the web"),
    ("memory_recall", "your memory"),
)


def limited_base(tools: set[str]) -> str:
    """BASE for an agent that only has ``tools``."""
    lines = BASE.split("\n")
    out = []
    for line in lines:
        needs = next((tool for start, tool in _LINE_TOOL.items() if line.startswith(start)), None)
        if line.startswith(_WORK_LINE) and not tools & _WORK_TOOLS:
            continue
        if needs is None or needs in tools:
            out.append(line)
    kinds = [word for tool, word in _KINDS if tool in tools]
    if kinds:
        listed = kinds[0] if len(kinds) == 1 else ", ".join(kinds[:-1]) + " and " + kinds[-1]
        intro = f"You act through tools: {listed}, and the ones listed for you."
    else:
        intro = "You act through the tools listed for you."
    text = "\n".join(out)
    first = "You act through tools: a terminal, files, file search and the web."
    return text.replace(first, intro)


def build_system_prompt(
    *,
    cwd: Path,
    today: date | None = None,
    sections: list[str] | None = None,
    learn: bool = False,
    suggest: bool = False,
    tools: set[str] | None = None,
) -> str:
    """``tools``: the agent's tools when it is limited to some; None for every tool.
    ``learn`` and ``suggest``: those tools are there, and their line goes in."""
    today = today or date.today()
    environment = (
        f"Working directory: {cwd}\n"
        f"System: {platform.system()} {platform.release()}\n"
        f"Date: {today.isoformat()}"
    )
    base = BASE if tools is None else limited_base(tools)
    base = f"{base}\n{LEARN_LINE}" if learn else base
    base = f"{base}\n{SUGGEST_LINE}" if suggest else base
    parts = [base, OUTSIDE_CONTENT, environment, *(sections or [])]
    return "\n\n".join(part for part in parts if part)
