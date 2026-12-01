"""Read, write and patch files."""

from __future__ import annotations

from itertools import islice
from typing import Any

from gary.sandbox import refuse
from gary.tools.base import (
    Tool,
    ToolContext,
    ToolResult,
    in_thread,
    resolve_path,
    truncate,
)

DEFAULT_LINES = 2000
MAX_LINE_CHARS = 2000


def read_file(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    path = resolve_path(args["path"], ctx)
    if problem := refuse(path, ctx, write=False):
        return ToolResult(problem, is_error=True)
    offset = max(1, int(args.get("offset", 1)))
    limit = max(1, int(args.get("limit", DEFAULT_LINES)))
    if path.is_dir():
        return ToolResult(f"{path} is a directory. Use search_files to list it.", is_error=True)
    try:
        with path.open("rb") as handle:
            if b"\0" in handle.read(8192):
                return ToolResult(f"{path} looks like a binary file.", is_error=True)
        lines: list[str] = []
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for number, line in enumerate(islice(handle, offset - 1, offset - 1 + limit), offset):
                line = line.rstrip("\n")
                if len(line) > MAX_LINE_CHARS:
                    line = line[:MAX_LINE_CHARS] + " [line cut]"
                lines.append(f"{number:>6}\t{line}")
            more = handle.readline() != ""
    except OSError as exc:
        return ToolResult(f"Could not read {path}: {exc.strerror or exc}", is_error=True)

    if not lines:
        return ToolResult(f"[{path} has no lines from line {offset}]")
    text = "\n".join(lines)
    if more:
        text += f"\n[more lines follow; continue with offset={offset + len(lines)}]"
    return ToolResult(truncate(text))


def write_file(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    path = resolve_path(args["path"], ctx)
    if problem := refuse(path, ctx, write=True):
        return ToolResult(problem, is_error=True)
    content = args["content"]
    try:
        existed = path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(content)
    except OSError as exc:
        return ToolResult(f"Could not write {path}: {exc.strerror or exc}", is_error=True)
    verb = "Overwrote" if existed else "Created"
    return ToolResult(f"{verb} {path} ({len(content.encode('utf-8'))} bytes).")


def patch_file(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    path = resolve_path(args["path"], ctx)
    if problem := refuse(path, ctx, write=True):
        return ToolResult(problem, is_error=True)
    old, new = args["old_text"], args["new_text"]
    replace_all = bool(args.get("replace_all", False))
    if old == new:
        return ToolResult("old_text and new_text are identical.", is_error=True)
    if not old:
        return ToolResult("old_text must not be empty.", is_error=True)
    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as exc:
        return ToolResult(f"Could not read {path}: {exc}", is_error=True)

    count = text.count(old)
    if count == 0:
        return ToolResult(
            f"old_text was not found in {path}. It must match exactly, including whitespace.",
            is_error=True,
        )
    if count > 1 and not replace_all:
        return ToolResult(
            f"old_text matches {count} places in {path}. Add more context to make it unique, "
            "or set replace_all.",
            is_error=True,
        )
    try:
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(text.replace(old, new))
    except OSError as exc:
        return ToolResult(f"Could not write {path}: {exc.strerror or exc}", is_error=True)
    return ToolResult(f"Replaced {count} occurrence{'s' if count != 1 else ''} in {path}.")


def _path_summary(args: dict[str, Any]) -> str:
    return str(args.get("path", ""))


READ_FILE = Tool(
    name="read_file",
    description=(
        "Read a text file. Returns numbered lines. Use offset and limit to page through "
        "large files."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute path, or relative to the cwd."},
            "offset": {"type": "integer", "description": "First line to read, starting at 1."},
            "limit": {
                "type": "integer",
                "description": f"Number of lines to read. Default {DEFAULT_LINES}.",
            },
        },
        "required": ["path"],
        "additionalProperties": False,
    },
    run=in_thread(read_file),
    summarize=_path_summary,
    read_only=True,
)

WRITE_FILE = Tool(
    name="write_file",
    description=(
        "Create a file or replace its whole content. Parent directories are created. "
        "Prefer patch_file for changes to an existing file."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute path, or relative to the cwd."},
            "content": {"type": "string", "description": "The full new content of the file."},
        },
        "required": ["path", "content"],
        "additionalProperties": False,
    },
    run=in_thread(write_file),
    summarize=_path_summary,
)

PATCH_FILE = Tool(
    name="patch_file",
    description=(
        "Replace an exact piece of text in a file. old_text must match exactly and must be "
        "unique in the file unless replace_all is set."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute path, or relative to the cwd."},
            "old_text": {"type": "string", "description": "The text to find."},
            "new_text": {"type": "string", "description": "The text to put in its place."},
            "replace_all": {"type": "boolean", "description": "Replace every occurrence."},
        },
        "required": ["path", "old_text", "new_text"],
        "additionalProperties": False,
    },
    run=in_thread(patch_file),
    summarize=_path_summary,
)
