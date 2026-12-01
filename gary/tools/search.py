"""Search file contents or file names under a directory.

Uses ripgrep when it is installed and falls back to a plain Python walk when it is not.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from gary.sandbox import refuse, visible
from gary.tools.base import Tool, ToolContext, ToolResult, in_thread, resolve_path, truncate

DEFAULT_RESULTS = 100
MAX_RESULTS = 1000
MAX_FILE_BYTES = 2_000_000
SKIP_DIRS = frozenset(
    {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", "target", "dist"}
)


def _ripgrep(
    pattern: str, root: Path, glob: str | None, names_only: bool, limit: int
) -> list[str] | None:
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
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode not in (0, 1):  # 1 means no matches
        return None
    lines = [line.replace("\\", "/") for line in proc.stdout.splitlines() if line]
    return lines[: limit + 1]


def _walk(root: Path):
    for directory, subdirs, files in os.walk(root):
        subdirs[:] = sorted(d for d in subdirs if d not in SKIP_DIRS)
        for name in sorted(files):
            yield Path(directory) / name


def _python_search(
    pattern: str, root: Path, glob: str | None, names_only: bool, limit: int
) -> list[str]:
    results: list[str] = []
    regex = None if names_only else re.compile(pattern)
    name_glob = glob or (f"*{pattern}*" if names_only and pattern else None)
    for path in _walk(root):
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
                                return results
            except (OSError, UnicodeDecodeError):
                continue
        if len(results) > limit:
            break
    return results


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
    lines = _ripgrep(pattern, root, glob, names_only, limit)
    if lines is None:
        lines = _python_search(pattern, root, glob, names_only, limit)
    # never a protected file of Gary's, by name or by content
    lines = [line for line in lines if visible(root / line.split(":", 1)[0], ctx)]
    if not lines:
        return ToolResult("[no matches]")
    more = len(lines) > limit
    text = "\n".join(sorted(lines[:limit]) if names_only else lines[:limit])
    if more:
        text += f"\n[more than {limit} results; narrow the pattern, path or glob]"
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
