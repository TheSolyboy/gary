from __future__ import annotations

import pytest

from gary.cli import commands, theme
from gary.cli.commands import MenuContext, ModelGroup
from gary.cli.theme import Row


def test_a_row_is_written_by_column_and_right_aligned():
    row = Row(30)
    end = row.put(2, "Gary", "b")
    row.put(end + 1, "0.1", "d")
    start = row.right(28, "c4e1", "m")

    assert (end, start) == (6, 24)
    assert row.plain() == "  Gary 0.1              c4e1"
    assert [text for text, _ in row.spans()] == ["  ", "Gary", " ", "0.1", " " * 14, "c4e1"]
    assert row.spans()[1][1].bold and row.spans()[3][1].fg == theme.DIM


def test_text_outside_the_row_is_dropped_and_wide_characters_take_two_cells():
    row = Row(8)
    assert row.put(5, "abcdef") == 11
    assert row.plain() == "     abc"

    row = Row(10)
    assert row.put(0, "日本") == 4
    assert row.put(4, "a") == 5
    assert theme.text_width("日本a") == 5
    assert theme.cell_width("́") == 0  # a combining accent takes no cell


def test_a_fill_is_kept_under_text_written_later():
    row = Row(10)
    row.fill(2, 8, theme.PANEL)
    row.put(3, "kode")
    assert all(style.bg == theme.PANEL for _, style in row.cells[2:8])
    assert row.cells[1][1].bg is None and row.cells[8][1].bg is None
    assert row.plain() == "   kode "  # the filled cells are kept, the empty ones after are not


def test_clip_and_wrap_count_cells():
    assert theme.clip("kort", 10) == "kort"
    assert theme.clip("en lang tekst her", 8) == "en lang…"
    assert theme.wrap("en to tre fire fem", 9) == ["en to tre", "fire fem"]
    assert theme.wrap("første\n\nandre", 20) == ["første", "", "andre"]
    assert theme.wrap("x" * 25, 10) == ["x" * 10, "x" * 10, "x" * 5]
    assert all(theme.text_width(line) <= 12 for line in theme.wrap("ord " * 30 + "y" * 40, 12))


def test_colours_depend_on_what_the_terminal_says():
    assert theme.color_depth({"COLORTERM": "truecolor"}) == theme.TRUECOLOR
    assert theme.color_depth({"WT_SESSION": "abc"}) == theme.TRUECOLOR
    assert theme.color_depth({"TERM": "xterm-direct"}) == theme.TRUECOLOR
    assert theme.color_depth({"TERM": "xterm-256color"}) == theme.COLORS_256
    assert theme.color_depth({}) == theme.COLORS_256

    orange = theme.look("o")
    assert theme.sgr(orange, theme.TRUECOLOR) == "\x1b[0;38;2;242;144;43m"
    assert theme.sgr(orange, theme.COLORS_256) == "\x1b[0;38;5;208m"
    assert theme.sgr(theme.look("o2 b"), theme.COLORS_256) == "\x1b[0;1;38;5;215m"
    assert theme.nearest_256("#000000") == 16 and theme.nearest_256("#ffffff") == 231
    assert 232 <= theme.nearest_256(theme.PANEL) <= 255  # the panels become a dark grey


def test_a_row_as_escape_codes_resets_after_every_styled_run():
    row = Row(12)
    row.put(0, "a")
    row.put(2, "b", "o")
    assert row.ansi(theme.TRUECOLOR) == "a \x1b[0;38;2;242;144;43mb\x1b[0m"
    assert Row(12).ansi(theme.TRUECOLOR) == ""
    assert row.fragments() == [("", "a "), ("fg:#f2902b", "b")]


def test_the_logo_is_the_dotted_g_in_braille():
    assert theme.braille(theme.G) == ["⡎⣉⡂", "⠣⠤⠃"]


@pytest.mark.parametrize("width", [60, 80, 100, 140])
def test_the_header_fits_any_width(width):
    top, bottom = theme.header(
        width,
        version="0.1.0",
        model="claude/claude-sonnet-5-5",
        access=commands.SUBSCRIPTION,
        session="c4e1",
        cwd="~/kode/et/ganske/langt/prosjektnavn/som/ikke/far/plass",
    )
    assert top.plain().startswith("   ⡎⣉⡂   Gary 0.1.0")
    assert top.plain().endswith("session c4e1") and len(top.plain()) == width - 2
    assert "claude/claude-sonnet-5-5  subscription" in bottom.plain()
    assert len(bottom.plain()) <= width - 2
    if width < 140:
        assert bottom.plain().endswith("…")  # the folder is cut, never the model
    else:
        assert bottom.plain().endswith("/far/plass")


def test_a_tool_call_is_one_row_and_the_active_one_is_highlighted():
    done = theme.tool_row(100, "search", "utcnow i src/", "3 treff", "0.2s", theme.DONE)
    text = done.plain()
    assert text.startswith("   ✓ search     utcnow i src/ ") and text.endswith(" 0.2s")
    assert (text.index("3 treff"), len(text)) == (46, 97)
    assert done.cells[3][1].fg == theme.GREEN and done.cells[2][1].bg is None

    running = theme.tool_row(100, "terminal", "uv run pytest -q", "", "", theme.RUNNING)
    assert running.plain().rstrip() == "   ◐ terminal   uv run pytest -q"
    assert running.cells[2][1].bg is not None  # the fade starts at the left margin
    assert running.cells[97][1].bg is None  # and is gone before the right one
    assert running.cells[5][1].bold

    failed = theme.tool_row(100, "terminal", "false", "exit code 1", "0.1s", theme.FAILED)
    assert "× terminal" in failed.plain() and failed.cells[3][1].fg == theme.RED


def test_long_tool_names_and_calls_never_run_into_each_other():
    row = theme.tool_row(
        80, "memory_reflect", "hva vet vi om serveren og alt som kjører på den i dag",
        "et langt svar som ikke får plass på raden i det hele tatt", "12.5s", theme.DONE,
    )  # fmt: skip
    text = row.plain()
    assert text.startswith("   ✓ memory_reflect  hva vet vi om")
    assert text.endswith("12.5s") and len(text) == 77
    assert "…" in text


def test_the_status_line_drops_what_does_not_fit():
    left = [("claude-sonnet-5-5", "m"), ("subscription", "d")]
    wide = theme.status(100, left, context=0.12, week=1_400_000).plain()
    assert wide.startswith("  claude-sonnet-5-5 subscription")
    assert wide.endswith("context ◼◼◼◼◼◼◼◼◼◼ 12 %   week 1,4 M")

    narrow = theme.status(80, left, context=0.12, week=1_400_000).plain()
    assert narrow.endswith("context ◼◼◼◼◼◼◼◼◼◼ 12 %") and "uke" not in narrow

    assert "context" not in theme.status(100, left, context=None, week=None).plain()
    assert theme.status(100, left, context=0.0).plain().endswith(" 0 %")
    assert theme.status(100, left, context=0.001).plain().endswith(" 1 %")


def test_the_context_meter_fills_with_use():
    def filled(fraction: float) -> int:
        row = Row(12)
        theme.meter(row, 0, fraction)
        return sum(1 for _, style in row.cells[:10] if style.fg != theme.NO_DOT)

    assert [filled(f) for f in (0.0, 0.01, 0.12, 0.5, 1.0, 3.0)] == [0, 1, 1, 5, 10, 10]


def test_token_counts_are_shortened_the_norwegian_way():
    assert [theme.compact_number(n) for n in (0, 950, 12_400, 1_400_000, 23_000_000)] == [
        "0", "950", "12 k", "1,4 M", "23,0 M",
    ]  # fmt: skip


def test_the_menu_lays_out_commands_models_and_sessions():
    context = MenuContext(
        groups=[
            ModelGroup("claude", commands.SUBSCRIPTION, ("claude-opus-5-5", "claude-sonnet-5-5")),
            ModelGroup("lokal", commands.NO_KEY, ("qwen3:14b",)),
        ],
        model="claude/claude-sonnet-5-5",
    )
    rows = commands.menu("/mo", context)
    lines = [row.plain() for row in theme.menu_rows(100, rows, 0, "taster")]
    assert lines[0].startswith("   › /model [name]      Switch model")
    assert lines[1:] == ["", "    taster"]

    rows = commands.menu("/model ", context)
    drawn = theme.menu_rows(100, rows, 1, "taster")
    lines = [row.plain() for row in drawn]
    assert lines[0] == "    claude  subscription "  # the chip has a space on each side
    assert lines[1].rstrip() == "   ›   claude-opus-5-5"
    assert lines[2].startswith("     ● claude-sonnet-5-5") and lines[2].endswith("in use")
    assert lines[3] == "" and lines[4] == "    lokal  no key "
    assert drawn[1].cells[2][1].bg is not None and drawn[2].cells[2][1].bg is None

    assert [row.plain() for row in theme.menu_rows(100, [], -1, "taster")][0] == "    No matches."


def test_the_approval_block_shows_the_command_and_where_it_runs():
    lines = [
        row.plain()
        for row in theme.approval(
            100, "terminal", "rm -rf ./build", "deletes files recursively", "~/kode/notatapp"
        )
    ]
    assert lines[0] == "  ▌ Needs approval  deletes files recursively"
    assert lines[2].rstrip() == "  ▌   $ rm -rf ./build"
    assert lines[3] == "  ▌   in ~/kode/notatapp"
    question = theme.approval_question(100).plain()
    assert question.startswith("  ▌ Run it?    y  yes    n  no   Enter means no")

    other = theme.approval(100, "write_file", "/etc/hosts", "skriver utenfor mappa", "~")
    assert other[2].plain().rstrip() == "  ▌   write_file  /etc/hosts"
