"""Compaction of long sessions, as described under "Compaction of long sessions" in docs/config.md.

When a session passes a share of the model's context window, the middle of the conversation is
replaced by a summary written by a helper model, and large tool results in what is kept are
shortened. The first and last messages stay as they are. The session keeps its id, and the
original messages stay in SQLite, searchable and viewable; only the view that is sent to the
model changes.

The behaviour follows the context compressor in Hermes Agent (MIT, Copyright (c) 2025 Nous
Research): protect head and tail, update the previous summary instead of summarizing it again,
and keep verified facts apart from assumptions. No code is copied.

Pruning is never the whole compaction. Gary used to stop after pruning when that was enough;
then the session was back over the threshold a few turns later and was pruned again, and every
pruning rewrote earlier turns, so the provider's prompt cache was written again from that point
at every one of those turns. Gary now always summarizes down towards
``target_ratio``, which leaves a long run of turns where nothing that was sent before changes.
Pruning on its own is only the fallback when no usable summary comes back.

One thing differs from Hermes because of the Anthropic API: a thinking block is only valid in
the exact conversation that produced it, so rewriting earlier turns invalidates every thinking
block that is kept. Compaction therefore removes thinking blocks from the messages it keeps.
Thinking produced after the compaction is kept as usual.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from gary.config import CompressionConfig, Config, ConfigError
from gary.providers import base as wire
from gary.store import ContextRow, Session, Store, summary_message

CHARS_PER_TOKEN = 4
DEFAULT_WINDOW = 128_000
SUMMARY_MIN_TOKENS = 2_000
SUMMARY_MAX_TOKENS = 12_000

# Tool results longer than this are shortened when they are in the middle of the conversation.
PRUNE_MIN_CHARS = 400
PRUNE_KEEP_CHARS = 200
# The tail is protected by size, not only by count: up to ``protect_last_n`` messages, but no more
# than ``target_ratio`` of the trigger (with this much slack), and never fewer than TAIL_MIN.
# A count alone let a few large tool results keep the tail above the trigger for good.
TAIL_SOFT_CEILING = 1.5
TAIL_MIN = 3
# In the tail, tool results older than the newest few are shortened as well, when they are large.
TAIL_KEEP_TOOL_RESULTS = 6
TAIL_PRUNE_MIN_CHARS = 1_500
# A summary must save at least this much (or a tenth of the trigger, if that is less), or it is
# not worth a model call.
MIN_MIDDLE_TOKENS = 1_000
# What the summarizer sees of each tool result.
RENDER_RESULT_CHARS = 2_000

_THINKING = frozenset({"thinking", "redacted_thinking"})

# Claude models with a 1M-token window. Other Claude models have 200K.
_CLAUDE_1M = (
    "claude-fable-",
    "claude-mythos-",
    "claude-opus-5",
    "claude-opus-4-8",
    "claude-opus-4-7",
    "claude-opus-4-6",
    "claude-sonnet-5",
    "claude-sonnet-4-6",
    "claude-haiku-5",
)

SUMMARIZER_SYSTEM = (
    "You write handoff summaries of long working sessions between a user and an AI agent. "
    "The agent will continue the session with only your summary in place of the turns you "
    "are given, so be specific: keep file paths, commands, identifiers, numbers and error "
    "messages exactly as written. Write in the language the user writes in."
)

SUMMARY_TEMPLATE = """\
## Goal
[What the user is trying to get done]

## Constraints and preferences
[What the user asked for or ruled out, and decisions that still apply]

## Progress
### Done
[Finished work: files, commands run, results]
### In progress
[Work that was underway]
### Blocked
[Problems that stopped something, and what was tried]

## Key decisions
[Decisions made and why]

## Relevant files
[Files read, changed or created, with a short note on each]

## Verified
[Facts that were confirmed by a tool result or by the user. Say how each was confirmed.]

## Unverified / working hypotheses
[UNVERIFIED: <claim> - <what it is based on>, one per line]

## Next steps
[What should happen next]

## Critical context
[Exact values, error messages and configuration details that will be needed again]"""

SUMMARY_RULES = (
    "Rules:\n"
    "- Never restate a guess, suspicion or untested inference as a fact. Put it under "
    '"Unverified / working hypotheses".\n'
    '- Only list something under "Verified" if a tool result or the user confirmed it.\n'
    "- Quote what the user asked for in their own words where it matters.\n"
    "- Do not address the user and do not continue the conversation. Output the summary only."
)


@dataclass(frozen=True)
class CompactionResult:
    tokens_before: int
    tokens_after: int
    summarized: bool
    attempts: int
    messages_before: int
    messages_after: int


@dataclass(frozen=True)
class Plan:
    head: list[ContextRow]
    middle: list[ContextRow]
    tail: list[ContextRow]


def context_window(model_spec: str, config: CompressionConfig) -> int:
    """The model's context window in tokens: the config override, a known model, or a default."""
    if config.context_window:
        return config.context_window
    name = model_spec.rsplit("/", 1)[-1]
    if name.startswith("claude-"):
        return 1_000_000 if name.startswith(_CLAUDE_1M) else 200_000
    return DEFAULT_WINDOW


def estimate_tokens(contents: list[list[dict[str, Any]]]) -> int:
    """A rough size. Only used to compare before and after, scaled by the provider's real count.

    An attachment is stored as a small reference, so it counts by what it becomes for the
    model (a fixed amount for an image, by size for a PDF or a text file).
    """
    from gary.attachments import estimate_tokens as attachment_tokens

    chars = 0
    extra = 0
    for content in contents:
        chars += len(json.dumps(content, ensure_ascii=False))
        for block in content:
            if isinstance(block, dict) and block.get("type") == "attachment":
                extra += attachment_tokens(block)
    return chars // CHARS_PER_TOKEN + extra


def _has(row: ContextRow, kind: str) -> bool:
    return any(block.get("type") == kind for block in row.content)


def _is_user_text(row: ContextRow) -> bool:
    return row.role == "user" and any(
        block.get("type") == "text" and block.get("text", "").strip() for block in row.content
    )


def plan(
    rows: list[ContextRow],
    config: CompressionConfig,
    *,
    tail_tokens: int | None = None,
    measure: Callable[[ContextRow], int] | None = None,
) -> Plan | None:
    """Split the conversation into a protected head, a middle to compact and a protected tail.

    The tail is at most ``protect_last_n`` messages. With ``tail_tokens`` it also stops growing
    once it would pass that size (with some slack), as long as it has ``TAIL_MIN`` messages. A
    tool call and its result are never separated, and the tail always holds at least one message
    the user wrote. Returns None when there is nothing between head and tail.
    """
    originals = [row for row in rows if row.id is not None]
    head_end = min(config.protect_first_n, len(originals))
    while head_end < len(originals) and _has(originals[head_end], "tool_result"):
        head_end += 1

    tail_start = max(head_end, len(originals) - config.protect_last_n)
    if tail_tokens is not None:
        size = measure or (lambda row: estimate_tokens([row.content]))
        ceiling = int(tail_tokens * TAIL_SOFT_CEILING)
        start, used = len(originals), 0
        while start > tail_start:
            cost = size(originals[start - 1])
            if len(originals) - start >= TAIL_MIN and used + cost > ceiling:
                break
            used += cost
            start -= 1
        tail_start = start
    while tail_start > head_end and not any(_is_user_text(r) for r in originals[tail_start:]):
        tail_start -= 1
    while tail_start > head_end and _has(originals[tail_start], "tool_result"):
        tail_start -= 1

    if tail_start <= head_end or tail_start >= len(originals):
        return None
    return Plan(originals[:head_end], originals[head_end:tail_start], originals[tail_start:])


def strip_thinking(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept = [block for block in content if block.get("type") not in _THINKING]
    if kept or not content:
        return kept
    return [{"type": "text", "text": "[reasoning left out by context compaction]"}]


def prune_tool_results(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Shorten large tool results. The start is kept, since it usually says what the output was."""
    out = []
    for block in content:
        text = block.get("content")
        if (
            block.get("type") == "tool_result"
            and isinstance(text, str)
            and len(text) > PRUNE_MIN_CHARS
        ):
            cleared = len(text) - PRUNE_KEEP_CHARS
            block = {
                **block,
                "content": f"{text[:PRUNE_KEEP_CHARS]}\n[... {cleared} characters of old tool "
                "output cleared to save context space ...]",
            }
        out.append(block)
    return out


def prune_old_tail_results(contents: list[list[dict[str, Any]]]) -> list[list[dict[str, Any]]]:
    """Shorten large tool results in the tail, except in the newest ``TAIL_KEEP_TOOL_RESULTS``.

    One turn can read many large files, and the tail must hold that whole turn because it holds
    the user's latest message. Without this, such a tail alone can stay above the trigger.
    """
    with_results = [
        i
        for i, content in enumerate(contents)
        if any(block.get("type") == "tool_result" for block in content)
    ]
    keep = set(with_results[-TAIL_KEEP_TOOL_RESULTS:])
    out = []
    for i, content in enumerate(contents):
        if i in with_results and i not in keep:
            content = [
                prune_tool_results([block])[0]
                if isinstance(block.get("content"), str)
                and len(block["content"]) > TAIL_PRUNE_MIN_CHARS
                else block
                for block in content
            ]
        out.append(content)
    return out


def render_for_summary(contents: list[tuple[str, list[dict[str, Any]]]]) -> str:
    """The turns to summarize as plain text."""
    lines: list[str] = []
    for role, content in contents:
        for block in content:
            kind = block.get("type")
            if kind == "text" and block.get("text", "").strip():
                lines.append(f"{role.upper()}: {block['text'].strip()}")
            elif kind == "tool_use":
                args = json.dumps(block.get("input", {}), ensure_ascii=False)
                lines.append(f"TOOL CALL {block.get('name', '')}: {args[:RENDER_RESULT_CHARS]}")
            elif kind == "tool_result":
                text = block.get("content", "")
                text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
                status = "TOOL ERROR" if block.get("is_error") else "TOOL RESULT"
                lines.append(f"{status}: {text[:RENDER_RESULT_CHARS]}")
            elif kind == "attachment":
                # the summary names the file; its content stays out (it is still stored)
                what = f"{block.get('kind', 'file')}: {block.get('name', 'file')}"
                lines.append(f"{role.upper()} ATTACHED {what}")
    return "\n\n".join(lines)


TASKS_HEADING = "## Task list (kept by the todo tool)"


def without_tasks(summary: str) -> str:
    """A summary without the task list a compaction put at its end (it is added fresh)."""
    cut = summary.find(TASKS_HEADING)
    return summary[:cut].rstrip() if cut >= 0 else summary


def with_tasks(summary: str, todos: list[dict[str, str]]) -> str:
    """The summary with the session's current task list at the end, so the list outlives the
    turns that wrote it. The list itself is also kept on the session."""
    summary = without_tasks(summary)
    if not todos:
        return summary
    from gary.tools.todo import render

    return f"{summary}\n\n{TASKS_HEADING}\n{render(todos)}"


def build_summary_prompt(
    *,
    previous: str | None,
    turns: str,
    today: date,
    budget_tokens: int,
    todos: list[dict[str, str]] | None = None,
) -> str:
    words = budget_tokens * 3 // 4
    parts = [f"Today's date: {today.isoformat()}", ""]
    if todos:
        from gary.tools.todo import render

        parts += [
            "The agent keeps this task list with its todo tool ([x] done, [>] in progress, "
            '[ ] not started). Use it for "Progress" and "Next steps"; it is added after your '
            "summary as it is, so do not copy it.",
            "",
            "<task_list>",
            render(todos),
            "</task_list>",
            "",
        ]
    if previous:
        parts += [
            "The session has been compacted before. Below is the summary from last time, then "
            "the turns that came after it. Update the summary with the new turns: move finished "
            'work to "Done", add new progress and decisions, and remove what no longer applies. '
            "Do not summarize the old summary from scratch, and do not drop details from it "
            "that still matter.",
            "",
            "<previous_summary>",
            previous,
            "</previous_summary>",
            "",
            "<new_turns>",
            turns,
            "</new_turns>",
        ]
    else:
        parts += [
            "Summarize the turns below.",
            "",
            "<turns>",
            turns,
            "</turns>",
        ]
    parts += [
        "",
        f"Use these sections in this order, and stay under about {words} words. Leave out a "
        'section you have nothing for. Never fill a section with "None", "Ingen" or a '
        "sentence saying there is nothing; a short summary is better than a padded one.",
        "",
        SUMMARY_TEMPLATE,
        "",
        SUMMARY_RULES,
    ]
    return "\n".join(parts)


class Compressor:
    def __init__(
        self,
        config: Config,
        store: Store,
        providers: Any,
        *,
        tool_specs: Callable[[], list[dict[str, Any]]] | None = None,
    ) -> None:
        self.settings = config.compression
        self.store = store
        self.providers = providers
        self.tool_specs = tool_specs

    def fixed_estimate(self, session: Session) -> int:
        """Rough size of what every request carries besides the messages: the system prompt and
        the tool list. Compaction cannot shrink it, so it must be counted on both sides, or the
        session looks smaller after a compaction than it really is."""
        specs = self.tool_specs() if self.tool_specs else []
        return estimate_tokens([[{"text": session.system_prompt or ""}], specs])

    def trigger_tokens(self, model_spec: str) -> int:
        return int(context_window(model_spec, self.settings) * self.settings.threshold)

    def should_compact(self, session: Session) -> bool:
        if not self.settings.enabled:
            return False
        trigger = self.trigger_tokens(session.model)
        if self.store.context_tokens(session.id) < trigger:
            return False
        # If the last compaction did not get below the trigger, wait until the session has grown
        # by a tenth of the trigger instead of trying again at every step.
        last = self.store.latest_compaction(session.id)
        if last and last.tokens_after >= trigger:
            grown = self.store.context_tokens(session.id) - last.tokens_after
            if grown < max(trigger // 10, 1):
                return False
        return True

    async def compact(
        self, session: Session, *, force: bool = False, today: date | None = None
    ) -> CompactionResult | None:
        """Compact the session now. Returns None when there is nothing to compact.

        A compaction summarizes: pruning alone would get under the threshold for a few turns
        only, and each pruning rewrites earlier turns (see the module's header). It is used on
        its own only when the summary fails, gains nothing, or there is too little to summarize.

        ``force`` is the manual ``/compress``: it summarizes even a middle too small to be worth
        it, and is recorded as "manual".
        """
        settings = self.settings
        rows = self.store.context_rows(session.id)
        window = context_window(session.model, settings)
        trigger = int(window * settings.threshold)
        fixed_estimate = self.fixed_estimate(session)
        estimate_before = estimate_tokens([row.content for row in rows]) + fixed_estimate or 1
        tokens_before = self.store.context_tokens(session.id) or estimate_before
        scale = tokens_before / estimate_before

        split = plan(
            rows,
            settings,
            tail_tokens=int(trigger * settings.target_ratio),
            measure=lambda row: int(estimate_tokens([row.content]) * scale),
        )
        if split is None:
            return None
        previous = self.store.latest_compaction(session.id, with_summary=True)
        previous_summary = (
            without_tasks(previous.summary) if previous and previous.summary else None
        )
        todos = self.store.todos(session.id)

        # Everything that is kept loses its thinking blocks, and large tool results in the head
        # and the older part of the tail are shortened; the messages themselves stay. The middle
        # goes to the summarizer as it is (each tool result up to RENDER_RESULT_CHARS); its
        # pruned form is only used when no summary can be had.
        head = [prune_tool_results(strip_thinking(row.content)) for row in split.head]
        whole = [strip_thinking(row.content) for row in split.middle]
        middle = [prune_tool_results(content) for content in whole]
        tail = prune_old_tail_results([strip_thinking(row.content) for row in split.tail])
        overrides = {
            int(row.id or 0): content
            for row, content in zip(
                split.head + split.middle + split.tail, head + middle + tail, strict=True
            )
            if content != row.content
        }
        old_summary = [summary_message(previous_summary)] if previous_summary else []
        cut = {
            "head_last_id": int(split.head[-1].id or 0) if split.head else 0,
            "tail_first_id": int(split.tail[0].id or 0),
        }

        # What pruning alone would give: the fallback when there is no usable summary.
        estimate_pruned = estimate_tokens(head + old_summary + middle + tail) + fixed_estimate
        after_prune = int(estimate_pruned * scale)

        middle_tokens = int(estimate_tokens(old_summary + whole) * scale)
        if not force and middle_tokens < min(MIN_MIDDLE_TOKENS, trigger // 10):
            # A summary of this little cannot save anything worth a model call.
            if after_prune < tokens_before:
                self._record(
                    session, previous, overrides, None, tokens_before, after_prune, 0, "prune"
                )
                return CompactionResult(tokens_before, after_prune, False, 0, len(rows), len(rows))
            return None

        fixed = int((estimate_tokens(head + tail) + fixed_estimate) * scale)
        budget = min(
            max(int(window * settings.target_ratio) - fixed, SUMMARY_MIN_TOKENS),
            SUMMARY_MAX_TOKENS,
            # Never ask for a summary longer than half of what it replaces.
            max(middle_tokens // 2, 1),
        )
        prompt = build_summary_prompt(
            previous=previous_summary,
            turns=render_for_summary(
                [(row.role, content) for row, content in zip(split.middle, whole, strict=True)]
            ),
            today=today or date.today(),
            budget_tokens=budget,
            todos=todos,
        )

        summary: str | None = None
        attempts = 0
        spec = settings.model or session.model
        while summary is None and attempts < settings.max_attempts:
            attempts += 1
            try:
                summary = await self._summarize(session, spec, prompt, budget)
            except (wire.ProviderError, ConfigError):
                continue

        if summary is not None:
            summary = with_tasks(summary, todos)
        if summary is None:
            # The turn goes on with what pruning gave. The row also keeps should_compact from
            # asking for a new summary at every step while the helper model is failing.
            self._record(
                session,
                previous,
                overrides,
                None,
                tokens_before,
                after_prune,
                attempts,
                "summary_failed",
            )
            return CompactionResult(
                tokens_before, after_prune, False, attempts, len(rows), len(rows)
            )

        tokens_after = int(
            (estimate_tokens(head + [summary_message(summary)] + tail) + fixed_estimate) * scale
        )
        if tokens_after >= tokens_before:
            # The summary came out longer than what it replaces. Keep what pruning gave, if it
            # gave anything, and never record a compaction that makes the session larger. (A
            # summary that saves less than pruning would is still taken: it holds more, and it
            # leaves the turns after it alone until the next threshold.)
            gained = after_prune < tokens_before
            self._record(
                session,
                previous,
                overrides if gained else {},
                None,
                tokens_before,
                after_prune if gained else tokens_before,
                attempts,
                "no_gain",
            )
            return CompactionResult(
                tokens_before,
                after_prune if gained else tokens_before,
                False,
                attempts,
                len(rows),
                len(rows),
            )
        keep = {int(row.id or 0) for row in split.head + split.tail}
        self.store.apply_compaction(
            session.id,
            **cut,
            summary=summary,
            overrides={k: v for k, v in overrides.items() if k in keep},
            tokens_before=tokens_before,
            tokens_after=tokens_after,
            attempts=attempts,
            reason="manual" if force else "auto",
        )
        return CompactionResult(
            tokens_before,
            tokens_after,
            True,
            attempts,
            len(rows),
            len(split.head) + 1 + len(split.tail),
        )

    def _record(
        self,
        session: Session,
        previous: Any,
        overrides: dict[int, list[dict[str, Any]]],
        summary: str | None,
        tokens_before: int,
        tokens_after: int,
        attempts: int,
        reason: str,
    ) -> None:
        self.store.apply_compaction(
            session.id,
            head_last_id=previous.head_last_id if previous else 0,
            tail_first_id=previous.tail_first_id if previous else 0,
            summary=summary,
            overrides=overrides,
            tokens_before=tokens_before,
            tokens_after=tokens_after,
            attempts=attempts,
            reason=reason,
        )

    async def _summarize(self, session: Session, spec: str, prompt: str, budget: int) -> str:
        provider, model = self.providers.resolve(spec)
        parts: list[str] = []
        final: wire.Completed | None = None
        async for item in provider.stream(
            model=model,
            system=SUMMARIZER_SYSTEM,
            messages=[{"role": "user", "content": [{"type": "text", "text": prompt}]}],
            tools=[],
            # Room for the summary itself and for the model's own reasoning before it.
            max_tokens=max(8_000, budget * 2),
        ):
            if isinstance(item, wire.TextDelta):
                parts.append(item.text)
            elif isinstance(item, wire.Completed):
                final = item
        if final is not None:
            self.store.record_usage(
                session_id=session.id,
                model=spec,
                input_tokens=final.usage.input_tokens,
                output_tokens=final.usage.output_tokens,
                cache_read_tokens=final.usage.cache_read_tokens,
                cache_write_tokens=final.usage.cache_write_tokens,
            )
        text = "".join(parts).strip()
        if not text and final is not None:
            text = "".join(
                b.get("text", "") for b in final.content if b.get("type") == "text"
            ).strip()
        if not text or (final is not None and final.stop_reason == wire.REFUSAL):
            raise wire.ProviderError("the helper model returned no summary")
        return text
