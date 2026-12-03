"""Review cards and next steps in both terminal consoles, and picking a step by its number."""

from __future__ import annotations

import io
from typing import Any

from gary.agent.events import ReviewFinished, ReviewStarted, Suggestions, TextDelta, TurnDone
from gary.cli.chat import Console, pick_step, render_turn, review_block, steps_line
from tests.test_rolig import Stage

BLOCKER = {
    "severity": "blocker",
    "file": "calc.py",
    "line": 2,
    "problem": "add subtracts",
    "fix": "",
}
NIT = {"severity": "nit", "file": "", "line": 0, "problem": "no docstring", "fix": ""}
STEPS = [
    {"label": "Run the quality gate", "prompt": "calc", "action": "quality_gate"},
    {"label": "Deploy", "prompt": "deploy it", "action": ""},
]


class Stream:
    """A backend whose turn is a fixed list of events."""

    def __init__(self, events: list[Any]) -> None:
        self.events = events

    def run_turn(self, *args: Any, **kwargs: Any):
        async def go():
            for event in self.events:
                yield event

        return go()


EVENTS = [
    TextDelta("Done."),
    ReviewStarted(1, ["calc.py"]),
    ReviewFinished(1, "fix", [NIT, BLOCKER], "", True),
    ReviewStarted(2, ["calc.py", "test_calc.py"]),
    ReviewFinished(2, "pass", [], "", False),
    Suggestions(STEPS),
    TurnDone("end_turn"),
]


def test_the_review_block_lists_blockers_first_and_says_it_fixes():
    title, rows = review_block(ReviewFinished(1, "fix", [NIT, BLOCKER], "", True))
    assert title == "Review 1: fix"
    assert rows[0].startswith("blocker calc.py:2  add subtracts")
    assert rows[1].startswith("nit     no docstring")
    assert rows[-1] == "Gary fixes the blocker and should findings now."
    title, rows = review_block(ReviewFinished(2, "error", [], "The model is down.", False))
    assert title == "Review 2: failed" and rows == ["The model is down."]
    assert review_block(ReviewFinished(1, "pass", [], "", False))[1] == ["no findings"]
    last = review_block(ReviewFinished(2, "fix", [BLOCKER], "", False))[1]
    assert last[-1] == "No review rounds left. These findings stay open."


def test_steps_are_numbered_and_only_a_bare_number_picks_one():
    assert steps_line(STEPS) == "1 Run the quality gate  2 Deploy"
    assert pick_step("1", STEPS) == STEPS[0]
    assert pick_step(" 2 ", STEPS) == STEPS[1]
    assert pick_step("3", STEPS) is None  # only two offered
    assert pick_step("1 please", STEPS) is None
    assert pick_step("1", []) is None


async def test_the_plain_console_prints_the_review_and_the_steps():
    out, status = io.StringIO(), io.StringIO()
    console = Console(out, status, color=False)
    await render_turn(Stream(EVENTS), "s", "x", console, interactive=False)  # type: ignore[arg-type]
    shown = out.getvalue() + status.getvalue()
    assert "review 1: checking calc.py" in shown and "review 2: checking 2 files" in shown
    assert "Review 1: fix" in shown and "blocker calc.py:2  add subtracts" in shown
    assert "Review 2: pass" in shown
    assert "1 Run the quality gate  2 Deploy" in shown
    assert console.last_steps == STEPS


async def test_the_styled_console_draws_the_same_turn():
    stage = Stage()
    console = stage.console
    await render_turn(Stream(EVENTS), "s", "x", console, interactive=False)  # type: ignore[arg-type]
    text = "\n".join(stage.screen.lines())
    assert "review 1: checking calc.py" in text
    assert "Review 1: fix" in text and "calc.py:2  add subtracts" in text
    assert "Gary fixes the blocker and should findings now." in text
    assert "Review 2: pass" in text
    assert "1 Run the quality gate  2 Deploy" in text
    assert console.last_steps == STEPS
