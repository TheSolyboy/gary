"""What a Gary theme may contain, and nothing else.

A theme is one JSON file, `gary-theme.json`: named colours, a few numbers and font choices from
a fixed list. It is data, never code or CSS: no selectors, no urls, no fonts to download. Every
value is checked against this file before any app uses it, and a key this file does not know
is an error, so a theme cannot carry anything the apps would run, load or fetch.

This file is the contract. It uses only the standard library and is copied byte for byte into
the website's repo (gary-site, `theme_schema.py`), which checks a theme with the same code
before it lists it in the marketplace. Change it here first, then copy it.

    theme, errors = validate(json.loads(text))

`theme` is the whole theme with every default filled in (None when there are errors).
"""

from __future__ import annotations

import math
import re
from typing import Any

SCHEMA = 1
FILE_NAME = "gary-theme.json"
MAX_BYTES = 16 * 1024

# Gary's own look (docs/design/STYLE.md). A theme only has to give bg, accent and text.
DEFAULT_COLORS = {
    "bg": "#0d0a08",  # the window ground
    "accent": "#f2902b",  # active state, glow, dots, the main button
    "accent2": "#ffb35c",  # light accent: numbers in focus, selected icons
    "text": "#efe9e3",
    "muted": "#9a9089",  # secondary text
    "dim": "#6d655f",  # labels, third level
    "ok": "#5bd68a",
    "wait": "#8f78f0",  # scheduled
    "err": "#ff7a66",
    "link": "#6cb1ff",
    "panel": "#281e18",  # the tint of the glass panels
    "glow": "#c9701f",  # the brightest colour of the dithered light behind the panels
}
REQUIRED_COLORS = ("bg", "accent", "text")

# Fonts are picked from what the apps already carry or the system has: nothing is downloaded.
FONTS = {
    "sans": ("jakarta", "system", "serif", "mono"),
    "mono": ("geist", "system"),
    "display": ("doto", "mono", "sans"),  # counts and stats
}
DEFAULT_FONTS = {"sans": "jakarta", "mono": "geist", "display": "doto"}

# (lowest, highest, default)
NUMBERS = {
    "glass": {"opacity": (0.0, 1.0, 0.55), "blur": (0, 40, 22)},
    "radius": {"control": (0, 16, 10), "card": (0, 24, 14)},
    "pixels": {"glow": (0.0, 1.0, 1.0)},  # how strong the dithered light is; 0 turns it off
}

# Text must stay readable, so a theme cannot hide a question or an approval.
CONTRAST = (
    ("text", "bg", 4.5),
    ("muted", "bg", 3.0),
    ("accent", "bg", 2.5),
    ("err", "bg", 3.0),
)

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_NAME = re.compile(r"^[^\W_](?:[\w .,'&+!-]{0,38}[\w.!])?$", re.UNICODE)
_VERSION = re.compile(r"^\d{1,4}\.\d{1,4}(?:\.\d{1,4})?$")
_TOP = {"gary_theme", "name", "author", "description", "version", "colors", "fonts", *NUMBERS}


def luminance(colour: str) -> float:
    """WCAG relative luminance of '#rrggbb'."""

    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two '#rrggbb' colours, 1 to 21."""
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def mix(a: str, b: str, share: float) -> str:
    """`share` of b into a, as '#rrggbb'."""
    parts = (
        round(int(a[i : i + 2], 16) * (1 - share) + int(b[i : i + 2], 16) * share)
        for i in (1, 3, 5)
    )
    return "#" + "".join(f"{p:02x}" for p in parts)


def _text(data: dict, key: str, most: int, errors: list[str], required: bool = False) -> str:
    value = data.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        errors.append(f"{key}: must be text")
        return ""
    value = " ".join(value.split())
    if len(value) > most:
        errors.append(f"{key}: at most {most} characters")
    elif required and not value:
        errors.append(f"{key}: is empty")
    elif any(ord(ch) < 32 or ch in "<>{}\\`" or 0x202A <= ord(ch) <= 0x202E for ch in value):
        errors.append(f"{key}: has characters that are not allowed")
    return value


def _table(data: dict, key: str, errors: list[str]) -> dict:
    value = data.get(key, {})
    if not isinstance(value, dict):
        errors.append(f"{key}: must be an object")
        return {}
    return value


def validate(data: Any) -> tuple[dict | None, list[str]]:
    """Check a parsed gary-theme.json. Returns (the full theme, []) or (None, the errors)."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return None, ["a theme is a JSON object"]
    for key in data:
        if key not in _TOP:
            errors.append(f"{key}: not a theme setting")
    if data.get("gary_theme") != SCHEMA or isinstance(data.get("gary_theme"), bool):
        errors.append(f"gary_theme: must be {SCHEMA}")

    name = _text(data, "name", 40, errors, required=True)
    if name and not _NAME.match(name):
        errors.append("name: letters, digits, spaces and . , ' & + ! - only, 2 to 40 characters")
    author = _text(data, "author", 40, errors, required=True)
    description = _text(data, "description", 140, errors)
    version = data.get("version", "1.0")
    if not isinstance(version, str) or not _VERSION.match(version):
        errors.append("version: like 1.0 or 1.2.3")
        version = "1.0"

    given = _table(data, "colors", errors)
    colors: dict[str, str] = {}
    for key, value in given.items():
        if key not in DEFAULT_COLORS:
            errors.append(f"colors.{key}: not a theme colour")
        elif not isinstance(value, str) or not _HEX.match(value):
            errors.append(f"colors.{key}: must look like #1a2b3c")
        else:
            colors[key] = value.lower()
    for key in REQUIRED_COLORS:
        if key not in given:
            errors.append(f"colors.{key}: is required")

    fonts = dict(DEFAULT_FONTS)
    for key, value in _table(data, "fonts", errors).items():
        if key not in FONTS:
            errors.append(f"fonts.{key}: not a font setting")
        elif value not in FONTS[key]:
            errors.append(f"fonts.{key}: one of {', '.join(FONTS[key])}")
        else:
            fonts[key] = value

    numbers: dict[str, dict[str, float]] = {}
    for group, fields in NUMBERS.items():
        numbers[group] = {key: default for key, (_, _, default) in fields.items()}
        for key, value in _table(data, group, errors).items():
            if key not in fields:
                errors.append(f"{group}.{key}: not a theme setting")
                continue
            low, high, _ = fields[key]
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
            if not ok or not math.isfinite(value) or not low <= value <= high:
                errors.append(f"{group}.{key}: a number from {low} to {high}")
            else:
                numbers[group][key] = round(float(value), 3)

    if errors:
        return None, errors

    # A colour the theme leaves out follows the ones it gave, so a light theme works with
    # three colours: greys are mixed from text and ground, the rest keep Gary's own.
    light = luminance(colors["bg"]) > 0.4
    derived = {
        "accent2": mix(colors["accent"], "#ffffff" if not light else "#000000", 0.25),
        "muted": mix(colors["text"], colors["bg"], 0.4),
        "dim": mix(colors["text"], colors["bg"], 0.58),
        "panel": mix(colors["bg"], colors["text"], 0.1),
        "glow": mix(colors["accent"], colors["bg"], 0.25),
    }
    if light:
        derived.update(ok="#1f8f4d", wait="#5b45c9", err="#c8321e", link="#1f6fd0")
    full = {
        key: colors.get(key) or derived.get(key) or DEFAULT_COLORS[key] for key in DEFAULT_COLORS
    }

    for front, back, least in CONTRAST:
        ratio = contrast(full[front], full[back])
        if ratio < least:
            errors.append(
                f"colors.{front}: too close to colors.{back} to read "
                f"(contrast {ratio:.1f}, needs {least})"
            )
    if errors:
        return None, errors

    return {
        "gary_theme": SCHEMA,
        "name": name,
        "author": author,
        "description": description,
        "version": version,
        "scheme": "light" if light else "dark",
        "colors": full,
        "fonts": fonts,
        **numbers,
    }, []


def default_theme() -> dict:
    """Gary's own theme, in the same shape validate() returns."""
    theme, errors = validate(
        {
            "gary_theme": SCHEMA,
            "name": "Gary",
            "author": "Gary",
            "description": "Warm glass over a dark ground, orange accent.",
            "colors": dict(DEFAULT_COLORS),
        }
    )
    assert theme is not None, errors
    return theme
