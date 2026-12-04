"""The ``send_file`` tool: put a file from disk into the chat, for the user to see.

An image, a video or audio plays in the chat (every client draws it where the call is); every
file, of any type, can be downloaded from there. The file is copied into the session's uploads,
so it stays when the original changes or goes. The model sees what it sent, too (a picture
under 5 MB as an image).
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
        saved = uploads.save_sent(path)
        block = uploads.claim(ctx.session_id, [saved.id], sent=True)[0].block()
    except AttachmentError as exc:
        return ToolResult(f"Could not send {path.name}: {exc}", is_error=True)
    except OSError as exc:
        return ToolResult(f"Could not read {path}: {exc.strerror or exc}", is_error=True)
    what = block["kind"] if block["kind"] in ("image", "video") else "file"
    return ToolResult(
        f"Sent the {what} {block['name']} ({_size(block['size'])}) to the chat; the user sees it "
        "there. Don't paste a link to it as well.",
        attachments=[block],
    )


SEND_FILE = Tool(
    name=SEND_FILE_TOOL,
    description=(
        "Send any file from disk to the user in the chat (up to 200 MB): images and GIFs, "
        "videos, audio, PDFs, documents, archives, anything. The chat shows a preview where it "
        "can (pictures, video, audio) and every file gets a download button. Use it whenever "
        "the user should get a file you made or found, instead of a link, an upload elsewhere "
        "or a tunnel."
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
