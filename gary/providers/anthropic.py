"""Anthropic provider on the official SDK.

The SDK is imported on first use so that commands which never talk to a model (listing sessions,
showing usage) start without loading it.

With ``subscription = true`` in the provider's config, requests run on the Claude subscription
instead of a Console API key. The token comes from Claude Code, so the request has to look like
Claude Code; see ``gary.subscription`` for what that means and why it is opt-in.
"""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from typing import Any

from gary.config import ProviderConfig
from gary.providers.base import (
    Completed,
    ProviderError,
    StreamEvent,
    TextDelta,
    ThinkingRejected,
    ToolUseStarted,
    Usage,
    parse_retry_after,
)
from gary.providers.callids import with_call_ids
from gary.strings import t
from gary.subscription import (
    OAUTH_BETAS,
    SubscriptionError,
    apply_identity,
    identity_headers,
    resolve_token,
)

# Models that accept the server-side refusal fallback. On a policy decline the API re-runs the
# request on a fallback model inside the same call instead of just stopping.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = frozenset(
    {
        "claude-fable-5-2",
        "claude-fable-5-1",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-sonnet-5-5",
    }
)

# Eager input streaming means the API no longer validates tool input for us, and the SDK raises
# ValueError from the stream when it cannot parse the JSON at all. Re-issue the request a few times.
MAX_JSON_RETRIES = 2

_warned = False
WARNED_MARKER = ".subscription-warned"


def _warn_once() -> None:
    """Say it once, the first time the subscription path is used in this Gary home.

    A marker file in the Gary home remembers it, so later runs stay quiet. If the marker cannot
    be written, it falls back to once per process.
    """
    global _warned
    if _warned:
        return
    _warned = True
    from gary.config import gary_home

    marker = gary_home() / WARNED_MARKER
    if marker.exists():
        return
    print(t("provider.subscription_warning"), file=sys.stderr)
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    except OSError:
        pass


class AnthropicProvider:
    def __init__(self, config: ProviderConfig, *, http_client: Any = None) -> None:
        self.name = config.name
        self._config = config
        self._http_client = http_client
        self._client: Any = None
        self._fallbacks = config.options.get("fallbacks", "default")
        self._subscription = bool(config.options.get("subscription", False))
        self._token: str | None = None

    # -- client -----------------------------------------------------------------------------

    def _build_client(self, *, api_key: str | None = None, auth_token: str | None = None) -> Any:
        from anthropic import AsyncAnthropic

        kwargs: dict[str, Any] = {}
        if auth_token:
            kwargs["auth_token"] = auth_token
            kwargs["default_headers"] = identity_headers()
        elif api_key:
            kwargs["api_key"] = api_key
        if self._config.base_url:
            kwargs["base_url"] = self._config.base_url
        if self._http_client is not None:
            kwargs["http_client"] = self._http_client
        # The agent loop retries with backoff and says so in the UIs (gary.agent.loop), so the
        # SDK must not also retry on its own, silently and with its own waits.
        kwargs["max_retries"] = 0
        # Without an explicit credential the SDK resolves its own: ANTHROPIC_API_KEY,
        # ANTHROPIC_AUTH_TOKEN or a profile from `ant auth login`.
        return AsyncAnthropic(**kwargs)

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = self._build_client(api_key=self._config.resolve_api_key())
        return self._client

    async def _client_for_request(self) -> Any:
        """The client to send this request with, rebuilt when the subscription token has rotated.

        The token lives about eight hours, so a session that runs all day outlives the client it
        started with. Resolving per request also picks up a rotation Claude Code made itself.
        """
        if not self._subscription:
            return self._get_client()
        try:
            token, _source = resolve_token()
        except SubscriptionError as exc:
            raise ProviderError(t("provider.subscription_missing", error=exc)) from exc
        if self._client is None or token != self._token:
            if self._client is not None:
                await self._client.close()
            self._client = self._build_client(auth_token=token)
            self._token = token
            _warn_once()
        return self._client

    # -- request ----------------------------------------------------------------------------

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
        import anthropic

        client = await self._client_for_request()
        messages = with_call_ids(_without_reasoning(messages))

        wire_tools = [{**tool, "eager_input_streaming": True} for tool in tools] if tools else []
        wire_system: Any = system
        back: dict[str, str] = {}
        if self._subscription:
            wire_system, wire_tools, messages, back = apply_identity(system, wire_tools, messages)

        params: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": messages,
            # Caches the longest stable prefix (tools, system, earlier turns) automatically.
            "cache_control": {"type": "ephemeral"},
        }
        if wire_system:
            params["system"] = wire_system
        if wire_tools:
            params["tools"] = wire_tools
        if effort:
            params["output_config"] = {"effort": effort}

        api = client.messages
        betas: list[str] = list(OAUTH_BETAS) if self._subscription else []
        if self._fallbacks and model in FALLBACK_MODELS:
            api = client.beta.messages
            betas.append(FALLBACK_BETA)
            params["fallbacks"] = self._fallbacks
        if self._subscription:
            # The OAuth betas ride the header rather than the ``betas`` parameter, so they are
            # there on both the plain and the beta route.
            params["extra_headers"] = {**identity_headers(), "anthropic-beta": ",".join(betas)}
        elif betas:
            params["betas"] = betas

        final = None
        for attempt in range(MAX_JSON_RETRIES + 1):
            try:
                async with api.stream(**params) as stream:
                    async for event in stream:
                        if event.type == "content_block_delta":
                            if event.delta.type == "text_delta":
                                yield TextDelta(event.delta.text)
                        elif (
                            event.type == "content_block_start"
                            and event.content_block.type == "tool_use"
                        ):
                            name = event.content_block.name or ""
                            yield ToolUseStarted(event.content_block.id, back.get(name, name))
                    final = await stream.get_final_message()
                break
            except ValueError as exc:
                if attempt == MAX_JSON_RETRIES:
                    raise ProviderError(t("provider.bad_tool_json", error=exc)) from exc
            except anthropic.AuthenticationError as exc:
                raise ProviderError(
                    t("provider.auth", provider=self.name), status=exc.status_code
                ) from exc
            except anthropic.RateLimitError as exc:
                wait = exc.response.headers.get("retry-after")
                hint = t("provider.retry_after", seconds=wait) if wait else ""
                raise ProviderError(
                    t("provider.rate_limit", provider=self.name, hint=hint),
                    status=429,
                    retry_after=parse_retry_after(wait),
                ) from exc
            except anthropic.APIStatusError as exc:
                if exc.status_code == 400 and _is_thinking_mismatch(str(exc.message)):
                    raise ThinkingRejected(str(exc.message), status=400) from exc
                status = _real_status(exc)
                raise ProviderError(
                    t(
                        "provider.status",
                        provider=self.name,
                        status=status,
                        message=_api_message(exc),
                    ),
                    status=status,
                    retry_after=parse_retry_after(exc.response.headers.get("retry-after")),
                ) from exc
            except anthropic.APIConnectionError as exc:
                raise ProviderError(
                    t("provider.connection", provider=self.name, error=exc), transient=True
                ) from exc
            except anthropic.AnthropicError as exc:
                raise ProviderError(t("provider.client", provider=self.name, error=exc)) from exc

        assert final is not None
        detail = None
        stop_details = getattr(final, "stop_details", None)
        if final.stop_reason == "refusal" and stop_details is not None:
            parts = [getattr(stop_details, "category", None), stop_details.explanation]
            detail = ": ".join(p for p in parts if p) or None

        usage = final.usage
        yield Completed(
            content=[_block_to_dict(block, back) for block in final.content],
            stop_reason=final.stop_reason or "end_turn",
            usage=Usage(
                input_tokens=usage.input_tokens or 0,
                output_tokens=usage.output_tokens or 0,
                cache_read_tokens=getattr(usage, "cache_read_input_tokens", None) or 0,
                cache_write_tokens=getattr(usage, "cache_creation_input_tokens", None) or 0,
            ),
            model=final.model,
            detail=detail,
        )

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None
            self._token = None


# An error that arrives inside a stream comes with the stream's HTTP 200; its type says what it is.
_STREAM_ERROR_STATUS = {
    "overloaded_error": 529,
    "rate_limit_error": 429,
    "api_error": 500,
    "timeout_error": 504,
}


def _real_status(exc: Any) -> int:
    """The status to judge a failure by: a mid-stream ``overloaded_error`` is a 529, not a 200."""
    status = int(getattr(exc, "status_code", 0) or 0)
    if status >= 400:
        return status
    body = getattr(exc, "body", None)
    error = body.get("error") if isinstance(body, dict) else None
    kind = error.get("type") if isinstance(error, dict) else None
    if kind in _STREAM_ERROR_STATUS:
        return _STREAM_ERROR_STATUS[kind]
    if "overloaded" in str(getattr(exc, "message", "")).lower():
        return 529
    return status


def _api_message(exc: Any) -> str:
    """The API's own sentence, not the SDK's dump of the whole JSON body."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
    return str(exc.message)


def _is_thinking_mismatch(message: str) -> bool:
    lowered = message.lower()
    return "thinking" in lowered and (
        "bound to a different conversation" in lowered or "signature" in lowered
    )


def _without_reasoning(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The history without the ``reasoning`` blocks an OpenAI-compatible model left in it
    (reasoning_content). They are not Anthropic's thinking blocks and the API refuses them."""
    if not any(
        isinstance(b, dict) and b.get("type") == "reasoning"
        for m in messages
        if isinstance(m.get("content"), list)
        for b in m["content"]
    ):
        return messages
    return [
        {**m, "content": [b for b in m["content"] if b.get("type") != "reasoning"]}
        if isinstance(m.get("content"), list)
        else m
        for m in messages
    ]


def _block_to_dict(block: Any, back: dict[str, str] | None = None) -> dict[str, Any]:
    """Text and tool calls in the neutral shape; everything else exactly as the API sent it.

    Thinking blocks have to go back unchanged on later requests, so they are not touched. A tool
    call is translated back to Gary's own name before the loop sees it.
    """
    if block.type == "text":
        return {"type": "text", "text": block.text}
    if block.type == "tool_use":
        return {
            "type": "tool_use",
            "id": block.id,
            "name": (back or {}).get(block.name, block.name),
            "input": block.input,
        }
    return block.to_dict(mode="json")
