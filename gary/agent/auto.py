"""Auto (docs/design/auto.md): in an Auto chat a fast model answers each message, and hands the
ones it should not answer itself to the smart model with the ``hand_over`` tool. The hand-over is
a model switch inside the turn: the smart model gets the conversation (not a summary), works with
every tool, and its answer is the answer.

This module holds the rules; the agent loop (gary/agent/loop.py) applies them:

- which models and efforts an Auto turn runs on (``resolve``), and where a turn starts
  (``start``): on the fast model, or straight on the smart one when the owner said so, when the
  conversation no longer fits the fast model, or when it holds what the fast model cannot read;
- the ``hand_over`` tool, which only the fast model's requests carry;
- what each model is sent (``view``): the smart model never gets the fast model's hand-over
  steps, and every request carries only the thinking blocks of the model it goes to, so each
  model's prompt cache prefix only grows from turn to turn;
- ``/smart`` and ``/fast`` at the start of the owner's message (``slash``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from gary.config import Config, ConfigError
from gary.store import SUMMARY_PREFIX, THINKING_BLOCKS, Session
from gary.strings import t

# where a model is chosen, this word picks Auto
AUTO = "auto"
HAND_OVER = "hand_over"
# the efforts when [auto] says nothing: the fast model at low; the smart one at the chat's
FAST_EFFORT = "low"
# The share of the fast model's context window a conversation may fill before turns start on
# the smart model instead (it would not fit, or not leave room for the answer).
FAST_ROOM = 0.9

# Routes of a turn (`auto` event, `auto_turns` rows): the fast model answered; it handed over;
# the turn started on the smart model.
FAST, HANDED, SMART = "fast", "handed", "smart"
# Why a turn went where it went.
DECIDED = "auto"  # the fast model decided (answered, or handed over)
OWNER = "owner"  # the owner overruled it for this message (/smart, /fast, the composer)
AGAIN = "again"  # "ask the smart model instead" after a fast answer
LONG = "long"  # the conversation no longer fits the fast model
MEDIA = "media"  # the message has a picture or a PDF the fast model cannot read
REVIEW = "review"  # a review's fix turn: work on code, on the smart model
FAILED = "error"  # the fast model kept failing, and the smart model took over as a fallback

# What the owner may ask for one message (POST /turns `auto`, run_turn ``route``).
PICKS = (SMART, FAST, AGAIN)

HAND_OVER_SPEC: dict[str, Any] = {
    "name": HAND_OVER,
    "description": (
        "Auto mode: you are the fast model, and a smarter, slower model is there for the "
        "messages you should not answer yourself. Decide for each message. Hand it over (call "
        "this tool first and alone, without writing anything before it) when it needs careful "
        "reasoning in several steps or a proof; maths beyond simple arithmetic; a puzzle or a "
        "question with a catch; finding a subtle bug, or a change to code that is not small and "
        "obvious; a design, an architecture or a plan with trade-offs; a long or careful piece "
        "of writing where quality matters; advice with real consequences (health, money, law, "
        "security); or anything you are not sure you would get right. Answer yourself, without "
        "this tool: greetings and small talk; quick facts and definitions; looking something up, "
        "reading or listing files, or running a command to answer a simple question; a small, "
        "obvious edit; a summary or rewrite of a short text; simple arithmetic. If you find out "
        "in the middle of the work that it is harder than it looked, call it then. The smart "
        "model gets the whole conversation with your tool results, and its answer is the answer: "
        "do not explain the hand-over or answer as well."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "reason": {
                "type": "string",
                "description": "A few words on why, shown to the person.",
            }
        },
        "required": ["reason"],
        "additionalProperties": False,
    },
}


@dataclass(frozen=True)
class Models:
    """What an Auto turn runs on."""

    fast: str
    fast_effort: str | None
    smart: str
    smart_effort: str | None


def smart_model(config: Config, profile: str | None) -> str:
    """``[auto] smart``, else the agent's model (which is the top-level ``model`` when it has none
    of its own)."""
    return config.auto.smart or str(config.agent(profile).model or config.model)


def fast_model(config: Config, smart: str) -> str:
    """``[auto] fast``, else the smart model's provider's fast model by voice's rule (the first
    model named haiku, flash, mini, nano, lite or small). "" when there is none, or when it would
    be the smart model itself."""
    from gary.agent.voice import fast_models

    chosen = config.auto.fast
    if not chosen:
        chosen = fast_models(config, also=[smart]).get(smart.partition("/")[0], "")
    return "" if chosen == smart else chosen


def new_chat(config: Config, agent_id: str | None, asked: str = "") -> tuple[str, bool]:
    """A new chat's model and whether it is in Auto: ``asked`` "auto", or nothing asked and the
    agent's new chats start in Auto (and a fast model can be found); else the model asked, or the
    agent's own."""
    agent = config.agent(agent_id)
    auto = asked == AUTO or (not asked and bool(agent.auto))
    if auto:
        smart = smart_model(config, agent_id)
        if fast_model(config, smart):
            return smart, True
    if asked == AUTO:
        raise ConfigError(t("auto.no_fast", smart=smart_model(config, agent_id)))
    return asked or str(agent.model or config.model), False


def resolve(config: Config, session: Session) -> Models:
    """The models and efforts of an Auto turn in ``session``. A ConfigError when there is no fast
    model (``[auto] fast`` is the way out)."""
    smart = smart_model(config, session.profile)
    fast = fast_model(config, smart)
    if not fast:
        raise ConfigError(t("auto.no_fast", smart=smart))
    return Models(
        fast=fast,
        fast_effort=config.auto.fast_effort or FAST_EFFORT,
        smart=smart,
        smart_effort=config.auto.smart_effort or session.effort or config.effort,
    )


def describe(config: Config, profile: str | None = None) -> dict[str, Any]:
    """What Auto runs on for an agent's new chats, for the apps' pickers: the models (fast is ""
    when there is none to be found), their efforts as they will be used ("" = the chat's for the
    smart model), and whether new chats start in Auto."""
    smart = smart_model(config, profile)
    return {
        "fast": fast_model(config, smart),
        "fast_effort": config.auto.fast_effort or FAST_EFFORT,
        "smart": smart,
        "smart_effort": config.auto.smart_effort,
        "default": bool(config.agent(profile).auto),
    }


def slash(text: str) -> tuple[str, str] | None:
    """``/smart ...`` or ``/fast ...`` at the start of the owner's message: (the word, the rest of
    the message). None for any other message."""
    stripped = text.lstrip()
    for word in (SMART, FAST):
        command = f"/{word}"
        if stripped == command or stripped.startswith((f"{command} ", f"{command}\n")):
            return word, stripped[len(command) :].strip()
    return None


def calls_hand_over(content: list[dict[str, Any]]) -> bool:
    return any(b.get("type") == "tool_use" and b.get("name") == HAND_OVER for b in content)


def has_hand_over(messages: list[dict[str, Any]]) -> bool:
    """Whether a conversation holds a hand-over (it was in Auto, maybe no longer is)."""
    return any(
        m.get("role") == "assistant"
        and isinstance(m.get("content"), list)
        and calls_hand_over(m["content"])
        for m in messages
    )


def without_hand_overs(
    messages: list[dict[str, Any]], writers: list[str] | None = None, keep: str = ""
) -> list[dict[str, Any]]:
    """The conversation without the fast model's hand-over steps: each assistant message that
    called ``hand_over``, and the message with its results after it. What a model without the
    tool is sent. With ``writers`` (the model of each message), a step ``keep`` wrote itself (a
    stray call, already answered) stays."""
    out: list[dict[str, Any]] = []
    skip_results = False
    for index, message in enumerate(messages):
        content = message.get("content")
        if skip_results:
            skip_results = False
            if message.get("role") == "user" and _only_results(content):
                continue
        if (
            message.get("role") == "assistant"
            and isinstance(content, list)
            and calls_hand_over(content)
            and not (writers is not None and keep and writers[index] == keep)
        ):
            skip_results = True
            continue
        out.append(message)
    return out


def _only_results(content: Any) -> bool:
    return isinstance(content, list) and all(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content
    )


def view(
    messages: list[dict[str, Any]],
    writers: list[str],
    target: str,
    *,
    smart: str,
    hand_overs: bool,
    decide: bool = False,
) -> list[dict[str, Any]]:
    """What ``target`` is sent in an Auto chat. ``writers``: the model that wrote each message
    (``meta.model``, "" when unknown: counted as the smart model's). Thinking blocks are signed by
    the model that wrote them, so only ``target``'s own stay; ``hand_overs`` False (the smart
    model) leaves the hand-over steps out as well. The same history gives the same request
    prefix every time, so each model's prompt cache holds from turn to turn.

    In the fast model's view (``hand_overs``) every message that opened a turn ends with the
    note that asks it to decide first (``decide_note``); ``decide`` False (the owner said "stay
    fast") leaves it off this turn's own message. The notes are only in the request, never stored,
    and every earlier message carries the same note each time, so the fast model's request starts
    exactly as its last one did and its prompt cache is read. (Changed while building: with the
    rule only in the tool's description, Haiku handed over 1 of 12 messages meant for the smart
    model; with the note on this turn's message only, Haiku's cache was written again in full
    every turn, since the API caches at the end of a request and not at the message that
    changed. docs/evals.md, Auto.)"""
    from gary.agent.loop import _without_thinking

    kept = []
    for message, writer in zip(messages, writers, strict=True):
        if message.get("role") == "assistant" and (writer or smart) != target:
            content = message.get("content")
            if isinstance(content, list) and any(
                isinstance(b, dict) and b.get("type") in THINKING_BLOCKS for b in content
            ):
                message = _without_thinking(message)
        kept.append(message)
    if hand_overs:
        kept = with_decide_notes(kept, current=decide)
    return kept if hand_overs else without_hand_overs(kept, writers, target)


def _opens_turn(message: dict[str, Any]) -> bool:
    """A user message that is not tool results and not a compaction's summary."""
    content = message.get("content")
    if message.get("role") != "user" or not isinstance(content, list) or not content:
        return False
    if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return False
    first = content[0]
    text = first.get("text", "") if isinstance(first, dict) else ""
    return not str(text).startswith(SUMMARY_PREFIX)


def with_decide_notes(messages: list[dict[str, Any]], *, current: bool) -> list[dict[str, Any]]:
    """The note to decide first after every message that opened a turn; after this turn's own
    (the last of them, in every request of the turn) only when ``current``."""
    last = max((i for i, m in enumerate(messages) if _opens_turn(m)), default=-1)
    note = {"type": "text", "text": t("auto.decide")}
    return [
        {**m, "content": [*m["content"], note]} if _opens_turn(m) and (i != last or current) else m
        for i, m in enumerate(messages)
    ]


def turn_starts(
    *,
    pick: str,
    review: bool,
    tokens: int,
    fast_window: int,
    images: bool,
    fast_reads_images: bool,
    pdfs: bool,
    fast_reads_pdfs: bool,
) -> tuple[str, str]:
    """Where an Auto turn starts, and why: (FAST or SMART, the reason)."""
    if pick == AGAIN:
        return SMART, AGAIN
    if pick == SMART:
        return SMART, OWNER
    if review:
        return SMART, REVIEW
    if pick == FAST:
        return FAST, OWNER
    if tokens > fast_window * FAST_ROOM:
        return SMART, LONG
    if (images and not fast_reads_images) or (pdfs and not fast_reads_pdfs):
        return SMART, MEDIA
    return FAST, DECIDED
