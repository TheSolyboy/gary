"""Run the whole styled chat in a test: keys from a script, the screen on a fake terminal."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from gary.cli import chat
from gary.cli import prompt as prompt_module
from gary.cli.main import main
from tests.fake_terminal import FakeTerminal

ENTER, UP, DOWN, CTRL_C = "\r", "\x1b[A", "\x1b[B", "\x03"


def run_styled_chat(
    monkeypatch: pytest.MonkeyPatch,
    visits: list[str],
    argv: tuple[str, ...] = (),
    on_visit: Callable[[str], None] | None = None,
) -> tuple[int, FakeTerminal]:
    """Start ``gary`` as in a real terminal. ``visits`` holds the keys for each time the prompt
    is shown, and ``on_visit`` is called with them just before they are typed. Returns the
    exit code and what is on the screen afterwards.

    The prompt itself draws to nowhere, so the screen holds the transcript only, as it would
    after the prompt has erased itself.
    """
    screen = FakeTerminal(100, height=40)  # the size of the DummyOutput the prompt uses
    monkeypatch.setattr("sys.stdout", screen)
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("COLORTERM", "truecolor")
    monkeypatch.setenv("COLUMNS", "100")
    monkeypatch.setenv("LINES", "40")
    script = iter(visits)
    # The real class, also when an earlier call in the same test has replaced it.
    real = getattr(prompt_module.Prompt, "real", prompt_module.Prompt)

    with create_pipe_input() as pipe:

        class Scripted(real):
            def __init__(self, depth, history):
                super().__init__(depth, history, input=pipe, output=DummyOutput())

            def _type(self) -> None:
                typed = next(script)
                if on_visit is not None:
                    on_visit(typed)
                pipe.send_text(typed)

            def ask(self):
                self._type()
                return super().ask()

            async def ask_async(self):
                self._type()
                return await super().ask_async()

        Scripted.real = real
        monkeypatch.setattr(prompt_module, "Prompt", Scripted)
        code = main(list(argv))
    return code, screen
