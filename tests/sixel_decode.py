"""A small sixel decoder for the tests: enough of DEC's format to check what the encoder wrote."""

from __future__ import annotations

import re

_INTRO = re.compile(r"\x1bP([\d;]*)q")


def decode(text: str) -> tuple[int, int, dict[tuple[int, int], tuple[int, int, int]]]:
    """One sixel image as (width, height, pixels). Pixels that were never drawn are not in the
    dict. Colours come back as 0-255, from sixel's whole percents."""
    found = _INTRO.search(text)
    assert found, "no sixel image"
    end = text.index("\x1b\\", found.end())
    body = text[found.end() : end]
    width = height = 0
    palette: dict[int, tuple[int, int, int]] = {}
    pixels: dict[tuple[int, int], tuple[int, int, int]] = {}
    colour = 0
    x = band = 0
    i = 0

    def number() -> int:
        nonlocal i
        start = i
        while i < len(body) and body[i].isdigit():
            i += 1
        return int(body[start:i] or 0)

    while i < len(body):
        ch = body[i]
        if ch == '"':
            i += 1
            values = [number()]
            while i < len(body) and body[i] == ";":
                i += 1
                values.append(number())
            if len(values) >= 4:
                width, height = values[2], values[3]
        elif ch == "#":
            i += 1
            index = number()
            if i < len(body) and body[i] == ";":
                i += 1
                parts = [number()]
                while i < len(body) and body[i] == ";":
                    i += 1
                    parts.append(number())
                kind, r, g, b = parts
                assert kind == 2, "only RGB colours"
                palette[index] = tuple(round(v * 255 / 100) for v in (r, g, b))  # type: ignore[assignment]
            colour = index
        elif ch == "!":
            i += 1
            count = number()
            _paint(pixels, palette[colour], x, band, body[i], count)
            x += count
            i += 1
        elif ch == "$":
            x = 0
            i += 1
        elif ch == "-":
            x = 0
            band += 1
            i += 1
        elif "?" <= ch <= "~":
            _paint(pixels, palette[colour], x, band, ch, 1)
            x += 1
            i += 1
        else:
            raise AssertionError(f"unexpected {ch!r} in sixel data")
    return width, height, pixels


def _paint(pixels: dict, colour: tuple[int, int, int], x: int, band: int, ch: str, count: int):
    bits = ord(ch) - 63
    for row in range(6):
        if bits & (1 << row):
            for dx in range(count):
                pixels[(x + dx, band * 6 + row)] = colour
