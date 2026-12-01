"""The answers of ``GET /v1/memory/graph`` kept per bank and filter.

A whole bank (22 000 memories) takes the engine seconds to send and is MBs of JSON, and the
screens ask for it every time they open. So the daemon keeps the last answer per bank and
filter, with an ETag from its bytes: a client that sends ``If-None-Match`` with that ETag gets
``304 Not Modified`` and nothing else. Before it answers from what it keeps, the daemon asks the
engine for the newest memory and the count with the same filters (one row, milliseconds); when
either changed, or Gary itself changed a memory of that bank (``invalidate``), it loads afresh.

``shape=compact`` is the smaller answer the apps use since API 13: one array per memory, only
what the pictures draw (id, type, when it was saved, the first words, link counts per type).
The detail panel asks for one memory's full text (``find`` answers for observations, which the
engine's single-memory route does not know).
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from gary.memory.browse import LINK_TYPES

# The fields of one memory in the compact shape, in order.
COMPACT_FIELDS = ("id", "fact_type", "saved", "text", *LINK_TYPES)
# How much of a memory's text the compact shape carries: enough for a tooltip.
COMPACT_TEXT = 140
# Ask the engine whether a kept answer is still current at most this often.
CHECK_SECONDS = 3.0
# Load afresh anyway after this long: the engine's consolidation can rewrite an older
# observation without changing the count or the newest memory. Clients paint what they kept,
# so a reload only costs the daemon time.
MAX_AGE_SECONDS = 15 * 60.0
# Answers kept, the newest (each can be MBs), and the bytes they may hold together.
KEEP = 6
KEEP_BYTES = 96 * 1024 * 1024


def _epoch(value: Any) -> int | None:
    if not value:
        return None
    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def compact(graph: dict[str, Any]) -> dict[str, Any]:
    """``graph`` (the shape ``MemoryBrowser.graph`` returns) in the compact shape."""
    nodes = []
    for node in graph["nodes"]:
        text = str(node.get("text") or "")
        links = node.get("links") or {}
        nodes.append(
            [
                node.get("id"),
                node.get("fact_type"),
                _epoch(node.get("mentioned_at") or node.get("date")),
                text if len(text) <= COMPACT_TEXT else text[: COMPACT_TEXT - 1].rstrip() + "…",
                *(int(links.get(kind) or 0) for kind in LINK_TYPES),
            ]
        )
    return {
        "bank": graph["bank"],
        "total": graph["total"],
        "shape": "compact",
        "fields": list(COMPACT_FIELDS),
        "nodes": nodes,
        "edges": graph["edges"],
    }


def _dumps(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


@dataclass
class Entry:
    """One kept answer, as bytes only: a whole bank as Python dicts is ~45 MB, its JSON ~15.

    The memories are kept one JSON text each (``nodes``, found by id through ``index``), so the
    full answer is a join away and ``find`` reads one memory without parsing them all."""

    fingerprint: Any
    checked: float
    head: bytes  # bank and total, the start of the full answer
    nodes: list[bytes]
    index: dict[str, int]
    edges: bytes
    compact_body: bytes
    bodies: dict[str, bytes] = field(default_factory=dict)
    loaded: float = 0.0

    @classmethod
    def build(cls, fingerprint: Any, graph: dict[str, Any], checked: float) -> Entry:
        nodes = [_dumps(node) for node in graph["nodes"]]
        index = {str(node.get("id")): k for k, node in enumerate(graph["nodes"])}
        head = _dumps({"bank": graph["bank"], "total": graph["total"]})[:-1]
        return cls(
            fingerprint=fingerprint,
            checked=checked,
            loaded=checked,
            head=head,
            nodes=nodes,
            index=index,
            edges=_dumps(graph["edges"]),
            compact_body=_dumps(compact(graph)),
        )

    @property
    def size(self) -> int:
        """Roughly the bytes this entry holds."""
        kept = sum(len(body) for body in self.bodies.values())
        return sum(map(len, self.nodes)) + len(self.edges) + len(self.compact_body) + kept

    def body(self, shape: str) -> bytes:
        if shape == "compact":
            return self.compact_body
        # the full answer is joined when asked (milliseconds), not kept twice
        return b"".join(
            (self.head, b',"nodes":[', b",".join(self.nodes), b'],"edges":', self.edges, b"}")
        )

    def etag(self, shape: str) -> str:
        key = f"etag:{shape}"
        if key not in self.bodies:
            self.bodies[key] = hashlib.sha1(self.body(shape)).hexdigest()[:20].encode()
        return f'"{self.bodies[key].decode()}-{shape}"'

    def gzipped(self, shape: str) -> bytes:
        key = f"gzip:{shape}"
        if key not in self.bodies:
            self.bodies[key] = gzip.compress(self.body(shape), compresslevel=5)
        return self.bodies[key]

    def find(self, memory_id: str) -> dict[str, Any] | None:
        at = self.index.get(memory_id)
        if at is None:
            return None
        node = json.loads(self.nodes[at])
        node.pop("links", None)
        return node


class GraphCache:
    """Kept graph answers, newest last; see the module's docstring."""

    def __init__(
        self,
        *,
        check_seconds: float = CHECK_SECONDS,
        keep: int = KEEP,
        keep_bytes: int = KEEP_BYTES,
        max_age: float = MAX_AGE_SECONDS,
    ) -> None:
        self.max_age = max_age
        self.check_seconds = check_seconds
        self.keep = keep
        self.keep_bytes = keep_bytes
        self._entries: OrderedDict[tuple[Any, ...], Entry] = OrderedDict()
        self._locks: dict[tuple[Any, ...], asyncio.Lock] = {}

    async def get(
        self,
        key: tuple[Any, ...],
        fingerprint: Callable[[], Awaitable[Any]],
        load: Callable[[], Awaitable[dict[str, Any]]],
    ) -> Entry:
        """The kept answer for ``key`` when it is still current, else a fresh one. Two asks
        for the same key at once load it once."""
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            entry = self._entries.get(key)
            now = time.monotonic()
            if entry is not None and now - entry.checked < self.check_seconds:
                self._entries.move_to_end(key)
                return entry
            mark = await fingerprint()
            fresh = entry is not None and now - entry.loaded < self.max_age
            if entry is not None and fresh and entry.fingerprint == mark:
                entry.checked = now
                self._entries.move_to_end(key)
                return entry
            graph = await load()
            # encoding a whole bank is about a second of CPU: off the loop, so running chats
            # keep streaming meanwhile
            entry = await asyncio.to_thread(Entry.build, mark, graph, time.monotonic())
            self._entries[key] = entry
            self._entries.move_to_end(key)
            while len(self._entries) > 1 and (
                len(self._entries) > self.keep
                or sum(kept.size for kept in self._entries.values()) > self.keep_bytes
            ):
                old, _ = self._entries.popitem(last=False)
                self._locks.pop(old, None)
            return entry

    def invalidate(self, bank: str | None = None) -> None:
        """Forget the answers of ``bank`` (all with None): Gary changed one of its memories."""
        for key in list(self._entries):
            if bank is None or key[0] == bank:
                del self._entries[key]

    def find(self, bank: str, memory_id: str) -> dict[str, Any] | None:
        """One memory as a kept answer has it, full text included, or None."""
        for key, entry in reversed(self._entries.items()):
            if key[0] != bank:
                continue
            found = entry.find(memory_id)
            if found is not None:
                return found
        return None
