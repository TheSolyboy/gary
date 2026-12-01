"""Enough of a terminal to see what Gary's escape codes leave on the screen.

It understands what ``gary/cli/rolig.py`` writes: text, newline and carriage return, cursor up,
cursor to a column or to a place on the screen, saving and restoring the cursor (Quiff draws
itself in place that way), erase to the end of the screen, erase a line, clear the screen and
the scrollback, and colours. Each cell keeps its character and its style, so a test can ask
for the plain text of the screen or for how a single cell looks.

With a ``height`` it is a window of that many rows over its scrollback: a newline on the last
row scrolls, and the cursor cannot go above the top row. Without one, it is a window that never
ends, which is the simplest to read in a test.
"""

from __future__ import annotations

import re

from gary.cli.theme import cell_width

_CSI = re.compile(r"\x1b\[(\??)([0-9;]*)([A-Za-z])")

Cell = tuple[str, str | None, str | None, bool]  # character, foreground, background, bold
EMPTY: Cell = (" ", None, None, False)


class FakeTerminal:
    def __init__(self, columns: int = 100, height: int | None = None) -> None:
        self.columns = columns
        self.height = height
        self.rows: list[list[Cell]] = [[] for _ in range(height or 1)]
        self.row = 0  # the cursor, as an index into ``rows``
        self.col = 0
        self.fg: str | None = None
        self.bg: str | None = None
        self.bold = False
        self.saved: tuple[int, int, str | None, str | None, bool] | None = None
        self.written = ""  # everything, as it was sent

    def isatty(self) -> bool:
        return True

    def flush(self) -> None:
        pass

    def resize(self, columns: int, height: int) -> None:
        """A new window size. Rows are added at the bottom when it grows; nothing is wrapped
        again, so whatever is drawn next decides what it looks like."""
        self.columns, self.height = columns, height
        while len(self.rows) < height:
            self.rows.append([])

    @property
    def top(self) -> int:
        """The index of the first row of the window; the rows before it are scrollback."""
        return len(self.rows) - self.height if self.height else 0

    def write(self, data: str) -> None:
        self.written += data
        position = 0
        while position < len(data):
            if data.startswith("\x1b7", position):  # save the cursor
                self.saved = (self.row - self.top, self.col, self.fg, self.bg, self.bold)
                position += 2
                continue
            if data.startswith("\x1b8", position):  # and restore it
                assert self.saved is not None, "restored a cursor that was never saved"
                row, self.col, self.fg, self.bg, self.bold = self.saved
                self.row = self.top + row
                position += 2
                continue
            code = _CSI.match(data, position)
            if code:
                self._control(code.group(1), code.group(2), code.group(3))
                position = code.end()
                continue
            ch = data[position]
            position += 1
            if ch == "\n":  # a terminal in its normal mode also returns to the first column
                self.row += 1
                self.col = 0
                while len(self.rows) <= self.row:
                    self.rows.append([])
            elif ch == "\r":
                self.col = 0
            else:
                self._put(ch)

    def _put(self, ch: str) -> None:
        size = cell_width(ch)
        if size == 0:
            return
        assert self.col + size <= self.columns, f"wrote past column {self.columns}: {ch!r}"
        line = self.rows[self.row]
        while len(line) < self.col + size:
            line.append(EMPTY)
        line[self.col] = (ch, self.fg, self.bg, self.bold)
        if size == 2:
            line[self.col + 1] = ("", self.fg, self.bg, self.bold)
        self.col += size

    def _control(self, private: str, arguments: str, final: str) -> None:
        numbers = [int(n) if n else 0 for n in arguments.split(";")] if arguments else []
        first = numbers[0] if numbers else 0
        if private:
            assert arguments == "2026" and final in "hl", f"unexpected mode: ?{arguments}{final}"
        elif final == "A":
            self.row = max(self.row - (first or 1), self.top)
        elif final == "G":
            self.col = (first or 1) - 1
        elif final == "H":
            row, col = (numbers + [1, 1])[:2] if numbers else (1, 1)
            assert self.height or row == 1, "a place on the screen needs a window height"
            self.row, self.col = self.top + max(row, 1) - 1, max(col, 1) - 1
            while len(self.rows) <= self.row:
                self.rows.append([])
        elif final == "J":
            if first == 0:
                del self.rows[self.row][self.col :]
                for index in range(self.row + 1, len(self.rows)):
                    self.rows[index] = []
            elif first == 2:
                for index in range(self.top, len(self.rows)):
                    self.rows[index] = []
            elif first == 3:
                top = self.top
                del self.rows[:top]
                self.row -= top
            else:
                raise AssertionError(f"unexpected erase: {first}J")
        elif final == "K":
            assert first == 2, "only erase-line is used"
            self.rows[self.row] = []
        elif final == "m":
            self._style(numbers or [0])
        else:
            raise AssertionError(f"unexpected escape code: {arguments}{final}")

    def _style(self, numbers: list[int]) -> None:
        index = 0
        while index < len(numbers):
            code = numbers[index]
            if code == 0:
                self.fg, self.bg, self.bold = None, None, False
            elif code == 1:
                self.bold = True
            elif code in (38, 48) and numbers[index + 1] == 2:
                colour = "#{:02x}{:02x}{:02x}".format(*numbers[index + 2 : index + 5])
                if code == 38:
                    self.fg = colour
                else:
                    self.bg = colour
                index += 4
            elif code in (38, 48) and numbers[index + 1] == 5:
                colour = f"256:{numbers[index + 2]}"
                if code == 38:
                    self.fg = colour
                else:
                    self.bg = colour
                index += 2
            else:
                raise AssertionError(f"unexpected colour code: {numbers}")
            index += 1

    # what a test looks at ------------------------------------------------------------------------

    def _text(self, line: list[Cell]) -> str:
        return "".join(cell[0] for cell in line).rstrip()

    def lines(self) -> list[str]:
        """Scrollback and window, down to the cursor or the last row with something on it."""
        lines = [self._text(line) for line in self.rows]
        end = len(lines)
        while end > self.row + 1 and not lines[end - 1]:
            end -= 1
        return lines[:end]

    def screen(self) -> list[str]:
        """The window only, every row of it."""
        return [self._text(line) for line in self.rows[self.top :]]

    def text(self) -> str:
        return "\n".join(self.lines()).rstrip("\n")

    def find(self, needle: str) -> tuple[int, int]:
        """The row and column where a piece of text starts."""
        for index, line in enumerate(self.lines()):
            if needle in line:
                return index, line.index(needle)
        raise AssertionError(f"{needle!r} is not on the screen:\n{self.text()}")

    def cell(self, needle: str) -> Cell:
        """The first cell of a piece of text, with its colours."""
        row, col = self.find(needle)
        return self.rows[row][col]
