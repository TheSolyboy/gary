# ruff: noqa: F811  (the fixtures are imported from test_themes and used by name)
"""Themes as packages (schema 2): the JSON's new parts, the stylesheet check, the pictures, the
store's folders and the routes that install a package and hand its files to the apps. The daemon
tests use the fake GitHub on port 7528 and the fake website on 7529, as test_themes does."""

from __future__ import annotations

import base64
import json
import struct
import zlib
from pathlib import Path

import pytest

from gary.server.http import Response
from gary.themes import schema
from gary.themes.ids import parse_id
from gary.themes.store import ThemeFileMissing, ThemeInvalid, ThemeStore
from tests.test_themes import (  # noqa: F401  (fixtures and shared data)
    DUSK,
    SHA1,
    SHA2,
    github,
    listing,
    provider,
    site,
    themed,
)

COLORS = {"bg": "#101820", "accent": "#4fd1c5", "text": "#e8f0f2"}


def manifest(**over) -> dict:
    return {"gary_theme": 2, "name": "Dusk", "author": "someone", "colors": COLORS, **over}


# pictures, as small as they can be and still be what they say --------------------------------


def png(width: int = 2, height: int = 2, pad: int = 0) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    rows = b"".join(b"\x00" + b"\x20\x40\x60" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
        + b"\0" * pad
    )


def jpeg(width: int = 2, height: int = 2, pad: int = 0) -> bytes:
    head = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof = b"\xff\xc0\x00\x0b\x08" + struct.pack(">HH", height, width) + b"\x01\x01\x11\x00"
    return head + sof + b"\xff\xd9" + b"\0" * pad


def riff(chunk: bytes, payload: bytes) -> bytes:
    body = b"WEBP" + chunk + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", len(body)) + body


def webp(width: int = 2, height: int = 2, pad: int = 0) -> bytes:  # lossless
    bits = (width - 1) | ((height - 1) << 14)
    return riff(b"VP8L", b"\x2f" + bits.to_bytes(4, "little") + b"\0" * 4) + b"\0" * pad


def webp_lossy(width: int = 2, height: int = 2) -> bytes:
    return riff(
        b"VP8 ", b"\x10\x00\x00\x9d\x01\x2a" + struct.pack("<HH", width, height) + b"\0" * 4
    )


def webp_extended(width: int = 2, height: int = 2, animated: bool = False) -> bytes:
    flags = bytes([0x02 if animated else 0x10]) + b"\0\0\0"
    sizes = (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    return riff(b"VP8X", flags + sizes)


CSS = 'body { background: url("bg.png") center / cover; }\n.me { border-radius: 4px; }\n'
CSS_BYTES = CSS.encode()
PACKAGE = manifest(css="theme.css", assets=["bg.png"], background={"image": "bg.png"})


# the JSON ------------------------------------------------------------------------------------


def test_a_round_one_theme_keeps_its_round_one_shape():
    theme, errors = schema.validate(DUSK)
    assert errors == [] and theme is not None
    assert theme["gary_theme"] == 1
    assert not set(schema.NEW_KEYS) & set(theme)  # the apps built for round one see what they knew
    assert schema.default_theme()["gary_theme"] == 1
    assert set(schema.default_theme()) == set(theme)


def test_a_schema_2_theme_has_every_new_part_filled_in():
    theme, errors = schema.validate(manifest())
    assert errors == [] and theme is not None
    assert theme["gary_theme"] == 2
    assert theme["background"] == {"image": "", "fit": "cover", "dim": 0.0, "blur": 0}
    assert theme["layout"] == {"messages": "bubbles", "density": "normal"}
    assert theme["buttons"] == {"style": "glass", "shape": "round"}
    assert (theme["css"], theme["assets"]) == ("", [])
    # what comes out goes in again (the website sends the full theme)
    again, errors = schema.validate({k: v for k, v in theme.items() if k != "scheme"})
    assert errors == [] and again == theme


def test_the_whole_format_is_taken():
    theme, errors = schema.validate(
        manifest(
            background={"image": "bg.webp", "fit": "tile", "dim": 0.35, "blur": 12},
            layout={"messages": "plain", "density": "roomy"},
            buttons={"style": "outline", "shape": "pill"},
            css="theme.css",
            assets=["bg.webp", "mark.png", "a.JPG".lower()],
        )
    )
    assert errors == [] and theme is not None
    assert theme["background"] == {"image": "bg.webp", "fit": "tile", "dim": 0.35, "blur": 12.0}
    assert theme["layout"] == {"messages": "plain", "density": "roomy"}
    assert theme["buttons"] == {"style": "outline", "shape": "pill"}
    assert theme["assets"] == ["bg.webp", "mark.png", "a.jpg"]


@pytest.mark.parametrize("key", schema.NEW_KEYS)
def test_a_schema_1_theme_may_not_carry_the_new_parts(key):
    value = {"background": {}, "layout": {}, "buttons": {}, "css": "a.css", "assets": []}[key]
    theme, errors = schema.validate({**DUSK, key: value})
    assert theme is None and errors == [f"{key}: needs gary_theme 2"]


@pytest.mark.parametrize("version", [0, 3, "2", None, True, 2.5, [2]])
def test_the_schema_number_must_be_one_the_file_knows(version):
    theme, errors = schema.validate({**manifest(), "gary_theme": version})
    assert theme is None and any(e.startswith("gary_theme:") for e in errors)


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"background": {"fit": "stretch"}}, "background.fit: one of cover"),
        ({"background": {"fit": 3}}, "background.fit"),
        ({"background": {"dim": 0.95}}, "background.dim: a number from 0.0 to 0.9"),
        ({"background": {"dim": -0.1}}, "background.dim"),
        ({"background": {"dim": True}}, "background.dim"),
        ({"background": {"dim": "0.3"}}, "background.dim"),
        ({"background": {"blur": 41}}, "background.blur: a number from 0 to 40"),
        ({"background": {"blur": float("nan")}}, "background.blur"),
        ({"background": {"image": "bg.png"}}, "background.image: must be one of the files"),
        ({"background": {"image": ["a"]}}, "background.image"),
        ({"background": {"position": "top"}}, "background.position: not a theme setting"),
        ({"background": "bg.png"}, "background: must be an object"),
        ({"layout": {"messages": "cards"}}, "layout.messages: one of plain, bubbles"),
        ({"layout": {"density": "tight"}}, "layout.density: one of compact, normal, roomy"),
        ({"layout": {"sidebar": "right"}}, "layout.sidebar: not a theme setting"),
        ({"buttons": {"style": "neon"}}, "buttons.style: one of glass, solid, outline"),
        ({"buttons": {"shape": "star"}}, "buttons.shape: one of round, pill, square"),
        ({"buttons": []}, "buttons: must be an object"),
        ({"css": 5}, "css:"),
        ({"css": "../theme.css"}, "css:"),
        ({"css": "sub/theme.css"}, "css:"),
        ({"css": "sub\\theme.css"}, "css:"),
        ({"css": "Theme.css"}, "css:"),
        ({"css": ".hidden.css"}, "css:"),
        ({"css": "a..css"}, "css:"),
        ({"css": "a b.css"}, "css:"),
        ({"css": "theme.txt"}, "css: the file name ends in .css"),
        ({"css": "gary-theme.json"}, "css:"),
        ({"css": "x" * 70 + ".css"}, "css:"),
        ({"css": "t.css", "assets": "bg.png"}, "assets: must be a list"),
        ({"assets": [5]}, "assets[0]"),
        ({"assets": ["../bg.png"]}, "assets[0]"),
        ({"assets": ["a/bg.png"]}, "assets[0]"),
        ({"assets": ["%2e%2e.png"]}, "assets[0]"),
        ({"assets": [".bg.png"]}, "assets[0]"),
        ({"assets": ["BG.png"]}, "assets[0]"),
        ({"assets": ["bg.svg"]}, "assets[0]: a picture is .png"),
        ({"assets": ["bg.gif"]}, "assets[0]: a picture is .png"),
        ({"assets": ["bg"]}, "assets[0]: a picture is .png"),
        ({"assets": ["bg.png", "bg.png"]}, "assets[1]: bg.png is listed twice"),
        ({"assets": [f"p{n}.png" for n in range(21)]}, "assets: at most 20 files"),
        ({"css": "a.css", "assets": ["a.css"]}, "assets[0]: a picture is"),
        ({"assets": ["gary-theme.json"]}, "assets[0]"),
    ],
)
def test_the_new_parts_are_checked(change, error):
    theme, errors = schema.validate(manifest(**change))
    assert theme is None
    assert any(e.startswith(error) for e in errors), errors


CARD = "too close to a card's ground"

# colours on a card ----------------------------------------------------------------------------

# The red team's Inkwell: text #767676 passes on the white ground (4.54), but a card's ground
# (panel at 60 % over bg) is #767676 too, so every word of Gary's own card was invisible.
INKWELL = {
    "bg": "#ffffff",
    "text": "#767676",
    "accent": "#8a8a8a",
    "muted": "#767676",
    "dim": "#767676",
    "panel": "#1b1b1b",
    "glow": "#767676",
}


def test_text_must_read_on_every_card_not_only_on_the_window():
    assert schema.contrast(INKWELL["text"], INKWELL["bg"]) >= 4.5  # the old check passed it
    theme, errors = schema.validate(manifest(colors=INKWELL))
    assert theme is None
    for key in ("text", "muted", "accent", "err"):
        error = f"colors.{key}: too close to a card's ground"
        assert any(e.startswith(error) for e in errors), errors


@pytest.mark.parametrize(
    ("colors", "error"),
    [
        # a dark theme with a light panel: text vanishes halfway
        (
            {"bg": "#000000", "text": "#959595", "accent": "#ffffff", "panel": "#ffffff"},
            f"colors.text: {CARD}",
        ),
        # the light accent the secret card's heading is written in
        ({**COLORS, "accent2": "#101820"}, f"colors.accent2: {CARD}"),
        ({**COLORS, "panel": "#9fb0b8"}, f"colors.text: {CARD} (colors.panel at 100%"),
        # the error colour (Deny, refusals) on the panel
        ({**COLORS, "err": "#c06050", "panel": "#c06050"}, f"colors.err: {CARD}"),
    ],
)
def test_each_colour_is_checked_on_the_cards_ground(colors, error):
    theme, errors = schema.validate(manifest(colors=colors))
    assert theme is None
    assert any(e.startswith(error) for e in errors), errors


@pytest.mark.parametrize(
    ("colors", "error"),
    [
        # a mid-grey ground counts as dark, so the apps write their brightest text in white on it
        ({"bg": "#8a8a8a", "text": "#000000", "accent": "#000000"}, "colors.text: must be lighter"),
        ({"bg": "#d0d0d0", "text": "#ffffff", "accent": "#202020"}, "colors.text: must be darker"),
    ],
)
def test_text_goes_the_other_way_from_the_ground(colors, error):
    theme, errors = schema.validate(manifest(colors=colors))
    assert theme is None
    assert any(e.startswith(error) for e in errors), errors


def test_gary_and_good_themes_still_pass_the_card_checks():
    assert schema.default_theme()["colors"]["panel"] == "#281e18"
    for colors in (
        COLORS,
        {"bg": "#f4efe6", "accent": "#b4541a", "text": "#2a211b"},  # Paper
        {"bg": "#faf9f5", "accent": "#c96442", "accent2": "#a9502f", "text": "#1f1e1d"},  # Folio
    ):
        assert schema.validate(manifest(colors=colors))[1] == []


def test_twenty_pictures_are_the_most():
    names = [f"p{n}.png" for n in range(20)]
    assert schema.validate(manifest(assets=names))[1] == []


# the stylesheet ------------------------------------------------------------------------------


GOOD_CSS = [
    "",
    "body { color: red }",
    CSS,
    "a { background: url(bg.png) } b { background: URL( 'bg.png' ) }",
    'c { background: url( "bg.png" ) }',
    "@media (min-width: 600px) { .a:is(.b, .c):not([x='y']) { margin: calc((1px + 2px) * 3) } }",
    "@layer base, theme; @layer theme { :root { --x: 1px; --y: { a: b } } }",
    "@keyframes k { from { opacity: 0 } to { opacity: 1 } }",
    "@supports (display: grid) { a { b: c } }",
    "/* url(http://x) @import 'x'; */ a::before { content: 'url(http://x) @import'; }",
    ".sm\\:hidden { display: none } .\\31 23 { color: red } a::before { content: attr(data-x) }",
    "a { cursor: pointer; background: linear-gradient(#000, rgb(0 0 0 / 50%)) }",
    "ur/**/l(http://x) { a: b }",  # not a url token: a function called `l`
    "a { background: url(data:image/png;base64,"
    + __import__("base64").b64encode(png()).decode()
    + ") }",
]


@pytest.mark.parametrize("css", GOOD_CSS)
def test_a_stylesheet_that_loads_nothing_is_accepted(css):
    assert schema.check_css(css, ["bg.png"]) == []


BAD_CSS = [
    ("@import url(a.css);", "@import"),
    ("@import 'a.css';", "@import"),
    ("@IMPORT 'a.css';", "@import"),
    ("@\\69mport 'a.css';", "@import"),
    ("@\\000069 mport 'a.css';", "@import"),
    ("@font-face { font-family: x; src: local(x) }", "@font-face"),
    ("@\\66ont-face { }", "@font-face"),
    ("@namespace url(http://x);", "@namespace"),
    ("@-moz-document url-prefix() { a { b: c } }", "@-moz-document"),
    ("a { background: url(http://evil.example/x.png) }", "not a picture listed"),
    ("a { background: url('https://evil.example/x.png') }", "not a picture listed"),
    ("a { background: url(//evil.example/x.png) }", "not a picture listed"),
    ("a { background: url(HTTP://evil.example/x.png) }", "not a picture listed"),
    ("a { background: u\\72l(http://evil.example/x) }", "not a picture listed"),
    ("a { background: \\75\\72\\6c(http://evil.example/x) }", "not a picture listed"),
    ("a { background: \\55RL(http://evil.example/x) }", "not a picture listed"),
    ("a { background: url(http\\3a //evil.example/x) }", "not a picture listed"),
    ("a { background: url('htt\\70://evil.example/x') }", "not a picture listed"),
    ("a { background: url(other.png) }", "not a picture listed"),
    ("a { background: url(./bg.png) }", "not a picture listed"),
    ("a { background: url(../bg.png) }", "not a picture listed"),
    ("a { background: url(/bg.png) }", "not a picture listed"),
    ("a { background: url(bg.png?x=1) }", "not a picture listed"),
    ("a { background: url(bg.png#x) }", "not a picture listed"),
    ("a { background: url(BG.png) }", "not a picture listed"),
    ("a { background: url() }", "not a picture listed"),
    ("a { filter: url(#blur) }", "not a picture listed"),
    ("a { cursor: url(http://x/c.png), auto }", "not a picture listed"),
    ("a { list-style: url(http://x/c.png) }", "not a picture listed"),
    ("a { content: url(http://x/c.png) }", "not a picture listed"),
    ("a { border-image: url(http://x/c.png) 1 }", "not a picture listed"),
    ("a { mask: url(http://x/m.svg) }", "not a picture listed"),
    ("a { --b: url(http://x/c.png) }", "not a picture listed"),
    ("a { background: url('javascript:alert(1)') }", "not a picture listed"),
    ("a { background: url(javascript:alert(1)) }", "url() is not closed"),
    ("a { background: url(data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=) }", "PNG, JPEG or WebP"),
    ("a { background: url('data:text/html,<b>') }", "PNG, JPEG or WebP"),
    ("a { background: url(data:image/png,abc) }", "PNG, JPEG or WebP"),
    ("a { background: url(data:image/png;base64,AAAA) }", "not the picture it says"),
    ("a { background: url(data:image/png;base64,!!!!) }", "PNG, JPEG or WebP"),
    (
        "a { background: url(data:image/jpeg;base64,"
        + __import__("base64").b64encode(png()).decode()
        + ") }",
        "not the picture it says",
    ),
    (
        "a { background: url(data:image/png;base64,"
        + __import__("base64").b64encode(png(pad=schema.DATA_URL_MAX_BYTES)).decode()
        + ") }",
        "KB; list it in assets",
    ),
    ("a { background: image-set('http://x/a.png' 1x) }", "image-set()"),
    ("a { background: IMAGE-SET(url(bg.png) 1x) }", "image-set()"),
    ("a { background: -webkit-image-set(url(bg.png) 1x) }", "-webkit-image-set()"),
    ("a { background: src('http://x') }", "src()"),
    ("a { background: image('http://x') }", "image()"),
    ("a { background: cross-fade(url(bg.png), url(bg.png), 50%) }", "cross-fade()"),
    ("a { background: -webkit-cross-fade(url(bg.png), url(bg.png), 50%) }", "cross-fade()"),
    ("a { background: element(#x) }", "element()"),
    ("a { background: paint(x) }", "paint()"),
    ("a { width: expression(alert(1)) }", "expression()"),
    ("a { behavior: url(bg.png) }", "behavior"),
    ("a { -moz-binding: url(bg.png) }", "-moz-binding"),
    ("a { filter: progid:DXImageTransform.Microsoft.Alpha(opacity=50) }", "progid"),
    ("a { content: attr(x url) }", "attr()"),
    ("a { content: attr(x type(<url>)) }", "attr()"),
    ("a { b: c } </style><script>alert(1)</script>", "HTML"),
    ("a { b: c } <!-- ", "HTML"),
    ("a { b: c\x00 }", "control character"),
    ("a { b: c\x0b }", "control character"),
    ("a { b: c } /* never closed", "comment is not closed"),
    ("a { content: 'never closed }", "string is not closed"),
    ("a { content: 'two\nlines' }", "string is not closed"),
    ("a { background: url(bg.png }", "url() is not closed"),
    ("a { background: url('bg.png' x) }", "url() is not closed"),
    ("a { background: url(bg .png) }", "url() is not closed"),
    ("a { background: url(bg'.png) }", "url() is not closed"),
    ("a { b: c }}", "closes something that is not open"),
    ("a { b: (c } ", "closes something that is not open"),
    ("a { b: c", "{ is never closed"),
    ("a { b: calc(1px }", "closes something that is not open"),
]


@pytest.mark.parametrize(("css", "why"), BAD_CSS)
def test_a_stylesheet_that_can_load_from_elsewhere_is_refused(css, why):
    errors = schema.check_css(css, ["bg.png"])
    assert errors and any(why in e for e in errors), errors
    assert all(e.startswith("line ") or e.startswith("and ") for e in errors)


def test_the_stylesheets_problems_say_the_line_and_stop_at_eight():
    css = "a { b: c }\n\n@import 'x';\n" + "".join(
        f"d{n} {{ e: url(http://x/{n}) }}\n" for n in range(20)
    )
    errors = schema.check_css(css)
    assert errors[0].startswith("line 3: @import")
    assert len(errors) == 9 and errors[-1] == "and 13 more problems in the stylesheet"
    assert all(len(e) < 160 for e in errors)


def test_a_hostile_address_is_shown_tamely():
    (error,) = schema.check_css("a { b: url('\\1b[31mevil\\a" + "x" * 80 + "') }")
    assert "\x1b" not in error and "\n" not in error and len(error) < 160


def test_comments_and_strings_hide_nothing_and_show_nothing():
    # a url inside a comment or a string is not a loader; one next to them is
    assert schema.check_css("a { b: c } /* url(http://x) */") == []
    assert schema.check_css("a::after { content: '\"url(http://x)'; }") == []
    assert schema.check_css("/* */ a { background: url(http://x) } /* */")


# the pictures --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "raw", "size"),
    [
        ("a.png", png(3, 5), (3, 5)),
        ("a.jpg", jpeg(30, 20), (30, 20)),
        ("a.jpeg", jpeg(7, 9), (7, 9)),
        ("a.webp", webp(40, 10), (40, 10)),
        ("a.webp", webp_lossy(64, 48), (64, 48)),
        ("a.webp", webp_extended(100, 50), (100, 50)),
    ],
)
def test_pictures_are_read_by_their_first_bytes(name, raw, size):
    assert schema.image_size(raw, schema.sniff_image(raw)) == size
    assert schema.check_image(name, raw) == []


@pytest.mark.parametrize(
    ("name", "raw", "why"),
    [
        ("a.png", jpeg(), "is a JPEG picture, which its name does not say"),
        ("a.jpg", png(), "is a PNG picture"),
        ("a.webp", png(), "is a PNG picture"),
        ("a.png", webp(), "is a WEBP picture"),
        ("a.png", b"<svg xmlns='http://www.w3.org/2000/svg'/>", "not a PNG, JPEG or WebP"),
        ("a.png", b"<html><script>alert(1)</script>", "not a PNG, JPEG or WebP"),
        ("a.png", b"GIF89a\x01\x00\x01\x00", "not a PNG, JPEG or WebP"),
        ("a.png", b"", "not a PNG, JPEG or WebP"),
        ("a.png", b"\x89PNG\r\n\x1a\n", "cannot be read"),
        ("a.png", png()[:20], "cannot be read"),
        ("a.jpg", b"\xff\xd8\xff", "cannot be read"),
        ("a.jpg", b"\xff\xd8\xff\xd9", "cannot be read"),
        ("a.webp", b"RIFF\0\0\0\0WEBPjunk", "cannot be read"),
        ("a.webp", webp_extended(animated=True), "an animated picture"),
        ("a.png", png(0, 0), "has no size"),
        ("a.png", png(8193, 10), "8193 x 10 pixels is too big"),
        ("a.jpg", jpeg(10, 8193), "too big"),
        ("a.webp", webp(8192, 8192), "too big"),  # 67 million pixels
        ("a.png", png(6001, 6000), "too big"),
        ("a.png", png(pad=schema.ASSET_MAX_BYTES), "larger than 2 MB"),
    ],
)
def test_a_picture_that_is_not_what_its_name_says_or_is_too_big_is_refused(name, raw, why):
    errors = schema.check_image(name, raw)
    assert errors and why in errors[0], errors


# the third red team: Flicker (an animated PNG) and Heavy (small files, huge pictures) -----------

FLICKER = Path(__file__).resolve().parent.parent / "apps/desktop/e2e/fixtures/red-team/flicker"


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def apng(width: int = 4, height: int = 4, chunk: bytes = b"acTL", after: bool = False) -> bytes:
    """A PNG with one of the animation chunks, before its picture data or after it."""
    still = png(width, height)
    frames = png_chunk(chunk, struct.pack(">II", 2, 0))
    at = still.index(b"IDAT") - 4 if not after else still.index(b"IEND") - 4
    return still[:at] + frames + still[at:]


def onebit(width: int, height: int) -> bytes:
    """A two-colour picture of any size in a few KB (the red team's Heavy pictures)."""
    row = b"\x00" + b"\xaa" * ((width + 7) // 8)
    packer = zlib.compressobj(9)
    data = b"".join(packer.compress(row) for _ in range(height)) + packer.flush()
    ihdr = struct.pack(">IIBBBBB", width, height, 1, 3, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"PLTE", bytes([13, 10, 8, 242, 144, 43]))
        + png_chunk(b"IDAT", data)
        + png_chunk(b"IEND", b"")
    )


def webp_chunks(*chunks: tuple[bytes, bytes], flags: int = 0x10) -> bytes:
    """An extended WebP (VP8X, with `flags`) followed by the chunks given."""
    head = bytes([flags]) + b"\0\0\0" + (99).to_bytes(3, "little") + (49).to_bytes(3, "little")
    body = b"WEBP" + b"VP8X" + struct.pack("<I", len(head)) + head
    for kind, data in chunks:
        body += kind + struct.pack("<I", len(data)) + data + (b"\0" if len(data) % 2 else b"")
    return b"RIFF" + struct.pack("<I", len(body)) + body


@pytest.mark.parametrize(
    "raw",
    [
        apng(),
        apng(chunk=b"fcTL"),
        apng(chunk=b"fdAT"),
        apng(after=True),  # where a decoder would not look: refused all the same
        webp_chunks((b"ANIM", b"\0" * 6)),  # no flag, but an animation's chunk
        webp_chunks((b"ANMF", b"\0" * 16)),
        webp_chunks((b"VP8L", b"\x2f" + b"\0" * 8), flags=0x12),
    ],
)
def test_an_animated_picture_is_refused_in_every_format(raw):
    name = "bg.png" if schema.sniff_image(raw) == "png" else "bg.webp"
    assert schema.image_facts(raw, schema.sniff_image(raw))[2] is True
    errors = schema.check_image(name, raw)
    assert errors == [f"{name}: an animated picture (a theme's pictures are still)"]


def test_the_red_teams_flicker_is_refused_and_so_is_its_picture_in_a_stylesheet():
    data = json.loads((FLICKER / "gary-theme.json").read_text())
    raw = (FLICKER / "bg.png").read_bytes()
    theme, errors = schema.validate_package(data, {"bg.png": raw})
    assert theme is None and errors == [
        "bg.png: an animated picture (a theme's pictures are still)"
    ]
    inline = f'a {{ background: url("data:image/png;base64,{base64.b64encode(raw).decode()}"); }}'
    assert schema.check_css(inline) == [
        "line 1: url(data:...) is an animated picture (a theme's pictures are still)"
    ]


def test_a_picture_whose_chunks_do_not_add_up_cannot_be_read():
    still = png(4, 4)
    cut = still[: still.index(b"IEND") - 4] + struct.pack(">I", 9999) + b"IEND"
    assert schema.check_image("a.png", cut) == ["a.png: the picture cannot be read"]
    broken = webp_chunks((b"VP8L", b"\x2f" + b"\0" * 8))[:-3]
    assert schema.check_image("a.webp", broken) == ["a.webp: the picture cannot be read"]
    # still pictures with bytes after their end keep passing, as before (junk included)
    assert schema.check_image("a.png", png(pad=100)) == []
    assert schema.check_image("a.webp", webp(pad=101)) == []
    assert schema.check_image("a.webp", webp() + b"JUNK\xff\xff\xff\x7f") == []
    assert schema.check_image("a.png", png() + b"\x7f\xff\xff\xffacTL") == []


def test_a_package_costs_at_most_36_million_pixels_decoded_in_all():
    heavy = onebit(8192, 4394)  # 36 million pixels in about 10 KB
    assert len(heavy) < 12_000 and schema.check_image("p.png", heavy) == []
    names = [f"p{n:02}.png" for n in range(1, 21)]
    data = manifest(assets=names, background={"image": "p01.png"})
    _, errors = schema.validate_package(data, {n: heavy for n in names})
    assert errors == [
        "assets: the pictures decode to 719.9 million pixels in all (the stylesheet's own too), "
        "at most 36 million"
    ]
    # one picture as big as one may be is still a package
    one = manifest(assets=["p01.png"], background={"image": "p01.png"})
    assert schema.validate_package(one, {"p01.png": heavy})[1] == []
    # exactly the bound, in two pictures, and a pixel more
    two = manifest(assets=["a.png", "b.png"])
    exact = {"a.png": onebit(6000, 3000), "b.png": onebit(6000, 3000)}
    assert schema.validate_package(two, exact)[1] == []
    over = {"a.png": onebit(6000, 3000), "b.png": onebit(6000, 3001)}
    assert "at most 36 million" in schema.validate_package(two, over)[1][0]


def test_the_stylesheets_own_pictures_count_towards_the_bound_once_each():
    small = onebit(6000, 5000)  # 30 million pixels in a few KB
    big_inline = onebit(3000, 2001)  # 6 million and 3000
    assert len(big_inline) < schema.DATA_URL_MAX_BYTES
    address = f"data:image/png;base64,{base64.b64encode(big_inline).decode()}"
    css = f'a {{ background: url("{address}"); }} b {{ background: url("{address}"); }}'
    data = manifest(css="t.css", assets=["bg.png"])
    errors = schema.validate_package(data, {"t.css": css.encode(), "bg.png": small})[1]
    assert errors and "36.0 million pixels in all" in errors[0]
    inline = base64.b64encode(onebit(3000, 1000)).decode()
    fits = f'a {{ background: url("data:image/png;base64,{inline}"); }}'
    assert schema.validate_package(data, {"t.css": fits.encode(), "bg.png": small})[1] == []


def test_a_package_shaped_like_the_websites_examples_still_passes():
    # Blueprint: a stylesheet and one 1920 x 1200 WebP; the others carry no picture at all
    data = manifest(css="theme.css", assets=["sheet.webp"], background={"image": "sheet.webp"})
    css = b'[data-part~="window"] { background: url("sheet.webp"); }'
    assert (
        schema.validate_package(data, {"theme.css": css, "sheet.webp": webp(1920, 1200)})[1] == []
    )


def test_the_picture_size_caps_are_exact():
    assert schema.check_image("a.png", png(8192, 4000)) == []  # 32.8 million pixels
    assert schema.check_image("a.png", png(6000, 6000)) == []  # exactly 36 million
    assert schema.check_image("a.png", png(pad=schema.ASSET_MAX_BYTES - len(png()))) == []


# the package ---------------------------------------------------------------------------------


def test_a_package_needs_every_file_it_lists_and_each_must_pass():
    files = {"theme.css": CSS.encode(), "bg.png": png()}
    theme, errors = schema.validate_package(PACKAGE, files)
    assert errors == [] and theme is not None and theme["css"] == "theme.css"
    assert schema.package_files(theme) == ["theme.css", "bg.png"]

    _, errors = schema.validate_package(PACKAGE, {"bg.png": png()})
    assert errors == ["theme.css: the file is not there"]
    _, errors = schema.validate_package(PACKAGE, {"theme.css": CSS.encode()})
    assert errors == ["bg.png: the file is not there"]
    _, errors = schema.validate_package(PACKAGE, {**files, "theme.css": b"@import 'x';"})
    assert errors and errors[0].startswith("theme.css: line 1: @import")
    _, errors = schema.validate_package(PACKAGE, {**files, "bg.png": jpeg()})
    assert "bg.png: the file is a JPEG" in errors[0]
    _, errors = schema.validate_package(PACKAGE, {**files, "theme.css": b"\xff\xfe"})
    assert errors == ["theme.css: not text (UTF-8)"]
    # files nobody listed are not looked at; the JSON's own errors come first
    ok, errors = schema.validate_package(PACKAGE, {**files, "extra.png": b"junk"})
    assert errors == [] and ok is not None
    assert schema.validate_package({**PACKAGE, "colors": {}}, files)[1][0].startswith("colors.")
    assert schema.validate_package(DUSK, {})[1] == []  # round one has no files


def test_the_caps_of_a_package():
    names = [f"p{n}.png" for n in range(5)]
    data = manifest(assets=names)
    full = png(pad=schema.ASSET_MAX_BYTES - len(png()))  # 2 MB each
    assert schema.validate_package(data, {n: full for n in names[:4]})[1] == [
        "p4.png: the file is not there"
    ]
    four = manifest(assets=names[:4])
    assert schema.validate_package(four, {n: full for n in names[:4]})[1] == []  # 8 MB, exact
    errors = schema.validate_package(data, {n: full for n in names})[1]
    assert errors == ["assets: 10240 KB in all, at most 8 MB"]

    css = manifest(css="t.css")
    exact = b"a{}" + b" " * (schema.CSS_MAX_BYTES - 3)
    assert schema.validate_package(css, {"t.css": exact})[1] == []
    assert schema.validate_package(css, {"t.css": exact + b" "})[1] == ["t.css: larger than 256 KB"]


# the store: folders on disk ------------------------------------------------------------------


@pytest.fixture
def store(tmp_path) -> ThemeStore:
    return ThemeStore(tmp_path / "home")


def write_package(folder: Path, data=None, css=CSS, **pictures) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "gary-theme.json").write_text(json.dumps(data or PACKAGE))
    if css is not None:
        (folder / "theme.css").write_text(css)
    for name, raw in (pictures or {"bg.png": png()}).items():
        (folder / name).write_bytes(raw)
    return folder


def test_a_file_theme_can_be_a_folder_with_its_stylesheet_and_pictures(store):
    write_package(store.dir / "mine")
    (store.dir / "plain.json").write_text(json.dumps(DUSK))
    entries = {e["id"]: e for e in store.list()}
    mine = entries["file/mine"]
    assert mine["source"] == "file" and "problem" not in mine
    assert mine["theme"]["css"] == "theme.css" and mine["theme"]["assets"] == ["bg.png"]
    assert len(mine["rev"]) == 16 and "rev" not in entries["file/plain"]
    assert store.get(parse_id("file/mine")) == mine

    css, kind = store.read_file(parse_id("file/mine"), "theme.css")
    assert css == CSS.encode() and kind == "text/css; charset=utf-8"
    picture, kind = store.read_file(parse_id("file/mine"), "bg.png")
    assert picture == png() and kind == "image/png"

    # the picture changes: the revision does too
    (store.dir / "mine" / "bg.png").write_bytes(png(4, 4))
    assert store.get(parse_id("file/mine"))["rev"] != mine["rev"]


def test_a_folder_theme_whose_files_fail_is_listed_with_the_problem(store):
    write_package(store.dir / "evil", css="@import 'https://x.y/z.css';")
    write_package(store.dir / "lies", bg_png_is_jpeg=None) if False else None
    write_package(store.dir / "lies", **{"bg.png": jpeg()})
    write_package(store.dir / "nocss", css=None)
    write_package(store.dir / "nopic", **{})  # the default picture is written: remove it
    (store.dir / "nopic" / "bg.png").unlink()
    write_package(store.dir / "big", **{"bg.png": png(pad=schema.ASSET_MAX_BYTES)})
    by_id = {e["id"]: e for e in store.list()}
    assert by_id["file/evil"]["problem"].startswith("theme.css: line 1: @import")
    assert "is a JPEG picture" in by_id["file/lies"]["problem"]
    assert by_id["file/nocss"]["problem"] == "theme.css: the file is not there"
    assert by_id["file/nopic"]["problem"] == "bg.png: the file is not there"
    assert "larger than 2 MB" in by_id["file/big"]["problem"]
    for name in ("evil", "lies", "nocss", "nopic", "big"):
        assert by_id[f"file/{name}"]["theme"] is None and "rev" not in by_id[f"file/{name}"]
    with pytest.raises(ThemeInvalid):
        store.read_file(parse_id("file/evil"), "theme.css")


def test_a_changed_file_is_noticed_and_an_unchanged_one_is_not_read_again(store, monkeypatch):
    write_package(store.dir / "mine")
    assert "problem" not in store.list()[1]
    reads = []
    original = store._read
    monkeypatch.setattr(
        store, "_read", lambda path, limit: reads.append(path) or original(path, limit)
    )
    store.list()
    store.list()
    assert [p.name for p in reads] == ["gary-theme.json", "gary-theme.json"]  # not the files
    (store.dir / "mine" / "theme.css").write_text("@import 'x';")
    assert store.list()[1]["problem"].startswith("theme.css: line 1")


def test_a_json_file_that_lists_files_has_none_to_find(store):
    store.dir.mkdir(parents=True)
    (store.dir / "mine.json").write_text(json.dumps(PACKAGE))
    entry = store.list()[1]
    assert entry["theme"] is None and entry["problem"] == "theme.css: the file is not there"


def test_both_a_json_file_and_a_folder_of_one_name_is_a_problem_not_a_guess(store):
    write_package(store.dir / "mine")
    (store.dir / "mine.json").write_text(json.dumps(DUSK))
    (entry,) = [e for e in store.list() if e["id"] == "file/mine"]
    assert entry["theme"] is None and "Keep one of them" in entry["problem"]
    assert store.remove(parse_id("file/mine")) is True  # and delete takes both away
    assert [e["id"] for e in store.list()] == ["gary"]
    assert not (store.dir / "mine").exists() and not (store.dir / "mine.json").exists()


def test_folders_that_are_not_themes_are_left_alone(store, tmp_path):
    (store.dir / "empty").mkdir(parents=True)
    (store.dir / "notes").mkdir()
    (store.dir / "notes" / "a.txt").write_text("x")
    (store.dir / "market").mkdir()
    write_package(store.dir / "market" / "x")
    (store.dir / "has space").mkdir()
    (store.dir / ".hidden").mkdir()
    write_package(store.dir / ".hidden")
    outside = write_package(tmp_path / "outside")
    (store.dir / "linked").symlink_to(outside, target_is_directory=True)
    assert [e["id"] for e in store.list()] == ["gary"]
    assert store.get(parse_id("file/linked")) is None
    assert store.get(parse_id("file/market")) is None


def test_a_link_inside_a_folder_is_not_followed(store, tmp_path):
    write_package(store.dir / "mine")
    secret = tmp_path / "secret.png"
    secret.write_bytes(png())
    (store.dir / "mine" / "bg.png").unlink()
    (store.dir / "mine" / "bg.png").symlink_to(secret)
    entry = store.get(parse_id("file/mine"))
    assert entry["problem"] == "bg.png: the file is not there"
    with pytest.raises(ThemeInvalid):
        store.read_file(parse_id("file/mine"), "bg.png")


@pytest.mark.parametrize(
    "name",
    ["gary-theme.json", "../mine/theme.css", "../../config.toml", "/etc/passwd", "bg.png/", "",
     "BG.png", "other.png", "theme.css\0", "..", "a/../bg.png", "%2e%2e%2fbg.png"],
)  # fmt: skip
def test_only_a_file_the_theme_lists_can_be_read_and_never_as_a_path(store, name):
    write_package(store.dir / "mine")
    (store.dir / "other.png").write_bytes(png())
    (store.dir / "config.toml").write_text("secret = 1")
    with pytest.raises(ThemeFileMissing):
        store.read_file(parse_id("file/mine"), name)


def test_deleting_a_theme_removes_everything_of_it(store):
    write_package(store.dir / "mine")
    (store.dir / "mine" / "stray.txt").write_text("x")
    (store.dir / "mine" / "keep").mkdir()  # a folder inside is the author's own
    assert store.remove(parse_id("file/mine")) is True
    assert not (store.dir / "mine" / "gary-theme.json").exists()
    assert (
        not (store.dir / "mine" / "bg.png").exists()
        and not (store.dir / "mine" / "stray.txt").exists()
    )
    assert (store.dir / "mine" / "keep").is_dir()
    assert store.remove(parse_id("file/mine")) is True  # the folder was still there
    (store.dir / "mine" / "keep").rmdir()
    (store.dir / "mine").rmdir()
    assert store.remove(parse_id("file/mine")) is False


def test_a_market_package_is_kept_next_to_its_record_and_replaced_as_one(store):
    tid = parse_id("Someone/Pack/Dusk")
    files = {"theme.css": CSS.encode(), "bg.png": png()}
    entry, first = store.save_market(tid, SHA1, PACKAGE, files)
    assert first and entry["sha"] == SHA1 and entry["rev"]
    market = store.dir / "market"
    kept = sorted(p.name for p in (market / "someone~pack~dusk.files").iterdir())
    assert kept == ["bg.png", "theme.css"]
    assert [p.name for p in market.iterdir() if p.name.endswith(".json")] == [
        "someone~pack~dusk.json"
    ]
    assert store.read_file(tid, "bg.png")[0] == png()

    # an update with other pictures leaves nothing of the old ones
    update = manifest(css="theme.css", assets=["night.png"], background={"image": "night.png"})
    entry2, first2 = store.save_market(
        tid, SHA2, update, {"theme.css": b"a{}", "night.png": png(5, 5)}
    )
    assert not first2 and entry2["rev"] != entry["rev"]
    assert sorted(p.name for p in (market / "someone~pack~dusk.files").iterdir()) == [
        "night.png",
        "theme.css",
    ]
    with pytest.raises(ThemeFileMissing):
        store.read_file(tid, "bg.png")
    # and one with no files at all leaves no folder
    entry3, _ = store.save_market(tid, SHA1, manifest())
    assert "rev" not in entry3 and not (market / "someone~pack~dusk.files").exists()
    assert sorted(p.name for p in market.iterdir()) == ["someone~pack~dusk.json"]

    store.save_market(tid, SHA1, PACKAGE, files)
    assert store.remove(tid) is True
    assert list(market.iterdir()) == []
    assert store.remove(tid) is False


def test_a_market_package_that_fails_is_never_kept(store):
    tid = parse_id("someone/pack")
    for files in (
        {"bg.png": png()},
        {"theme.css": b"@import 'x';", "bg.png": png()},
        {"theme.css": CSS.encode(), "bg.png": b"<svg/>"},
    ):
        with pytest.raises(ThemeInvalid):
            store.save_market(tid, SHA1, PACKAGE, files)
    assert not (store.dir / "market").exists()
    # a package that was kept and is then changed on disk shows its problem
    store.save_market(tid, SHA1, PACKAGE, {"theme.css": CSS.encode(), "bg.png": png()})
    (store.dir / "market" / "someone~pack.files" / "theme.css").write_text(
        "a { b: url(http://x/y) }"
    )
    entry = store.get(tid)
    assert entry["theme"] is None and "not a picture listed" in entry["problem"]
    assert entry["sha"] == SHA1


def test_a_stored_folder_that_is_a_link_is_not_followed(store, tmp_path):
    tid = parse_id("someone/pack")
    store.save_market(tid, SHA1, PACKAGE, {"theme.css": CSS.encode(), "bg.png": png()})
    folder = store.dir / "market" / "someone~pack.files"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    for child in folder.iterdir():
        child.unlink()
    folder.rmdir()
    folder.symlink_to(outside, target_is_directory=True)
    assert store.get(tid)["problem"] == "theme.css: the file is not there"
    assert store.remove(tid) is True
    assert (outside / "keep.txt").read_text() == "keep"  # only the link went


# the routes ----------------------------------------------------------------------------------

REPO = "someone/pack"


def put_package(github, sha=SHA1, data=None, css=CSS_BYTES, pictures=None, repo=REPO, **kw):
    github.put(repo, sha, "gary-theme.json", data or PACKAGE, **kw)
    if css is not None:
        github.put(repo, sha, "theme.css", css, head=False)
    for name, raw in (pictures if pictures is not None else {"bg.png": png()}).items():
        github.put(repo, sha, name, raw, head=False)


def asset(themed, theme_id, name, **kw):
    return themed.get("/v1/themes/asset", params={"id": theme_id, "name": name}, **kw)


def test_the_api_level_is_at_least_27_and_the_schema_is_2(themed):
    assert themed.get("/v1/health").json()["api"] >= 27
    assert themed.get("/v1/themes").json()["schema"] == 2


def test_install_fetches_the_json_then_every_file_it_lists_at_the_pinned_commit(
    themed, github, home
):
    put_package(github)
    answer = themed.post("/v1/themes/install", json={"id": REPO})
    assert answer.status_code == 200, answer.text
    entry = answer.json()["theme"]
    assert entry["sha"] == SHA1 and entry["theme"]["css"] == "theme.css" and entry["rev"]
    assert entry["theme"]["background"]["image"] == "bg.png"
    assert [r.path for r in github.requests] == [
        f"/api/repos/{REPO}/commits/HEAD",
        f"/raw/{REPO}/{SHA1}/gary-theme.json",
        f"/raw/{REPO}/{SHA1}/theme.css",
        f"/raw/{REPO}/{SHA1}/bg.png",
    ]
    stored = home / "themes" / "market"
    assert sorted(p.name for p in (stored / "someone~pack.files").iterdir()) == [
        "bg.png",
        "theme.css",
    ]
    listed = themed.get("/v1/themes").json()["themes"][1]
    assert listed["id"] == REPO and listed["rev"] == entry["rev"]


def test_install_in_a_folder_asks_for_the_files_in_that_folder(themed, github):
    for name, raw in (("gary-theme.json", PACKAGE), ("theme.css", CSS.encode()), ("bg.png", png())):
        github.put("someone/many", SHA1, f"themes/dusk/{name}", raw, head=False)
    body = {"id": "someone/many/themes/dusk", "sha": SHA1}
    assert themed.post("/v1/themes/install", json=body).status_code == 200
    assert [r.path for r in github.requests] == [
        f"/raw/someone/many/{SHA1}/themes/dusk/gary-theme.json",
        f"/raw/someone/many/{SHA1}/themes/dusk/theme.css",
        f"/raw/someone/many/{SHA1}/themes/dusk/bg.png",
    ]


def test_the_apps_get_the_stylesheet_and_the_pictures(themed, github):
    put_package(github, pictures={"bg.png": png(3, 3)})
    themed.post("/v1/themes/install", json={"id": REPO})
    css = asset(themed, REPO, "theme.css")
    assert css.status_code == 200 and css.content == CSS.encode()
    assert css.headers["content-type"] == "text/css; charset=utf-8"
    assert css.headers["x-content-type-options"] == "nosniff"
    assert css.headers["content-security-policy"] == "sandbox"
    picture = asset(themed, "SOMEONE/Pack", "bg.png")  # the id's case does not matter
    assert picture.status_code == 200 and picture.content == png(3, 3)
    assert picture.headers["content-type"] == "image/png"
    # Gary's own tools may read them like the list
    assert asset(themed, REPO, "bg.png", headers={"x-gary-agent": "gary"}).status_code == 200


def test_the_files_are_for_signed_in_apps_only(themed, github):
    import httpx2

    put_package(github)
    themed.post("/v1/themes/install", json={"id": REPO})
    with httpx2.Client(base_url=str(themed.base_url)) as bare:
        answer = bare.get("/v1/themes/asset", params={"id": REPO, "name": "theme.css"})
        assert answer.status_code == 401 and b"body" not in answer.content


@pytest.mark.parametrize(
    "name",
    ["gary-theme.json", "../pack.json", "../../config.toml", "..%2f..%2fconfig.toml",
     "%2e%2e/%2e%2e/config.toml", "/etc/passwd", "bg.png/", "BG.PNG", "other.png", "theme.css\0",
     "..", ".", "a/../bg.png", "bg.png?x=1", "bg.png#x"],
)  # fmt: skip
def test_only_a_listed_name_is_served_never_a_path(themed, github, home, name):
    put_package(github)
    themed.post("/v1/themes/install", json={"id": REPO})
    (home / "themes" / "market" / "other.png").write_bytes(png())
    answer = asset(themed, REPO, name)
    assert answer.status_code == 404, (name, answer.status_code)
    assert b"secret" not in answer.content and b"PNG" not in answer.content


def test_asking_for_a_file_wrongly_is_a_plain_error(themed, github, home):
    put_package(github)
    themed.post("/v1/themes/install", json={"id": REPO})
    (home / "themes" / "mine.json").write_text(json.dumps(DUSK))
    assert themed.get("/v1/themes/asset").status_code == 400
    assert themed.get("/v1/themes/asset", params={"id": REPO}).status_code == 400
    assert themed.get("/v1/themes/asset", params={"name": "theme.css"}).status_code == 400
    for bad in ("../x", "", "gary-theme", "owner/repo/..", "file/../x"):
        assert asset(themed, bad, "theme.css").status_code == 400, bad
    assert asset(themed, "other/none", "theme.css").status_code == 404
    assert asset(themed, "gary", "theme.css").status_code == 404  # Gary's own has no files
    assert asset(themed, "file/mine", "theme.css").status_code == 404  # round one has none
    assert asset(themed, "file/nobody", "theme.css").status_code == 404
    assert themed.post("/v1/themes/asset", json={}).status_code == 404
    assert themed.delete("/v1/themes/asset").status_code in (400, 404)


def test_a_file_theme_in_a_folder_is_served_and_checked_again_when_read(themed, home):
    folder = write_package(home / "themes" / "mine")
    assert asset(themed, "file/mine", "theme.css").content == CSS.encode()
    listed = {e["id"]: e for e in themed.get("/v1/themes").json()["themes"]}
    assert listed["file/mine"]["rev"]
    assert themed.put("/v1/themes/active", json={"id": "file/mine"}).json()["active"] == "file/mine"

    (folder / "theme.css").write_text("a { background: url(http://evil.example/leak) }")
    answer = asset(themed, "file/mine", "theme.css")
    assert answer.status_code == 409 and "no longer passes" in answer.json()["error"]
    body = themed.get("/v1/themes").json()
    assert body["active"] == "gary"  # a theme that fails its checks is never worn
    assert {e["id"]: e for e in body["themes"]}["file/mine"]["problem"]
    assert themed.put("/v1/themes/active", json={"id": "file/mine"}).status_code == 409


def test_deleting_a_theme_over_the_api_removes_its_files(themed, github, home):
    put_package(github)
    themed.post("/v1/themes/install", json={"id": REPO})
    themed.put("/v1/themes/active", json={"id": REPO})
    answer = themed.delete("/v1/themes/someone%2Fpack")
    assert answer.status_code == 200 and answer.json()["active"] == "gary"
    assert list((home / "themes" / "market").iterdir()) == []
    assert asset(themed, REPO, "theme.css").status_code == 404

    write_package(home / "themes" / "mine")
    assert themed.delete("/v1/themes/file%2Fmine").status_code == 200
    assert list((home / "themes").iterdir()) == [home / "themes" / "market"]


def test_updating_a_theme_replaces_its_files(themed, github):
    put_package(github)
    themed.post("/v1/themes/install", json={"id": REPO})
    newer = manifest(css="new.css", assets=["night.webp"], background={"image": "night.webp"})
    github.put(REPO, SHA2, "gary-theme.json", newer)
    github.put(REPO, SHA2, "new.css", b"a { color: red }", head=False)
    github.put(REPO, SHA2, "night.webp", webp(), head=False)
    entry = themed.post("/v1/themes/install", json={"id": REPO}).json()["theme"]
    assert entry["sha"] == SHA2 and entry["theme"]["css"] == "new.css"
    assert asset(themed, REPO, "new.css").content == b"a { color: red }"
    assert asset(themed, REPO, "night.webp").headers["content-type"] == "image/webp"
    assert asset(themed, REPO, "theme.css").status_code == 404
    assert asset(themed, REPO, "bg.png").status_code == 404


def refused(themed, expect: str, status: int = 422) -> dict:
    answer = themed.post("/v1/themes/install", json={"id": REPO})
    assert answer.status_code == status, answer.text
    body = answer.json()
    assert expect in " ".join(body.get("errors", [body["error"]])), body
    return body


def nothing_kept(themed, home):
    assert [e["id"] for e in themed.get("/v1/themes").json()["themes"]] == ["gary"]
    assert not list((home / "themes").rglob("*")) or not any(
        p.is_file() for p in (home / "themes").rglob("*")
    )


@pytest.mark.parametrize(
    ("css", "why"),
    [
        (b"@import url(https://evil.example/x.css);", "@import"),
        (b"a { background: url(https://evil.example/leak?x=1) }", "not a picture listed"),
        (b"a { background: u\\72l(https://evil.example/leak) }", "not a picture listed"),
        (b"a { background: image-set('https://evil.example/x' 1x) }", "image-set()"),
        (b"@font-face { font-family: x; src: url(bg.png) }", "@font-face"),
        (b"a { width: expression(alert(1)) }", "expression()"),
        (b"a { -moz-binding: url(bg.png) }", "-moz-binding"),
        (b"</style><script>alert(1)</script>", "HTML"),
        (b"a { b: c", "never closed"),
        (b"\xff\xfe\x00", "not text (UTF-8)"),
    ],
)
def test_a_stylesheet_with_a_loader_is_refused_and_nothing_is_kept(themed, github, home, css, why):
    put_package(github, css=css)
    body = refused(themed, why)
    assert body["errors"][0].startswith("theme.css: ") or "theme.css" in body["errors"][0]
    nothing_kept(themed, home)


def test_a_picture_that_is_not_what_its_name_says_is_refused(themed, github, home):
    put_package(github, pictures={"bg.png": jpeg()})
    refused(themed, "bg.png: the file is a JPEG picture")
    put_package(github, pictures={"bg.png": b"<svg xmlns='http://www.w3.org/2000/svg'/>"})
    refused(themed, "not a PNG, JPEG or WebP")
    put_package(github, pictures={"bg.png": png(9000, 10)})
    refused(themed, "too big")
    nothing_kept(themed, home)


def test_a_missing_file_is_named_and_the_json_is_checked_before_any_file_is_asked_for(
    themed, github, home
):
    put_package(github, css=None)
    refused(themed, "theme.css: the theme lists it, but the repository has no such file")
    github.files.clear()
    put_package(github, pictures={})
    refused(themed, "bg.png: the theme lists it")

    github.requests.clear()
    github.put(REPO, SHA1, "gary-theme.json", {**PACKAGE, "css": "../theme.css"})
    refused(themed, "css:")
    assert [r.path.rsplit("/", 1)[-1] for r in github.requests] == ["HEAD", "gary-theme.json"]
    nothing_kept(themed, home)


def test_the_caps_are_kept_on_the_way_in(themed, github, home):
    # 2 MB is the most a picture may be; one byte more is refused
    exact = png(pad=schema.ASSET_MAX_BYTES - len(png()))
    put_package(github, pictures={"bg.png": exact})
    assert themed.post("/v1/themes/install", json={"id": REPO}).status_code == 200
    put_package(github, sha=SHA2, pictures={"bg.png": exact + b"\0"})
    refused(themed, "bg.png: larger than 2 MB")

    big = b"a{}" + b" " * (schema.CSS_MAX_BYTES - 3)
    put_package(github, sha=SHA1, css=big)
    assert themed.post("/v1/themes/install", json={"id": REPO}).status_code == 200
    put_package(github, sha=SHA2, css=big + b" ")
    refused(themed, "theme.css: larger than 256 KB")

    four = [f"p{n}.png" for n in range(4)]
    data = manifest(assets=four)
    put_package(github, sha=SHA1, data=data, css=None, pictures={n: exact for n in four})
    assert themed.post("/v1/themes/install", json={"id": REPO}).status_code == 200  # 8 MB

    five = [f"p{n}.png" for n in range(5)]
    put_package(github, sha=SHA2, data=manifest(assets=five), css=None,
                pictures={n: exact for n in five})  # fmt: skip
    refused(themed, "assets: over 8 MB in all")

    twenty = [f"p{n}.png" for n in range(20)]
    put_package(github, sha=SHA1, data=manifest(assets=twenty), css=None,
                pictures={n: png() for n in twenty})  # fmt: skip
    assert themed.post("/v1/themes/install", json={"id": REPO}).status_code == 200
    github.put(REPO, SHA2, "gary-theme.json", manifest(assets=[*twenty, "p20.png"]))
    refused(themed, "assets: at most 20 files")

    spaces = json.dumps(PACKAGE) + " " * schema.MAX_BYTES
    github.put(REPO, SHA2, "gary-theme.json", spaces.encode())
    assert refused(themed, "larger than 16 KB", 422)


def test_a_file_that_is_redirected_or_fails_on_github_is_not_followed(themed, github, site, home):
    put_package(github)
    answer_from = github.answer
    github.handler = lambda request: (
        Response(302, headers={"location": f"{site.url}/x"})
        if request.path.endswith("bg.png")
        else answer_from(request)
    )
    refused(themed, "somewhere else", 502)
    assert site.requests == []
    github.handler = lambda request: (
        Response(403, {"message": "limited"})
        if request.path.endswith("theme.css")
        else answer_from(request)
    )
    refused(themed, "limiting", 502)
    nothing_kept(themed, home)


def test_the_marketplace_says_which_themes_carry_a_stylesheet(themed, site):
    site.listing = [
        listing("someone/plain", SHA1),
        listing("someone/styled", SHA2, theme=PACKAGE),
        listing("someone/round", SHA1, theme={**DUSK, "css": "theme.css"}),  # not a theme at all
    ]
    body = themed.get("/v1/themes/market").json()
    by_id = {t["id"]: t for t in body["themes"]}
    assert list(by_id) == ["someone/plain", "someone/styled"]
    assert by_id["someone/plain"]["has_css"] is False
    assert by_id["someone/styled"]["has_css"] is True
    assert by_id["someone/styled"]["theme"]["css"] == "theme.css"
    assert by_id["someone/styled"]["theme"]["assets"] == ["bg.png"]
