"""The quality gate: what a "quality_gate" next-step button asks Gary to do.

The model offers the button with the ``suggest`` tool (gary/tools/suggest.py) and writes in its
``prompt`` what was changed. When the owner taps it, the server sends this fixed prompt with
the model's words appended, so the gates themselves are always the same.
"""

from __future__ import annotations

QUALITY_GATE = "quality_gate"
ACTIONS = ("", QUALITY_GATE)

GATE_PROMPT = """\
Run the quality gate on what was just changed, before it goes to production. One gate at a \
time, and fix what fails before you go on:

1. Tests and linters: run the project's test suite and its linters. Fix what fails.
2. Review: get an independent review with delegate (one fresh reviewer, read-only: it reads \
the diff and runs the tests, it must not edit files). Fix every blocker it finds.
3. Build: build it the way the project ships it.
4. Smoke test: try the real thing. Start it, call the endpoint, or take a screenshot, and \
check that it does what was asked.

Then report one line per gate: tests, review, build, smoke test, each pass or fail with a few \
words. Never deploy unless every gate passed. If all passed, offer "Deploy" as a button with \
suggest."""


def expand(prompt: str, action: str) -> str:
    """The message the model gets for a tapped step: the prompt as it is, or for the quality
    gate the gate prompt with the model's words about what to gate appended."""
    prompt = prompt.strip()
    if action != QUALITY_GATE:
        return prompt
    if not prompt:
        return GATE_PROMPT
    return f"{GATE_PROMPT}\n\nWhat to gate: {prompt}"
