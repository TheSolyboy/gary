"""``gary -p PROMPT --format stream-json``: one turn as one JSON object per stdout line.

For programs that drive Gary (Motionkit Studio, scripts). The same turn as ``gary -p``, with
the same flags (``-r``, ``-c``, ``-a``, ``-m``, ``--effort``, ``--skill``, ``--attach``), the
agent in this process or in a running ``gary serve``. Every line is a JSON object with a
``type`` and a ``timestamp`` (ms since the epoch); nothing else is written to stdout:

    {"type": "system", "subtype": "init", "session_id", "agent", "model", "effort",
     "cwd", "remote", "version", "resumed"}                     always first
    {"type": "text", "text"}                                    a piece of the answer as it comes;
                                                                joined they are the whole text
    {"type": "tool_use", "tool_call_id", "name", "summary"}     a tool call starts; ``summary``
                                                                is one short line of its input
    {"type": "tool_result", "tool_call_id", "name", "is_error", "duration_ms", "output"}
                                                                it ended (``output``: a preview)
    {"type": "needs_input", "kind": "approval" | "question" | "secret", ...}
                                                                the turn needed something nobody
                                                                can give here: a call that needs
                                                                an approval is not run
                                                                ("blocked"), a question gets no
                                                                answer (the model decides), a
                                                                secret is cancelled
    {"type": "notice", "kind", "message"}                       retrying, fallback, compacted,
                                                                skill_missing, mcp, refusal,
                                                                max_tokens
    {"type": "usage", "model", "input_tokens", "output_tokens", "cache_read_tokens",
     "cache_write_tokens", "first_token_ms", "total_ms"}        one model request finished
    {"type": "error", "message"}                                the turn failed
    {"type": "result", "session_id", "exit_code", "text", "stop_reason", "model",
     "tokens": {"input", "output", "cache_read", "cache_write", "total"},
     "duration_ms", "error"?, "interrupted"?}                   always last

``result.text`` is the final answer: the text after the last tool call. The exit code is the
result's: 0 done, 1 the turn failed (or the session was not found), 2 bad arguments or config,
130 interrupted (SIGINT or SIGTERM; the turn is stopped in the daemon too).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import signal
import sys
import time
from pathlib import Path
from typing import Any, TextIO

from gary import __version__
from gary.agent.events import (
    ApprovalNeeded,
    ClarifyNeeded,
    ContextCompacted,
    Event,
    ModelFallback,
    Retrying,
    SecretNeeded,
    StepUsage,
    TextDelta,
    ToolFinished,
    ToolStarted,
    TurnDone,
    TurnError,
)
from gary.config import Config, ConfigError
from gary.providers.base import MAX_TOKENS, REFUSAL

OUTPUT_CHARS = 2000  # a tool result's preview in the stream
# How a call that needed an approval ends when nobody can give one (gary.agent.loop.BLOCKED;
# not imported, so a client of gary serve doesn't load the agent).
BLOCKED = "This action needs the user's approval, and nobody is here to give it."


class StreamJson:
    """Writes the events, one flushed line each. A reader that went away is not an error."""

    def __init__(self, out: TextIO) -> None:
        self.out = out

    def emit(self, event_type: str, /, **fields: Any) -> None:
        line = json.dumps(
            {"type": event_type, **fields, "timestamp": int(time.time() * 1000)},
            ensure_ascii=False,
        )
        with contextlib.suppress(BrokenPipeError, OSError, ValueError):
            self.out.write(line + "\n")
            self.out.flush()


class Turn:
    """What the result needs to know about the turn, gathered from its events."""

    def __init__(self, session_id: str, model: str) -> None:
        self.session_id = session_id
        self.model = model
        self.started = time.monotonic()
        self.answer = ""  # the text since the last tool call
        self.stop_reason: str | None = None
        self.error: str | None = None
        self.tokens = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}

    def result(self, *, exit_code: int, interrupted: bool = False) -> dict[str, Any]:
        tokens = {**self.tokens, "total": sum(self.tokens.values())}
        data: dict[str, Any] = {
            "session_id": self.session_id,
            "exit_code": exit_code,
            "text": self.answer.strip(),
            "stop_reason": self.stop_reason,
            "model": self.model,
            "tokens": tokens,
            "duration_ms": int((time.monotonic() - self.started) * 1000),
        }
        if self.error:
            data["error"] = self.error
        if interrupted:
            data["interrupted"] = True
        return data


async def stream_turn(
    backend: Any, session_id: str, stream: Any, out: StreamJson, turn: Turn
) -> int:
    """Write the events of a turn (``stream``, from the backend). Returns the exit code."""
    started: dict[str, str] = {}  # running calls' summaries
    try:
        async for event in stream:
            await _one(backend, session_id, event, out, turn, started)
    finally:
        await stream.aclose()
    if turn.error:
        return 1
    if turn.stop_reason in (REFUSAL, MAX_TOKENS):
        return 1
    return 0


async def _one(
    backend: Any,
    session_id: str,
    event: Event,
    out: StreamJson,
    turn: Turn,
    started: dict[str, str],
) -> None:
    if isinstance(event, TextDelta):
        if event.text:
            turn.answer += event.text
            out.emit("text", text=event.text)
    elif isinstance(event, ToolStarted):
        turn.answer = ""
        started[event.id] = event.summary
        out.emit("tool_use", tool_call_id=event.id, name=event.name, summary=event.summary)
    elif isinstance(event, ToolFinished):
        summary = started.pop(event.id, "")
        preview = event.preview or ""
        if event.is_error and preview.startswith(BLOCKED):
            # the approval it needed was not asked for: nobody can answer in -p
            out.emit(
                "needs_input",
                kind="approval",
                id=event.id,
                name=event.name,
                summary=summary,
                reason=preview,
                answer="blocked",
            )
        if len(preview) > OUTPUT_CHARS:
            preview = preview[:OUTPUT_CHARS] + "..."
        out.emit(
            "tool_result",
            tool_call_id=event.id,
            name=event.name,
            is_error=bool(event.is_error),
            duration_ms=int(event.seconds * 1000),
            output=preview,
        )
    elif isinstance(event, ApprovalNeeded):
        # Nobody can approve from here: refused, as with plain -p. Say what was refused.
        out.emit(
            "needs_input",
            kind="approval",
            id=event.id,
            name=event.name,
            summary=event.summary,
            reason=event.trust_reason or event.reason,
            answer="refused",
        )
        await backend.approve(session_id, event, False)
    elif isinstance(event, ClarifyNeeded):
        out.emit(
            "needs_input",
            kind="question",
            id=event.id,
            question=event.question,
            choices=list(event.choices),
            answer=None,
        )
        await backend.answer(session_id, event, None)
    elif isinstance(event, SecretNeeded):
        out.emit("needs_input", kind="secret", id=event.id, secret=event.kind, answer="cancelled")
        await backend.give_secret(session_id, event, None)
    elif isinstance(event, StepUsage):
        usage = event.usage
        turn.tokens["input"] += usage.input_tokens
        turn.tokens["output"] += usage.output_tokens
        turn.tokens["cache_read"] += usage.cache_read_tokens
        turn.tokens["cache_write"] += usage.cache_write_tokens
        out.emit(
            "usage",
            model=event.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            first_token_ms=event.first_token_ms,
            total_ms=event.total_ms,
        )
    elif isinstance(event, Retrying):
        out.emit(
            "notice",
            kind="retrying",
            message=f"try {event.attempt}/{event.attempts} in {event.seconds:g} s: {event.reason}",
        )
    elif isinstance(event, ModelFallback):
        turn.model = event.fallback
        out.emit(
            "notice",
            kind="fallback",
            message=f"{event.model} -> {event.fallback}: {event.reason}",
        )
    elif isinstance(event, ContextCompacted):
        out.emit(
            "notice",
            kind="compacted",
            message=f"{event.tokens_before} -> {event.tokens_after} tokens"
            + (f". {event.notice}" if event.notice else ""),
        )
    elif isinstance(event, TurnDone):
        turn.stop_reason = event.stop_reason
        if event.stop_reason in (REFUSAL, MAX_TOKENS):
            kind = "refusal" if event.stop_reason == REFUSAL else "max_tokens"
            out.emit("notice", kind=kind, message=event.detail or event.stop_reason)
    elif isinstance(event, TurnError):
        turn.error = event.message
        out.emit("error", message=event.message)


async def _main(args: argparse.Namespace, config: Config, backend: Any, prompt: str) -> int:
    from gary.cli.chat import _on_model, _pick_session, prepare_turn, session_agent

    out = StreamJson(sys.stdout)
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    if task is not None and sys.platform != "win32":
        # SIGTERM stops the turn like Ctrl+C does (the studio's Stop), with a result line.
        with contextlib.suppress(NotImplementedError, RuntimeError):
            loop.add_signal_handler(signal.SIGTERM, task.cancel)
    turn = Turn("", args.model or "")
    try:
        session = await _pick_session(args, backend)
        if session is None:
            turn.error = (
                "session not found" if (args.resume or args.continue_latest) else "no session"
            )
            out.emit("result", **turn.result(exit_code=1))
            return 1
        turn.session_id = session.id
        if args.model and not _on_model(session, args.model):
            session = await backend.set_model(session.id, args.model)
        failed = sorted((await backend.start()).items())
        session, prepared = await prepare_turn(args, config, backend, session)
        turn.model = session.model
        out.emit(
            "system",
            subtype="init",
            session_id=session.id,
            agent=session_agent(session),
            model=session.model,
            effort=session.effort,
            cwd=str(Path.cwd()),
            remote=bool(getattr(backend, "remote", False)),
            version=__version__,
            resumed=bool(args.resume or args.continue_latest),
        )
        for name, reason in failed:
            out.emit("notice", kind="mcp", message=f"{name}: {reason}")
        if prepared.missing:
            out.emit("notice", kind="skill_missing", message=", ".join(prepared.missing))
        stream = prepared.turn(backend, session.id, prompt)
        code = await stream_turn(backend, session.id, stream, out, turn)
        out.emit("result", **turn.result(exit_code=code))
        return code
    except asyncio.CancelledError:
        out.emit("result", **turn.result(exit_code=130, interrupted=True))
        return 130
    except ConfigError as exc:
        turn.error = str(exc)
        if turn.session_id and not (args.resume or args.continue_latest):
            with contextlib.suppress(Exception):  # a new session that never got a message
                await backend.discard_if_empty(turn.session_id)
        out.emit("result", **turn.result(exit_code=2))
        return 2


def run_stream_json(args: argparse.Namespace, config: Config, prompt: str) -> int:
    from gary.cli.backend import connect

    backend = connect(config, can_ask=False)
    try:
        with asyncio.Runner() as runner:
            try:
                return runner.run(_main(args, config, backend, prompt))
            except KeyboardInterrupt:
                return 130
            finally:
                with contextlib.suppress(Exception):
                    runner.run(backend.aclose())
    finally:
        backend.close()
