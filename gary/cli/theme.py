"""How Gary looks in a terminal: the colours of docs/design/STYLE.md and the rows of the chat.

A ``Row`` is one terminal line as a list of cells, each with a character, a colour, a background
and bold. The functions below lay out the header, a tool call, the menu and the status line on
such rows, and a row can be written as ANSI escape codes or handed to prompt_toolkit. Nothing
here touches the terminal, so the layout can be tested as plain text.

The look is idea 1, "Rolig", from docs/design/terminal: the conversation at full width with no
frames, and one status line under the prompt.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache

from gary.cli.commands import AGENT, COMMAND, EFFORT, HEADING, KEY, MODEL, NO_KEY, SUBSCRIPTION
from gary.cli.commands import Row as MenuRow
from gary.strings import t

BACKGROUND = "#0d0a08"  # only to mix tints from; the terminal keeps its own background
ORANGE, ORANGE2 = "#f2902b", "#ffb35c"
MUTED, DIM = "#9a9089", "#6d655f"
GREEN, RED, INK = "#5bd68a", "#e8705f", "#1a1006"
PURPLE = "#8f78f0"
DOT, NO_DOT = "#b9671f", "#231f1d"

# The memory view (/memory-view): links are this warm line colour at low opacity.
LINE = "#f2a05a"

SPINNER = "◐◓◑◒"
CURSOR_BAR = "▌"
MARGIN = 2  # empty columns on each side
INDENT = 4  # where text starts


def _rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


rgb = _rgb


def blend(base: str, over: str, alpha: float) -> str:
    """``over`` laid on ``base`` with the given opacity. This is how the tints are made."""
    a, b = _rgb(base), _rgb(over)
    return "#" + "".join(f"{round(x + (y - x) * alpha):02x}" for x, y in zip(a, b, strict=True))


PANEL = blend(BACKGROUND, "#ffdcc0", 0.055)  # a surface lifted a little from the background
PANEL2 = blend(BACKGROUND, "#ffdcc0", 0.10)


@dataclass(frozen=True, slots=True)
class Style:
    fg: str | None = None  # None is the terminal's own text colour
    bg: str | None = None
    bold: bool = False


_LOOKS: dict[str, dict[str, object]] = {
    "m": {"fg": MUTED},
    "d": {"fg": DIM},
    "o": {"fg": ORANGE},
    "o2": {"fg": ORANGE2},
    "ok": {"fg": GREEN},
    "err": {"fg": RED},
    "b": {"bold": True},
    "logo": {"fg": INK, "bg": ORANGE},
    "chip_o": {"fg": ORANGE2, "bg": blend(BACKGROUND, ORANGE, 0.20)},
    "chip": {"fg": MUTED, "bg": PANEL2},
    "chip_l": {"fg": MUTED, "bg": blend(PANEL2, "#ffdcc0", 0.08)},  # a chip on a panel
    "chip_p": {"fg": blend(PURPLE, "#ffffff", 0.25), "bg": blend(BACKGROUND, PURPLE, 0.20)},
    "key": {"bg": PANEL2},
    "panel": {"bg": PANEL},
    "dot": {"fg": DOT},
    "nodot": {"fg": NO_DOT},
}


PLAIN = Style()


@cache
def on(style: Style, background: str | None) -> Style:
    """The same style on another background."""
    return Style(style.fg, background, style.bold)


@cache
def look(names: str) -> Style:
    """A style from short names, as in ``look("o2 b")`` for bright orange and bold."""
    values: dict[str, object] = {}
    for name in names.split():
        values.update(_LOOKS[name])
    return Style(**values)  # type: ignore[arg-type]


def cell_width(ch: str) -> int:
    """How many terminal cells a character takes: 0, 1 or 2."""
    if " " <= ch <= "~":
        return 1
    return _cell_width(ch)


@cache
def _cell_width(ch: str) -> int:
    if unicodedata.combining(ch) or ch in "​‍︎️":
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def text_width(text: str) -> int:
    return sum(cell_width(ch) for ch in text)


def clip(text: str, room: int) -> str:
    """The text cut to fit in ``room`` cells, with an ellipsis when something was cut."""
    if text_width(text) <= room:
        return text
    out, used = "", 0
    for ch in text:
        used += cell_width(ch)
        if used > room - 1:
            break
        out += ch
    return out + "…" if room > 0 else ""


def wrap(text: str, columns: int) -> list[str]:
    """Greedy word wrap by cell width. A word longer than the line is split."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split(" "):
            while text_width(word) > columns:
                room = columns - text_width(line) - (1 if line else 0)
                if room < 1:
                    lines.append(line)
                    line, room = "", columns
                head = ""
                for ch in word:
                    if text_width(head + ch) > room:
                        break
                    head += ch
                lines.append((line + " " if line else "") + head)
                line, word = "", word[len(head) :]
            if line and text_width(line) + 1 + text_width(word) > columns:
                lines.append(line)
                line = word
            else:
                line = f"{line} {word}" if line else word
        lines.append(line)
    return lines


# colour depth ------------------------------------------------------------------------------------

TRUECOLOR, COLORS_256 = "24bit", "256"
RESET = "\x1b[0m"


def color_depth(env: Mapping[str, str]) -> str:
    """24-bit colour when the terminal says it has it, and the 256 colours otherwise.

    Over SSH the terminal's ``COLORTERM`` is usually not passed on. Set ``COLORTERM=truecolor``
    in the remote shell to get the same colours there.
    """
    if env.get("COLORTERM", "").lower() in ("truecolor", "24bit") or env.get("WT_SESSION"):
        return TRUECOLOR
    return TRUECOLOR if "direct" in env.get("TERM", "") else COLORS_256


@cache
def nearest_256(colour: str) -> int:
    """The closest of the 256 terminal colours: the 6x6x6 cube or the grey ramp."""
    r, g, b = _rgb(colour)
    steps = (0, 95, 135, 175, 215, 255)

    def level(value: int) -> int:
        return min(range(6), key=lambda i: abs(steps[i] - value))

    cube = (level(r), level(g), level(b))
    cube_rgb = tuple(steps[i] for i in cube)
    grey = min(range(24), key=lambda i: abs(8 + 10 * i - (r + g + b) // 3))
    grey_rgb = (8 + 10 * grey,) * 3

    def distance(other: tuple[int, ...]) -> int:
        return sum((x - y) ** 2 for x, y in zip((r, g, b), other, strict=True))

    if distance(grey_rgb) < distance(cube_rgb):
        return 232 + grey
    return 16 + 36 * cube[0] + 6 * cube[1] + cube[2]


def shown(colour: str, depth: str) -> str:
    """The colour the terminal really shows for ``colour`` at this depth. A picture drawn next
    to text needs it, or a 256-colour panel would not match the panel in the picture."""
    if depth == TRUECOLOR:
        return colour
    index = nearest_256(colour)
    if index >= 232:
        level = 8 + 10 * (index - 232)
        return f"#{level:02x}{level:02x}{level:02x}"
    steps = (0, 95, 135, 175, 215, 255)
    index -= 16
    r, g, b = steps[index // 36], steps[index // 6 % 6], steps[index % 6]
    return f"#{r:02x}{g:02x}{b:02x}"


@cache
def sgr(style: Style, depth: str) -> str:
    """The escape code that turns a style on, from a clean slate."""
    codes = ["0", "1"] if style.bold else ["0"]
    for base, colour in ((38, style.fg), (48, style.bg)):
        if colour is None:
            continue
        if depth == TRUECOLOR:
            codes.append("{};2;{};{};{}".format(base, *_rgb(colour)))
        else:
            codes.append(f"{base};5;{nearest_256(colour)}")
    return f"\x1b[{';'.join(codes)}m"


# rows --------------------------------------------------------------------------------------------


class Row:
    """One line of the terminal, ``width`` cells wide."""

    def __init__(self, width: int) -> None:
        self.width = width
        self.cells: list[tuple[str, Style]] = [(" ", PLAIN)] * width

    def put(self, x: int, text: str, names: str = "") -> int:
        """Write text from column ``x``. Returns the column after it. The cell's background
        is kept unless the style has its own."""
        style = look(names)
        for ch in text:
            size = cell_width(ch)
            if size == 0:
                continue
            if x >= 0 and x + size <= self.width:
                under = self.cells[x][1].bg
                here = style if style.bg or not under else on(style, under)
                self.cells[x] = (ch, here)
                if size == 2:
                    self.cells[x + 1] = ("", here)
            x += size
        return x

    def put_style(self, x: int, ch: str, style: Style) -> int:
        """One character with a style of its own. Returns the column after it."""
        size = cell_width(ch)
        if size and x >= 0 and x + size <= self.width:
            self.cells[x] = (ch, style)
            if size == 2:
                self.cells[x + 1] = ("", style)
        return x + size

    def right(self, end: int, text: str, names: str = "") -> int:
        """Write text so it ends just before column ``end``. Returns where it starts."""
        start = end - text_width(text)
        self.put(start, text, names)
        return start

    def fill(self, x0: int, x1: int, colour: str) -> None:
        last, filled = None, PLAIN
        for x in range(max(x0, 0), min(x1, self.width)):
            ch, style = self.cells[x]
            if style is not last:
                last, filled = style, on(style, colour)
            self.cells[x] = (ch, filled)

    def fade(self, x0: int, x1: int, colour: str = ORANGE, start: float = 0.30) -> None:
        """A background that fades out to the right: the mark of the row that is active."""
        span = max(x1 - x0 - 1, 1)
        for x in range(max(x0, 0), min(x1, self.width)):
            ch, style = self.cells[x]
            alpha = start * (1 - (x - x0) / span)
            # The last, faintest cells keep the terminal's own background, so there is no edge.
            tint = blend(BACKGROUND, colour, alpha) if alpha > 0.02 else None
            self.cells[x] = (ch, on(style, tint))

    def spans(self) -> list[tuple[str, Style]]:
        """The row as runs of one style. Blank cells at the end are left out."""
        cells = self.cells
        end = len(cells)
        while end and cells[end - 1][0] == " " and cells[end - 1][1].bg is None:
            end -= 1
        runs: list[tuple[str, Style]] = []
        text: list[str] = []
        current = PLAIN
        for index in range(end):
            ch, style = cells[index]
            if style is not current and style != current:
                if text:
                    runs.append(("".join(text), current))
                text, current = [], style
            text.append(ch)
        if text:
            runs.append(("".join(text), current))
        return runs

    def plain(self) -> str:
        return "".join(text for text, _ in self.spans())

    def ansi(self, depth: str) -> str:
        out = "".join(
            text if style == PLAIN else sgr(style, depth) + text + RESET
            for text, style in self.spans()
        )
        return out

    def fragments(self) -> list[tuple[str, str]]:
        """The row for prompt_toolkit, as (style, text) pairs."""
        out = []
        for text, style in self.spans():
            parts = [f"fg:{style.fg}"] if style.fg else []
            if style.bg:
                parts.append(f"bg:{style.bg}")
            if style.bold:
                parts.append("bold")
            out.append((" ".join(parts), text))
        return out


# The logo (docs/design/STYLE.md): a G of 5 x 7 dots, here as braille on an orange tile.
G = (".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".###.")


def braille(pattern: tuple[str, ...]) -> list[str]:
    """A dot pattern as braille characters: two dots wide and four dots high per cell."""
    bits = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))
    rows = []
    for top in range(0, len(pattern), 4):
        line = ""
        for left in range(0, len(pattern[0]), 2):
            code = 0x2800
            for dy in range(4):
                for dx in range(2):
                    y, x = top + dy, left + dx
                    if y < len(pattern) and x < len(pattern[0]) and pattern[y][x] == "#":
                        code |= bits[dy][dx]
            line += chr(code)
        rows.append(line)
    return rows


def access_label(access: str) -> str:
    key = {SUBSCRIPTION: "model.subscription", KEY: "model.key", NO_KEY: "model.no_key"}
    return t(key.get(access, "model.missing_key"))


def access_chip(row: Row, x: int, access: str) -> int:
    return row.put(x, f" {access_label(access)} ", "chip_o" if access == SUBSCRIPTION else "chip")


def header(
    width: int,
    *,
    version: str,
    model: str,
    access: str,
    session: str,
    cwd: str,
    logo: tuple[int, int] | None = None,
) -> list[Row]:
    """The lines a chat starts with: logo, name, model, session and working directory.

    Without ``logo`` that is two lines with the dotted G. With ``logo`` (columns, rows) there
    are that many rows, room is left on the left for Quiff (drawn by the caller), and the text
    sits on the two middle rows.
    """
    if logo is None:
        top, bottom = Row(width), Row(width)
        for row, dots in zip((top, bottom), braille(G), strict=True):
            row.put(MARGIN, f" {dots} ", "logo")
        _header_text(top, bottom, 9, version, model, access, session, cwd)
        return [top, bottom]
    columns, count = logo
    rows = [Row(width) for _ in range(count)]
    middle = max(count // 2, 1)
    _header_text(
        rows[middle - 1], rows[middle], MARGIN + columns + 3, version, model, access, session, cwd
    )
    return rows


def _header_text(
    top: Row, bottom: Row, x: int, version: str, model: str, access: str, session: str, cwd: str
) -> None:
    width = top.width
    end = top.put(x, "Gary", "b")
    top.put(end + 1, version, "d")
    start = top.right(width - MARGIN, session, "m")
    top.right(start - 1, t("cli.session_word"), "d")

    provider, _, name = model.partition("/")
    end = bottom.put(x, provider + "/", "m")
    end = bottom.put(end, name)
    end = access_chip(bottom, end + 1, access)
    room = width - MARGIN - end - 2
    if room >= 8:
        bottom.right(width - MARGIN, clip(cwd, room), "m")


def rule(width: int) -> Row:
    row = Row(width)
    row.put(MARGIN, "─" * (width - 2 * MARGIN), "nodot")
    return row


def message(width: int, text: str) -> list[Row]:
    """What the user wrote, as it stays in the transcript: an orange mark and bold text."""
    rows = []
    for index, line in enumerate(wrap(text, width - INDENT - MARGIN)):
        row = Row(width)
        if index == 0:
            row.put(MARGIN, "›", "o b")
        row.put(INDENT, line, "b")
        rows.append(row)
    return rows


def note(width: int, text: str, names: str = "m", mark: str = "") -> list[Row]:
    """A line from Gary itself, not from the model: a notice, an error, the token count."""
    rows = []
    for index, line in enumerate(wrap(text, width - INDENT - MARGIN)):
        row = Row(width)
        if mark and index == 0:
            row.put(MARGIN, mark, names)
        row.put(INDENT, line, names)
        rows.append(row)
    return rows


DONE, RUNNING, WAITING, FAILED = "done", "running", "waiting", "failed"


def tool_row(
    width: int, name: str, call: str, result: str, time: str, state: str, indent: int = 0
) -> Row:
    """One tool call on one line. The call that runs, or waits for an answer, is highlighted.
    A subagent's row sits ``indent`` columns in, under its delegate call."""
    row = Row(width)
    x0, x1 = MARGIN + indent, width - MARGIN
    if indent:
        row.put(MARGIN + 1, "└", "d")
    active = state in (RUNNING, WAITING)
    if active:
        row.fade(x0, x1)
    icon, colour = {
        DONE: ("✓", "ok"),
        RUNNING: (SPINNER[0], "o2"),
        WAITING: ("●", "o2"),
        FAILED: ("×", "err"),
    }[state]
    row.put(x0 + 1, icon, colour)
    name_end = row.put(x0 + 3, name, "b" if active else "")
    call_x = max(x0 + 14, name_end + 2)
    middle = call_x + (x1 - call_x - 7) * 4 // 10  # where the result starts
    call = " ".join(call.split())
    result = " ".join(result.split())
    if not result:
        middle = x1 - 7
    row.put(call_x, clip(call, middle - call_x - 2), "" if active else "m")
    result_look = {DONE: "d", RUNNING: "m", WAITING: "o2", FAILED: "err"}[state]
    row.put(middle, clip(result, x1 - middle - 7), result_look)
    row.right(x1 - 1, time, "o2" if active else "d")
    return row


def todo_rows(width: int, title: str, items: list[dict[str, str]]) -> list[Row]:
    """The model's task list: a quiet title, then one row per step. Done steps are ticked and
    dim, the step in progress is bright."""
    head = Row(width)
    head.put(MARGIN + 1, "≡", "o2")
    head.put(MARGIN + 3, clip(title, width - 2 * MARGIN - 3), "m")
    rows = [head]
    for item in items:
        row = Row(width)
        status = item.get("status", "pending")
        mark, look_mark, look_text = {
            "completed": ("✓", "ok", "d"),
            "in_progress": ("◐", "o2", "b"),
        }.get(status, ("○", "d", ""))
        row.put(MARGIN + 3, mark, look_mark)
        row.put(MARGIN + 5, clip(item.get("content", ""), width - 2 * MARGIN - 5), look_text)
        rows.append(row)
    return rows


def review_rows(width: int, title: str, verdict: str, lines: list[str]) -> list[Row]:
    """A review after build: the title with its verdict (pass green, fix orange, a failed
    review red), then the findings and notes, quiet."""
    head = Row(width)
    mark = {"pass": ("✓", "ok"), "fix": ("◆", "o2")}.get(verdict, ("×", "err"))
    head.put(MARGIN + 1, mark[0], mark[1])
    head.put(MARGIN + 3, clip(title, width - 2 * MARGIN - 3), "m")
    rows = [head]
    for line in lines:
        row = Row(width)
        row.put(MARGIN + 3, clip(line, width - 2 * MARGIN - 3), "d")
        rows.append(row)
    return rows


def recall_row(width: int, text: str, found: bool) -> Row:
    """What automatic recall brought into the turn, on one quiet row in the place of a tool
    row. Bright only when memories came along."""
    row = Row(width)
    row.put(MARGIN + 1, "◇", "o2" if found else "d")
    row.put(MARGIN + 3, clip(text, width - 2 * MARGIN - 3), "m" if found else "d")
    return row


def approval(
    width: int, name: str, summary: str, reason: str, cwd: str, trust: str = ""
) -> list[Row]:
    """The block that asks before something dangerous runs. The question is a row of its own,
    because the answer is typed at the end of it. ``trust``: the trust check's own reason, on
    the row under the title when it says more than the rule. A summary of several lines (the
    jobs tool's new job and its whole prompt) is shown whole, wrapped, with its reason."""
    if name != "terminal" and "\n" in summary:
        return _approval_card(width, name, summary, reason, cwd, trust)
    rows = [Row(width) for _ in range(5)]
    end = rows[0].put(INDENT, t("approval.title"), "o2 b")
    rows[0].put(end + 2, clip(reason, width - MARGIN - end - 2), "m")
    if trust and trust != reason:
        rows[1].put(INDENT, clip(trust, width - MARGIN - INDENT), "m")
    rows[2].fill(INDENT, width - MARGIN, PANEL)
    if name == "terminal":
        rows[2].put(INDENT + 2, "$", "d")
        rows[2].put(INDENT + 4, clip(" ".join(summary.split()), width - MARGIN - INDENT - 6), "b")
    else:
        end = rows[2].put(INDENT + 2, name, "b")
        rows[2].put(end + 2, clip(" ".join(summary.split()), width - MARGIN - end - 4))
    rows[3].put(INDENT + 2, clip(t("approval.where", cwd=cwd), width - MARGIN - INDENT - 2), "d")
    for row in rows:
        row.put(MARGIN, CURSOR_BAR, "o")
    return rows


def _approval_card(
    width: int, name: str, summary: str, reason: str, cwd: str, trust: str
) -> list[Row]:
    """``approval`` for a summary of several lines: nothing is cut, every line wraps."""
    rows = [Row(width)]
    rows[0].put(INDENT, t("approval.title"), "o2 b")
    room = width - MARGIN - INDENT
    reasons = [reason] + ([trust] if trust and trust != reason else [])
    for text in reasons:
        for line in wrap(text, room):
            row = Row(width)
            row.put(INDENT, line, "m")
            rows.append(row)
    rows.append(Row(width))
    for index, line in enumerate([name, *wrap(summary, room - 4)]):
        row = Row(width)
        row.fill(INDENT, width - MARGIN, PANEL)
        row.put(INDENT + 2, line, "b" if index == 0 else "")
        rows.append(row)
    for text in (t("approval.where", cwd=cwd), ""):
        row = Row(width)
        row.put(INDENT + 2, clip(text, room - 2), "d")
        rows.append(row)
    for row in rows:
        row.put(MARGIN, CURSOR_BAR, "o")
    return rows


def question(width: int, title: str, text: str, choices: list[str]) -> list[Row]:
    """A question from the model (clarify): the question, then its numbered choices."""
    rows = [Row(width)]
    rows[0].put(INDENT, title, "o2 b")
    room = width - MARGIN - INDENT - 2
    lines = wrap(text, room)
    for line in lines:
        row = Row(width)
        row.fill(INDENT, width - MARGIN, PANEL)
        row.put(INDENT + 2, line, "b")
        rows.append(row)
    for number, choice in enumerate(choices, start=1):
        row = Row(width)
        end = row.put(INDENT + 2, f" {number} ", "key")
        row.put(end + 1, clip(choice, width - MARGIN - end - 1))
        rows.append(row)
    keys = Row(width)
    keys.put(INDENT + 2, clip(t("question.keys"), width - MARGIN - INDENT - 2), "d")
    rows.append(keys)
    for row in rows:
        row.put(MARGIN, CURSOR_BAR, "o")
    return rows


def question_prompt(width: int) -> Row:
    """The row the answer is typed at the end of."""
    row = Row(width)
    row.put(MARGIN, CURSOR_BAR, "o")
    row.put(INDENT, t("question.prompt"))
    return row


def approval_question(width: int) -> Row:
    row = Row(width)
    row.put(MARGIN, CURSOR_BAR, "o")
    end = row.put(INDENT, t("approval.question"))
    end = row.put(end + 3, " y ", "key")
    end = row.put(end + 1, t("approval.yes"), "m")
    end = row.put(end + 3, " n ", "key")
    end = row.put(end + 1, t("approval.no"), "m")
    row.put(end + 3, t("approval.default"), "d")
    return row


def code_row(width: int, text: str, label: str = "") -> Row:
    """One line of a code block: the code on a lifted surface, the language in the corner."""
    row = Row(width)
    row.fill(INDENT, width - MARGIN, PANEL)
    end = row.put(INDENT + 2, text)
    if label and end + 2 + text_width(label) < width - MARGIN:
        row.right(width - MARGIN - 1, label, "d")
    return row


def meter(row: Row, x: int, fraction: float, dots: int = 10) -> int:
    """A dot-matrix bar. The last filled dot is the bright one."""
    filled = min(dots, max(1 if fraction > 0 else 0, round(fraction * dots)))
    for index in range(dots):
        names = "nodot" if index >= filled else "o2" if index == filled - 1 else "dot"
        x = row.put(x, "◼", names)
    return x


def compact_number(value: int) -> str:
    """A token count short enough for the status line: 950, 12 k, 1,4 M."""
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}".replace(".", ",") + " M"
    if value >= 1_000:
        return f"{value / 1_000:.0f} k"
    return str(value)


def status(
    width: int,
    left: list[tuple[str, str]],
    *,
    context: float | None = None,
    week: int | None = None,
    plan: list[tuple[str, float]] | None = None,
) -> Row:
    """The line under the prompt: what is going on to the left, context and week to the right.

    ``context`` is the share of the context window in use, 0 to 1, or None before it is known.
    ``plan`` is the Claude subscription's windows as (label, percent used); when there is one it
    takes the place of the week's tokens, since that is the number that runs out.
    """
    row = Row(width)
    x = MARGIN
    for text, names in left:
        x = row.put(x, text, names) + 1
    end = width - MARGIN
    if plan and width >= 100:
        for label, used in reversed(plan):
            end = row.right(end, f"{round(used)} %", "o2" if used >= 80 else "m")
            end = row.right(end - 1, label, "d") - 3
    elif week is not None and width >= 100:
        end = row.right(end, compact_number(week), "m")
        end = row.right(end - 1, t("status.week"), "d") - 3
    if context is not None and end - x > 26:
        percent = max(1, round(context * 100)) if context > 0 else 0
        end = row.right(end, f"{percent} %", "m")
        meter(row, end - 11, context)
        row.right(end - 12, t("status.context"), "d")
    return row


def menu_rows(width: int, rows: list[MenuRow], selected: int, keys: str) -> list[Row]:
    """The menu under the prompt: commands, or models by provider, or sessions."""
    x0, x1 = MARGIN, width - MARGIN
    out: list[Row] = []
    for index, item in enumerate(rows):
        row = Row(width)
        chosen = index == selected
        if item.kind == HEADING:
            if out:
                out.append(Row(width))
            end = row.put(INDENT, item.label, "b")
            access_chip(row, end + 1, item.access)
            out.append(row)
            continue
        if chosen:
            row.fade(x0, x1)
            row.put(x0 + 1, "›", "o2")
        if item.kind == COMMAND:
            typed, rest = item.label[: item.typed], item.label[item.typed :]
            end = row.put(x0 + 3, typed, "o2 b" if chosen else "o2")
            end = row.put(end, rest, "b" if chosen else "")
            row.put(end + 1, item.hint, "m" if chosen else "d")
            row.put(x0 + 22, clip(item.about, x1 - x0 - 34), "" if chosen else "m")
            row.right(x1 - 1, item.aside, "d")
        elif item.kind in (MODEL, EFFORT, AGENT):
            row.put(x0 + 5, item.label, "b" if chosen else "" if item.current else "m")
            if item.about:
                row.put(x0 + 16, clip(item.about, x1 - x0 - 30), "" if chosen else "d")
            if item.current:
                row.put(x0 + 3, "●", "ok")
                row.right(x1 - 1, t("model.current"), "ok")
        else:  # a session
            row.put(x0 + 3, item.label, "b" if chosen else "")
            row.put(x0 + 10, clip(item.about, x1 - x0 - 26), "" if chosen else "m")
            row.right(x1 - 1, item.aside, "ok" if item.current else "d")
        out.append(row)
    if not rows:
        empty = Row(width)
        empty.put(INDENT, t("menu.no_match"), "m")
        out.append(empty)
    hint = Row(width)
    hint.put(INDENT, clip(keys, width - INDENT - MARGIN), "d")
    return [*out, Row(width), hint]
