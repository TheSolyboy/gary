"""What a Gary theme may contain, and nothing else.

A theme (schema 2) is a small package: `gary-theme.json`, and optionally one stylesheet and some
pictures next to it. The JSON holds named colours, a few numbers and choices from fixed lists,
and the names of the other files. A key this file does not know is an error, so a theme cannot
carry anything the apps would run. A round-one theme (`"gary_theme": 1`, JSON only) is still
valid and is handed on in the round-one shape.

The stylesheet is free CSS for the desktop app and the web UI, and CSS cannot run code. What it
could do is ask for a url that encodes what is on screen, so `check_css` refuses everything that
loads from anywhere (`@import`, a `url()` that is not one of the theme's own listed pictures or
a small `data:` image, `image-set()` and the older script hooks). That is the second line of
defence: the first is the Content-Security-Policy of both apps, which lets a stylesheet load
nothing but the app's own data. The pictures are PNG, JPEG or WebP by their first bytes (no SVG).

This file is the contract. It uses only the standard library and is copied byte for byte into
the website's repo (gary-site, `theme_schema.py`), which checks a theme with the same code
before it lists it in the marketplace. Change it here first, then copy it.

    theme, errors = validate(json.loads(text))                # the JSON alone
    theme, errors = validate_package(json.loads(text), files)  # with the files, by name

`theme` is the whole theme with every default filled in (None when there are errors).

**Names that pass for Gary.** A theme is a stranger's work and Gary's own bars (the preview bar,
the way back) print its name, so `name` and `author` may not pass themselves off as Gary or as
the built-in look. `validate` refuses a name or an author that, once *folded*, either

- contains `gary` (so "Gary", "Gary's own look", "GARY", "Gäry", "G a r y", "G.A.R.Y", "Ga-ry",
  "Gаry" with a Cyrillic а, "Gαry" with a Greek alpha, "Ｇａｒｙ", "𝐆𝐚𝐫𝐲", "Ga\u200bry" with a
  zero-width character in it, "G4ry", "G@ry", "Mega Ryan" and "Margaryta" are all refused), or
- is made only of words that name the built-in look: `default`, `built-in`, `original`,
  `official`, `standard`, `system`, `stock`, `factory` and `own` (with the fillers `look`,
  `theme`, `the`, `a`, `of`, `in` beside them, but never the fillers alone): "Default", "Own
  look", "The Original", "Official Theme", "Built-in", "System" and "D e f a u l t" are refused;
  "Default Dark", "Original Sin", "Look" and "Theme" are not, for each has a word of its own.

Folding is `_fold`: compatibility forms are decomposed (fullwidth and mathematical letters,
ligatures, superscripts), accents and every other combining mark go, as do spaces, control and
format characters (zero-width ones, bidirectional marks, soft hyphens) and punctuation; case is
folded; the look-alike letters of other alphabets become the Latin letter they imitate (every
Latin letter that is another letter with a stroke, a hook or a small capital, by its Unicode
name, and a table for Cyrillic, Greek, Armenian and Cherokee); and a digit or sign that stands
in for a letter is read as the letter (4 and @ for a, 3 e, 0 o, 5 and $ for s, 7 t, 8 b, 9 and 6
g, 1 as l or as i). A look-alike this table does not know is not caught here: that is why the
apps never let a theme's name stand where Gary's own would (docs/themes.md, "Names"). Typo-squats
that are not the word ("Garry", "Gaary") are allowed for the same reason. Only `name` and
`author` are looked at, and Gary's own theme (`default_theme`) is the one theme exempt.
"""

from __future__ import annotations

import base64
import binascii
import math
import re
import struct
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

SCHEMA = 2  # the newest schema this file knows
SCHEMAS = (1, 2)  # a theme may say either; schema 1 is JSON only
FILE_NAME = "gary-theme.json"
MAX_BYTES = 16 * 1024

# the package: one stylesheet and pictures, by name, in the folder of gary-theme.json
CSS_MAX_BYTES = 256 * 1024
ASSET_MAX_COUNT = 20
ASSET_MAX_BYTES = 2 * 1024 * 1024
ASSETS_MAX_TOTAL = 8 * 1024 * 1024
IMAGE_MAX_SIDE = 8192  # pixels; a small file can still decode to a huge picture
IMAGE_MAX_PIXELS = 36_000_000
# every picture of a package together, decoded (the stylesheet's own data: pictures too): what
# wearing a theme can cost the owner's machine, whatever the files weigh
PACKAGE_MAX_PIXELS = 36_000_000
DATA_URL_MAX_BYTES = 8 * 1024  # a `data:` picture inside the stylesheet, decoded
IMAGE_TYPES = {"png": ("png",), "jpeg": ("jpg", "jpeg"), "webp": ("webp",)}  # kind -> extensions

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

# What schema 2 adds (a schema 1 theme may not carry any of it). Each choice is
# (the options, the default); the defaults leave Gary's own look exactly as it is.
BACKGROUND_NUMBERS = {"dim": (0.0, 0.9, 0.0), "blur": (0, 40, 0)}
CHOICES = {
    "background": {"fit": (("cover", "contain", "tile"), "cover")},
    "layout": {
        "messages": (("plain", "bubbles"), "bubbles"),  # Gary's own: your messages in bubbles
        "density": (("compact", "normal", "roomy"), "normal"),
    },
    "buttons": {
        "style": (("glass", "solid", "outline"), "glass"),
        "shape": (("round", "pill", "square"), "round"),
    },
}
NEW_KEYS = ("background", "layout", "buttons", "css", "assets")

# Text must stay readable, so a theme cannot hide a question or an approval.
CONTRAST = (
    ("text", "bg", 4.5),
    ("muted", "bg", 3.0),
    ("accent", "bg", 2.5),
    ("err", "bg", 3.0),
)
# ... and not only on the window's ground: every card and glass panel is `panel` laid over `bg`
# at some strength, so each of these must read on `bg`, on `panel` and on every mix of the two
# (checked at every twentieth). A text colour between the two could otherwise vanish on a card.
CARD_CONTRAST = (
    ("text", 4.5),
    ("muted", 3.0),
    ("accent", 2.5),
    ("accent2", 3.0),
    ("err", 3.0),
)
CARD_STEPS = 20

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_NAME_SIGNS = " .,'&+!-_"
_VERSION = re.compile(r"^\d{1,4}\.\d{1,4}(?:\.\d{1,4})?$")
_TOP = {
    "gary_theme", "name", "author", "description", "version", "colors", "fonts", *NUMBERS, *NEW_KEYS
}  # fmt: skip
# a file in the package: lower case, no folders, nothing hidden
_FILE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")


# Names that pass for Gary ----------------------------------------------------------------------

# Letters of other alphabets that look like a Latin letter, by the exact character (Latin letters
# with a stroke, a hook or a small capital are read from their Unicode names in `_latin_of`), and
# the digits and signs that stand in for a letter.
_LOOKALIKES = {
    # Cyrillic
    **dict(zip("АВЕКМНОРСТУХ", "ABEKMHOPCTYX", strict=True)),
    **dict(zip("аеорсух", "aeopcyx", strict=True)),
    **dict(zip("ЅІЈԜԚѕіјԝԛԁһ", "SIJWQsijwqdh", strict=True)),
    **dict(zip("вкмнтгүҮ", "bkmhtryY", strict=True)),
    # Greek
    **dict(zip("ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ", "ABEZHIKMNOPTYX", strict=True)),
    **dict(zip("αγεικνορτυχ", "ayeikvoptux", strict=True)),
    # Armenian
    **dict(zip("ցօսհոզ", "gosnnq", strict=True)),
    # Cherokee
    **dict(zip("ᎪᏒᏀᎩ", "ARGY", strict=True)),
    # Latin letters whose Unicode name does not say which letter they are
    **dict(zip("ıɑɡɩ", "iagi", strict=True)),
    # a sign or digit that stands in for a letter
    **dict(zip("®¥@$|!03456789", "ryaslioeasgtbg", strict=True)),
}
# Every other character that Unicode's own confusables data (UTS #39, confusables.txt of Unicode
# 15.0) says looks like g, a, r or y, as code:letter, where NFKD leaves it as it is and the rest of
# the fold does not already read it as that letter; and its other case. Whole names in another
# alphabet cannot be judged by the mixing rule below, so these four letters, the ones that spell
# Gary, are read from Unicode's list rather than ours (scripts/gen_theme_name_tables.py
# --confusables <file> checks this list against the file).
_CONFUSABLE_GARY = (
    "018D:g 0194:y 0263:y 050C:g 050D:g 10E7:y 13A1:r 13B1:r 13BD:y 13F3:g 13FB:g 1587:r 15C5:a "
    "1CA7:y 1D26:r 1D8C:y 237A:a 2C84:r 2C85:r 2CA8:y 2CA9:y A4D6:g A4E3:r A4EC:y A4EE:a AB47:r "
    "AB48:r AB71:r AB81:r AB8D:y 102A0:a 102B2:y 104B4:r 104DC:r 118A4:y 118BC:y 118C4:y "
    "118DC:y 16F35:r 16F40:a 16F43:y 1D216:r"
)
_LOOKALIKES.update(
    (chr(int(code, 16)), letter)
    for code, letter in (pair.split(":") for pair in _CONFUSABLE_GARY.split())
)
_INVISIBLE = "\u3164\uffa0\u115f\u1160\u2800"  # letters and signs that draw nothing
_LATIN_NAME = re.compile(
    r"LATIN (?:(?:CAPITAL|SMALL) LETTER|LETTER SMALL CAPITAL) (?:SCRIPT )?([A-Z])(?: WITH .*)?"
)
# The words that name the built-in look. A name or an author made only of these and the fillers,
# with at least one of the first, is Gary's own look by another name.
_OWN_WORDS = ("default", "builtin", "built", "original", "official", "standard", "system", "stock")
_OWN_WORDS += ("factory", "own")
_FILLER_WORDS = ("look", "theme", "the", "a", "of", "in")
_ONLY_OWN_WORDS = re.compile(f"(?:{'|'.join(_OWN_WORDS + _FILLER_WORDS)})+")


def _latin_of(ch: str) -> str:
    """The plain Latin letter a letter with a stroke, a hook or a small capital is, else ''."""
    try:
        found = _LATIN_NAME.fullmatch(unicodedata.name(ch))
    except ValueError:
        return ""
    return found.group(1).lower() if found else ""


# The scripts of Chinese, Japanese and Korean writing count as one, and may stand with Latin
# (Unicode's "highly restrictive" profile, UTS #39): no other mix of alphabets is a name.
_CJK = ("CJK", "HIRAGANA", "KATAKANA", "HANGUL", "BOPOMOFO", "IDEOGRAPHIC")


def _script(ch: str) -> str:
    """The alphabet a letter is from, by the first word of its Unicode name (LATIN, CYRILLIC,
    LISU, ...; CJK for the scripts of Chinese, Japanese and Korean), or '' for what is not a
    letter, or a modifier letter."""
    category = unicodedata.category(ch)
    if category[0] != "L" or category == "Lm":
        return ""
    word = unicodedata.name(ch, "").split(" ", 1)[0]
    return "CJK" if word in _CJK else word


def _scripts(text: str) -> list[str]:
    """The alphabets of a text's letters, in the order they first come (once decomposed, so a
    fullwidth or mathematical Latin letter is Latin)."""
    out: list[str] = []
    for ch in unicodedata.normalize("NFKD", text):
        script = _script(ch)
        if script and script not in out:
            out.append(script)
    return out


def _mixed(text: str) -> str:
    """Why a text mixes alphabets as a look-alike does ('' when it does not): its letters must
    all be of one alphabet, or Latin with Chinese, Japanese or Korean."""
    scripts = _scripts(text)
    if len(scripts) <= 1 or set(scripts) == {"LATIN", "CJK"}:
        return ""
    shown = " and ".join(name.title() for name in scripts[:2])
    return (
        f"it mixes the letters of {shown} (a look-alike hides that way); write it in one alphabet"
    )


def _fold(text: str, one: str = "l") -> str:
    """The skeleton of a name: what is left once case, accents, spacing, punctuation, invisible
    characters and the look-alikes of other alphabets are folded away (see the module docstring).
    `one` is the letter a "1" stands for."""
    out: list[str] = []
    for ch in unicodedata.normalize("NFKD", text):
        if ch == "1":
            out.append(one)
        elif ch in _INVISIBLE or unicodedata.category(ch)[0] in "MCZ":
            continue  # marks, controls, format (zero-width) and spaces
        elif unicodedata.category(ch) in ("Lm", "Sk") and ch not in _LOOKALIKES:
            continue  # modifier letters and signs left over once decomposed (the ring of ẚ)
        elif ch in _LOOKALIKES:
            out.append(_LOOKALIKES[ch])
        else:
            for part in ch.casefold():
                letter = _LOOKALIKES.get(part) or _latin_of(ch) or _latin_of(part)
                out.append(letter or (part if part.isalnum() else ""))
    return "".join(out).lower()


def passes_for_gary(text: str) -> str:
    """Why `text` (a theme's name or author) passes itself off as Gary or as the built-in look,
    or '' when it does not."""
    for one in ("l", "i"):
        folded = _fold(text, one)
        if "gary" in folded:
            return 'it contains "Gary" (in any case, spacing, accents or look-alike letters)'
        if _ONLY_OWN_WORDS.fullmatch(folded) and any(word in folded for word in _OWN_WORDS):
            return "it only names the built-in look (default, built-in, original, official, ...)"
    return _mixed(text)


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


def _name_ok(name: str) -> bool:
    """A theme's name: 2 to 40 characters, letters and digits (with the marks of the alphabets
    that write vowels and tones as marks: Devanagari, Thai, ...), spaces and . , ' & + ! - _ ;
    it starts with a letter or digit and ends with one, a mark, . or !."""

    def word(ch: str) -> bool:
        return ch.isalnum() or ch == "_" or unicodedata.category(ch)[0] == "M"

    if not 2 <= len(name) <= 40 or not (name[0].isalnum()):
        return False
    if not (word(name[-1]) or name[-1] in ".!"):
        return False
    return all(word(ch) or ch in _NAME_SIGNS for ch in name)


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


def _file_name(value: Any, key: str, errors: list[str]) -> str:
    if not isinstance(value, str) or not _FILE.fullmatch(value) or ".." in value:
        errors.append(f"{key}: a file name of a-z, 0-9, . _ - (at most 64, no folders)")
        return ""
    if value == FILE_NAME:
        errors.append(f"{key}: {FILE_NAME} is the theme itself")
        return ""
    return value


def _kind_of_name(name: str) -> str | None:
    ext = name.rpartition(".")[2]
    return next((kind for kind, exts in IMAGE_TYPES.items() if ext in exts), None)


def _package_part(data: dict, given_schema: int, errors: list[str]) -> dict[str, Any]:
    """What schema 2 adds to a theme, checked and with its defaults filled in."""
    css = data.get("css")
    if css is None or css == "":
        css = ""
    else:
        css = _file_name(css, "css", errors)
        if css and not css.endswith(".css"):
            errors.append("css: the file name ends in .css")

    names = data.get("assets", [])
    assets: list[str] = []
    if not isinstance(names, list):
        errors.append("assets: must be a list of file names")
    else:
        if len(names) > ASSET_MAX_COUNT:
            errors.append(f"assets: at most {ASSET_MAX_COUNT} files")
        for n, name in enumerate(names[:ASSET_MAX_COUNT]):
            name = _file_name(name, f"assets[{n}]", errors)
            if not name:
                continue
            if _kind_of_name(name) is None:
                errors.append(f"assets[{n}]: a picture is .png, .jpg, .jpeg or .webp")
            elif name in assets:
                errors.append(f"assets[{n}]: {name} is listed twice")
            elif name == css:
                errors.append(f"assets[{n}]: {name} is the stylesheet")
            else:
                assets.append(name)

    out: dict[str, Any] = {}
    for group, choices in CHOICES.items():
        table = _table(data, group, errors)
        numbers = BACKGROUND_NUMBERS if group == "background" else {}
        shown: dict[str, Any] = {key: default for key, (_, default) in choices.items()}
        if group == "background":
            shown = {"image": "", **shown, **{key: d for key, (_, _, d) in numbers.items()}}
        for key, value in table.items():
            if key in choices:
                options = choices[key][0]
                if value not in options or not isinstance(value, str):
                    errors.append(f"{group}.{key}: one of {', '.join(options)}")
                else:
                    shown[key] = value
            elif key in numbers:
                low, high, _ = numbers[key]
                ok = isinstance(value, (int, float)) and not isinstance(value, bool)
                if not ok or not math.isfinite(value) or not low <= value <= high:
                    errors.append(f"{group}.{key}: a number from {low} to {high}")
                else:
                    shown[key] = round(float(value), 3)
            elif group == "background" and key == "image":
                if value is None or value == "":
                    shown["image"] = ""
                elif not isinstance(value, str) or value not in assets:
                    errors.append("background.image: must be one of the files in assets")
                else:
                    shown["image"] = value
            else:
                errors.append(f"{group}.{key}: not a theme setting")
        out[group] = shown
    return {**out, "css": css, "assets": assets}


def validate(data: Any) -> tuple[dict | None, list[str]]:
    """Check a parsed gary-theme.json. Returns (the full theme, []) or (None, the errors)."""
    return _validate(data, builtin=False)


def _validate(data: Any, builtin: bool) -> tuple[dict | None, list[str]]:
    """`validate`; `builtin` is only for Gary's own theme, the one that may be named Gary."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return None, ["a theme is a JSON object"]
    given_schema = data.get("gary_theme")
    if isinstance(given_schema, bool) or given_schema not in SCHEMAS:
        errors.append(f"gary_theme: must be {' or '.join(map(str, SCHEMAS))}")
        given_schema = SCHEMA
    given_schema = int(given_schema)
    for key in data:
        if key not in _TOP:
            errors.append(f"{key}: not a theme setting")
        elif key in NEW_KEYS and given_schema < 2:
            errors.append(f"{key}: needs gary_theme 2")

    name = _text(data, "name", 40, errors, required=True)
    if name and not _name_ok(name):
        errors.append("name: letters, digits, spaces and . , ' & + ! - only, 2 to 40 characters")
    author = _text(data, "author", 40, errors, required=True)
    if not builtin:
        for key, value in (("name", name), ("author", author)):
            if value and (why := passes_for_gary(value)):
                errors.append(f"{key}: a theme may not pass for Gary or his own look: {why}")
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

    extra = _package_part(data, given_schema, errors) if given_schema >= 2 else {}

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
    # the scheme follows the ground; text must go the other way, or the apps' own light and
    # dark text (worked out from the scheme) would not read on it
    text_lighter = luminance(full["text"]) > luminance(full["bg"])
    if text_lighter == light:
        side, ground = ("darker", "light") if light else ("lighter", "dark")
        errors.append(f"colors.text: must be {side} than colors.bg on a {ground} ground")
    for front, least in CARD_CONTRAST:
        worst = min(
            (contrast(full[front], mix(full["bg"], full["panel"], step / CARD_STEPS)), step)
            for step in range(CARD_STEPS + 1)
        )
        if worst[0] < least:
            errors.append(
                f"colors.{front}: too close to a card's ground (colors.panel at "
                f"{worst[1] * 100 // CARD_STEPS}% over colors.bg) to read "
                f"(contrast {worst[0]:.1f}, needs {least})"
            )
    if errors:
        return None, errors

    # A schema 1 theme goes on in the round-one shape (the apps built for it check that shape),
    # a schema 2 theme in full, with the new parts' defaults filled in.
    return {
        "gary_theme": given_schema,
        "name": name,
        "author": author,
        "description": description,
        "version": version,
        "scheme": "light" if light else "dark",
        "colors": full,
        "fonts": fonts,
        **numbers,
        **extra,
    }, []


def default_theme() -> dict:
    """Gary's own theme, in the same shape validate() returns."""
    theme, errors = _validate(
        {
            "gary_theme": 1,
            "name": "Gary",
            "author": "Gary",
            "description": "Warm glass over a dark ground, orange accent.",
            "colors": dict(DEFAULT_COLORS),
        },
        builtin=True,
    )
    assert theme is not None, errors
    return theme


# the package's files --------------------------------------------------------------------------


def sniff_image(raw: bytes) -> str | None:
    """`png`, `jpeg` or `webp` by the first bytes, or None. The name of a file says nothing."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return None


def image_facts(raw: bytes, kind: str) -> tuple[int, int, bool] | None:
    """(width, height, animated), read from the file's own headers and chunks, or None when they
    do not make sense. A PNG is animated by an `acTL`, `fcTL` or `fdAT` chunk anywhere in it, a
    WebP by the VP8X animation flag or an `ANIM` or `ANMF` chunk; a JPEG has no frames. Every
    chunk is walked, so a file whose chunks do not add up cannot be read."""
    try:
        if kind == "png":
            return _png_facts(raw)
        if kind == "jpeg":
            size = _jpeg_size(raw)
            return (*size, False) if size else None
        return _webp_facts(raw)
    except (struct.error, IndexError):
        return None


def image_size(raw: bytes, kind: str) -> tuple[int, int] | None:
    """(width, height) of a still picture, or None when it cannot be read or is animated."""
    facts = image_facts(raw, kind)
    return None if facts is None or facts[2] else (facts[0], facts[1])


_PNG_FRAMES = {b"acTL", b"fcTL", b"fdAT"}
_WEBP_FRAMES = {b"ANIM", b"ANMF"}


def _png_facts(raw: bytes) -> tuple[int, int, bool] | None:
    if raw[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", raw[16:24])
    animated = False
    i = 8
    while i + 8 <= len(raw):
        (length,) = struct.unpack(">I", raw[i : i + 4])
        kind = raw[i + 4 : i + 8]
        end = i + 12 + length
        if end > len(raw):
            return None
        animated = animated or kind in _PNG_FRAMES
        i = end
        if kind == b"IEND":
            break
    return width, height, animated


def _jpeg_size(raw: bytes) -> tuple[int, int] | None:
    i, n = 2, len(raw)
    while i + 4 <= n:
        if raw[i] != 0xFF:
            return None
        while i < n and raw[i] == 0xFF:  # fill bytes before a marker
            i += 1
        marker = raw[i]
        i += 1
        if marker == 0xD9 or marker == 0xDA:  # the picture ends, or its data starts, unsized
            return None
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:  # markers without a length
            continue
        (length,) = struct.unpack(">H", raw[i : i + 2])
        if marker in range(0xC0, 0xD0) and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", raw[i + 3 : i + 7])
            return width, height
        i += length
    return None


def _webp_facts(raw: bytes) -> tuple[int, int, bool] | None:
    chunk = raw[12:16]
    animated = False
    if chunk == b"VP8 ":
        if raw[23:26] != b"\x9d\x01\x2a":
            return None
        width, height = struct.unpack("<HH", raw[26:30])
        width, height = width & 0x3FFF, height & 0x3FFF
    elif chunk == b"VP8L":
        if raw[20] != 0x2F:
            return None
        bits = int.from_bytes(raw[21:25], "little")
        width, height = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    elif chunk == b"VP8X":
        if len(raw) < 30:
            return None
        animated = bool(raw[20] & 0x02)
        width = int.from_bytes(raw[24:27], "little") + 1
        height = int.from_bytes(raw[27:30], "little") + 1
    else:
        return None
    # the chunks the RIFF header says it holds (a decoder reads no further)
    end = min(len(raw), 8 + int.from_bytes(raw[4:8], "little"))
    i = 12
    while i + 8 <= end:
        kind = raw[i : i + 4]
        (size,) = struct.unpack("<I", raw[i + 4 : i + 8])
        if i + 8 + size > end:
            return None
        animated = animated or kind in _WEBP_FRAMES
        i += 8 + size + (size & 1)
    return width, height, animated


def check_image(name: str, raw: bytes) -> list[str]:
    """Why ``raw`` is not an acceptable picture called ``name`` (empty when it is fine)."""
    if len(raw) > ASSET_MAX_BYTES:
        return [f"{name}: larger than {ASSET_MAX_BYTES // (1024 * 1024)} MB"]
    kind = sniff_image(raw)
    if kind is None:
        return [f"{name}: not a PNG, JPEG or WebP picture (SVG and the rest are not allowed)"]
    if kind != _kind_of_name(name):
        return [f"{name}: the file is a {kind.upper()} picture, which its name does not say"]
    facts = image_facts(raw, kind)
    if facts is None:
        return [f"{name}: the picture cannot be read"]
    width, height, animated = facts
    if animated:
        return [f"{name}: an animated picture (a theme's pictures are still)"]
    if width < 1 or height < 1:
        return [f"{name}: the picture has no size"]
    if max(width, height) > IMAGE_MAX_SIDE or width * height > IMAGE_MAX_PIXELS:
        return [
            f"{name}: {width} x {height} pixels is too big "
            f"(at most {IMAGE_MAX_SIDE} on a side and {IMAGE_MAX_PIXELS // 1_000_000} million "
            "pixels)"
        ]
    return []


# A stylesheet is read as the browser reads it: comments gone, escapes undone (`\75rl(` is
# `url(`), strings and urls as single tokens. What it may not contain is refused by what it is,
# not by how it is spelled.
_AT_REFUSED = {
    "import": "loads another stylesheet",
    "font-face": "downloads fonts, which themes may not",
    "namespace": "is not allowed",
    "document": "is not allowed",
    "-moz-document": "is not allowed",
}
_FUNCTIONS_REFUSED = {
    "image-set", "-webkit-image-set", "src", "image", "cross-fade", "-webkit-cross-fade",
    "element", "-moz-element", "paint", "expression", "-webkit-expression",
}  # fmt: skip
_IDENTS_REFUSED = {"behavior", "-ms-behavior", "-moz-binding", "progid"}
_DATA_URL = re.compile(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/]*={0,2})", re.IGNORECASE)
_IDENT_RUN = re.compile(r"[A-Za-z0-9_\-\u0080-\U0010ffff]+")
_HEX_ESCAPE = re.compile(r"[0-9a-fA-F]{1,6}")
_SPACE = " \t\n\r\f"
_CLOSERS = {"{": "}", "(": ")", "[": "]"}


def _escape(text: str, i: int) -> tuple[str, int] | None:
    """The character an escape at text[i] (a backslash) stands for, and where it ends. None
    for a backslash before a line break, which is no escape."""
    j = i + 1
    if j >= len(text):
        return "�", j
    found = _HEX_ESCAPE.match(text, j)
    if found:
        code = int(found.group(), 16)
        j = found.end()
        if text.startswith("\r\n", j):
            j += 2
        elif j < len(text) and text[j] in _SPACE:
            j += 1
        if code == 0 or 0xD800 <= code <= 0xDFFF or code > 0x10FFFF:
            code = 0xFFFD
        return chr(code), j
    if text[j] in "\n\r\f":
        return None
    return text[j], j + 1


def _starts_ident(text: str, i: int) -> bool:
    if i >= len(text):
        return False
    c = text[i]
    if c == "-":
        return (
            i + 1 < len(text)
            and (text[i + 1] == "-" or _starts_ident(text, i + 1) or text[i + 1] == "\\")
            and not text[i + 1].isdigit()
        )
    if c == "\\":
        return i + 1 < len(text) and text[i + 1] not in "\n\r\f"
    return c.isalpha() and c.isascii() or c == "_" or ord(c) >= 0x80


def _ident(text: str, i: int) -> tuple[str, int]:
    out: list[str] = []
    while i < len(text):
        run = _IDENT_RUN.match(text, i)
        if run:
            out.append(run.group())
            i = run.end()
        elif text[i] == "\\":
            esc = _escape(text, i)
            if esc is None:
                break
            out.append(esc[0])
            i = esc[1]
        else:
            break
    return "".join(out), i


def _string(text: str, i: int) -> tuple[str | None, int]:
    """The string that starts with the quote at text[i]: (its value, the end), or (None, the
    place where it went wrong) for a string with a raw line break in it or no end."""
    quote, j, out = text[i], i + 1, []
    while j < len(text):
        c = text[j]
        if c == quote:
            return "".join(out), j + 1
        if c in "\n\r\f":
            return None, j
        if c == "\\":
            if text.startswith("\r\n", j + 1):
                j += 3
            elif j + 1 < len(text) and text[j + 1] in "\n\r\f":
                j += 2
            else:
                esc = _escape(text, j)
                assert esc is not None
                out.append(esc[0])
                j = esc[1]
            continue
        out.append(c)
        j += 1
    return None, j


def _url_body(text: str, i: int) -> tuple[str | None, int]:
    """The address in a `url(` whose `(` is just before text[i]: (the address, the end), or
    (None, the end) when it is not closed or not plain."""
    n = len(text)
    while i < n and text[i] in _SPACE:
        i += 1
    if i < n and text[i] in "\"'":
        value, j = _string(text, i)
        while j < n and text[j] in _SPACE:
            j += 1
        if value is None or j >= n or text[j] != ")":
            return None, j
        return value, j + 1
    out: list[str] = []
    while i < n:
        c = text[i]
        if c == ")":
            return "".join(out), i + 1
        if c in _SPACE:
            while i < n and text[i] in _SPACE:
                i += 1
            if i < n and text[i] == ")":
                return "".join(out), i + 1
            return None, i
        if c in "\"'(" or ord(c) < 32 or ord(c) == 127:
            return None, i
        if c == "\\":
            esc = _escape(text, i)
            if esc is None:
                return None, i
            out.append(esc[0])
            i = esc[1]
            continue
        out.append(c)
        i += 1
    return None, i


def _address_problem(
    address: str, assets: Iterable[str], pictures: dict[str, int] | None = None
) -> str | None:
    """Why a `url()` may not load ``address`` (None when it is one of the theme's own pictures
    or a small picture written into the stylesheet, whose pixels go into ``pictures``)."""
    if address in assets:
        return None
    shown = address if len(address) <= 40 else address[:37] + "..."
    shown = "".join(c if " " <= c <= "~" else "?" for c in shown)
    data = _DATA_URL.fullmatch(address)
    if address[:5].lower() == "data:":
        if data is None:
            return "url(data:...) may only be a PNG, JPEG or WebP picture in base64"
        try:
            raw = base64.b64decode(data.group(2), validate=True)
        except (binascii.Error, ValueError):
            return "url(data:...) is not valid base64"
        if len(raw) > DATA_URL_MAX_BYTES:
            return (
                f"url(data:...) is larger than {DATA_URL_MAX_BYTES // 1024} KB; list it in assets"
            )
        kind = sniff_image(raw)
        if kind != data.group(1).lower() or not (facts := image_facts(raw, kind)):
            return "url(data:...) is not the picture it says it is"
        width, height, animated = facts
        if animated:
            return "url(data:...) is an animated picture (a theme's pictures are still)"
        if max(width, height) > IMAGE_MAX_SIDE or width * height > IMAGE_MAX_PIXELS:
            return "url(data:...) is too big a picture"
        if pictures is not None:
            pictures[address] = width * height
        return None
    return f'url("{shown}") is not a picture listed in assets (a stylesheet loads nothing else)'


def check_css(
    text: str, assets: Iterable[str] = (), pictures: dict[str, int] | None = None
) -> list[str]:
    """What is wrong with a theme's stylesheet, as "line N: ..." sentences (empty when it is
    fine). ``assets`` are the picture names the theme lists; a `url()` may name one of them.
    The pixels of each small `data:` picture it carries go into ``pictures``, by address."""
    assets = set(assets)
    found: list[tuple[int, str]] = []

    def refuse(line: int, why: str) -> None:
        found.append((line, why))

    for n, line in enumerate(text.split("\n"), 1):
        if any(ord(c) < 32 and c not in "\t\r\f" for c in line) or "\x7f" in line:
            refuse(n, "a control character")
        if "</" in line or "<!" in line:
            refuse(n, "HTML tags have no place in a stylesheet")

    i, n, line = 0, len(text), 1
    stack: list[tuple[str, int]] = []
    attr_at: int | None = None  # the depth of an open attr( , whose arguments are watched
    broken = False
    while i < n:
        c = text[i]
        if c in _SPACE:
            line += c == "\n"
            i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                refuse(line, "a comment is not closed")
                break
            line += text.count("\n", i, end)
            i = end + 2
        elif c in "\"'":
            value, end = _string(text, i)
            if value is None:
                refuse(line, "a string is not closed")
            line += text.count("\n", i, end)
            i = max(end, i + 1)
        elif c == "@" and _starts_ident(text, i + 1):
            name, i = _ident(text, i + 1)
            if name.lower() in _AT_REFUSED:
                refuse(line, f"@{name.lower()} {_AT_REFUSED[name.lower()]}")
        elif _starts_ident(text, i):
            start = i
            name, i = _ident(text, i)
            low = name.lower()
            if i < n and text[i] == "(":
                if low == "url":
                    address, end = _url_body(text, i + 1)
                    if address is None:
                        refuse(line, "a url() is not closed, or has more in it than an address")
                    elif (why := _address_problem(address, assets, pictures)) is not None:
                        refuse(line, why)
                    line += text.count("\n", start, end)
                    i = end
                    continue
                if low in _FUNCTIONS_REFUSED:
                    refuse(
                        line, f"{low}() can load a picture or run code; use url() of a listed file"
                    )
                stack.append(("(", line))
                if low == "attr":
                    attr_at = len(stack)
                elif attr_at is not None:
                    refuse(line, "attr() may not take a url")
                i += 1
            elif low in _IDENTS_REFUSED:
                refuse(line, f"{low} is an old script hook")
            elif attr_at is not None and low in ("url", "raw-string"):
                refuse(line, "attr() may not take a url")
        elif c in "{([":
            stack.append((c, line))
            i += 1
        elif c in "})]":
            if broken:
                pass
            elif not stack or _CLOSERS[stack[-1][0]] != c:
                refuse(line, f"{c} closes something that is not open")
                broken = True
            else:
                stack.pop()
                if attr_at is not None and len(stack) < attr_at:
                    attr_at = None
            i += 1
        else:
            i += 1
    if not broken:
        for opener, where in stack[:1]:
            refuse(where, f"{opener} is never closed")
    found.sort(key=lambda item: item[0])
    out = [f"line {where}: {why}" for where, why in found[:8]]
    if len(found) > 8:
        out.append(f"and {len(found) - 8} more problems in the stylesheet")
    return out


def check_file(theme: Mapping[str, Any], name: str, raw: bytes) -> list[str]:
    """What is wrong with one file of a package (the stylesheet or a picture), by its name in
    ``theme`` (the validated theme). Empty when it is fine."""
    return _check_file(theme, name, raw, {})


def _check_file(
    theme: Mapping[str, Any], name: str, raw: bytes, pictures: dict[str, int]
) -> list[str]:
    """`check_file`, noting the pixels of each picture that passes in ``pictures``."""
    if name and name == theme.get("css"):
        if len(raw) > CSS_MAX_BYTES:
            return [f"{name}: larger than {CSS_MAX_BYTES // 1024} KB"]
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return [f"{name}: not text (UTF-8)"]
        problems = check_css(text, theme.get("assets", ()), pictures)
        return [f"{name}: {problem}" for problem in problems]
    if name in theme.get("assets", ()):
        errors = check_image(name, raw)
        if not errors and (facts := image_facts(raw, sniff_image(raw) or "")):
            pictures[f"file:{name}"] = facts[0] * facts[1]
        return errors
    return [f"{name}: not a file of this theme"]


def package_files(theme: Mapping[str, Any]) -> list[str]:
    """The names of the files a validated theme lists: the stylesheet, then the pictures."""
    return [*([theme["css"]] if theme.get("css") else []), *theme.get("assets", [])]


def validate_package(data: Any, files: Mapping[str, bytes]) -> tuple[dict | None, list[str]]:
    """`validate` plus the files the theme lists. ``files`` maps a file name to its bytes. Every
    listed file must be there and pass its check; files that are not listed are not looked at."""
    theme, errors = validate(data)
    if theme is None:
        return None, errors
    total = 0
    pictures: dict[str, int] = {}
    for name in package_files(theme):
        raw = files.get(name)
        if raw is None:
            errors.append(f"{name}: the file is not there")
            continue
        errors += _check_file(theme, name, raw, pictures)
        if name != theme["css"]:
            total += len(raw)
    if total > ASSETS_MAX_TOTAL:
        errors.append(
            f"assets: {total // 1024} KB in all, at most {ASSETS_MAX_TOTAL // (1024 * 1024)} MB"
        )
    pixels = sum(pictures.values())
    if pixels > PACKAGE_MAX_PIXELS:
        errors.append(
            f"assets: the pictures decode to {pixels / 1_000_000:.1f} million pixels in all (the "
            f"stylesheet's own too), at most {PACKAGE_MAX_PIXELS // 1_000_000} million"
        )
    return (None, errors) if errors else (theme, [])
