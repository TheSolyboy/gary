"""Project instructions: AGENTS.md and CLAUDE.md from the directory Gary works in.

At the start of a session Gary reads them from the git root down to the working directory (a
parent's instructions first, so the nearer ones can refine them), AGENTS.md before CLAUDE.md in
each directory. A line in CLAUDE.md that is only ``@AGENTS.md`` (or ``@<another file>``) is an
import: an import of a file that is read anyway is dropped instead of repeating it, and any
other imported file is put in its place. Everything is capped in size, so a huge file cannot
fill the context.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from gary.sandbox import readable

NAMES = ("AGENTS.md", "CLAUDE.md")
FILE_CHARS = 20_000  # of one file, imports included
TOTAL_CHARS = 40_000  # of all of them together
MAX_DEPTH = 12  # directories between the git root and the working directory, at most

HEADING = (
    "# Project instructions\n"
    "These come from files in the project you work in. Follow them; the user's own words in "
    "the conversation come first."
)
CHANGED = (
    "[Project instructions from the new working directory. Follow them; the user's own words "
    "come first.]"
)


@dataclass(frozen=True)
class ProjectFile:
    path: Path
    text: str
    truncated: bool = False


def git_root(start: Path) -> Path | None:
    """The nearest directory at or above ``start`` that holds ``.git`` (a directory, or the
    file a worktree has)."""
    for directory in [start, *start.parents]:
        if (directory / ".git").exists():
            return directory
    return None


def directories(cwd: Path) -> list[Path]:
    """Where to look, top down: from the git root to ``cwd``, or only ``cwd`` outside git."""
    cwd = cwd.resolve()
    root = git_root(cwd)
    if root is None:
        return [cwd]
    chain = [cwd]
    for parent in cwd.parents:
        if len(chain) > MAX_DEPTH:
            break
        chain.append(parent)
        if parent == root:
            break
    return list(reversed(chain))


def _read(path: Path, room: int) -> tuple[str, bool]:
    if not readable(path):  # never Gary's keys or token, through a link or an @import
        return "", False
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", False
    if len(raw) <= room:
        return raw, False
    return raw[:room].rstrip() + f"\n\n[... cut at {room} characters ...]", True


def load(cwd: Path, *, skip: set[str] | None = None) -> list[ProjectFile]:
    """The instruction files for ``cwd``, each with its text, leaving out paths in ``skip``
    (files the session already has)."""
    seen: set[str] = set(skip or ())
    candidates = [d / name for d in directories(cwd) for name in NAMES]
    present = {str(p.resolve()) for p in candidates if p.is_file()}
    out: list[ProjectFile] = []
    total = 0
    for path in candidates:
        if not path.is_file():
            continue
        real = str(path.resolve())
        if real in seen:  # CLAUDE.md as a link to AGENTS.md, or read in an earlier turn
            continue
        seen.add(real)
        room = min(FILE_CHARS, TOTAL_CHARS - total)
        if room <= 0:
            break
        text, cut = _read(path, room)
        text = _imports(text, path.parent, present | seen, room)
        if not text.strip():
            continue
        total += len(text)
        out.append(ProjectFile(path, text.strip(), cut))
    return out


def _imports(text: str, base: Path, known: set[str], room: int) -> str:
    """Follow lines that are only ``@file``: drop one for a file Gary reads anyway, put any
    other file's text in its place (one level deep, within ``room``)."""
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("@") and len(stripped) > 1 and " " not in stripped:
            target = (base / stripped[1:]).expanduser()
            try:
                real = str(target.resolve())
            except OSError:
                real = ""
            if real in known:
                continue
            if target.is_file():
                inner, _ = _read(target, max(room - sum(len(x) + 1 for x in lines), 0))
                lines.append(inner.rstrip())
                continue
        lines.append(line)
    return "\n".join(lines)


def shown(path: Path) -> str:
    """A path for headings and the UIs: under the home directory written with ``~``."""
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def section(files: list[ProjectFile], *, intro: str = HEADING) -> str:
    """The text for the system prompt (or the message), each file under its own heading."""
    if not files:
        return ""
    parts = [intro]
    for item in files:
        note = " (cut to fit)" if item.truncated else ""
        parts.append(f"## {shown(item.path)}{note}\n{item.text}")
    return "\n\n".join(parts)
