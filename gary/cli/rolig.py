"""The console that draws the chat in the look of idea 1, "Rolig".

Gary stays in the terminal's normal screen, so its own scrollback, selection and copying keep
working. The chat starts on a cleared screen and is drawn from the top; the prompt, or the
status line while a turn runs, sits on the last rows of the window.

The transcript is kept as blocks (the header, a message, a tool row, the model's text...) that
can be laid out for any width. Rows that can no longer change are written once and left alone.
Only the last row of streaming text, the row of a tool call that is running and the status line
are drawn again and again. When the window changes size, the screen and the scrollback are
cleared and the whole transcript is laid out again for the new width, so scrolling back shows
the conversation once, at the width the window has now. Claude Code does the same.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, TextIO

from gary.agent.events import (
    ApprovalNeeded,
    ClarifyNeeded,
    ContextCompacted,
    FromOrchestrator,
    MemoryRecalled,
    ProcessNote,
    ReviewFinished,
    ReviewStarted,
    SessionsReported,
    StepUsage,
    SubagentFinished,
    SubagentsReported,
    SubagentStarted,
    SubagentUpdate,
    Suggestions,
    TextDelta,
    ToolFinished,
    ToolStarted,
)
from gary.artifacts import artifact_row
from gary.cli import theme
from gary.cli.theme import INDENT, MARGIN, PLAIN, Row, Style, look
from gary.strings import t
from gary.tools.clarify import CLARIFY_TOOL, choice_answer
from gary.tools.todo import TODO_TOOL

SILENT_TOOLS = (TODO_TOOL, CLARIFY_TOOL)  # drawn as themselves, not as tool rows

ERASE_DOWN = "\x1b[J"  # from the cursor to the end of the screen
START = "\x1b[2J\x1b[H"  # clear what is on the screen and start at the top
CLEAR_ALL = "\x1b[2J\x1b[3J\x1b[H"  # the screen and the scrollback, for a new layout
SYNC_ON, SYNC_OFF = "\x1b[?2026h", "\x1b[?2026l"  # show a change at once, where supported
TICK_SECONDS = 0.25
RESIZE_SECONDS = 0.04  # a window being dragged sends many resizes; draw at most this often
MAX_REDRAW_ROWS = 2000  # how much of a long transcript is drawn again after a resize
FOOTER_ROWS = 2  # the rule and the status line
NO_OUTPUT = "[no output]"

TEXT, TOOL, NOTE = "text", "tool", "note"
HEAD = ("idle",)  # the states the header's Quiff plays: its box is the idle frames
SIGWINCH = getattr(signal, "SIGWINCH", None)

Render = Callable[[int], list[Row]]


def tilde(path: Path) -> str:
    """A path the way a shell shows it, with ~ for the home directory."""
    with contextlib.suppress(ValueError, RuntimeError):
        rest = path.relative_to(Path.home()).as_posix()
        return "~" if rest == "." else "~/" + rest
    return str(path)


def terminal_size(out: Any) -> tuple[int, int]:
    """Columns and rows of the terminal ``out`` writes to.

    Asks the terminal itself first: ``shutil.get_terminal_size`` prefers the COLUMNS and LINES
    variables, which do not follow the window when it changes size.
    """
    with contextlib.suppress(AttributeError, OSError, ValueError):
        size = os.get_terminal_size(out.fileno())
        if size.columns and size.lines:
            return size.columns, size.lines
    size = shutil.get_terminal_size()
    return size.columns, size.lines


# blocks of the transcript ------------------------------------------------------------------------


class Block:
    """A part of the transcript that can be laid out for any width."""

    def __init__(self, render: Render) -> None:
        self._render = render
        self.final = True  # nothing in it changes any more

    def rows(self, width: int) -> list[Row]:
        return self._render(width)

    def stable(self, count: int) -> int:
        """How many of its ``count`` rows will look the same from now on."""
        return count

    def release(self) -> None:
        """Forget what was laid out. Called once the rows are written for good."""


class ToolBlock(Block):
    """One tool call on one row. The row of the call that runs changes when it is done."""

    def __init__(self, id: str, name: str, call: str, result: str, seconds: str, state: str):
        super().__init__(self._row)
        self.id, self.name, self.call = id, name, call
        self.result, self.seconds, self.state = result, seconds, state

    def _row(self, width: int) -> list[Row]:
        return [theme.tool_row(width, self.name, self.call, self.result, self.seconds, self.state)]

    def stable(self, count: int) -> int:
        return count if self.final else 0


@dataclass
class _State:
    """Where the layout of the model's text stands at the start of a line."""

    blank: bool  # the row above is empty
    begun: bool = False  # something has been written
    code: bool = False  # inside a fenced code block
    label: str = ""  # the language of a code block, shown on its first row
    bold: bool = False
    inline: bool = False


def _maybe_fence(line: str) -> bool:
    """A line that is, or may still become, a code fence."""
    start = line.lstrip(" ")
    return bool(start) and (start.startswith("```") or "```".startswith(start))


class TextBlock(Block):
    """The model's text as light Markdown: paragraphs wrapped by word, **bold**, `code` and
    fenced code blocks. Lines that are complete are laid out once per width; only the line
    still being written is laid out again when more text comes.

    Only the last row can change while text streams in: wrapping is greedy, so more text
    never moves a word on a row that has a row after it.
    """

    def __init__(self, blank_before: bool, kind_before: str) -> None:
        super().__init__(self._rows)
        self.final = False
        self.text = ""
        self.blank_before = blank_before
        self.kind_before = kind_before
        self._width = 0
        self._done = 0  # characters of ``text`` laid out in ``_laid``
        self._laid: list[Row] = []
        self._state = _State(blank_before)

    def stable(self, count: int) -> int:
        return count if self.final else max(count - 1, 0)

    def release(self) -> None:
        self._width, self._done, self._laid = 0, 0, []
        self._state = _State(self.blank_before)

    def _rows(self, width: int) -> list[Row]:
        if width != self._width:
            self.release()
            self._width = width
        end = self.text.rfind("\n") + 1
        if end > self._done:
            for line in self.text[self._done : end - 1].split("\n"):
                self._laid += _line(line, self._state, width)
            self._done = end
        tail = self.text[self._done :]
        if not tail or _maybe_fence(tail):
            return list(self._laid)  # wait and see whether it is a fence
        return self._laid + _line(tail, replace(self._state), width)


def _line(line: str, state: _State, width: int) -> list[Row]:
    """The rows for one line of the model's text. Moves ``state`` on to the next line."""
    if state.code:
        if line.strip().startswith("```"):
            state.code = False
            if state.blank:
                return []
            state.blank = True
            return [Row(width)]
        state.blank = False
        rows = _code_rows(line, state.label, width)
        state.label = ""
        return rows
    if line.lstrip(" ").startswith("```"):
        state.code, state.label, state.begun = True, line.strip()[3:].strip(), True
        if state.blank:
            return []
        state.blank = True
        return [Row(width)]
    rows = _word_rows(line, state, width)
    if not rows:  # an empty line: never two in a row, and none before the text begins
        if not state.begun or state.blank:
            return []
        state.blank = True
        return [Row(width)]
    if not state.begun:
        state.begun = True
        if not state.blank:
            rows.insert(0, Row(width))
    state.blank = False
    return rows


def _code_rows(line: str, label: str, width: int) -> list[Row]:
    """One line of a code block. A line too long for the window goes on over several rows."""
    room = max(width - INDENT - MARGIN - 4, 8)
    pieces, piece, used = [], "", 0
    for ch in line.expandtabs(4):
        size = theme.cell_width(ch)
        if used + size > room:
            pieces.append(piece)
            piece, used = "", 0
        piece += ch
        used += size
    pieces.append(piece)
    rows = []
    for piece in pieces:
        rows.append(theme.code_row(width, piece, label))
        label = ""
    return rows


def _word_rows(line: str, state: _State, width: int) -> list[Row]:
    """A line of text wrapped by word and indented. Bold and inline code go on to the next
    line until they are closed."""
    limit = width - MARGIN
    lead = len(line) - len(line.lstrip(" \t"))
    indent = min(INDENT + lead, limit // 2)

    def style() -> Style:
        return look("o2") if state.inline else look("b") if state.bold else PLAIN

    words: list[tuple[int, list[tuple[str, Style]]]] = []  # spaces before it, characters
    word: list[tuple[str, Style]] = []
    spaces = 0
    star = False  # a "*" waits to see whether another follows
    for ch in line[lead:]:
        if star:
            star = False
            if ch == "*":
                state.bold = not state.bold
                continue
            word.append(("*", style()))
        if ch == "*":
            star = True
        elif ch == "`":
            state.inline = not state.inline
        elif ch in " \t":
            if word:
                words.append((spaces, word))
                word, spaces = [], 0
            spaces += 1
        else:
            word.append((ch, style()))
    if star:
        word.append(("*", style()))
    if word:
        words.append((spaces, word))

    rows: list[Row] = []
    row: Row | None = None
    col = indent
    for gap, chars in words:
        size = sum(theme.cell_width(ch) for ch, _ in chars)
        if row is None:
            row, col = Row(width), indent
        elif col + gap + size > limit:
            rows.append(row)
            row, col = Row(width), indent
        else:
            col += gap
        for ch, ch_style in chars:
            if col + theme.cell_width(ch) > limit:  # a word longer than the line is broken
                rows.append(row)
                row, col = Row(width), indent
            col = row.put_style(col, ch, ch_style)
    if row is not None:
        rows.append(row)
    return rows


class QuestionBlock(Block):
    """The approval question (or a clarify question's prompt) with the answer typed after it."""

    def __init__(self, answer: str, ask: Callable[[int], Row] = theme.approval_question) -> None:
        super().__init__(self._row)
        self.answer = answer
        self.ask = ask

    def _row(self, width: int) -> list[Row]:
        row = self.ask(width)
        end = theme.text_width(row.plain()) + 2
        row.put(end, theme.clip(self.answer, width - MARGIN - end))
        return [row]


class ChildBlock(ToolBlock):
    """A subagent's row under its delegate call: its name, what it does now, its time."""

    def __init__(self, id: str, name: str, clock: Callable[[], float]) -> None:
        super().__init__(id, name, t("subagent.starting"), "", "", theme.RUNNING)
        self.clock = clock
        self.started = clock()

    def _row(self, width: int) -> list[Row]:
        seconds = self.seconds or f"{int(self.clock() - self.started)}s"
        return [theme.tool_row(width, self.name, self.call, self.result, seconds, self.state, 2)]


def _blank(width: int) -> list[Row]:
    return [Row(width)]


# the console -------------------------------------------------------------------------------------


class RoligConsole:
    """Draws the chat. Has the same methods as the plain ``Console`` in ``chat.py``."""

    styled = True

    def __init__(
        self,
        out: TextIO,
        depth: str,
        *,
        columns: Callable[[], int] | None = None,
        lines: Callable[[], int] | None = None,
        clock: Callable[[], float] = time.monotonic,
        read: Callable[[str], str] | None = None,
        mascot: bool = False,
    ) -> None:
        self.out = out
        self.depth = depth
        self._columns = columns or (lambda: terminal_size(out)[0])
        self._lines = lines or (lambda: terminal_size(out)[1])
        self._clock = clock
        self._read = read or (lambda question: input(question))
        self.context: float | None = None  # share of the context window in use
        self.week: int | None = None  # tokens this week
        self.plan: list[tuple[str, float]] | None = None  # the subscription's windows, used %
        self.window = 0  # the context window of the model in use, in tokens

        self.blocks: list[Block] = []
        self._done = 0  # blocks before this one are written for good
        self._done_rows = 0  # and this many rows of the block at ``_done``
        self._tail_blank = True  # the last row of the transcript is empty
        self._laid: dict[int, list[Row]] = {}  # rows a redraw has laid out already, by block
        self.row = 0  # the screen row where the next row of the transcript goes
        self._size = self.size  # the size the screen was last laid out for

        self._kind = ""  # what was added last: TEXT, TOOL or NOTE
        self._text: TextBlock | None = None  # the text being streamed
        self._open: ToolBlock | None = None  # the tool row at the end that may still change
        # Rows of calls that run. Calls that only read run side by side, so several rows can
        # be open at once and finish in any order; each changes in place when its call ends.
        self._running: dict[str, ToolBlock] = {}
        self._tools: dict[str, ToolStarted] = {}
        self._todos: list[dict[str, str]] = []  # the task list as last shown
        self.last_steps: list[dict[str, str]] = []  # the next steps the last turn offered
        self._denied: set[str] = set()

        self._footer = False  # the status line of a running turn is shown
        self._started = 0.0
        self._ticker: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pending: asyncio.TimerHandle | None = None
        self._previous_winch: Any = None

        # Quiff, the mascot: in the header while the first screen is in view, and over the
        # status line while a turn runs. See gary/cli/quiff.py.
        self.mascot = mascot
        self.memory_on = False  # recall runs before each answer, so a turn starts in memory
        self.paused = False  # something else (the memory view) owns the screen
        self.below: Callable[[], int] = lambda: 0  # rows the prompt uses under ``row``
        self._mood: Any = None  # a gary.quiff.Mood while a turn runs
        self._turn_quiff: Any = None  # a gary.cli.quiff.Player for the footer
        self._head_quiff: Any = None  # and one for the header
        self._head_at: tuple[int, int] | None = None  # screen row and column of the header's
        self._scrolled = False  # the screen has scrolled since the header was drawn
        self._painted: dict[str, tuple[str, int]] = {}  # what each Quiff shows now
        self._animator: asyncio.Task[None] | None = None

    @property
    def width(self) -> int:
        return max(self._columns(), 40)

    @property
    def height(self) -> int:
        return max(self._lines(), FOOTER_ROWS + 2)

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height

    # drawing -------------------------------------------------------------------------------------

    def _send(self, data: str) -> None:
        self.out.write(data)
        self.out.flush()

    def _footer_rows(self, width: int) -> list[Row]:
        now = self._clock()
        elapsed = now - self._started
        player = self._turn_quiff
        if player is not None:
            from gary.cli import quiff

            index = player.frame(now)
            rows = [Row(width) for _ in range(quiff.lines(quiff.COMPACT))]
            quiff.put(rows, MARGIN, quiff.COMPACT, player.state, index)
            self._painted["turn"] = (player.state, index)
            left = [(t(f"mascot.{player.state}"), "o2")]
        else:
            rows = []
            left = [
                (theme.SPINNER[int(elapsed * 4) % len(theme.SPINNER)], "o2"),
                (t("status.answering"), ""),
            ]
        left += [(f"{int(elapsed)}s", "m"), ("  " + t("status.stop"), "d")]
        status = theme.status(width, left, context=self.context, week=self.week, plan=self.plan)
        return [*rows, theme.rule(width), status]

    @property
    def footer_rows(self) -> int:
        """How many rows the status of a running turn takes at the bottom."""
        if self._turn_quiff is None:
            return FOOTER_ROWS
        from gary.cli import quiff

        return FOOTER_ROWS + quiff.lines(quiff.COMPACT)

    def _sync(self) -> None:
        """Bring the screen in line with the transcript.

        The cursor rests at the start of the first row that is not written for good. From
        there: erase what is below, write the rows that became final, then the rows that may
        still change and the status line at the bottom, and go back up to the first of those.
        """
        width, height = self.size
        last = len(self.blocks) - 1
        final: list[Row] = []
        live: list[Row] = []
        done, done_rows = self._done, self._done_rows
        laid, self._laid = self._laid, {}
        holding = False  # a block above may still change, so nothing below it is final yet
        for index in range(self._done, len(self.blocks)):
            block = self.blocks[index]
            rows = laid.get(index) or block.rows(width)
            skip = self._done_rows if index == self._done else 0
            if holding:
                keep = skip
            elif index < last and block.final:
                keep = len(rows)
            else:
                keep = max(block.stable(len(rows)), skip)
            final += rows[skip:keep]
            live += rows[keep:]
            if holding:
                continue
            if keep == len(rows) and (index < last or block.final):
                done, done_rows = index + 1, 0
                block.release()
            else:
                done, done_rows = index, keep
                holding = True
        self._done, self._done_rows = done, done_rows
        if final or live:
            self._tail_blank = not (final + live)[-1].plain().strip()

        out = [SYNC_ON, "\r", ERASE_DOWN]
        out += [row.ansi(self.depth) + "\n" for row in final + live]
        top = self.row + len(final)  # where the rows that may change start
        bottom = top + len(live)  # where the cursor is now
        up = len(live)
        if self._footer:
            footer = self._footer_rows(width)
            gap = max(1, height - len(footer) - bottom)  # the status line sits at the bottom
            out.append("\n" * gap + "\n".join(row.ansi(self.depth) for row in footer))
            bottom += gap + len(footer) - 1
            up += gap + len(footer) - 1
        if up:
            out.append(f"\x1b[{up}A\r")
        out.append(SYNC_OFF)
        self._send("".join(out))
        if bottom > height - 1:
            self._scrolled = True  # the header, if any, went up out of its place
        self.row = top - max(0, bottom - (height - 1))

    def redraw(self) -> None:
        """Lay out the whole transcript again, for the size the window has now."""
        self._pending = None
        width, _ = self._size = self.size
        start, count = len(self.blocks), 0
        while start > 0 and count < MAX_REDRAW_ROWS:
            start -= 1
            self._laid[start] = self.blocks[start].rows(width)
            count += len(self._laid[start])
        self._done, self._done_rows = start, 0
        self._send(CLEAR_ALL)
        self.row = 0
        self._scrolled = start > 0  # the header is drawn again only with the whole transcript
        self._painted.clear()
        self._sync()

    def check_size(self) -> None:
        """Redraw if the window changed size while nothing was listening."""
        if self.size != self._size:
            self.redraw()

    def start(self) -> None:
        """Clear the screen. The chat is drawn from the top."""
        self._send(START)
        self.row = 0
        self._size = self.size
        self._scrolled = False

    # Quiff -----------------------------------------------------------------------------------

    def header_quiff(self, row: int, column: int) -> None:
        """The first block has Quiff at this row and column. It plays idle there for as long
        as the first screen of the chat is in view."""
        if not self.mascot:
            return
        from gary.cli import quiff

        self._head_at = (row, column)
        self._head_quiff = quiff.Player(quiff.FULL, "idle", self._clock())

    def header_frame(self) -> int:
        """The frame the header shows now, for laying it out."""
        player = self._head_quiff
        if player is None:
            return 0
        index = player.frame(self._clock())
        self._painted["head"] = (player.state, index)
        return index

    def scrolled_to(self, row: int) -> None:
        """Something else (the prompt) left the transcript going on at ``row``; above where it
        started means the screen scrolled."""
        if row < self.row:
            self._scrolled = True
        self.row = row

    def _head_visible(self) -> bool:
        if self._head_at is None or self._scrolled or self.paused:
            return False
        return self.row + self.below() <= self.height and self.size == self._size

    def animate(self, loop: asyncio.AbstractEventLoop) -> None:
        """Keep Quiff moving on this loop. It only runs while the loop does (the prompt and the
        turns), and only writes the cells of a Quiff that is on the screen."""
        if not self.mascot or (self._animator is not None and not self._animator.done()):
            return
        self._animator = loop.create_task(self._animate())

    def stop_animating(self) -> None:
        if self._animator is not None:
            self._animator.cancel()
            self._animator = None

    async def _animate(self) -> None:
        from gary.cli import quiff

        while True:
            now = self._clock()
            waits: list[float] = []
            out: list[str] = []
            moved = self.size != self._size or self._pending is not None
            player = self._turn_quiff
            if player is not None and self._footer and not moved and not self.paused:
                index = player.frame(now)
                if self._painted.get("turn") != (player.state, index):
                    top = self.height - self.footer_rows
                    out.append(
                        quiff.paint(top, MARGIN, quiff.COMPACT, player.state, index, self.depth)
                    )
                    self._painted["turn"] = (player.state, index)
                waits.append(player.next_change(now))
            player = self._head_quiff
            if player is not None and not moved and self._head_visible():
                index = player.frame(now)
                if self._painted.get("head") != (player.state, index):
                    row, column = self._head_at or (0, 0)
                    out.append(
                        quiff.paint(row, column, quiff.FULL, player.state, index, self.depth, HEAD)
                    )
                    self._painted["head"] = (player.state, index)
                waits.append(player.next_change(now))
            if out:
                self._send(SYNC_ON + "".join(out) + SYNC_OFF)
            await asyncio.sleep(min(waits) if waits else 0.5)

    def _quiff(self, state: str) -> None:
        if self._turn_quiff is not None:
            # Waiting blocks the loop on the question, so it cannot wait for its turn.
            self._turn_quiff.set(state, self._clock(), force=state == "waiting")

    async def finish(self, ok: bool) -> None:
        """Play done (or error) over the status line before it goes. Short, and only when
        Quiff is on."""
        player = self._turn_quiff
        if player is None or not self._footer:
            return
        from gary.quiff import DONE, ERROR

        state = DONE if ok and self._mood.state != ERROR else ERROR
        player.set(state, self._clock(), force=True)
        self._sync()
        await asyncio.sleep(player.anim.duration_ms / 1000)

    # the transcript ------------------------------------------------------------------------------

    def _end_text(self) -> None:
        """The text being streamed is over. Text that showed nothing leaves no trace."""
        block, self._text = self._text, None
        if block is None:
            return
        block.final = True
        if self.blocks and self.blocks[-1] is block and not block.rows(self.width):
            self.blocks.pop()
            self._kind = block.kind_before

    def _append(self, block: Block) -> None:
        self._end_text()
        running = {id(b) for b in self._running.values()}
        for earlier in self.blocks[self._done :]:
            if id(earlier) not in running:
                earlier.final = True
        self._open = None
        self.blocks.append(block)

    def add(self, render: Render) -> None:
        """Rows from Gary itself, laid out again for every width."""
        self._append(Block(render))
        self._sync()

    def blank(self) -> None:
        self.add(_blank)

    def _enter(self, kind: str) -> None:
        """Leave the model's text for a tool call or a notice, with an empty line between
        different kinds of output."""
        self._end_text()
        if kind == self._kind:
            return
        if not self._tail_blank:
            self._append(Block(_blank))
        self._kind = kind

    # the turn ------------------------------------------------------------------------------------

    def begin_turn(self) -> None:
        """Show the status line and keep its clock going. Needs a running event loop."""
        self.check_size()
        self._started = self._clock()
        self._footer = True
        self._loop = asyncio.get_running_loop()
        if self.mascot:
            from gary.cli import quiff
            from gary.quiff import Mood

            self._mood = Mood(memory=self.memory_on)
            self._turn_quiff = quiff.Player(quiff.COMPACT, self._mood.state, self._started)
            self.animate(self._loop)
        self._watch_size(self._resized_in_turn)
        self._sync()
        self._ticker = self._loop.create_task(self._tick())

    async def _tick(self) -> None:
        # With Quiff on there is no spinner: only the seconds change, and Quiff moves itself.
        seconds = 1.0 if self.mascot else TICK_SECONDS
        while True:
            await asyncio.sleep(seconds)
            if self._footer:
                self._sync()

    def _resized_in_turn(self, *_: object) -> None:
        """SIGWINCH while a turn runs. The redraw waits for the event loop, so it never cuts
        into something that is being written."""
        loop = self._loop
        if loop is not None and self._pending is None:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(self._schedule_redraw)

    def _schedule_redraw(self) -> None:
        if self._pending is None and self._loop is not None:
            self._pending = self._loop.call_later(RESIZE_SECONDS, self.redraw)

    def _watch_size(self, handler: Callable[..., None] | None) -> None:
        """Call ``handler`` on SIGWINCH, or stop doing so when it is None."""
        if SIGWINCH is None:
            return
        with contextlib.suppress(ValueError):  # not the main thread
            if handler is None:
                if self._previous_winch is not None:
                    signal.signal(SIGWINCH, self._previous_winch)
                    self._previous_winch = None
                return
            previous = signal.signal(SIGWINCH, handler)
            if self._previous_winch is None:
                self._previous_winch = signal.SIG_DFL if previous is None else previous

    def end_turn(self) -> None:
        self._end_text()
        if self._ticker is not None:
            self._ticker.cancel()
            self._ticker = None
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None
        self._watch_size(None)
        self._loop = None
        self._footer = False
        self._turn_quiff = self._mood = None
        self._painted.pop("turn", None)
        for block in self.blocks[self._done :]:
            block.final = True
        self._open = None
        self._running.clear()
        self._todos = []
        self._sync()

    def step_usage(self, event: StepUsage) -> None:
        usage = event.usage
        tokens = (
            usage.input_tokens
            + usage.output_tokens
            + usage.cache_read_tokens
            + usage.cache_write_tokens
        )
        if self.window:
            self.context = min(tokens / self.window, 1.0)

    def recalled(self, event: MemoryRecalled) -> None:
        """Automatic recall before the answer: one quiet row, grouped with the tool rows."""
        from gary.cli.chat import recall_text

        text = recall_text(event)
        found = event.outcome == "ok" and event.results > 0
        self._feel(event)
        self._enter(TOOL)
        self.add(lambda width: [theme.recall_row(width, text, found)])

    def compacted(self, event: ContextCompacted, text: str) -> None:
        if self.window:
            self.context = min(event.tokens_after / self.window, 1.0)
        self.notice(text)

    def _note(self, text: str, names: str, mark: str = "") -> None:
        self._enter(NOTE)
        self.add(lambda width: theme.note(width, text, names, mark=mark))

    def notice(self, text: str) -> None:
        self._note(text, "m")

    def error(self, text: str) -> None:
        self._note(text, "err", "×")

    def info(self, text: str) -> None:
        """The answer to a slash command: several lines in the normal text colour."""
        self._note(text, "")

    def stats(self, text: str) -> None:
        """A quiet line in the dim colour, like the token count after a turn."""
        self._note(text, "d")

    def gap(self) -> None:
        """An empty line, unless there is one already."""
        self._end_text()
        if not self._tail_blank:
            self.blank()
        self._kind = ""

    # tool calls ----------------------------------------------------------------------------------

    def _open_tool(self, event: ToolStarted | ApprovalNeeded) -> None:
        block = ToolBlock(event.id, event.name, event.summary, "", "", theme.RUNNING)
        self._append(block)
        block.final = False
        self._open = block
        self._running[event.id] = block

    def _is_open(self, id: str) -> ToolBlock | None:
        """The row of a running call, while it is still on the part of the screen that is
        drawn again (not yet written for good)."""
        block = self._running.get(id)
        if block is not None and any(b is block for b in self.blocks[self._done :]):
            return block
        return None

    def _settle(self, keep: str = "") -> None:
        """Before a question is typed at the bottom, everything above it is written for good:
        rows that still run (a delegate call and its subagents) stop changing in place, and
        what happens to them later gets rows of its own."""
        for key in [k for k in self._running if k != keep]:
            block = self._running.pop(key)
            block.final = True
        self._open = None

    def _feel(self, event: Any) -> None:
        """Move Quiff on with an event of the turn."""
        if self._mood is not None:
            self._quiff(self._mood.event(event))

    def tool_started(self, event: ToolStarted) -> None:
        self._feel(event)
        self._tools[event.id] = event
        if event.name in SILENT_TOOLS:
            return  # the task list and questions are drawn as themselves
        self._enter(TOOL)
        self._open_tool(event)
        self._sync()

    def tool_finished(self, event: ToolFinished) -> None:
        self._feel(event)
        started = self._tools.pop(event.id, None)
        if event.name in SILENT_TOOLS and not event.is_error:
            return
        summary = started.summary if started else ""
        if event.id in self._denied:
            state, result = theme.FAILED, t("tool.denied")
        elif event.is_error:
            state, result = theme.FAILED, event.preview
        else:
            state, result = theme.DONE, "" if event.preview == NO_OUTPUT else event.preview
            if event.trust:  # the trust check let it run: say so before the output
                result = f"{t('trust.checked')} · {result}" if result else t("trust.checked")
            if event.artifact:  # what it made, and where to see it, instead of the long line
                result = artifact_row(event.artifact)
        seconds = f"{event.seconds:.1f}s"
        block = self._is_open(event.id)
        self._running.pop(event.id, None)
        if block is not None:
            block.result, block.seconds, block.state = result, seconds, state
            block.final = True
            if self._open is block:
                self._open = None
        else:
            self._enter(TOOL)
            self._append(ToolBlock(event.id, event.name, summary, result, seconds, state))
        self._sync()

    def ask_approval(self, event: ApprovalNeeded) -> bool:
        """Ask before a tool call runs. Blocks until there is an answer.

        Ctrl+C here raises KeyboardInterrupt, which stops the whole turn.
        """
        # With Quiff on, the status stays: Quiff waits with its arm up over it.
        was_on = self._footer
        self._footer = was_on and self._turn_quiff is not None
        self._feel(event)
        block = self._is_open(event.id)
        self._settle(keep=event.id)
        self._running.pop(event.id, None)
        # a subagent's call: its name goes first, so it is clear who asks
        name = f"{event.child}: {event.name}" if event.child else event.name
        if block is not None:
            block.result, block.state = t("tool.waiting"), theme.WAITING
            block.final = True
        elif not event.child_id:  # a subagent's own calls have no rows here
            self._enter(TOOL)
            waiting = t("tool.waiting")
            self._append(ToolBlock(event.id, name, event.summary, waiting, "", theme.WAITING))
        cwd = tilde(Path.cwd())
        self.add(
            lambda width: [
                Row(width),
                *theme.approval(width, name, event.summary, event.reason, cwd, event.trust_reason),
            ]
        )

        def question() -> str:
            # Two spaces after the question, so the answer does not sit against it.
            return theme.approval_question(self.width).ansi(self.depth) + "  "

        def resized(*_: object) -> None:
            self.redraw()
            self._send(question())

        # asyncio.Runner swallows the first Ctrl+C to cancel the running task; while we block
        # on input nothing can be cancelled, so put the normal handler back for the question.
        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        self._watch_size(resized)
        answer = ""
        try:
            answer = self._read(question())
        except EOFError:
            self._send("\n")
        except KeyboardInterrupt:
            self._send("\n")
            raise
        finally:
            signal.signal(signal.SIGINT, previous)
            self._watch_size(self._resized_in_turn if was_on else None)
            # The question and the answer are on the screen already: count them as written.
            self.blocks.append(QuestionBlock(answer.strip()))
            self._done, self._done_rows = len(self.blocks), 0
            self._tail_blank = False
            self.row = min(self.row + 1, self.height - 1)
        approved = answer.strip().lower() in ("y", "yes")
        if self._mood is not None:
            self._quiff(self._mood.answered(event.name, approved))
        self.blank()
        self._footer = was_on
        if approved and not event.child_id:
            self._open_tool(event)
        elif not approved:
            self._denied.add(event.id)
        self._sync()
        return approved

    def ask_clarify(self, event: ClarifyNeeded) -> str:
        """A question from the model. Blocks until there is an answer: the choice, the words
        typed, or "" to let Gary decide. Ctrl+C here stops the turn."""
        was_on = self._footer
        self._footer = was_on and self._turn_quiff is not None
        self._feel(event)
        self._settle()
        self._enter(NOTE)
        title = t("question.title")
        self.add(
            lambda width: [Row(width), *theme.question(width, title, event.question, event.choices)]
        )

        def prompt() -> str:
            return theme.question_prompt(self.width).ansi(self.depth) + "  "

        def resized(*_: object) -> None:
            self.redraw()
            self._send(prompt())

        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        self._watch_size(resized)
        typed = ""
        try:
            typed = self._read(prompt())
        except EOFError:
            self._send("\n")
        except KeyboardInterrupt:
            self._send("\n")
            raise
        finally:
            signal.signal(signal.SIGINT, previous)
            self._watch_size(self._resized_in_turn if was_on else None)
            answer = choice_answer(typed, event.choices)
            self.blocks.append(QuestionBlock(answer or t("question.none"), theme.question_prompt))
            self._done, self._done_rows = len(self.blocks), 0
            self._tail_blank = False
            self.row = min(self.row + 1, self.height - 1)
        if self._mood is not None:
            self._quiff("thinking")
        self.blank()
        self._footer = was_on
        self._sync()
        return answer

    # subagents and background processes ------------------------------------------------------

    def subagent_started(self, event: SubagentStarted) -> None:
        block = ChildBlock(f"child:{event.child_id}", event.name, self._clock)
        self._append(block)
        block.final = False
        self._running[block.id] = block
        self._sync()

    def subagent_update(self, event: SubagentUpdate) -> None:
        block = self._is_open(f"child:{event.child_id}")
        if block is not None:
            block.call = event.doing
            self._sync()

    def subagent_finished(self, event: SubagentFinished) -> None:
        key = f"child:{event.child_id}"
        block = self._is_open(key)
        self._running.pop(key, None)
        ok = event.state == "done"
        if block is None:  # its row was written for good (an approval came after it)
            found = [b for b in self.blocks if isinstance(b, ChildBlock) and b.id == key]
            block = ChildBlock(key, found[0].name if found else "", self._clock)
            self._append(block)
        block.call = t(f"subagent.{event.state}")
        block.result = "" if ok else event.error
        block.state = theme.DONE if ok else theme.FAILED
        block.seconds = f"{event.seconds:.0f}s"
        block.final = True
        self._sync()

    def process_note(self, event: ProcessNote) -> None:
        if event.exit_code is None:
            text = t("cli.process_stopped", id=event.process_id, command=event.command)
        else:
            text = t(
                "cli.process_ended",
                id=event.process_id,
                code=event.exit_code,
                command=event.command,
            )
        self._note(text, "o2", "•")

    def subagents_reported(self, event: SubagentsReported) -> None:
        from gary.cli.chat import subagents_reported_text

        self._note(subagents_reported_text(event), "o2", "•")

    def sessions_reported(self, event: SessionsReported) -> None:
        from gary.cli.chat import sessions_reported_text

        self._note(sessions_reported_text(event), "o2", "•")

    def from_orchestrator(self, event: FromOrchestrator) -> None:
        from gary.cli.chat import from_orchestrator_text

        self._note(from_orchestrator_text(event), "o2", "•")

    def review_started(self, event: ReviewStarted) -> None:
        from gary.cli.chat import review_started_text

        text = review_started_text(event)
        self._enter(TOOL)
        self.add(lambda width: [theme.recall_row(width, text, False)])

    def review_finished(self, event: ReviewFinished) -> None:
        """The review card: its title, one row per finding, and whether Gary fixes them."""
        from gary.cli.chat import review_block

        title, rows = review_block(event)
        self._enter(TOOL)
        self.add(lambda width: theme.review_rows(width, title, event.verdict, rows))

    def suggestions(self, event: Suggestions) -> None:
        """Next steps under the answer, dim: ``1 Label  2 Label``."""
        from gary.cli.chat import steps_line

        self.last_steps = list(event.steps)
        self._note(steps_line(event.steps), "d")

    def todos(self, items: list[dict[str, str]]) -> None:
        """The task list the model wrote. The first time, and whenever its steps change, the
        whole list; when only the state of steps changed, just those steps, so marking steps
        done one by one does not repeat the list."""
        from gary.tools.todo import progress

        before = {item["content"]: item["status"] for item in self._todos}
        same_steps = [i["content"] for i in items] == [i["content"] for i in self._todos]
        shown = items
        if same_steps:
            shown = [i for i in items if before.get(i["content"]) != i["status"]]
        self._todos = list(items)
        if not shown:
            return
        title = t("cli.todo_title", progress=progress(items))
        self._enter(TOOL)
        self.add(lambda width: theme.todo_rows(width, title, shown))

    # text from the model -------------------------------------------------------------------------

    def text(self, chunk: str) -> None:
        if self._mood is not None and chunk and self._mood.state != "writing":
            self._feel(TextDelta(chunk))
        if self._text is None:
            block = TextBlock(self._tail_blank, self._kind)
            self._append(block)
            self._text = block
            self._kind = TEXT
        self._text.text += chunk
        self._sync()
