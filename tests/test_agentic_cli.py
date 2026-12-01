"""The agentic round in the terminal: questions, subagents, process notes and /ps."""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from gary.agent.events import (
    ApprovalNeeded,
    ClarifyNeeded,
    ProcessNote,
    SkillChanged,
    SubagentFinished,
    SubagentStarted,
    SubagentUpdate,
    ToolFinished,
    ToolStarted,
    TurnDone,
)
from gary.cli import chat
from gary.cli.chat import Console, render_turn
from tests.test_rolig import Stage


class ScriptBackend:
    """Plays a list of events as a turn and records the answers given to it."""

    def __init__(self, script: list[Any]) -> None:
        self.script = script
        self.answers: list[tuple[str, Any]] = []

    async def _events(self) -> AsyncIterator[Any]:
        for item in self.script:
            yield item() if callable(item) else item

    def run_turn(self, session_id: str, text: str, cwd: Path) -> AsyncIterator[Any]:
        return self._events()

    async def answer(self, session_id: str, request: ClarifyNeeded, answer: str | None) -> None:
        self.answers.append((request.id, answer))
        request.resolve(answer)

    async def approve(self, session_id: str, request: ApprovalNeeded, approved: bool) -> None:
        self.answers.append((request.id, approved))
        request.resolve(approved)


def _script() -> list[Any]:
    return [
        ToolStarted("d1", "delegate", "2 tasks: alpha; beta"),
        SubagentStarted("d1", "s-a", "alpha", "count the files", "fake/x"),
        SubagentStarted("d1", "s-b", "beta", "read the readme", "fake/x"),
        SubagentUpdate("s-a", "terminal ls -la"),
        lambda: ApprovalNeeded("c9", "terminal", "rm -rf build", "deletes", "beta", "s-b"),
        SubagentFinished("s-a", "done", 3.2, 2),
        SubagentFinished("s-b", "failed", 5.0, 4, "it broke"),
        ToolFinished("d1", "delegate", False, 5.1, "## alpha"),
        ToolStarted("q1", "clarify", "Which colour?"),
        lambda: ClarifyNeeded("q1", "Which colour?", ["red", "blue"]),
        ToolFinished("q1", "clarify", False, 2.0, "The user answered: blue"),
        SkillChanged("count-files", "create", "SKILL.md"),
        ProcessNote("p2", "npm run dev", 1, "boom"),
        TurnDone("end_turn"),
    ]


async def test_the_plain_console_asks_and_prints_children(monkeypatch):
    out = io.StringIO()
    console = Console(out, out, color=False)
    answers = iter(["y", "2"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(answers))
    backend = ScriptBackend(_script())
    ok = await render_turn(backend, "s1", "go", console, interactive=True)  # type: ignore[arg-type]
    text = out.getvalue()
    assert ok
    assert backend.answers == [("c9", True), ("q1", "blue")]
    assert "subagent alpha: count the files" in text
    assert "alpha done in 3 s, 2 requests" in text
    assert "beta failed after 5 s: it broke" in text
    assert "beta: terminal  rm -rf build" in text
    assert "1) red" in text and "2) blue" in text
    assert "Saved the skill count-files (create)" in text
    assert "Background process p2 ended with exit code 1: npm run dev" in text
    assert "clarify" not in text  # the question is drawn, not a tool row


async def test_nobody_answers_a_question_in_one_shot_mode():
    out = io.StringIO()
    backend = ScriptBackend([lambda: ClarifyNeeded("q1", "Which?", []), TurnDone("end_turn")])
    await render_turn(backend, "s1", "go", Console(out, out, color=False), interactive=False)  # type: ignore[arg-type]
    assert backend.answers == [("q1", None)]
    assert "Which?" not in out.getvalue()


async def test_the_styled_console_draws_children_under_their_call():
    stage = Stage(answers=("y", "1"), rows=80)
    backend = ScriptBackend(_script())
    await render_turn(backend, "s1", "go", stage.console, interactive=True)  # type: ignore[arg-type]
    screen = stage.screen.text()
    assert "└" in screen and "alpha" in screen and "beta" in screen
    assert "it broke" in screen
    assert "Gary asks" in screen and "Which colour?" in screen and " 2 " in screen
    assert "Your answer:" in screen and "red" in screen
    assert "beta: terminal" in screen
    assert "Background process p2 ended with exit code 1" in screen
    assert backend.answers == [("c9", True), ("q1", "red")]


def test_ps_lists_and_stops_processes():
    out = io.StringIO()

    class Backend:
        killed: list[str] = []

        async def processes(self, session_id: str) -> list[dict[str, Any]]:
            return [
                {
                    "id": "p1",
                    "state": "running",
                    "started": 0,
                    "command": "serve",
                    "exit_code": None,
                },
                {"id": "p2", "state": "exited", "started": 0, "command": "make", "exit_code": 2},
            ]

        async def kill_process(self, session_id: str, process_id: str) -> dict[str, Any] | None:
            self.killed.append(process_id)
            return {"id": process_id} if process_id == "p1" else None

    import asyncio

    with asyncio.Runner() as runner:
        talk = chat.Chat.__new__(chat.Chat)
        talk.runner = runner
        talk.backend = Backend()
        talk.console = Console(out, out, color=False)
        talk.session = type("S", (), {"id": "s1"})()
        talk._processes("")
        talk._processes("stop p1")
        talk._processes("stop p9")
    text = out.getvalue()
    assert "p1  running" in text and "p2  exit code 2  make" in text
    assert "/ps stop ID stops one." in text
    assert "Stopped p1." in text and "There is no process p9" in text
