"""The prompt with its slash menu, driven by keys through a pipe instead of a keyboard."""

from __future__ import annotations

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from gary.cli import commands, theme
from gary.cli.commands import MenuContext, ModelGroup
from gary.cli.prompt import EXIT, INTERRUPT, Prompt, history_file
from gary.store import Session

UP, DOWN, ESC, ENTER, TAB, CTRL_C, CTRL_D = "\x1b[A", "\x1b[B", "\x1b", "\r", "\t", "\x03", "\x04"


def context() -> MenuContext:
    return MenuContext(
        groups=[
            ModelGroup("claude", commands.SUBSCRIPTION, ("claude-opus-5-5", "claude-sonnet-5-5")),
            ModelGroup("anthropic", commands.KEY, ("claude-opus-5-5",)),
        ],
        sessions=[
            Session("20261123-140211-c4e1", "default", "Testene feiler", "a/b", "", 0.0, 2.0),
            Session("20261122-091500-9a0b", "default", "Rydd opp", "a/b", "", 0.0, 1.0),
        ],
        model="claude/claude-sonnet-5-5",
        session_id="20261123-140211-c4e1",
    )


@pytest.fixture
def keys():
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        yield pipe


def ask(keys, typed: str, history=None) -> tuple[str, Prompt]:
    prompt = Prompt(theme.TRUECOLOR, history, input=keys, output=DummyOutput())
    prompt.menu = context()
    keys.send_text(typed)
    return prompt.ask(), prompt


def test_plain_text_is_returned_when_enter_is_pressed(keys):
    assert ask(keys, "hei gary" + ENTER)[0] == "hei gary"
    assert (
        ask(keys, ENTER + "   " + ENTER + "etter tomme linjer" + ENTER)[0] == "etter tomme linjer"
    )


def test_enter_runs_the_command_the_cursor_is_on(keys):
    assert ask(keys, "/" + ENTER)[0] == "/help"  # the first one is chosen from the start
    assert ask(keys, "/" + DOWN + ENTER)[0] == "/new"
    assert ask(keys, "/" + UP + ENTER)[0] == "/exit"  # up from the top wraps to the bottom
    assert ask(keys, "/usa" + ENTER)[0] == "/usage"
    assert ask(keys, "/us" + ENTER)[0] == "/usage"  # the English name finds it too
    assert ask(keys, "/finnesikke" + ENTER)[0] == "/finnesikke"  # the chat says it is unknown


def test_tab_completes_without_running(keys):
    line, prompt = ask(keys, "/com" + TAB + CTRL_C + "noe annet" + ENTER)
    assert line == "noe annet"  # Tab filled in /komprimer, Ctrl+C cleared the line

    line, _ = ask(keys, "/com" + TAB + ENTER)
    assert line == "/compress"


def test_modell_without_a_name_opens_the_picker_on_the_model_in_use(keys):
    line, _ = ask(keys, "/mo" + ENTER + ENTER)
    assert line == "/model claude/claude-sonnet-5-5"

    line, _ = ask(keys, "/model" + ENTER + UP + ENTER)
    assert line == "/model claude/claude-opus-5-5"

    line, _ = ask(keys, "/model" + ENTER + DOWN + ENTER)  # down passes the heading
    assert line == "/model anthropic/claude-opus-5-5"


def test_typing_filters_the_picker_and_an_unlisted_name_is_passed_on(keys):
    line, _ = ask(keys, "/model anthropic" + ENTER)
    assert line == "/model anthropic/claude-opus-5-5"

    line, _ = ask(keys, "/model lokal/qwen3:14b" + ENTER)
    assert line == "/model lokal/qwen3:14b"  # nothing matches, so what was typed is used


def test_a_session_can_be_picked_for_a_resume(keys):
    line, _ = ask(keys, "/res" + ENTER + DOWN + ENTER)
    assert line == "/resume 20261122-091500-9a0b"
    line, _ = ask(keys, "/resume rydd" + ENTER)
    assert line == "/resume 20261122-091500-9a0b"


def test_the_menu_state_follows_what_is_typed(keys):
    prompt = Prompt(theme.TRUECOLOR, None, input=keys, output=DummyOutput())
    prompt.menu = context()

    prompt.buffer.text = "/"
    assert prompt.menu_open and prompt.kind == commands.COMMAND and len(prompt.rows) == 16
    assert prompt.selected.label == "/help"

    prompt.buffer.text = "/mo"
    assert [row.label for row in prompt.rows] == ["/model"]

    prompt.buffer.text = "/model son"
    assert prompt.kind == commands.MODEL and prompt.selected.label == "claude-sonnet-5-5"

    prompt.buffer.text = "hei"
    assert not prompt.menu_open and prompt.selected is None

    prompt.buffer.text = "/new"
    prompt.hidden = True  # what Esc does
    assert not prompt.menu_open
    prompt.buffer.text = "/n"
    assert prompt.menu_open  # typing brings it back


def test_the_menu_and_the_status_line_are_drawn_from_the_same_rows_as_the_pictures(keys):
    prompt = Prompt(theme.TRUECOLOR, None, input=keys, output=DummyOutput())
    prompt.menu = context()
    prompt.left = [("claude-sonnet-5-5", "m"), ("subscription", "d")]
    prompt.context, prompt.week = 0.12, 1_400_000

    status = "".join(text for _, text in prompt._status_fragments())
    assert status.startswith("  claude-sonnet-5-5 subscription") and status.endswith("12 %")

    prompt.buffer.text = "/model "
    drawn = "".join(text for _, text in prompt._menu_fragments()).split("\n")
    assert drawn[0].startswith("    claude  subscription")
    assert (
        drawn[2].startswith("   ›   ● claude-sonnet-5-5") is False
    )  # the dot sits before the name
    assert drawn[2].startswith("   › ● claude-sonnet-5-5") and drawn[2].endswith("in use")
    assert drawn[-1].startswith("    ↑↓ select   Enter switch")


def test_ctrl_c_and_ctrl_d_on_an_empty_line(keys):
    assert ask(keys, CTRL_C)[0] == INTERRUPT
    assert ask(keys, CTRL_D)[0] == EXIT
    assert ask(keys, "halvveis" + CTRL_C + CTRL_D)[0] == EXIT  # Ctrl+C first clears the line


def test_history_is_kept_between_runs(keys, tmp_path):
    path = history_file(tmp_path / "gary-home")
    assert path.is_file()

    assert ask(keys, "første melding" + ENTER, path)[0] == "første melding"
    assert ask(keys, "/usage" + ENTER, path)[0] == "/usage"

    # A new prompt, as after a restart, has the lines for arrow up, newest first.
    restarted = Prompt(theme.TRUECOLOR, path, input=keys, output=DummyOutput())
    assert list(restarted.buffer.history.load_history_strings()) == ["/usage", "første melding"]


def test_the_open_picker_takes_new_models_without_moving_the_cursor(keys):
    """The providers answer in the background. If the picker is open when the answer comes,
    the new models appear and the cursor stays on the model it was on."""
    import threading
    import time

    prompt = Prompt(theme.TRUECOLOR, None, input=keys, output=DummyOutput())
    prompt.menu = MenuContext(
        groups=[ModelGroup("claude", commands.SUBSCRIPTION, ("claude-sonnet-5-5",))],
        model="claude/claude-sonnet-5-5",
    )
    more = [ModelGroup("claude", commands.SUBSCRIPTION, ("claude-ny-6", "claude-sonnet-5-5"))]

    def the_answer_arrives() -> None:
        time.sleep(0.4)
        prompt.update_menu(lambda menu: setattr(menu, "groups", more))
        time.sleep(0.3)
        seen.append([row.label for row in prompt.rows])
        keys.send_text(ENTER)

    seen: list[list[str]] = []
    threading.Thread(target=the_answer_arrives, daemon=True).start()
    keys.send_text("/model ")

    assert prompt.ask() == "/model claude/claude-sonnet-5-5"  # not the new first row
    assert seen == [["claude", "claude-ny-6", "claude-sonnet-5-5"]]

    # When the prompt is not showing, the change is simply kept for the next time.
    prompt.update_menu(lambda menu: setattr(menu, "groups", []))
    assert prompt.menu.groups == []


def test_the_prompt_reaches_down_to_the_last_row(keys):
    """Empty rows above the rule fill the window under the transcript (the DummyOutput is
    40 rows high), and the row the prompt started on is known afterwards."""
    prompt = Prompt(theme.TRUECOLOR, None, input=keys, output=DummyOutput())
    prompt.menu = context()
    fills: list[int] = []
    shown = prompt._rendered
    prompt._rendered = lambda: fills.append(prompt._fill().preferred) or shown()

    keys.send_text("hei" + ENTER)
    prompt.top = 10
    assert prompt.ask() == "hei" and prompt.origin == 10
    assert fills[0] == 40 - 10 - 3  # the rule, the line and the status line

    # With the menu open, the menu takes the room of the status line and more.
    fills.clear()
    keys.send_text("/" + ENTER)
    prompt.top = 10
    prompt.ask()
    assert fills and fills[-1] < 40 - 10 - 3

    # Too close to the bottom: the terminal scrolls, and the prompt starts higher up.
    keys.send_text("/" + ENTER)
    prompt.top = 39
    prompt.ask()
    assert prompt.origin is not None and prompt.origin < 39


def test_the_effort_picker_starts_on_what_is_in_use(keys):
    line, _ = ask(keys, "/eff" + ENTER + ENTER)
    assert line == "/effort default"  # the session follows the config, so "default" is marked

    line, _ = ask(keys, "/effort" + ENTER + DOWN + DOWN + DOWN + ENTER)
    assert line == "/effort high"

    line, _ = ask(keys, "/reasoning" + ENTER + UP + ENTER)
    assert line == "/effort max"  # the alias opens the same list, and up wraps to the end
