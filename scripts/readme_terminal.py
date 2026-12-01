"""The README's terminal picture: the real `gary` chat in a pty, read by pyte, drawn with the
terminal kit from docs/design/terminal/term.py. Point it at the demo daemon's home.

    GARY_HOME=/demo/.gary uv run python scripts/readme_terminal.py OUT.png "message"
"""

from __future__ import annotations

import os
import pty
import select
import sys
import time
from pathlib import Path

import pyte

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "docs/design/terminal"))
import term  # noqa: E402

COLS, ROWS = 104, 34


def colour(value: str, default: str | None) -> str | None:
    if value in ("default", "", None):
        return default
    if len(value) == 6 and all(c in "0123456789abcdefABCDEF" for c in value):
        return f"#{value.lower()}"
    named = {
        "black": "#111111",
        "red": term.ERR,
        "green": term.OK,
        "yellow": term.O2,
        "blue": "#6cb6ff",
        "magenta": term.PUR,
        "cyan": "#6cc6d6",
        "white": term.TXT,
    }
    return named.get(value.removeprefix("bright"), default)


def main() -> None:
    out, message = sys.argv[1], sys.argv[2]
    screen = pyte.Screen(COLS, ROWS)
    stream = pyte.ByteStream(screen)
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.update(
            LANG="C.UTF-8",
            LC_ALL="C.UTF-8",
            TERM="xterm-256color",
            COLORTERM="truecolor",
            COLUMNS=str(COLS),
            LINES=str(ROWS),
        )
        os.execv(sys.executable, [sys.executable, "-m", "gary"])
    import fcntl
    import struct
    import termios

    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))

    def pump(seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            ready, _, _ = select.select([fd], [], [], 0.05)
            if ready:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    return
                stream.feed(data)
                if b"\x1b[6n" in data:  # the prompt asks where the cursor is
                    os.write(fd, f"\x1b[{screen.cursor.y + 1};{screen.cursor.x + 1}R".encode())

    pump(6)
    for ch in message:
        os.write(fd, ch.encode())
        pump(0.02)
    os.write(fd, b"\r")
    pump(float(os.environ.get("WAIT", "14")))
    # the demo's home is a throwaway folder; the picture shows it as ~
    hide = os.environ.get("HIDE_PATH", "")
    if hide:
        for y in range(ROWS):
            row = [screen.buffer[y][x] for x in range(COLS)]
            text = "".join(c.data for c in row)
            while hide in text:
                at = text.index(hide)
                row = row[:at] + [row[at]._replace(data="~")] + row[at + len(hide) :]
                row += [row[-1]._replace(data=" ")] * (COLS - len(row))
                text = "".join(c.data for c in row)
            for x in range(COLS):
                screen.buffer[y][x] = row[x]
    grid = term.Screen(COLS, ROWS)
    for y in range(ROWS):
        line = screen.buffer[y]
        for x in range(COLS):
            char = line[x]
            cell = grid.rows[y][x]
            cell.ch = char.data or " "
            cell.fg = colour(char.fg, term.TXT)
            cell.bg = colour(char.bg, None)
            cell.bold = char.bold
            if char.reverse:
                cell.fg, cell.bg = cell.bg or term.BG, cell.fg
    term.window(grid, title="gary").save(out)
    os.write(fd, b"\x04")
    print("wrote", out)


if __name__ == "__main__":
    main()
