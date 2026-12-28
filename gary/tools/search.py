"""Search file contents or file names under a directory.

Uses ripgrep when it is installed and falls back to a plain Python walk when it is not.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from gary.sandbox import refuse, visible
from gary.tools.base import Tool, ToolContext, ToolResult, in_thread, resolve_path, truncate

DEFAULT_RESULTS = 100
MAX_RESULTS = 1000
MAX_FILE_BYTES = 2_000_000
SECONDS = 30.0  # a search that takes longer stops, and gives what it has found
SPOKEN_SECONDS = 6.0  # in a spoken turn, where a person waits in silence
SKIP_DIRS = frozenset(
    {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", "target", "dist"}
)


def _ripgrep(
    pattern: str,
    root: Path,
    glob: str | None,
    names_only: bool,
    limit: int,
    seconds: float = SECONDS,
) -> tuple[list[str], bool] | None:
    """The lines, and whether the time ran out first; None when ripgrep cannot do it."""
    rg = shutil.which("rg")
    if not rg:
        return None
    if names_only:
        command = [rg, "--files", "--no-messages"]
        command += ["--glob", glob or f"*{pattern}*"] if (glob or pattern) else []
    else:
        command = [
            rg,
            "--line-number",
            "--no-heading",
            "--color",
            "never",
            "--no-messages",
            "--max-columns",
            "300",
            "--regexp",
            pattern,
        ]
        if glob:
            command += ["--glob", glob]
    try:
        proc = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=seconds,
            check=False,
        )
        out, late = proc.stdout, False
        if proc.returncode not in (0, 1):  # 1 means no matches
            return None
    except subprocess.TimeoutExpired as exc:
        # Never the slower search below instead: it would take many times as long. What was
        # printed comes as bytes here, and its last line can be cut off.
        raw = exc.stdout or b""
        out = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
        out, late = out[: out.rfind("\n") + 1], True
    except OSError:
        return None
    lines = [line.replace("\\", "/") for line in out.splitlines() if line]
    return lines[: limit + 1], late


def _walk(root: Path):
    for directory, subdirs, files in os.walk(root):
        subdirs[:] = sorted(d for d in subdirs if d not in SKIP_DIRS)
        for name in sorted(files):
            yield Path(directory) / name


def _python_search(
    pattern: str,
    root: Path,
    glob: str | None,
    names_only: bool,
    limit: int,
    seconds: float = SECONDS,
) -> tuple[list[str], bool]:
    results: list[str] = []
    until = time.monotonic() + seconds
    regex = None if names_only else re.compile(pattern)
    name_glob = glob or (f"*{pattern}*" if names_only and pattern else None)
    for path in _walk(root):
        if time.monotonic() > until:
            return results, True
        relative = path.relative_to(root).as_posix()
        if name_glob and not (
            fnmatch.fnmatch(path.name, name_glob) or fnmatch.fnmatch(relative, name_glob)
        ):
            continue
        if names_only:
            results.append(relative)
        else:
            assert regex is not None
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
                with path.open("r", encoding="utf-8", errors="strict") as handle:
                    for number, line in enumerate(handle, 1):
                        if regex.search(line):
                            results.append(f"{relative}:{number}:{line.rstrip()[:300]}")
                            if len(results) > limit:
                                return results, False
            except (OSError, UnicodeDecodeError):
                continue
        if len(results) > limit:
            break
    return results, False


def search_files(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    pattern = args.get("pattern", "")
    root = resolve_path(args.get("path", "."), ctx)
    glob = args.get("glob")
    names_only = args.get("target", "content") == "files"
    limit = max(1, min(int(args.get("max_results", DEFAULT_RESULTS)), MAX_RESULTS))

    if not root.is_dir():
        return ToolResult(f"{root} is not a directory.", is_error=True)
    if not names_only:
        if not pattern:
            return ToolResult("pattern is required when searching file contents.", is_error=True)
        try:
            re.compile(pattern)
        except re.error as exc:
            return ToolResult(f"Invalid regular expression: {exc}", is_error=True)

    if problem := refuse(root, ctx, write=False):
        return ToolResult(problem, is_error=True)
    seconds = SPOKEN_SECONDS if ctx.state.get("voice") else SECONDS
    found = _ripgrep(pattern, root, glob, names_only, limit, seconds)
    if found is None:
        found = _python_search(pattern, root, glob, names_only, limit, seconds)
    lines, late = found
    cut = f"[stopped after {seconds:.0f} s, so files are left unsearched: use a narrower path]"
    # never a protected file of Gary's, by name or by content
    lines = [line for line in lines if visible(root / line.split(":", 1)[0], ctx)]
    if not lines:
        return ToolResult(f"[no matches so far]\n{cut}" if late else "[no matches]")
    more = len(lines) > limit
    text = "\n".join(sorted(lines[:limit]) if names_only else lines[:limit])
    if more:
        text += f"\n[more than {limit} results; narrow the pattern, path or glob]"
    if late:
        return ToolResult(f"{truncate(text)}\n{cut}")
    return ToolResult(truncate(text))


def _summary(args: dict[str, Any]) -> str:
    parts = [str(args.get("pattern", ""))]
    if args.get("glob"):
        parts.append(f"glob={args['glob']}")
    if args.get("path"):
        parts.append(f"in {args['path']}")
    return " ".join(p for p in parts if p)


SEARCH_FILES = Tool(
    name="search_files",
    description=(
        "Search under a directory. target='content' (default) finds lines matching a regular "
        "expression and returns path:line:text. target='files' lists file paths whose name "
        "contains the pattern, or that match glob."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Regular expression for content, or part of a file name.",
            },
            "path": {"type": "string", "description": "Directory to search. Default is the cwd."},
            "glob": {"type": "string", "description": "Only look at files matching, e.g. '*.py'."},
            "target": {"type": "string", "enum": ["content", "files"]},
            "max_results": {
                "type": "integer",
                "description": f"Default {DEFAULT_RESULTS}, max {MAX_RESULTS}.",
            },
        },
        "required": ["pattern"],
        "additionalProperties": False,
    },
    run=in_thread(search_files),
    summarize=_summary,
    read_only=True,
)
