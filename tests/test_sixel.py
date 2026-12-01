"""The sixel picture of /memory-view: the encoder, the terminal's answers, the choice between
picture and text, the palette, and how the picture is kept on the screen and cleared."""

from __future__ import annotations

import random
import re

from gary.cli import memdraw, memview, sixel, theme
from gary.cli.memview import HEAD_ROWS, MemoryView
from gary.cli.theme import MARGIN
from tests.sixel_decode import decode
from tests.test_memview import STATS, FakeSource

# the encoder --------------------------------------------------------------------------------------


def roundtrip(width: int, height: int, pixels: bytes, palette: list, transparent: int | None):
    text = sixel.encode(width, height, pixels, palette, transparent)
    assert text.startswith("\x1bP") and text.endswith("\x1b\\")
    w, h, got = decode(text)
    assert (w, h) == (width, height)
    for y in range(height):
        for x in range(width):
            index = pixels[y * width + x]
            if index == transparent:
                assert (x, y) not in got  # left for the terminal's background
            else:
                assert got[(x, y)] == memdraw.percent(palette[index]), (x, y)
    assert not [p for p in got if not (0 <= p[0] < width and 0 <= p[1] < height)]
    return text


def test_the_encoder_round_trips_through_a_decoder():
    rng = random.Random(7)
    palette = [(13, 10, 8), (242, 144, 43), (255, 179, 92), (90, 42, 16), (1, 2, 3), (200, 0, 9)]
    for width, height in ((1, 1), (7, 6), (13, 5), (31, 13), (64, 20)):
        pixels = bytes(rng.randrange(len(palette)) for _ in range(width * height))
        roundtrip(width, height, pixels, palette, transparent=0)
        roundtrip(width, height, pixels, palette, transparent=None)


def test_long_runs_are_compressed_and_empty_colours_left_out():
    width, height = 200, 12
    pixels = bytearray(width * height)  # all background
    for y in range(6, 12):
        for x in range(40, 160):
            pixels[y * width + x] = 1  # a block as high as a band
    text = roundtrip(width, height, bytes(pixels), [(0, 0, 0), (255, 179, 92), (9, 9, 9)], 0)
    assert "!120~" in text and "!40?" in text  # the block and the space before it as repeats
    assert "#2" not in text  # a colour that is not in the picture is not defined
    assert len(text) < 80
    assert sixel.encode(0, 5, b"", [(0, 0, 0)]) == ""


def test_the_picture_has_square_pixels_and_keeps_its_background():
    text = sixel.encode(3, 2, bytes(6), [(0, 0, 0)], None)
    assert text.startswith('\x1bP9;1;0q"1;1;3;2')  # 1:1 pixels, unset pixels left alone


# what the terminal says ---------------------------------------------------------------------------


def test_the_answers_to_da1_and_the_cell_size_are_read():
    xterm = "\x1b[6;19;9t\x1b[4;570;900t\x1b[?63;1;2;4;6;9;15;16;22;28c"
    assert sixel.parse(xterm) == sixel.Probe(True, (9, 19))
    windows = "\x1b[6;20;10t\x1b[?61;4;6;7;14;21;22;23;24;28;32;42c"
    assert sixel.parse(windows) == sixel.Probe(True, (10, 20))
    no_sixel = "\x1b[?62;1;6;9;22c"  # a terminal that answers DA1 but has no 4, and no size
    assert sixel.parse(no_sixel, 100, 30) == sixel.Probe(False, None)
    tmux = "\x1b[?1;2c"
    assert sixel.parse(tmux).sixel is False
    area_only = "\x1b[4;570;900t\x1b[?63;4c"  # the text area, but not the cell
    assert sixel.parse(area_only, 100, 30) == sixel.Probe(True, (9, 19))
    assert sixel.parse("") == sixel.Probe(None, None)
    assert sixel.parse("\x1b[6;0;0t\x1b[?14c").cell is None  # 14 is not 4


def test_the_choice_between_picture_and_text():
    yes, no = sixel.Probe(True, (9, 19)), sixel.Probe(False, None)
    env = {"TERM": "xterm-256color"}
    assert sixel.choose("auto", env, yes) == sixel.SIXEL
    assert sixel.choose("auto", env, no) == sixel.TEXT
    assert sixel.choose("auto", env, None) == sixel.TEXT  # the terminal did not answer
    assert sixel.choose("text", env, yes) == sixel.TEXT
    assert sixel.choose("sixel", env, no) == sixel.SIXEL
    for term in ("dumb", "linux", ""):
        assert sixel.choose("auto", {"TERM": term}, yes) == sixel.TEXT
        assert not sixel.should_ask({"TERM": term})
    assert sixel.should_ask({"TERM": "tmux-256color"})  # tmux answers for itself


def test_the_view_asks_only_a_real_terminal_and_only_until_it_stays_silent(monkeypatch):
    asked: list[int] = []
    replies = iter(["\x1b[6;20;10t\x1b[?61;4c", ""])

    def ask(fd_in: int, fd_out: int, timeout: float = 1.0) -> str:
        asked.append(fd_in)
        return next(replies)

    monkeypatch.setattr(memview, "_answered", None)
    monkeypatch.setattr(sixel, "ask", ask)
    monkeypatch.setattr(memview.os, "isatty", lambda fd: True)
    monkeypatch.setattr(
        memview.os, "get_terminal_size", lambda fd: memview.os.terminal_size((100, 30))
    )
    monkeypatch.setattr(memview.sys.stdin, "fileno", lambda: 0, raising=False)
    monkeypatch.setattr(memview.sys.stdout, "fileno", lambda: 1, raising=False)
    env = {"TERM": "xterm-256color"}
    assert memview.picture_cell("text", env) is None and not asked
    assert memview.picture_cell("auto", env) == (10, 20)
    assert memview.picture_cell("auto", env) is None  # no answer this time: text
    assert memview.picture_cell("auto", env) is None and len(asked) == 2  # and not asked again
    monkeypatch.setattr(sixel, "window_cell", lambda fd, c, r: None)
    assert memview.picture_cell("sixel", env) == sixel.DEFAULT_CELL  # forced, with a guess
    monkeypatch.setattr(memview.os, "isatty", lambda fd: False)
    monkeypatch.setattr(memview, "_answered", None)
    assert memview.picture_cell("sixel", env) is None  # not a terminal: never a picture


# the picture -------------------------------------------------------------------------------------


async def picture_view(count: int = 40, size: tuple[int, int] = (100, 30)) -> MemoryView:
    view = MemoryView(FakeSource(count), "s1", STATS)
    view.cell = (9, 19)
    assert await view.load()
    view.render(*size)
    return view


async def test_the_picture_view_leaves_the_canvas_to_the_picture():
    view = await picture_view()
    rows = view.render(100, 30)
    canvas = [row.plain() for row in rows[HEAD_ROWS:-2]]
    assert not any(line.strip() for line in canvas)  # no braille, no dots: the picture is on top
    scene = view.picture()
    assert scene is not None and (scene.width, scene.height) == (96 * 9, 25 * 19)
    assert len(scene.shown) == 40 and scene.lines
    assert f"{len(scene.lines)} links" in rows[-1].plain()
    view.arrow(1, 0)
    overlay = view.overlay()
    assert overlay is not None and overlay.tip is not None
    tip = overlay.tip
    columns, canvas_rows = view.canvas_size()
    # the panel and a cell all round it for its frame stay on the canvas
    assert tip.left >= 1 and tip.left + tip.rows[0].width + 1 <= columns
    assert tip.top >= 1 and tip.top + len(tip.rows) + 1 <= canvas_rows
    view.enter()
    assert view.picture() is None  # the detail is text


async def test_clicks_land_on_pixels_in_the_picture():
    view = await picture_view()
    x, y = view.positions()[3]
    view.click(MARGIN + int(x // 9), HEAD_ROWS + int(y // 19))
    assert view.selected == 3 or view.positions()[view.selected] != (x, y)
    assert view.cell_to_dot(MARGIN, HEAD_ROWS) == (4.5, 9.5)


async def test_the_palette_keeps_the_fixed_colours_exact():
    view = await picture_view()
    picture = memdraw.Picture(view.picture(), (37, 31, 26), (59, 52, 47))
    colours = picture.colours
    assert len(colours) <= memdraw.COLOURS
    assert colours[0] == memdraw.BG  # the background is index 0, left out of the sixel
    assert {memdraw.ORANGE2, memdraw.ORANGE, (37, 31, 26), (59, 52, 47)} <= set(colours[:9])
    steps = memdraw.ramp(memdraw.haze(view.picture()), memdraw.HAZE_COLOURS)
    assert steps == sorted(steps, key=sum) and all(memdraw.percent(c) == c for c in steps)
    assert len(steps) <= memdraw.HAZE_COLOURS


async def test_the_selection_changes_only_the_cells_it_covers():
    from PIL import ImageChops

    view = await picture_view()
    picture = memdraw.Picture(view.picture(), (37, 31, 26), (59, 52, 47))
    plain = picture.frame(None, view.cell)
    for dx, dy in ((1, 0), (0, 1), (1, 0), (-1, 0), (0, -1), (0, 1), (1, 0), (0, 1)):
        view.arrow(dx, dy)
        overlay = view.overlay()
        changed = ImageChops.difference(plain, picture.frame(overlay, view.cell)).convert("L")
        assert changed.getbbox() is not None
        cells = memdraw.overlay_cells(overlay, view.cell, view.canvas_size())
        width = changed.width
        data = changed.tobytes()
        stray = [(at % width, at // width) for at, value in enumerate(data) if value]
        assert all((x // 9, y // 19) in cells for x, y in stray)


def test_cells_become_few_rectangles_and_big_ones_are_cut():
    cells = {(c, 2) for c in range(3, 9)} | {(c, 3) for c in range(3, 9)} | {(20, 2), (22, 2)}
    assert memdraw.rects(cells) == [(3, 2, 9, 4), (20, 2, 23, 3)]
    assert memdraw.rects({(0, 0), (9, 0)}) == [(0, 0, 1, 1), (9, 0, 10, 1)]
    assert memdraw.rects(set()) == []
    pieces = memdraw.tiles((0, 0, 146, 35), (9, 19))
    assert all(
        (r - x) * 9 <= memdraw.TILE and (b - y) * 19 <= memdraw.TILE for x, y, r, b in pieces
    )
    covered = {(c, r) for x, y, r2, b in pieces for c in range(x, r2) for r in range(y, b)}
    assert len(covered) == 146 * 35


# on the screen -----------------------------------------------------------------------------------


class Output:
    """Records what is written, and erases like prompt_toolkit's output does."""

    def __init__(self) -> None:
        self.text = ""

    def write_raw(self, text: str) -> None:
        self.text += text

    def flush(self) -> None:
        pass

    def erase_down(self) -> None:
        self.text += "\x1b[J"

    def erase_screen(self) -> None:
        self.text += "\x1b[2J"

    def take(self) -> str:
        out, self.text = self.text, ""
        return out


def images(text: str) -> list[tuple[int, int, int, int]]:
    """Every sixel image written: where (column, row, from 0) and its size in pixels."""
    found = []
    for match in re.finditer(r"\x1b\[(\d+);(\d+)H\x1bP9;1;0q\"1;1;(\d+);(\d+)", text):
        row, column, width, height = (int(v) for v in match.groups())
        found.append((column - 1, row - 1, width, height))
    return found


async def test_the_painter_draws_once_patches_the_selection_and_clears_for_text(monkeypatch):
    monkeypatch.setattr(memdraw, "LONGEST", 10**9)  # one image for the whole canvas
    view = await picture_view(60)
    output = Output()
    painter = memdraw.Painter(view, output, theme.TRUECOLOR)
    painter.watch(output)
    painter.after()
    first = output.take()
    assert first.startswith(memdraw.SAVE) and first.endswith(memdraw.RESTORE)
    assert images(first) == [(MARGIN, HEAD_ROWS, 96 * 9, 25 * 19)]  # the whole canvas, once
    painter.after()
    assert output.take() == ""  # nothing changed, nothing sent

    view.arrow(1, 0)
    view.render(100, 30)
    painter.after()
    patch = output.take()
    drawn = images(patch)
    assert drawn and all(w < 96 * 9 or h < 25 * 19 for _c, _r, w, h in drawn)  # patches only
    assert "\x1b[" in patch and re.search(r"\x1b\[\d+X", patch)  # cells erased before
    tip = view.overlay().tip
    text = tip.rows[1].plain().strip()
    assert text and text in re.sub(r"\x1b\[[0-9;]*m", "", patch)  # the panel's text on top
    assert patch.rindex("\x1b\\") < patch.index(text[:10])  # after the pictures
    for column, row, w, h in drawn:  # every patch is whole cells inside the canvas
        assert w % 9 == 0 and h % 19 == 0
        assert column >= MARGIN and row >= HEAD_ROWS
        assert column - MARGIN + w // 9 <= 96 and row - HEAD_ROWS + h // 19 <= 25

    view.enter()  # the detail is text: the picture is erased before it is drawn
    painter.before()
    cleared = output.take()
    assert len(re.findall(r"\x1b\[96X", cleared)) == 25 and painter.area is None
    painter.after()
    assert output.take() == ""

    view.escape()
    view.render(100, 30)
    painter.after()
    assert len(images(output.take())) == 1  # back to the cloud: all of it again

    output.erase_down()  # prompt_toolkit erased the screen (a resize, the first draw)
    assert painter.area is None
    painter.after()
    assert len(images(output.take())) == 1

    painter.release()  # the view closed: the chat's output is as it was, the picture let go
    assert "erase_down" not in vars(output) and painter.picture is None


async def test_a_big_window_sends_the_picture_in_tiles(monkeypatch):
    monkeypatch.setattr(memdraw, "LONGEST", 10**9)
    view = await picture_view(60, (150, 40))
    output = Output()
    painter = memdraw.Painter(view, output, theme.TRUECOLOR)
    painter.after()
    drawn = images(output.take())
    assert len(drawn) == 2 and all(w <= 1000 and h <= 1000 for _c, _r, w, h in drawn)
    assert sum(w for _c, _r, w, _h in drawn) == 146 * 9


async def test_a_long_image_is_cut_into_shorter_ones(monkeypatch):
    view = await picture_view(60)
    output = Output()
    painter = memdraw.Painter(view, output, theme.TRUECOLOR)
    monkeypatch.setattr(memdraw, "LONGEST", 20_000)
    painter.after()
    drawn = images(output.take())
    assert len(drawn) > 2  # cut by rows of cells
    assert sum(h for _c, _r, _w, h in drawn) == 25 * 19 and all(w == 96 * 9 for *_, w, _h in drawn)
    rows = sorted(r for _c, r, _w, _h in drawn)
    assert rows[0] == HEAD_ROWS


async def test_a_256_colour_terminal_gets_a_panel_it_can_show():
    view = await picture_view()
    painter = memdraw.Painter(view, Output(), theme.COLORS_256)
    shown = theme.shown(theme.PANEL2, theme.COLORS_256)
    assert painter.panel == theme.rgb(shown) and shown != theme.PANEL2
    assert theme.shown(theme.PANEL2, theme.TRUECOLOR) == theme.PANEL2
    assert theme.nearest_256(shown) == theme.nearest_256(theme.PANEL2)
