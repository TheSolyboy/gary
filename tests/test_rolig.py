"""The styled console, checked on a terminal that understands its escape codes."""

from __future__ import annotations

import asyncio
import os
import signal
from pathlib import Path

import pytest

from gary.agent.events import (
    ApprovalNeeded,
    ContextCompacted,
    StepUsage,
    ToolFinished,
    ToolStarted,
)
from gary.cli import theme
from gary.cli.rolig import RoligConsole, tilde
from gary.providers.base import Usage
from tests.fake_terminal import FakeTerminal

ANSWER = (
    "Feilen kommer fra `datetime.utcnow()`. Den gir en advarsel i 3.13, og testene behandler "
    "advarsler som feil. Jeg bytter til **tid med tidssone**:\n\n"
    "```python\nfrom datetime import UTC, datetime\n\ndef now() -> datetime:\n"
    "    return datetime.now(UTC)\n```\n\nTestene kjører nå."
)


class Stage:
    """A console on a fake terminal, with a clock the test moves and answers it gives."""

    def __init__(self, columns: int = 100, answers: tuple[str, ...] = (), rows: int = 30) -> None:
        self.columns, self.rows = columns, rows
        self.screen = FakeTerminal(columns, height=rows)
        self.now = 0.0
        self.answers = list(answers)
        self.asked: list[str] = []
        self.console = RoligConsole(
            self.screen,
            theme.TRUECOLOR,
            columns=lambda: self.columns,
            lines=lambda: self.rows,
            clock=lambda: self.now,
            read=self._read,
        )
        self.console.window = 1_000_000

    def _read(self, question: str) -> str:
        self.asked.append(question)
        self.screen.write(question)
        answer = self.answers.pop(0)
        if answer == "^C":
            raise KeyboardInterrupt
        self.screen.write(answer + "\n")  # what the terminal shows when the user types
        return answer

    def stream(self, text: str, size: int = 5) -> None:
        for start in range(0, len(text), size):
            self.console.text(text[start : start + size])


@pytest.fixture
def stage() -> Stage:
    return Stage()


async def test_streamed_text_is_wrapped_indented_and_marked_up(stage):
    console, screen = stage.console, stage.screen
    console.begin_turn()
    stage.stream(ANSWER)
    console.end_turn()

    assert screen.lines() == [
        "    Feilen kommer fra datetime.utcnow(). Den gir en advarsel i 3.13, og testene behandler",
        "    advarsler som feil. Jeg bytter til tid med tidssone:",
        "",
        "      from datetime import UTC, datetime" + " " * 51 + "python",
        "",
        "      def now() -> datetime:",
        "          return datetime.now(UTC)",
        "",
        "    Testene kjører nå.",
        "",
    ]
    assert screen.cell("datetime.utcnow()")[1] == theme.ORANGE2  # inline code
    assert screen.cell("tid med tidssone")[3]  # bold
    assert not screen.cell("Feilen")[3] and screen.cell("Feilen")[1] is None
    assert screen.cell("from datetime")[2] == theme.PANEL  # code sits on a lifted surface
    assert "`" not in screen.text() and "**" not in screen.text()


@pytest.mark.parametrize("size", [1, 3, 16, 400])
async def test_how_the_text_is_cut_into_chunks_does_not_change_the_result(size):
    whole, pieces = Stage(), Stage()
    whole.console.text(ANSWER)
    whole.console.end_turn()
    pieces.stream(ANSWER, size)
    pieces.console.end_turn()
    assert pieces.screen.lines() == whole.screen.lines()


async def test_nothing_is_ever_written_in_the_last_two_columns():
    stage = Stage(columns=44)
    stage.console.begin_turn()
    stage.stream(ANSWER + " " + "x" * 120 + " slutt.\n\n```\n" + "y" * 90 + "\n```\n")
    stage.console.tool_started(ToolStarted("t1", "terminal", "en lang kommando " * 8))
    stage.console.tool_finished(ToolFinished("t1", "terminal", False, 1.0, "ut " * 60))
    stage.console.end_turn()
    assert max(len(line) for line in stage.screen.lines()) <= 42
    assert "x" * 38 in stage.screen.text()  # the long word is broken, not lost


async def test_the_status_line_sits_at_the_bottom_and_is_gone_afterwards(stage):
    console, screen = stage.console, stage.screen
    console.week = 1_400_000
    console.begin_turn()
    rows = screen.screen()
    assert len(rows) == 30
    assert rows[-2].strip("─ ") == "" and "─" in rows[-2]
    assert rows[-1].startswith("  ◐ answering 0s   Ctrl+C stops")
    assert rows[-1].endswith("week 1,4 M")

    console.step_usage(StepUsage(Usage(100_000, 500, 20_000, 0), "m", 300, 900))
    stage.stream("Ett avsnitt.\n\nEt til, som står midt på en linje")
    stage.now = 14.6
    await asyncio.sleep(0.4)  # the clock in the status line ticks by itself

    rows = screen.screen()
    assert rows[:4] == ["    Ett avsnitt.", "", "    Et til, som står midt på en linje", ""]
    assert all(not row for row in rows[3:-2])  # empty rows down to the status line
    assert rows[-1].startswith("  ◑ answering 14s") and "context ◼◼◼◼◼◼◼◼◼◼ 12 %" in rows[-1]
    assert (screen.row, screen.col) == (2, 0)  # back at the row that may still change

    console.end_turn()
    assert screen.lines() == ["    Ett avsnitt.", "", "    Et til, som står midt på en linje", ""]
    assert "answering" not in screen.text() and "─" not in screen.text()


async def test_a_long_answer_scrolls_and_the_status_line_stays_on_the_last_row():
    stage = Stage(rows=12)
    console, screen = stage.console, stage.screen
    console.begin_turn()
    stage.stream("".join(f"Linje {n}.\n\n" for n in range(1, 21)), size=7)
    rows = screen.screen()
    assert rows[-1].startswith("  ◐ answering") and "─" in rows[-2] and rows[-3] == ""
    assert rows[-5:-3] == ["    Linje 20.", ""]  # the text ends with an empty line
    console.end_turn()
    assert screen.lines()[-3:] == ["    Linje 20.", "", ""]
    assert [line for line in screen.lines() if line.strip()] == [
        f"    Linje {n}." for n in range(1, 21)
    ]


async def test_a_tool_call_is_one_row_that_changes_when_it_finishes(stage):
    console, screen = stage.console, stage.screen
    console.begin_turn()
    stage.stream("Jeg sjekker.")
    console.tool_started(ToolStarted("t1", "search", "utcnow i src/"))
    assert screen.lines()[2].rstrip() == "   ◐ search     utcnow i src/"
    assert screen.rows[2][2][2] is not None  # the running row is highlighted

    console.tool_finished(ToolFinished("t1", "search", False, 0.21, "src/tid.py:14: utcnow()"))
    console.tool_started(ToolStarted("t2", "terminal", "uv run pytest -q"))
    console.tool_finished(ToolFinished("t2", "terminal", True, 12.0, "2 failed"))
    console.tool_started(ToolStarted("t3", "read_file", "src/tid.py"))
    console.tool_finished(ToolFinished("t3", "read_file", False, 0.0, "[no output]"))
    stage.stream("\n\nFerdig.")
    console.end_turn()

    lines = screen.lines()
    assert lines[0] == "    Jeg sjekker." and lines[1] == ""
    assert lines[2].startswith("   ✓ search     utcnow i src/") and lines[2].endswith(" 0.2s")
    assert "src/tid.py:14: utcnow()" in lines[2]
    assert lines[3].startswith("   × terminal   uv run pytest -q") and "2 failed" in lines[3]
    assert lines[4].split() == ["✓", "read_file", "src/tid.py", "0.0s"]  # no output, no result
    assert lines[5:] == ["", "    Ferdig.", ""]
    assert screen.rows[2][2][2] is None  # a finished row is not highlighted
    assert screen.text().count("search") == 1


async def test_calls_side_by_side_each_keep_their_row_when_they_finish_out_of_order(stage):
    console, screen = stage.console, stage.screen
    console.begin_turn()
    for call_id, path in (("a", "src/one.py"), ("b", "src/two.py"), ("c", "src/three.py")):
        console.tool_started(ToolStarted(call_id, "read_file", path))
    console.tool_finished(ToolFinished("b", "read_file", False, 0.1, "two"))
    console.tool_finished(ToolFinished("c", "read_file", True, 0.2, "no such file"))
    lines = screen.lines()
    assert lines[0].startswith("   ◐ read_file  src/one.py")  # still running, still here
    assert lines[1].startswith("   ✓ read_file  src/two.py") and "two" in lines[1]
    assert lines[2].startswith("   × read_file  src/three.py") and "no such file" in lines[2]
    console.tool_finished(ToolFinished("a", "read_file", False, 0.3, "one"))
    console.end_turn()

    lines = screen.lines()
    assert [line.split()[:3] for line in lines[0:3]] == [
        ["✓", "read_file", "src/one.py"],
        ["✓", "read_file", "src/two.py"],
        ["×", "read_file", "src/three.py"],
    ]
    assert screen.text().count("src/one.py") == 1  # changed in place, never a second row


async def test_the_task_list_is_shown_whole_then_only_what_changed(stage):
    console, screen = stage.console, stage.screen
    console.begin_turn()
    steps = [
        {"content": "Read the code", "status": "in_progress"},
        {"content": "Fix the bug", "status": "pending"},
    ]
    console.todos(steps)
    console.todos(
        [{"content": "Read the code", "status": "completed"}, steps[1]],
    )
    console.end_turn()
    text = [line.strip() for line in screen.lines() if line.strip()]
    assert text == [
        "≡ Tasks 0 of 2 done",
        "◐ Read the code",
        "○ Fix the bug",
        "≡ Tasks 1 of 2 done",
        "✓ Read the code",
    ]


async def test_an_approval_blocks_and_a_no_is_shown_on_the_row():
    stage = Stage(answers=("n",))
    console, screen = stage.console, stage.screen
    console.begin_turn()
    console.tool_started(ToolStarted("t1", "terminal", "rm -rf ./build"))
    request = ApprovalNeeded("t1", "terminal", "rm -rf ./build", "deletes files recursively")

    assert console.ask_approval(request) is False

    assert len(stage.asked) == 1  # it waited for the answer
    console.tool_finished(ToolFinished("t1", "terminal", True, 0.0, "The user denied this."))
    console.end_turn()
    lines = screen.lines()
    assert lines[0].split() == ["●", "terminal", "rm", "-rf", "./build", "waiting", "for", "you"]
    assert lines[2] == "  ▌ Needs approval  deletes files recursively"
    assert lines[4] == "  ▌   $ rm -rf ./build"
    assert lines[5].startswith("  ▌   in ")
    assert lines[7].startswith("  ▌ Run it?    y  yes    n  no   Enter means no")
    assert lines[9].split()[:2] == ["×", "terminal"] and "denied" in lines[9]
    assert "answering" not in screen.text()


@pytest.mark.parametrize("answer", ["y", "yes", "Y"])
async def test_a_yes_runs_the_call_and_the_row_goes_on(answer):
    stage = Stage(answers=(answer,))
    console, screen = stage.console, stage.screen
    console.begin_turn()
    console.tool_started(ToolStarted("t1", "terminal", "rm -rf ./build"))
    request = ApprovalNeeded("t1", "terminal", "rm -rf ./build", "deletes files recursively")

    assert console.ask_approval(request) is True

    assert screen.lines()[9].split()[:2] == ["◐", "terminal"]  # running again, under the block
    assert "answering" in screen.lines()[-1]  # and the status line is back
    console.tool_finished(ToolFinished("t1", "terminal", False, 0.3, "[no output]"))
    console.end_turn()
    assert screen.lines()[9].split() == ["✓", "terminal", "rm", "-rf", "./build", "0.3s"]


@pytest.mark.parametrize("answer", ["", "nei", "x", "jaa"])
async def test_anything_but_yes_is_a_no(answer):
    stage = Stage(answers=(answer,))
    request = ApprovalNeeded("t1", "terminal", "rm -rf ./build", "sletter filer")
    stage.console.tool_started(ToolStarted("t1", "terminal", "rm -rf ./build"))
    assert stage.console.ask_approval(request) is False


async def test_ctrl_c_at_the_question_stops_the_turn_and_leaves_a_clean_line():
    stage = Stage(answers=("^C",))
    console, screen = stage.console, stage.screen
    console.begin_turn()
    console.tool_started(ToolStarted("t1", "terminal", "rm -rf ./build"))
    request = ApprovalNeeded("t1", "terminal", "rm -rf ./build", "sletter filer")
    with pytest.raises(KeyboardInterrupt):
        console.ask_approval(request)
    console.end_turn()
    console.notice("Stopped.")
    assert screen.lines()[-2] == "    Stopped."
    assert "answering" not in screen.text()


async def test_notices_errors_and_token_counts_stand_apart_from_the_text(stage):
    console, screen = stage.console, stage.screen
    console.begin_turn()
    stage.stream("Et svar.")
    console.compacted(ContextCompacted(600_000, 150_000, True), "Komprimerte økta.")
    console.end_turn()
    console.error("Error: kvoten er brukt opp")
    console.stats("first token 412 ms, 10 in, 5 out")
    console.info("/new             Start a new session\n/usage           Tokens")
    console.gap()
    console.gap()

    assert screen.lines() == [
        "    Et svar.",
        "",
        "    Komprimerte økta.",
        "  × Error: kvoten er brukt opp",
        "    first token 412 ms, 10 in, 5 out",
        "    /new             Start a new session",
        "    /usage           Tokens",
        "",
        "",
    ]
    assert console.context == 0.15
    assert screen.cell("× Error")[1] == theme.RED
    assert screen.cell("first token")[1] == theme.DIM


async def test_256_colours_are_used_when_that_is_all_there_is():
    screen = FakeTerminal()
    console = RoligConsole(screen, theme.COLORS_256, columns=lambda: 100, read=lambda q: "")
    console.text("Se `kode` her.\n")
    console.tool_started(ToolStarted("t1", "search", "x"))
    console.end_turn()
    assert screen.cell("kode")[1] == "256:215"
    assert "38;2;" not in screen.written and "48;2;" not in screen.written


def _words(lines: list[str]) -> list[str]:
    """The words on the rows. The language of a code block is left out: it is shown only
    where the window has room for it."""
    return [word for word in " ".join(lines).split() if word != "python"]


async def _turn(stage: Stage, resize_to: tuple[int, int] | None = None) -> None:
    """A whole chat turn. With ``resize_to`` the window changes size in the middle of the
    streamed answer."""
    console = stage.console
    console.add(
        lambda width: theme.header(
            width, version="0.1.0", model="claude/x", access="key", session="ab12", cwd="~"
        )
    )
    console.add(lambda width: theme.message(width, "Rydd opp i testene, takk"))
    console.begin_turn()
    console.tool_started(ToolStarted("t1", "search", "utcnow i src/"))
    console.tool_finished(ToolFinished("t1", "search", False, 0.21, "src/tid.py:14"))
    half = len(ANSWER) // 2
    stage.stream(ANSWER[:half])
    if resize_to is not None:
        stage.columns, stage.rows = resize_to
        console.check_size()
    stage.stream(ANSWER[half:])
    console.end_turn()
    console.stats("first token 412 ms, 10 in, 5 out")


@pytest.mark.parametrize("size", [(150, 40), (60, 25), (44, 12)])
async def test_a_resize_lays_out_everything_again_for_the_new_width(size):
    stage = Stage()
    await _turn(stage)
    before = stage.screen.lines()

    stage.columns, stage.rows = size
    stage.screen.resize(*size)
    stage.console.check_size()

    after = stage.screen.lines()
    width = size[0]
    assert "\x1b[3J" in stage.screen.written  # the old layout is gone from the scrollback too
    assert max(len(line) for line in after) <= width - 2
    assert after[0].endswith("session ab12") and len(after[0]) == width - 2  # full width
    assert after.count("") >= 3 and _words(after) != []
    # The conversation reads the same. Only the tool row is cut to fit the window.
    tool = next(i for i, line in enumerate(before) if "search" in line)
    tool_after = next(i for i, line in enumerate(after) if "search" in line)
    assert _words(before[:tool]) == _words(after[:tool_after])
    assert _words(before[tool + 1 :]) == _words(after[tool_after + 1 :])
    assert stage.screen.text().count("search") == 1


async def test_a_resize_in_the_middle_of_the_answer_looks_like_it_started_at_that_size():
    resized = Stage()
    await _turn(resized, resize_to=(60, 20))
    fresh = Stage(columns=60, rows=20)
    await _turn(fresh)
    assert resized.screen.lines() == fresh.screen.lines()


@pytest.mark.skipif(not hasattr(signal, "SIGWINCH"), reason="no SIGWINCH on this platform")
async def test_sigwinch_during_a_turn_redraws_with_the_status_line_at_the_bottom(stage):
    console, screen = stage.console, stage.screen
    console.begin_turn()
    stage.stream("Et svar som kommer i biter.\n\nOg en linje til")
    stage.columns, stage.rows = 70, 20
    screen.resize(70, 20)
    os.kill(os.getpid(), signal.SIGWINCH)
    await asyncio.sleep(0.2)

    rows = screen.screen()
    assert screen.written.count("\x1b[3J") == 1
    assert len(rows) == 20 and rows[-1].startswith("  ◐ answering") and "─" in rows[-2]
    assert [row for row in rows if "─" in row] == [rows[-2]]  # the rule is there once
    assert rows[:3] == ["    Et svar som kommer i biter.", "", "    Og en linje til"]
    console.end_turn()
    assert signal.getsignal(signal.SIGWINCH) in (signal.SIG_DFL, None)


@pytest.mark.skipif(not hasattr(signal, "SIGWINCH"), reason="no SIGWINCH on this platform")
async def test_a_resize_while_the_question_waits_draws_the_question_again():
    stage = Stage(answers=("n",))
    console, screen = stage.console, stage.screen

    def read(question: str) -> str:
        screen.write(question)
        stage.columns, stage.rows = 80, 24
        screen.resize(80, 24)
        os.kill(os.getpid(), signal.SIGWINCH)  # the handler runs before this returns
        screen.write("n\n")
        return "n"

    console._read = read
    console.begin_turn()
    console.tool_started(ToolStarted("t1", "terminal", "rm -rf ./build"))
    request = ApprovalNeeded("t1", "terminal", "rm -rf ./build", "deletes files recursively")
    assert console.ask_approval(request) is False
    console.end_turn()

    lines = screen.lines()
    assert "\x1b[3J" in screen.written
    assert sum("Run it?" in line for line in lines) == 1
    assert next(line for line in lines if "Run it?" in line).rstrip().endswith("Enter means no  n")
    assert max(len(line) for line in lines) <= 78


def test_the_home_directory_is_a_tilde(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert tilde(tmp_path) == "~"
    assert tilde(tmp_path / "kode" / "gary") == "~/kode/gary"
    assert tilde(Path("/srv/annet")) == "/srv/annet"


def test_a_server_that_is_off_is_one_quiet_line_and_a_failing_one_an_error(stage):
    from gary.cli.chat import report_mcp

    report_mcp(
        stage.console,
        [
            ("laptop", "no answer within 4 s"),
            ("cinebrain", "HTTP 401: unauthorized"),
            ("nas", "down at a recent start, tried again when its tools are needed"),
        ],
    )
    lines = [line for line in stage.screen.lines() if line]
    assert lines == [
        "    MCP servers laptop, nas are off. Gary tries them again when their tools are needed.",
        "  × MCP server cinebrain is not answering: HTTP 401: unauthorized",
    ]
    assert stage.screen.cell("MCP servers laptop")[1] == theme.DIM
    report_mcp(stage.console, [("laptop", "ConnectError: [Errno 113] No route to host")])
    assert "    MCP server laptop is off. Gary tries it again when its tools are needed." in (
        stage.screen.lines()
    )
