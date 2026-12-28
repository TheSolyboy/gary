"""A spoken turn's own rules (docs/config.md, Voice): the model and effort it runs on (a fast model
by itself when none is chosen), and what it may do while ``[voice] read_only`` ("Voice may only
read") is on.

With read-only on, nothing the voice model does itself may change a file, a process, a setting,
a memory or anything outside the machine. The agent loop asks ``refusal`` about every call
before the approval rules and the trust check; a refused call never reaches its tool. Default
is refusal: a call runs only when Gary knows it only reads:

- the tool's own ``read_only`` flag, fixed or per call (``Tool.reads_only``): the file readers,
  web search and fetch, memory recall, ``process`` and ``artifact`` list and read, an MCP tool
  its server marks ``readOnlyHint``, an agent's local tool the owner marked ``read_only``;
- the computer's looking actions (``COMPUTER_LOOKS``);
- the turn's own tools, which change nothing outside the conversation (``TURN_TOOLS``), the
  hand-over to a subagent (``delegate``) or, in the orchestrator, to a session among them;
- the terminal, held to reading by the kernel (``gary.sandbox.reading``), never in the
  background and never with a secret, and only where that can be built.

Everything else is refused, with a result that tells the model to hand the job over.
"""

from __future__ import annotations

import re
from typing import Any

from gary import sandbox
from gary.strings import t
from gary.tools.base import Tool
from gary.voice import language_name

# Tools that change nothing outside the conversation: the task list, a question to the person
# (answered by speech), next-step buttons, a file shown to the person, and the hand-over.
TURN_TOOLS = frozenset({"todo", "clarify", "suggest", "send_file", "delegate", "sessions"})
# Gary's browser: what only looks. Opening a page runs its scripts with Gary's logins, so what
# it does cannot be known; scrolling and moving change what the page shows.
COMPUTER_LOOKS = ("screenshot", "page", "wait")
# Tools known to change something (the rest that are not known to read are "cannot tell").
CHANGERS = frozenset(
    {
        "sessions",  # its instructions; everything else it does is the hand-over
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
# [voice] model: the chat's own model (empty is automatic: a fast model, see model_and_effort)
CHAT = "chat"
# A spoken turn is a person waiting in silence. After HURRY_SECONDS of work the model is told to
# answer or hand over; after LIMIT_SECONDS its tools are refused, and only HAND_OVER still runs.
# Time spent waiting for the person (a question, an approval) does not count.
HURRY_SECONDS = 12.0
LIMIT_SECONDS = 30.0
# and one call that only reads gets this long: a wide search, or a machine that does not answer,
# must not use it all up
CALL_SECONDS = 10.0
HAND_OVER = frozenset({"delegate", "sessions", "clarify"})
# The effort of an automatically chosen voice model when [voice] effort is empty
AUTO_EFFORT = "low"
# Words in a model's name that mark a small, fast one, the best first (as `gary setup` reads them)
FAST_WORDS = ("haiku", "flash", "mini", "nano", "lite", "small")
NOT_CHAT = frozenset(
    {"embed", "embedding", "embeddings", "tts", "audio", "realtime", "transcribe", "speech"}
    | {"image", "search", "moderation", "whisper", "vision"}
)
WORDS = re.compile(r"[-_.:/ ]+")


def model_and_effort(config: Any, session: Any) -> tuple[str, str | None]:
    """What a spoken turn runs on (``[voice] model`` and ``effort``):

    - a model given as provider/model: that one, at the voice effort, else the chat's effort;
    - ``chat``: the chat's own model, at the voice effort, else the chat's;
    - empty (automatic): the fast model of the chat's own provider (``fast_models``) at the
      voice effort, else ``low``; the chat's own model and effort when the provider has none.

    The chat's effort is the session's, else the config's."""
    chat_effort = session.effort or config.effort
    chosen = config.voice.model
    if chosen and chosen != CHAT:
        return chosen, config.voice.effort or chat_effort
    if not chosen:
        provider = session.model.partition("/")[0]
        fast = fast_models(config, also=[session.model]).get(provider)
        if fast:
            return fast, config.voice.effort or AUTO_EFFORT
    return session.model, config.voice.effort or chat_effort


def fast_models(
    config: Any, *, also: list[str] | None = None, fetched: dict[str, list[str]] | None = None
) -> dict[str, str]:
    """The fast model of each provider that is set up, as provider/model: the first of its
    models (in the order the provider lists them) whose name says it is small, ``haiku`` before
    ``flash``, ``mini``, ``nano``, ``lite`` and ``small``. A provider without one is left out."""
    from gary.providers.catalog import Catalog, model_groups

    known = fetched if fetched is not None else Catalog(config).known()
    found: dict[str, str] = {}
    for group in model_groups(config, [config.model, *(also or [])], known):
        model = fast_in(group.models)
        if model:
            found[group.provider] = f"{group.provider}/{model}"
    return found


def fast_in(models: Any) -> str | None:
    """The first small model in ``models`` by the words in its name (whole words only, so
    "gemini" is not "mini"), leaving out models that do not chat (embeddings, speech...)."""
    named = [(m, set(WORDS.split(m.lower()))) for m in models]
    for word in FAST_WORDS:
        for model, words in named:
            if word in words and not words & NOT_CHAT:
                return model
    return None


def notes(
    read_only: bool, language: str = "", *, main: bool = False, model: str = ""
) -> list[dict[str, Any]]:
    """The text blocks a spoken turn adds to the person's message, in every request of the turn
    and never in the history (see ``gary.agent.loop.spoken``). ``language``: the short code his
    words were heard in (or the one set in [voice] language), so a short "Hallo?" is not
    answered in a language he did not speak. ``main``: in the orchestrator, which hands work to
    a session. ``model``: the provider/model that answers, so it can say so when it is asked (the
    system prompt is the chat's, and the chat is often on another model)."""
    key = "voice.read_only_note_main" if main else "voice.read_only_note"
    blocks = [{"type": "text", "text": t(key)}] if read_only else []
    if model:
        blocks.append({"type": "text", "text": t("voice.model_note", model=model)})
    blocks.append({"type": "text", "text": t("voice.turn_note")})
    if language:
        blocks.append(
            {"type": "text", "text": t("voice.language_note", name=language_name(language))}
        )
    else:
        blocks.append({"type": "text", "text": t("voice.language_unsure")})
    return blocks


def time_up(name: str, *, main: bool = False) -> str | None:
    """Why this call may not run once a spoken turn has used its time; None to run it."""
    if name in HAND_OVER:
        return None
    return t("voice.time_up", hand=t("voice.hand_main" if main else "voice.hand"))


def call_limit(tool: Tool, args: dict[str, Any], state: dict[str, Any]) -> float | None:
    """How long a call of a spoken turn may take; None for no limit. Only what changes nothing is
    ever cut off."""
    if not state.get("voice") or tool.name in HAND_OVER:
        return None
    return CALL_SECONDS if state.get("read_only") or tool.reads_only(args) else None


def too_slow(seconds: float, *, main: bool = False) -> str:
    hand = t("voice.hand_main" if main else "voice.hand")
    return t("voice.too_slow", seconds=round(seconds), hand=hand)


def hurry(*, main: bool = False) -> str:
    return t("voice.hurry", hand=t("voice.hand_main" if main else "voice.hand"))


def refused(what: str, *, main: bool = False) -> str:
    return t("voice.refused", what=what, hand=t("voice.hand_main" if main else "voice.hand"))


def refusal(tool: Tool, args: dict[str, Any], *, main: bool = False) -> str | None:
    """Why this call may not run in a read-only spoken turn, for the model; None to run it."""
    name = tool.name
    if name == TERMINAL:
        if args.get("background") or args.get("secrets"):
            return t("voice.refused_terminal_extra")
        if not sandbox.can_read_only():
            return t("voice.refused_terminal_machine")
        return None
    if name in TURN_TOOLS and not (name == "sessions" and args.get("action") == "instructions"):
        return None
    if name == "computer":
        action = str(args.get("action") or "")
        if action in COMPUTER_LOOKS:
            return None
        return refused(t("voice.refused_computer", action=action or "that"), main=main)
    if tool.reads_only(args):
        return None
    if name == "mcp_call":
        what = t("voice.refused_mcp", tool=str(args.get("tool") or "this tool"))
    elif name in CHANGERS:
        what = t("voice.refused_tool", tool=_call_name(name, args))
    else:
        what = t("voice.refused_unknown", tool=name)
    return refused(what, main=main)


def _call_name(name: str, args: dict[str, Any]) -> str:
    action = args.get("action")
    return f"{name} {action}" if isinstance(action, str) and action else name
