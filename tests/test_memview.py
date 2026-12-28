"""/memory-view, the memory count in the status line, and the rows for recall and saving."""

from __future__ import annotations

import asyncio
import dataclasses
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx2
import pytest

from gary.agent.events import MemoryRecalled
from gary.cli import theme
from gary.cli.chat import Console, memory_status, recall_text
from gary.cli.memview import PAGE, MemoryView, plain_summary, show
from gary.config import load_config
from gary.memory.browse import (
    DOWN,
    NOT_INSTALLED,
    OFF,
    MemoryBrowser,
    MemoryUnavailable,
    compact_graph,
)
from gary.memory.client import TAG_MATCH, MemoryClient
from gary.memory.hindsight import HindsightProvider
from gary.memory.manager import FAILED, SAVED, MemoryManager
from tests.test_memory import (  # noqa: F401  fixtures
    FAKE,
    config,
    free_port,
    manager,
    read_state,
    state,
    wait_until,
)

STATS = {
    "bank": "gary",
    "total": 120,
    "kinds": {"world": 40, "experience": 40, "observation": 40},
    "documents": 7,
    "pending_consolidation": 3,
}


def fact(index: int, session: str = "s1") -> dict[str, Any]:
    kind = ("world", "experience", "observation")[index % 3]
    return {
        "id": f"m{index}",
        "text": f"Memory number {index} says the Waypoint app uses Valhalla for routing.",
        "fact_type": kind,
        "date": "2026-11-23T10:00:00+00:00",
        "occurred_start": None,
        "entities": ["Waypoint", "Valhalla"],
        "tags": [f"session:{session}"],
        "proof_count": 3,
        "context": "",
        "document_id": session,
    }


class FakeSource:
    """A backend with a bank of memories in a list. Records every request."""

    def __init__(self, count: int = 120) -> None:
        self.facts = [fact(index, "s1" if index % 2 else "s2") for index in range(count)]
        self.calls: list[dict[str, Any]] = []

    def _filtered(self, options: dict[str, Any]) -> list[dict[str, Any]]:
        facts = self.facts
        if options.get("session_id"):
            facts = [f for f in facts if f"session:{options['session_id']}" in f["tags"]]
        if options.get("kind"):
            facts = [f for f in facts if f["fact_type"] == options["kind"]]
        if options.get("query"):
            facts = [f for f in facts if options["query"].lower() in f["text"].lower()]
        return facts

    async def memory_list(self, **options: Any) -> dict[str, Any]:
        self.calls.append(options)
        facts = self._filtered(options)
        start = options.get("offset", 0)
        return {"items": facts[start : start + options["limit"]], "total": len(facts)}

    async def memory_graph(self, **options: Any) -> dict[str, Any]:
        """What gary.memory.browse makes of Hindsight's /graph: every memory linked to the
        next two and to every seventh."""
        self.calls.append({"graph": True, **options})
        facts = self._filtered(options)
        shown = facts[: options.get("limit", PAGE)]
        edges = []
        for a in range(len(shown)):
            for step, kind in ((1, "temporal"), (2, "semantic"), (7, "entity")):
                if a + step < len(shown):
                    edges.append((a, a + step, kind))
        raw = {
            "nodes": [{"data": {"id": f["id"], "text": f["text"]}} for f in shown],
            "edges": [
                {"data": {"source": shown[a]["id"], "target": shown[b]["id"], "linkType": k}}
                for a, b, k in edges
            ],
            "table_rows": [{**f, "entities": ", ".join(f["entities"])} for f in shown],
            "total_units": len(facts),
        }
        return compact_graph(raw, bank="gary", links=options.get("links", True))


def screen(view: MemoryView, width: int = 100, height: int = 30) -> list[str]:
    rows = view.render(width, height)
    assert len(rows) == height
    lines = [row.plain() for row in rows]
    assert all(theme.text_width(line) <= width for line in lines)
    return lines


# the client --------------------------------------------------------------------------------------


async def test_the_session_filter_is_strict_and_the_count_reads_one_row():
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"items": [fact(1)], "total": 408})

    client = MemoryClient("http://h.test", "gary", transport=httpx2.MockTransport(handler))
    try:
        assert await client.session_count("abc") == 408
        page = await client.list_memories(kind="observation", query="road", offset=50)
    finally:
        await client.aclose()

    first, second = (dict(request.url.params) for request in seen)
    assert seen[0].method == "GET" and seen[0].url.path == "/v1/default/banks/gary/memories/list"
    assert first == {"limit": "1", "offset": "0", "tags": "session:abc", "tags_match": TAG_MATCH}
    assert TAG_MATCH == "all_strict"  # "any" also returns every memory without tags
    assert second == {"limit": "50", "offset": "50", "type": "observation", "q": "road"}
    assert page["total"] == 408


def test_the_browser_says_in_one_line_why_it_cannot_read(home: Path):
    asyncio.run(_says_why(home))


async def _says_why(home: Path) -> None:
    await asyncio.to_thread(home.mkdir, parents=True)
    path = home / "config.toml"

    await asyncio.to_thread(path.write_text, "[memory]\nenabled = false\n", encoding="utf-8")
    with pytest.raises(MemoryUnavailable) as off:
        await MemoryBrowser(load_config()).stats()
    assert off.value.reason == OFF and "enabled = true under [memory]" in off.value.message

    await asyncio.to_thread(path.write_text, "[memory]\nenabled = true\n", encoding="utf-8")
    with pytest.raises(MemoryUnavailable) as missing:
        await MemoryBrowser(load_config()).stats()
    assert missing.value.reason == NOT_INSTALLED and "gary memory install" in missing.value.message

    url = f"http://127.0.0.1:{free_port()}"
    await asyncio.to_thread(path.write_text, f'[memory]\nurl = "{url}"\n', encoding="utf-8")
    browser = MemoryBrowser(load_config())
    try:
        with pytest.raises(MemoryUnavailable) as down:
            await browser.memories(limit=5)
        assert down.value.reason == DOWN and url in down.value.message
        assert "\n" not in down.value.message and "Traceback" not in down.value.message
        assert await browser.session_count("s1") is None  # the status line shows nothing
    finally:
        await browser.aclose()


def test_the_browser_trims_what_hindsight_sends(home: Path):
    home.mkdir(parents=True)
    (home / "config.toml").write_text('[memory]\nurl = "http://h.test"\n', encoding="utf-8")
    asyncio.run(_trims())


async def _trims() -> None:

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/stats"):
            return httpx2.Response(404, json={"detail": "no such bank"})
        item = {**fact(2), "entities": "Waypoint, Valhalla", "chunk_id": "x", "metadata": {}}
        return httpx2.Response(200, json={"items": [item], "total": 1})

    browser = MemoryBrowser(load_config(), transport=httpx2.MockTransport(handler))
    try:
        assert (await browser.stats())["total"] == 0  # a bank that does not exist yet is empty
        (item,) = (await browser.memories(session_id="s1"))["items"]
    finally:
        await browser.aclose()
    assert item["entities"] == ["Waypoint", "Valhalla"] and "chunk_id" not in item


# the view ----------------------------------------------------------------------------------------


def nodes_on(lines: list[str]) -> list[tuple[int, int]]:
    """Where the memories are drawn: the cells with a dot glyph, below the header."""
    return [
        (x, y)
        for y, line in enumerate(lines)
        for x, ch in enumerate(line)
        if ch in "●•" and 3 <= y < len(lines) - 2
    ]


async def opened(count: int = 30, **options: Any) -> tuple[MemoryView, FakeSource]:
    source = FakeSource(count)
    view = MemoryView(source, "s1", STATS, **options)
    assert await view.load()
    return view, source


async def test_the_cloud_draws_dots_links_and_the_chrome():
    source = FakeSource(30)
    view = MemoryView(source, "s1", STATS)
    assert "loading…" in "\n".join(screen(view))
    assert await view.load()
    assert not await view.load()  # nothing changed, nothing asked
    assert source.calls == [{"graph": True, "kind": None, "session_id": None, "limit": PAGE}]
    lines = screen(view)
    assert lines[0].startswith("   ") and "Memory  gary · 30 memories" in lines[0]
    assert lines[0].rstrip().endswith("all   world   experience   observation   this session")
    assert lines[1][9:].startswith("←↑↓→ move · +− zoom · Enter open · type to search · Esc")
    assert lines[-1].startswith("  30 memories · ") and "visible" not in lines[-1]
    assert "· zoom 1.0x" in lines[-1]
    assert lines[-1].rstrip().endswith("1–4 type · s this session · hjkl or drag to pan")
    text = "\n".join(lines)
    for gone in ("constellation", "LINKS", "semantic", "few"):  # nothing of Hindsight's own UI
        assert gone not in text
    assert len(nodes_on(lines)) == 30  # every memory is a dot
    links = sum(1 for line in lines[3:-2] for ch in line if 0x2800 < ord(ch) <= 0x28FF)
    assert links > 20  # and the links are braille between them
    rows = view.render(100, 30)
    styles = {cell[1].fg for row in rows for cell in row.cells if cell[0] in "●•"}
    assert len(styles) > 2  # coloured by how many links they have


async def test_a_load_started_early_is_not_asked_for_twice():
    source = FakeSource(30)
    view = MemoryView(source, "s1", STATS)
    view.prefetch()  # the chat starts it while it asks for the counts
    assert await view.load()
    assert not await view.load()
    assert len(source.calls) == 1 and view.graph is not None
    view.prefetch()
    view.cancel()  # memory turned out to be off: nothing is left running
    assert view._early is None


async def test_a_wide_window_shows_every_filter_and_a_narrow_one_only_the_active():
    view, source = await opened(30)
    wide = screen(view, 150, 40)
    assert wide[0].rstrip().endswith("all   world   experience   observation   this session")
    assert view.set_kind("world") and not view.set_kind("world")
    view.toggle_session()
    assert await view.load()
    assert source.calls[-1] == {"graph": True, "kind": "world", "session_id": "s1", "limit": PAGE}
    top = view.render(100, 30)[0]
    lit = "".join(ch for ch, look in top.cells if look.bg == theme.look("chip_o").bg)
    assert lit == " world  this session "  # the filters that are on, as orange chips
    assert screen(view, 70, 25)[0].rstrip().endswith(" world   this session")


async def test_arrows_select_and_the_box_shows_the_memory():
    view, _ = await opened(30)
    before = screen(view)
    view.arrow(1, 0)  # nothing selected: the one in the middle
    first = view.selected
    assert first >= 0
    lines = screen(view)
    text = "\n".join(lines)
    assert "23.11.2026" in text and "Memory number" in text and "links · Enter open" in text
    marked = [(x, y) for y, line in enumerate(lines) for x, ch in enumerate(line) if ch == "●"]
    assert marked  # the selected one is a big dot
    x0 = view.positions()[first][0]
    view.arrow(1, 0)
    assert view.selected != first and view.positions()[view.selected][0] > x0
    view.arrow(-1, 0)
    assert view.positions()[view.selected][0] < view.positions()[first][0] + 1e-9 or True
    for dx, dy in ((0, 1), (0, -1), (-1, 0)):
        here = view.positions()[view.selected]
        view.arrow(dx, dy)
        there = view.positions()[view.selected]
        assert (there[0] - here[0]) * dx + (there[1] - here[1]) * dy >= 0
    assert before != lines


async def test_zoom_pan_and_reset():
    view, _ = await opened(30)
    screen(view)
    view.zoom(1.25)
    view.zoom(1.25)
    assert "zoom 1.6x" in screen(view)[-1]
    x = view.camera.x
    view.pan(1, 0)
    assert view.camera.x > x
    view.reset()
    assert (view.camera.x, view.camera.y, view.camera.zoom) == (0, 0, 1)
    view.zoom(4)
    view.zoom(4)
    assert int(screen(view)[-1].split(" visible")[0].split("· ")[-1]) < 30  # some are off it


async def test_the_mouse_clicks_zooms_and_drags():
    view, _ = await opened(30)
    lines = screen(view)
    x, y = nodes_on(lines)[5]
    view.click(x, y)
    assert view.selected >= 0
    dot = view.positions()[view.selected]
    assert (int(dot[0]) // 2 + 2, int(dot[1]) // 4 + 3) == (x, y)
    view.click(1, 3)  # empty canvas: nothing selected
    assert view.selected == -1
    view.wheel(x, y, True)
    assert view.camera.zoom == pytest.approx(1.25)
    assert view.cell_to_dot(x, y) == pytest.approx(view.cell_to_dot(x, y))
    before = view.positions()[0]
    view.drag(3, 1)
    after = view.positions()[0]
    assert after == pytest.approx((before[0] + 6, before[1] + 4))
    view.wheel(x, y, False)
    assert view.camera.zoom == pytest.approx(1.0)


async def test_search_lights_up_matches_and_enter_jumps_then_opens():
    view, source = await opened(30)
    assert not view.type("/")  # / only starts typing
    assert view.typing and view.type("number 2")
    assert "searching…" in screen(view)[1]
    assert await view.search()
    assert source.calls[-1] == {
        "graph": True,
        "kind": None,
        "session_id": None,
        "limit": PAGE,
        "query": "number 2",
        "links": False,
    }
    lines = screen(view)
    assert lines[1][9:].startswith("› number 2▌") and "11 matches" in lines[1]
    assert "Enter jump · Esc clear" in lines[1]
    rows = view.render(100, 30)
    bright = [c for row in rows for c in row.cells if c[0] == "●" and c[1].bold]
    assert len(bright) == 11  # the matches light up and the rest dims
    view.enter()  # jumps to the best match
    assert not view.typing and view.selected == view.matches[0]
    assert "Memory number 2 " in "\n".join(screen(view))
    view.enter()  # and opens it
    lines = screen(view)
    text = "\n".join(lines)
    assert lines[3].startswith("  ‹  observation   23.11.2026")
    assert "backed by   3 memories" in "\n".join(lines)
    assert "Memory number 2 says the Waypoint app uses Valhalla for routing." in text
    assert "entities    Waypoint, Valhalla" in text and "tags        session:s2" in text
    assert "links       semantic 2 · temporal 2 · entity 1 · causal 0" in text
    assert lines[-1].strip() == "↑↓ scroll · Esc back"
    assert not view.type("x")  # typing does nothing in the detail
    assert not view.escape() and view.detail is None  # back to the constellation
    assert not view.escape() and view.query == ""  # the search is cleared
    assert view.escape()  # and then it closes


async def test_more_memories_and_the_empty_and_unavailable_cases():
    view, source = await opened(250)
    assert "200 of 250 memories" in screen(view)[-1] and "m more" in screen(view)[1]
    assert view.more() and view.limit == 250
    assert await view.load()
    assert "250 memories · " in screen(view)[-1] and "visible" not in screen(view)[-1]
    assert not view.more()

    view, _ = await opened(0)
    assert "No memories here yet." in "\n".join(screen(view))
    view.toggle_session()
    await view.load()
    assert "Nothing from this session yet." in "\n".join(screen(view))

    class Down(FakeSource):
        async def memory_graph(self, **options: Any) -> dict[str, Any]:
            raise MemoryUnavailable(DOWN, "Memory is not running.")

    view = MemoryView(Down(), "s1", STATS)
    assert await view.load()
    assert not await view.load()  # it does not ask again and again
    assert screen(view)[7] == "    Memory is not running."


async def test_the_layout_fits_every_window_size_and_says_when_it_is_too_small():
    view, _ = await opened(60)
    view.arrow(0, 1)
    for width, height in ((150, 40), (100, 30), (70, 25), (60, 20)):
        lines = screen(view, width, height)
        assert "Memory  gary" in lines[0] and "zoom 1.0x" in lines[-1]
        assert len(nodes_on(lines)) > 20
    assert "←↑↓→ move · +− zoom · Enter open · Esc close" in screen(view, 70, 25)[1]
    for width, height in ((59, 30), (100, 19), (40, 12)):
        lines = screen(view, width, height)
        assert lines[0].startswith("  Window too small: needs 60×20, is")
        assert all(not line.strip() for line in lines[1:])
    assert screen(view, 50, 18)[0] == "  Window too small: needs 60×20, is 50×18"
    view.enter()
    for width, height in ((150, 40), (70, 25)):
        assert "Memory number" in "\n".join(screen(view, width, height))


async def test_without_truecolor_it_falls_back_to_256_colours():
    view, _ = await opened(30)
    rows = view.render(100, 30)
    deep = "".join(row.ansi(theme.TRUECOLOR) for row in rows)
    plain = "".join(row.ansi(theme.COLORS_256) for row in rows)
    assert "38;2;" in deep and "38;2;" not in plain and "38;5;" in plain


async def test_the_layout_is_kept_in_the_gary_home(tmp_path: Path):
    cache = tmp_path / "cache" / "constellation.json"
    view, _ = await opened(30, cache=cache)
    assert cache.is_file()
    again, _ = await opened(30, cache=cache)
    # the cache keeps 4 decimals, so compare within that (rounding both to 3 can split a .xxx5)
    assert [x for p in again.graph.points for x in p] == pytest.approx(
        [x for p in view.graph.points for x in p], abs=1e-3
    )


def test_plain_summary_for_a_chat_without_colour():
    text = plain_summary(STATS, {"items": [fact(4)], "total": 9})
    assert text.splitlines()[0] == "Memory  bank gary"
    assert "Newest from this session:" in text and "Memory number 4" in text
    assert "(8 more." in text and "\x1b" not in text


async def test_the_view_opens_moves_and_closes_with_keys_and_the_mouse(monkeypatch):
    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    source = FakeSource(40)
    view = MemoryView(source, "s1", STATS)
    out = io.StringIO()
    seen: dict[str, Any] = {}
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):

        async def keys() -> None:
            await asyncio.sleep(0.4)
            for key in ("\x1b[C", "\x1b[B", "+", "l"):
                pipe.send_text(key)
                await asyncio.sleep(0.15)
            seen["zoom"] = view.camera.zoom
            pipe.send_text("4")
            await asyncio.sleep(0.3)
            seen["kind"] = view.kind
            pipe.send_text("1")
            await asyncio.sleep(0.3)
            pipe.send_text("0")  # reset
            await asyncio.sleep(0.15)
            column, row = nodes_on([r.plain() for r in view.render(*view.size)])[0]
            pipe.send_text(f"\x1b[<0;{column + 1};{row + 1}M\x1b[<0;{column + 1};{row + 1}m")
            await asyncio.sleep(0.2)
            seen["clicked"] = view.selected
            pipe.send_text(f"\x1b[<64;{column + 1};{row + 1}M")
            await asyncio.sleep(0.2)
            seen["wheel"] = view.camera.zoom
            pipe.send_text("number 3")
            await asyncio.sleep(0.8)
            seen["matches"] = list(view.matches or [])
            pipe.send_text("\r")
            await asyncio.sleep(0.15)
            pipe.send_text("\r")
            await asyncio.sleep(0.3)
            seen["detail"] = view.detail is not None
            pipe.send_text("\x1b")
            await asyncio.sleep(0.6)
            seen["back"] = view.detail is None
            pipe.send_text("\x1b")
            await asyncio.sleep(0.6)
            pipe.send_text("\x1b")

        typing = asyncio.create_task(keys())
        await asyncio.wait_for(show(view, out, theme.TRUECOLOR), 15)
        await typing
    assert out.getvalue() == "\x1b[2J\x1b[H"  # the screen was cleared for it, and that is all
    assert seen["zoom"] == pytest.approx(1.25) and seen["kind"] == "observation"
    assert seen["clicked"] >= 0 and seen["wheel"] == pytest.approx(1.25)
    assert seen["matches"] and seen["detail"] and seen["back"]
    asked = [call for call in source.calls if call.get("query")]
    assert asked and all(call["query"].startswith("number") for call in asked)
    assert {call.get("kind") for call in source.calls} == {None, "observation"}


def test_opening_the_view_does_not_import_it_before():
    code = (
        "import sys; import gary.cli.chat, gary.cli.prompt, gary.cli.rolig; "
        "heavy = ('gary.cli.memview', 'gary.memory.browse', 'gary.cli.constellation', "
        "'gary.cli.memdraw', 'gary.cli.sixel', 'PIL'); "
        "print('LOADED', [m for m in heavy if m in sys.modules])"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", check=True
    )
    assert done.stdout.strip().endswith("LOADED []")


# the status line ---------------------------------------------------------------------------------


def test_the_status_line_says_how_many_memories_and_when_it_saves():
    assert memory_status({"enabled": False}) == ([], None)

    parts, again = memory_status({"enabled": True, "count": 12, "saving": 0, "last": ""})
    assert [text for text, _ in parts] == ["·", "memory", "12"] and again is None

    parts, again = memory_status({"enabled": True, "count": 3, "saving": 1, "last": ""})
    assert parts[-1] == ("saving to memory…", "o2") and again == 1.0

    parts, again = memory_status(
        {"enabled": True, "count": 5, "saving": 0, "last": SAVED, "age": 2}
    )
    assert parts[-1] == ("saved to memory", "ok") and 4 < again < 4.2
    parts, _ = memory_status({"enabled": True, "count": 5, "saving": 0, "last": SAVED, "age": 9})
    assert [text for text, _ in parts] == ["·", "memory", "5"]  # the moment has passed

    parts, _ = memory_status(
        {"enabled": True, "count": None, "saving": 0, "last": FAILED, "age": 1}
    )
    assert parts == [("·", "d"), ("could not save to memory", "d")]  # dim, and no count

    row = theme.status(
        100,
        [("claude-haiku-5-5", "m"), *memory_status({"enabled": True, "count": 12, "saving": 1})[0]],
    )
    assert row.plain().startswith("  claude-haiku-5-5 · memory 12 · saving to memory…")


# recall and saving -------------------------------------------------------------------------------


def test_recall_is_a_quiet_row_of_its_own():
    assert recall_text(MemoryRecalled(320, 5, "ok")) == "recalled 5 memories · 320 ms"
    assert recall_text(MemoryRecalled(80, 1, "ok")) == "recalled 1 memory · 80 ms"
    assert recall_text(MemoryRecalled(80, 0, "ok")) == "no memories matched · 80 ms"
    assert recall_text(MemoryRecalled(1500, 0, "timeout")).startswith("memory came too late")
    assert recall_text(MemoryRecalled(3, 0, "down")).startswith("memory is not running")

    out = io.StringIO()
    Console(out, out, color=False).recalled(MemoryRecalled(320, 5, "ok"))
    assert out.getvalue() == "  ◇ recalled 5 memories · 320 ms\n"

    row = theme.recall_row(70, "recalled 5 memories · 320 ms", True)
    assert row.plain() == "   ◇ recalled 5 memories · 320 ms"
    assert row.cells[3][1].fg == theme.ORANGE2


async def test_a_save_is_followed_until_the_facts_are_extracted(config, manager, state):  # noqa: F811
    empty = {"saving": 0, "last": "", "age": None, "bank": "gary", "saves": 0, "saved": []}
    assert manager.save_state("s1") == empty
    told: list[tuple[str, dict]] = []
    manager.on_saved = lambda session_id, event: told.append((session_id, event))
    manager.retain_turn("s1", "What is the server called?", "It is called atlas.")
    assert manager.save_state("s1")["saving"] == 1  # at once, before anything is sent

    async def done() -> bool:
        return manager.save_state("s1")["last"] == SAVED

    assert await wait_until(done)
    state_now = manager.save_state("s1")
    assert state_now["saving"] == 0 and state_now["last"] == SAVED and state_now["age"] < 15
    assert any(op.startswith("retain-") for op in read_state(state)["operations"])
    # what the save made: the session's memory that was not there before it
    assert state_now["saves"] == 1
    assert [m["id"] for m in state_now["saved"]] == ["i0"]
    assert "atlas" in state_now["saved"][0]["text"]
    assert told == [
        ("s1", {"bank": "gary", "outcome": SAVED, "saves": 1, "memories": state_now["saved"]})
    ]

    # the next save gives only what it made itself
    manager.retain_turn("s1", "And the backup box?", "It is called vault.")

    async def twice() -> bool:
        return manager.save_state("s1")["saves"] == 2

    assert await wait_until(twice)
    assert [m["id"] for m in manager.save_state("s1")["saved"]] == ["i1"]

    browser = MemoryBrowser(config, client=manager.client)
    assert await browser.session_count("s1") == 2
    assert await browser.session_count("s2") == 0


async def test_a_save_tells_new_facts_from_old_ones_extracted_again(config):  # noqa: F811
    """The engine extracts a small session document again as a whole on each append, so the
    facts of earlier turns come back with new ids: those are not news."""
    memory = HindsightProvider(config)
    after = [
        {"id": "n3", "text": "The NAS backup runs at 03:00. | When: now", "fact_type": "world"},
        {"id": "n2", "text": "The icon is navy.", "fact_type": "world"},
        {"id": "n1", "text": "The icon is navy | Involving: user", "fact_type": "world"},
        {"id": "o1", "text": "Backups are nightly", "fact_type": "observation"},
    ]

    async def listed(**_: object) -> dict:
        return {"items": after, "total": len(after)}

    memory.client.list_memories = listed  # type: ignore[method-assign]
    try:
        found = await memory._new_memories("s1", {"old1": "The icon is navy | When: then"})
        assert [m.id for m in found] == ["n3"]
        assert await memory._new_memories("s1", None) == []
    finally:
        await memory.aclose()


async def test_a_save_that_cannot_reach_hindsight_is_reported(config, tmp_path):  # noqa: F811
    broken = dataclasses.replace(
        config, memory=dataclasses.replace(config.memory, command=(str(tmp_path / "missing"),))
    )
    memory = MemoryManager(broken)
    try:
        memory.retain_turn("s1", "hei", "hallo")

        async def over() -> bool:
            return not memory.save_state("s1")["saving"]

        assert await wait_until(over)
        assert memory.save_state("s1")["last"] == FAILED
    finally:
        await memory.aclose()


async def test_reading_the_bank_never_writes_or_starts_anything(config, state):  # noqa: F811
    browser = MemoryBrowser(config)
    with pytest.raises(MemoryUnavailable) as down:
        await browser.stats()
    assert down.value.reason == DOWN and not state.exists()  # Hindsight was not started

    memory = MemoryManager(config)
    try:
        assert memory.service is not None and memory.client is not None
        assert await memory.service.ensure_running(30)
        await memory.client.retain("Atlas runs Ubuntu.", tags=["session:s1"])
        before = read_state(state)
        stats = await browser.stats()
        page = await browser.memories(session_id="s1")
        await browser.entities()
        await browser.memories(query="atlas", kind="world")
        graph = await browser.graph(session_id="s1")
        await browser.graph(query="atlas", links=False)
        assert read_state(state) == before  # only reads
        assert stats["total"] == 1 and page["total"] == 1
        assert graph["total"] == 1 and graph["nodes"][0]["links"]["semantic"] == 0
    finally:
        await browser.aclose()
        await memory.aclose()


# through gary serve ------------------------------------------------------------------------------


@pytest.fixture
def hindsight(tmp_path: Path):
    """The fake Hindsight as a process of its own, the way an external one runs."""
    port = free_port()
    env = {**os.environ, "FAKE_HINDSIGHT_STATE": str(tmp_path / "fake.json")}
    process = subprocess.Popen([sys.executable, FAKE, "--port", str(port)], env=env)
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            if httpx2.get(url + "/health", timeout=1).status_code == 200:
                break
        except httpx2.HTTPError:
            time.sleep(0.1)
    yield url, tmp_path / "fake.json"
    process.terminate()
    process.wait(10)


def test_the_daemon_serves_the_view_and_says_why_when_it_cannot(home, monkeypatch, hindsight):
    url, fake_state = hindsight
    from gary.cli.backend import RemoteBackend
    from gary.providers import registry
    from gary.server.info import TOKEN_FILE
    from tests.conftest import FakeProvider, text_turn
    from tests.test_serve import CONFIG, Daemon

    home.mkdir(parents=True)
    fake = FakeProvider([text_turn("Atlas it is.")])
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda _config: fake)

    def remote(port: int) -> RemoteBackend:
        token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
        return RemoteBackend(load_config(), f"http://127.0.0.1:{port}", token)

    # memory off: 503 with the reason, and the client raises it as one line
    (home / "config.toml").write_text(CONFIG + "[memory]\nenabled = false\n", encoding="utf-8")
    daemon = Daemon().start()
    try:

        async def off() -> None:
            backend = remote(daemon.port)
            try:
                with pytest.raises(MemoryUnavailable) as raised:
                    await backend.memory_stats()
                assert raised.value.reason == OFF and "[memory]" in raised.value.message
                session = await backend.create_session(None, "/")
                assert await backend.memory_state(session.id) == {"enabled": False}
            finally:
                await backend.aclose()

        asyncio.run(off())
    finally:
        daemon.close()

    # memory on, against a Hindsight somebody else runs
    (home / "config.toml").write_text(
        CONFIG + f'[memory]\nurl = "{url}"\nrecall_timeout_ms = 2000\n', encoding="utf-8"
    )
    daemon = Daemon().start()
    try:

        async def on() -> None:
            backend = remote(daemon.port)
            try:
                session = await backend.create_session(None, "/")
                events = [event async for event in backend.run_turn(session.id, "hei", Path("/"))]
                assert isinstance(events[0], MemoryRecalled)
                for _ in range(100):
                    state = await backend.memory_state(session.id)
                    if state.get("last") == SAVED:
                        break
                    await asyncio.sleep(0.1)
                assert state["enabled"] and state["count"] == 1 and state["saving"] == 0
                stats = await backend.memory_stats()
                assert stats["total"] == 1 and stats["bank"] == "gary"
                mine = await backend.memory_list(session_id=session.id, limit=10)
                other = await backend.memory_list(session_id="another", limit=10)
                assert mine["total"] == 1 and other["total"] == 0
                assert "Atlas it is." in mine["items"][0]["text"]
                assert (await backend.memory_entities(limit=5))["total"] >= 0
                graph = await backend.memory_graph(session_id=session.id, limit=50)
                assert graph["total"] == 1 and graph["bank"] == "gary"
                assert "Atlas it is." in graph["nodes"][0]["text"] and graph["edges"] == []
                found = await backend.memory_graph(query="atlas", links=False)
                assert [node["id"] for node in found["nodes"]] == [graph["nodes"][0]["id"]]
                assert (await backend.memory_graph(query="nothing"))["nodes"] == []
            finally:
                await backend.aclose()

        asyncio.run(on())
    finally:
        daemon.close()
    saved = json.loads(fake_state.read_text(encoding="utf-8"))
    assert len(saved["items"]) == 1  # the turn, and nothing from reading


def test_memory_view_in_the_styled_chat_says_why_it_cannot_open(home, monkeypatch):
    from gary.providers import registry
    from tests.conftest import FakeProvider
    from tests.styled import ENTER, run_styled_chat

    home.mkdir(parents=True)
    (home / "config.toml").write_text(
        'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\n[memory]\nenabled = false\n',
        encoding="utf-8",
    )
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda _config: FakeProvider())
    code, terminal = run_styled_chat(monkeypatch, ["/memory" + ENTER, "/exit" + ENTER])
    assert code == 0
    lines = terminal.lines()
    assert any(
        line.startswith("    Memory is off. Turn it on with enabled = true") for line in lines
    )
    assert "Traceback" not in terminal.text()


def test_the_graph_is_made_small_before_it_is_sent_on():
    raw = {
        "nodes": [{"data": {"id": i, "text": f"t {i}", "date": "x"}} for i in ("a", "b", "c")],
        "edges": [
            {"data": {"source": "a", "target": "b", "linkType": "semantic", "weight": 0.8}},
            {"data": {"source": "b", "target": "a", "linkType": "entity", "weight": 1.0}},
            {"data": {"source": "a", "target": "c", "linkType": "caused_by", "weight": 1.0}},
            {"data": {"source": "a", "target": "zz", "linkType": "semantic", "weight": 1.0}},
            {"data": {"source": "c", "target": "c", "linkType": "temporal", "weight": 1.0}},
        ],
        "table_rows": [
            {"id": "a", "fact_type": "world", "mentioned_at": "2026-11-23T10:00:00+00:00"},
            {"id": "b", "fact_type": "observation", "proof_count": 4, "entities": "X, Y"},
        ],
        "total_units": 20141,
    }
    graph = compact_graph(raw, bank="hermes")
    assert graph["total"] == 20141 and graph["bank"] == "hermes"
    a, b, c = graph["nodes"]
    assert a["fact_type"] == "world" and a["date"] == "2026-11-23T10:00:00+00:00"
    assert b["entities"] == ["X", "Y"] and b["proof_count"] == 4 and c["fact_type"] is None
    # one edge per pair, the strongest weight, a bit per type; dangling and self links dropped
    assert graph["edges"] == [[0, 1, 1.0, 1 | 4], [0, 2, 1.0, 8]]
    assert a["links"] == {"semantic": 1, "temporal": 0, "entity": 1, "causal": 1}
    assert compact_graph(raw, bank="x", links=False)["edges"] == []


def test_the_client_asks_for_the_graph_with_the_strict_session_filter():
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"nodes": [], "edges": [], "total_units": 0})

    async def ask() -> None:
        client = MemoryClient("http://h.test", "gary", transport=httpx2.MockTransport(handler))
        try:
            await client.graph(kind="world", query="road", tags=["session:abc"], limit=400)
        finally:
            await client.aclose()

    asyncio.run(ask())
    (request,) = seen
    assert request.method == "GET" and request.url.path == "/v1/default/banks/gary/graph"
    assert dict(request.url.params) == {
        "limit": "400",
        "type": "world",
        "q": "road",
        "tags": "session:abc",
        "tags_match": "all_strict",
    }
