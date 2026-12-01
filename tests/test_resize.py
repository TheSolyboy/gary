"""The real ``gary`` in a pseudo-terminal, with the window changing size under it.

A pyte screen plays the terminal and answers cursor position requests. The model is a local
server (``tests/pty_gary.py``) that asks for one tool call and then answers with text and a code
block. After each resize the whole screen is checked: nothing wider than the window, one rule
above the prompt, a header that uses the full width, the prompt and status line on the last
rows, and the conversation once, reading the same as before.
"""

from __future__ import annotations

import os
import sys

import pytest

pytest.importorskip("pyte")
if sys.platform == "win32":
    pytest.skip("needs a Unix pseudo-terminal", allow_module_level=True)

from tests.pty_gary import ANSWER, SETTINGS, FakeModel, PtyGary, make_home  # noqa: E402

QUESTION = "What is in settings.toml?"
SIZES = [(150, 40), (70, 25), (100, 30)]


def _squeeze(lines: list[str]) -> str:
    """The text without any spaces, so text wrapped at another width compares equal."""
    return "".join("".join(lines).split())


ANSWER_TEXT = _squeeze([line for line in ANSWER.split("\n") if not line.startswith("```")])


@pytest.fixture
def gary(tmp_path):
    started: list[tuple[PtyGary, FakeModel]] = []

    def start(delay: float = 0.0) -> PtyGary:
        (tmp_path / "settings.toml").write_text(SETTINGS, encoding="utf-8")
        model = FakeModel(str(tmp_path / "settings.toml"), delay=delay)
        home = tmp_path / "home"
        make_home(home, model.url)
        env = {k: v for k, v in os.environ.items() if k not in ("COLUMNS", "LINES", "NO_COLOR")}
        env.update(
            GARY_HOME=str(home),
            TERM="xterm-256color",
            COLORTERM="truecolor",
            PYTHONPATH=os.pathsep.join(sys.path),
        )
        # Something on the screen before, like the shell's login banner.
        script = f"echo 'Welcome, old banner'; exec '{sys.executable}' -m gary"
        g = PtyGary(["/bin/sh", "-c", script], env, str(tmp_path), 100, 30)
        model.start()
        started.append((g, model))
        g.wait_for("context", 30)
        g.quiet()
        return g

    yield start
    for g, model in started:
        g.close()
        model.close()


def check_screen(g: PtyGary, prompt: bool = True) -> list[str]:
    """What must hold for any screen. Returns scrollback and screen together."""
    columns, rows = g.screen.columns, g.screen.lines
    screen = g.lines()
    shown = "\n".join(screen)
    assert len(screen) == rows
    # Nothing reaches the last two columns: a row that did would have been wider than the window.
    assert all(len(line.rstrip()) <= columns - 2 for line in screen), shown
    # One rule: above the prompt and the status line, or above the status line of a turn.
    rule = rows - 3 if prompt else rows - 2
    rules = [index for index, line in enumerate(screen) if line.strip().startswith("────")]
    assert rules == [rule], shown
    assert set(screen[rule].strip()) == {"─"} and len(screen[rule].rstrip()) == columns - 2
    if prompt:
        assert screen[rows - 2].startswith("  ›"), shown
        assert screen[rows - 1].startswith("  test-model"), shown
    else:  # Quiff stands on the rule, and the status line says what it does
        assert screen[rows - 1].split()[0] in ("thinking", "reading", "writing"), shown
        quiff = "".join(screen[rows - 7 : rows - 2])
        assert "▀" in quiff and set(quiff) <= set("▀▄ "), shown
    everything = [*g.scrollback(), *screen]
    assert "Welcome, old banner" not in "\n".join(everything)
    header = [line for line in everything if "Gary 0.1.0" in line]
    assert len(header) == 1 and len(header[0].rstrip()) == columns - 2, shown  # full width
    return everything


def conversation(lines: list[str]) -> tuple[int, str, int]:
    """How often the question is there, the answer without spaces, and how often the token
    count line is there."""
    first = next(i for i, line in enumerate(lines) if "The file holds" in line)
    last = next(i for i, line in enumerate(lines) if "first token" in line)
    answer = [line for line in lines[first:last] if line.strip() != "python"]
    answer = [line.replace("python", "") if "import tomllib" in line else line for line in answer]
    return (
        sum(QUESTION in line for line in lines),
        _squeeze(answer),
        sum("first token" in line for line in lines),
    )


def test_resizing_after_a_turn_lays_everything_out_again(gary):
    g = gary()
    check_screen(g)
    assert "▀" in g.lines()[1] or "▄" in g.lines()[1]  # Quiff, from the top of a cleared screen

    g.type(QUESTION + "\r")
    g.wait_for("first token", 30)
    g.quiet()
    before = conversation(check_screen(g))
    assert before == (1, ANSWER_TEXT, 1)
    assert sum("read_file" in line for line in g.lines()) == 1

    for columns, rows in SIZES:
        g.resize(columns, rows)
        g.quiet()
        lines = check_screen(g)
        assert conversation(lines) == before, "\n".join(g.lines())
        assert sum("✓ read_file" in line for line in lines) == 1


def test_resizing_in_the_middle_of_a_streamed_answer(gary):
    g = gary(delay=0.06)
    g.type(QUESTION + "\r")
    g.wait_for("three settings", 30)
    for columns, rows in SIZES:
        g.resize(columns, rows)
        g.pump(0.3)
        check_screen(g, prompt=False)
    g.wait_for("first token", 30)
    g.quiet()
    assert conversation(check_screen(g)) == (1, ANSWER_TEXT, 1)


def test_resizing_with_the_model_picker_open(gary):
    g = gary()
    g.type("/model\r")
    g.quiet()
    assert any("in use" in line for line in g.lines())
    for columns, rows in SIZES:
        g.resize(columns, rows)
        g.quiet()
        screen = g.lines()
        shown = "\n".join(screen)
        assert all(len(line.rstrip()) <= columns - 2 for line in screen), shown
        assert sum(line.strip().startswith("────") for line in screen) == 1, shown
        assert screen[-1].strip().startswith("↑↓"), shown  # the picker reaches the last row
        assert any(line.rstrip().endswith("in use") for line in screen), shown
        assert sum("Gary 0.1.0" in line for line in [*g.scrollback(), *screen]) == 1
    g.type("\x1b")
    g.pump(1.0)
    g.quiet()
    check_screen(g)
