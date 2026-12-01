"""``/memory-view``: the memory bank as a cloud of memories, in Gary's own look.

Every memory is an orange dot that grows bigger and brighter with the number of links it has,
and every link a faint warm line, over a soft warm haze. Arrow keys move between memories, a
small panel shows the one that is selected, and Enter opens it. The mouse clicks, zooms and pans
while the view is open.

In a terminal that can show sixel pictures (Windows Terminal 1.22 and later, xterm, WezTerm,
foot and more) the cloud is a real picture, drawn by ``gary.cli.memdraw``. Everywhere else it is
drawn with braille dots in the same colours. Both have the same keys, mouse, header and panel.

Opened from the chat and closed with Esc, after which the chat draws the conversation again.
It fills the window in the normal screen, like the rest of the chat, and is laid out again when
the window changes size. Nothing here writes to the memory: every request is a GET.

``MemoryView`` is the state and the layout, with no terminal in it, so it can be tested as plain
text. ``show`` puts it on the screen with prompt_toolkit. This module is imported only when the
view is opened.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from gary.cli import sixel, theme
from gary.cli.constellation import (
    LINK_TYPES,
    Camera,
    Canvas,
    Edge,
    Point,
    cached_layout,
    clip_line,
    closest,
    dot_bit,
    nearest,
    strength,
    strongest,
    thin,
)
from gary.cli.theme import INDENT, MARGIN, Row, Style, blend, clip, text_width, wrap
from gary.memory.browse import MemoryUnavailable
from gary.strings import t

PAGE = 200  # memories in the first picture, as Hindsight shows; m adds as many again
SEARCH_SECONDS = 0.3  # typing waits this long for the next key before it searches
MIN_COLUMNS, MIN_ROWS = 60, 20  # below this there is no room for a cloud
HEAD_ROWS = 3  # title, hint, empty
FOOT_ROWS = 2  # empty, footer
LABEL = 12  # width of the field names in the detail pane
ZOOM_STEP = 1.25
PAN_STEP = 0.15  # of the canvas, for h j k l and Shift+arrows
CLICK_REACH = 3  # units across a cell: a click this close to a memory selects it
TIP_WIDTH = 40
CROWDED = 7  # cells per memory below which memories are drawn as braille dots
CROWDED_BIG = 0.8  # on a crowded canvas, only memories this far up the scale get a glyph
OWN_LINKS = 48  # the selected memory's links drawn bright, strongest first
OWN_LINKS_PICTURE = 16  # the same in a picture, where they are sharper and need fewer
BRAILLE = (2, 4)  # dots per cell on the braille canvas
KINDS = (None, "world", "experience", "observation")  # the filters on 1 to 4
COMMAND_KEYS = set("+=-_0hjklms1234/")  # what is not one of these starts a search

_CHIPS = {"world": "chip", "experience": "chip_o", "observation": "chip_p"}


def number(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def when(value: str | None, *, full: bool = False) -> str:
    """A Hindsight timestamp in local time: ``23.11 19:11`` this year, the year added before."""
    if not value:
        return ""
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return value[:10]
    if full:
        return moment.strftime("%d.%m.%Y %H:%M")
    if moment.year == datetime.now().astimezone().year:
        return moment.strftime("%d.%m %H:%M")
    return moment.strftime("%d.%m.%Y")


def one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def links_of(node: dict[str, Any]) -> int:
    return sum(int(v or 0) for v in (node.get("links") or {}).values())


# colours -----------------------------------------------------------------------------------------

_STYLES: dict[tuple[str | None, str | None, bool], Style] = {}


def style(fg: str | None, bg: str | None = None, bold: bool = False) -> Style:
    """One Style object per colour, so the rows compare and join them cheaply."""
    key = (fg, bg, bold)
    found = _STYLES.get(key)
    if found is None:
        found = _STYLES[key] = Style(fg, bg, bold)
    return found


DIM_DOT = blend(theme.DOT, theme.BACKGROUND, 0.3)


def dot_colour(share: float) -> str:
    """A memory by how linked it is: the dimmed dot orange for few links, then --o, and --o2
    for the most linked."""
    share = min(max(share, 0.0), 1.0)
    if share < 0.6:
        return blend(DIM_DOT, theme.ORANGE, share / 0.6)
    return blend(theme.ORANGE, theme.ORANGE2, (share - 0.6) / 0.4)


LINK_LEVELS = 10
SELECTED_BG = blend(theme.BACKGROUND, theme.ORANGE, 0.30)  # the cell of the selected memory
OWN_LINK = blend(theme.BACKGROUND, theme.ORANGE2, 0.62)  # the selected memory's links


def link_colour(level: int, dim: bool = False) -> str:
    """The warm line colour, brighter where more lines cross. ``level`` is 0 to 9."""
    alpha = 0.10 + 0.36 * level / (LINK_LEVELS - 1)
    if dim:
        alpha *= 0.55
    return blend(theme.BACKGROUND, theme.LINE, alpha)


@dataclass
class Scene:
    """What the picture shows, in pixels of the picture. Made here, drawn by memdraw."""

    width: int
    height: int
    points: list[Point]  # every memory, on the picture or not
    share: list[float]  # 0 to 1: how linked each memory is among the loaded ones
    lines: list[tuple[int, int]]  # the links to draw, as pairs of memories
    shown: list[int]  # the memories on the picture, least linked first
    cloud: tuple[float, float, float, float]  # the cloud's ellipse: middle x, y and radii
    matched: frozenset[int] | None  # while searching: the memories that match
    density: float  # 1 for a few hundred memories, less for more
    zoom: float = 1.0
    key: tuple[Any, ...] = ()


@dataclass
class Tip:
    """The panel next to the selected memory, in cells of the canvas."""

    left: int
    top: int
    rows: list[Row]


@dataclass
class Overlay:
    """The selection on top of the picture: the ring, its links and the panel."""

    index: int
    point: Point
    share: float
    links: list[Point]  # the other ends of its strongest links
    tip: Tip | None

    def key(self) -> tuple[Any, ...]:
        tip = self.tip
        shape = (tip.left, tip.top, tuple(row.plain() for row in tip.rows)) if tip else None
        return (self.index, self.point, shape)


@dataclass
class Graph:
    """One answer from the bank: memories, their links and where they sit."""

    nodes: list[dict[str, Any]]
    edges: list[Edge]
    total: int
    points: list[Point] = field(default_factory=list)
    index: dict[str, int] = field(default_factory=dict)
    counts: list[int] = field(default_factory=list)  # links per memory
    share: list[float] = field(default_factory=list)  # 0 to 1 on the LINKS scale
    big: list[bool] = field(default_factory=list)

    @classmethod
    def of(cls, data: dict[str, Any]) -> Graph:
        nodes = list(data.get("nodes") or [])
        edges: list[Edge] = []
        for item in data.get("edges") or []:
            a, b, weight, bits = item
            if 0 <= a < len(nodes) and 0 <= b < len(nodes) and a != b:
                edges.append((min(a, b), max(a, b), float(weight), int(bits)))
        graph = cls(nodes, edges, int(data.get("total") or len(nodes)))
        graph.index = {str(node.get("id")): i for i, node in enumerate(nodes)}
        graph.counts = [links_of(node) for node in nodes]
        if nodes:
            low, high = min(graph.counts), max(graph.counts)
            span = max(high - low, 1)
            graph.share = [math.sqrt((c - low) / span) for c in graph.counts]
            ranked = sorted(graph.counts, reverse=True)
            cut = ranked[max(len(ranked) // 5 - 1, 0)]  # the most linked fifth is drawn bigger
            graph.big = [c >= cut and c > low for c in graph.counts]
        return graph


class MemoryView:
    """What the view shows and what is selected. ``source`` is a chat backend."""

    def __init__(
        self,
        source: Any,
        session_id: str,
        stats: dict[str, Any],
        *,
        cache: Path | None = None,
    ) -> None:
        self.source = source
        self.session_id = session_id
        self.stats = stats
        self.cache = cache
        self.kind: str | None = None
        self.session_only = False
        self.limit = PAGE
        self.graph: Graph | None = None
        self.loaded_for: tuple[Any, ...] | None = None
        self.loading = False
        self.error = ""
        self.camera = Camera()
        self.selected = -1
        self.query = ""
        self.typing = False
        self.matches: list[int] | None = None  # indexes in the graph, best first
        self.match_total = 0
        self.searched = ""  # the query the matches are for
        self.detail: dict[str, Any] | None = None
        self.scroll = 0
        self.size = (100, 30)  # the window it was last drawn in
        self.cell: tuple[int, int] | None = None  # pixels per cell when it is a picture
        self._links: tuple[Any, Any] | None = None  # (key, (cells, drawn)) of the link layer
        self._scene: Scene | None = None
        self._picked: tuple[Any, list[tuple[int, int]]] | None = None  # links for the picture
        self._early: asyncio.Future[bool] | None = None

    # loading -----------------------------------------------------------------------------------

    def _filter(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "session_id": self.session_id if self.session_only else None,
            "limit": self.limit,
        }

    def wanted(self) -> tuple[Any, ...]:
        return (self.kind, self.session_only, self.limit)

    def prefetch(self) -> None:
        """Start loading now, before the view is on the screen, so the bank answers while the
        chat asks for the counts and the terminal is asked what it can show. On a running loop."""
        self._early = asyncio.ensure_future(self._load())

    def cancel(self) -> None:
        if self._early is not None:
            self._early.cancel()
            self._early = None

    async def load(self) -> bool:
        """Fetch the graph for the current filter and lay it out. True when something changed."""
        early, self._early = self._early, None
        if early is not None:
            changed = await early
            if self.loaded_for == self.wanted():
                return changed
        return await self._load()

    async def _load(self) -> bool:
        wanted = self.wanted()
        if self.loaded_for == wanted:
            return False  # loaded, or failed with a message that stays until the filter changes
        self.loading = True
        try:
            data = await self.source.memory_graph(**self._filter())
        except MemoryUnavailable as exc:
            self.error, self.loaded_for = exc.message, wanted
            return True
        finally:
            self.loading = False
        if self.wanted() != wanted:
            return True  # the filter changed while this was on its way
        graph = Graph.of(data)
        ids = [str(node.get("id")) for node in graph.nodes]
        graph.points = await asyncio.to_thread(cached_layout, self.cache, ids, graph.edges)
        before = self._selected_id()
        self.graph, self.loaded_for, self.error = graph, wanted, ""
        self.selected = graph.index.get(before, -1) if before else -1
        self._links = self._scene = self._picked = None
        self.matches, self.searched = None, ""
        return True

    async def search(self) -> bool:
        """Ask the bank which memories match the query, with the same filter as the picture."""
        query = self.query
        if query == self.searched or self.graph is None:
            return False
        if not query:
            self.matches, self.searched, self.match_total = None, "", 0
            return True
        try:
            data = await self.source.memory_graph(**self._filter(), query=query, links=False)
        except MemoryUnavailable as exc:
            self.error, self.searched = exc.message, query
            return True
        if self.query != query:
            return True
        graph = self.graph
        found = [graph.index.get(str(node.get("id"))) for node in data.get("nodes") or []]
        self.matches = [i for i in found if i is not None]
        self.match_total = int(data.get("total") or len(found))
        self.searched = query
        return True

    def _selected_id(self) -> str:
        graph = self.graph
        if graph is None or not 0 <= self.selected < len(graph.nodes):
            return ""
        return str(graph.nodes[self.selected].get("id"))

    # the canvas --------------------------------------------------------------------------------

    def canvas_size(self) -> tuple[int, int]:
        """Cells of the canvas in the window it was last drawn in."""
        width, height = self.size
        return max(width - 2 * MARGIN, 1), max(height - HEAD_ROWS - FOOT_ROWS, 1)

    @property
    def unit(self) -> tuple[int, int]:
        """What a cell holds across and down: braille dots, or the picture's pixels."""
        return self.cell or BRAILLE

    def dots(self) -> tuple[int, int]:
        columns, rows = self.canvas_size()
        ux, uy = self.unit
        return columns * ux, rows * uy

    def positions(self) -> list[Point]:
        """Every memory in dots on the canvas, on it or not."""
        if self.graph is None:
            return []
        w, h = self.dots()
        to = self.camera.to_dots
        return [to(point, w, h) for point in self.graph.points]

    def on_canvas(self) -> list[Point | None]:
        w, h = self.dots()
        return [p if 0 <= p[0] < w and 0 <= p[1] < h else None for p in self.positions()]

    def _keep_in_sight(self) -> None:
        if self.selected < 0:
            return
        w, h = self.dots()
        x, y = self.positions()[self.selected]
        if not (w * 0.1 <= x < w * 0.9 and h * 0.1 <= y < h * 0.9):
            self.camera.x, self.camera.y = self.graph.points[self.selected]  # type: ignore[union-attr]

    # keys and the mouse ------------------------------------------------------------------------

    def arrow(self, dx: int, dy: int) -> None:
        """Select the nearest memory in that direction, or the one in the middle to begin."""
        if self.detail is not None:
            self.scroll = max(self.scroll + dy, 0)
            return
        points = self.on_canvas()
        if not any(p is not None for p in points):
            return
        if self.selected < 0 or points[self.selected] is None:
            w, h = self.dots()
            self.selected = closest(points, (w / 2, h / 2))
        else:
            found = nearest(points, points[self.selected], (dx, dy))  # type: ignore[arg-type]
            if found >= 0:
                self.selected = found
        self._keep_in_sight()

    def pan(self, dx: float, dy: float) -> None:
        """Move the picture by a share of the canvas: ``pan(1, 0)`` shows more to the right."""
        w, h = self.dots()
        self.camera.pan(-dx * w * PAN_STEP, -dy * h * PAN_STEP, w, h)

    def zoom(self, factor: float, at: Point | None = None) -> None:
        w, h = self.dots()
        if at is None and self.selected >= 0 and self.on_canvas()[self.selected] is not None:
            at = self.positions()[self.selected]
        self.camera.zoom_at(factor, at or (w / 2, h / 2), w, h)

    def reset(self) -> None:
        self.camera.reset()

    def more(self) -> bool:
        graph = self.graph
        if graph is None or len(graph.nodes) >= graph.total:
            return False
        self.limit = min(self.limit + PAGE, graph.total)
        return True

    def set_kind(self, kind: str | None) -> bool:
        if kind == self.kind:
            return False
        self.kind = kind
        self.camera.reset()
        return True

    def toggle_session(self) -> None:
        self.session_only = not self.session_only
        self.camera.reset()

    def cell_to_dot(self, column: int, row: int) -> Point:
        """A window cell, as the mouse reports it, to the dot in the middle of it."""
        ux, uy = self.unit
        return (column - MARGIN) * ux + ux / 2, (row - HEAD_ROWS) * uy + uy / 2

    def click(self, column: int, row: int) -> None:
        if self.detail is not None:
            return
        reach = CLICK_REACH * self.unit[0]
        found = closest(self.on_canvas(), self.cell_to_dot(column, row), reach)
        self.selected = found

    def wheel(self, column: int, row: int, up: bool) -> None:
        if self.detail is not None:
            self.scroll = max(self.scroll + (-3 if up else 3), 0)
            return
        self.zoom(ZOOM_STEP if up else 1 / ZOOM_STEP, self.cell_to_dot(column, row))

    def drag(self, columns: int, rows: int) -> None:
        w, h = self.dots()
        ux, uy = self.unit
        self.camera.pan(columns * ux, rows * uy, w, h)

    def enter(self) -> None:
        """Jump to the best match while searching, or open the selected memory."""
        if self.detail is not None:
            return
        if self.typing and self.query:
            self.typing = False
            for index in self.matches or []:
                self.selected = index
                self._keep_in_sight()
                return
            return
        graph = self.graph
        if graph is not None and 0 <= self.selected < len(graph.nodes):
            self.detail = graph.nodes[self.selected]
            self.scroll = 0

    def escape(self) -> bool:
        """Back from the detail, or clear the search, or else close. True means close."""
        if self.detail is not None:
            self.detail = None
            return False
        if self.query or self.typing:
            self.query, self.typing = "", False
            self.matches, self.searched = None, ""
            return False
        return True

    def type(self, text: str) -> bool:
        """A key that is not a command. True when the query changed."""
        if self.detail is not None:
            return False
        text = "".join(ch for ch in text if ch.isprintable())
        if not text:
            return False
        if not self.typing and text == "/":
            self.typing = True
            return False
        self.typing = True
        self.query += text
        return True

    def erase(self) -> bool:
        if self.detail is not None or not self.query:
            return False
        self.query = self.query[:-1]
        self.typing = bool(self.query)
        if not self.query:
            self.matches, self.searched = None, ""
        return True

    # layout ------------------------------------------------------------------------------------

    def render(self, width: int, height: int) -> list[Row]:
        """Exactly ``height`` rows of ``width`` cells."""
        self.size = (width, height)
        if width < MIN_COLUMNS or height < MIN_ROWS:
            text = t(
                "memview.too_small",
                width=MIN_COLUMNS,
                height=MIN_ROWS,
                columns=width,
                rows=height,
            )
            row = Row(width)
            row.put(min(MARGIN, max(width - 1, 0)), clip(text, max(width - 2 * MARGIN, 1)), "m")
            return [row] + [Row(width) for _ in range(height - 1)]
        rows = self._title(width)
        if self.detail is not None:
            room = max(height - HEAD_ROWS - FOOT_ROWS - 2, 1)
            body = self._detail(width)
            self.scroll = min(self.scroll, max(len(body) - room, 0))
            rows += [Row(width), self._detail_head(width), Row(width)]
            rows += body[self.scroll : self.scroll + room]
            rows = rows[: height - FOOT_ROWS]
            rows += [Row(width) for _ in range(height - FOOT_ROWS - len(rows))]
            foot = Row(width)
            foot.put(MARGIN, clip(t("memview.keys_detail"), width - 2 * MARGIN), "d")
            return [*rows, Row(width), foot]
        rows.append(Row(width))
        columns, canvas_rows = self.canvas_size()
        body, drawn, visible = self._canvas(columns, canvas_rows)
        for line in body:
            row = Row(width)
            row.cells[MARGIN : MARGIN + columns] = line
            rows.append(row)
        return [*rows, Row(width), self._footer(width, drawn, visible)]

    def _title(self, width: int) -> list[Row]:
        top, bottom = Row(width), Row(width)
        for row, dots in zip((top, bottom), theme.braille(theme.G), strict=True):
            row.put(MARGIN, f" {dots} ", "logo")
        end = top.put(9, t("memview.title"), "b")
        graph = self.graph
        total = graph.total if graph is not None else int(self.stats.get("total") or 0)
        bank = str(self.stats.get("bank", ""))
        heading = clip(t("memview.heading", bank=bank, count=number(total)), 40)
        end = top.put(end + 2, heading, "m")
        self._filters(top, end + 3, width - MARGIN)
        x1 = width - MARGIN
        if self.query or self.typing:
            self._search(bottom, 11, x1)
        else:
            hint = t("memview.hint")
            if text_width(hint) > x1 - 9:
                hint = t("memview.hint_short")
            graph = self.graph
            more = " · " + t("memview.hint_more")
            fits = text_width(hint + more) <= x1 - 9
            if fits and graph is not None and len(graph.nodes) < graph.total:
                hint += more
            bottom.put(9, clip(hint, x1 - 9), "d")
        return [top, bottom]

    def _filters(self, row: Row, start: int, end: int) -> None:
        """The filters as chips on the right of the title: all, world ... this session, the
        ones that are on in the orange tint. When the row is too narrow, only those."""
        items = [*KINDS, "session"]

        def label(kind: str | None) -> str:
            return t(f"memview.filter_{kind or 'all'}")

        def on(kind: str | None) -> bool:
            return self.session_only if kind == "session" else kind == self.kind

        full = sum(text_width(label(kind)) + 2 for kind in items) + len(items) - 1
        if end - start >= full:
            x = end - full
            for kind in items:
                if on(kind):
                    x = row.put(x, f" {label(kind)} ", "chip_o") + 1
                else:
                    x = row.put(x + 1, label(kind), "m") + 2
            return
        shown = [label(kind) for kind in items if on(kind)]
        x = end
        for text in reversed(shown):
            x = row.right(x, f" {text} ", "chip_o") - 1
            if x < start:
                break

    def _search(self, row: Row, x0: int, x1: int) -> None:
        row.put(x0 - 2, "›", "o b")
        if self.searched != self.query or self.loading:
            status = t("memview.searching") if self.query else ""
        elif self.matches is None:
            status = ""
        else:
            shown = len(self.matches)
            if self.match_total > shown:
                status = t(
                    "memview.matches_shown", shown=number(shown), count=number(self.match_total)
                )
            elif shown == 0:
                status = t("memview.no_match")
            elif shown == 1:
                status = t("memview.match_one")
            else:
                status = t("memview.matches", count=number(shown))
        keys = t("memview.search_keys")
        start = row.right(x1, keys, "d") - 3 if x1 - x0 > 60 else x1
        if status:
            start = row.right(start, status, "m") - 3
        end = row.put(x0, clip(self.query, start - x0 - 1))
        if self.typing:
            row.put(end, theme.CURSOR_BAR, "o")

    def _footer(self, width: int, drawn: int, visible: int) -> Row:
        row = Row(width)
        graph = self.graph
        if graph is None:
            return row
        loaded = len(graph.nodes)
        parts = [
            t("memview.memories_of", count=number(loaded), total=number(graph.total))
            if graph.total > loaded
            else t("memview.memories", count=number(loaded))
        ]
        if visible < loaded:
            parts.append(t("memview.visible", count=number(visible)))
        parts += [
            t("memview.links", count=number(drawn)),
            t("memview.zoom", zoom=f"{self.camera.zoom:.1f}"),
        ]
        left = " · ".join(parts)
        x1 = width - MARGIN
        for key in ("memview.keys_filter", "memview.keys_filter_short"):
            keys = t(key)
            if text_width(left) + text_width(keys) + 4 <= x1 - MARGIN:
                x1 = row.right(x1, keys, "d") - 4
                break
        row.put(MARGIN, clip(left, x1 - MARGIN), "d")
        return row

    # the canvas --------------------------------------------------------------------------------

    def _canvas(self, columns: int, rows: int) -> tuple[list[list[tuple[str, Style]]], int, int]:
        """The canvas as cells, how many links are drawn and how many memories are on it.
        When the cloud is a picture, the cells stay empty: the picture goes on top of them."""
        blank: tuple[str, Style] = (" ", theme.PLAIN)
        cells: list[list[tuple[str, Style]]] = [[blank] * columns for _ in range(rows)]
        graph = self.graph
        if graph is None or self.error or not graph.nodes:
            if self.error:
                text, names = self.error, "d"
            elif graph is None or self.loading:
                text, names = t("memview.loading"), "d"
            else:
                key = "memview.empty_session" if self.session_only else "memview.empty"
                text, names = t(key), "m"
            note = Row(columns)
            note.put(INDENT - MARGIN, clip(text, columns - INDENT), names)
            cells[min(4, rows - 1)] = note.cells
            return cells, 0, 0
        scene = self.picture()
        if scene is not None:
            return cells, len(scene.lines), len(scene.shown)
        w, h = columns * 2, rows * 4
        ends = self.positions()
        searching = self.matches is not None
        layer, drawn = self._link_layer(columns, rows, ends, searching)
        for y in range(rows):
            line = cells[y]
            for x, (bits, level) in enumerate(layer[y]):
                if bits:
                    line[x] = (chr(0x2800 | bits), style(link_colour(level, searching)))
        if self.selected >= 0:
            self._own_links(cells, columns, rows, ends)
        matched = set(self.matches or [])
        order = sorted(range(len(graph.nodes)), key=lambda i: (graph.counts[i], i))
        shown = [i for i in order if 0 <= ends[i][0] < w and 0 <= ends[i][1] < h]
        # A crowded canvas draws memories as braille dots where they really are, not as one
        # glyph per cell; a glyph per cell would line them up in rows.
        crowded = len(shown) * CROWDED > columns * rows
        dots: dict[tuple[int, int], tuple[int, str, bool]] = {}
        for i in shown:
            x, y = ends[i]
            colour = dot_colour(graph.share[i])
            big = graph.big[i] and (not crowded or graph.share[i] >= CROWDED_BIG)
            bold = False
            if searching:
                if i in matched:
                    colour, big, bold = blend(colour, theme.ORANGE2, 0.5), not crowded or big, True
                else:
                    colour, big = blend(theme.BACKGROUND, colour, 0.35), False
            if crowded and not big:
                for dx, dy in ((0, 0), (1, 0)):
                    px, py = min(int(x) + dx, w - 1), min(int(y) + dy, h - 1)
                    cell = (px // 2, py // 4)
                    bits = dots[cell][0] if cell in dots else 0
                    dots[cell] = (bits | dot_bit(px, py), colour, bold)
                continue
            dots.pop((int(x) // 2, int(y) // 4), None)
            cells[int(y) // 4][int(x) // 2] = ("●" if big else "•", style(colour, None, bold))
        for (cx, cy), (bits, colour, bold) in dots.items():
            if cells[cy][cx][0] not in "●•":
                cells[cy][cx] = (chr(0x2800 | bits), style(colour, None, bold))
        visible = len(shown)
        if 0 <= self.selected < len(graph.nodes):
            x, y = ends[self.selected]
            if 0 <= x < w and 0 <= y < h:
                cx, cy = int(x) // 2, int(y) // 4
                cells[cy][cx] = ("●", style(theme.ORANGE2, SELECTED_BG, True))
                if not self.typing:  # while typing, the panel would hide the matches
                    self._tip(cells, columns, rows, cx, cy)
        return cells, drawn, visible

    def _link_layer(
        self, columns: int, rows: int, ends: list[Point], dim: bool
    ) -> tuple[list[list[tuple[int, int]]], int]:
        """The faint lines, thinned to what the canvas can show. Kept until the picture moves."""
        graph = self.graph
        assert graph is not None
        camera = self.camera
        key = (id(graph), columns, rows, camera.x, camera.y, camera.zoom)
        if self._links is not None and self._links[0] == key:
            return self._links[1]
        canvas = Canvas(columns, rows)
        picked = thin(graph.edges, ends, canvas)
        for index in picked:
            a, b = graph.edges[index][0], graph.edges[index][1]
            canvas.line(*ends[a], *ends[b])
        top = LINK_LEVELS - 1
        layer = [
            [
                (bits, min(round(math.log1p(hits) / math.log1p(20) * top), top) if bits else 0)
                for bits, hits in line
            ]
            for line in canvas.cells()
        ]
        self._links = (key, (layer, len(picked)))
        return layer, len(picked)

    def own(self, count: int) -> list[Edge]:
        """The selected memory's ``count`` strongest links. A memory can have hundreds; drawn
        all, they would hide the picture."""
        graph = self.graph
        assert graph is not None
        mine = self.selected
        own = [edge for edge in graph.edges if mine in (edge[0], edge[1])]
        own.sort(key=lambda edge: -strength(edge))
        return own[:count]

    def _own_links(
        self, cells: list[list[tuple[str, Style]]], columns: int, rows: int, ends: list[Point]
    ) -> None:
        """The selected memory's strongest links, brighter."""
        canvas = Canvas(columns, rows)
        for a, b, _weight, _bits in self.own(OWN_LINKS):
            canvas.line(*ends[a], *ends[b])
        bright = style(OWN_LINK)
        for y, line in enumerate(canvas.cells()):
            for x, (bits, _hits) in enumerate(line):
                if bits:
                    cells[y][x] = (chr(0x2800 | bits), bright)

    def tip_rows(self, width: int) -> list[Row]:
        """The panel for the selected memory: its type, date, the start of it, its links."""
        graph = self.graph
        assert graph is not None
        node = graph.nodes[self.selected]
        inner = width - 2
        lines = wrap(one_line(node.get("text") or ""), inner)
        if len(lines) > 3:
            lines = [*lines[:2], clip(lines[2] + " " + " ".join(lines[3:]), inner)]
        box = [Row(width) for _ in range(len(lines) + 2)]
        for row in box:
            row.fill(0, width, theme.PANEL2)
        kind = str(node.get("fact_type") or "")
        chip = _CHIPS.get(kind, "chip")
        end = box[0].put(1, f" {kind} ", "chip_l" if chip == "chip" else chip) if kind else 1
        box[0].put(end + 1, clip(when(node.get("date"), full=True), inner - end), "m")
        for index, line in enumerate(lines):
            box[index + 1].put(1, line)
        count = number(graph.counts[self.selected])
        box[-1].put(1, clip(t("memview.tip", count=count), inner), "d")
        return box

    def tip_width(self, columns: int) -> int:
        return min(TIP_WIDTH, max(columns // 2 - 3, 16))

    def _tip(
        self, cells: list[list[tuple[str, Style]]], columns: int, rows: int, cx: int, cy: int
    ) -> None:
        """The panel next to the selected memory, on the braille canvas."""
        width = self.tip_width(columns)
        box = self.tip_rows(width)
        left = cx + 2 if cx + 2 + width <= columns else cx - 1 - width
        left = min(max(left, 0), max(columns - width, 0))
        top = min(max(cy - 1, 0), max(rows - len(box), 0))
        for dy, row in enumerate(box):
            y = top + dy
            if 0 <= y < rows:
                line = cells[y]
                for dx, cell in enumerate(row.cells):
                    if 0 <= left + dx < columns:
                        line[left + dx] = cell

    # the picture -------------------------------------------------------------------------------

    def picture(self) -> Scene | None:
        """What the picture shows now, or None when the canvas is text: braille, the detail,
        a message, or nothing loaded."""
        graph = self.graph
        if self.cell is None or graph is None or self.error or not graph.nodes:
            return None
        if self.detail is not None:
            return None
        width, height = self.size
        if width < MIN_COLUMNS or height < MIN_ROWS:
            return None
        w, h = self.dots()
        camera = self.camera
        matched = frozenset(self.matches) if self.matches is not None else None
        key = (id(graph), w, h, camera.x, camera.y, camera.zoom, matched)
        if self._scene is not None and self._scene.key == key:
            return self._scene
        count = len(graph.nodes)
        ends = self.positions()
        reach = 12  # pixels: a dot this far off the edge still shows a part of itself
        order = sorted(range(count), key=lambda i: (graph.counts[i], i))
        shown = [
            i
            for i in order
            if -reach <= ends[i][0] < w + reach and -reach <= ends[i][1] < h + reach
        ]
        density = min(1.0, math.sqrt(250 / max(count, 1)))
        per = (3 if count <= 300 else 2 if count <= 600 else 1) + (1 if camera.zoom >= 2 else 0)
        if self._picked is None or self._picked[0] != (id(graph), per):
            picked = strongest(count, graph.edges, per)
            self._picked = ((id(graph), per), [graph.edges[i][:2] for i in picked])
        lines = [
            (a, b)
            for a, b in self._picked[1]
            if clip_line(*ends[a], *ends[b], w - 1, h - 1) is not None
        ]
        sx, sy = camera.scales(w, h)
        middle = camera.to_dots((0.0, 0.0), w, h)
        cloud = (middle[0], middle[1], sx, sy)
        self._scene = Scene(
            w, h, ends, graph.share, lines, shown, cloud, matched, density, camera.zoom, key
        )
        return self._scene

    def overlay(self) -> Overlay | None:
        """The selected memory on the picture, its strongest links and its panel."""
        scene = self.picture()
        graph = self.graph
        if scene is None or graph is None or not 0 <= self.selected < len(graph.nodes):
            return None
        x, y = scene.points[self.selected]
        if not (0 <= x < scene.width and 0 <= y < scene.height):
            return None
        links = [
            scene.points[b if a == self.selected else a]
            for a, b, _w, _bits in self.own(OWN_LINKS_PICTURE)
        ]
        tip = None if self.typing else self._picture_tip(x, y)
        return Overlay(self.selected, (x, y), graph.share[self.selected], links, tip)

    def _picture_tip(self, x: float, y: float) -> Tip:
        """The panel beside the memory, with a cell free all round it for its frame."""
        assert self.cell is not None
        cw, ch = self.cell
        columns, rows = self.canvas_size()
        cx, cy = int(x // cw), int(y // ch)
        width = self.tip_width(columns)
        box = self.tip_rows(width)
        left = cx + 3 if cx + 3 + width + 1 <= columns else cx - 2 - width
        left = min(max(left, 1), max(columns - width - 1, 1))
        top = min(max(cy - 1, 1), max(rows - len(box) - 1, 1))
        return Tip(left, top, box)

    def _detail_head(self, width: int) -> Row:
        row = Row(width)
        item = self.detail or {}
        row.put(MARGIN, "‹", "o b")
        kind = str(item.get("fact_type") or "")
        end = row.put(INDENT, f" {kind} ", _CHIPS.get(kind, "chip")) if kind else INDENT
        row.put(end + 2, when(item.get("date"), full=True), "m")
        return row

    def _field(self, width: int, label: str, value: str, names: str = "m") -> list[Row]:
        rows = []
        lines = wrap(value, max(width - INDENT - LABEL - MARGIN, 10)) if value else []
        for index, line in enumerate(lines):
            row = Row(width)
            if index == 0:
                row.put(INDENT, label, "d")
            row.put(INDENT + LABEL, line, names)
            rows.append(row)
        return rows

    def _detail(self, width: int) -> list[Row]:
        item = self.detail or {}
        rows: list[Row] = []
        for line in wrap(str(item.get("text") or "").strip(), width - INDENT - MARGIN):
            row = Row(width)
            row.put(INDENT, line)
            rows.append(row)
        rows.append(Row(width))
        kind = str(item.get("fact_type") or "")
        rows += self._field(width, t("memview.field_type"), kind)
        rows += self._field(width, t("memview.field_date"), when(item.get("date"), full=True))
        occurred = item.get("occurred_start")
        if occurred and occurred != item.get("date"):
            rows += self._field(width, t("memview.field_occurred"), when(occurred, full=True))
        rows += self._field(
            width, t("memview.field_entities"), ", ".join(item.get("entities") or [])
        )
        rows += self._field(width, t("memview.field_tags"), ", ".join(item.get("tags") or []))
        if kind == "observation":
            count = int(item.get("proof_count") or 0)
            backed = t("memview.backed_one") if count == 1 else t("memview.backed", count=count)
            rows += self._field(width, t("memview.field_backed"), backed, "o2")
        links = item.get("links") or {}
        if links:
            text = " · ".join(
                f"{t(f'memview.link_{kind}')} {number(int(links.get(kind) or 0))}"
                for kind in LINK_TYPES
            )
            rows += self._field(width, t("memview.field_links"), text)
        rows += self._field(width, t("memview.field_context"), one_line(item.get("context") or ""))
        rows += self._field(width, t("memview.field_document"), str(item.get("document_id") or ""))
        rows += self._field(width, t("memview.field_id"), str(item.get("id") or ""), "d")
        return rows


def plain_summary(stats: dict[str, Any], page: dict[str, Any]) -> str:
    """The view as plain text, for a chat without colour: the counts and the newest memories
    of this session."""
    kinds = stats.get("kinds") or {}
    lines = [
        t("memview.plain_title") + "  " + t("memview.bank", bank=stats.get("bank", "")),
        "  ".join(
            [
                t("memview.memories", count=number(int(stats.get("total") or 0))),
                *(
                    t("memview.kind_count", count=number(int(kinds.get(k) or 0)), kind=k)
                    for k in ("world", "experience", "observation")
                ),
                t("memview.documents", count=number(int(stats.get("documents") or 0))),
            ]
        ),
    ]
    pending = int(stats.get("pending_consolidation") or 0)
    if pending:
        lines.append(t("memview.pending", count=number(pending)))
    items = page.get("items") or []
    if not items:
        lines.append(t("memview.empty_session"))
        return "\n".join(lines)
    lines.append(t("memview.plain_session"))
    for item in items:
        kind = str(item.get("fact_type") or "")
        lines.append(f"  {kind:<12} {when(item.get('date')):<12} {one_line(item.get('text', ''))}")
    more = int(page.get("total") or 0) - len(items)
    if more > 0:
        lines.append(t("memview.plain_more", count=number(more)))
    return "\n".join(lines)


# the mouse ---------------------------------------------------------------------------------------

PRESS, RELEASE, DRAG, MOVE, WHEEL_UP, WHEEL_DOWN = (
    "press",
    "release",
    "drag",
    "move",
    "wheel_up",
    "wheel_down",
)


def mouse(data: str) -> tuple[str, int, int] | None:
    """A mouse report from the terminal as (what, column, row), both from 0. SGR reports
    (``ESC [ < b ; x ; y M``) and the old ``ESC [ M bxy`` ones. None for anything else."""
    if data.startswith("\x1b[<") and data[-1:] in ("M", "m"):
        try:
            button, x, y = (int(part) for part in data[3:-1].split(";"))
        except ValueError:
            return None
        released = data[-1] == "m"
    elif data.startswith("\x1b[M") and len(data) >= 6:
        button, x, y = (ord(ch) - 32 for ch in data[3:6])
        released = button & 3 == 3
    else:
        return None
    x, y = x - 1, y - 1
    if button & 64:
        return (WHEEL_DOWN if button & 1 else WHEEL_UP), x, y
    if button & 32:
        return (DRAG if button & 3 != 3 else MOVE), x, y
    if released:
        return RELEASE, x, y
    if button & 3 == 0:
        return PRESS, x, y
    return None


_answered: bool | None = None  # whether the terminal answered the last time it was asked


def picture_cell(setting: str, env: dict[str, str] | None = None) -> tuple[int, int] | None:
    """The cell size in pixels when the cloud can be a sixel picture here, or None for text.

    Asks the terminal (DA1 and the cell size) on the chat's own terminal, before the view takes
    the keyboard. A terminal that did not answer once is not asked again in this process, so a
    late answer cannot turn up as keys later.
    """
    global _answered
    env = dict(os.environ) if env is None else env
    if setting == sixel.TEXT:
        return None
    try:
        fd_in, fd_out = sys.stdin.fileno(), sys.stdout.fileno()
        terminal = os.isatty(fd_in) and os.isatty(fd_out)
    except (AttributeError, OSError, ValueError):
        terminal = False
    if not terminal:
        return None
    probe = None
    if _answered is not False and sixel.should_ask(env):
        size = os.get_terminal_size(fd_out)
        try:
            reply = sixel.ask(fd_in, fd_out)
        except OSError:
            reply = ""
        probe = sixel.parse(reply, size.columns, size.lines)
        _answered = probe.sixel is not None
    if sixel.choose(setting, env, probe) != sixel.SIXEL:
        return None
    if probe is not None and probe.cell is not None:
        return probe.cell
    size = os.get_terminal_size(fd_out)
    return sixel.window_cell(fd_out, size.columns, size.lines) or sixel.DEFAULT_CELL


async def show(view: MemoryView, out: Any, depth: str, graphics: str = sixel.TEXT) -> None:
    """Put the view on the screen until it is closed. Runs on the chat's event loop.

    ``graphics`` is ``[memory] view_graphics``: ``auto`` draws the cloud as a sixel picture
    when the terminal says it can, ``sixel`` always does, and ``text`` never does.

    The mouse is on only while the view is open: prompt_toolkit turns it off again when the
    view closes, so the chat keeps the terminal's own text selection.
    """
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.keys import Keys
    from prompt_toolkit.layout import Layout, Window
    from prompt_toolkit.layout.controls import FormattedTextControl
    from prompt_toolkit.output import ColorDepth

    from gary.cli.prompt import _App
    from gary.cli.rolig import CLEAR_ALL, START

    painter: Any = None
    # asked in a thread, so a load that has already started goes on meanwhile
    cell = await asyncio.to_thread(picture_cell, graphics)
    if cell is not None:
        try:
            from gary.cli import memdraw
        except ImportError:  # Pillow is missing: the braille view still works
            cell = None
    view.cell = cell

    def fragments() -> list[tuple[str, str]]:
        size = app.output.get_size()
        out_: list[tuple[str, str]] = []
        for index, row in enumerate(view.render(max(size.columns, 20), max(size.rows, 5))):
            if index:
                out_.append(("", "\n"))
            out_.extend(row.fragments())
        return out_

    keys = KeyBindings()
    loading: asyncio.Task[None] | None = None
    searching: asyncio.Task[None] | None = None

    def load() -> None:
        """Fetch the picture for the current filter, in the background."""
        nonlocal loading
        if loading is not None and not loading.done():
            loading.cancel()

        async def run() -> None:
            app.invalidate()
            while await view.load():
                app.invalidate()
                if view.query:
                    await view.search()
                    app.invalidate()
            app.invalidate()

        loading = app.create_background_task(run())

    def search(delay: float = SEARCH_SECONDS) -> None:
        nonlocal searching
        if searching is not None and not searching.done():
            searching.cancel()

        async def run() -> None:
            await asyncio.sleep(delay)
            app.invalidate()
            while await view.search():
                app.invalidate()

        searching = app.create_background_task(run())

    def bind(*names: str) -> Any:
        def add(handler: Any) -> Any:
            for name in names:
                keys.add(name)(handler)
            return handler

        return add

    for name, (dx, dy) in {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}.items():

        def move(event: Any, dx: int = dx, dy: int = dy) -> None:
            view.arrow(dx, dy)

        keys.add(name)(move)

        def shifted(event: Any, dx: int = dx, dy: int = dy) -> None:
            view.pan(dx, dy)

        keys.add(f"s-{name}")(shifted)

    commands: dict[str, Any] = {
        "+": lambda: view.zoom(ZOOM_STEP),
        "=": lambda: view.zoom(ZOOM_STEP),
        "-": lambda: view.zoom(1 / ZOOM_STEP),
        "_": lambda: view.zoom(1 / ZOOM_STEP),
        "0": view.reset,
        "h": lambda: view.pan(-1, 0),
        "l": lambda: view.pan(1, 0),
        "k": lambda: view.pan(0, -1),
        "j": lambda: view.pan(0, 1),
    }

    def command(key: str) -> bool:
        """A command key, when nothing is being typed. True when it was one."""
        if view.typing or view.detail is not None or key not in COMMAND_KEYS or key == "/":
            return False
        if key in commands:
            commands[key]()
        elif key == "m":
            if view.more():
                load()
        elif key == "s":
            view.toggle_session()
            load()
        elif key in "1234" and view.set_kind(KINDS[int(key) - 1]):
            load()
        return True

    @bind("enter")
    def _(event: Any) -> None:
        view.enter()

    @keys.add("escape", eager=True)
    def _(event: Any) -> None:
        if view.escape():
            event.app.exit()

    @bind("c-c")
    def _(event: Any) -> None:
        event.app.exit()

    @bind("backspace")
    def _(event: Any) -> None:
        if view.erase():
            search(SEARCH_SECONDS if view.query else 0)

    @bind("pageup")
    def _(event: Any) -> None:
        if view.detail is not None:
            view.arrow(0, -10)
        else:
            view.zoom(ZOOM_STEP)

    @bind("pagedown")
    def _(event: Any) -> None:
        if view.detail is not None:
            view.arrow(0, 10)
        else:
            view.zoom(1 / ZOOM_STEP)

    @keys.add(Keys.Any)
    def _(event: Any) -> None:
        data = event.data
        if data.startswith("\x1b"):
            return  # a key this view has no use for
        if len(data) == 1 and command(data):
            return
        if view.type(data):
            search()

    pressed: list[int] = []  # where the left button went down, while it is down
    dragged = False

    @keys.add(Keys.Vt100MouseEvent)
    def _(event: Any) -> Any:
        nonlocal dragged
        found = mouse(event.data)
        if found is None:
            return NotImplemented
        what, x, y = found
        if what == PRESS:
            pressed[:] = [x, y]
            dragged = False
            return NotImplemented
        if what == DRAG and pressed:
            view.drag(x - pressed[0], y - pressed[1])
            pressed[:] = [x, y]
            dragged = True
            return None
        if what == RELEASE:
            was_click = bool(pressed) and not dragged
            pressed.clear()
            if was_click:
                view.click(x, y)
                return None
            return NotImplemented
        if what in (WHEEL_UP, WHEEL_DOWN):
            view.wheel(x, y, what == WHEEL_UP)
            return None
        return NotImplemented  # the pointer moving over the view changes nothing

    app: _App = _App(
        layout=Layout(Window(FormattedTextControl(fragments, show_cursor=False))),
        key_bindings=keys,
        full_screen=False,
        erase_when_done=True,
        mouse_support=True,
        color_depth=(
            ColorDepth.DEPTH_24_BIT if depth == theme.TRUECOLOR else ColorDepth.DEPTH_8_BIT
        ),
    )

    if cell is not None:
        painter = memdraw.Painter(view, app.output, depth)
        app.before_render += lambda _app: painter.before()
        # the last draw, as the view closes, erases it; nothing to put back then
        app.after_render += lambda _app: None if _app.is_done else painter.after()
        painter.watch(app.output)

    def resized() -> None:
        app.output.write_raw(CLEAR_ALL)
        app.output.flush()
        if painter is not None:
            painter.erased()

    app.on_resize = resized
    out.write(START)
    out.flush()
    try:
        await app.run_async(pre_run=load)
    finally:
        if painter is not None:
            painter.release()
        for task in (loading, searching):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        view.graph = view.detail = view._scene = view._picked = view._links = None
        give_back()


def give_back() -> None:
    """Hand the memory the view used back to the system. The bank's answer and the picture are
    many small and some large allocations; without this the C library keeps them for later and
    the chat stays as big as the view was. Only glibc has it; elsewhere it does nothing."""
    if not sys.platform.startswith("linux"):
        return
    import ctypes
    import gc

    gc.collect()
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL("libc.so.6").malloc_trim(0)
