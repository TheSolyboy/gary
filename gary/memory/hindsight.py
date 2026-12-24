"""Gary Memory, whether Gary starts the engine itself or connects to memory.url."""

from __future__ import annotations

import asyncio
import json
import time
from functools import partial

import httpx2

from gary.config import Config
from gary.memory.client import MemoryClient, MemoryEngineError, session_tag
from gary.memory.provider import (
    Memory,
    MemoryCapabilities,
    NoteToRemember,
    PendingSave,
    RecallRequest,
    RetainRequest,
    SaveReceipt,
)
from gary.memory.service import MemoryService

WATCH_SECONDS = 900.0  # how long a save is followed while Hindsight extracts its facts
POLL_SECONDS = 1.5
OPERATION_DONE = ("completed", "failed", "cancelled")
SNAPSHOT = 100  # a session's newest memories read before a save, to tell the new ones after
TURN_CONTEXT = "conversation between the user and the AI agent Gary"


def _wording(text: str) -> str:
    """A fact's words, without the details the engine appends (`` | When: ...``)."""
    return " ".join(text.split(" | ")[0].lower().split()).rstrip(".")


class HindsightProvider:
    def __init__(
        self, config: Config, *, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        self.service = MemoryService(config)
        self.client = MemoryClient(self.service.base_url, config.memory.bank, transport=transport)
        self._told: dict[str, set[str]] = {}  # ids already given as saved, by session

    @property
    def capabilities(self) -> MemoryCapabilities:
        return MemoryCapabilities(reflect=self._reflect, extracts_in_background=True)

    async def _reflect(self, query: str, budget: str) -> str:
        return await self.client.reflect(query, budget=budget)

    async def recall(self, request: RecallRequest) -> list[Memory]:
        return await self.client.recall(
            request.query, budget=request.budget, max_tokens=request.max_tokens, wait=request.wait
        )

    async def retain(self, request: RetainRequest) -> SaveReceipt | PendingSave:
        session_id = request.session_id
        before = await self._session_ids(session_id) if session_id else None
        if isinstance(request, NoteToRemember):
            accepted = await self.client.retain(
                request.content,
                context=request.context,
                tags=[session_tag(session_id)] if session_id else None,
            )
        else:
            # Append two messages to one document per session so Hindsight sees the
            # conversation as a whole and extracts the facts itself.
            now = request.occurred_at.isoformat(timespec="seconds")
            turn = [
                {
                    "role": "user",
                    "content": f"{request.speaker}: {request.user_text}",
                    "timestamp": now,
                },
                {"role": "assistant", "content": f"Assistant: {request.answer}", "timestamp": now},
            ]
            accepted = await self.client.retain(
                json.dumps(turn, ensure_ascii=False),
                context=TURN_CONTEXT,
                tags=[session_tag(request.session_id)],
                document_id=request.session_id,
                update_mode="append",
            )
        if not isinstance(accepted, dict):
            return SaveReceipt("unknown")
        if accepted.get("success") is False:
            return SaveReceipt("failed")
        operation = accepted.get("operation_id")
        if not isinstance(operation, str) or not operation:
            # A server can finish the request synchronously. An empty reply or
            # an async acknowledgement without an operation cannot confirm a save.
            if accepted.get("success") is True and accepted.get("async") is False:
                return SaveReceipt("saved")
            return SaveReceipt("unknown")
        return PendingSave(
            partial(self._watch_save, str(operation)),
            partial(self._new_memories, session_id, before) if session_id else None,
        )

    async def _watch_save(self, operation: str) -> SaveReceipt:
        deadline = time.monotonic() + WATCH_SECONDS
        while time.monotonic() < deadline:
            await asyncio.sleep(POLL_SECONDS)
            try:
                status = (await self.client.operation(operation, wait=5.0)).get("status")
            except MemoryEngineError as exc:
                if "HTTP 404" in str(exc):
                    status = "not_found"
                else:
                    continue  # a moment without an answer is not a failed save
            if status == "not_found":
                return SaveReceipt("unknown")
            if status in OPERATION_DONE:
                if status in ("failed", "cancelled"):
                    return SaveReceipt("failed")
                return SaveReceipt("saved")
        return SaveReceipt("unknown")

    async def _session_ids(self, session_id: str) -> dict[str, str] | None:
        """The session's newest memories before a save, id to text, or None when they cannot
        be read."""
        try:
            page = await self.client.list_memories(
                tags=[session_tag(session_id)], limit=SNAPSHOT, wait=5.0
            )
        except MemoryEngineError:
            return None
        return {str(item.get("id")): str(item.get("text", "")) for item in page.get("items") or []}

    async def _new_memories(self, session_id: str, before: dict[str, str] | None) -> list[Memory]:
        """What a save that just finished made, as far as it can be told: the session's newest
        facts that were not there before it, by id and by wording.

        The wording counts because a session is one document that each turn is appended to,
        and the engine extracts a small document again as a whole: the facts of earlier turns
        come back with new ids. One it words differently the second time still counts as new.
        Observations come later from consolidation, so they are left out. Empty when it
        cannot be told."""
        if before is None:
            return []
        try:
            page = await self.client.list_memories(
                tags=[session_tag(session_id)], limit=SNAPSHOT, wait=5.0
            )
        except MemoryEngineError:
            return []
        told = self._told.setdefault(session_id, set())
        known = {_wording(text) for text in before.values()}
        found = []
        for item in page.get("items") or []:
            memory_id = str(item.get("id"))
            kind = item.get("fact_type") or item.get("type")
            text = str(item.get("text", ""))
            if memory_id in before or memory_id in told or kind == "observation":
                continue
            if _wording(text) in known:
                continue
            known.add(_wording(text))
            memory = Memory(
                text=text,
                kind=kind,
                when=item.get("occurred_start") or item.get("mentioned_at") or item.get("date"),
                id=memory_id,
            )
            found.append(memory)
        told.update(m.id for m in found if m.id)
        return found

    async def aclose(self) -> None:
        await self.client.aclose()
