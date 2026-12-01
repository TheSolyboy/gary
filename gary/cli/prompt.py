"""The input line of the chat, with the slash menu and the status line under it.

This is the only module that needs prompt_toolkit, and it is imported only when the chat is
interactive and may use escape codes. ``gary -p``, ``gary sessions`` and a chat with ``NO_COLOR``
never load it.

The prompt is a small application that does not take over the screen: a rule, the line being
typed, and under it either the menu (while a slash command is typed) or the status line. It
fills the window from the end of the transcript down, so it sits on the last rows. It erases
itself when a line is entered, and the chat prints the line into the transcript.

When the window changes size while the prompt is open, the chat draws the transcript again for
the new width (``on_resize``) and the prompt is drawn under it.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.filters import Condition
from prompt_toolkit.history import FileHistory, InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings, merge_key_bindings
from prompt_toolkit.key_binding.defaults import load_key_bindings
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.output import ColorDepth
from prompt_toolkit.renderer import CPR_Support, HeightIsUnknownError

from gary.cli import commands, theme
from gary.cli.commands import MenuContext, Row
from gary.strings import t

EXIT = "\x04"  # what ask() returns for Ctrl+D on an empty line
INTERRUPT = "\x03"  # and for Ctrl+C on an empty line
NOTIFY = "\x1e"  # the prompt closed itself: a turn started that the chat must show

_KEYS = {
    commands.COMMAND: "menu.keys",
    commands.MODEL: "menu.model_keys",
    commands.EFFORT: "menu.effort_keys",
    commands.AGENT: "menu.agent_keys",
    commands.SESSION: "menu.session_keys",
}


def history_file(home: Path) -> Path:
    """Where typed lines are kept between runs. Private, like the rest of ``~/.gary``."""
    path = home / "history"
    if not path.exists():
        home.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    return path


RESIZE_SECONDS = 0.04  # a window being dragged sends many resizes; draw at most this often


class _App(Application[str]):
    """An application that leaves a resize to the chat: the chat clears the screen and draws
    the transcript for the new width, and the prompt is drawn again under it."""

    on_resize: Callable[[], None] | None = None
    _pending: asyncio.TimerHandle | None = None

    def _on_resize(self) -> None:
        if self.on_resize is None:
            super()._on_resize()
        elif self._pending is None and self.loop is not None:
            self._pending = self.loop.call_later(RESIZE_SECONDS, self._redraw_all)

    def _redraw_all(self) -> None:
        self._pending = None
        if not self.is_running or self.on_resize is None:
            return
        self.output.flush()
        self.on_resize()
        self.renderer.reset(leave_alternate_screen=False)
        self._request_absolute_cursor_position()
        self._redraw()


class Prompt:
    def __init__(
        self, depth: str, history: Path | None = None, *, input: Any = None, output: Any = None
    ) -> None:
        self.menu = MenuContext()  # the chat keeps this up to date
        self.left: list[tuple[str, str]] = []  # the left part of the status line
        self.memory: list[tuple[str, str]] = []  # after it: the session's memories, saving
        self.notes: list[tuple[str, str]] = []  # then: running processes, a turn that waits
        self.context: float | None = None
        self.week: int | None = None
        self.plan: list[tuple[str, float]] | None = None  # the subscription's windows, used %

        self.rows: list[Row] = []
        self.index = -1
        self.kind = ""
        self.hidden = False  # Esc closed the menu; it comes back when the text changes
        self.top = 0  # the screen row the prompt starts on, below the transcript
        self.origin: int | None = None  # where it started in the end, after any scrolling
        self.peak = 0  # the most rows the prompt itself has needed while open
        self._tallest = 0

        self.buffer = Buffer(
            history=FileHistory(str(history)) if history else InMemoryHistory(),
            multiline=False,
            on_text_changed=lambda _: self._changed(),
        )
        self.app = _App(
            layout=self._layout(),
            key_bindings=merge_key_bindings([load_key_bindings(), self._bindings()]),
            full_screen=False,
            erase_when_done=True,
            color_depth=(
                ColorDepth.DEPTH_24_BIT if depth == theme.TRUECOLOR else ColorDepth.DEPTH_8_BIT
            ),
            input=input,
            output=output,
            after_render=lambda _: self._rendered(),
        )

    @property
    def on_resize(self) -> Callable[[], None] | None:
        return self.app.on_resize

    @on_resize.setter
    def on_resize(self, redraw: Callable[[], None] | None) -> None:
        """What draws the transcript again after a resize. It sets ``top`` for the prompt."""
        self.app.on_resize = redraw

    # state ---------------------------------------------------------------------------------------

    @property
    def menu_open(self) -> bool:
        return bool(self.kind) and not self.hidden

    @property
    def selected(self) -> Row | None:
        if self.menu_open and 0 <= self.index < len(self.rows):
            return self.rows[self.index]
        return None

    def _changed(self) -> None:
        text = self.buffer.text
        self.hidden = False
        self.kind = commands.menu_kind(text)
        self.rows = commands.menu(text, self.menu) if self.kind else []
        self.index = commands.first_choice(self.rows)

    def update_menu(self, change: Callable[[MenuContext], None]) -> None:
        """Change what the menu lists. Safe to call from another thread, also while the menu
        is open: the cursor stays on the row it was on if that row is still there."""

        def apply() -> None:
            chosen = self.selected.text if self.selected else None
            hidden = self.hidden
            change(self.menu)
            self._changed()
            self.hidden = hidden
            for index, row in enumerate(self.rows):
                if chosen is not None and row.selectable and row.text == chosen:
                    self.index = index
            self.app.invalidate()

        loop = self.app.loop
        if self.app.is_running and loop is not None:
            loop.call_soon_threadsafe(apply)
        else:
            change(self.menu)

    def _set(self, text: str) -> None:
        self.buffer.text = text
        self.buffer.cursor_position = len(text)

    # drawing -------------------------------------------------------------------------------------

    def _width(self) -> int:
        return max(self.app.output.get_size().columns, 40)

    def _fill(self) -> Dimension:
        """Empty rows above the rule, so the prompt reaches the bottom of the window."""
        size = self.app.output.get_size()
        body = self._body.preferred_height(size.columns, size.rows).preferred
        self.peak = max(self.peak, body)
        room = max(size.rows - self.top, 0)
        self._tallest = min(max(self._tallest, room, body), size.rows)
        return Dimension(min=0, preferred=max(room - body, 0), weight=1)

    def _rendered(self) -> None:
        """Remember where the prompt starts; the terminal may have scrolled to make room.
        Only a terminal that answered where its cursor is knows that for sure."""
        renderer = self.app.renderer
        if renderer.cpr_support == CPR_Support.SUPPORTED:
            with contextlib.suppress(HeightIsUnknownError):
                self.origin = renderer.rows_above_layout

    def _menu_fragments(self) -> list[tuple[str, str]]:
        size = self.app.output.get_size()
        # Leave the rule, the input, the key hints and the empty lines between providers
        # in view. A provider can offer hundreds of models, so only a window is drawn.
        room = max(size.rows - 10, 4)
        start = 0
        if len(self.rows) > room:
            start = min(max(self.index - room // 2, 0), len(self.rows) - room)
        shown = self.rows[start : start + room]
        rows = theme.menu_rows(self._width(), shown, self.index - start, t(_KEYS[self.kind]))
        out: list[tuple[str, str]] = []
        for index, row in enumerate(rows):
            if index:
                out.append(("", "\n"))
            out.extend(row.fragments())
        return out

    def _status_fragments(self) -> list[tuple[str, str]]:
        left = self.left + self.memory + self.notes
        row = theme.status(
            self._width(), left, context=self.context, week=self.week, plan=self.plan
        )
        return row.fragments()

    def _layout(self) -> Layout:
        menu_open = Condition(lambda: self.menu_open)
        mark = [(f"fg:{theme.ORANGE} bold", " " * theme.MARGIN + "› ")]
        line = VSplit(
            [
                Window(FormattedTextControl(mark), width=theme.INDENT, dont_extend_height=True),
                Window(BufferControl(self.buffer), wrap_lines=True, dont_extend_height=True),
                Window(width=theme.MARGIN, dont_extend_height=True),
            ]
        )
        self._body = HSplit(
            [
                Window(
                    FormattedTextControl(lambda: theme.rule(self._width()).fragments()),
                    height=1,
                ),
                line,
                ConditionalContainer(
                    Window(FormattedTextControl(self._menu_fragments), dont_extend_height=True),
                    filter=menu_open,
                ),
                ConditionalContainer(
                    Window(FormattedTextControl(self._status_fragments), height=1),
                    filter=~menu_open,
                ),
            ]
        )
        return Layout(HSplit([Window(height=self._fill), self._body]))

    # keys ----------------------------------------------------------------------------------------

    def _bindings(self) -> KeyBindings:
        keys = KeyBindings()
        menu_open = Condition(lambda: self.menu_open)
        empty = Condition(lambda: not self.buffer.text)

        def finish(event: Any, text: str) -> None:
            self.buffer.text = text
            self.buffer.append_to_history()
            event.app.exit(result=text)

        @keys.add("enter")
        def _(event: Any) -> None:
            row = self.selected
            if row is not None and row.opens and self.buffer.text != row.text:
                self._set(row.text)  # a command with a list: open it instead of running
            elif row is not None:
                finish(event, row.text)
            elif self.buffer.text.strip():
                finish(event, self.buffer.text.strip())

        @keys.add("tab", filter=menu_open)
        def _(event: Any) -> None:
            row = self.selected
            if row is not None:
                self._set(row.text)

        @keys.add("up", filter=menu_open)
        def _(event: Any) -> None:
            self.index = commands.step(self.rows, self.index, -1)

        @keys.add("down", filter=menu_open)
        def _(event: Any) -> None:
            self.index = commands.step(self.rows, self.index, 1)

        @keys.add("escape", filter=menu_open, eager=True)
        def _(event: Any) -> None:
            head, space, argument = self.buffer.text.partition(" ")
            if space and not argument.strip():
                self._set("")  # leaving a list without choosing: nothing is left behind
            else:
                self.hidden = True

        @keys.add("c-c")
        def _(event: Any) -> None:
            if self.buffer.text:
                self.buffer.reset()
            else:
                event.app.exit(result=INTERRUPT)

        @keys.add("c-d", filter=empty)
        def _(event: Any) -> None:
            event.app.exit(result=EXIT)

        return keys

    # use -----------------------------------------------------------------------------------------

    def set_plan(self, plan: list[tuple[str, float]] | None) -> None:
        if plan != self.plan:
            self.plan = plan
            if self.app.is_running:
                self.app.invalidate()

    def set_memory(self, parts: list[tuple[str, str]]) -> None:
        """What the status line says about memory. Drawn at once if the prompt is open."""
        if parts != self.memory:
            self.memory = parts
            if self.app.is_running:
                self.app.invalidate()

    def set_notes(self, parts: list[tuple[str, str]]) -> None:
        if parts != self.notes:
            self.notes = parts
            if self.app.is_running:
                self.app.invalidate()

    def interrupt_if_empty(self) -> bool:
        """Close the prompt with NOTIFY, unless something is typed in it. True if it closed."""
        if self.app.is_running and not self.buffer.text:
            self.app.exit(result=NOTIFY)
            return True
        return False

    def _before(self) -> None:
        self.buffer.reset()
        self._changed()
        self.origin, self._tallest, self.peak = None, 0, 0

    def _after(self) -> None:
        if self.origin is None:  # the terminal did not say where its cursor was
            rows = self.app.output.get_size().rows
            self.origin = max(min(self.top, rows - self._tallest), 0)

    def ask(self) -> str:
        """Show the prompt and return the line that was entered, or EXIT or INTERRUPT.

        Afterwards ``origin`` is the screen row it started on, where the transcript goes on.
        """
        self._before()
        line = self.app.run()
        self._after()
        return line

    async def ask_async(self) -> str:
        """The same, on the event loop that is running. The chat uses this, so what runs in
        the background (saving a turn to memory, the memory count) goes on while it waits."""
        self._before()
        line = await self.app.run_async()
        self._after()
        return line
