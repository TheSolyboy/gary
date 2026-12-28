"""Long-term memory for one bank. Gary decides when to search and what to save.

Providers translate failures into MemoryProviderError and let cancellation through.
A search returns the best matches first, within the requested token budget.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol


class MemoryProviderError(Exception):
    """A failed request. A connection failure can prompt Gary to start a local engine."""

    def __init__(
        self, message: str, *, outcome: Literal["error", "down", "timeout"] = "error"
    ) -> None:
        super().__init__(message)
        self.outcome = outcome

    @property
    def may_have_saved(self) -> bool:
        """If a write timed out, the reply may have been lost after it was accepted."""
        return self.outcome == "timeout"


@dataclass(frozen=True)
class Memory:
    text: str
    kind: str | None = None
    when: str | None = None
    id: str | None = None  # the engine's id, so a client can point at the memory itself

    def wire(self, limit: int = 400) -> dict[str, str | None]:
        """What a client gets to show it: id, text (cut at ``limit``), kind and date."""
        text = self.text.strip()
        if len(text) > limit:
            text = text[: limit - 1].rstrip() + "\u2026"
        return {"id": self.id, "text": text, "kind": self.kind, "when": self.when}

    def line(self) -> str:
        date = f" ({self.when[:10]})" if self.when else ""
        return f"- {self.text.strip()}{date}"


@dataclass(frozen=True)
class RecallRequest:
    query: str
    session_id: str | None
    budget: str
    max_tokens: int
    wait: float | None = None  # transport timeout, separate from how long the turn waits


@dataclass(frozen=True)
class TurnToRemember:
    session_id: str
    speaker: str
    user_text: str
    answer: str
    occurred_at: datetime


@dataclass(frozen=True)
class NoteToRemember:
    """An explicit memory_retain call, independent of automatic turn saving."""

    session_id: str | None
    content: str
    context: str | None = None


type RetainRequest = TurnToRemember | NoteToRemember


@dataclass(frozen=True)
class SaveReceipt:
    """The final outcome, with any new facts the provider can identify."""

    outcome: Literal["saved", "failed", "unknown"]
    memories: tuple[Memory, ...] = ()


@dataclass(frozen=True)
class PendingSave:
    """Gary waits separately so the next turn can be submitted in the meantime.

    Some engines need another request for the new facts. Losing that preview must
    never undo a confirmed receipt.
    """

    wait: Callable[[], Awaitable[SaveReceipt]]
    preview: Callable[[], Awaitable[list[Memory]]] | None = None


@dataclass(frozen=True)
class MemoryCapabilities:
    reflect: Callable[[str, str], Awaitable[str]] | None = None  # query, budget
    extracts_in_background: bool = False  # what to tell the model after a manual save


class MemoryProvider(Protocol):
    @property
    def capabilities(self) -> MemoryCapabilities: ...

    async def recall(self, request: RecallRequest) -> list[Memory]: ...

    async def retain(self, request: RetainRequest) -> SaveReceipt | PendingSave: ...

    async def aclose(self) -> None: ...
