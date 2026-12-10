"""A spoken turn's own rules (docs/config.md, Voice): the model and effort it runs on, and what
it may do while ``[voice] read_only`` ("Voice may only read") is on.

With read-only on, nothing the voice model does itself may change a file, a process, a setting,
a memory or anything outside the machine. The agent loop asks ``refusal`` about every call
before the approval rules and the trust check; a refused call never reaches its tool. Default
is refusal: a call runs only when Gary knows it only reads:

- the tool's own ``read_only`` flag, fixed or per call (``Tool.reads_only``): the file readers,
  web search and fetch, memory recall, ``process`` and ``artifact`` list and read, an MCP tool
  its server marks ``readOnlyHint``, an agent's local tool the owner marked ``read_only``;
- the computer's looking actions (``COMPUTER_LOOKS``);
- the turn's own tools, which change nothing outside the conversation (``TURN_TOOLS``), the
  hand-over to a subagent (``delegate``) among them;
- the terminal, held to reading by the kernel (``gary.sandbox.reading``), never in the
  background and never with a secret, and only where that can be built.

Everything else is refused, with a result that tells the model to hand the job over.
"""

from __future__ import annotations

from typing import Any

from gary import sandbox
from gary.strings import t
from gary.tools.base import Tool

# Tools that change nothing outside the conversation: the task list, a question to the person
# (answered by speech), next-step buttons, a file shown to the person, and the hand-over.
TURN_TOOLS = frozenset({"todo", "clarify", "suggest", "send_file", "delegate"})
# Gary's browser: what only looks. Opening a page runs its scripts with Gary's logins, so what
# it does cannot be known; scrolling and moving change what the page shows.
COMPUTER_LOOKS = ("screenshot", "page", "wait")
# Tools known to change something (the rest that are not known to read are "cannot tell").
CHANGERS = frozenset(
    {
        "write_file",
        "patch_file",
        "memory_retain",
        "learn",
        "skill_manage",
        "process",
        "artifact",
    }
)
TERMINAL = "terminal"


def model_and_effort(config: Any, session: Any) -> tuple[str, str | None]:
    """What a spoken turn runs on: ``[voice] model`` and ``effort``, each the chat's own when
    empty (the chat's effort is the session's, else the config's)."""
    chat_effort = session.effort or config.effort
    return config.voice.model or session.model, config.voice.effort or chat_effort


def notes(read_only: bool) -> list[dict[str, Any]]:
    """The text blocks a spoken turn adds to the person's message, in every request of the turn
    and never in the history (see ``gary.agent.loop.spoken``)."""
    blocks = [{"type": "text", "text": t("voice.read_only_note")}] if read_only else []
    return [*blocks, {"type": "text", "text": t("voice.turn_note")}]


def refusal(tool: Tool, args: dict[str, Any]) -> str | None:
    """Why this call may not run in a read-only spoken turn, for the model; None to run it."""
    name = tool.name
    if name == TERMINAL:
        if args.get("background") or args.get("secrets"):
            return t("voice.refused_terminal_extra")
        if not sandbox.can_read_only():
            return t("voice.refused_terminal_machine")
        return None
    if name in TURN_TOOLS:
        return None
    if name == "computer":
        action = str(args.get("action") or "")
        if action in COMPUTER_LOOKS:
            return None
        return t("voice.refused", what=t("voice.refused_computer", action=action or "that"))
    if tool.reads_only(args):
        return None
    if name == "mcp_call":
        what = t("voice.refused_mcp", tool=str(args.get("tool") or "this tool"))
    elif name in CHANGERS:
        what = t("voice.refused_tool", tool=_call_name(name, args))
    else:
        what = t("voice.refused_unknown", tool=name)
    return t("voice.refused", what=what)


def _call_name(name: str, args: dict[str, Any]) -> str:
    action = args.get("action")
    return f"{name} {action}" if isinstance(action, str) and action else name
