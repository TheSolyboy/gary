"""OpenAI-compatible provider: OpenAI, OpenRouter and local servers (Ollama, llama.cpp, vLLM).

Talks to ``/chat/completions`` with streaming over plain HTTP, so no extra SDK is loaded.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx2

from gary.config import ProviderConfig
from gary.net import tls_options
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

_FINISH = {
    "stop": END_TURN,
    "tool_calls": TOOL_USE,
    "function_call": TOOL_USE,
    "length": MAX_TOKENS,
    "content_filter": REFUSAL,
}


# Chat Completions endpoints stop at these; Gary's xhigh and max have no word of their own there.
EFFORT = {"low": "low", "medium": "medium", "high": "high", "xhigh": "high", "max": "high"}

# What the stream calls the model's reasoning: reasoning_content (Qwen, DeepSeek, llama.cpp,
# vLLM) or reasoning (newer vLLM, Ollama, OpenRouter). It is sent back as reasoning_content.
REASONING_FIELDS = ("reasoning_content", "reasoning")


def to_openai_messages(
    system: str,
    messages: list[dict[str, Any]],
    *,
    reasoning_for: tuple[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Convert the neutral conversation to Chat Completions messages.

    Tool results become ``tool`` messages, images and PDFs become content parts, and blocks only
    Anthropic understands are left out. ``reasoning_for`` is the (provider, model) this request
    goes to when it takes ``reasoning_content`` back: only a ``reasoning`` block that this very
    pair wrote is sent, so another model's or provider's reasoning never reaches it.
    """
    out: list[dict[str, Any]] = []
    if system:
        out.append({"role": "system", "content": system})
    for message in messages:
        blocks = message["content"]
        if message["role"] == "assistant":
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            calls = [
                {
                    "id": b["id"],
                    "type": "function",
                    "function": {"name": b["name"], "arguments": json.dumps(b.get("input", {}))},
                }
                for b in blocks
                if b.get("type") == "tool_use"
            ]
            if not text and not calls:
                continue
            entry: dict[str, Any] = {"role": "assistant", "content": text or None}
            reasoning = "".join(
                str(b.get("reasoning") or "")
                for b in blocks
                if b.get("type") == "reasoning"
                and reasoning_for is not None
                and (b.get("provider"), b.get("model")) == reasoning_for
            )
            if reasoning:
                entry["reasoning_content"] = reasoning
            if calls:
                entry["tool_calls"] = calls
            out.append(entry)
            continue

        for block in blocks:
            if block.get("type") == "tool_result":
                content = block.get("content", "")
                out.append(
                    {
                        "role": "tool",
                        "tool_call_id": block["tool_use_id"],
                        "content": content if isinstance(content, str) else json.dumps(content),
                    }
                )
        if any(b.get("type") in ("image", "document") for b in blocks):
            wanted = ("text", "image", "document")
            parts = [p for p in (_user_part(b) for b in blocks if b.get("type") in wanted) if p]
            if parts:
                out.append({"role": "user", "content": parts})
            continue
        text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        if text:
            out.append({"role": "user", "content": text})
    return out


def _user_part(block: dict[str, Any]) -> dict[str, Any] | None:
    """One block of a user message as a Chat Completions content part: text, an image as a
    data URL, or a PDF as a file part (OpenAI and OpenRouter read those)."""
    kind = block.get("type")
    if kind == "text":
        text = block.get("text", "")
        return {"type": "text", "text": text} if text else None
    source = block.get("source") or {}
    if source.get("type") != "base64":
        return None
    url = f"data:{source.get('media_type', '')};base64,{source.get('data', '')}"
    if kind == "image":
        return {"type": "image_url", "image_url": {"url": url}}
    name = block.get("title") or "file.pdf"
    return {"type": "file", "file": {"filename": name, "file_data": url}}


def to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool["input_schema"],
            },
        }
        for tool in tools
    ]


class OpenAICompatProvider:
    def __init__(self, config: ProviderConfig, *, transport: Any = None) -> None:
        self.name = config.name
        self._config = config
        self._transport = transport
        self._client: httpx2.AsyncClient | None = None
        # Both are off unless the provider's table says true: an endpoint that does not know a
        # field may refuse the whole request, which is worse than an effort that is ignored.
        self._send_effort = config.options.get("reasoning_effort") is True
        self._keep_reasoning = config.options.get("reasoning_content") is True

    def _get_client(self) -> httpx2.AsyncClient:
        if self._client is None:
            headers = {"Content-Type": "application/json"}
            api_key = self._config.resolve_api_key()
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            self._client = httpx2.AsyncClient(
                base_url=(self._config.base_url or "").rstrip("/"),
                headers=headers,
                timeout=httpx2.Timeout(600.0, connect=15.0),
                **tls_options(self._config.base_url),
                transport=self._transport,
            )
        return self._client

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
        if "api.openai.com" in (self._config.base_url or ""):
            # OpenAI's own limit. Others get their ids back as they wrote them: Kimi asks for that.
            messages = with_call_ids(messages, 40)
        body: dict[str, Any] = {
            "model": model,
            "messages": to_openai_messages(
                system, messages, reasoning_for=(self.name, model) if self._keep_reasoning else None
            ),
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            body["tools"] = to_openai_tools(tools)
        # The name of the output cap differs between servers, so it is only sent when the
        # provider config names the field, for example max_tokens_field = "max_completion_tokens".
        cap_field = self._config.options.get("max_tokens_field")
        if cap_field:
            body[cap_field] = max_tokens
        extra_body = self._config.options.get("extra_body", {})
        # What the user wrote in extra_body wins, including the other spelling of the same thing.
        if (
            self._send_effort
            and effort in EFFORT
            and not {"reasoning_effort", "reasoning"} & set(extra_body)
        ):
            body["reasoning_effort"] = EFFORT[effort]
        body.update(extra_body)

        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        calls: dict[int, dict[str, str]] = {}
        finish: str | None = None
        usage = Usage()
        served_by = model

        try:
            async with self._get_client().stream("POST", "/chat/completions", json=body) as resp:
                if resp.status_code >= 400:
                    raw = (await resp.aread()).decode("utf-8", "replace")
                    raise ProviderError(
                        _error_text(self.name, resp.status_code, raw),
                        status=resp.status_code,
                        retry_after=parse_retry_after(resp.headers.get("retry-after")),
                    )
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("error"):
                        message = chunk["error"].get("message", str(chunk["error"]))
                        raise ProviderError(
                            t("provider.status", provider=self.name, status="", message=message)
                        )
                    served_by = chunk.get("model") or served_by
                    if chunk.get("usage"):
                        usage = _usage(chunk["usage"])
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if self._keep_reasoning:
                            for field in REASONING_FIELDS:
                                if isinstance(delta.get(field), str) and delta[field]:
                                    reasoning_parts.append(delta[field])
                                    break
                        if delta.get("content"):
                            text_parts.append(delta["content"])
                            yield TextDelta(delta["content"])
                        for call in delta.get("tool_calls") or []:
                            index = call.get("index", 0)
                            slot = calls.get(index)
                            if slot is None:
                                slot = calls[index] = {"id": "", "name": "", "arguments": ""}
                            function = call.get("function") or {}
                            announced = bool(slot["name"])
                            slot["id"] = slot["id"] or call.get("id") or ""
                            slot["name"] += function.get("name") or ""
                            slot["arguments"] += function.get("arguments") or ""
                            if slot["name"] and not announced:
                                yield ToolUseStarted(slot["id"], slot["name"])
                        if choice.get("finish_reason"):
                            finish = choice["finish_reason"]
        except httpx2.HTTPError as exc:
            raise ProviderError(
                t("provider.connection", provider=self.name, error=exc), transient=True
            ) from exc

        content: list[dict[str, Any]] = []
        text = "".join(text_parts)
        reasoning = "".join(reasoning_parts)
        if reasoning and (text or calls):  # never a message of nothing but reasoning
            # First, as Anthropic's thinking blocks are. Marked with who wrote it: see
            # to_openai_messages.
            content.append(
                {"type": "reasoning", "reasoning": reasoning, "provider": self.name, "model": model}
            )
        if text:
            content.append({"type": "text", "text": text})
        for index in sorted(calls):
            slot = calls[index]
            content.append(
                {
                    "type": "tool_use",
                    "id": slot["id"] or f"call_{index}",
                    "name": slot["name"],
                    "input": _parse_arguments(slot["arguments"]),
                }
            )

        stop_reason = _FINISH.get(finish or "stop", END_TURN)
        if calls and stop_reason == END_TURN:
            stop_reason = TOOL_USE  # some local servers report "stop" on a tool call
        yield Completed(content=content, stop_reason=stop_reason, usage=usage, model=served_by)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


def _parse_arguments(raw: str) -> dict[str, Any]:
    """Tool arguments as an object. Unparseable input is kept so the loop can report it back."""
    if not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {"INVALID_JSON": raw}
    return value if isinstance(value, dict) else {"INVALID_JSON": raw}


def _usage(raw: dict[str, Any]) -> Usage:
    prompt = int(raw.get("prompt_tokens") or 0)
    cached = int((raw.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    return Usage(
        input_tokens=max(prompt - cached, 0),
        output_tokens=int(raw.get("completion_tokens") or 0),
        cache_read_tokens=cached,
    )


def _error_text(provider: str, status: int, raw: str) -> str:
    message = raw.strip()[:500]
    try:
        parsed = json.loads(raw)
        error = parsed.get("error", parsed) if isinstance(parsed, dict) else parsed
        if isinstance(error, dict) and error.get("message"):
            message = str(error["message"])
    except json.JSONDecodeError:
        pass
    if status in (401, 403):
        return t("provider.auth", provider=provider)
    if status == 429:
        return t("provider.rate_limit", provider=provider, hint="")
    return t("provider.status", provider=provider, status=status, message=message)
