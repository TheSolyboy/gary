"""What every model provider has to offer the agent loop.

A provider turns the neutral conversation (see ``gary.store``) into one streaming request and
yields ``TextDelta`` events while the model writes, then exactly one ``Completed`` with the full
assistant message. Tool calls are not executed here; the loop does that.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol

# Normalised stop reasons. Providers map their own values onto these.
END_TURN = "end_turn"
TOOL_USE = "tool_use"
MAX_TOKENS = "max_tokens"
REFUSAL = "refusal"
PAUSE_TURN = "pause_turn"


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolUseStarted:
    """The model has begun writing a tool call. The input is not complete yet."""

    id: str
    name: str


@dataclass(frozen=True)
class Completed:
    content: list[dict[str, Any]]
    stop_reason: str
    usage: Usage
    model: str
    detail: str | None = None


StreamEvent = TextDelta | ToolUseStarted | Completed


class ProviderError(Exception):
    """A request failed in a way the user should see.

    ``status`` is the HTTP status when there was one, ``retry_after`` the seconds the server
    asked to wait (its ``retry-after`` header), and ``transient`` marks a failure without a
    status that may pass by itself, such as a dropped connection. The agent loop decides from
    these whether to try again; providers never retry on their own.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
        transient: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.transient = transient


# Statuses that say "not now" rather than "never": rate limits, overload, server trouble.
RETRY_STATUSES = frozenset({408, 429, 500, 502, 503, 504, 529})


def retryable(exc: ProviderError) -> bool:
    """Whether trying the same request again later can work. Auth errors and bad requests
    (400) cannot, and neither can errors the model's own output caused."""
    if exc.transient:
        return True
    return exc.status is not None and (exc.status in RETRY_STATUSES or exc.status >= 500)


def parse_retry_after(value: str | None) -> float | None:
    """Seconds from a ``retry-after`` header, or None when it is missing or not a number of
    seconds (the HTTP-date form is rare for model APIs and is treated as missing)."""
    if not value:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


class ThinkingRejected(ProviderError):
    """The API refused thinking blocks in the history because the conversation around them
    changed. Removing the blocks and sending the request again is the documented way out."""


class Provider(Protocol):
    name: str

    def stream(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]: ...

    async def aclose(self) -> None: ...
