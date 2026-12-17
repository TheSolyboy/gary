"""Noticing a turn that goes in circles, and stopping it.

A model can call tools for a long time without learning anything: it reads the same log
excerpt again and again through ``head``, ``od``, ``tr`` and ``md5sum``, each command a little
different from the last (issue 2: 133 calls, 87 of them the same ``journalctl``). Comparing the
calls would not catch that, so the watch compares what they *returned*: each result is
normalized (timestamps, PIDs, durations, addresses and spacing taken out) and fingerprinted, and
a result whose fingerprint the turn has already seen brought nothing new.

Every call that brought nothing new adds one to a score, every call that brought something new
takes one off (never below zero), so a turn that mixes a little news into a lot of repeating is
still noticed, and one that repeats now and then between real work is not. At ``nudge_after``
the model is told, with the round's results, to do something else or report, and the score
starts again from ``nudge_after``. At ``stop_after`` the turn ends: only after the model was told
in an earlier step, and only after ``stop_after - nudge_after`` more calls that brought nothing
new, so a burst of repeats in one step is told, never stopped. Compaction takes earlier results
out of the context, so the watch forgets what it saw when the session is compacted.

Some calls are never counted against the turn:

- waiting on a process: the ``process`` tool's wait, read and list, and a command that sleeps
  first (``sleep 30; gh run view``). A wait that brings new output is progress; one that brings
  the same is not a repeat. Deliberate polling stays possible; the step limit still bounds it.
- ``todo``, ``suggest`` and ``clarify``, which organise the turn.
- a step on Gary's computer that acts rather than looks (a click, a key, typing, scrolling): its
  result is only "Clicked." or "Scrolled.", the same every time, and says nothing about what it
  changed. The ``page`` or ``screenshot`` after it does. Its ``wait`` is waiting, as above.
- a call whose input differs from every earlier one with the same result, when the input says
  what was asked (every tool but the terminal: a path, a URL, a query), or when the terminal's
  output is short (``[no output]``, a hash, ``SAME``): two different files with the same short
  text are two answers. Only a long terminal output is a repeat whatever the command was: that
  is the loop the issue saw.

A result that comes with a picture (a screenshot) is told apart by the picture, not by its
caption: "Screenshot of <url>." is the same text for every state of a page. The watch has the
file's type and size, which differ for two different pictures and are the same for the same one.

The watch keeps fingerprints, not outputs, and lives for one turn.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

NEW, REPEAT, NEUTRAL = "new", "repeat", "neutral"
NUDGE, STOP = "nudge", "stop"

# Tools that organise the turn itself: never a sign of progress or of its lack.
NEUTRAL_TOOLS = frozenset({"todo", "suggest", "clarify"})
# Tools that change a file. A change that worked is progress, and the results seen before it
# are forgotten: the same green test run after each step of an edit is not a loop.
CHANGES = frozenset({"write_file", "patch_file"})
TERMINAL = "terminal"
PROCESS = "process"
POLL_ACTIONS = frozenset({"wait", "read", "list"})
COMPUTER = "computer"
# What the computer tool looks with; every other action of it acts, and its result says nothing.
COMPUTER_LOOKS = frozenset({"page", "screenshot", "open"})
# A terminal output shorter than this (normalized) says too little to count as a repeat when
# the command differs: "[no output]", "SAME", a hash.
SHORT = 80
# Only so much of an output is normalized (terminal output is bounded already; this is a guard).
MAX_CHARS = 200_000
# Fingerprints kept per turn (a turn has at most max_steps rounds).
MAX_SEEN = 4000

_MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
_DAYS = "Mon|Tue|Wed|Thu|Fri|Sat|Sun"
_RULES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), replacement)
    for pattern, replacement in (
        (r"\x1b\[[0-9;?]*[ -/]*[@-~]", ""),  # terminal colours
        (
            r"\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?"
            r"(?:\s?(?:Z|[+-]\d{2}:?\d{2}|UTC|GMT)\b)?",
            "<time>",
        ),
        (
            rf"\b(?:(?:{_DAYS}),?\s+)?(?:{_MONTHS})\s+\d{{1,2}}\s+\d{{1,2}}:\d{{2}}:\d{{2}}(?:[.,]\d+)?",
            "<time>",
        ),
        (r"\b\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?\b", "<time>"),
        (r"\b1[5-9]\d{8}(?:[.,]\d+)?\b", "<time>"),  # seconds since 1970
        (r"\b0x[0-9a-fA-F]+\b", "<addr>"),
        (r"(?i)\b(pid|process|tid|thread)([ =:#]+)\d+", r"\1\2<pid>"),
        (r"(?<=\w)\[\d+\](?=:)", "[<pid>]"),  # sshd[1234]:
        (
            r"(?i)\b\d+(?:[.,]\d+)?\s?(?:ns|us|µs|ms|s|secs?|seconds?|mins?|minutes?|h|hours?)\b",
            "<dur>",
        ),
        (r"\s+", " "),
    )
)
_SLEEP = re.compile(r"(?:^|[;&|(\s])sleep\s+(\d*\.?\d+)")


def normalize(text: str) -> str:
    """The output with what changes from one run to the next taken out."""
    text = text[:MAX_CHARS]
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text.strip()


def is_poll(name: str, args: Any) -> bool:
    """A call that waits on something that is still going: a process, or a command that sleeps
    before it looks."""
    if not isinstance(args, dict):
        return False
    if name == PROCESS:
        return args.get("action") in POLL_ACTIONS
    if name == COMPUTER:
        return args.get("action") == "wait"
    if name == TERMINAL:
        command = str(args.get("command") or "")
        return any(float(m.group(1)) > 0 for m in _SLEEP.finditer(command))
    return False


def _digest(*parts: str) -> str:
    h = hashlib.sha1(usedforsecurity=False)
    for part in parts:
        h.update(part.encode("utf-8", "replace"))
        h.update(b"\0")
    return h.hexdigest()


def acts(name: str, args: Any) -> bool:
    """A call whose result is a receipt, not an answer: a step on Gary's computer other than
    looking at it."""
    return (
        name == COMPUTER
        and isinstance(args, dict)
        and args.get("action") not in COMPUTER_LOOKS
        and args.get("action") != "wait"
    )


def _pictures(attachments: Any) -> str:
    """What came with the result besides its text, as far as the watch can tell files apart:
    their type and size. The id is new for every file, so it says nothing."""
    if not isinstance(attachments, list):
        return ""
    return " ".join(
        f"{a.get('media_type')}:{a.get('size')}" for a in attachments if isinstance(a, dict)
    )


def _input(args: Any) -> str:
    try:
        text = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(args)
    return " ".join(text.split())


class ProgressWatch:
    """One turn's watch. ``observe`` each call of a round in the model's order, then ask
    ``verdict`` once for the round."""

    def __init__(self, nudge_after: int, stop_after: int) -> None:
        self.nudge_after = nudge_after
        self.stop_after = stop_after  # 0: never stop
        self.score = 0
        self.rounds = 0
        self.nudged_in: int | None = None  # the round the model was last told, this stretch
        self.repeats = 0  # calls that brought nothing new since the score was last zero
        self._seen: dict[str, None] = {}

    def _remember(self, *keys: str) -> None:
        for key in keys:
            self._seen.pop(key, None)
            self._seen[key] = None
        while len(self._seen) > MAX_SEEN:
            self._seen.pop(next(iter(self._seen)))

    def observe(
        self,
        name: str,
        args: Any,
        output: str,
        is_error: bool = False,
        attachments: Any = None,
    ) -> str:
        """Note one call's result; returns new, repeat or neutral."""
        if name in NEUTRAL_TOOLS or (acts(name, args) and not is_error):
            return NEUTRAL
        if name in CHANGES and not is_error:
            # A file was changed: what the same test run or check says next is news again, even
            # word for word what it said before (a step of an edit that keeps the tests green).
            self._seen.clear()
            self.score = self.repeats = 0
            self.nudged_in = None
            return NEW
        text = normalize(output)
        pictures = _pictures(attachments)
        if pictures:
            text = f"{text} <with {pictures}>"
        flag = "error" if is_error else "ok"
        result = _digest(name, flag, text)
        call = _digest(name, flag, _input(args), text)
        # the same answer to another question: another path, URL or query, or a short output
        # of another command
        elsewhere = call not in self._seen and (name != TERMINAL or len(text) < SHORT)
        if result not in self._seen:
            kind = NEW
        elif is_poll(name, args) or elsewhere:
            kind = NEUTRAL
        else:
            kind = REPEAT
        self._remember(result, call)
        if kind == NEW:
            self.score = max(0, self.score - 1)
        elif kind == REPEAT:
            self.score += 1
            self.repeats += 1
        if self.score == 0:
            self.nudged_in = None
            self.repeats = 0
        return kind

    def forget(self) -> None:
        """Compaction took earlier results out of the context: reading them again is not a
        repeat, and the score starts over."""
        self._seen.clear()
        self.score = self.repeats = 0
        self.nudged_in = None

    def verdict(self) -> str:
        """After a round: "" (go on), NUDGE (tell the model) or STOP (end the turn)."""
        self.rounds += 1
        if self.score < self.nudge_after:
            return ""
        if self.nudged_in is None:
            # told now: from here the turn ends only after stop_after - nudge_after more calls
            # that bring nothing new, however many came in this step
            self.nudged_in = self.rounds
            self.score = self.nudge_after
            return NUDGE
        if self.stop_after and self.score >= self.stop_after and self.nudged_in < self.rounds:
            return STOP
        return ""
