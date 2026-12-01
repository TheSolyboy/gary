"""Quiff in the terminal: each pixel is half a cell, drawn with ``▀`` and ``▄`` in the colours of
``docs/design/mascot/quiff.json``. Two pixels on top of each other make one cell, so a 16 x 13
Quiff takes 16 columns and 7 rows.

Only the interactive chat with colour draws Quiff; ``-p``, pipes, ``NO_COLOR`` and ``TERM=dumb``
never import this module. ``[ui] mascot = false`` turns it off.
"""

from __future__ import annotations

from functools import cache

from gary.cli.theme import PLAIN, Row, Style
from gary.quiff import Anim, box
from gary.quiff_data import PALETTE, STATES

UPPER, LOWER = "▀", "▄"
DWELL = 0.6  # seconds a state shows at least
FULL, COMPACT = "full", "compact"

Cell = tuple[str, Style]


@cache
def anims(size: str) -> dict[str, Anim]:
    return {
        name: Anim(ms=ms, loop=loop, next=nxt, anchor=anchor, frames=frames)
        for name, (ms, loop, nxt, anchor, frames) in STATES[size].items()
    }


@cache
def frame_box(size: str, states: tuple[str, ...] | None = None) -> tuple[int, int, int, int]:
    """The pixel box every state of a size is drawn in (``gary.quiff.box``), its height made
    even so it fills whole rows. Only ``states`` when given."""
    chosen = anims(size) if states is None else {n: anims(size)[n] for n in states}
    left, top, width, height = box(chosen.values())
    return left, top - height % 2, width, height + height % 2


def columns(size: str, states: tuple[str, ...] | None = None) -> int:
    return frame_box(size, states)[2]


def lines(size: str, states: tuple[str, ...] | None = None) -> int:
    """How many terminal rows Quiff takes in this size."""
    return frame_box(size, states)[3] // 2


@cache
def cells(
    size: str, state: str, index: int, states: tuple[str, ...] | None = None
) -> tuple[tuple[Cell, ...], ...]:
    """One frame as rows of cells, placed in the size's box so the body never moves."""
    left, top, width, height = frame_box(size, states)
    anim = anims(size)[state]
    frame = anim.frames[index % len(anim.frames)]
    ax, ay = anim.anchor

    def pixel(x: int, y: int) -> str | None:
        fx, fy = x + left + ax, y + top + ay
        if 0 <= fy < len(frame) and 0 <= fx < len(frame[0]):
            return PALETTE.get(frame[fy][fx])
        return None

    out = []
    for row in range(height // 2):
        line = []
        for x in range(width):
            upper, lower = pixel(x, 2 * row), pixel(x, 2 * row + 1)
            if upper and lower:
                line.append((UPPER, Style(upper, lower)))
            elif upper:
                line.append((UPPER, Style(upper)))
            elif lower:
                line.append((LOWER, Style(lower)))
            else:
                line.append((" ", PLAIN))
        out.append(tuple(line))
    return tuple(out)


def put(
    rows: list[Row],
    x: int,
    size: str,
    state: str,
    index: int,
    states: tuple[str, ...] | None = None,
) -> None:
    """Draw a frame into ``rows`` (one per terminal row) from column ``x``."""
    for row, line in zip(rows, cells(size, state, index, states), strict=False):
        for offset, (ch, style) in enumerate(line):
            if ch != " ":
                row.put_style(x + offset, ch, style)


def paint(
    top: int,
    x: int,
    size: str,
    state: str,
    index: int,
    depth: str,
    states: tuple[str, ...] | None = None,
) -> str:
    """Escape codes that draw a frame at screen row ``top`` (0 based), column ``x``, and put the
    cursor back where it was. Every cell of the box is written, blanks too, so nothing of the
    frame before is left."""
    from gary.cli.theme import RESET, sgr

    out = ["\x1b7"]  # save the cursor
    for offset, line in enumerate(cells(size, state, index, states)):
        out.append(f"\x1b[{top + offset + 1};{x + 1}H")
        last: Style | None = None
        for ch, style in line:
            if style != last:
                out.append(RESET if style == PLAIN else sgr(style, depth))
                last = style
            out.append(ch)
        out.append(RESET)
    out.append("\x1b8")  # and back
    return "".join(out)


class Player:
    """Which frame of which state shows now. A one-shot (done, error) plays once and then
    turns into the state it names. A state stays at least ``DWELL`` seconds, so a tool that
    takes a few milliseconds still shows; the next state waits its turn."""

    def __init__(self, size: str, state: str, now: float) -> None:
        self.size = size
        self.state = state
        self.since = now
        self.pending: str | None = None

    @property
    def anim(self) -> Anim:
        return anims(self.size)[self.state]

    def set(self, state: str, now: float, *, force: bool = False) -> bool:
        """Switch state, now or once this one has had its time. Returns whether it switched."""
        if state == self.state:
            # back to the state on screen: one still waiting its turn (a tool that took a few
            # milliseconds) shows anyway, so it is seen
            return False
        if not force and now - self.since < DWELL:
            self.pending = state
            return False
        self.state, self.since, self.pending = state, now, None
        return True

    def frame(self, now: float) -> int:
        if self.pending is not None and now - self.since >= DWELL:
            self.state, self.since, self.pending = self.pending, self.since + DWELL, None
        index = self.anim.index((now - self.since) * 1000)
        while index is None:  # a one-shot is over
            self.since += self.anim.duration_ms / 1000
            self.state = self.anim.next or "idle"
            index = self.anim.index((now - self.since) * 1000)
        return index

    def next_change(self, now: float) -> float:
        """Seconds until the picture changes."""
        elapsed = (now - self.since) * 1000
        step = self.anim.ms
        wait = (step - elapsed % step) / 1000
        if self.pending is not None:
            wait = min(wait, self.since + DWELL - now)
        return max(wait, 0.01)
