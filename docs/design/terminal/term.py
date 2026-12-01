"""A terminal on paper: a grid of styled cells, written out as ANSI text or drawn as a PNG.

The mockups are built on the grid a real terminal has: one character per cell, a foreground
colour, a background colour and bold. Nothing else. So whatever a picture shows, a program can
print. ``Screen.ansi()`` gives the same screen as escape codes, to look at in a real terminal.

Text comes from the terminal font. Box drawing and block characters are drawn by hand, the way
Windows Terminal, kitty and others do it, so lines meet without gaps.
"""

from __future__ import annotations

import contextlib
import glob
import os
import re
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# The tokens from docs/design/STYLE.md.
BG = "#0d0a08"
O = "#f2902b"  # noqa: E741
O2 = "#ffb35c"
TXT = "#efe9e3"
MUT = "#9a9089"
DIM = "#6d655f"
OK = "#5bd68a"
PUR = "#8f78f0"
INK = "#1a1006"  # the dark dots of the logo, on orange
ERR = "#e8705f"


def rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def blend(base: str, over: str, alpha: float) -> str:
    """``over`` laid on ``base`` with the given opacity. This is how the tints are made."""
    a, b = rgb(base), rgb(over)
    return "#" + "".join(f"{round(x + (y - x) * alpha):02x}" for x, y in zip(a, b, strict=True))


LINE = blend(BG, "#ffecdc", 0.10)  # edges
LINE2 = blend(BG, "#ffecdc", 0.20)  # edges of controls
PANEL = blend(BG, "#ffdcc0", 0.055)  # a surface lifted a little from the background
PANEL2 = blend(BG, "#ffdcc0", 0.10)


@dataclass(frozen=True)
class Style:
    fg: str = TXT
    bg: str | None = None  # None keeps whatever background the cell already has
    bold: bool = False


STYLES: dict[str, dict[str, object]] = {
    "t": {"fg": TXT},
    "m": {"fg": MUT},
    "d": {"fg": DIM},
    "o": {"fg": O},
    "o2": {"fg": O2},
    "ok": {"fg": OK},
    "pur": {"fg": PUR},
    "err": {"fg": ERR},
    "ink": {"fg": INK},
    "line": {"fg": LINE2},
    "b": {"bold": True},
    "ono": {"bg": O},
    "chip_o": {"fg": O2, "bg": blend(BG, O, 0.20)},
    "chip_ok": {"fg": OK, "bg": blend(BG, OK, 0.16)},
    "chip_pur": {"fg": PUR, "bg": blend(BG, PUR, 0.20)},
    "chip": {"fg": MUT, "bg": PANEL2},
    "key": {"fg": TXT, "bg": PANEL2},
    "code": {"fg": O2},
}

Span = tuple[str, Style]
_TAG = re.compile(r"\{(/|[a-z0-9_ ]+)\}")


def parse(text: str, base: Style | None = None) -> list[Span]:
    """``"{o b}orange and bold{/} plain"`` to spans. Tags nest; ``{/}`` closes the last one."""
    stack = [base or Style()]
    spans: list[Span] = []
    position = 0
    for tag in _TAG.finditer(text):
        if tag.start() > position:
            spans.append((text[position : tag.start()], stack[-1]))
        if tag.group(1) == "/":
            if len(stack) > 1:
                stack.pop()
        else:
            style = stack[-1]
            for name in tag.group(1).split():
                style = replace(style, **STYLES[name])
            stack.append(style)
        position = tag.end()
    if position < len(text):
        spans.append((text[position:], stack[-1]))
    return spans


def width(text: str) -> int:
    return len(_TAG.sub("", text))


def wrap(text: str, columns: int, base: Style | None = None) -> list[list[Span]]:
    """Greedy word wrap that keeps the styles."""
    words: list[list[Span]] = [[]]
    for chunk, style in parse(text, base):
        for index, piece in enumerate(chunk.split(" ")):
            if index:
                words.append([])
            if piece:
                words[-1].append((piece, style))
    lines: list[list[Span]] = [[]]
    used = 0
    for word in words:
        size = sum(len(piece) for piece, _ in word)
        if used and used + 1 + size > columns:
            lines.append([])
            used = 0
        if used:
            lines[-1].append((" ", word[0][1] if word else Style()))
            used += 1
        lines[-1].extend(word)
        used += size
    return lines


class Cell:
    __slots__ = ("ch", "fg", "bg", "bold")

    def __init__(self) -> None:
        self.ch, self.fg, self.bg, self.bold = " ", TXT, None, False


class Screen:
    """A grid that grows downwards as it is written to."""

    def __init__(self, cols: int, rows: int = 0, bg: str = BG) -> None:
        self.cols, self.bg = cols, bg
        self.rows: list[list[Cell]] = []
        self.y = 0  # the next line for line() and text()
        self._grow(rows - 1)

    def _grow(self, y: int) -> None:
        while len(self.rows) <= y:
            self.rows.append([Cell() for _ in range(self.cols)])

    def put(self, x: int, y: int, text: str | list[Span], base: Style | None = None) -> int:
        """Write at a position. Returns the column after the last character."""
        self._grow(y)
        for chunk, style in parse(text, base) if isinstance(text, str) else text:
            for ch in chunk:
                if 0 <= x < self.cols:
                    cell = self.rows[y][x]
                    cell.ch, cell.fg, cell.bold = ch, style.fg, style.bold
                    if style.bg is not None:
                        cell.bg = style.bg
                x += 1
        return x

    def right(self, end: int, y: int, text: str, base: Style | None = None) -> int:
        """Write so the text ends just before column ``end``. Returns where it starts."""
        start = end - width(text)
        self.put(start, y, text, base)
        return start

    def line(self, text: str = "", x: int = 0, base: Style | None = None) -> int:
        self.put(x, self.y, text, base)
        self.y += 1
        return self.y - 1

    def text(self, text: str, x: int, columns: int, base: Style | None = None) -> None:
        """A wrapped paragraph starting at the current line."""
        for row in wrap(text, columns, base):
            self.put(x, self.y, row)
            self.y += 1

    def fill(self, x0: int, x1: int, y0: int, y1: int, bg: str) -> None:
        """Background for a block of cells, columns x0..x1-1 and rows y0..y1-1."""
        self._grow(y1 - 1)
        for y in range(y0, y1):
            for x in range(max(x0, 0), min(x1, self.cols)):
                self.rows[y][x].bg = bg

    def fade(self, y: int, x0: int, x1: int, colour: str, start: float, end: float = 0.0) -> None:
        """A background that fades along a row: the highlight of the tool call that runs."""
        self._grow(y)
        span = max(x1 - x0 - 1, 1)
        for x in range(max(x0, 0), min(x1, self.cols)):
            alpha = start + (end - start) * (x - x0) / span
            under = self.rows[y][x].bg or self.bg
            self.rows[y][x].bg = blend(under, colour, alpha)

    def box(
        self,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        *,
        fg: str = LINE2,
        fill: str | None = None,
        square: bool = False,
    ) -> None:
        """A frame with corners at (x0, y0) and (x1, y1), both included."""
        if fill is not None:
            self.fill(x0, x1 + 1, y0, y1 + 1, fill)
        style = Style(fg=fg)
        tl, tr, bl, br = "┌┐└┘" if square else "╭╮╰╯"
        self.put(x0, y0, [(tl + "─" * (x1 - x0 - 1) + tr, style)])
        self.put(x0, y1, [(bl + "─" * (x1 - x0 - 1) + br, style)])
        for y in range(y0 + 1, y1):
            self.put(x0, y, [("│", style)])
            self.put(x1, y, [("│", style)])

    def rule(self, y: int, x0: int = 0, x1: int | None = None, fg: str = LINE2) -> None:
        end = self.cols if x1 is None else x1
        self.put(x0, y, [("─" * (end - x0), Style(fg=fg))])

    def window(self, rows: int, *, follow: bool = False) -> Screen:
        """This screen as a terminal window of a fixed height.

        ``follow`` shows the end of the content, as a terminal does when output scrolls.
        """
        if len(self.rows) > rows and not follow:
            raise ValueError(f"{len(self.rows)} rows do not fit in {rows}")
        shown = Screen(self.cols, rows, self.bg)
        source = self.rows[-rows:] if follow else self.rows
        for y, row in enumerate(source):
            shown.rows[y] = row
        return shown

    def ansi(self) -> str:
        """The screen as text with 24-bit colour codes."""
        out: list[str] = []
        for row in self.rows:
            previous = None
            for cell in row:
                key = (cell.fg, cell.bg, cell.bold)
                if key != previous:
                    codes = ["0", "1"] if cell.bold else ["0"]
                    codes.append("38;2;{};{};{}".format(*rgb(cell.fg)))
                    if cell.bg is not None:
                        codes.append("48;2;{};{};{}".format(*rgb(cell.bg)))
                    out.append(f"\x1b[{';'.join(codes)}m")
                    previous = key
                out.append(cell.ch)
            out.append("\x1b[0m\n")
        return "".join(out)


# drawing ---------------------------------------------------------------------------------------

FONT_PX = 29  # Cascadia Mono at this size is 17 px wide: a 12 pt terminal on a 2x display
CW, CH, BASELINE = 17, 34, 27
PAD, TITLE_H, MARGIN, RADIUS = 18, 74, 56, 18
BACKDROP = "#191613"
CHROME = "#201d1b"

_MONO = [
    os.environ.get("GARY_MOCK_FONT", ""),
    *glob.glob("C:/Program Files/WindowsApps/Microsoft.WindowsTerminal_*/CascadiaMono.ttf"),
    "C:/Windows/Fonts/CascadiaMono.ttf",
    str(Path.home() / ".local/share/fonts/CascadiaMono.ttf"),
    "/usr/share/fonts/truetype/cascadia-code/CascadiaMono.ttf",
    "/Library/Fonts/CascadiaMono.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "C:/Windows/Fonts/consola.ttf",
]
_SANS = ["C:/Windows/Fonts/segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]


def _first(paths: list[str]) -> str:
    for path in paths:
        if path and Path(path).is_file():
            return path
    raise SystemExit("No font found. Set GARY_MOCK_FONT to a monospace .ttf file.")


@cache
def mono(bold: bool) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(_first(_MONO), FONT_PX)
    with contextlib.suppress(OSError):  # Cascadia is a variable font: weight 200 to 700
        font.set_variation_by_axes([700 if bold else 400])
    return font


@cache
def sans(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(_first(_SANS + _MONO), size)


def font_name() -> str:
    return " ".join(mono(False).getname())


_ARMS = {
    "─": "lr",
    "│": "ud",
    "┌": "rd",
    "┐": "ld",
    "└": "ru",
    "┘": "lu",
    "├": "udr",
    "┤": "udl",
    "┬": "lrd",
    "┴": "lru",
    "┼": "lrud",
    "╴": "l",
    "╶": "r",
    "╵": "u",
    "╷": "d",
}
_ROUND = {"╭": (1, 1, 180), "╮": (-1, 1, 270), "╯": (-1, -1, 0), "╰": (1, -1, 90)}
_LOWER = "▁▂▃▄▅▆▇█"  # 1/8 to 8/8 from the bottom
_LEFT = "▏▎▍▌▋▊▉"  # 1/8 to 7/8 from the left
_SHADE = {"░": 64, "▒": 128, "▓": 191}
SS = 4  # hand-drawn characters are drawn this much larger and scaled down, for smooth curves


@cache
def drawn(ch: str) -> Image.Image | None:
    """The mask of a character the terminal draws itself, or None if the font should."""
    w, h = CW * SS, CH * SS
    mask = Image.new("L", (w, h), 0)
    pen = ImageDraw.Draw(mask)
    cx, cy, t = w // 2, h // 2, 2 * SS  # centre, and line thickness
    a, b = cx - t // 2, cy - t // 2
    if ch in _ARMS:
        arms = _ARMS[ch]
        if "l" in arms:
            pen.rectangle((0, b, a + t - 1, b + t - 1), fill=255)
        if "r" in arms:
            pen.rectangle((a, b, w, b + t - 1), fill=255)
        if "u" in arms:
            pen.rectangle((a, 0, a + t - 1, b + t - 1), fill=255)
        if "d" in arms:
            pen.rectangle((a, b, a + t - 1, h), fill=255)
    elif ch in "╌┄":
        for x in range(0, w, w // 2):
            pen.rectangle((x + SS, b, x + w // 2 - 2 * SS, b + t - 1), fill=255)
    elif ch in _ROUND:
        dx, dy, angle = _ROUND[ch]
        r = cx  # the curve fills the half of the cell towards the corner
        ox, oy = cx + dx * r, cy + dy * r
        pen.arc((ox - r - t // 2, oy - r - t // 2, ox + r + t // 2 - 1, oy + r + t // 2 - 1),
                angle, angle + 90, fill=255, width=t)  # fmt: skip
        pen.rectangle((a, oy, a + t - 1, h) if dy > 0 else (a, 0, a + t - 1, oy), fill=255)
        pen.rectangle((ox, b, w, b + t - 1) if dx > 0 else (0, b, ox, b + t - 1), fill=255)
    elif ch in _LOWER:
        pen.rectangle((0, h - h * (_LOWER.index(ch) + 1) // 8, w, h), fill=255)
    elif ch in _LEFT:
        pen.rectangle((0, 0, w * (_LEFT.index(ch) + 1) // 8 - 1, h), fill=255)
    elif ch == "▀":
        pen.rectangle((0, 0, w, h // 2 - 1), fill=255)
    elif ch == "▐":
        pen.rectangle((w // 2, 0, w, h), fill=255)
    elif ch == "▔":
        pen.rectangle((0, 0, w, h // 8 - 1), fill=255)
    elif ch == "▕":
        pen.rectangle((w - w // 8, 0, w, h), fill=255)
    elif ch in _SHADE:
        pen.rectangle((0, 0, w, h), fill=_SHADE[ch])
    else:
        return None
    return mask.resize((CW, CH), Image.LANCZOS)


def draw_grid(screen: Screen) -> Image.Image:
    image = Image.new("RGB", (screen.cols * CW, len(screen.rows) * CH), screen.bg)
    pen = ImageDraw.Draw(image)
    for y, row in enumerate(screen.rows):
        for x, cell in enumerate(row):
            if cell.bg is not None:
                pen.rectangle((x * CW, y * CH, (x + 1) * CW - 1, (y + 1) * CH - 1), fill=cell.bg)
        for x, cell in enumerate(row):
            if cell.ch == " ":
                continue
            mask = drawn(cell.ch)
            if mask is not None:
                image.paste(cell.fg, (x * CW, y * CH), mask)
            else:
                pen.text((x * CW, y * CH + BASELINE), cell.ch, font=mono(cell.bold),
                         fill=cell.fg, anchor="ls")  # fmt: skip
    return image


def _rounded(size: tuple[int, int], radius: int, corners=(True, True, True, True)) -> Image.Image:
    big = Image.new("L", (size[0] * SS, size[1] * SS), 0)
    ImageDraw.Draw(big).rounded_rectangle(
        (0, 0, size[0] * SS - 1, size[1] * SS - 1), radius * SS, fill=255, corners=corners
    )
    return big.resize(size, Image.LANCZOS)


def window(screen: Screen, title: str = "gary") -> Image.Image:
    """The screen inside a terminal window: tab row, window buttons, rounded corners, shadow."""
    grid = draw_grid(screen)
    w, h = grid.width + 2 * PAD, TITLE_H + grid.height + 2 * PAD
    body = Image.new("RGB", (w, h), screen.bg)
    pen = ImageDraw.Draw(body)
    pen.rectangle((0, 0, w, TITLE_H - 1), fill=CHROME)

    # the active tab has the colour of the terminal, as in Windows Terminal
    tab_x, tab_w, tab_y = 16, 400, 12
    body.paste(screen.bg, (tab_x, tab_y), _rounded((tab_w, TITLE_H - tab_y), 14, (1, 1, 0, 0)))
    body.paste(O, (tab_x + 22, tab_y + 18), _rounded((26, 26), 7))
    pen.text((tab_x + 62, tab_y + 31), title, font=sans(25), fill="#ffffff", anchor="lm")

    def cross(x: int, y: int, r: int, colour: str) -> None:
        pen.line((x - r, y - r, x + r, y + r), fill=colour, width=2)
        pen.line((x - r, y + r, x + r, y - r), fill=colour, width=2)

    mid = tab_y + 31
    cross(tab_x + tab_w - 34, mid, 7, "#c9c4c0")
    plus = tab_x + tab_w + 34
    pen.line((plus - 9, mid, plus + 9, mid), fill="#c9c4c0", width=2)
    pen.line((plus, mid - 9, plus, mid + 9), fill="#c9c4c0", width=2)
    pen.line((plus + 48, mid - 4, plus + 56, mid + 4, plus + 64, mid - 4), fill="#c9c4c0", width=2)

    button = TITLE_H // 2
    cross(w - 46, button, 9, "#ffffff")
    pen.rectangle((w - 147, button - 9, w - 129, button + 9), outline="#ffffff", width=2)
    pen.line((w - 239, button, w - 221, button), fill="#ffffff", width=2)

    body.paste(grid, (PAD, TITLE_H + PAD))

    shape = _rounded((w, h), RADIUS)
    canvas = Image.new("RGB", (w + 2 * MARGIN, h + 2 * MARGIN), BACKDROP)
    shadow = Image.new("L", canvas.size, 0)
    shadow.paste(150, (MARGIN, MARGIN + 18), shape)
    canvas.paste("#000000", (0, 0), shadow.filter(ImageFilter.GaussianBlur(26)))
    edge = Image.new("L", canvas.size, 0)
    edge.paste(255, (MARGIN - 2, MARGIN - 2), _rounded((w + 4, h + 4), RADIUS + 2))
    canvas.paste("#3a3532", (0, 0), edge)
    canvas.paste(body, (MARGIN, MARGIN), shape)
    return canvas


def stack(images: list[Image.Image], captions: list[str]) -> Image.Image:
    """Several windows under each other, each with a caption: two moments of one screen."""
    gap = 56
    width_ = max(image.width for image in images)
    height = sum(image.height for image in images) + gap * len(images)
    sheet = Image.new("RGB", (width_, height), BACKDROP)
    pen = ImageDraw.Draw(sheet)
    y = 0
    for image, caption in zip(images, captions, strict=True):
        pen.text((MARGIN, y + gap - 4), caption, font=sans(30), fill=MUT, anchor="ls")
        sheet.paste(image.crop((0, 30, image.width, image.height)), (0, y + gap))
        y += gap + image.height - 30
    return sheet.crop((0, 0, width_, y + 30))


def contact_sheet(tiles: list[tuple[str, Image.Image]], per_row: int, tile_w: int) -> Image.Image:
    """Labelled pictures in a grid, scaled to the same width."""
    label_h, gap = 64, 8
    scaled = [
        (label, image.resize((tile_w, image.height * tile_w // image.width), Image.LANCZOS))
        for label, image in tiles
    ]
    rows = [scaled[i : i + per_row] for i in range(0, len(scaled), per_row)]
    heights = [max(image.height for _, image in row) + label_h for row in rows]
    sheet = Image.new("RGB", (per_row * tile_w + (per_row + 1) * gap, sum(heights) + gap), BACKDROP)
    pen = ImageDraw.Draw(sheet)
    y = gap
    for row, height in zip(rows, heights, strict=True):
        for index, (label, image) in enumerate(row):
            x = gap + index * (tile_w + gap)
            sheet.paste(image, (x, y + label_h - 20))
            pen.text((x + 36, y + label_h - 4), label, font=sans(34), fill=TXT, anchor="ls")
        y += height
    return sheet
