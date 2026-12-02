"""Gary's X profile picture and header, drawn as pixel art in Quiff's own palette.

    uv run python scripts/x_art.py      # writes docs/readme/x-avatar.png and x-header.png

The avatar is Quiff's idle pose on black. The header is Quiff with long curling tentacles
reaching out across the banner, each cradling something it is busy with: a phone, a coffee, a
terminal and a laptop. One grid cell is one Quiff pixel, so arms and props match Quiff.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SPEC = json.loads((ROOT / "docs/design/mascot/quiff.json").read_text(encoding="utf-8"))
OUT = ROOT / "docs/readme"

BLACK = (0, 0, 0)
COLOURS = {
    "O": (0xE8, 0x74, 0x3B),  # body
    "D": (0xB8, 0x55, 0x26),  # body shade: the arms' underside
    "L": (0xF5, 0xA6, 0x6B),  # light orange: glow dot, screens
    "K": (0x11, 0x11, 0x11),  # eyes, screens
    "G": (0x8C, 0x86, 0x80),  # grey: devices
    "g": (0x5A, 0x56, 0x52),  # dark grey: device edges
    "W": (0xEF, 0xE9, 0xE3),  # white: mug, text
    "S": (0x9A, 0x90, 0x89),  # steam
    "T": (0x5B, 0xD6, 0x8A),  # green: prompt
    "Y": (0xFF, 0xD9, 0x8A),  # bulb light
}


class Grid:
    def __init__(self, width: int, height: int) -> None:
        self.w, self.h = width, height
        self.cells: dict[tuple[int, int], str] = {}

    def put(self, x: int, y: int, c: str) -> None:
        if 0 <= x < self.w and 0 <= y < self.h and c != ".":
            self.cells[(x, y)] = c

    def art(self, rows: list[str], x0: int, y0: int, scale: int = 2) -> None:
        """Pixel art at ``scale`` grid cells a pixel (2: Quiff's own pixel size)."""
        for dy, row in enumerate(rows):
            for dx, c in enumerate(row):
                for sy in range(scale):
                    for sx in range(scale):
                        self.put(x0 + dx * scale + sx, y0 + dy * scale + sy, c)

    def arm(self, p0, p1, p2, p3, base: float = 2.2, tip: float = 1.0) -> None:
        """A tentacle along a cubic Bezier, thick at the body and thin at the tip, with the
        underside in shade. Discs on the grid make a stepped, pixel-art curve."""
        body: set[tuple[int, int]] = set()
        steps = 240
        for i in range(steps + 1):
            t = i / steps
            x = (
                (1 - t) ** 3 * p0[0]
                + 3 * (1 - t) ** 2 * t * p1[0]
                + 3 * (1 - t) * t**2 * p2[0]
                + t**3 * p3[0]
            )
            y = (
                (1 - t) ** 3 * p0[1]
                + 3 * (1 - t) ** 2 * t * p1[1]
                + 3 * (1 - t) * t**2 * p2[1]
                + t**3 * p3[1]
            )
            r = base + (tip - base) * t
            for cy in range(math.floor(y - r) - 1, math.ceil(y + r) + 2):
                for cx in range(math.floor(x - r) - 1, math.ceil(x + r) + 2):
                    if (cx + 0.5 - x) ** 2 + (cy + 0.5 - y) ** 2 <= r * r:
                        body.add((cx, cy))
        for x, y in body:
            under = (x, y + 1) not in body
            self.put(x, y, "D" if under else "O")

    def cradle(self, x0: int, x1: int, y: int, finger: int) -> None:
        """The tip curled under what it holds, like a palm: a row under its bottom edge from x0
        to x1, and a finger at ``finger`` coming up in front of the corner."""
        for x in range(min(x0, x1), max(x0, x1) + 1):
            self.put(x, y, "O")
            self.put(x, y + 1, "D")
        self.put(finger, y - 1, "O")
        self.put(finger, y - 2, "O")

    def image(self, scale: int, background: tuple[int, int, int] = BLACK) -> Image.Image:
        image = Image.new("RGB", (self.w * scale, self.h * scale), background)
        pixels = image.load()
        for (x, y), c in self.cells.items():
            colour = COLOURS[c]
            for py in range(y * scale, (y + 1) * scale):
                for px in range(x * scale, (x + 1) * scale):
                    pixels[px, py] = colour
        return image


# props, in Quiff pixels ----------------------------------------------------------------------

PHONE = [
    ".gggggg.",
    "gggKKggg",
    "gKKKKKKg",
    "gLLLLLLg",
    "gLLLLLLg",
    "gKKKKKKg",
    "gWWWWKKg",
    "gKKKKKKg",
    "gWWWKKKg",
    "gKKKKKKg",
    "gKKKKKKg",
    "ggGGGGgg",
    ".gggggg.",
]
MUG = [
    "..S...S..",
    ".S...S...",
    ".S...S...",
    "..S...S..",
    "WWWWWWW..",
    "WLLLLLWWW",
    "WLLLLLW.W",
    "WLLLLLW.W",
    "WLLLLLWWW",
    ".WWWWW...",
]
LAPTOP = [
    "gggggggggggggg",
    "gKKKKKKKKKKKKg",
    "gKWWWWKKKKKKKg",
    "gKKKKKKKKKKKKg",
    "gKLLLLLLLKKKKg",
    "gKKKKKKKKKKKKg",
    "gKWWWKKKKKKKKg",
    "gKKKKKKKKKKKKg",
    "gggggggggggggg",
    "GGGGGGGGGGGGGGGG",
    ".GGGGGGGGGGGGGG.",
]
TERMINAL = [
    "gggggggggggg",
    "gLgLgLgggggg",
    "gKKKKKKKKKKg",
    "gKTKKKKKKKKg",
    "gKKTKWWWWKKg",
    "gKTKKKKKKKKg",
    "gKKKKKKKKKKg",
    "gKTTTKWKKKKg",
    "gKKKKKKKKKKg",
    "gggggggggggg",
]


def body_without_arms() -> list[str]:
    """Quiff's idle frame, head and mantle only: no front arm, tail or legs. Every tentacle
    comes out from under the body instead."""
    rows = [list(row) for row in SPEC["idle"][0][:10]]
    for y in range(len(rows)):
        for x in range(len(rows[y])):
            # the front arm (left, from row 5) and the tail (right) go; the swept-back mantle
            # in the top rows starts at column 2 and stays
            if (x < 4 and y >= 5) or x > 13:
                rows[y][x] = "."
    return ["".join(row) for row in rows]


def header() -> Image.Image:
    g = Grid(94, 32)  # 16 px a Quiff pixel: 1504 x 512, cropped to 1500 x 500
    bx, by = 39, 6  # the body's top left: its underside is row by+9, columns bx+4 .. bx+13
    under = by + 9
    arm = {"base": 1.9, "tip": 1.0}
    # each arm leaves the underside, dips, and curls up to what it holds; arms first, so they
    # pass behind the props, then the props, then the curled tips in front
    g.arm((bx + 5, under), (bx + 3, 28), (25, 30), (21, 22), **arm)  # phone, far left
    g.arm((bx + 7, under), (bx + 5, 22), (36, 22), (33, 15), **arm)  # mug, up left
    g.arm((bx + 10, under), (bx + 13, 23), (66, 22), (66, 14), **arm)  # terminal, up right
    g.arm((bx + 12, under), (bx + 14, 29), (66, 30), (70, 27), **arm)  # laptop, far right
    g.arm((bx + 9, under), (bx + 8, 22), (bx + 12, 24), (bx + 10, 26), base=1.5, tip=0.8)  # a curl
    g.art(PHONE, 13, 8, scale=1)
    g.art(MUG, 26, 4, scale=1)
    g.art(TERMINAL, 59, 3, scale=1)
    g.art(LAPTOP, 68, 15, scale=1)
    g.cradle(15, 21, 21, finger=15)  # phone: bottom row is y 20
    g.cradle(27, 33, 14, finger=27)  # mug: bottom row is y 13
    g.cradle(60, 66, 13, finger=60)  # terminal: bottom row is y 12
    g.cradle(69, 80, 26, finger=69)  # laptop: bottom row is y 25
    g.art(body_without_arms(), bx, by, scale=1)
    return g.image(16).crop((2, 6, 1502, 506))


def avatar() -> Image.Image:
    rows = SPEC["idle"][0]
    g = Grid(20, 20)
    g.art(rows, 2, 3, scale=1)
    return g.image(20)  # 400 x 400


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    avatar().save(OUT / "x-avatar.png")
    header().save(OUT / "x-header.png")
    print("wrote", OUT / "x-avatar.png", OUT / "x-header.png")


if __name__ == "__main__":
    main()
