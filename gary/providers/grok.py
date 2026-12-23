"""Grok on the owner's subscription, through xAI's own CLI (see ``gary.providers.grok_cli``).

The CLI runs a loop of its own, and so does Gary. They meet like this:

- A new message: the chat so far is laid down as a session of the CLI's, which loads it and is
  prompted. Nothing in the chat goes through the CLI's prompt parser unless it is plain words:
  the parser would read a file for every ``@path`` and run ``/commands``.
- The model calls a tool: the CLI asks Gary to run it. Gary ends its request there, as any
  provider does, and its own loop runs the call with its approvals and sandbox. The CLI waits.
- The results come with the loop's next request, and the CLI goes on where it was.

A round is only picked up again when the chat is word for word what it was. After a compaction,
a restart or a long wait the chat is laid down anew, which gives the same answer for a few more
input tokens.

Nothing here falls back to a paid service: no API key is accepted, and when the plan's included
usage is gone Gary stops, also when the account has credits xAI would charge
(``extra_usage = true`` under the provider allows them).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import re
import shutil
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from gary import grok_plan
from gary.config import EFFORTS, ProviderConfig
from gary.providers import grok_cli
from gary.providers.base import (
    END_TURN,
    MAX_TOKENS,
    REFUSAL,
    TOOL_USE,
    Completed,
    ProviderError,
    StreamEvent,
    TextDelta,
    ToolUseStarted,
    Usage,
)
from gary.providers.callids import with_call_ids
from gary.providers.grok_cli import CALL_TOOL, SERVER, GrokError, GrokProcess, Refused
from gary.strings import t

PREFIX = f"{SERVER}__"
IDLE_SECONDS = 300.0  # the process is ended when nothing used it for this long
HELD_SECONDS = 1800.0  # how long the CLI waits for a tool's result (an approval can take a while)
QUOTA_SECONDS = 60.0
PLAIN_LIMIT = 50_000  # characters; the CLI moves a longer prompt to a file
OLD_SECONDS = 24 * 3600  # sessions left behind by a Gary that was killed

ANSWER_ABOVE = "Answer my message above."
GO_ON = "Go on from the tool results above."

STOPS = {"end_turn": END_TURN, "max_tokens": MAX_TOKENS, "refusal": REFUSAL}
_TARGET = re.compile(r'"tool_name"\s*:\s*"' + re.escape(PREFIX) + r'([^"\\]+)"')
_SPENT = ("spending-limit", "out of credits", "usage limit", "weekly limit")


# the chat, in the CLI's own form ----------------------------------------------------------------


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(
        str(b.get("text") or "")
        for b in content or []
        if isinstance(b, dict) and b.get("type") == "text"
    )


def _images(content: Any) -> list[dict[str, Any]]:
    out = []
    for block in content if isinstance(content, list) else []:
        source = block.get("source") if isinstance(block, dict) else None
        if block.get("type") == "image" and isinstance(source, dict) and source.get("data"):
            url = f"data:{source.get('media_type', 'image/png')};base64,{source['data']}"
            out.append({"type": "image", "url": url})
    return out


def to_history(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gary's messages as the lines of a session file. Thinking of other models is left out."""
    out: list[dict[str, Any]] = [{"type": "system", "content": system}]
    for message in messages:
        content = message.get("content")
        if message.get("role") == "assistant":
            line: dict[str, Any] = {"type": "assistant", "content": _text(content)}
            calls = [
                {
                    "id": b["id"],
                    "name": CALL_TOOL,
                    "arguments": json.dumps(
                        {"tool_name": PREFIX + b["name"], "tool_input": b.get("input") or {}},
                        ensure_ascii=False,
                    ),
                }
                for b in (content if isinstance(content, list) else [])
                if isinstance(b, dict) and b.get("type") == "tool_use"
            ]
            if calls:
                line["tool_calls"] = calls
            if calls or line["content"]:
                out.append(line)
            continue
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        parts: list[dict[str, Any]] = []
        for block in blocks:
            kind = block.get("type")
            if kind == "tool_result":
                inner = block.get("content")
                images = _images(inner)
                said = _text(inner) or (t("grok.image_below") if images else "")
                out.append(
                    {
                        "type": "tool_result",
                        "tool_call_id": block.get("tool_use_id"),
                        "content": said,
                    }
                )
                parts += images
            elif kind == "text" and block.get("text"):
                parts.append({"type": "text", "text": block["text"]})
            else:
                parts += _images([block])
        if parts:
            out.append({"type": "user", "content": parts})
    return out


def plain_words(message: dict[str, Any]) -> str | None:
    """The message's text when it can be the prompt itself: words only, short enough, and
    nothing the CLI would act on (``@file``, ``/command``)."""
    content = message.get("content")
    if isinstance(content, list) and any(b.get("type") != "text" for b in content):
        return None
    text = _text(content)
    if not text.strip() or "@" in text or text.lstrip().startswith("/"):
        return None
    return text if len(text) <= PLAIN_LIMIT else None


def tool_guide(tools: list[dict[str, Any]]) -> str:
    """The tools, for the system prompt: the CLI shows the model one tool that calls the rest,
    and says nothing about what they take."""
    if not tools:
        return ""
    listed = "\n\n".join(
        f"## {PREFIX}{tool['name']}\n{tool.get('description', '')}\n"
        f"Input schema: {json.dumps(tool.get('input_schema') or {}, ensure_ascii=False)}"
        for tool in tools
    )
    return (
        f"\n\n# How to call your tools\nEvery tool is called through `{CALL_TOOL}`, with "
        f"`tool_name` (the tool's name with {PREFIX} in front) and `tool_input` (an object that "
        f"follows its input schema). Never use `file` or `tool_input_file`: they are refused. "
        f"Several independent calls can be made at once. Where these instructions or a tool "
        f"name a tool, such as `{tools[0]['name']}`, it is this one: "
        f"`{PREFIX}{tools[0]['name']}`.\n\n{listed}"
    )


def nearest_effort(effort: str | None, offered: tuple[str, ...]) -> str | None:
    """The model's own level for Gary's: the same one, else the closest below it, else the
    lowest it has. None leaves the model's default."""
    if not effort or not offered:
        return None
    if effort in offered:
        return effort
    known = [e for e in EFFORTS if e in offered]
    if not known or effort not in EFFORTS:
        return None
    below = [e for e in known if EFFORTS.index(e) <= EFFORTS.index(effort)]
    return below[-1] if below else known[0]


def _digest(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


# one answer in the making ------------------------------------------------------------------------


@dataclass
class _Call:
    id: str
    name: str = ""
    input: dict[str, Any] = field(default_factory=dict)
    result: asyncio.Future[dict[str, Any]] | None = None
    sent: bool = False


class _Round:
    """A session of the CLI's from its prompt to the end of its answer."""

    def __init__(self, session: str, names: set[str], tools: list[dict[str, Any]]) -> None:
        self.session = session
        self.server = uuid.uuid4().hex  # which session a tool call belongs to
        self.names = names
        self.tools = tools
        self.events: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        self.calls: dict[str, _Call] = {}
        # the calls being written, by their place in the answer: [id, arguments so far]
        self.written: dict[Any, list[str]] = {}
        self.prompt: asyncio.Task[None] | None = None
        self.expects = ""  # the digest of the chat this round goes on from
        self.held_since: float | None = None
        self.folder: Path | None = None

    def register(self, call: _Call) -> None:
        call.result = asyncio.get_running_loop().create_future()
        self.calls[call.id] = call

    def read_call(self, call_id: str, arguments: Any) -> _Call | None:
        """A call of one of Gary's tools, or None when it is anything else (the CLI then tells
        the model what was wrong with it)."""
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                return None
        if not isinstance(arguments, dict):
            return None
        name = str(arguments.get("tool_name") or "")
        given = arguments.get("tool_input")
        if isinstance(given, str):
            with contextlib.suppress(ValueError):
                given = json.loads(given)
        if (
            not name.startswith(PREFIX)
            or name.removeprefix(PREFIX) not in self.names
            or not isinstance(given, dict)
            or arguments.get("file")
            or arguments.get("tool_input_file")
        ):
            return None
        return _Call(call_id, name.removeprefix(PREFIX), given)

    def drop(self) -> None:
        for call in self.calls.values():
            if call.result is not None and not call.result.done():
                call.result.cancel()
        if self.prompt is not None:
            self.prompt.cancel()


class GrokProvider:
    def __init__(self, config: ProviderConfig) -> None:
        self.name = config.name
        self._config = config
        self._process: GrokProcess | None = None
        self._starting = asyncio.Lock()
        self._rounds: dict[str, _Round] = {}
        self._used = 0.0
        self._idle: asyncio.TimerHandle | None = None
        self._ending: set[asyncio.Task[None]] = set()
        self._quota_at = 0.0

    # the process ----------------------------------------------------------------------------

    async def _running(self) -> GrokProcess:
        async with self._starting:
            if not grok_cli.signed_in():
                await self._end()  # signed out since: what it holds in memory goes too
                raise GrokError(t("grok.signed_out"), status=401)
            if self._process is not None and self._process.alive:
                return self._process
            await self._end()
            process = GrokProcess(
                self._config, answer=self._answer, heard=self._heard, ended=self._gone
            )
            await process.start()
            await asyncio.to_thread(_sweep, _sessions(process.work))
            self._process = process
            self._quota_at = 0.0
            return process

    async def _end(self) -> None:
        rounds, self._rounds = list(self._rounds.values()), {}
        process, self._process = self._process, None
        for round_ in rounds:
            round_.drop()
        if process is not None:
            await process.close()
        for round_ in rounds:
            if round_.folder is not None:
                await asyncio.to_thread(_clear, round_.folder)

    def _gone(self) -> None:
        for round_ in self._rounds.values():
            round_.events.put_nowait(("failed", GrokError(t("grok.stopped"), gone=True)))

    def _touch(self) -> None:
        """Something was asked: look again in a while whether the process is still needed."""
        self._used = time.monotonic()
        if self._idle is not None:
            self._idle.cancel()
        self._idle = asyncio.get_running_loop().call_later(IDLE_SECONDS, self._rest)

    def _rest(self) -> None:
        now = time.monotonic()
        for round_ in list(self._rounds.values()):
            if round_.held_since is not None and now - round_.held_since > HELD_SECONDS:
                self._forget(round_)
        if self._rounds or now - self._used < IDLE_SECONDS:
            self._idle = asyncio.get_running_loop().call_later(IDLE_SECONDS, self._rest)
            return
        self._idle = None
        task = asyncio.get_running_loop().create_task(self._end())
        self._ending.add(task)
        task.add_done_callback(self._ending.discard)

    def _forget(self, round_: _Round) -> None:
        """Done with a round: stop it if it still writes, and take its session off the disk."""
        if self._rounds.pop(round_.session, None) is None:
            return
        running = round_.prompt is not None and not round_.prompt.done()
        round_.drop()
        process = self._process
        if process is not None and process.alive:
            if running:
                process.tell("session/cancel", {"sessionId": round_.session})
            task = asyncio.get_running_loop().create_task(self._close(process, round_))
            self._ending.add(task)
            task.add_done_callback(self._ending.discard)
        elif round_.folder is not None:
            _clear(round_.folder)

    @staticmethod
    async def _close(process: GrokProcess, round_: _Round) -> None:
        with contextlib.suppress(GrokError):
            await process.call("_x.ai/session/close", {"sessionId": round_.session}, seconds=10)
        if round_.folder is not None:
            await asyncio.to_thread(_clear, round_.folder)

    # what the CLI asks and says ---------------------------------------------------------------

    async def _answer(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "session/request_permission":
            return await self._permission(params)
        if method == "x.ai/mcp/sdk_call":
            round_ = next(
                (r for r in self._rounds.values() if r.server == params.get("serverId")), None
            )
            message = params.get("message")
            if round_ is not None and isinstance(message, dict):
                return await self._tool_server(round_, message)
        raise Refused

    async def _permission(self, params: dict[str, Any]) -> dict[str, Any]:
        """The CLI may pass a call on to Gary once Gary's own loop has its result, and may do
        nothing else, ever."""
        asked = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
        round_ = self._rounds.get(str(params.get("sessionId")))
        wanted = "reject_once"
        if round_ is not None:
            call_id = str(asked.get("toolCallId") or "")
            call = round_.calls.get(call_id)
            if call is None and (call := round_.read_call(call_id, asked.get("rawInput"))):
                round_.register(call)
                round_.events.put_nowait(("late", call))
            if call is not None and call.result is not None:
                await asyncio.shield(call.result)
                wanted = "allow_once"
        for option in params.get("options") or []:
            if isinstance(option, dict) and option.get("kind") == wanted:
                return {"outcome": {"outcome": "selected", "optionId": option.get("optionId")}}
        return {"outcome": {"outcome": "cancelled"}}

    async def _tool_server(self, round_: _Round, message: dict[str, Any]) -> dict[str, Any]:
        """Gary's tools as the CLI's tool server. A call runs nothing: it gets the result the
        loop already has."""
        method, asked = message.get("method"), message.get("params") or {}
        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message.get("id")}
        if method == "initialize":
            reply["result"] = {
                "protocolVersion": asked.get("protocolVersion") or "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER, "version": "1"},
            }
        elif method == "tools/list":
            reply["result"] = {
                "tools": [
                    {
                        "name": tool["name"],
                        "description": tool.get("description", ""),
                        "inputSchema": tool.get("input_schema") or {"type": "object"},
                    }
                    for tool in round_.tools
                ]
            }
        elif method == "tools/call":
            reply["result"] = await self._result(round_, asked)
        elif method == "ping" or "id" not in message:
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": "method not found"}
        return reply

    @staticmethod
    async def _result(round_: _Round, asked: dict[str, Any]) -> dict[str, Any]:
        name, given = asked.get("name"), asked.get("arguments") or {}
        waiting = [c for c in round_.calls.values() if c.name == name and not c.sent]
        call = next((c for c in waiting if c.input == given), waiting[0] if waiting else None)
        if call is None or call.result is None:
            text = "This call was not made through Gary, so it did not run."
            return {"content": [{"type": "text", "text": text}], "isError": True}
        call.sent = True
        block = await asyncio.shield(call.result)
        return {
            "content": [{"type": "text", "text": _text(block.get("content"))}],
            "isError": bool(block.get("is_error")),
        }

    def _heard(self, method: str, params: dict[str, Any]) -> None:
        round_ = self._rounds.get(str(params.get("sessionId")))
        update = params.get("update")
        if round_ is None or not isinstance(update, dict):
            return
        kind = str(update.get("sessionUpdate"))
        if kind == "tool_call_delta_chunk":
            # only the first piece of a call has to name it
            entry = round_.written.setdefault(update.get("tool_index"), ["", ""])
            entry[0] = str(update.get("tool_call_id") or entry[0])
            entry[1] += str(update.get("arguments_delta") or "")
            round_.events.put_nowait(("writing", tuple(entry)))
            return
        if kind == "response_completed":
            # Here and not where the events are read: the CLI asks about these calls at once,
            # and they must be known by then.
            ready = []
            for call_id, arguments in round_.written.values():
                if (
                    call_id
                    and call_id not in round_.calls
                    and (call := round_.read_call(call_id, arguments))
                ):
                    round_.register(call)
                    ready.append(call)
            round_.written = {}
            round_.events.put_nowait((kind, (update.get("usage") or {}, ready)))
            return
        round_.events.put_nowait((kind, update))

    # a request --------------------------------------------------------------------------------

    async def stream(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,  # the CLI has no such setting: the model's own limit applies
        effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        setting = _digest(model, system, [tool["name"] for tool in tools], effort)
        spoke = False
        round_: _Round | None = None
        try:
            process = await self._running()
            self._touch()
            await self._check_plan(process)
            round_ = self._pick_up(setting, messages)
            if round_ is None:
                asked = (model, system, messages, tools, effort)
                try:
                    round_ = await self._begin(process, *asked)
                except GrokError as exc:
                    if exc.status != 404 or self._rounds:
                        raise
                    # The CLI keeps xAI's model list for a while: look once at a fresh one.
                    await self._end()
                    await asyncio.to_thread(grok_cli.forget_models)
                    round_ = await self._begin(await self._running(), *asked)
            async for event in self._follow(round_, model):
                if isinstance(event, Completed) and event.stop_reason == TOOL_USE:
                    said = {"role": "assistant", "content": event.content}
                    round_.expects = _digest(setting, [*messages, said])
                    round_.held_since = time.monotonic()
                spoke = spoke or isinstance(event, TextDelta)
                yield event
        except GrokError as exc:
            raise self._problem(exc, spoke) from exc
        finally:
            # A round lives on only while it waits for its tools' results.
            if round_ is not None and round_.held_since is None:
                self._forget(round_)
            self._touch()

    def _pick_up(self, setting: str, messages: list[dict[str, Any]]) -> _Round | None:
        """The round that waits for exactly these results, given them."""
        content = messages[-1].get("content") if messages else None
        blocks = content if isinstance(content, list) else []
        if not blocks or any(b.get("type") != "tool_result" for b in blocks):
            return None
        found = _digest(setting, messages[:-1])
        round_ = next((r for r in self._rounds.values() if r.expects == found), None)
        if round_ is None or round_.held_since is None:
            return None
        results = {b.get("tool_use_id"): b for b in blocks}
        open_calls = [c for c in round_.calls.values() if c.result and not c.result.done()]
        if {c.id for c in open_calls} != set(results) or any(
            _images(b.get("content")) for b in blocks
        ):
            # A picture cannot go back as a tool's result here: the chat is laid down anew.
            self._forget(round_)
            return None
        round_.held_since, round_.expects = None, ""
        for call in open_calls:
            assert call.result is not None
            call.result.set_result(results[call.id])
        return round_

    async def _begin(
        self,
        process: GrokProcess,
        model: str,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        effort: str | None,
    ) -> _Round:
        messages = with_call_ids(messages)
        prompt = plain_words(messages[-1]) if messages else None
        if prompt is not None:
            messages = messages[:-1]
        else:
            last = messages[-1].get("content") if messages else None
            results = isinstance(last, list) and any(b.get("type") == "tool_result" for b in last)
            prompt = GO_ON if results else ANSWER_ABOVE
        whole = system + tool_guide(tools)
        history = to_history(whole, messages)
        round_ = _Round(str(uuid.uuid4()), {tool["name"] for tool in tools}, tools)
        round_.folder = _sessions(process.work) / round_.session
        self._rounds[round_.session] = round_
        try:
            await asyncio.to_thread(_lay_down, round_.folder, process.work, model, history)
            meta: dict[str, Any] = {
                "systemPromptOverride": whole,
                "agentProfile": grok_cli.PROFILE,
                "askUserQuestion": False,
                "startupHints": {"nonInteractive": True},
            }
            if tools:
                meta["x.ai/mcp/servers"] = [{"name": SERVER, "serverId": round_.server}]
            loaded = await process.call(
                "session/load",
                {
                    "sessionId": round_.session,
                    "cwd": str(process.work),
                    "mcpServers": [],
                    "_meta": meta,
                },
            )
            state = loaded.get("models") or {}
            if state.get("currentModelId") != model:
                raise GrokError(t("grok.no_model", model=model), status=404)
            await self._check_loaded(process, round_, len(history))
            offered = next((m.efforts for m in grok_cli.parse_models(state) if m.id == model), ())
            level = nearest_effort(effort, offered)
            if level:
                await process.call(
                    "session/set_config_option",
                    {
                        "sessionId": round_.session,
                        "configId": "reasoning_effort",
                        "value": level,
                    },
                )
        except BaseException:
            self._forget(round_)
            raise
        while not round_.events.empty():  # what loading said is not part of the answer
            round_.events.get_nowait()
        round_.prompt = asyncio.create_task(self._prompt(process, round_, prompt))
        return round_

    @staticmethod
    async def _check_loaded(process: GrokProcess, round_: _Round, lines: int) -> None:
        """The CLI's session file is not a promised format. If an update reads it differently,
        say so instead of answering from half a chat. (Fewer lines alone is no sign: it may join
        two.)"""
        info = await process.call("_x.ai/session/info", {"sessionId": round_.session})
        info = info.get("result") if isinstance(info.get("result"), dict) else info
        count = (info.get("context") or {}).get("messageCount")
        if isinstance(count, int) and count * 2 < lines:
            raise GrokError(t("grok.changed"))

    @staticmethod
    async def _prompt(process: GrokProcess, round_: _Round, text: str) -> None:
        try:
            done = await process.call(
                "session/prompt",
                {"sessionId": round_.session, "prompt": [{"type": "text", "text": text}]},
                seconds=None,
            )
        except GrokError as exc:
            round_.events.put_nowait(("failed", exc))
        else:
            round_.events.put_nowait(("done", str(done.get("stopReason") or "end_turn")))

    async def _follow(self, round_: _Round, model: str) -> AsyncIterator[StreamEvent]:
        """The round's events until it wants tools run, or is over."""
        text: list[str] = []
        named: set[str] = set()
        usage = Usage()
        while True:
            kind, data = await round_.events.get()
            if kind == "agent_message_chunk":
                piece = _text([data.get("content") or {}])
                if piece:
                    text.append(piece)
                    yield TextDelta(piece)
            elif kind == "writing":
                call_id, arguments = data
                if call_id and call_id not in named and (found := _TARGET.search(arguments)):
                    named.add(call_id)
                    yield ToolUseStarted(call_id, found[1])
            elif kind == "response_completed":
                spent, ready = data
                usage = _add(usage, spent)
                if ready:
                    yield _wants(text, ready, usage, model)
                    return
            elif kind == "late":  # a call that was not seen while it was written
                yield _wants(text, [data], usage, model)
                return
            elif kind == "retry_state" and data.get("type") == "retrying":
                # The CLI would go on by itself, up to 50 times and without a word. Gary's own
                # loop tries again, says so, and stops. A login being renewed is left alone.
                if data.get("error_type") != "auth":
                    raise grok_cli._error({"message": str(data.get("reason") or "")})
            elif kind == "failed":
                raise data
            elif kind == "done":
                if data == "cancelled":
                    raise GrokError(t("grok.stopped"), gone=True)
                content = [{"type": "text", "text": "".join(text)}] if "".join(text) else []
                yield Completed(content, STOPS.get(data, END_TURN), usage, model)
                return

    # the plan ---------------------------------------------------------------------------------

    async def _check_plan(self, process: GrokProcess) -> None:
        """Stop when the plan's included usage is gone. xAI would go on by itself on credits
        the account has bought, and that is money the owner did not say yes to here."""
        now = time.monotonic()
        if not self._quota_at or now - self._quota_at >= QUOTA_SECONDS:
            self._quota_at = now
            try:
                grok_plan.keep(await process.call("_x.ai/billing", {}, seconds=10))
            except GrokError as exc:
                if exc.status == 401:
                    raise
        plan = grok_plan.last()
        if plan is not None and plan.spent and not self._config.options.get("extra_usage"):
            self._quota_at = 0.0  # ask again next time: it may have started over
            raise GrokError("usage limit", status=402)

    def _problem(self, exc: GrokError, spoke: bool) -> ProviderError:
        said, status = str(exc), exc.status
        if status == 402 or any(word in said.lower() for word in _SPENT):
            # 402 is never tried again and never handed to a fallback model
            plan = grok_plan.last()
            resets = plan.resets_text() if plan is not None else ""
            return ProviderError(t("grok.spent", resets=resets), status=402)
        if status == 401:
            return ProviderError(t("grok.signed_out"), status=401)
        if status == 403:
            return ProviderError(t("grok.not_allowed", message=said), status=403)
        if status == 429:
            return ProviderError(t("provider.rate_limit", provider="Grok", hint=""), status=429)
        if status is not None and status >= 400:
            message = t("provider.status", provider="Grok", status=status, message=said)
            return ProviderError(message, status=status)
        return ProviderError(said, transient=exc.gone and not spoke)

    async def aclose(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        ending = set(self._ending)
        await self._end()
        if ending:
            await asyncio.wait(ending, timeout=5)


def _wants(text: list[str], calls: list[_Call], usage: Usage, model: str) -> Completed:
    said = "".join(text)
    content: list[dict[str, Any]] = [{"type": "text", "text": said}] if said else []
    content += [
        {"type": "tool_use", "id": call.id, "name": call.name, "input": call.input}
        for call in calls
    ]
    return Completed(content, TOOL_USE, usage, model)


def _add(usage: Usage, more: dict[str, Any]) -> Usage:
    def number(key: str) -> int:
        value = more.get(key)
        return value if isinstance(value, int) else 0

    return Usage(
        usage.input_tokens + number("input_tokens"),
        usage.output_tokens + number("output_tokens"),
        usage.cache_read_tokens + number("cache_read_input_tokens"),
        usage.cache_write_tokens + number("cache_creation_input_tokens"),
    )


def _sessions(work: Path) -> Path:
    return grok_cli.home() / "sessions" / quote(str(work), safe="")


def _lay_down(folder: Path, work: Path, model: str, history: list[dict[str, Any]]) -> None:
    folder.mkdir(parents=True, mode=0o700)
    now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    summary = {
        "info": {"id": folder.name, "cwd": str(work)},
        "session_summary": "Gary",
        "generated_title": "Gary",
        "title_is_manual": True,  # no request of its own for a title
        "created_at": now,
        "updated_at": now,
        "num_messages": len(history),
        "num_chat_messages": len(history),
        # The model is set here: switching it after loading would replace the system prompt.
        "current_model_id": model,
        "chat_format_version": 1,
    }
    lines = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in history)
    (folder / "chat_history.jsonl").write_text(lines, encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")


def _clear(folder: Path) -> None:
    """A session off the disk, and the list of typed prompts the CLI keeps beside them."""
    shutil.rmtree(folder, ignore_errors=True)
    with contextlib.suppress(OSError):
        (folder.parent / "prompt_history.jsonl").unlink(missing_ok=True)


def _sweep(folder: Path) -> None:
    """Sessions left by a Gary that was killed hold chats: they go after a day."""
    limit = time.time() - OLD_SECONDS
    with contextlib.suppress(OSError):
        for old in folder.iterdir():
            if old.is_dir() and old.stat().st_mtime < limit:
                shutil.rmtree(old, ignore_errors=True)
