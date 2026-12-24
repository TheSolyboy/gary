"""HTTP client for the parts of the Hindsight API that Gary uses."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx2

from gary.memory.provider import Memory, MemoryProviderError
from gary.net import tls_options


class MemoryEngineError(MemoryProviderError):
    """Hindsight did not answer, or answered with an error."""

    def __init__(self, message: str, *, invalid_reply: bool = False) -> None:
        self._invalid_reply = invalid_reply
        # Keep treating a ConnectTimeout as an engine that may need starting.
        if "Connect" in message:
            super().__init__(message, outcome="down")
        elif "Timeout" in message:
            super().__init__(message, outcome="timeout")
        else:
            super().__init__(message)

    @property
    def may_have_saved(self) -> bool:
        # A connect or pool timeout is before submission. Failures while sending the
        # request or receiving the response leave the outcome of a write unknown.
        return self._invalid_reply or isinstance(
            self.__cause__,
            (
                httpx2.WriteTimeout,
                httpx2.WriteError,
                httpx2.ReadTimeout,
                httpx2.ReadError,
                httpx2.RemoteProtocolError,
                httpx2.CloseError,
                httpx2.DecodingError,
            ),
        )


# How a list of memories is narrowed to one tag. Measured against Hindsight 1.2.3 on a bank of
# 20 000 memories: "any" and "all" also return every memory that has no tags at all (2025
# memories for a session that has 408), and "exact" leaves out memories with a second tag
# (398). "all_strict" returns exactly the memories that carry the tag.
TAG_MATCH = "all_strict"
READ_SECONDS = 5.0  # for a person looking at the memory; a turn never waits for these
GRAPH_SECONDS = 30.0  # the graph of a thousand memories and 60 000 links takes a second or two


def _quote(value: str) -> str:
    return quote(value, safe="")


def session_tag(session_id: str) -> str:
    """The tag every automatically saved turn of a session carries."""
    return f"session:{session_id}"


class MemoryClient:
    def __init__(
        self, base_url: str, bank: str, *, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        self.bank = bank
        self._client = httpx2.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=httpx2.Timeout(120.0, connect=3.0),
            **tls_options(base_url),
            transport=transport,
        )
        self._bank_path = f"/v1/default/banks/{bank}"

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.request(method, path, **kwargs)
        except httpx2.HTTPError as exc:
            raise MemoryEngineError(f"{type(exc).__name__}: {exc}") from exc
        if response.status_code >= 400:
            raise MemoryEngineError(f"HTTP {response.status_code}: {response.text.strip()[:300]}")
        try:
            return response.json() if response.content else {}
        except (ValueError, RecursionError):
            # A reverse proxy can reply with HTML even after the write landed.
            raise MemoryEngineError("Invalid memory response", invalid_reply=True) from None

    async def retain(
        self,
        content: str,
        *,
        context: str | None = None,
        tags: list[str] | None = None,
        document_id: str | None = None,
        update_mode: str | None = None,
    ) -> dict[str, Any]:
        """Store something. Hindsight extracts the facts in the background.

        With a ``document_id`` and ``update_mode="append"`` the content is added to that
        document instead of replacing it, which is how the turns of one session are kept
        together.
        """
        item: dict[str, Any] = {
            "content": content,
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        if context:
            item["context"] = context
        if tags:
            item["tags"] = tags
        if document_id:
            item["document_id"] = document_id
        if update_mode:
            item["update_mode"] = update_mode
        body = {"items": [item], "async": True}
        return await self._request("POST", f"{self._bank_path}/memories", json=body)

    async def recall(
        self,
        query: str,
        *,
        budget: str = "mid",
        max_tokens: int = 2000,
        wait: float | None = None,
    ) -> list[Memory]:
        body = {"query": query, "budget": budget, "max_tokens": max_tokens}
        extra = {"timeout": wait} if wait is not None else {}
        data = await self._request("POST", f"{self._bank_path}/memories/recall", json=body, **extra)
        results = (data.get("results") or []) if isinstance(data, dict) else None
        if not isinstance(results, list) or any(not isinstance(row, dict) for row in results):
            raise MemoryEngineError("Invalid memory recall response")
        return [
            Memory(
                text=str(result.get("text", "")),
                kind=result.get("type"),
                when=result.get("occurred_start") or result.get("mentioned_at"),
                id=str(result["id"]) if result.get("id") is not None else None,
            )
            for result in results
            if result.get("text")
        ]

    async def reflect(self, query: str, *, budget: str = "mid") -> str:
        body = {"query": query, "budget": budget}
        data = await self._request("POST", f"{self._bank_path}/reflect", json=body)
        return str(data.get("text", "")).strip()

    async def stats(self, *, wait: float | None = None) -> dict[str, Any]:
        extra = {"timeout": wait} if wait is not None else {}
        return await self._request("GET", f"{self._bank_path}/stats", **extra)

    async def timeseries(
        self, *, period: str, time_field: str, wait: float = READ_SECONDS
    ) -> dict[str, Any]:
        """Memories made per bucket of time, by type: ``{"trunc", "buckets": [{"time",
        "world", "experience", "observation"}]}``, padded with empty buckets. Only reads."""
        params = {"period": period, "time_field": time_field}
        return await self._request(
            "GET", f"{self._bank_path}/stats/memories-timeseries", params=params, timeout=wait
        )

    async def documents(
        self, *, limit: int = 10, offset: int = 0, wait: float = READ_SECONDS
    ) -> dict[str, Any]:
        """One page of the documents memories were made from, last changed first:
        ``{"items": [...], "total": n}``. Each item has its id, dates, tags and how many
        memories it gave, not its text. Only reads."""
        params = {"limit": limit, "offset": offset}
        return await self._request(
            "GET", f"{self._bank_path}/documents", params=params, timeout=wait
        )

    async def list_memories(
        self,
        *,
        kind: str | None = None,
        query: str | None = None,
        tags: list[str] | None = None,
        limit: int = 50,
        offset: int = 0,
        wait: float = READ_SECONDS,
    ) -> dict[str, Any]:
        """One page of memories, newest first: ``{"items": [...], "total": n}``. Only reads."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if kind:
            params["type"] = kind
        if query:
            params["q"] = query
        if tags:
            params["tags"] = tags
            params["tags_match"] = TAG_MATCH
        return await self._request(
            "GET", f"{self._bank_path}/memories/list", params=params, timeout=wait
        )

    async def entities(
        self, *, limit: int = 50, offset: int = 0, wait: float = READ_SECONDS
    ) -> dict[str, Any]:
        """One page of the entities Hindsight has found: ``{"items": [...], "total": n}``."""
        params = {"limit": limit, "offset": offset}
        return await self._request(
            "GET", f"{self._bank_path}/entities", params=params, timeout=wait
        )

    async def graph(
        self,
        *,
        kind: str | None = None,
        query: str | None = None,
        tags: list[str] | None = None,
        limit: int = 200,
        wait: float = GRAPH_SECONDS,
    ) -> dict[str, Any]:
        """The newest memories and the links between them, as Hindsight's own constellation
        gets them: ``{"nodes", "edges", "table_rows", "total_units"}``. Only reads."""
        params: dict[str, Any] = {"limit": limit}
        if kind:
            params["type"] = kind
        if query:
            params["q"] = query
        if tags:
            params["tags"] = tags
            params["tags_match"] = TAG_MATCH
        return await self._request("GET", f"{self._bank_path}/graph", params=params, timeout=wait)

    async def memory(self, memory_id: str, *, wait: float = READ_SECONDS) -> dict[str, Any]:
        """One world or experience fact with its entities and tags. Hindsight answers 404 for
        an observation: those are derived, and only come with the list and the graph."""
        return await self._request(
            "GET", f"{self._bank_path}/memories/{_quote(memory_id)}", timeout=wait
        )

    async def update_memory(
        self, memory_id: str, changes: dict[str, Any], *, wait: float = READ_SECONDS * 4
    ) -> dict[str, Any]:
        """Change one fact (``text``, ``context``, ``fact_type``, ``entities``) or its curation
        ``state``. A new text is embedded again and its observations are made again."""
        return await self._request(
            "PATCH", f"{self._bank_path}/memories/{_quote(memory_id)}", json=changes, timeout=wait
        )

    async def session_count(self, session_id: str, *, wait: float = READ_SECONDS) -> int:
        """How many memories Hindsight has made from one session so far. Asks for one row
        and reads the total, so it costs the same on a bank of any size."""
        page = await self.list_memories(tags=[session_tag(session_id)], limit=1, wait=wait)
        return int(page.get("total") or 0)

    async def memory_count(self) -> int:
        """The number of memories in the bank. A bank that does not exist yet has none.

        Read from the list's total, not from /stats: the stats lag behind by up to a minute,
        so right after an import they still said 0.
        """
        try:
            return int((await self.list_memories(limit=1)).get("total") or 0)
        except MemoryEngineError as exc:
            if "HTTP 404" in str(exc):
                return 0
            raise

    async def import_archive(self, archive: Path, *, on_conflict: str = "skip") -> str:
        """Hand a document-transfer archive (from Hindsight's own export) to the bank.

        Hindsight imports it in the background: facts are embedded again, nothing is sent to an
        LLM. Returns the id of that operation.
        """
        with archive.open("rb") as handle:
            data = await self._request(
                "POST",
                f"{self._bank_path}/document-transfer",
                params={"on_conflict": on_conflict},
                files={"file": (archive.name, handle, "application/zip")},
            )
        operation = data.get("operation_id")
        if not operation:
            raise MemoryEngineError(f"the import was not accepted: {data}")
        return str(operation)

    async def operation(self, operation_id: str, *, wait: float | None = None) -> dict[str, Any]:
        extra = {"timeout": wait} if wait is not None else {}
        return await self._request("GET", f"{self._bank_path}/operations/{operation_id}", **extra)

    async def aclose(self) -> None:
        await self._client.aclose()
