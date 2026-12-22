"""Quiff, Gary's mascot: its states, how a turn's events move it between them, and the rules
its pixels must keep.

The pixels live in ``docs/design/mascot/quiff.json``. ``scripts/mascot.py`` checks that file with
``problems`` below and exports it to ``gary/quiff_data.py`` (the terminal), a TypeScript module
for the app, and sprite sheets for the phone. The desktop app has the same state logic in
``apps/desktop/src/lib/quiff.ts``; keep the two in step.

Nothing here imports anything heavy: the terminal loads it at the start of every chat.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

IDLE, THINKING, WRITING, WORKING = "idle", "thinking", "writing", "working"
COMMAND, READING, MEMORY, WAITING = "command", "reading", "memory", "waiting"
DONE, ERROR, SLEEPING = "done", "error", "sleeping"
STATES = (
    IDLE,
    THINKING,
    WRITING,
    WORKING,
    COMMAND,
    READING,
    MEMORY,
    WAITING,
    DONE,
    ERROR,
    SLEEPING,
)
# The jump the app plays when Quiff leaves the composer for the transcript (and hops down to a
# new message): crouch, then air, then land, each a one-shot into the next. Never a turn's state,
# and the terminal does not draw them, so they stay out of STATES and its box.
CROUCH, AIR, LAND = "crouch", "air", "land"
MOVES = (CROUCH, AIR, LAND)
ALL = STATES + MOVES
ONE_SHOT = (DONE, ERROR, *MOVES)  # play once, then go on to their next state
SIZES = ("full", "compact")
PALETTE_CHARS = ".OLKG"

# Tools that run a shell, that read, and that use memory. Everything else is "working".
COMMAND_TOOLS = frozenset({"terminal", "process", "pc_run"})
READ_TOOLS = frozenset(
    {
        "read_file",
        "search_files",
        "web_fetch",
        "web_search",
        "skill_view",
        "skills_list",
        "session_search",
        "mcp_describe",
    }
)


def tool_state(name: str) -> str:
    """The state a tool call puts Quiff in."""
    if name in COMMAND_TOOLS:
        return COMMAND
    if name == "artifact":  # it writes a page, a document or a file for the owner
        return WRITING
    if name.startswith("memory_"):
        return MEMORY
    if name in READ_TOOLS or name.startswith(("web_", "browser")):
        return READING
    return WORKING


class Mood:
    """Quiff's state during one turn, moved on by the turn's events.

    ``memory`` says that recall runs before the model is asked (memory is on), so the turn
    starts in ``memory`` until the recall event arrives.
    """

    def __init__(self, memory: bool = False) -> None:
        self.state = MEMORY if memory else THINKING
        self._tools: dict[str, str] = {}

    def event(self, event: Any) -> str:
        """Take one event (from ``gary.agent.events``) and return the state after it."""
        from gary.agent.events import (
            ApprovalNeeded,
            ClarifyNeeded,
            MemoryRecalled,
            TextDelta,
            ToolFinished,
            ToolStarted,
            TurnDone,
            TurnError,
        )
        from gary.providers.base import MAX_TOKENS, REFUSAL

        if isinstance(event, TextDelta):
            if event.text:
                self.state = WRITING
        elif isinstance(event, ToolStarted):
            self._tools[event.id] = event.name
            self.state = tool_state(event.name)
        elif isinstance(event, ApprovalNeeded):
            self._tools[event.id] = event.name
            self.state = WAITING
        elif isinstance(event, ClarifyNeeded):
            self.state = WAITING
        elif isinstance(event, ToolFinished):
            self._tools.pop(event.id, None)
            self.state = (
                tool_state(next(reversed(self._tools.values()))) if self._tools else THINKING
            )
        elif isinstance(event, MemoryRecalled):
            if self.state == MEMORY:
                self.state = THINKING
        elif isinstance(event, TurnDone):
            self.state = ERROR if event.stop_reason in (REFUSAL, MAX_TOKENS) else DONE
        elif isinstance(event, TurnError):
            self.state = ERROR
        return self.state

    def answered(self, name: str, approved: bool) -> str:
        """The user answered an approval: the tool runs, or the model thinks again."""
        self.state = tool_state(name) if approved else THINKING
        return self.state


@dataclass(frozen=True)
class Anim:
    """One state of one size: its frames and how they play."""

    ms: int
    loop: bool
    anchor: tuple[int, int]  # where the idle body's top left corner sits in these frames
    frames: tuple[tuple[str, ...], ...]
    next: str | None = None  # what follows a one-shot

    @property
    def width(self) -> int:
        return len(self.frames[0][0])

    @property
    def height(self) -> int:
        return len(self.frames[0])

    @property
    def duration_ms(self) -> int:
        return self.ms * len(self.frames)

    def index(self, elapsed_ms: float) -> int | None:
        """The frame to show ``elapsed_ms`` after the state began; None once a one-shot is over."""
        step = int(max(elapsed_ms, 0) // self.ms)
        if self.loop:
            return step % len(self.frames)
        return step if step < len(self.frames) else None


def box(anims: Iterable[Anim]) -> tuple[int, int, int, int]:
    """The smallest box, relative to the idle body's corner, that holds every frame of these
    states: ``(left, top, width, height)``. Drawing every state in it keeps the body still when
    the state changes."""
    items = list(anims)
    left = min(-a.anchor[0] for a in items)
    top = min(-a.anchor[1] for a in items)
    right = max(a.width - a.anchor[0] for a in items)
    bottom = max(a.height - a.anchor[1] for a in items)
    return left, top, right - left, bottom - top


def load(data: Mapping[str, Any], size: str) -> dict[str, Anim]:
    """The states of one size from the parsed quiff.json. The full size takes idle and working
    from the original top-level frames."""
    states = data["states" if size == "full" else "compact"]
    out = {}
    for name, entry in states.items():
        frames = entry.get("frames") or data[name]
        out[name] = Anim(
            ms=int(entry["ms"]),
            loop=bool(entry["loop"]),
            anchor=(int(entry["anchor"][0]), int(entry["anchor"][1])),
            frames=tuple(tuple(frame) for frame in frames),
            next=entry.get("next"),
        )
    return out


# the rules from docs/design/mascot/README.md -----------------------------------------------------

Pixel = tuple[int, int]


def _cells(frame: Sequence[str], chars: str) -> set[Pixel]:
    return {(x, y) for y, row in enumerate(frame) for x, ch in enumerate(row) if ch in chars}


def _component(start: Pixel, cells: set[Pixel]) -> set[Pixel]:
    seen, stack = set(), [start]
    while stack:
        x, y = stack.pop()
        if (x, y) in seen or (x, y) not in cells:
            continue
        seen.add((x, y))
        stack += [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    return seen


def body(frame: Sequence[str]) -> set[Pixel]:
    """The creature: every O, with the L and K pixels joined to it (the glow dot, the eyes).
    Grey, and light or dark pixels that touch no orange (laptop screens), are props."""
    orange = _cells(frame, "O")
    if not orange:
        return set()
    parts = _parts(_cells(frame, "OLK"))
    return max(parts, key=lambda part: len(part & orange))


def frame_problems(frame: Sequence[str]) -> list[str]:
    """What breaks the style rules in one frame."""
    problems = []
    widths = {len(row) for row in frame}
    if len(widths) != 1:
        return ["rows of different widths"]
    bad = {ch for row in frame for ch in row} - set(PALETTE_CHARS)
    if bad:
        problems.append(f"characters outside the palette: {''.join(sorted(bad))}")
    orange = _cells(frame, "O")
    creature = body(frame)
    if orange - creature:
        problems.append(f"{len(orange - creature)} orange px not joined to the body")
    # Limbs at least 2 px wide: every body pixel lies in a 2x2 block of body, or is a one
    # pixel nub (a toe) right next to such a block. A thin strand of two or more fails.
    flesh = {p for p in creature if frame[p[1]][p[0]] in "OL"}
    thick: set[Pixel] = set()
    for x, y in flesh:
        for dx in (0, -1):
            for dy in (0, -1):
                square = {(x + dx + i, y + dy + j) for i in (0, 1) for j in (0, 1)}
                if square <= creature:
                    thick |= square
    thin = {
        (x, y)
        for x, y in flesh - thick
        if not any(q in thick for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
    }
    if thin:
        problems.append(f"limb thinner than 2 px at {sorted(thin)[:3]}")
    # Two black eyes inside the body: squares, or 1 px lines when closed or squinting.
    eyes = [c for c in _parts({p for p in creature if frame[p[1]][p[0]] == "K"})]
    if len(eyes) != 2:
        problems.append(f"{len(eyes)} eyes, not 2")
    for eye in eyes:
        xs = {x for x, _ in eye}
        ys = {y for _, y in eye}
        w, h = len(xs), len(ys)
        if len(eye) != w * h or not (w == h or h == 1):
            problems.append("an eye that is neither square nor a closed line")
        # An eye on the edge of the body melts into the background.
        for x, y in eye:
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q not in creature:
                    problems.append("an eye on the edge of the body")
                    break
            else:
                continue
            break
    return problems


def _parts(cells: set[Pixel]) -> list[set[Pixel]]:
    left, out = set(cells), []
    while left:
        part = _component(next(iter(left)), cells)
        out.append(part)
        left -= part
    return out


def problems(data: Mapping[str, Any]) -> list[str]:
    """Everything wrong with a parsed quiff.json. Empty when it keeps every rule."""
    out = []
    for key in ("idle", "working"):
        if key not in data:
            out.append(f"the original {key} frames are missing")
    for size in SIZES:
        key = "states" if size == "full" else "compact"
        states = data.get(key, {})
        for name in ALL:
            if name not in states:
                out.append(f"{size}: no {name} state")
        for name, entry in states.items():
            tag = f"{size} {name}"
            if name not in ALL:
                out.append(f"{tag}: not a known state")
            try:
                anim = load({**data, key: {name: entry}}, size)[name]
            except (KeyError, TypeError, ValueError, IndexError) as exc:
                out.append(f"{tag}: cannot be read ({exc!r})")
                continue
            if anim.ms < 40 or anim.ms > 5000:
                out.append(f"{tag}: {anim.ms} ms per frame")
            if anim.loop == (name in ONE_SHOT):
                out.append(f"{tag}: should {'not ' if anim.loop else ''}loop")
            if not anim.loop and anim.next not in ALL:
                out.append(f"{tag}: a one-shot needs a next state")
            sizes = {(len(f[0]) if f else 0, len(f)) for f in anim.frames}
            if len(sizes) != 1:
                out.append(f"{tag}: frames of different sizes {sorted(sizes)}")
            ax, ay = anim.anchor
            if not (0 <= ax < anim.width and 0 <= ay < anim.height):
                out.append(f"{tag}: anchor outside the frame")
            for index, frame in enumerate(anim.frames):
                out += [f"{tag} frame {index}: {p}" for p in frame_problems(frame)]
    return out
