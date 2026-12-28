"""HTTP client for the parts of the Hindsight API that Gary uses."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx2

from gary.net import tls_options
from gary.strings import t


class MemoryEngineError(Exception):
    """Hindsight did not answer, or answered with an error."""


class MemoryAuthenticationError(MemoryEngineError):
    """The external memory credential could not be used."""


def _echoes_key(value: Any, key: str) -> bool:
    if isinstance(value, str):
        return key in value
    if isinstance(value, dict):
        return any(key in name or _echoes_key(item, key) for name, item in value.items())
    return isinstance(value, list) and any(_echoes_key(item, key) for item in value)


def _loopback(host: str) -> bool:
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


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


class MemoryClient:
    def __init__(
        self, base_url: str, bank: str, *, api_key_env: str | None = None, transport: Any = None
    ) -> None:
        self.bank = bank
        self._api_key_env = api_key_env
        if api_key_env is not None:
            try:
                base_url = str(httpx2.URL(base_url))
            except httpx2.InvalidURL:
                # Leave the client unusable for memory requests without aborting chat startup.
                base_url = ""
        self._client = httpx2.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=httpx2.Timeout(120.0, connect=3.0),
            follow_redirects=False,
            # A plaintext loopback request must never use an environment proxy.
            trust_env=api_key_env is None or not base_url.lower().startswith("http://"),
            **tls_options(base_url),
            transport=transport,
        )
        self._bank_path = f"/v1/default/banks/{bank}"

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx2.Response:
        if self._api_key_env is None:
            try:
                return await self._client.request(method, path, **kwargs)
            except httpx2.HTTPError as exc:
                raise MemoryEngineError(f"{type(exc).__name__}: {exc}") from exc

        base = self._client.base_url
        if (
            base.userinfo
            or base.query
            or base.fragment
            or not (
                base.scheme == "https"
                and base.host
                or base.scheme == "http"
                and _loopback(base.host)
            )
        ):
            raise MemoryAuthenticationError(t("memory.auth_url"))
        key = os.environ.get(self._api_key_env, "")
        if not key.strip():
            raise MemoryAuthenticationError(t("memory.auth_missing", name=self._api_key_env))
        if not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", key):
            raise MemoryAuthenticationError(t("memory.auth_invalid", name=self._api_key_env))

        request = self._client.build_request(method, path, **kwargs)
        if path.startswith("//") or (
            request.url.copy_with(path="/", params=None, fragment=None) != base.copy_with(path="/")
        ):
            raise MemoryAuthenticationError(t("memory.auth_origin"))
        request.headers["Authorization"] = f"Bearer {key}"
        try:
            response = await self._client.send(request)
        except httpx2.HTTPError as exc:
            # Exception details may contain headers or other data from the remote service.
            raise MemoryEngineError(type(exc).__name__) from None
        if response.status_code in (401, 403):
            raise MemoryAuthenticationError(t("memory.auth_rejected", status=response.status_code))
        if response.status_code >= 300:
            # The backend may echo the credential in a response body or redirect location.
            raise MemoryEngineError(f"HTTP {response.status_code}")
        return response

    async def healthy(self, wait: float) -> bool:
        return (await self._send("GET", "/health", timeout=wait)).status_code == 200

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self._send(method, path, **kwargs)
        if response.status_code >= 400:
            raise MemoryEngineError(f"HTTP {response.status_code}: {response.text.strip()[:300]}")
        try:
            data = response.json() if response.content else {}
        except ValueError:
            if self._api_key_env is None:
                raise
            raise MemoryEngineError(t("memory.invalid_response")) from None
        if self._api_key_env is not None:
            key = response.request.headers["Authorization"].removeprefix("Bearer ")
            # Strip no data silently. A reply quoting the credential cannot be passed to callers.
            if _echoes_key(data, key):
                raise MemoryEngineError(t("memory.auth_reflected"))
        return data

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
        return [
            Memory(
                text=str(result.get("text", "")),
                kind=result.get("type"),
                when=result.get("occurred_start") or result.get("mentioned_at"),
                id=str(result["id"]) if result.get("id") is not None else None,
            )
            for result in data.get("results") or []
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
