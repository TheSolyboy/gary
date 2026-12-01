"""The kept answers of /v1/memory/graph (gary/memory/graphcache.py)."""

from __future__ import annotations

import asyncio

from gary.memory.graphcache import COMPACT_TEXT, GraphCache, compact


def _graph(text: str = "Ola keeps his Bike in Bergen") -> dict:
    return {
        "bank": "gary",
        "total": 2,
        "nodes": [
            {
                "id": "a",
                "text": text,
                "fact_type": "world",
                "mentioned_at": "2026-11-28T10:00:00+00:00",
                "date": None,
                "entities": ["Ola"],
                "links": {"semantic": 2, "temporal": 0, "entity": 1, "causal": 0},
            },
            {"id": "b", "text": "x" * 500, "fact_type": "observation", "date": None, "links": {}},
        ],
        "edges": [[0, 1, 0.5, 5]],
    }


def test_compact_keeps_only_what_the_pictures_draw():
    data = compact(_graph())
    assert data["shape"] == "compact"
    first = ["a", "world", 1795860000, "Ola keeps his Bike in Bergen", 2, 0, 1, 0]
    assert data["nodes"][0] == first
    assert data["nodes"][1][2] is None
    assert len(data["nodes"][1][3]) == COMPACT_TEXT and data["nodes"][1][3].endswith("…")
    assert data["edges"] == [[0, 1, 0.5, 5]]


def test_an_answer_is_kept_until_the_bank_changes_or_gary_changes_it():
    async def run() -> None:
        cache = GraphCache(check_seconds=0)
        mark = {"value": 1}
        loads = []

        async def fingerprint():
            return mark["value"]

        async def load():
            loads.append(1)
            return _graph(f"version {len(loads)}")

        key = ("gary", None, None, None, 50_000, True)
        first = await cache.get(key, fingerprint, load)
        again = await cache.get(key, fingerprint, load)
        assert again is first and len(loads) == 1
        assert first.etag("compact") == again.etag("compact")
        assert first.etag("compact") != first.etag("full")
        # the bank changed: loaded afresh, another ETag
        mark["value"] = 2
        fresh = await cache.get(key, fingerprint, load)
        assert len(loads) == 2 and fresh.etag("compact") != first.etag("compact")
        # Gary changed one of its memories
        cache.invalidate("gary")
        await cache.get(key, fingerprint, load)
        assert len(loads) == 3
        # the full text of one memory, for the detail panel
        assert cache.find("gary", "b")["text"] == "x" * 500
        assert cache.find("other", "b") is None
        # two at once load once
        cache.invalidate()
        await asyncio.gather(*(cache.get(key, fingerprint, load) for _ in range(3)))
        assert len(loads) == 4

    asyncio.run(run())


def test_only_the_newest_answers_are_kept():
    async def run() -> None:
        cache = GraphCache(keep=2)

        async def fingerprint():
            return 1

        async def load():
            return _graph()

        for limit in (1, 2, 3):
            await cache.get(("gary", None, None, None, limit, True), fingerprint, load)
        assert len(cache._entries) == 2

    asyncio.run(run())


def test_an_entry_holds_bytes_and_gives_back_the_same_answer():
    import json

    from gary.memory.graphcache import Entry

    graph = _graph()
    entry = Entry.build(1, graph, 0.0)
    assert json.loads(entry.body("full")) == graph
    assert json.loads(entry.body("compact")) == compact(graph)
    assert entry.find("a") == {k: v for k, v in graph["nodes"][0].items() if k != "links"}
    assert entry.find("nope") is None
    assert entry.size > len(entry.compact_body)


def test_answers_beyond_the_byte_budget_are_dropped_but_never_the_newest():
    async def run() -> None:
        cache = GraphCache(keep_bytes=1)

        async def fingerprint():
            return 1

        async def load():
            return _graph()

        for limit in (1, 2):
            await cache.get(("gary", None, None, None, limit, True), fingerprint, load)
        assert list(cache._entries) == [("gary", None, None, None, 2, True)]

    asyncio.run(run())


def test_an_old_answer_is_loaded_again_even_when_nothing_seems_changed():
    async def run() -> None:
        cache = GraphCache(check_seconds=0, max_age=0)
        loads = []

        async def fingerprint():
            return 1

        async def load():
            loads.append(1)
            return _graph()

        key = ("gary", None, None, None, 1, True)
        await cache.get(key, fingerprint, load)
        await cache.get(key, fingerprint, load)
        assert len(loads) == 2

    asyncio.run(run())


def test_the_etag_is_the_sha1_of_the_body_as_the_iphone_works_it_out():
    """apps/ios GraphStore.etag(of:) sends If-None-Match from the bytes it kept, without the
    header: keep the two in step."""
    import hashlib

    from gary.memory.graphcache import Entry

    entry = Entry.build(1, _graph(), 0.0)
    body = entry.body("compact")
    assert entry.etag("compact") == f'"{hashlib.sha1(body).hexdigest()[:20]}-compact"'
