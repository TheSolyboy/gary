"""Draw the memory cloud as a picture for ``/memory-view`` in a terminal that has sixel.

Gary's own look (docs/design/STYLE.md): the warm dark background with a soft blurred orange
haze behind the cloud, the links as thin warm lines at low opacity that grow brighter where many
cross, and the memories as orange dots whose size and brightness grow with their link count,
each with a soft glow. The selected memory gets a ring and its strongest links light up, and its
panel gets a rounded frame around the text cells the panel is written in.

The picture is drawn at twice the size and scaled down, which smooths lines and dots, then cut
to a small palette for sixel. ``Painter`` puts it on the screen: the whole picture once for each
zoom, pan, filter or search, and after that only small patches where the selection was and is.
Text the terminal writes over a picture replaces it cell by cell, so the panel's text is plain
text on top, and the picture under it is erased with ECH before a patch goes in.

Only the view imports this module, so Pillow is loaded when the view opens in a terminal that
can show it, never at the prompt.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from gary.cli import sixel, theme
from gary.cli.theme import MARGIN

if TYPE_CHECKING:
    from gary.cli.memview import MemoryView, Overlay, Scene

RGB = tuple[int, int, int]
Box = tuple[int, int, int, int]  # left, top, right, bottom; right and bottom not included

BG: RGB = theme.rgb(theme.BACKGROUND)  # --bg
ORANGE: RGB = theme.rgb(theme.ORANGE)  # --o
ORANGE2: RGB = theme.rgb(theme.ORANGE2)  # --o2
DOT: RGB = theme.rgb(theme.DOT)  # the filled dot of the dot-matrix charts
HAZE_DEEP: RGB = (90, 42, 16)  # #5a2a10, STYLE.md's background
HAZE: RGB = (194, 98, 28)  # #c2621c
HAZE_HOT: RGB = (255, 154, 61)  # #ff9a3d
LINE: RGB = theme.rgb(theme.LINE)
EDGE: RGB = (255, 236, 220)  # --line2 is this at 13 %

COLOURS = 48  # the palette the picture is cut to, the fixed colours included
HAZE_COLOURS = 20  # of them for the haze
SCALE = 2  # drawn this many times larger, then scaled down
RING = 8  # pixels from the middle of the selected memory to its ring
GAP = 2  # cells: runs of patch cells closer than this on a row are sent as one
TILE = 1000  # pixels: no sixel image is sent larger than this either way (xterm's limit)
LONGEST = 200_000  # characters: a longer image is cut in two (xterm drops long strings)


def mix(a: RGB, b: RGB, t: float) -> RGB:
    t = min(max(t, 0.0), 1.0)
    return (
        round(a[0] + (b[0] - a[0]) * t),
        round(a[1] + (b[1] - a[1]) * t),
        round(a[2] + (b[2] - a[2]) * t),
    )


def dot_colour(share: float) -> RGB:
    """The same scale as the braille view: dimmed dot orange, then --o, then --o2."""
    share = min(max(share, 0.0), 1.0)
    if share < 0.6:
        return mix(mix(DOT, BG, 0.3), ORANGE, share / 0.6)
    return mix(ORANGE, ORANGE2, (share - 0.6) / 0.4)


def radius(share: float, density: float, zoom: float = 1.0) -> float:
    """A memory's dot in pixels: most small, the most linked about five times as wide (like
    the app's nodeSize), smaller in a crowded cloud."""
    t = min(max(share, 0.0), 1.0) ** 2
    size = (1.4 + 6.0 * t**1.3) * (0.72 + 0.28 * density)
    return size * min(max(zoom, 1.0), 4.0) ** 0.35


# the picture -------------------------------------------------------------------------------------


def base(scene: Scene, palette: list[RGB] | None = None) -> Image.Image:
    """The picture without a selection: haze, links, glow and dots. RGB. With the haze's
    ``palette`` the haze is dithered to it, which hides the steps between its colours.

    Everything is drawn at the picture's own size (a picture twice as big would cost four
    times the memory): the links are thin and faint enough not to need smoothing, and the
    dots are pasted from small smoothed masks."""
    w, h = scene.width, scene.height
    points = scene.points
    searching = scene.matched is not None
    matched = scene.matched or frozenset()
    image = haze(scene).resize((w, h), Image.Resampling.BICUBIC)
    if palette:
        image = image.quantize(palette=holder(palette), dither=Image.Dither.FLOYDSTEINBERG)
        image = image.convert("RGB")

    # the links; each one adds to what is under it, so they grow brighter where many cross
    draw = ImageDraw.Draw(image, "RGBA")
    alpha = round(16 + 22 * scene.density)
    if searching:
        alpha = round(alpha * 0.55)
    for a, b in scene.lines:
        (x0, y0), (x1, y1) = points[a], points[b]
        draw.line((x0, y0, x1, y1), fill=(*LINE, alpha), width=1)

    # the glow: the dots again, bigger and blurred, added as light
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    for i in scene.shown:
        if searching and i not in matched:
            continue
        share = scene.share[i]
        x, y = points[i]
        r = radius(share, scene.density, scene.zoom) * (3.2 if searching else 2.6)
        strength = (0.18 + 0.32 * share) * (0.6 + 0.4 * scene.density)
        colour = mix((0, 0, 0), dot_colour(share), strength)
        glow_draw.ellipse((x - r, y - r, x + r, y + r), fill=colour)
    image = ImageChops.add(image, glow.filter(ImageFilter.GaussianBlur(3.5)))

    # the dots, least linked first so the bright ones lie on top
    for i in scene.shown:
        share = scene.share[i]
        r = radius(share, scene.density, scene.zoom)
        colour = dot_colour(share)
        if searching:
            if i in matched:
                r *= 1.3
                colour = mix(colour, ORANGE2, 0.6)
            else:
                colour = mix(BG, colour, 0.4)
                r *= 0.8
        dot(image, points[i], r, colour)
    return image


def dot(image: Image.Image, point: tuple[float, float], r: float, colour: RGB) -> None:
    """A smooth round dot, pasted through a mask."""
    mask = _mask(round(r * 4) / 4)
    size = mask.width
    image.paste(colour, (round(point[0] - size / 2), round(point[1] - size / 2)), mask)


_MASKS: dict[float, Image.Image] = {}


def _mask(r: float) -> Image.Image:
    """A round mask of radius ``r``, drawn four times as big and scaled down for soft edges."""
    found = _MASKS.get(r)
    if found is None:
        size = int(2 * r) + 3
        big = Image.new("L", (size * 4, size * 4), 0)
        middle = size * 2
        ImageDraw.Draw(big).ellipse(
            (middle - r * 4, middle - r * 4, middle + r * 4, middle + r * 4), fill=255
        )
        found = _MASKS[r] = big.reduce(4)
    return found


HAZE_STEP = 8  # the haze is drawn this many times smaller and scaled up


def haze(scene: Scene) -> Image.Image:
    """The warm light behind the cloud: big blurred shapes, drawn small (scale it up with
    BICUBIC). It fades out before the edges, so the picture has no edge on the terminal."""
    w, h = scene.width, scene.height
    sw, sh = max(w // HAZE_STEP, 4), max(h // HAZE_STEP, 4)
    layer = Image.new("RGB", (sw, sh), BG)
    draw = ImageDraw.Draw(layer, "RGBA")
    cx, cy, rx, ry = (value / HAZE_STEP for value in scene.cloud)
    rx, ry = min(rx, sw * 1.2), min(ry, sh * 1.2)
    for (left, top, right, bottom), colour in (
        ((1.15, 1.05, 1.15, 1.05), (*HAZE_DEEP, 92)),
        ((0.6, 0.55, 0.3, 0.35), (*HAZE, 44)),
        ((0.25, 0.3, 0.1, 0.1), (*HAZE_HOT, 18)),
    ):
        shape = (cx - rx * left, cy - ry * top, cx + rx * right, cy + ry * bottom)
        draw.ellipse(shape, fill=colour)
    layer = layer.filter(ImageFilter.GaussianBlur(max(min(sw, sh) / 8, 1.5)))
    fade = max(min(sw, sh) / 10, 1.0)
    mask = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(mask).rectangle((fade, fade, sw - 1 - fade, sh - 1 - fade), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(fade / 1.5))
    return Image.composite(layer, Image.new("RGB", (sw, sh), BG), mask)


def ramp(layer: Image.Image, most: int) -> list[RGB]:
    """The colours of the haze at the precision sixel has (whole percents), darkest first. A
    palette needs them, or the soft haze comes out in rings."""
    big = layer.resize((layer.width * 2, layer.height * 2), Image.Resampling.BICUBIC)
    colours = big.getcolors(big.width * big.height) or []
    found = sorted({percent(colour) for _count, colour in colours}, key=sum)  # type: ignore[arg-type]
    if len(found) > most:
        found = [found[round(i * (len(found) - 1) / (most - 1))] for i in range(most)]
    return found


def percent(colour: RGB) -> RGB:
    """A colour as sixel shows it: each channel in whole percents."""
    r, g, b = (round(round(v * 100 / 255) * 255 / 100) for v in colour)
    return r, g, b


class Picture:
    """One state of the cloud as a picture and its palette, with the selection drawn on demand."""

    def __init__(self, scene: Scene, panel: RGB, border: RGB) -> None:
        self.scene = scene
        self.key = scene.key
        self.panel, self.border = panel, border
        steps = ramp(haze(scene), HAZE_COLOURS)
        self.rgb = base(scene, steps)
        fixed = [BG, ORANGE2, ORANGE, panel, border, *(dot_colour(s) for s in (0.0, 0.3, 0.6, 0.8))]
        fixed += steps
        sample = self.rgb.reduce(4) if min(self.rgb.size) >= 64 else self.rgb
        self.palette = palette_of(sample, fixed)
        self.colours = colours_of(self.palette)

    def frame(self, overlay: Overlay | None, cell: tuple[int, int]) -> Image.Image:
        """The picture with the selection on it."""
        image = self.rgb.copy()
        if overlay is None:
            return image
        scene = self.scene
        x, y = overlay.point
        draw = ImageDraw.Draw(image, "RGBA")
        for x1, y1 in overlay.links:
            draw.line((x, y, x1, y1), fill=(*ORANGE2, 120), width=1)
        reach = RING + 3
        box = _clip((int(x - reach), int(y - reach), int(x + reach) + 2, int(y + reach) + 2), image)
        if box is not None:
            k = SCALE
            patch = image.crop(box).resize(((box[2] - box[0]) * k, (box[3] - box[1]) * k))
            d = ImageDraw.Draw(patch)
            px, py = (x - box[0]) * k, (y - box[1]) * k
            r = (radius(overlay.share, scene.density, scene.zoom) * 1.2 + 0.5) * k
            d.ellipse((px - r, py - r, px + r, py + r), fill=ORANGE2)
            ring = RING * k
            d.ellipse((px - ring, py - ring, px + ring, py + ring), outline=ORANGE2, width=3)
            image.paste(patch.reduce(k), box[:2])
        tip = overlay.tip
        if tip is not None:
            cw, ch = cell
            columns, rows = tip.rows[0].width, len(tip.rows)
            frame = (
                (tip.left - 1) * cw + cw * 0.3,
                (tip.top - 1) * ch + ch * 0.45,
                (tip.left + columns + 1) * cw - cw * 0.3,
                (tip.top + rows + 1) * ch - ch * 0.45,
            )
            outer = _clip(
                (
                    (tip.left - 1) * cw,
                    (tip.top - 1) * ch,
                    (tip.left + columns + 1) * cw,
                    (tip.top + rows + 1) * ch,
                ),
                image,
            )
            if outer is not None:
                k = SCALE
                wide, high = (outer[2] - outer[0]) * k, (outer[3] - outer[1]) * k
                patch = image.crop(outer).resize((wide, high))
                ImageDraw.Draw(patch).rounded_rectangle(
                    tuple((v - outer[i % 2]) * k for i, v in enumerate(frame)),  # type: ignore[arg-type]
                    radius=7 * k,
                    fill=self.panel,
                    outline=self.border,
                    width=k,
                )
                image.paste(patch.reduce(k), outer[:2])
        return image

    def sixel(self, image: Image.Image, box: Box | None = None) -> str:
        """The image, or the part of it in ``box``, as sixel. The background is left out, so
        the terminal's own background shows there."""
        if box is not None:
            image = image.crop(box)
        cut = image.quantize(palette=self.palette, dither=Image.Dither.NONE)
        return sixel.encode(cut.width, cut.height, cut.tobytes(), self.colours, transparent=0)


def _clip(box: tuple[float, float, float, float], image: Image.Image) -> Box | None:
    left, top = max(int(box[0]), 0), max(int(box[1]), 0)
    right, bottom = min(int(box[2]), image.width), min(int(box[3]), image.height)
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


# palette -----------------------------------------------------------------------------------------


def palette_of(image: Image.Image, fixed: Iterable[RGB]) -> Image.Image:
    """A palette for this picture: ``fixed`` colours first (the background, the ring, the panel),
    which must come out exactly, then the picture's own. A P image holding just the palette."""
    first = list(dict.fromkeys(fixed))
    own = image.quantize(COLOURS - len(first), method=Image.Quantize.MEDIANCUT)
    flat = (own.getpalette() or [])[: 3 * (COLOURS - len(first))]
    return holder(first + [tuple(flat[i : i + 3]) for i in range(0, len(flat), 3)])  # type: ignore[misc]


def holder(colours: list[RGB]) -> Image.Image:
    """A P image that holds just a palette, for ``Image.quantize``."""
    flat = [v for colour in colours for v in colour]
    image = Image.new("P", (1, 1))
    image.putpalette(flat + [0] * (768 - len(flat)))
    return image


def colours_of(palette: Image.Image) -> list[RGB]:
    flat = palette.getpalette() or []
    return [(flat[i], flat[i + 1], flat[i + 2]) for i in range(0, min(len(flat), 3 * COLOURS), 3)]


# what the selection covers -----------------------------------------------------------------------

Cell = tuple[int, int]  # column, row on the canvas


def overlay_cells(overlay: Overlay | None, cell: tuple[int, int], size: Cell) -> set[Cell]:
    """The canvas cells the selection draws on: ring, links and the panel with its frame."""
    if overlay is None:
        return set()
    cw, ch = cell
    columns, rows = size
    out: set[Cell] = set()
    x, y = overlay.point
    reach = RING + 4
    for column in range(int((x - reach) // cw), int((x + reach) // cw) + 1):
        for row in range(int((y - reach) // ch), int((y + reach) // ch) + 1):
            out.add((column, row))
    for x1, y1 in overlay.links:
        out.update(line_cells((x, y), (x1, y1), cell))
    tip = overlay.tip
    if tip is not None:
        for row in range(tip.top - 1, tip.top + len(tip.rows) + 1):
            for column in range(tip.left - 1, tip.left + tip.rows[0].width + 1):
                out.add((column, row))
    return {(c, r) for c, r in out if 0 <= c < columns and 0 <= r < rows}


def line_cells(a: tuple[float, float], b: tuple[float, float], cell: tuple[int, int]) -> set[Cell]:
    """Every cell a line from ``a`` to ``b`` touches, with two pixels to spare: per row of
    cells, the line's span across that row."""
    cw, ch = cell
    (x0, y0), (x1, y1) = a, b
    if y0 > y1:
        x0, y0, x1, y1 = x1, y1, x0, y0
    spare = 2.0
    out: set[Cell] = set()
    for row in range(int((y0 - spare) // ch), int((y1 + spare) // ch) + 1):
        top, bottom = max(row * ch - spare, y0), min((row + 1) * ch + spare, y1)
        if y1 > y0:
            xa = x0 + (x1 - x0) * (top - y0) / (y1 - y0)
            xb = x0 + (x1 - x0) * (bottom - y0) / (y1 - y0)
        else:
            xa, xb = x0, x1
        left, right = min(xa, xb) - spare, max(xa, xb) + spare
        for column in range(int(left // cw), int(right // cw) + 1):
            out.add((column, row))
    return out


def tip_cells(overlay: Overlay | None) -> set[Cell]:
    """The cells the panel's text is written in: no picture is needed under them."""
    if overlay is None or overlay.tip is None:
        return set()
    tip = overlay.tip
    return {
        (column, row)
        for row in range(tip.top, tip.top + len(tip.rows))
        for column in range(tip.left, tip.left + tip.rows[0].width)
    }


def tiles(box: Box, cell: tuple[int, int], most: int = TILE) -> list[Box]:
    """A rectangle of cells cut into rectangles no bigger than ``most`` pixels either way.
    Some terminals drop a sixel image that is larger than they allow."""
    x0, y0, x1, y1 = box
    across = max(most // cell[0], 1)
    down = max(most // cell[1], 1)
    return [
        (left, top, min(left + across, x1), min(top + down, y1))
        for top in range(y0, y1, down)
        for left in range(x0, x1, across)
    ]


def rects(cells: set[Cell], gap: int = GAP) -> list[Box]:
    """Cells as few rectangles of whole cells: runs on each row, joined across the gaps
    shorter than ``gap``, then stacked when rows have the same run. Right and bottom are
    not included."""
    rows: dict[int, list[int]] = {}
    for column, row in cells:
        rows.setdefault(row, []).append(column)
    runs: list[Box] = []
    for row in sorted(rows):
        columns = sorted(rows[row])
        start = last = columns[0]
        for column in columns[1:]:
            if column - last > gap + 1:
                runs.append((start, row, last + 1, row + 1))
                start = column
            last = column
        runs.append((start, row, last + 1, row + 1))
    out: list[Box] = []
    open_: dict[tuple[int, int], int] = {}  # (left, right) -> index in out, ending on last row
    for left, top, right, bottom in runs:
        found = open_.get((left, right))
        if found is not None and out[found][3] == top:
            box = out[found]
            out[found] = (box[0], box[1], box[2], bottom)
        else:
            open_[(left, right)] = len(out)
            out.append((left, top, right, bottom))
    return out


# the terminal ------------------------------------------------------------------------------------

SAVE, RESTORE, RESET = "\x1b7", "\x1b8", "\x1b[0m"


def at(column: int, row: int) -> str:
    """Move to a window cell, both from 0."""
    return f"\x1b[{row + 1};{column + 1}H"


def erase(box: Box, column: int, row: int) -> str:
    """Erase a rectangle of canvas cells (and the picture in them) with ECH, row by row.
    ``column`` and ``row`` are where the canvas starts in the window."""
    left, top, right, bottom = box
    return "".join(at(column + left, row + y) + f"\x1b[{right - left}X" for y in range(top, bottom))


class Painter:
    """Keeps the picture on the screen in step with the view, around prompt_toolkit's drawing.

    prompt_toolkit draws the text; the canvas rows are empty to it, so it never writes there
    after the first time. ``after`` then puts the picture (or the patches) and the panel's text
    on top. ``before`` erases the picture before the view turns to text there (the detail, a
    message). When prompt_toolkit erases the screen itself (a resize, the first draw, closing),
    ``erased`` hears it through ``watch`` and the next ``after`` draws it all again.
    """

    def __init__(self, view: MemoryView, output: Any, depth: str) -> None:
        self.view = view
        self.output = output
        self.depth = depth
        panel = theme.shown(theme.PANEL2, depth)
        self.panel = theme.rgb(panel)
        self.border = theme.rgb(theme.shown(theme.blend(panel, "#ffecdc", 0.13), depth))
        self.picture: Picture | None = None
        self.area: Box | None = None  # canvas cells the picture covers on the screen
        self.cells: set[Cell] = set()  # canvas cells the selection covers on the screen
        self.shown: tuple[Any, ...] | None = None  # the selection on the screen
        self.log: list[tuple[str, float, int]] = []  # (what, seconds, characters written)
        self._watched: Any = None

    def watch(self, output: Any) -> None:
        """Hear when prompt_toolkit erases the screen, which takes the picture with it. The
        output outlives the view (the chat's terminal), so ``release`` must undo this."""
        self._watched = output
        for name in ("erase_down", "erase_screen"):
            original: Callable[..., Any] = getattr(output, name)

            def erased(*args: Any, _original: Callable[..., Any] = original, **kw: Any) -> Any:
                self.erased()
                return _original(*args, **kw)

            setattr(output, name, erased)

    def release(self) -> None:
        """Stop listening to the output, and let go of the picture."""
        output, self._watched = self._watched, None
        if output is not None:
            for name in ("erase_down", "erase_screen"):
                with contextlib.suppress(AttributeError):
                    delattr(output, name)  # the class's own method shows through again
        self.picture = None

    def erased(self) -> None:
        self.area = None
        self.cells = set()
        self.shown = None

    def _origin(self) -> tuple[int, int]:
        from gary.cli.memview import HEAD_ROWS

        return MARGIN, HEAD_ROWS

    def before(self) -> None:
        if self.area is not None and self.view.picture() is None:
            self._send(erase(self.area, *self._origin()))
            self.erased()

    def after(self) -> None:
        started = time.perf_counter()
        view = self.view
        scene = view.picture()
        cell = view.cell
        if scene is None or cell is None:
            return
        made = ""
        if self.picture is None or self.picture.key != scene.key:
            self.picture = Picture(scene, self.panel, self.border)
            made = "+draw"
        picture = self.picture
        overlay = view.overlay()
        key = overlay.key() if overlay is not None else None
        column, row = self._origin()
        size = (scene.width // cell[0], scene.height // cell[1])
        out = []
        if self.area is None or made:
            what = "full" + made
            if self.area is not None:
                out.append(erase(self.area, column, row))
            image = picture.frame(overlay, cell)
            for box in tiles((0, 0, *size), cell):
                out += self._pieces(picture, image, box, cell)
            self.area = (0, 0, *size)
            self.cells = overlay_cells(overlay, cell, size)
        elif key != self.shown:
            what = "patch"
            new = overlay_cells(overlay, cell, size)
            dirty = (self.cells | new) - tip_cells(overlay)
            image = picture.frame(overlay, cell)
            for box in (piece for whole in rects(dirty) for piece in tiles(whole, cell)):
                out.append(erase(box, column, row))
                out += self._pieces(picture, image, box, cell)
            self.cells = new
        else:
            return
        if overlay is not None and overlay.tip is not None:
            tip = overlay.tip
            for index, line in enumerate(tip.rows):
                out.append(at(column + tip.left, row + tip.top + index) + line.ansi(self.depth))
        self.shown = key
        written = self._send("".join(out))
        self.log.append((what, time.perf_counter() - started, written))

    def _pieces(
        self, picture: Picture, image: Image.Image, box: Box, cell: tuple[int, int]
    ) -> list[str]:
        """The part of the picture in ``box`` (canvas cells) as sixel at its place, cut in two
        rows of cells at a time until no piece is longer than ``LONGEST``."""
        column, row = self._origin()
        left, top, right, bottom = box
        cw, ch = cell
        # a full picture comes to about 0.6 characters a pixel: cut before, not after, if it can
        big = (right - left) * cw * (bottom - top) * ch > LONGEST / 0.7
        if not big or bottom - top < 2:
            text = picture.sixel(image, (left * cw, top * ch, right * cw, bottom * ch))
            if len(text) <= LONGEST or bottom - top < 2:
                return [at(column + left, row + top) + text]
        middle = (top + bottom) // 2
        return [
            *self._pieces(picture, image, (left, top, right, middle), cell),
            *self._pieces(picture, image, (left, middle, right, bottom), cell),
        ]

    def _send(self, text: str) -> int:
        if not text:
            return 0
        body = SAVE + RESET + text + RESET + RESTORE
        self.output.write_raw(body)
        self.output.flush()
        return len(body)
