"""The ChatGPT plan as a provider: OpenAI's Responses API on the Codex backend.

``type = "codex"`` in ``[providers.<name>]``. It signs in with Gary's own ChatGPT login
(``gary login chatgpt``, see ``gary.providers.codex_auth``), names itself with the ``originator``
header the way OpenAI asks of other apps, and streams ``/responses`` with ``store: false``, so
nothing is kept on OpenAI's side between requests and each request carries the whole session.

Reasoning is not replayed between requests (the encrypted reasoning items would have to be stored
in the session, where other providers can't read them); the model just thinks again.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx2

from gary.config import ProviderConfig
from gary.providers import codex_auth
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
    parse_retry_after,
)
from gary.providers.callids import with_call_ids
from gary.strings import t

# Gary's effort levels as the Responses API names them.
EFFORT = {"low": "low", "medium": "medium", "high": "high", "xhigh": "high", "max": "high"}


def to_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The neutral conversation as Responses input items."""
    items: list[dict[str, Any]] = []
    for message in with_call_ids(messages):
        blocks = message["content"]
        if message["role"] == "assistant":
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            if text:
                items.append(
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": text}],
                    }
                )
            for block in blocks:
                if block.get("type") == "tool_use":
                    items.append(
                        {
                            "type": "function_call",
                            "call_id": block["id"],
                            "name": block["name"],
                            "arguments": json.dumps(block.get("input", {})),
                        }
                    )
            continue
        parts: list[dict[str, Any]] = []
        for block in blocks:
            kind = block.get("type")
            if kind == "tool_result":
                content = block.get("content", "")
                if not isinstance(content, str):
                    content = "\n".join(
                        c.get("text", "") for c in content if isinstance(c, dict)
                    ) or json.dumps(content)
                items.append(
                    {
                        "type": "function_call_output",
                        "call_id": block["tool_use_id"],
                        "output": content,
                    }
                )
            elif kind == "text" and block.get("text"):
                parts.append({"type": "input_text", "text": block["text"]})
            elif kind in ("image", "document"):
                source = block.get("source") or {}
                if source.get("type") != "base64":
                    continue
                url = f"data:{source.get('media_type', '')};base64,{source.get('data', '')}"
                if kind == "image":
                    parts.append({"type": "input_image", "image_url": url})
                else:
                    name = block.get("title") or "file.pdf"
                    parts.append({"type": "input_file", "filename": name, "file_data": url})
        if parts:
            items.append({"type": "message", "role": "user", "content": parts})
    return items


def to_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "name": tool["name"],
            "description": tool.get("description", ""),
            "parameters": tool["input_schema"],
            "strict": False,
        }
        for tool in tools
    ]


class CodexProvider:
    def __init__(self, config: ProviderConfig, *, transport: Any = None) -> None:
        self.name = config.name
        self._config = config
        self._transport = transport
        self._client: httpx2.AsyncClient | None = None

    def _get_client(self) -> httpx2.AsyncClient:
        if self._client is None:
            self._client = httpx2.AsyncClient(
                base_url=(self._config.base_url or codex_auth.BASE_URL).rstrip("/"),
                timeout=httpx2.Timeout(600.0, connect=15.0),
                transport=self._transport,
            )
        return self._client

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            **codex_auth.identity_headers(),
            **codex_auth.account_headers(token),
        }

    async def stream(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        body: dict[str, Any] = {
            "model": model,
            "instructions": system or "You are Gary, a helpful assistant.",
            "input": to_input(messages),
            "store": False,
            "stream": True,
            "prompt_cache_key": hashlib.sha256(system.encode()).hexdigest()[:32],
        }
        if tools:
            body["tools"] = to_tools(tools)
            body["tool_choice"] = "auto"
            body["parallel_tool_calls"] = True
        if effort in EFFORT:
            body["reasoning"] = {"effort": EFFORT[effort], "summary": "auto"}

        text_parts: list[str] = []
        calls: dict[str, dict[str, str]] = {}  # item id -> {call_id, name, arguments}
        order: list[str] = []
        status = "completed"
        incomplete = ""
        usage = Usage()
        served_by = model

        for attempt in (0, 1):
            try:
                token = await asyncio.to_thread(codex_auth.access_token, force=attempt == 1)
            except codex_auth.CodexAuthError as exc:
                raise ProviderError(str(exc), status=401) from exc
            try:
                async with self._get_client().stream(
                    "POST", "/responses", json=body, headers=self._headers(token)
                ) as resp:
                    if resp.status_code == 401 and attempt == 0:
                        await resp.aread()
                        continue  # refresh once and try again
                    if resp.status_code >= 400:
                        raw = (await resp.aread()).decode("utf-8", "replace")
                        raise ProviderError(
                            _error_text(self.name, resp.status_code, raw),
                            status=resp.status_code,
                            retry_after=parse_retry_after(resp.headers.get("retry-after")),
                            transient=resp.status_code >= 500,
                        )
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if not data or data == "[DONE]":
                            continue
                        try:
                            event = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        kind = event.get("type", "")
                        if kind == "response.output_text.delta":
                            delta = event.get("delta") or ""
                            if delta:
                                text_parts.append(delta)
                                yield TextDelta(delta)
                        elif kind == "response.output_item.added":
                            item = event.get("item") or {}
                            if item.get("type") == "function_call":
                                key = item.get("id") or item.get("call_id") or str(len(order))
                                calls[key] = {
                                    "call_id": item.get("call_id") or key,
                                    "name": item.get("name") or "",
                                    "arguments": item.get("arguments") or "",
                                }
                                order.append(key)
                                yield ToolUseStarted(calls[key]["call_id"], calls[key]["name"])
                        elif kind == "response.function_call_arguments.delta":
                            key = event.get("item_id") or ""
                            if key in calls:
                                calls[key]["arguments"] += event.get("delta") or ""
                        elif kind == "response.output_item.done":
                            item = event.get("item") or {}
                            key = item.get("id") or item.get("call_id") or ""
                            if item.get("type") == "function_call" and key in calls:
                                calls[key]["arguments"] = (
                                    item.get("arguments") or calls[key]["arguments"]
                                )
                        elif kind in ("response.completed", "response.incomplete"):
                            response = event.get("response") or {}
                            served_by = response.get("model") or served_by
                            usage = _usage(response.get("usage") or {})
                            status = response.get("status") or status
                            incomplete = str(
                                (response.get("incomplete_details") or {}).get("reason") or ""
                            )
                        elif kind in ("response.failed", "error"):
                            error = (
                                (event.get("response") or {}).get("error")
                                or event.get("error")
                                or event
                            )
                            message = (
                                error.get("message") if isinstance(error, dict) else str(error)
                            )
                            raise ProviderError(
                                t("provider.status", provider=self.name, status="", message=message)
                            )
                break
            except httpx2.HTTPError as exc:
                raise ProviderError(
                    t("provider.connection", provider=self.name, error=exc), transient=True
                ) from exc

        content: list[dict[str, Any]] = []
        text = "".join(text_parts)
        if text:
            content.append({"type": "text", "text": text})
        for key in order:
            call = calls[key]
            content.append(
                {
                    "type": "tool_use",
                    "id": call["call_id"],
                    "name": call["name"],
                    "input": _parse_arguments(call["arguments"]),
                }
            )
        if calls:
            stop_reason = TOOL_USE
        elif status == "incomplete" and incomplete == "max_output_tokens":
            stop_reason = MAX_TOKENS
        elif status == "incomplete" and incomplete == "content_filter":
            stop_reason = REFUSAL
        else:
            stop_reason = END_TURN
        yield Completed(content=content, stop_reason=stop_reason, usage=usage, model=served_by)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


def _parse_arguments(raw: str) -> dict[str, Any]:
    if not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {"INVALID_JSON": raw}
    return value if isinstance(value, dict) else {"INVALID_JSON": raw}


def _usage(raw: dict[str, Any]) -> Usage:
    prompt = int(raw.get("input_tokens") or 0)
    cached = int((raw.get("input_tokens_details") or {}).get("cached_tokens") or 0)
    return Usage(
        input_tokens=max(prompt - cached, 0),
        output_tokens=int(raw.get("output_tokens") or 0),
        cache_read_tokens=cached,
    )


def _error_text(provider: str, status: int, raw: str) -> str:
    message = raw.strip()[:500]
    try:
        parsed = json.loads(raw)
        error = parsed.get("error", parsed) if isinstance(parsed, dict) else parsed
        if isinstance(error, dict) and (error.get("message") or error.get("detail")):
            message = str(error.get("message") or error.get("detail"))
        elif isinstance(parsed, dict) and parsed.get("detail"):
            message = str(parsed["detail"])
    except json.JSONDecodeError:
        pass
    if status in (401, 403):
        return t("provider.auth", provider=provider) + " " + message
    if status == 429:
        return t("provider.rate_limit", provider=provider, hint=" " + message)
    return t("provider.status", provider=provider, status=status, message=message)


def create(config: ProviderConfig) -> CodexProvider:
    return CodexProvider(config)
