"""The ``send_file`` tool: put a file from disk into the chat, for the user to see.

An image shows in the chat (every client draws it where the call is); any other file can be
opened or saved from there. The file is copied into the session's uploads, so it stays when
the original changes or goes. The model sees what it sent, too (an image as an image).
"""

from __future__ import annotations

from typing import Any

from gary.attachments import AttachmentError
from gary.sandbox import refuse
from gary.tools.base import Tool, ToolContext, ToolResult, in_thread, resolve_path

SEND_FILE_TOOL = "send_file"


def _size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{max(1, round(size / 1024))} KB"


def send_file(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    raw = str(args.get("path") or "").strip()
    if not raw:
        return ToolResult("Give the path of the file to send.", is_error=True)
    path = resolve_path(raw, ctx)
    if problem := refuse(path, ctx, write=False):
        return ToolResult(problem, is_error=True)
    if not path.is_file():
        return ToolResult(f"{path} is not a file.", is_error=True)
    uploads = getattr(ctx.agent, "uploads", None)
    if uploads is None or not ctx.session_id:
        return ToolResult("Files can't be sent from here (no chat to send them to).", True)
    try:
        data = path.read_bytes()
        saved = uploads.save(path.name, data)
        block = uploads.claim(ctx.session_id, [saved.id])[0].block()
    except AttachmentError as exc:
        return ToolResult(f"Could not send {path.name}: {exc}", is_error=True)
    except OSError as exc:
        return ToolResult(f"Could not read {path}: {exc.strerror or exc}", is_error=True)
    what = "image" if block["kind"] == "image" else "file"
    return ToolResult(
        f"Sent the {what} {block['name']} ({_size(block['size'])}) to the chat; the user sees it "
        "there. Don't paste a link to it as well.",
        attachments=[block],
    )


SEND_FILE = Tool(
    name=SEND_FILE_TOOL,
    description=(
        "Send a file from disk to the user in the chat: an image (PNG, JPEG, GIF, WebP) shows "
        "in the chat, any other file can be opened from there. Use it whenever the user should "
        "see a picture you made or found (a banner, a screenshot, a chart), instead of a link "
        "or an artifact that wraps it."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute path, or relative to the cwd."},
        },
        "required": ["path"],
        "additionalProperties": False,
    },
    run=in_thread(send_file),
    summarize=lambda args: str(args.get("path", "")),
)
