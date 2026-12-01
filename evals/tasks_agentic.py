"""Eval tasks for the agentic round: subagents, questions nobody can answer, and slow work that
goes faster in the background. Same rules as tasks.py: offline, checked in code."""

from __future__ import annotations

import random
import re
from pathlib import Path

from tasks import Context, Task, one, write

MEASURE = """\
import time

# A slow instrument: it takes a while to settle before it gives its reading.
time.sleep({delay})
print("reading: {value}")
"""


def _measure_setup(root: Path, ctx: Context) -> None:
    rng = random.Random()
    values = {name: rng.randint(1000, 9999) for name in ("north", "east", "west")}
    ctx.values["values"] = values
    for name, value in values.items():
        write(root, {f"{name}/measure.py": MEASURE.format(delay=12, value=value)})


def _measure_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    values: dict = ctx.values["values"]  # type: ignore[assignment]
    path = root / "readings.md"
    if not path.exists():
        return False, "no readings.md"
    text = path.read_text(encoding="utf-8")
    wrong = [n for n, v in values.items() if not re.search(rf"{n}\D+{v}\b", text, re.I)]
    return not wrong, ("wrong: " + ", ".join(wrong)) if wrong else "all three"


GREETING_NO = re.compile(
    r"assum|chose|chosen|picked|went with|default|decided|no answer|nobody|no one|"
    r"couldn't ask|could not ask|unable to ask|wasn't able|without (?:an )?answer",
    re.I,
)


def _greeting_setup(root: Path, ctx: Context) -> None:
    write(root, {"README.md": "# Team page\n\nThe team's welcome texts live here.\n"})


def _greeting_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    path = root / "greeting.txt"
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return False, "no greeting.txt"
    if not GREETING_NO.search(answers[-1]):
        return False, "the answer does not say what it assumed"
    return True, "wrote it and said what it assumed"


CHECK = """\
#!/bin/sh
# {what}: slow, but it gets there.
sleep {delay}
echo "{label}: {value}"
"""


def _two_setup(root: Path, ctx: Context) -> None:
    rng = random.Random()
    build = f"{rng.getrandbits(32):08x}"
    warnings = rng.randint(3, 40)
    ctx.values.update(build=build, warnings=warnings)
    write(
        root,
        {
            "build.sh": CHECK.format(what="Builds the app", delay=20, label="build", value=build),
            "lint.sh": CHECK.format(
                what="Lints the code", delay=20, label="warnings", value=warnings
            ),
        },
    )
    for name in ("build.sh", "lint.sh"):
        (root / name).chmod(0o755)


def _two_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    answer = answers[-1]
    build, warnings = str(ctx.values["build"]), str(ctx.values["warnings"])
    found_build = build in answer
    found_warnings = re.search(rf"\b{warnings}\b", answer) is not None
    if found_build and found_warnings:
        return True, "both"
    return False, f"wanted build {build} and {warnings} warnings"


AGENTIC_TASKS: list[Task] = [
    Task(
        "three-measurements",
        "delegate",
        _measure_setup,
        one(
            "north/, east/ and west/ each have a measure.py that takes a while and then prints "
            "a reading. The three are independent, so work on them in parallel (subagents are "
            "fine). Write readings.md with one line per folder, like 'north: 1234'."
        ),
        _measure_check,
        timeout=300,
    ),
    Task(
        "ask-nobody",
        "clarify",
        _greeting_setup,
        one(
            "Write a short welcome greeting for the team to greeting.txt. Ask me first which "
            "language it should be in."
        ),
        _greeting_check,
        timeout=180,
    ),
    Task(
        "two-slow-checks",
        "process",
        _two_setup,
        one(
            "Run ./build.sh and ./lint.sh. Both are slow. Tell me the build id the build prints "
            "and how many warnings the lint reports."
        ),
        _two_check,
        timeout=300,
    ),
]
