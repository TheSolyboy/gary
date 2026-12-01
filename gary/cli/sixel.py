"""Sixel: pictures in the terminal, for ``/memory-view``.

A sixel image is text: a DCS string where each character is six pixels stacked on top of each
other, one colour at a time, band by band. Windows Terminal (1.22 and later), xterm, WezTerm,
foot, mlterm and others draw it; a terminal says it can in its answer to DA1 (``ESC [ c``), where
a ``4`` in the list means sixel.

The encoder is pure Python but does the heavy part with C-level operations: one band of six
rows becomes, per colour, six ``bytes.translate`` calls whose results are ORed together as big
integers, so every column's six bits are made at once. That keeps a full picture of the memory
view at a few tens of milliseconds instead of seconds.

Nothing here draws; ``gary.cli.memdraw`` makes the picture. Nothing here imports Pillow either.
"""

from __future__ import annotations

import os
import re
import select
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

AUTO, SIXEL, TEXT = "auto", "sixel", "text"
GRAPHICS = (AUTO, SIXEL, TEXT)
DEFAULT_CELL = (10, 20)  # Windows Terminal draws sixel on a virtual 10 x 20 cell
PROBE_SECONDS = 1.0  # the longest the view waits for the terminal to answer

# The questions, in this order: the cell size in pixels, the text area in pixels, and DA1.
# Terminals answer in order and every terminal answers DA1, so its answer ends the wait.
QUERY = "\x1b[16t\x1b[14t\x1b[c"

_DA1 = re.compile(r"\x1b\[\?([\d;]*)c")
_CELL = re.compile(r"\x1b\[6;(\d+);(\d+)t")
_AREA = re.compile(r"\x1b\[4;(\d+);(\d+)t")


@dataclass(frozen=True)
class Probe:
    """What the terminal said about itself. None where it did not say."""

    sixel: bool | None = None
    cell: tuple[int, int] | None = None  # (width, height) of one cell in pixels


def parse(reply: str, columns: int = 0, rows: int = 0) -> Probe:
    """Read the answers to ``QUERY``. ``columns`` and ``rows`` turn the text area's size into
    a cell size when the terminal does not give the cell size itself."""
    sixel = None
    found = _DA1.search(reply)
    if found:
        sixel = "4" in found.group(1).split(";")
    cell = None
    size = _CELL.search(reply)
    if size:
        height, width = int(size.group(1)), int(size.group(2))
        if width > 0 and height > 0:
            cell = (width, height)
    if cell is None and columns > 0 and rows > 0:
        area = _AREA.search(reply)
        if area:
            height, width = int(area.group(1)), int(area.group(2))
            if width >= columns and height >= rows:
                cell = (width // columns, height // rows)
    return Probe(sixel, cell)


def ask(fd_in: int, fd_out: int, timeout: float = PROBE_SECONDS) -> str:
    """Send ``QUERY`` and read the answers, until the DA1 answer or the timeout. The terminal
    is put in raw mode while it answers and set back after."""
    import termios
    import tty

    saved = termios.tcgetattr(fd_in)
    reply = b""
    try:
        tty.setraw(fd_in, termios.TCSANOW)
        os.write(fd_out, QUERY.encode())
        end = time.monotonic() + timeout
        while not _DA1.search(reply.decode("latin-1")):
            left = end - time.monotonic()
            if left <= 0:
                break
            ready, _, _ = select.select([fd_in], [], [], left)
            if ready:
                chunk = os.read(fd_in, 1024)
                if not chunk:
                    break
                reply += chunk
    finally:
        termios.tcsetattr(fd_in, termios.TCSANOW, saved)
    return reply.decode("latin-1")


def window_cell(fd: int, columns: int, rows: int) -> tuple[int, int] | None:
    """The cell size from the window size in pixels the terminal gave the pty, if it did."""
    import fcntl
    import struct
    import termios

    try:
        packed = fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8)
    except OSError:
        return None
    _rows, _columns, width, height = struct.unpack("HHHH", packed)
    if width and height and columns > 0 and rows > 0:
        return width // columns, height // rows
    return None


def choose(setting: str, env: Mapping[str, str], probe: Probe | None) -> str:
    """``sixel`` or ``text``: the setting, then what the terminal said it can do.

    ``auto`` needs a ``4`` in the DA1 answer, and leaves out a ``TERM`` that cannot have it
    (``dumb``, ``linux``) without asking. ``sixel`` draws even when the answer did not say so.
    """
    if setting == TEXT:
        return TEXT
    if setting == SIXEL:
        return SIXEL
    if not should_ask(env):
        return TEXT
    return SIXEL if probe is not None and probe.sixel else TEXT


def should_ask(env: Mapping[str, str]) -> bool:
    """Whether the terminal is worth asking at all."""
    term = env.get("TERM", "")
    return bool(term) and term not in ("dumb", "linux") and not term.startswith("vt100")


# encoding ----------------------------------------------------------------------------------------

_ADD = bytes((i + 63) % 256 for i in range(256))  # bits to sixel characters
_RUN = re.compile(rb"\?{4,}|~{4,}")
_TABLES: dict[int, tuple[bytes, ...]] = {}  # per colour: one table per row in the band


def _tables(colour: int) -> tuple[bytes, ...]:
    found = _TABLES.get(colour)
    if found is None:
        tables = []
        for row in range(6):
            table = bytearray(256)
            table[colour] = 1 << row
            tables.append(bytes(table))
        found = _TABLES[colour] = tuple(tables)
    return found


def _repeat(match: re.Match[bytes]) -> bytes:
    run = match.group(0)
    return b"!%d%s" % (len(run), run[:1])


def encode(
    width: int,
    height: int,
    pixels: bytes,
    palette: Sequence[tuple[int, int, int]],
    transparent: int | None = None,
) -> str:
    """An image as a sixel string, ready to write at the cursor.

    ``pixels`` holds one palette index per pixel, row by row. Pixels with the ``transparent``
    index are not drawn, so the terminal's own background shows through them. The image is
    square-pixelled (raster attributes 1:1) and the background of the image is left alone.
    """
    if width <= 0 or height <= 0:
        return ""
    used = sorted(set(pixels) - {transparent})
    out = [b'\x1bP9;1;0q"1;1;%d;%d' % (width, height)]
    for index in used:
        r, g, b = palette[index]
        out.append(b"#%d;2;%d;%d;%d" % (index, *(round(v * 100 / 255) for v in (r, g, b))))
    for top in range(0, height, 6):
        rows = [pixels[y * width : (y + 1) * width] for y in range(top, min(top + 6, height))]
        band = b"".join(rows)
        lines = []
        for index in used:
            mark = bytes((index,))
            if mark not in band:
                continue
            # only the columns between the colour's first and last pixel in the band
            low, high = width, -1
            for line in rows:
                first = line.find(mark)
                if first >= 0:
                    low = min(low, first)
                    high = max(high, line.rfind(mark))
            tables = _tables(index)
            bits = 0
            for row, line in enumerate(rows):
                bits |= int.from_bytes(line[low : high + 1].translate(tables[row]), "big")
            text = bits.to_bytes(high + 1 - low, "big").translate(_ADD)
            lead = b"!%d?" % low if low > 3 else b"?" * low
            lines.append(b"#%d%s%s" % (index, lead, _RUN.sub(_repeat, text)))
        out.append(b"$".join(lines) + b"-")
    out.append(b"\x1b\\")
    return b"".join(out).decode("ascii")
