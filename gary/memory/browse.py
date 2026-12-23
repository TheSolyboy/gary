"""Reading the memory bank for a person: ``/memory-view`` and the count in the status line.

Everything here only reads, except ``edit`` and ``forget``, which only ``gary serve``'s
``PATCH``/``DELETE /v1/memory/memories/{id}`` call when a person asks for it in the desktop app.
Reading never starts Hindsight, never writes, and never starts a consolidation, so opening the
view costs nothing but a few GET requests. ``gary serve`` uses the same class for its
``/v1/memory`` routes, so the terminal shows the same thing either way.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from gary.config import Config
from gary.memory.client import MemoryClient, MemoryEngineError, session_tag
from gary.strings import t

if TYPE_CHECKING:
    from gary.memory.manager import MemoryManager

OFF, NOT_INSTALLED, DOWN, FAILED = "off", "not_installed", "down", "failed"
KINDS = ("world", "experience", "observation")
COUNT_SECONDS = 1.5  # the status line gives up on the count after this

# The fields of a memory the view shows. Hindsight sends more; the rest stays behind.
_FIELDS = (
    "id",
    "text",
    "fact_type",
    "date",
    "mentioned_at",
    "occurred_start",
    "entities",
    "tags",
    "proof_count",
    "context",
    "document_id",
    "state",
)


class MemoryUnavailable(Exception):
    """The memory cannot be read: it is off, not installed, not running, or answered with an
    error. ``message`` is one plain line that says so and what to do about it."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class MemoryNotFound(Exception):
    """No fact with that id: it is gone, or it is an observation, which cannot be changed."""


class MemoryRefused(Exception):
    """Hindsight would not make the change; the message says why."""


# What a person may change in one memory, and the reason stored with one they delete.
EDITABLE = ("text", "context", "fact_type", "entities")
EDITABLE_KINDS = ("world", "experience")
FORGET_REASON = "deleted in Gary"


def check_changes(body: Any) -> dict[str, Any]:
    """The changes in a ``PATCH /v1/memory/memories/{id}`` body, checked. Raises ValueError
    with a line for the person when something is wrong."""
    if not isinstance(body, dict):
        raise ValueError("the body must be a JSON object")
    unknown = sorted(set(body) - set(EDITABLE))
    if unknown:
        raise ValueError(f"cannot change {', '.join(unknown)}; only {', '.join(EDITABLE)}")
    changes: dict[str, Any] = {}
    if "text" in body:
        text = body["text"]
        if not isinstance(text, str) or not text.strip():
            raise ValueError("text must be a non-empty string")
        changes["text"] = text.strip()
    if "context" in body:
        if not isinstance(body["context"], str):
            raise ValueError("context must be a string")
        changes["context"] = body["context"].strip()
    if "fact_type" in body:
        if body["fact_type"] not in EDITABLE_KINDS:
            raise ValueError(f"fact_type must be {' or '.join(EDITABLE_KINDS)}")
        changes["fact_type"] = body["fact_type"]
    if "entities" in body:
        entities = body["entities"]
        if not isinstance(entities, list) or not all(isinstance(e, str) for e in entities):
            raise ValueError("entities must be a list of names")
        changes["entities"] = list(dict.fromkeys(e.strip() for e in entities if e.strip()))
    if not changes:
        raise ValueError(f"nothing to change; send any of {', '.join(EDITABLE)}")
    return changes


def _home_path(path: Path) -> str:
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def unavailable(config: Config, reason: str, error: str = "") -> MemoryUnavailable:
    settings = config.memory
    if reason == OFF:
        message = t("memview.off", path=_home_path(config.home / "config.toml"))
    elif reason == NOT_INSTALLED:
        message = t("memview.not_installed")
    elif reason == DOWN and settings.url:
        message = t("memview.down_external", url=settings.url)
    elif reason == DOWN:
        message = t("memview.down")
    else:
        message = t("memview.failed", error=error)
    return MemoryUnavailable(reason, message)


def _memory(item: dict[str, Any]) -> dict[str, Any]:
    out = {key: item.get(key) for key in _FIELDS}
    entities = item.get("entities")
    if isinstance(entities, str):  # the list endpoint sends them as one comma-separated string
        out["entities"] = [part.strip() for part in entities.split(",") if part.strip()]
    elif not isinstance(entities, list):
        out["entities"] = []
    out["tags"] = list(item.get("tags") or [])
    out["fact_type"] = item.get("fact_type") or item.get("type")
    return out


# The link types as Hindsight names them, and one bit each. A pair of memories can be linked in
# several ways; the view draws one line and counts each type.
LINK_TYPES = ("semantic", "temporal", "entity", "causal")
LINK_BITS = {"semantic": 1, "temporal": 2, "entity": 4, "causal": 8}
_HINDSIGHT_LINKS = {"semantic": "semantic", "temporal": "temporal", "entity": "entity"}
_HINDSIGHT_LINKS["caused_by"] = "causal"


def compact_graph(data: dict[str, Any], *, bank: str, links: bool = True) -> dict[str, Any]:
    """Hindsight's ``/graph`` answer in the shape the view uses. See ``MemoryBrowser.graph``."""
    rows = {str(row.get("id")): row for row in data.get("table_rows") or [] if row.get("id")}
    nodes: list[dict[str, Any]] = []
    index: dict[str, int] = {}
    for raw in data.get("nodes") or []:
        node = raw.get("data", raw) if isinstance(raw, dict) else {}
        key = str(node.get("id") or "")
        if not key or key in index:
            continue
        row = rows.get(key) or {}
        date = row.get("mentioned_at") or row.get("date") or node.get("date")
        memory = _memory({**node, **row, "date": date})
        memory["links"] = dict.fromkeys(LINK_TYPES, 0)
        index[key] = len(nodes)
        nodes.append(memory)
    pairs: dict[tuple[int, int], list[Any]] = {}
    for raw in data.get("edges") or []:
        edge = raw.get("data", raw) if isinstance(raw, dict) else {}
        a, b = index.get(str(edge.get("source"))), index.get(str(edge.get("target")))
        kind = _HINDSIGHT_LINKS.get(str(edge.get("linkType") or edge.get("link_type") or ""))
        if a is None or b is None or a == b or kind is None:
            continue
        nodes[a]["links"][kind] += 1
        nodes[b]["links"][kind] += 1
        if not links:
            continue
        pair = (a, b) if a < b else (b, a)
        weight = float(edge.get("weight") or 0.0)
        found = pairs.get(pair)
        if found is None:
            pairs[pair] = [pair[0], pair[1], round(weight, 3), LINK_BITS[kind]]
        else:
            found[2] = max(found[2], round(weight, 3))
            found[3] |= LINK_BITS[kind]
    return {
        "bank": bank,
        "total": int(data.get("total_units") or len(nodes)),
        "nodes": nodes,
        "edges": list(pairs.values()),
    }


# The ranges Hindsight buckets memories over, and the times it can bucket them by.
PERIODS = ("1h", "12h", "1d", "7d", "30d", "90d")
TIME_FIELDS = ("created_at", "mentioned_at", "occurred_start")


def check_timeseries(period: str, time_field: str) -> None:
    """Raise ValueError with a line for the person when the range or the time is unknown.
    Hindsight itself falls back to ``created_at`` without a word, which would mislead."""
    if period not in PERIODS:
        raise ValueError(f"period must be one of {', '.join(PERIODS)}")
    if time_field not in TIME_FIELDS:
        raise ValueError(f"time_field must be one of {', '.join(TIME_FIELDS)}")


def _document(item: dict[str, Any]) -> dict[str, Any]:
    tags = [str(tag) for tag in item.get("tags") or []]
    session = next((tag[len("session:") :] for tag in tags if tag.startswith("session:")), None)
    params = item.get("retain_params")
    if not isinstance(params, dict):
        params = {}
    return {
        "id": str(item.get("id") or ""),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at") or item.get("created_at"),
        "memories": int(item.get("memory_unit_count") or 0),
        "context": str(params.get("context") or "")[:120] or None,
        "session": session,
        "title": None,
        "gary_session": False,
    }


def _entity(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": item.get("id"),
        "name": item.get("canonical_name") or "",
        "mentions": int(item.get("mention_count") or 0),
        "first_seen": item.get("first_seen"),
        "last_seen": item.get("last_seen"),
    }


class MemoryBrowser:
    """Browse the configured Hindsight bank, sharing its client when Gary is running."""

    def __init__(
        self,
        config: Config,
        *,
        client: MemoryClient | None = None,
        transport: Any = None,
        manager: MemoryManager | None = None,
    ) -> None:
        self.config = config
        self._manager = manager
        self._client = client
        self._transport = transport
        self._owned = False

    @property
    def bank(self) -> str:
        return self.config.memory.bank

    def _ready(self) -> MemoryClient:
        if not self.config.memory.enabled:
            raise unavailable(self.config, OFF)
        if self._manager is not None:
            # Never open another engine's bank when this provider has no browser.
            if self._manager.client is None:
                raise MemoryUnavailable(FAILED, t("memview.unsupported"))
            return self._manager.client
        if self._client is None:
            from gary.memory.service import MemoryService

            service = MemoryService(self.config)
            if not service.installed:
                raise unavailable(self.config, NOT_INSTALLED)
            self._client = MemoryClient(
                service.base_url, self.config.memory.bank, transport=self._transport
            )
            self._owned = True
        return self._client

    async def _call(self, request: Any) -> dict[str, Any]:
        try:
            return await request
        except MemoryEngineError as exc:
            text = str(exc)
            if "Connect" in text or "Timeout" in text:
                raise unavailable(self.config, DOWN) from exc
            if "HTTP 404" in text:  # the bank does not exist yet: nothing has been saved
                return {}
            raise unavailable(self.config, FAILED, text) from exc

    async def stats(self) -> dict[str, Any]:
        client = self._ready()
        data = await self._call(client.stats(wait=5.0))
        by_kind = data.get("nodes_by_fact_type") or {}
        by_link: dict[str, int] = dict.fromkeys(LINK_TYPES, 0)
        for name, count in (data.get("links_by_link_type") or {}).items():
            kind = _HINDSIGHT_LINKS.get(str(name))
            if kind is not None:
                by_link[kind] += int(count or 0)
        return {
            "bank": self.bank,
            "total": int(data.get("total_nodes") or 0),
            "kinds": {kind: int(by_kind.get(kind) or 0) for kind in KINDS},
            "documents": int(data.get("total_documents") or 0),
            "links": int(data.get("total_links") or sum(by_link.values())),
            "links_by_type": by_link,
            "pending_consolidation": int(data.get("pending_consolidation") or 0),
        }

    async def timeseries(
        self, *, period: str = "7d", time_field: str = "created_at"
    ) -> dict[str, Any]:
        """How many memories of each type were made per bucket of time over ``period`` (see
        ``PERIODS``): hours for a day, days for a week and longer. ``time_field`` is when a
        memory was saved (``created_at``) or when what it says was said or happened."""
        check_timeseries(period, time_field)
        client = self._ready()
        data = await self._call(client.timeseries(period=period, time_field=time_field))
        buckets = [
            {
                "time": str(bucket.get("time") or ""),
                **{kind: int(bucket.get(kind) or 0) for kind in KINDS},
            }
            for bucket in data.get("buckets") or []
            if isinstance(bucket, dict)
        ]
        return {
            "bank": self.bank,
            "period": period,
            "time_field": time_field,
            "trunc": str(data.get("trunc") or ""),
            "buckets": buckets,
        }

    async def documents(self, *, limit: int = 10) -> dict[str, Any]:
        """The documents memories were last made from, newest change first. Gary saves every
        turn of a session into one document named after the session, so ``session`` says
        which session it was when the tags say so (``title`` is filled in by ``gary serve``,
        which has the sessions)."""
        client = self._ready()
        data = await self._call(client.documents(limit=limit))
        items = [_document(item) for item in data.get("items") or [] if isinstance(item, dict)]
        items.sort(key=lambda item: item["updated_at"] or "", reverse=True)
        return {"bank": self.bank, "items": items, "total": int(data.get("total") or 0)}

    async def memories(
        self,
        *,
        session_id: str | None = None,
        kind: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        client = self._ready()
        tags = [session_tag(session_id)] if session_id else None
        data = await self._call(
            client.list_memories(kind=kind, query=query, tags=tags, limit=limit, offset=offset)
        )
        items = [_memory(item) for item in data.get("items") or []]
        return {"items": items, "total": int(data.get("total") or 0)}

    async def entities(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        client = self._ready()
        data = await self._call(client.entities(limit=limit, offset=offset))
        items = [_entity(item) for item in data.get("items") or []]
        return {"items": items, "total": int(data.get("total") or 0)}

    async def graph(
        self,
        *,
        session_id: str | None = None,
        kind: str | None = None,
        query: str | None = None,
        limit: int = 200,
        links: bool = True,
    ) -> dict[str, Any]:
        """The newest ``limit`` memories and their links, small enough to send on.

        Hindsight sends one edge per link type and pair, each a dict with long ids; here a pair
        is one ``[a, b, weight, bits]`` with the indexes of the two memories, the strongest
        weight and one bit per link type (see ``LINK_BITS``). Every memory also gets how many
        links of each type it has. ``links=False`` is for a search that only needs to know which
        memories match: it reads them from the list, with the same filters, and has no edges.
        """
        client = self._ready()
        tags = [session_tag(session_id)] if session_id else None
        if not links:
            # The same memories come from the list with the same filters, without the links:
            # for 479 matches in bank hermes that is 0.5 MB instead of 13 MB.
            listed = await self._call(
                client.list_memories(kind=kind, query=query, tags=tags, limit=limit, offset=0)
            )
            nodes = [_memory(item) for item in listed.get("items") or []]
            return {
                "bank": self.bank,
                "total": int(listed.get("total") or 0),
                "nodes": nodes,
                "edges": [],
            }
        data = await self._call(client.graph(kind=kind, query=query, tags=tags, limit=limit))
        return compact_graph(data, bank=self.bank, links=links)

    # changing one memory: only on a person's request ------------------------------------------

    async def _change(self, request: Any) -> dict[str, Any]:
        try:
            return await request
        except MemoryEngineError as exc:
            text = str(exc)
            if "Connect" in text or "Timeout" in text:
                raise unavailable(self.config, DOWN) from exc
            if "HTTP 404" in text:
                raise MemoryNotFound(t("memview.not_found")) from exc
            if "HTTP 400" in text or "HTTP 422" in text:
                raise MemoryRefused(text.partition(": ")[2] or text) from exc
            raise unavailable(self.config, FAILED, text) from exc

    async def memory(self, memory_id: str) -> dict[str, Any]:
        """One fact, as the list shows it. Observations are not found this way."""
        client = self._ready()
        return _memory(await self._change(client.memory(memory_id)))

    async def edit(self, memory_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        """Change a fact's text, context, type or entities. ``changes`` is already checked
        (see ``EDITABLE``). Hindsight embeds a new text again, drops the observations made
        from the old one and makes them again, so this costs a few model calls there."""
        client = self._ready()
        body = dict(changes)
        if "entities" in body:
            body["resolve_entities"] = False  # a name a person typed is the answer, not a guess
        return _memory(await self._change(client.update_memory(memory_id, body)))

    async def forget(self, memory_id: str, reason: str = FORGET_REASON) -> dict[str, Any]:
        """Take a fact out of the memory. Hindsight has no way to delete one memory (its DELETE
        empties the whole bank), so the fact is invalidated: it leaves recall, the lists, the
        graph and consolidation, its links and observations are pruned, and Hindsight keeps it
        in its archive, where it can be made valid again."""
        client = self._ready()
        changes = {"state": "invalidated", "reason": reason}
        return _memory(await self._change(client.update_memory(memory_id, changes)))

    async def session_count(self, session_id: str) -> int | None:
        """The number for the status line, or None when it cannot be had quickly."""
        try:
            client = self._ready()
            return await client.session_count(session_id, wait=COUNT_SECONDS)
        except (MemoryUnavailable, MemoryEngineError):
            return None

    async def aclose(self) -> None:
        if self._owned and self._client is not None:
            await self._client.aclose()
            self._client = None


async def session_state(
    manager: MemoryManager | None, browser: MemoryBrowser, session_id: str
) -> dict[str, Any]:
    """What the status line shows about memory: how many memories this session has made, and
    whether a turn is being saved. ``enabled`` is False when memory is off; then nothing shows."""
    if manager is None:
        return {"enabled": False}
    state = manager.save_state(session_id)
    return {"enabled": True, "count": await browser.session_count(session_id), **state}
