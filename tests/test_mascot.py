"""Quiff, the mascot: its pixels keep the style rules, the exports match the source, a turn's
events move it between states, and the terminal draws it in half blocks without leaving
anything behind."""

from __future__ import annotations

import asyncio
import copy
import importlib.util
import json
from pathlib import Path

import pytest

from gary import quiff
from gary.agent.events import (
    ApprovalNeeded,
    MemoryRecalled,
    TextDelta,
    ToolFinished,
    ToolStarted,
    TurnDone,
    TurnError,
)
from gary.cli import quiff as tquiff
from gary.cli import theme
from gary.cli.rolig import HEAD, RoligConsole
from gary.config import ConfigError, load_config
from tests.fake_terminal import FakeTerminal

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "design" / "mascot" / "quiff.json"


def data() -> dict:
    return json.loads(SOURCE.read_text(encoding="utf-8"))


def script():
    spec = importlib.util.spec_from_file_location("mascot_script", ROOT / "scripts" / "mascot.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# the pixels ---------------------------------------------------------------------------------------


def test_quiff_keeps_every_style_rule_in_every_state_and_size():
    source = data()
    assert quiff.problems(source) == []
    for size in quiff.SIZES:
        assert set(quiff.load(source, size)) == set(quiff.ALL)


def test_the_original_idle_and_working_frames_are_kept_as_they_were():
    source = data()
    assert len(source["idle"]) == 3 and len(source["working"]) == 4
    assert source["idle"][0][5] == "....OOOKKOOKKO.."
    full = quiff.load(source, "full")
    assert full["idle"].frames == tuple(tuple(f) for f in source["idle"])
    assert full["working"].frames == tuple(tuple(f) for f in source["working"])


def _broken(change) -> list[str]:
    source = copy.deepcopy(data())
    change(source)
    return quiff.problems(source)


def _set(frame: list[str], x: int, y: int, ch: str) -> None:
    frame[y] = frame[y][:x] + ch + frame[y][x + 1 :]


def test_the_checker_finds_what_breaks_the_rules():
    def loose(source):
        _set(source["compact"]["idle"]["frames"][0], 0, 0, "O")

    def thin_arm(source):  # a one pixel wide strand reaching out of the arm
        frame = source["compact"]["idle"]["frames"][0]
        _set(frame, 0, 3, "O")
        _set(frame, 0, 2, "O")

    def colour(source):
        _set(source["compact"]["idle"]["frames"][0], 5, 0, "R")

    def eye_on_edge(source):  # the right eye moved out to the edge of the head
        frame = source["compact"]["idle"]["frames"][0]
        for y in (4, 5):
            frame[y] = "OO..OOKKOOOOKK."

    def ragged(source):
        source["compact"]["thinking"]["frames"][1] = source["compact"]["thinking"]["frames"][1][:-1]

    def loops(source):
        source["states"]["done"]["loop"] = True

    def missing(source):
        del source["compact"]["sleeping"]

    assert any("not joined" in p for p in _broken(loose))
    assert any("thinner than 2 px" in p for p in _broken(thin_arm))
    assert any("outside the palette" in p for p in _broken(colour))
    assert any("edge of the body" in p for p in _broken(eye_on_edge))
    assert any("different sizes" in p for p in _broken(ragged))
    assert any("should not loop" in p for p in _broken(loops))
    assert any("no sleeping state" in p for p in _broken(missing))


def test_the_exports_are_up_to_date_with_quiff_json():
    mascot = script()
    source, anims = mascot.read()
    for path, text in mascot.code_outputs(source, anims).items():
        assert path.read_text(encoding="utf-8") == text, f"run scripts/mascot.py: {path}"
    manifest = json.loads((ROOT / "assets" / "mascot" / "quiff-sprites.json").read_text())
    assert set(manifest["full"]["states"]) == set(quiff.ALL)
    # the box the phone sizes Quiff by is a turn's states only: the jump flies free of it
    turn_box = quiff.box(anims["full"][name] for name in quiff.STATES)
    assert manifest["full"]["box"] == list(turn_box)
    assert manifest["compact"]["states"]["done"]["next"] == "idle"


def test_frames_play_in_a_loop_or_once():
    full = quiff.load(data(), "full")
    idle, done = full["idle"], full["done"]
    assert [idle.index(ms) for ms in (0, 449, 450, 1350)] == [0, 0, 1, 0]
    assert done.index(0) == 0 and done.index(done.duration_ms - 1) == len(done.frames) - 1
    assert done.index(done.duration_ms) is None and done.next == "idle"


def test_the_jump_crouches_flies_and_lands_in_both_sizes():
    """Crouch is squashed (lower than idle, feet on the same line), air is stretched (taller,
    tentacles trailing), land squashes again with dust that floats free of the body."""
    source = data()
    for size in quiff.SIZES:
        anims = quiff.load(source, size)
        idle = anims["idle"]
        chain = [anims[name].next for name in quiff.MOVES]
        assert chain == ["air", "land", "idle"]
        assert all(not anims[name].loop for name in quiff.MOVES)

        def rows(frame):  # top and bottom row of the body
            ys = [y for x, y in quiff.body(frame)]
            return min(ys), max(ys)

        idle_top, idle_bottom = rows(idle.frames[0])
        idle_height = idle_bottom - idle_top
        for frame in anims["crouch"].frames:
            top, bottom = rows(frame)
            assert bottom - top < idle_height  # squashed
            # the feet stay where idle's are
            assert bottom - anims["crouch"].anchor[1] == idle_bottom - idle.anchor[1]
        for frame in anims["air"].frames:
            top, bottom = rows(frame)
            assert bottom - top > idle_height  # stretched
        dusty = 0
        for frame in anims["land"].frames:
            creature = quiff.body(frame)
            dust = {
                (x, y) for y, row in enumerate(frame) for x, ch in enumerate(row) if ch == "L"
            } - creature
            dusty += len(dust)
        assert 2 <= dusty <= 6


def test_the_terminal_never_gets_the_jump():
    from gary import quiff_data

    assert set(quiff_data.STATES["full"]) == set(quiff.STATES)


def test_the_box_holds_every_state_with_the_body_in_one_place():
    full = quiff.load(data(), "full")
    left, top, width, height = quiff.box(full.values())
    for anim in full.values():
        assert -left - anim.anchor[0] >= 0 and -top - anim.anchor[1] >= 0
        assert anim.width - anim.anchor[0] <= width + left
        assert anim.height - anim.anchor[1] <= height + top


# states from events -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "state"),
    [
        ("terminal", "command"),
        ("process", "command"),
        ("read_file", "reading"),
        ("search_files", "reading"),
        ("web_fetch", "reading"),
        ("skill_view", "reading"),
        ("memory_recall", "memory"),
        ("memory_retain", "memory"),
        ("write_file", "working"),
        ("mcp_call", "working"),
    ],
)
def test_each_tool_puts_quiff_in_a_state(tool, state):
    assert quiff.tool_state(tool) == state


async def test_a_turn_moves_quiff_through_its_states():
    mood = quiff.Mood(memory=True)
    assert mood.state == "memory"  # recall runs before the model is asked
    assert mood.event(MemoryRecalled(30, 2, "ok")) == "thinking"
    assert mood.event(TextDelta("Let me look.")) == "writing"
    assert mood.event(ToolStarted("a", "terminal", "ls")) == "command"
    assert mood.event(ToolStarted("b", "read_file", "x")) == "reading"
    assert mood.event(ToolFinished("b", "read_file", False, 0.1, "")) == "command"
    assert mood.event(ToolFinished("a", "terminal", False, 0.1, "")) == "thinking"
    assert mood.event(ApprovalNeeded("c", "terminal", "rm -rf x", "deletes")) == "waiting"
    assert mood.answered("terminal", True) == "command"
    assert mood.event(ToolFinished("c", "terminal", False, 0.1, "")) == "thinking"
    assert mood.event(TurnDone("end_turn")) == "done"
    assert quiff.Mood().event(TurnDone("refusal")) == "error"
    assert quiff.Mood().event(TurnError("boom")) == "error"
    assert quiff.Mood().answered("terminal", False) == "thinking"


# the terminal -------------------------------------------------------------------------------------


def test_a_frame_is_half_blocks_two_pixels_to_a_cell():
    rows = tquiff.cells(tquiff.FULL, "idle", 0, HEAD)
    assert len(rows) == 7 and all(len(row) == 16 for row in rows)  # 16 x 13 pixels, rounded up
    assert {ch for row in rows for ch, _ in row} <= {"▀", "▄", " "}
    frame = quiff.load(data(), "full")["idle"].frames[0]
    # 13 pixel rows fill 7 cells with half a cell to spare on top, so Quiff stands on the
    # bottom: cell row r holds pixel rows 2r - 1 and 2r.
    ch, style = rows[0][3]
    assert frame[0][3] == "O" and (ch, style.fg, style.bg) == ("▄", "#E8743B", None)
    ch, style = rows[3][7]  # pixel rows 5 and 6: the eye
    assert frame[5][7] == frame[6][7] == "K" and (ch, style.fg, style.bg) == (
        "▀",
        "#111111",
        "#111111",
    )
    ch, style = rows[4][0]  # pixel rows 7 and 8 at column 0: the arm
    assert (ch, style.fg, style.bg) == ("▀", "#E8743B", "#E8743B")


def test_every_compact_state_fits_the_same_box():
    width, height = tquiff.columns(tquiff.COMPACT), tquiff.lines(tquiff.COMPACT)
    assert height == 5  # rows over the status line while a turn runs
    for state in quiff.STATES:
        rows = tquiff.cells(tquiff.COMPACT, state, 0)
        assert len(rows) == height and all(len(row) == width for row in rows)


def test_painting_in_place_saves_and_restores_the_cursor_in_both_colour_depths():
    true = tquiff.paint(3, 2, tquiff.COMPACT, "thinking", 1, theme.TRUECOLOR)
    assert true.startswith("\x1b7\x1b[4;3H") and true.endswith("\x1b8") and "38;2;" in true
    small = tquiff.paint(3, 2, tquiff.COMPACT, "thinking", 1, theme.COLORS_256)
    assert "38;2;" not in small and "38;5;" in small


def test_a_state_shows_long_enough_to_be_seen_and_a_one_shot_ends_in_idle():
    player = tquiff.Player(tquiff.COMPACT, "thinking", 0.0)
    assert not player.set("command", 0.1)  # waits: thinking has shown for 0.1 s only
    assert player.state == "thinking" and player.next_change(0.1) <= tquiff.DWELL
    player.frame(tquiff.DWELL + 0.01)
    assert player.state == "command"
    assert player.set("done", 1.0, force=True)
    done = tquiff.anims(tquiff.COMPACT)["done"]
    player.frame(1.0 + done.duration_ms / 1000 + 0.01)
    assert player.state == "idle"


class Stage:
    def __init__(self, columns: int = 100, rows: int = 30) -> None:
        self.columns, self.rows = columns, rows
        self.screen = FakeTerminal(columns, height=rows)
        self.now = 0.0
        self.console = RoligConsole(
            self.screen,
            theme.TRUECOLOR,
            columns=lambda: self.columns,
            lines=lambda: self.rows,
            clock=lambda: self.now,
            mascot=True,
        )
        self.console.window = 1_000_000


def _quiff_rows(lines: list[str]) -> list[str]:
    return [line for line in lines if "▀" in line or "▄" in line]


async def test_quiff_stands_on_the_status_line_while_a_turn_runs_and_leaves_no_trace():
    stage = Stage()
    console, screen = stage.console, stage.screen
    console.begin_turn()
    rows = screen.screen()
    assert rows[-1].startswith("  thinking 0s   Ctrl+C stops")
    assert "─" in rows[-2] and len(_quiff_rows(rows[-7:-2])) >= 4
    assert not _quiff_rows(rows[:-7])

    stage.now = 1.0
    console.tool_started(ToolStarted("t1", "terminal", "ls -la"))
    assert screen.screen()[-1].startswith("  running a command 1s")
    stage.now = 2.0
    console.tool_finished(ToolFinished("t1", "terminal", False, 0.2, "total 3"))
    stage.now = 3.0
    console.text("Done looking.")
    assert screen.screen()[-1].startswith("  writing 3s")

    stage.now = 4.0
    await console.finish(True)
    assert screen.screen()[-1].startswith("  done")
    console.end_turn()
    assert not _quiff_rows(screen.lines()) and "done" not in screen.text()
    console.stop_animating()


async def test_quiff_moves_in_place_without_redrawing_the_transcript():
    stage = Stage()
    console, screen = stage.console, stage.screen
    console.begin_turn()
    console.text("Some text that is already on the screen.")
    before = screen.written
    stage.now = 0.5  # thinking's next frame
    await asyncio.sleep(0.05)  # the animator wakes up and paints
    painted = screen.written[len(before) :]
    console.stop_animating()
    console.end_turn()
    assert painted.count("\x1b7") >= 1 and painted.endswith("\x1b8\x1b[?2026l")
    assert "Some text" not in painted  # only Quiff's cells were written


async def test_the_header_plays_while_the_first_screen_is_in_view_and_stops_after():
    stage = Stage(rows=20)
    console, screen = stage.console, stage.screen
    console.start()
    console.header_quiff(1, theme.MARGIN)

    def header(width: int) -> list[theme.Row]:
        logo = (tquiff.columns(tquiff.FULL, HEAD), tquiff.lines(tquiff.FULL, HEAD))
        rows = theme.header(
            width, version="0.1.0", model="x/y", access="key", session="ab12", cwd="~", logo=logo
        )
        tquiff.put(rows, theme.MARGIN, tquiff.FULL, "idle", console.header_frame(), HEAD)
        return [theme.Row(width), *rows]

    console.add(header)
    console.animate(asyncio.get_running_loop())
    mark = len(screen.written)
    stage.now = 0.46  # idle's second frame
    await asyncio.sleep(0.05)
    assert "\x1b[2;3H" in screen.written[mark:]  # Quiff's first row, painted in place

    for index in range(30):  # enough text to scroll the header away
        console.notice(f"line {index}")
    mark = len(screen.written)
    stage.now = 1.0
    await asyncio.sleep(0.05)
    console.stop_animating()
    assert "\x1b7" not in screen.written[mark:]  # off the screen: nothing is painted


def test_the_mascot_can_be_turned_off_and_a_bad_value_is_rejected(home):
    home.mkdir(parents=True, exist_ok=True)
    assert load_config().ui.mascot is True
    (home / "config.toml").write_text("[ui]\nmascot = false\n", encoding="utf-8")
    assert load_config().ui.mascot is False
    (home / "config.toml").write_text('[ui]\nmascot = "yes"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config()
    (home / "config.toml").write_text("[ui]\nmascott = true\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config()
