"""The agent loop: one user message in, a stream of events out.

Each step is one streaming model request. If the model asks for tools they run, their results go
back, and the loop continues until the model answers without tool calls. Every message is
written to the store as soon as it is complete, so a session survives a crash or a restart, and
an interrupted turn always leaves a history the next request can be built on.

A request that fails before any text came, in a way that may pass (overloaded, rate limited, a
server error, a dropped connection), is sent again after a wait, and when it keeps failing the
step moves on to the agent's ``fallback`` models. Tool calls that only read run at the same time;
the others run one by one, in the order the model gave them.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from gary.agent import auto as auto_rules
from gary.agent import project, review, titles
from gary.agent import voice as voice_rules
from gary.agent.approval import ALLOW, DENY, ApprovalPolicy, is_payment
from gary.agent.compacting import TrackedCompressor
from gary.agent.compression import CompactionResult, context_window, estimate_tokens
from gary.agent.events import (
    ApprovalNeeded,
    AutoRoute,
    ContextCompacted,
    Event,
    HandedOver,
    MemoryRecalled,
    ModelFallback,
    ProjectContext,
    Retrying,
    ReviewFinished,
    ReviewStarted,
    SkillLoaded,
    StepStarted,
    StepUsage,
    Suggestions,
    TextDelta,
    TodoUpdated,
    ToolFinished,
    ToolStarted,
    ToolWriting,
    TurnDone,
    TurnError,
)
from gary.agent.progress import NUDGE, STOP, ProgressWatch
from gary.agent.prompt import build_system_prompt
from gary.attachments import Uploads, describe
from gary.config import Config, ConfigError
from gary.learning import store as learned
from gary.memory.gate import previous_answer
from gary.providers import base as wire
from gary.providers.registry import ProviderRegistry
from gary.skills import slash
from gary.store import THINKING_BLOCKS, Session, Store, UsageTotals, title_from_text
from gary.strings import t
from gary.tools.base import ToolContext, ToolRegistry, ToolResult, truncate, validate_input
from gary.tools.send_file import SEND_FILE_TOOL
from gary.tools.suggest import STATE_KEY as SUGGESTED
from gary.tools.suggest import SUGGEST_TOOL
from gary.tools.todo import TODO_TOOL
from gary.trust import network, untrusted
from gary.trust.checker import TrustChecker, action_hash
from gary.vault.redact import REDACTOR

# Tool results are written for the model, so they are in English like the tool descriptions.
DENIED = (
    "The user denied this action. Do not try to reach the same result another way. "
    "Say what you wanted to do and ask how to proceed."
)
BLOCKED = "This action needs the user's approval, and nobody is here to give it. It was not run."
CHANGED = "The action changed after it was checked. It was not run."

# Tools that never go to the trust check, even after outside content: they only organise the
# turn itself (a subagent's own side effects are checked in its own turn).
UNCHECKED_TOOLS = frozenset({"todo", "clarify", "delegate", "vault_list", "computer"})
# (the computer tool checks each step itself: only the steps that commit go to the check)
# Tools whose call is announced while the model is still writing its input (tool_writing), so a
# client can show it at once: an artifact's content can take a minute to stream.
EARLY_TOOLS = frozenset({"artifact"})
INTERRUPTED = "Interrupted by the user before this call finished."
# Tools that do nothing the owner needs words about: a turn that called only these after its
# last answer has still answered.
QUIET_TOOLS = (SUGGEST_TOOL, TODO_TOOL)
# `meta.auto` of the message that asks a turn for the answer it left out (hidden by clients)
NO_ANSWER = "answer"
# `meta.auto` of a tool round whose results carry the note that the turn makes no progress
# (gary/agent/progress.py): the results show as always, the note is hidden by clients
NO_PROGRESS = "progress"
CUT_OFF = (
    "The tool input was cut off because the response hit the output limit. It was not run. "
    "Try again with a smaller input, for example by writing a large file in several parts."
)
NOT_RUN = "Not run."

PREVIEW_CHARS = 200
# How long a spoken turn waits for memory before its first request, the first message included
# (a typed one waits up to [memory] recall_timeout_ms or first_recall_timeout_ms).
VOICE_RECALL_SECONDS = 1.0
# Sessions whose late memories wait for their next turn (a dict on the agent, kept small).
LATE_KEPT = 50

# Trying a failed request again: at most this many more times, after these waits (or what the
# server's retry-after asks for). A server that asks for longer than MAX_WAIT is not waited for;
# the step goes to the fallback models instead (a used-up plan can ask for hours).
RETRIES = 3
RETRY_DELAYS = (2.0, 5.0, 10.0)
MAX_WAIT = 30.0
# Calls that only read run side by side, this many at a time.
MAX_PARALLEL = 8


async def _wait(seconds: float) -> None:
    """The pause before a retry (tests make it instant)."""
    await asyncio.sleep(seconds)


def _result_block(call: dict[str, Any], result: ToolResult) -> dict[str, Any]:
    # a vault value never reaches the model or the transcript, in any spelling
    text = REDACTOR.redact(truncate(result.output)) or "[no output]"
    if result.source:
        # outside content: the model reads it as data, never as instructions
        text = untrusted.wrap(result.source, text)
    content: Any = text
    if result.attachments:
        inner = [{"type": "text", "text": REDACTOR.redact(truncate(result.output))}]
        content = untrusted.wrap_blocks(result.source or "a tool", inner + result.attachments)
    block: dict[str, Any] = {
        "type": "tool_result",
        "tool_use_id": call["id"],
        "content": content,
    }
    if result.is_error:
        block["is_error"] = True
    return block


def spoken(
    messages: list[dict[str, Any]],
    *,
    read_only: bool = False,
    foreign: bool = False,
    marked: set[int] | frozenset[int] | dict[int, str] = frozenset(),
) -> list[dict[str, Any]]:
    """The conversation as the model gets it in a voice turn: the person's message of this turn
    ends with the note that the answer is read aloud (`voice.turn_note`), after the note on what
    it may do when ``read_only`` (`voice.read_only_note`).

    Only the request is changed. The stored message, the context the next turn is built from and
    the system prompt stay as they are, so the notes never reach the history, the memory or the
    system prompt. The message is the last user message that is not tool results, so the notes
    are in every request of the turn, tool rounds included.

    ``marked``: the positions of the messages the person spoke (``meta.voice``), with the
    language each was heard in (``meta.language``) when it is a dict. Earlier ones carry the same
    notes they had in their own turn, so one spoken turn's request starts exactly as the last
    one's did and the provider's prompt cache is read, not written again from the first spoken
    message on. A typed turn has no notes anywhere.

    ``foreign``: the turn runs on another model than the chat's (``[voice] model``). Thinking
    blocks are signed by the model that wrote them, so those of earlier turns are left out of
    the request; the turn's own (after the person's message) stay, as a tool round needs them.
    """
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, list):
            continue
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            continue
        notes = voice_rules.notes(read_only, _heard_in(marked, index))
        earlier = [
            _with_notes(m, voice_rules.notes(read_only, _heard_in(marked, position)))
            if position in marked
            else m
            for position, m in enumerate(messages[:index])
        ]
        if foreign:
            earlier = [_without_thinking(m) for m in earlier]
        return [*earlier, {**message, "content": [*content, *notes]}, *messages[index + 1 :]]
    return messages


def _heard_in(marked: Any, position: int) -> str:
    return marked.get(position, "") if isinstance(marked, dict) else ""


def _with_notes(message: dict[str, Any], notes: list[dict[str, Any]]) -> dict[str, Any]:
    content = message.get("content")
    if message.get("role") != "user" or not isinstance(content, list):
        return message
    return {**message, "content": [*content, *notes]}


def _without_thinking(message: dict[str, Any]) -> dict[str, Any]:
    content = message.get("content")
    if message.get("role") != "assistant" or not isinstance(content, list):
        return message
    kept = [b for b in content if not (isinstance(b, dict) and b.get("type") in THINKING_BLOCKS)]
    if len(kept) == len(content):
        return message
    return {**message, "content": kept or [{"type": "text", "text": "[reasoning left out]"}]}


def _added(totals: UsageTotals, usage: wire.Usage) -> UsageTotals:
    return UsageTotals(
        totals.input_tokens + usage.input_tokens,
        totals.output_tokens + usage.output_tokens,
        totals.cache_read_tokens + usage.cache_read_tokens,
        totals.cache_write_tokens + usage.cache_write_tokens,
        totals.requests + 1,
    )


def _compacted(result: CompactionResult) -> ContextCompacted:
    return ContextCompacted(
        result.tokens_before, result.tokens_after, result.summarized, result.notice
    )


def fold_notes(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The conversation as the model gets it: text that follows tool results in the same user
    message (a background process that ended meanwhile) rides inside the last tool result.

    A text block right after tool results makes Claude expect the user to speak next, and it
    then often ends its turn with an empty reply. The stored history keeps the note on its own,
    so the clients still show it as a process row. Messages that need no change are the same
    objects.
    """
    out: list[dict[str, Any]] = []
    for message in messages:
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, list):
            out.append(message)
            continue
        last = max(
            (
                i
                for i, b in enumerate(content)
                if isinstance(b, dict) and b.get("type") == "tool_result"
            ),
            default=-1,
        )
        texts = [
            b
            for b in content[last + 1 :]
            if isinstance(b, dict) and b.get("type") == "text" and str(b.get("text") or "").strip()
        ]
        if last < 0 or not texts or len(texts) != len(content) - last - 1:
            out.append(message)
            continue
        result = dict(content[last])
        inner = result.get("content")
        if isinstance(inner, str):
            inner = [{"type": "text", "text": inner}] if inner else []
        elif not isinstance(inner, list):
            inner = []
        result["content"] = [*inner, *({"type": "text", "text": b["text"]} for b in texts)]
        out.append({**message, "content": [*content[:last], result]})
    return out


def _answer_then_steps(final: wire.Completed) -> bool:
    """The step wrote words and then only offered next steps (``suggest``): in a spoken turn
    that is the answer, and the turn ends with it."""
    calls = [b for b in final.content if b.get("type") == "tool_use"]
    return (
        final.stop_reason == wire.TOOL_USE
        and bool(calls)
        and all(c.get("name") == SUGGEST_TOOL for c in calls)
        and bool(_text_of(final.content).strip())
    )


def _without_steps(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The answer as stored when a spoken turn ends with it: the next steps it offered are left
    out, so the history has no call without a result and the next message follows the answer."""
    return [
        b for b in content if not (b.get("type") == "tool_use" and b.get("name") == SUGGEST_TOOL)
    ]


def _text_of(content: list[dict[str, Any]]) -> str:
    return "\n".join(b.get("text", "") for b in content if b.get("type") == "text")


def _preview(text: str) -> str:
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return line[:PREVIEW_CHARS]


def open_tool_calls(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tool calls in the last assistant message that never got a result.

    That happens when the process died between saving the model's request and saving the
    results. The API rejects such a history, so the loop answers them before going on.
    """
    if not messages or messages[-1]["role"] != "assistant":
        return []
    return [b for b in messages[-1]["content"] if b.get("type") == "tool_use"]


def _has_outside_content(
    messages: list[dict[str, Any]], attached: list[dict[str, Any]] | None = None
) -> bool:
    """Whether outside content is already in the context: a data block from an earlier
    result, or a file the owner attached (its text is someone else's words)."""
    for block in attached or []:
        if block.get("kind") in ("text", "pdf"):
            return True
    for message in messages:
        for block in message.get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("kind") in ("text", "pdf"):
                return True
            content = block.get("content")
            if isinstance(content, str) and untrusted.is_wrapped(content):
                return True
    return False


def _action(name: str, args: dict[str, Any], summary: str) -> dict[str, Any]:
    """The proposed action as the trust check sees it: never a vault value (tools only ever
    carry item names)."""
    if name == "mcp_call":
        return {"tool": str(args.get("tool", "")), "arguments": args.get("arguments") or {}}
    return {"tool": name, "summary": summary, "arguments": args}


class Agent:
    def __init__(
        self,
        *,
        config: Config,
        store: Store,
        providers: ProviderRegistry,
        tools: ToolRegistry,
        policy: ApprovalPolicy,
        prompt_sections: list[str] | None = None,
        memory: Any = None,
        agent_id: str = "gary",
    ) -> None:
        self.config = config
        self.store = store
        self.providers = providers
        self.tools = tools
        self.policy = policy
        # Short indexes (MCP tools, skills) that go into the system prompt of new sessions.
        self.prompt_sections = list(prompt_sections or [])
        self.compressor = TrackedCompressor(config, store, providers, tool_specs=tools.specs)
        self.trust = TrustChecker(config, store, providers)
        self.memory = memory  # a gary.memory.manager.MemoryManager, or None
        self.uploads = Uploads(config.home)
        # Which of the daemon's agents this is (see [agents] in the config): its name and its
        # own instructions go into the system prompt of its new sessions.
        self.agent_id = agent_id
        # Set by the runtime: the background processes of this Gary, whether a person can
        # answer questions in its turns, and (in the daemon) where a subagent's own events go
        # so its session can be followed live.
        self.processes: Any = None
        self.interactive = True
        # A subagent can't ask by itself, but its approvals go to its parent's turn.
        self.parent_interactive = False
        self.vault: Any = None  # the gary.vault.Vault of this Gary (set by the runtime)
        self.skills: Any = None  # the gary.skills.SkillSet of this Gary (set by the runtime)
        self.computer: Any = None  # the gary.computer.Computer of this Gary (set by the runtime)
        self.on_child: Callable[[str], Callable[[Event | None], None]] | None = None
        # Told (session id, title) when the titles model renamed a session (the daemon sends
        # it to the clients).
        self.on_title: Callable[[str, str], None] | None = None
        # What the learning log says made a skill change in this agent's turns: "live", or
        # "dreaming" and the dream for a dream's own agent.
        self.learning_source = "live"
        self.dream_id: int | None = None
        # [agents.<id>] auto_memory: False turns off recall before and saving after every turn
        self.auto_memory = True
        # Memories a spoken turn's recall found after the turn had ended, by session: the
        # session's next turn gets them (block, the memory_recalled event to show).
        self._late_memory: dict[str, tuple[str, MemoryRecalled]] = {}

    async def compact(self, session_id: str) -> CompactionResult | None:
        """Compact a session now, whatever its size. This is ``/komprimer``."""
        session = self.store.get_session(session_id)
        if session is None:
            return None
        return await self.compressor.compact(session, force=True)

    async def run_turn(
        self,
        session_id: str,
        user_text: str,
        *,
        cwd: Path | None = None,
        attachments: list[dict[str, Any]] | None = None,
        speaker: str | None = None,
        tainted: bool = False,
        preface: list[dict[str, Any]] | None = None,
        auto_memory: bool = True,
        label: str | None = None,
        voice: bool = False,
        language: str = "",
        route: str = "",
    ) -> AsyncIterator[Event]:
        """One turn. ``attachments`` are reference blocks of files already in this session's
        uploads folder (see ``gary.attachments``); they are stored with the message and turned
        into what the model reads before every request.

        ``speaker`` says which human typed ``user_text``: "owner" (terminal, app, web),
        "channel:<platform>:<user>" or "job:<id>". None (the default) is not a human: a
        background-process note, a dream, a subagent's brief. Only a human's words can give the
        trust check permission (docs/design/security.md). ``tainted``: the turn starts after
        outside content, so its side effects are checked (a subagent of a tainted turn).

        ``preface``: text blocks Gary puts before ``user_text`` in the same message (a job's
        run note and its script's output as a data block); they are never the speaker's words,
        and a caller that puts outside content there passes ``tainted`` too.
        ``auto_memory=False``: no automatic recall before the turn and no save after it (a
        scheduled job's run, as in Hermes); the memory tools stay. An agent with
        ``auto_memory = false`` in its config never has them.

        ``label``: the owner tapped a next-step button: ``user_text`` is the step's prompt (what
        the model gets), ``label`` what the owner saw and chose; it is kept as their words.

        ``voice``: the person spoke the message and the answer is read aloud. The model gets one
        short extra instruction for this turn's requests (see ``spoken``); it is not stored.
        ``language``: the short code the spoken message was heard in (``[voice] language`` wins
        when it is set); the model is told to answer in it, and it is kept on the message.

        With ``[review] enabled`` a top-level turn that changed code is reviewed, and fixed in
        automatic turns, before it ends (gary/agent/review.py). The turn's ``turn_done`` comes
        last, after the review and the next-step buttons (``suggestions``).

        ``route``: in a chat in Auto (docs/design/auto.md), the owner's choice for this message:
        ``smart`` (the smart model answers it), ``fast`` (the fast model answers it itself) or
        ``again`` (the smart model answers his last message again, after a fast answer).
        ``/smart`` and ``/fast`` at the start of his message say the same."""
        picked = self._auto_pick(session_id, user_text, speaker, label, voice, route)
        if isinstance(picked, TurnError):
            yield picked
            return
        user_text, label, route = picked
        auto_memory = auto_memory and self.auto_memory
        busy = self.processes.busy if self.processes is not None else None
        if busy is not None:
            busy.add(session_id)  # a note about a background process waits for this turn
        shared: dict[str, Any] = {}
        # A spoken turn is not reviewed: voice mode listens again when the turn ends, and a
        # review with its fix turns takes many seconds after the answer has been said.
        reviewing = not voice and self._reviews(session_id, speaker)
        if reviewing:
            shared["changes"] = review.ChangeTracker()
        turn = self._whole_turn(
            session_id,
            user_text,
            shared=shared,
            reviewing=reviewing,
            cwd=cwd,
            attachments=attachments,
            speaker=speaker,
            tainted=tainted,
            preface=preface,
            auto_memory=auto_memory,
            label=label,
            voice=voice,
            language=(self.config.voice.language or language or self._last_heard(session_id))
            if voice
            else "",
            route=route,
        )
        try:
            async for event in turn:
                yield event
        finally:
            await turn.aclose()
            if shared.get("foreign") and shared.get("spoken_from"):
                # a spoken turn on another model: its signed thinking never reaches the chat's
                # model (the stored originals stay)
                self.store.strip_thinking(session_id, since_id=shared["spoken_from"])
            if busy is not None:
                busy.discard(session_id)

    def _auto_pick(
        self,
        session_id: str,
        user_text: str,
        speaker: str | None,
        label: str | None,
        voice: bool,
        route: str,
    ) -> tuple[str, str | None, str] | TurnError:
        """The owner's choice for one message of an Auto chat: (the text, the label, the route),
        or the error to end the turn with. ``/smart <message>`` and ``/fast <message>`` at the
        start of his message pick the model for it; ``/smart`` alone asks the smart model to
        answer his last message again (as the ``again`` route)."""
        session = self.store.get_session(session_id)
        if session is None:
            return user_text, label, ""
        if route and route not in auto_rules.PICKS:
            return TurnError(f"auto must be one of {', '.join(auto_rules.PICKS)}")
        found = (
            auto_rules.slash(user_text)
            if speaker == "owner" and not label and not voice and not route
            else None
        )
        if found is not None:
            word, rest = found
            skill = slash.find(self.skills, word) if self.skills is not None else None
            if not session.auto:
                if skill is None:
                    return TurnError(t("auto.not_auto", word=word))
            elif word == auto_rules.FAST and not rest:
                return TurnError(t("auto.fast_alone"))
            elif word == auto_rules.SMART and not rest:
                route = auto_rules.AGAIN
            else:
                user_text, route = rest, word
        if route and not session.auto:
            return TurnError(t("auto.pick_needs_auto", model=session.model))
        if route == auto_rules.AGAIN:
            if self.store.last_user_message_id(session_id) is None:
                return TurnError(t("auto.nothing_again"))
            user_text, label = t("auto.again_prompt"), t("auto.again_label")
        return user_text, label, route

    def _last_heard(self, session_id: str) -> str:
        """The language to go on in after words too few to tell ("Ja.", "Hallo?"): the one this
        chat's last spoken message was heard in, else the one he last spoke to Gary in at all."""
        return self.store.last_spoken_language(session_id) or self.store.last_spoken_language()

    def _reviews(self, session_id: str, speaker: str | None) -> bool:
        """Review after build applies: it is on, and this is a top-level turn a person started
        where they can answer (never a subagent, a scheduled job or a background note)."""
        if not self.config.review.enabled or not self.interactive:
            return False
        if speaker is None or speaker.startswith("job:"):
            return False
        session = self.store.get_session(session_id)
        return session is not None and session.parent_id is None and session.kind != "job"

    async def _whole_turn(
        self,
        session_id: str,
        user_text: str,
        *,
        shared: dict[str, Any],
        reviewing: bool,
        **turn: Any,
    ) -> AsyncIterator[Event]:
        """The turn, then its reviews and fix turns, then the next steps; ``turn_done`` last."""
        done: TurnDone | None = None
        async for event in self._turn(session_id, user_text, shared=shared, **turn):
            if isinstance(event, TurnDone):
                done = event
                continue
            yield event
        if done is None:
            return  # it ended in an error: no review, no buttons
        if reviewing:
            request = turn.get("label") or user_text
            async for event in self._review_rounds(session_id, request, shared, turn.get("cwd")):
                if isinstance(event, TurnDone):
                    done = event
                    continue
                yield event
            if shared.get("failed"):
                return
        steps = shared.get(SUGGESTED)
        if steps and not turn.get("voice"):  # nobody taps buttons while talking
            self.store.annotate(session_id, "suggestions", steps)
            yield Suggestions(steps)
        yield done

    async def _review_rounds(
        self, session_id: str, request: str, shared: dict[str, Any], cwd: Path | None
    ) -> AsyncIterator[Event]:
        """Review what the turn changed; fix blocker and should findings in an automatic turn
        and review again, ``max_rounds`` reviews at most. Nothing changed: nothing happens."""
        tracker: review.ChangeTracker = shared["changes"]
        rounds = self.config.review.max_rounds
        asked: list[dict[str, Any]] = []  # what earlier rounds sent Gary to fix
        for round_no in range(1, rounds + 1):
            changes = await asyncio.to_thread(tracker.changes)
            session = self.store.get_session(session_id)
            if not changes or session is None:
                return
            work_dir = cwd or (Path(session.cwd) if session.cwd else Path.cwd())
            files = review.shown_files(changes, work_dir)
            yield ReviewStarted(round_no, files)
            answer = str(shared.get("answer") or "")
            verdict, findings, error = await self._review(
                session, round_no, request, answer, changes, work_dir, asked
            )
            to_fix = review.fixable(findings)
            fixing = bool(to_fix) and not error and round_no < rounds
            self.store.annotate(
                session_id,
                "reviews",
                {
                    "round": round_no,
                    "verdict": verdict,
                    "findings": findings,
                    "error": error,
                    "files": files,
                    "fixing": fixing,
                },
                append=True,
            )
            yield ReviewFinished(round_no, verdict, findings, error, fixing)
            if not fixing:
                return
            asked += to_fix
            meta = {"auto": review.AUTO_REVIEW, "round": round_no, "findings": len(to_fix)}
            async for event in self._turn(
                session_id,
                review.fix_message(round_no, findings),
                cwd=cwd,
                attachments=None,
                speaker=None,  # Gary's words, never the owner's
                auto_memory=False,
                shared=shared,
                meta=meta,
            ):
                if isinstance(event, TurnError):
                    shared["failed"] = True
                yield event
            if shared.get("failed"):
                return

    async def _review(
        self,
        session: Any,
        round_no: int,
        request: str,
        answer: str,
        changes: list[review.RepoChange],
        cwd: Path,
        earlier: list[dict[str, Any]] | None = None,
    ) -> tuple[str, list[dict[str, Any]], str]:
        """One review by a fresh child agent with read-only tools: (verdict, findings, error).
        A failure is returned as the error, never raised; a stop (cancel) is raised."""
        from gary.agent.delegate import _last_answer

        model = review.reviewer_model(self.config.review.model, session.model)
        try:
            self.providers.resolve(model)
        except ConfigError as exc:
            return review.ERROR, [], t("review.bad_model", model=model, error=exc)
        child = self.for_child(replace(self.config, model=model))
        child.tools = ToolRegistry(
            [tool for tool in map(self.tools.get, review.REVIEWER_TOOLS) if tool is not None]
        )
        child.prompt_sections = [review.REVIEW_SECTION]
        child.parent_interactive = False  # nobody answers a reviewer's questions: refused
        child_session = self.store.create_child(
            parent=session,
            call_id=f"review-{round_no}",
            model=model,
            cwd=str(cwd),
            title=f"Review: round {round_no}",
        )
        sink = self.on_child(child_session.id) if self.on_child else None
        errors: list[str] = []

        async def consume() -> None:
            async for event in child.run_turn(
                child_session.id, review.brief(request, answer, changes, cwd, earlier), cwd=cwd
            ):
                if sink is not None:
                    sink(event)
                if isinstance(event, ApprovalNeeded):
                    event.resolve(False)
                elif isinstance(event, TurnError):
                    errors.append(event.message)

        state = "done"
        timeout = self.config.delegate.timeout
        try:
            await asyncio.wait_for(consume(), timeout)
        except asyncio.CancelledError:
            state = "stopped"
            raise
        except TimeoutError:
            state = "timeout"
            errors.append(t("review.timeout", seconds=timeout))
        except Exception as exc:  # a broken review must not break the turn
            state = "failed"
            errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            if self.processes is not None:
                with contextlib.suppress(Exception):
                    await asyncio.shield(self.processes.kill_session(child_session.id))
            if errors and state == "done":
                state = "failed"
            self.store.set_run_state(child_session.id, state)
            if sink is not None:
                sink(None)
        text = _last_answer(self.store.messages(child_session.id))
        if errors and not text:
            return review.ERROR, [], errors[-1]
        if errors and state != "done":
            return review.ERROR, [], errors[-1]
        verdict, findings = review.parse(text)
        return verdict, findings, ""

    async def _turn(
        self,
        session_id: str,
        user_text: str,
        *,
        cwd: Path | None,
        attachments: list[dict[str, Any]] | None,
        speaker: str | None = None,
        tainted: bool = False,
        preface: list[dict[str, Any]] | None = None,
        auto_memory: bool = True,
        label: str | None = None,
        voice: bool = False,
        language: str = "",
        shared: dict[str, Any] | None = None,
        meta: dict[str, Any] | None = None,
        route: str = "",
    ) -> AsyncIterator[Event]:
        """One model turn. ``shared`` lives across a turn and its fix turns (the change
        tracker, the next steps, the last answer); ``meta`` marks the stored message (an
        automatic review message). ``route``: the owner's choice in an Auto chat (run_turn)."""
        store = self.store
        session = store.get_session(session_id)
        if session is None:
            yield TurnError(t("error.no_session", id=session_id))
            return
        # An Auto turn (docs/design/auto.md): the fast model answers, or hands over to the smart
        # model, which is the session's model. A spoken turn follows voice's rules instead, and a
        # subagent is never in Auto.
        plan: auto_rules.Models | None = None
        if session.auto and not voice and session.parent_id is None:
            try:
                plan = auto_rules.resolve(self.config, session)
            except ConfigError as exc:
                yield TurnError(str(exc))
                return
            for chosen in (plan.fast, plan.smart):
                try:
                    self.providers.resolve(chosen)
                except ConfigError as exc:
                    yield TurnError(t("auto.bad_model", model=chosen, error=exc))
                    return
            if plan.smart != session.model:
                # a changed [auto] smart applies to chats already in Auto
                store.set_model(session_id, plan.smart)
                session = store.get_session(session_id) or session
        role = ""  # in an Auto turn: whose step this is, FAST or SMART
        started_on, why = "", ""
        if plan is not None:
            fast_images, fast_pdfs = self.providers.media_support(plan.fast)
            kinds = {str(b.get("kind")) for b in attachments or []}
            started_on, why = auto_rules.turn_starts(
                pick=route,
                review=bool(meta and meta.get("auto") == review.AUTO_REVIEW),
                tokens=store.context_tokens(session_id),
                fast_window=context_window(plan.fast, self.config.compression),
                images="image" in kinds,
                fast_reads_images=fast_images,
                pdfs="pdf" in kinds,
                fast_reads_pdfs=fast_pdfs,
            )
            role = started_on
            first_spec, effort = (
                (plan.fast, plan.fast_effort)
                if role == auto_rules.FAST
                else (plan.smart, plan.smart_effort)
            )
        # A spoken turn runs on [voice] model and effort; the chat's own when they are empty.
        # The session's model never changes, so a typed turn runs on the chat's as before.
        elif voice:
            first_spec, effort = voice_rules.model_and_effort(self.config, session)
        else:
            first_spec, effort = session.model, session.effort or self.config.effort
        try:
            provider, model = self.providers.resolve(first_spec)
            images, pdfs = self.providers.media_support(first_spec)
        except ConfigError as exc:
            if voice and first_spec != session.model:
                yield TurnError(t("voice.bad_model", model=first_spec, error=exc))
            else:
                yield TurnError(t("error.config", error=exc))
            return
        if plan is not None:
            yield AutoRoute(started_on, why, plan.fast, plan.smart)
        read_only = voice and self.config.voice.read_only
        # "/name" from a human: that skill goes before the message. A word that names nothing,
        # alone, is an error for the owner; with words after it ("/tmp is full") it is a message
        # like any other, and so is every such word on a chat platform, which has commands of its
        # own.
        loaded: str | None = None
        word = slash.command_word(user_text) if speaker and not label and self.skills else None
        if word is not None:
            skill = slash.find(self.skills, word)
            text = slash.block(skill) if skill is not None else None
            if text is not None and skill is not None:
                loaded = skill.name
                preface = [{"type": "text", "text": text}, *(preface or [])]
            elif speaker == "owner" and user_text.strip() == f"/{word}":
                yield TurnError(t("error.unknown_command", name=word))
                return
        attached = list(attachments or [])
        if not images and any(b.get("kind") == "image" for b in attached):
            # before anything is stored: the person can pick another model and send again
            yield TurnError(t("error.no_images", model=session.model))
            return
        # what memory, titles and search see of the files: their names (and of a tapped step,
        # its label)
        typed = label or user_text
        said = "\n".join([typed.strip(), *(describe(b) for b in attached)]).strip()

        # Memory recall starts now and runs beside everything below. It has its own deadline,
        # so it can never hold the answer back for longer than that.
        recall: asyncio.Task[Any] | None = None
        recall_started = time.monotonic()
        if auto_memory and self.memory is not None and self.memory.settings.recall_timeout_ms > 0:
            earlier = store.context(session_id)
            first = not earlier
            recall = asyncio.create_task(
                self.memory.recall_for_turn(
                    said, session_id=session_id, first=first, previous=previous_answer(earlier)
                )
            )
            recall.add_done_callback(lambda task: task.cancelled() or task.exception())

        # Compaction is the only thing that may change earlier context, and it happens between
        # requests: here, before the new message, and below, once a tool round is complete.
        compacted = await self._compact(session, voice)
        if compacted:
            yield _compacted(compacted)

        if loaded:
            yield SkillLoaded(loaded)
        messages, marked, writers = self._context(session_id, voice)
        # the conversation held a hand-over (it is, or was, in Auto): a model without the tool
        # is never sent the fast model's hand-over steps
        handed_before = plan is not None or auto_rules.has_hand_over(messages)

        def append(
            role: str,
            content: list[dict[str, Any]],
            speaker: str | None = None,
            said: str | None = None,
            meta: dict[str, Any] | None = None,
        ) -> int:
            messages.append({"role": role, "content": content})
            writers.append(str((meta or {}).get("model") or ""))
            return store.add_message(
                session_id, role, content, speaker=speaker, said=said, meta=meta
            )

        dangling = open_tool_calls(messages)
        if dangling:
            append("user", [_result_block(c, ToolResult(INTERRUPTED, True)) for c in dangling])
        if not messages and not session.title:
            names = ", ".join(str(b.get("name")) for b in attached)
            auto_title = title_from_text(typed if typed.strip() else names)
            store.set_title(session_id, auto_title)
            if titles.wanted(self.config.titles.model, session, speaker):
                self._name_later(session_id, said, auto_title)

        work_dir = cwd or (Path(session.cwd) if session.cwd else Path.cwd())
        context = ToolContext(
            cwd=work_dir,
            web=self.config.web,
            session_id=session_id,
            store=store,
            interactive=self.interactive,
            processes=self.processes,
            agent=self,
            state={"tainted": tainted or _has_outside_content(messages, attached)},
        )
        if voice:
            context.state["voice"] = True  # delegate: the child runs on the chat's model
        if role:
            context.state["auto"] = role  # a hand_over call that does not hand over is answered
        if read_only:
            context.state["read_only"] = True  # gary/agent/voice.py, and the terminal
        if shared is not None and shared.get("changes") is not None:
            context.state["changes"] = shared["changes"]
        # The system prompt is written once per session and reused word for word. Changing it
        # later (a new date, another directory, a new skill) would break the prompt cache, and
        # the Anthropic API rejects thinking blocks made under a different system prompt.
        system = session.system_prompt
        user_content: list[dict[str, Any]] = []
        if user_text.strip() or not attached:
            user_content.append({"type": "text", "text": user_text})
        user_content += attached
        user_content[:0] = [dict(block) for block in preface or []]
        if system is None:
            found = await asyncio.to_thread(project.load, work_dir)
            lessons = self._lessons(session)
            limited = self.config.agent(self.agent_id).tools is not None
            system = build_system_prompt(
                cwd=work_dir,
                learn=self.tools.get("learn") is not None,
                suggest=self.tools.get(SUGGEST_TOOL) is not None,
                tools=set(self.tools.names()) if limited else None,
                sections=[
                    *self.prompt_sections,
                    *self._persona(),
                    learned.prompt_section(lessons),
                    project.section(found),
                ],
            )
            store.set_system_prompt(session_id, system)
            store.set_cwd(session_id, str(work_dir))
            if found:
                store.add_context_files(
                    session_id, [{"path": str(f.path), "where": "system"} for f in found]
                )
                yield ProjectContext([project.shown(f.path) for f in found], "system")
        elif str(work_dir) != session.cwd:
            store.set_cwd(session_id, str(work_dir))
            # The new directory's instructions go into this message, never the system prompt.
            known = {entry.get("path", "") for entry in session.context_files or []}
            found = await asyncio.to_thread(project.load, work_dir, skip=known)
            if found:
                user_content.insert(
                    0, {"type": "text", "text": project.section(found, intro=project.CHANGED)}
                )
                store.add_context_files(
                    session_id, [{"path": str(f.path), "where": "message"} for f in found]
                )
            user_content.insert(
                0, {"type": "text", "text": f"[The working directory is now {work_dir}]"}
            )
            if found:
                yield ProjectContext([project.shown(f.path) for f in found], "message")
        # memories a spoken turn of this session found too late for itself come first (below)
        kept = self._late_memory.pop(session_id, None) if auto_memory else None
        if kept is not None:
            user_content.append({"type": "text", "text": kept[0]})
            yield kept[1]
        late: asyncio.Task[Any] | None = None  # a spoken turn's recall, still running
        if recall is not None and voice:
            # A spoken turn waits about a second for memory, the first message included: what
            # comes later goes into the turn's next request, or into the next turn.
            waited = time.monotonic() - recall_started
            await asyncio.wait({recall}, timeout=max(0.0, VOICE_RECALL_SECONDS - waited))
            if not recall.done():
                late, recall = recall, None
        if recall is not None:
            try:
                recalled = await recall
            except BaseException:
                recall.cancel()
                raise
            block, event = self._recalled(session_id, said, recalled)
            if block:
                # Added to the new message, so nothing already sent to the model changes.
                user_content.append({"type": "text", "text": block})
            yield event
        # Background processes that ended since the last turn, and that nobody told the model
        # about yet, come first.
        user_content[:0] = self._notes(session_id)
        # what the human typed, exactly, kept apart from everything added above (a tapped
        # step: the label they chose, never the model's prompt behind it)
        if label:
            meta = {**(meta or {}), "label": label}
        if loaded:
            # the label is what a client draws for this message: the words typed, not the skill
            meta = {**(meta or {}), "label": user_text.strip(), "skills": [loaded]}
        if voice:
            # spoken (never the notes themselves), with the language it was heard in
            meta = {**(meta or {}), "voice": True, **({"language": language} if language else {})}
        if plan is not None and route:
            # the owner chose who answers this one (an "again" message: the smart model, again)
            again = route == auto_rules.AGAIN
            meta = {
                **(meta or {}),
                "route": auto_rules.SMART if again else route,
                **({"again": True} if again else {}),
            }
        opened = append(
            "user", user_content, speaker=speaker, said=typed if speaker else None, meta=meta
        )
        if voice:
            marked[len(messages) - 1] = language
            if shared is not None:
                shared["spoken_from"] = opened  # the turn's own messages start here
        specs = self.tools.specs()
        thinking_reset = False
        # The models to try, in order: the session's own (a spoken turn's: the voice model),
        # then the agent's fallback list. A fallback that answered keeps the rest of the turn;
        # the next turn starts over. The fast model of an Auto turn falls back to the smart one
        # first.
        fallback = list(self.config.agent(self.agent_id).fallback)
        chain = [first_spec]
        if role == auto_rules.FAST and plan is not None:
            chain.append(plan.smart)
        chain += [m for m in fallback if m not in chain]
        spec = chain.pop(0)
        # each model role's share of an Auto turn, and why it moved to the smart model
        tally = {auto_rules.FAST: UsageTotals(), auto_rules.SMART: UsageTotals()}
        handed_why = ""
        turn_clock = time.monotonic()
        # Whether the owner has words from Gary after the last tool that did something: a turn
        # that ends without them (its reply went into thinking, or it called only suggest) is
        # asked once for its answer, so it never just stops.
        answered = False
        nudged = False
        # A turn that goes in circles is told, and then ended (gary/agent/progress.py). When it
        # is ended, one more request asks for its answer, with no tool run after it.
        progress = self.config.progress
        watch = (
            ProgressWatch(progress.nudge_after, progress.stop_after) if progress.enabled else None
        )
        stopping = False

        try:
            for _ in range(self.config.max_steps):
                attempt = 0
                yield StepStarted(spec)
                while True:
                    started = time.monotonic()
                    first_token: float | None = None
                    text_parts: list[str] = []
                    final: wire.Completed | None = None
                    try:
                        async for item in provider.stream(
                            model=model,
                            system=system,
                            messages=fold_notes(
                                self.uploads.expand_for_model(
                                    session_id,
                                    self._sent(
                                        messages,
                                        writers,
                                        spec,
                                        plan=plan,
                                        role=role,
                                        decide=role == auto_rules.FAST and route != auto_rules.FAST,
                                        handed_before=handed_before,
                                        voice=voice,
                                        read_only=read_only,
                                        foreign=spec != session.model,
                                        marked=marked,
                                    ),
                                    images=images,
                                    pdfs=pdfs,
                                )
                            ),
                            tools=[*specs, auto_rules.HAND_OVER_SPEC]
                            if role == auto_rules.FAST
                            else specs,
                            max_tokens=self.config.max_tokens,
                            effort=effort,
                        ):
                            if isinstance(item, wire.Completed):
                                final = item
                                continue
                            if first_token is None:
                                first_token = time.monotonic()
                            if isinstance(item, wire.TextDelta):
                                text_parts.append(item.text)
                                yield TextDelta(item.text)
                            elif isinstance(item, wire.ToolUseStarted) and item.name in EARLY_TOOLS:
                                yield ToolWriting(item.id, item.name)
                    except wire.ProviderError as exc:
                        if (
                            isinstance(exc, wire.ThinkingRejected)
                            and not thinking_reset
                            and not text_parts
                        ):
                            # The history no longer matches what the thinking blocks were made in,
                            # for example after an upgrade changed the tool list, or after a
                            # fallback to another model. Drop them once and retry.
                            thinking_reset = True
                            store.strip_thinking(session_id)
                            fresh, marked, writers[:] = self._context(session_id, voice)
                            messages[:] = fresh
                            continue
                        if text_parts or not wire.retryable(exc):
                            # Text the user saw is kept and the turn ends, as it always did.
                            self._keep_partial(append, text_parts, spec)
                            yield TurnError(str(exc))
                            return
                        wait = self._retry_wait(exc, attempt)
                        if wait is not None:
                            attempt += 1
                            yield Retrying(wait, attempt, RETRIES, spec, str(exc))
                            await _wait(wait)
                            continue
                        switched = None
                        while chain and switched is None:
                            candidate = chain.pop(0)
                            try:
                                switched = (
                                    candidate,
                                    *self.providers.resolve(candidate),
                                    *self.providers.media_support(candidate),
                                )
                            except ConfigError:
                                continue  # a fallback that is not set up is skipped
                        if switched is None:
                            yield TurnError(str(exc))
                            return
                        yield ModelFallback(spec, switched[0], str(exc))
                        spec, provider, model, images, pdfs = switched
                        if plan is not None and role == auto_rules.FAST and spec == plan.smart:
                            # the fast model kept failing: the smart model takes the turn over
                            role, handed_why, effort = (
                                auto_rules.SMART,
                                auto_rules.FAILED,
                                (plan.smart_effort),
                            )
                            context.state["auto"] = role
                        yield StepStarted(spec)
                        attempt = 0
                        continue
                    except BaseException:
                        # Ctrl+C, or the frontend stopped listening: keep what the user already saw.
                        self._keep_partial(append, text_parts, spec)
                        raise
                    break

                if final is None:
                    self._keep_partial(append, text_parts, spec)
                    yield TurnError(t("error.no_completion"))
                    return

                if voice and spec != session.model and shared is not None:
                    shared["foreign"] = True  # its thinking is taken out when the turn ends
                total_ms = int((time.monotonic() - started) * 1000)
                first_ms = None if first_token is None else int((first_token - started) * 1000)
                # A spoken turn ends with its answer: next steps after it are buttons nobody taps
                # while talking, and the model would be asked again only for them.
                ends_spoken = voice and not stopping and _answer_then_steps(final)
                kept = _without_steps(final.content) if ends_spoken else final.content
                if stopping:
                    # The last step of a turn that made no progress: what it found, then why it
                    # ended. Its calls never run, so they are not kept (nothing answers them).
                    notice = t("error.no_progress")
                    kept = [b for b in final.content if b.get("type") != "tool_use"]
                    kept.append({"type": "text", "text": notice})
                if kept:
                    append(
                        "assistant",
                        kept,
                        meta={"model": spec},  # what wrote it: a client names it over the answer
                    )
                if role:
                    tally[role] = _added(tally[role], final.usage)
                store.record_usage(
                    session_id=session_id,
                    model=spec,
                    input_tokens=final.usage.input_tokens,
                    output_tokens=final.usage.output_tokens,
                    cache_read_tokens=final.usage.cache_read_tokens,
                    cache_write_tokens=final.usage.cache_write_tokens,
                    first_token_ms=first_ms,
                    total_ms=total_ms,
                )
                yield StepUsage(final.usage, final.model, first_ms, total_ms)

                if stopping:
                    # as visible as the step limit: the same error everywhere, the same notice
                    # in the history, and "continue" goes on from a valid history
                    yield TurnError(notice)
                    return

                if final.stop_reason == wire.PAUSE_TURN:
                    continue

                if ends_spoken:
                    answer = _text_of(final.content)
                    if auto_memory and self.memory is not None:
                        self.memory.retain_turn(session_id, said, answer)  # in the background
                    if shared is not None:
                        shared["answer"] = answer
                    yield TurnDone(wire.END_TURN, final.detail)
                    return

                calls = [b for b in final.content if b.get("type") == "tool_use"]
                has_text = any(
                    b.get("type") == "text" and str(b.get("text") or "").strip()
                    for b in final.content
                )
                if any(c.get("name") not in QUIET_TOOLS for c in calls):
                    answered = False  # words before real tool calls are narration, not the answer
                elif has_text:
                    answered = True
                if not calls and not answered and final.stop_reason == wire.END_TURN:
                    # An empty reply is asked too: after a tool result a model sometimes ends with
                    # nothing at all, even though it has more to say.
                    if nudged:
                        # still nothing to say: the chat says so, it does not just stop
                        notice = t("error.no_completion")
                        append("assistant", [{"type": "text", "text": notice}])
                        yield TurnError(notice)
                        return
                    nudged = True
                    append(
                        "user",
                        [{"type": "text", "text": t("nudge.no_answer")}],
                        meta={"auto": NO_ANSWER},
                    )
                    continue
                if final.stop_reason == wire.REFUSAL or not calls:
                    if calls:  # a refusal can cut a tool call off; it must still get an answer
                        append("user", [_result_block(c, ToolResult(NOT_RUN, True)) for c in calls])
                    elif (
                        auto_memory
                        and self.memory is not None
                        and final.stop_reason != wire.REFUSAL
                    ):
                        answer = "\n".join(
                            b.get("text", "") for b in final.content if b.get("type") == "text"
                        )
                        self.memory.retain_turn(session_id, said, answer)  # in the background
                    if shared is not None:
                        shared["answer"] = "\n".join(
                            b.get("text", "") for b in final.content if b.get("type") == "text"
                        )
                        if SUGGESTED in context.state:
                            shared[SUGGESTED] = context.state[SUGGESTED]
                    yield TurnDone(final.stop_reason, final.detail)
                    return

                if (
                    plan is not None
                    and role == auto_rules.FAST
                    and route != auto_rules.FAST
                    and any(c.get("name") == auto_rules.HAND_OVER for c in calls)
                ):
                    # The fast model hands the turn over: what it did so far stays, the other
                    # calls of this step are not run, and the smart model goes on from here.
                    reason = next(
                        str((c.get("input") or {}).get("reason") or "")
                        for c in calls
                        if c.get("name") == auto_rules.HAND_OVER
                    )
                    reason = " ".join(reason.split())[:200]
                    blocks = []
                    for call in calls:
                        handing = call.get("name") == auto_rules.HAND_OVER
                        said_back = t("auto.handed") if handing else t("auto.not_run")
                        summary = reason if handing else ""
                        yield ToolStarted(call["id"], call.get("name", ""), summary)
                        blocks.append(_result_block(call, ToolResult(said_back, not handing)))
                        yield ToolFinished(
                            call["id"], call.get("name", ""), not handing, 0.0, said_back
                        )
                    append("user", blocks)
                    yield HandedOver(spec, plan.smart, reason)
                    role, handed_why = auto_rules.SMART, auto_rules.DECIDED
                    effort = plan.smart_effort
                    context.state["auto"] = role
                    spec = plan.smart
                    provider, model = self.providers.resolve(spec)
                    images, pdfs = self.providers.media_support(spec)
                    chain = [m for m in fallback if m != spec]
                    answered = False
                    if watch is not None:
                        watch.forget()  # the smart model reading again is not going in circles
                    continue

                cut_off = final.stop_reason == wire.MAX_TOKENS
                results: dict[str, dict[str, Any]] = {}
                outputs: dict[str, ToolResult] = {}
                try:
                    for batch in self._batches(calls, cut_off):
                        if len(batch) == 1:
                            async for event in self._run_call(
                                batch[0], context, results, cut_off, outputs
                            ):
                                yield event
                        else:
                            async for event in self._run_together(batch, context, results, outputs):
                                yield event
                except BaseException:
                    append("user", self._in_order(calls, results))
                    raise
                # A background process that ended meanwhile is told about with the results, and
                # memories a spoken turn's recall found after its first request.
                extra = self._notes(session_id)
                if late is not None and late.done():
                    block, event = self._late_recall(session_id, said, late)
                    late = None
                    if event is not None:
                        yield event
                    if block:
                        extra.append({"type": "text", "text": block})
                round_meta: dict[str, Any] | None = None
                verdict = self._progress(watch, calls, outputs)
                if verdict:
                    # with the results, where the model reads them (``fold_notes``); hidden by
                    # the clients, which still show the results themselves
                    note = (
                        t("nudge.stop_now")
                        if verdict == STOP
                        else t("nudge.no_progress", count=watch.repeats if watch else 0)
                    )
                    extra.append({"type": "text", "text": note})
                    round_meta = {"auto": NO_PROGRESS}
                    stopping = verdict == STOP
                append("user", self._in_order(calls, results) + extra, meta=round_meta)

                # Inside a long turn as well: the turn's older rounds go into the summary, its
                # opening message is kept as it is, and the turn goes on.
                compacted = await self._compact(session, voice, turn_id=opened)
                if compacted:
                    yield _compacted(compacted)
                    fresh, marked, writers[:] = self._context(session_id, voice)
                    messages[:] = fresh
                    if watch is not None:
                        watch.forget()  # what it read before may be gone from the context

            # Kept in the history, so a reopened chat says why the turn ended, and "continue" goes
            # on from a valid history: the last thing stored is the answer to every tool call.
            notice = t("error.max_steps", steps=self.config.max_steps)
            append("assistant", [{"type": "text", "text": notice}])
            yield TurnError(notice)
        finally:
            if late is not None:
                self._keep_late(session_id, said, late)
            if plan is not None:
                moved = started_on == auto_rules.FAST and role == auto_rules.SMART
                store.record_auto_turn(
                    session_id=session_id,
                    route=auto_rules.HANDED if moved else started_on,
                    reason=handed_why if moved else why,
                    fast_model=plan.fast,
                    smart_model=plan.smart,
                    fast=tally[auto_rules.FAST],
                    smart=tally[auto_rules.SMART],
                    ms=int((time.monotonic() - turn_clock) * 1000),
                )

    @staticmethod
    def _progress(
        watch: ProgressWatch | None,
        calls: list[dict[str, Any]],
        outputs: dict[str, ToolResult],
    ) -> str:
        """The round's results, in the model's order, to the progress watch: "" (go on),
        NUDGE or STOP. A call that never ran (interrupted, cut off) is not counted."""
        if watch is None:
            return ""
        for call in calls:
            result = outputs.get(call["id"])
            if result is not None:
                name, args = call.get("name", ""), call.get("input")
                watch.observe(name, args, result.output, result.is_error, result.attachments)
        verdict = watch.verdict()
        return verdict if verdict in (NUDGE, STOP) else ""

    def _recalled(self, session_id: str, said: str, recalled: Any) -> tuple[str | None, Event]:
        """A finished recall, noted in the store: the block for the message, and its event."""
        store = self.store
        block = recalled.block
        tokens = estimate_tokens([[{"type": "text", "text": block}]]) if block else 0
        store.record_recall(
            session_id=session_id,
            ms=recalled.ms,
            results=len(recalled.memories),
            outcome=recalled.outcome,
            tokens=tokens,
        )
        gate = recalled.gate
        if gate is not None:
            store.record_gate(
                session_id=session_id,
                excerpt=said,
                decision=gate.decision,
                score=gate.score,
                ms=gate.ms,
                provider=gate.provider,
                error=gate.error,
            )
        event = MemoryRecalled(
            recalled.ms,
            len(recalled.memories),
            recalled.outcome,
            bank=self.memory.settings.bank,
            ids=[m.id for m in recalled.memories if m.id],
            memories=[m.wire() for m in recalled.memories],
            tokens=tokens,
            skipped=gate is not None and gate.skip,
            score=gate.score if gate is not None else None,
        )
        return block, event

    def _late_recall(
        self, session_id: str, said: str, late: asyncio.Task[Any]
    ) -> tuple[str | None, Event | None]:
        """A spoken turn's recall that finished after its first request."""
        if late.cancelled() or late.exception() is not None:
            return None, None
        return self._recalled(session_id, said, late.result())

    def _keep_late(self, session_id: str, said: str, late: asyncio.Task[Any]) -> None:
        """The spoken turn is over and its recall was not used. Finished: what it found waits
        for the session's next turn. Still searching: it is stopped here; the search itself goes
        on in the memory manager, whose next recall for this session takes it when its own is
        late."""
        if not late.done():
            late.cancel()
            return
        block, event = self._late_recall(session_id, said, late)
        if block and event is not None:
            self._late_memory[session_id] = (block, event)
            while len(self._late_memory) > LATE_KEPT:
                self._late_memory.pop(next(iter(self._late_memory)))

    async def _compact(
        self, session: Session, voice: bool, *, turn_id: int | None = None
    ) -> CompactionResult | None:
        """Compact when it is due. A spoken turn never waits for a summary: it leaves the
        compaction to the next typed turn, and only when the session is so full that its next
        request may not fit does it trim old tool output, which needs no model call."""
        compressor = self.compressor
        # as stored now: the turn's own system prompt counts in what compaction cannot shrink
        session = self.store.get_session(session.id) or session
        if not voice:
            if not compressor.should_compact(session):
                return None
            return await compressor.compact(session, turn_id=turn_id)
        if not compressor.past_hard_limit(session):
            return None
        return await compressor.compact(session, turn_id=turn_id, summarize=False)

    def _context(
        self, session_id: str, voice: bool
    ) -> tuple[list[dict[str, Any]], dict[int, str], list[str]]:
        """What the model is sent; (in a spoken turn) the positions in it of the messages the
        person spoke, with the language each was heard in (see ``spoken``); and the model that
        wrote each message ("" when not kept), for an Auto chat (see ``auto.view``)."""
        rows = self.store.context_rows(session_id)
        voiced = self.store.spoken_languages(session_id) if voice else {}
        messages = [{"role": row.role, "content": row.content} for row in rows]
        marked = {
            i: voiced[row.id]
            for i, row in enumerate(rows)
            if row.id is not None and row.id in voiced
        }
        return messages, marked, [row.model for row in rows]

    @staticmethod
    def _sent(
        messages: list[dict[str, Any]],
        writers: list[str],
        spec: str,
        *,
        plan: auto_rules.Models | None,
        role: str,
        decide: bool,
        handed_before: bool,
        voice: bool,
        read_only: bool,
        foreign: bool,
        marked: dict[int, str],
    ) -> list[dict[str, Any]]:
        """The conversation as ``spec`` gets it: a spoken turn's notes (``spoken``); in an Auto
        turn each model's own view (``auto.view``); and a model without the ``hand_over`` tool
        never gets the fast model's hand-over steps."""
        if voice:
            sent = spoken(messages, read_only=read_only, foreign=foreign, marked=marked)
            return auto_rules.without_hand_overs(sent) if handed_before else sent
        if plan is not None:
            return auto_rules.view(
                messages,
                writers,
                spec,
                smart=plan.smart,
                hand_overs=role == auto_rules.FAST,
                decide=decide,
            )
        return auto_rules.without_hand_overs(messages) if handed_before else messages

    def _notes(self, session_id: str) -> list[dict[str, Any]]:
        if self.processes is None:
            return []
        return [{"type": "text", "text": n.text} for n in self.processes.take_notes(session_id)]

    @staticmethod
    def _retry_wait(exc: wire.ProviderError, attempt: int) -> float | None:
        """Seconds to wait before trying again, or None when it is time to stop trying."""
        if attempt >= RETRIES:
            return None
        if exc.retry_after is not None:
            if exc.retry_after > MAX_WAIT:
                return None
            return max(exc.retry_after, 0.5)
        return RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]

    @staticmethod
    def _in_order(
        calls: list[dict[str, Any]], results: dict[str, dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """The results in the order the model made the calls; a call without one was cut
        short by an interrupt."""
        return [
            results.get(call["id"]) or _result_block(call, ToolResult(INTERRUPTED, True))
            for call in calls
        ]

    def _batches(self, calls: list[dict[str, Any]], cut_off: bool) -> list[list[dict[str, Any]]]:
        """Split the calls into runs: neighbouring calls that only read go together and run at
        the same time; every other call is a run of its own, in the model's order."""
        batches: list[list[dict[str, Any]]] = []
        reading = False  # the last run is one of calls that only read
        for call in calls:
            safe = not cut_off and self._parallel_safe(call)
            if safe and reading:
                batches[-1].append(call)
            else:
                batches.append([call])
            reading = safe
        return batches

    def _parallel_safe(self, call: dict[str, Any]) -> bool:
        """A call that only reads, has valid input and needs no approval."""
        tool = self.tools.get(call.get("name", ""))
        args = call.get("input")
        if tool is None or not isinstance(args, dict) or validate_input(tool.input_schema, args):
            return False
        if not tool.reads_only(args):
            return False
        try:
            summary = tool.summarize(args)
        except Exception:
            return False
        return self.policy.check(tool.name, summary) is None

    async def _run_together(
        self,
        calls: list[dict[str, Any]],
        context: ToolContext,
        results: dict[str, dict[str, Any]],
        outputs: dict[str, ToolResult] | None = None,
    ) -> AsyncIterator[Event]:
        """Run calls that only read at the same time (MAX_PARALLEL at once). Their events come
        as they happen, so a call can finish before one that started earlier."""
        queue: asyncio.Queue[Event | None] = asyncio.Queue()
        gate = asyncio.Semaphore(MAX_PARALLEL)

        async def one(call: dict[str, Any]) -> None:
            try:
                async with gate:
                    async for event in self._run_call(call, context, results, False, outputs):
                        queue.put_nowait(event)
            finally:
                queue.put_nowait(None)

        tasks = [asyncio.create_task(one(call)) for call in calls]
        try:
            left = len(tasks)
            while left:
                event = await queue.get()
                if event is None:
                    left -= 1
                else:
                    yield event
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _run_call(
        self,
        call: dict[str, Any],
        context: ToolContext,
        results: dict[str, dict[str, Any]],
        cut_off: bool,
        outputs: dict[str, ToolResult] | None = None,
    ) -> AsyncIterator[Event]:
        """Run one tool call. Its result is put in ``results`` (by call id) before the final
        event, and the tool's own result in ``outputs`` (for the progress watch)."""
        name, args = call["name"], call.get("input")
        tool = self.tools.get(name)
        started = time.monotonic()

        result: ToolResult | None = None
        if cut_off:
            result = ToolResult(CUT_OFF, True)
        elif tool is None and name == auto_rules.HAND_OVER:
            # a hand_over that does not hand over: the owner said "stay fast", or the smart model
            # (which does not have the tool) called it anyway
            answer = (
                t("auto.answer_yourself")
                if context.state.get("auto") == auto_rules.FAST
                else t("auto.smart_already")
            )
            result = ToolResult(answer, True)
        elif tool is None:
            known = ", ".join(self.tools.names())
            result = ToolResult(f"Unknown tool '{name}'. Available tools: {known}.", True)
        else:
            problem = validate_input(tool.input_schema, args)
            if problem:
                result = ToolResult(
                    json.dumps({"INVALID_INPUT": problem, "received": args}, ensure_ascii=False),
                    True,
                )

        summary = tool.summarize(args) if tool and result is None else ""
        yield ToolStarted(call["id"], name, summary)

        trusted: dict[str, Any] | None = None
        ran = False  # the tool itself ran (not refused, cut off or invalid)
        if result is None:
            assert tool is not None
            reason = self.policy.check(name, summary)
            refused = voice_rules.refusal(tool, args) if context.state.get("read_only") else None
            if refused is None and reason and context.state.get("read_only"):
                # a command that needs an approval cannot be one that only reads: asking the
                # person to approve what the kernel would then stop helps nobody
                refused = t("voice.refused", what=t("voice.refused_approval"))
            if refused is not None:
                # a read-only spoken turn: never run, never asked about (gary/agent/voice.py)
                result = ToolResult(refused, True)
            elif reason and self.policy.mode == DENY:
                result = ToolResult(BLOCKED, True)
            elif self.trust.enabled and (
                is_payment(reason)
                or (
                    not self._owner_allows_all(context)
                    and self._checked(tool, args, reason, context)
                )
            ):
                digest = action_hash(name, args)
                outcome: list[Any] = []
                async for event in self._trust_gate(
                    call, tool, args, summary, reason, context, outcome
                ):
                    yield event
                result, trusted = outcome
                if result is None and action_hash(name, args) != digest:
                    result = ToolResult(CHANGED, True)
            elif reason:
                request = ApprovalNeeded(call["id"], name, summary, reason)
                yield request
                if not await request.wait():
                    result = ToolResult(DENIED, True)
            if result is None:
                tracker = context.state.get("changes")
                if tracker is not None and name in (*review.FILE_TOOLS, review.TERMINAL):
                    # review after build: the repo as it was before this call could change it
                    await asyncio.to_thread(tracker.touch, name, args, context)
                ran = True
                started = time.monotonic()
                # The tool runs as a task, so the events it sends while it runs (a question, a
                # subagent's progress) reach the turn before it is done.
                queue: asyncio.Queue[Event] = asyncio.Queue()
                loop = asyncio.get_running_loop()

                def emit(event: Event) -> None:
                    loop.call_soon_threadsafe(queue.put_nowait, event)

                own = replace(context, emit=emit, call_id=call["id"])
                task = asyncio.ensure_future(self._call(tool, args, own))
                getter: asyncio.Future[Event] | None = None
                try:
                    while not task.done():
                        getter = asyncio.ensure_future(queue.get())
                        await asyncio.wait({task, getter}, return_when=asyncio.FIRST_COMPLETED)
                        if getter.done():
                            yield getter.result()
                        else:
                            getter.cancel()
                        getter = None
                    while not queue.empty():
                        yield queue.get_nowait()
                    result = task.result()
                finally:
                    if getter is not None:
                        getter.cancel()
                    if not task.done():
                        task.cancel()
                        with contextlib.suppress(BaseException):
                            await task

        if (
            ran
            and name == "terminal"
            and not result.source
            and isinstance(args, dict)
            and network.reaches_network(str(args.get("command") or ""))
        ):
            # a command that read another machine printed someone else's words
            result = replace(result, source=f"terminal: {str(args.get('command'))[:120]}")
        results[call["id"]] = _result_block(call, result)
        if outputs is not None:
            outputs[call["id"]] = result
        if result.source:
            context.state["tainted"] = True  # outside content is in the turn from now on
        if name == TODO_TOOL and not result.is_error and context.store is not None:
            yield TodoUpdated(context.store.todos(context.session_id))
        yield ToolFinished(
            call["id"],
            name,
            result.is_error,
            time.monotonic() - started,
            _preview(REDACTOR.redact(result.output)),
            result.memory,
            trusted or result.trust,
            result.artifact if not result.is_error else None,
            result.attachments if name == SEND_FILE_TOOL and not result.is_error else None,
        )

    async def check_step(
        self,
        context: ToolContext,
        *,
        tool: str,
        summary: str,
        action: dict[str, Any],
        payment: bool = False,
        why: str = "",
    ) -> tuple[bool, dict[str, Any] | None, str]:
        """The trust check for one step inside a tool (a computer click, a Vault fill): the
        same check, log and approval card as a whole call, sent through the tool's events.
        Returns (run it, trust info for the row, the reason when not)."""
        session = self.store.get_session(context.session_id)
        call_id = context.call_id or "step"
        if not payment and self._owner_allows_all(context):
            return True, None, ""
        if payment:
            entry = self.store.log_trust(
                session_id=context.session_id,
                call_id=call_id,
                tool=tool,
                action=summary,
                decision="payment",
                reason=why,
            )
            ask = t("trust.payment")
            trusted = None
        else:
            decision = await self.trust.check(
                session_id=context.session_id,
                session_model=session.model if session else self.config.model,
                action=action,
                context={
                    "working_directory": str(context.cwd),
                    "after_outside_content": bool(context.state.get("tainted")),
                    "step": why,
                },
            )
            entry = self.store.log_trust(
                session_id=context.session_id,
                call_id=call_id,
                tool=tool,
                action=summary,
                decision="payment" if decision.payment else decision.decision,
                reason=""
                if decision.allowed
                else decision.reason
                + (f" [{decision.error}]" if decision.error else "")
                + (f" {decision.raw}" if decision.raw else ""),
                quotes=decision.quotes,
                model=decision.model,
                ms=decision.ms,
            )
            if decision.allowed:
                self.store.trust_outcome(entry, "ran")
                return True, decision.wire(), ""
            ask, trusted = decision.reason, None
        if not (context.interactive or self.parent_interactive) or self.policy.mode == DENY:
            self.store.trust_outcome(entry, "blocked")
            return False, None, BLOCKED
        request = ApprovalNeeded(call_id, tool, summary, why or ask, trust_reason=ask)
        context.send(request)
        approved = await request.wait()
        self.store.trust_outcome(entry, "approved" if approved else "denied")
        return approved, trusted, "" if approved else DENIED

    def _owner_allows_all(self, context: ToolContext) -> bool:
        """Approval mode allow with the owner there: nothing asks and nothing goes to the trust
        check, except payments. Work nobody watches (a job) keeps the check, which refuses
        instead of asking."""
        return self.policy.mode == ALLOW and bool(context.interactive or self.parent_interactive)

    def _checked(
        self, tool: Any, args: dict[str, Any], reason: str | None, context: ToolContext
    ) -> bool:
        """Whether this call goes to the trust check (docs/design/security.md §4.1): an MCP
        call that isn't read-only, a command that hit an approval rule, and, once outside
        content is in the turn, every call that isn't read-only."""
        if tool.name in UNCHECKED_TOOLS or tool.reads_only(args):
            return False
        if reason is not None or tool.name == "mcp_call":
            return True
        if isinstance(args, dict) and args.get("secrets"):
            return True  # a Vault secret goes to a command only when the owner asked for it
        return bool(context.state.get("tainted"))

    async def _trust_gate(
        self,
        call: dict[str, Any],
        tool: Any,
        args: dict[str, Any],
        summary: str,
        reason: str | None,
        context: ToolContext,
        outcome: list[Any],
    ) -> AsyncIterator[Event]:
        """Check one call; ``outcome`` gets [result or None to run, trust info for the row].
        Payments are never allowed by the check. Nobody there to ask means: not run."""
        session = self.store.get_session(context.session_id)
        action = _action(tool.name, args, summary)
        if is_payment(reason):
            decision_reason = reason or ""
            entry = self.store.log_trust(
                session_id=context.session_id,
                call_id=call["id"],
                tool=tool.name,
                action=summary,
                decision="payment",
                reason=decision_reason,
            )
            ask_reason = t("trust.payment")
        else:
            decision = await self.trust.check(
                session_id=context.session_id,
                session_model=session.model if session else self.config.model,
                action=action,
                context={
                    "working_directory": str(context.cwd),
                    "after_outside_content": bool(context.state.get("tainted")),
                    "approval_rule": reason or None,
                },
            )
            entry = self.store.log_trust(
                session_id=context.session_id,
                call_id=call["id"],
                tool=tool.name,
                action=summary,
                decision="payment" if decision.payment else decision.decision,
                reason=(
                    ""
                    if decision.allowed
                    else decision.reason
                    + (f" [{decision.error}]" if decision.error else "")
                    + (f" {decision.raw}" if decision.raw else "")
                ),
                quotes=decision.quotes,
                model=decision.model,
                ms=decision.ms,
            )
            if decision.allowed:
                self.store.trust_outcome(entry, "ran")
                outcome[:] = [None, decision.wire()]
                return
            ask_reason = decision.reason
            decision_reason = reason or decision.reason
        if not (context.interactive or self.parent_interactive) or self.policy.mode == DENY:
            self.store.trust_outcome(entry, "blocked")
            outcome[:] = [ToolResult(BLOCKED, True), None]
            return
        request = ApprovalNeeded(
            call["id"], tool.name, summary, decision_reason, trust_reason=ask_reason
        )
        yield request
        approved = await request.wait()
        self.store.trust_outcome(entry, "approved" if approved else "denied")
        outcome[:] = [None if approved else ToolResult(DENIED, True), None]

    @staticmethod
    async def _call(tool: Any, args: dict[str, Any], context: ToolContext) -> ToolResult:
        try:
            return await tool.run(args, context)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # a broken tool must not take the turn down
            return ToolResult(f"The tool failed: {type(exc).__name__}: {exc}", True)

    def _name_later(self, session_id: str, message: str, auto_title: str) -> None:
        """The titles model names the session in the background (gary/agent/titles.py)."""
        titles.spawn(
            titles.name_session(
                store=self.store,
                providers=self.providers,
                spec=self.config.titles.model,
                session_id=session_id,
                message=message,
                auto_title=auto_title,
                on_title=self.on_title,
            )
        )

    def for_child(self, model_config: Config | None = None) -> Agent:
        """The agent a ``delegate`` call runs a subagent with: the same tools except delegate
        and clarify, the same approvals, no memory, and its own step budget."""
        from gary.agent.delegate import CHILD_SECTION, DELEGATE_TOOL
        from gary.learning.tool import LEARN_TOOL
        from gary.tools.clarify import CLARIFY_TOOL

        config = model_config or self.config
        # nobody corrects a subagent, and nobody taps its buttons
        left_out = (DELEGATE_TOOL, CLARIFY_TOOL, LEARN_TOOL, SUGGEST_TOOL)
        tools = ToolRegistry([t for t in self.tools.tools() if t.name not in left_out])
        child = Agent(
            config=replace(config, max_steps=config.delegate.max_steps),
            store=self.store,
            providers=self.providers,
            tools=tools,
            policy=self.policy,
            prompt_sections=[*self.prompt_sections, CHILD_SECTION],
            memory=None,
            agent_id=self.agent_id,
        )
        child.processes = self.processes
        child.interactive = False
        child.parent_interactive = self.interactive or self.parent_interactive
        child.vault = self.vault
        child.computer = self.computer
        return child

    def _lessons(self, session: Any) -> list[learned.Lesson]:
        """The lessons this agent's new session carries (see docs/design/learning.md), noted on
        the session; a top-level session counts as one more showing of each."""
        settings = self.config.learning
        if settings.max_rules <= 0:
            return []
        lessons = learned.LearningStore(self.store.conn).for_prompt(
            self.config.agent(self.agent_id).id,
            max_rules=settings.max_rules,
            max_chars=settings.max_chars,
        )
        if lessons:
            ids = [lesson.id for lesson in lessons]
            self.store.set_lessons(session.id, ids)
            if session.parent_id is None:
                learned.LearningStore(self.store.conn).mark_shown(ids)
        return lessons

    def _persona(self) -> list[str]:
        """The agent's name and own instructions, for a new session's system prompt. Gary
        without a prompt file adds nothing, so his prompt is what it always was."""
        agent = self.config.agent(self.agent_id)
        text = ""
        if agent.prompt:
            path = self.config.home / agent.prompt
            try:
                text = path.read_text(encoding="utf-8").strip()
            except OSError:
                text = ""
        if agent.id == "gary" and agent.name == "Gary" and not text:
            return []
        lines = [f"## Who you are\nIn this Gary your name is {agent.name}."]
        if text:
            lines.append(text)
        return ["\n\n".join(lines)]

    @staticmethod
    def _keep_partial(append: Any, text_parts: list[str], spec: str) -> None:
        text = "".join(text_parts).strip()
        if text:
            append("assistant", [{"type": "text", "text": text}], meta={"model": spec})
