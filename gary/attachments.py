"""Files a person attaches to a message.

An upload is stored as a file under the Gary home, never inside the messages table:

    $GARY_HOME/uploads/pending/<id>/<name>      uploaded, not yet sent with a turn
    $GARY_HOME/uploads/<session>/<id>/<name>    sent with a turn in that session

next to a small ``meta.json``. The message keeps only a reference block::

    {"type": "attachment", "id": "...", "name": "photo.png", "media_type": "image/png",
     "size": 48213, "kind": "image"}

and ``expand_for_model`` turns those into what the model reads, right before each request:
images as image blocks, PDFs as document blocks (where the provider takes them), text-like files
as text up to a limit, and anything else as a note with the file's path so the model's own tools
can open it. The neutral block shapes are Anthropic's (see ``gary.store``); the OpenAI-compatible
provider converts them to its own.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import secrets
import shutil
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from gary.trust import untrusted

# Screenshots in tool results that still go to the model as images (the newest ones).
KEEP_TOOL_IMAGES = 3

# Limits, checked on the server. Images: Anthropic takes 5 MB per image, OpenAI 20 MB.
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
# A phone video: kept as a file the model's tools can open (ffmpeg and the like). Under the
# 100 MB a request may carry through a Cloudflare tunnel.
MAX_VIDEO_BYTES = 95 * 1024 * 1024
# What Gary may send the owner with send_file: any file up to this (a film, a long GIF).
MAX_SENT_BYTES = 200 * 1024 * 1024
MAX_PER_TURN = 10
MAX_TURN_BYTES = 120 * 1024 * 1024
TEXT_INLINE_CHARS = 60_000
# A rough token cost for compaction's size estimate (the stored block is only a reference).
IMAGE_TOKENS = 1600
PDF_TOKENS_PER_100KB = 1500
PENDING_TTL_SECONDS = 24 * 3600

IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
PDF_TYPE = "application/pdf"
TEXT_TYPES = frozenset(
    {
        "application/json",
        "application/xml",
        "application/x-yaml",
        "application/yaml",
        "application/toml",
        "application/x-sh",
        "application/javascript",
        "application/typescript",
        "application/sql",
        "application/x-ndjson",
    }
)
TEXT_EXTENSIONS = frozenset(
    [
        "txt",
        "md",
        "markdown",
        "rst",
        "csv",
        "tsv",
        "json",
        "jsonl",
        "ndjson",
        "yaml",
        "yml",
        "toml",
        "ini",
        "cfg",
        "conf",
        "env",
        "log",
        "xml",
        "html",
        "htm",
        "css",
        "scss",
        "js",
        "mjs",
        "cjs",
        "ts",
        "tsx",
        "jsx",
        "py",
        "rb",
        "go",
        "rs",
        "java",
        "kt",
        "swift",
        "c",
        "h",
        "cc",
        "cpp",
        "hpp",
        "cs",
        "php",
        "sh",
        "bash",
        "zsh",
        "fish",
        "ps1",
        "sql",
        "graphql",
        "proto",
        "lua",
        "pl",
        "r",
        "m",
        "dart",
        "vue",
        "svelte",
        "tf",
        "hcl",
        "dockerfile",
        "makefile",
        "gitignore",
    ]
)
EXTENSION_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".pdf": PDF_TYPE,
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
}

_ID = re.compile(r"^[0-9a-f]{16}$")
_SESSION = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


class AttachmentError(ValueError):
    """An upload or a reference to one that cannot be used. The message is for the user."""


@dataclass(frozen=True)
class Attachment:
    id: str
    name: str
    media_type: str
    size: int
    kind: str  # image, pdf, text, video, audio, file
    created_at: float

    def block(self) -> dict[str, Any]:
        """The reference stored in the message."""
        return {
            "type": "attachment",
            "id": self.id,
            "name": self.name,
            "media_type": self.media_type,
            "size": self.size,
            "kind": self.kind,
        }


def safe_name(name: str) -> str:
    """A file name that is only a name: no folders, no control characters, not empty."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    if len(name) > 120:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:110] + dot + ext[:9]) if dot and len(ext) < 10 else name[:120]
    return name or "file"


def media_type_for(name: str, given: str | None) -> str:
    given = (given or "").split(";")[0].strip().lower()
    ext = Path(name).suffix.lower()
    if ext in EXTENSION_TYPES:
        return EXTENSION_TYPES[ext]
    if given and given != "application/octet-stream":
        return given
    if ext.lstrip(".") in TEXT_EXTENSIONS or name.lower() in TEXT_EXTENSIONS:
        return "text/plain"
    if given:
        return given
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "application/octet-stream"


VIDEO_EXTENSIONS = frozenset({"mp4", "m4v", "mov", "webm", "mkv", "avi", "3gp"})


def kind_for(name: str, media_type: str) -> str:
    if media_type in IMAGE_TYPES:
        return "image"
    if media_type == PDF_TYPE:
        return "pdf"
    ext = Path(name).suffix.lower().lstrip(".")
    if media_type.startswith("video/") or ext in VIDEO_EXTENSIONS:
        return "video"
    if media_type.startswith("audio/"):
        return "audio"
    if media_type.startswith("text/") or media_type in TEXT_TYPES or ext in TEXT_EXTENSIONS:
        return "text"
    return "file"


def estimate_tokens(block: dict[str, Any]) -> int:
    """What an attachment costs in the context, roughly, for compaction's estimate."""
    kind = block.get("kind")
    size = int(block.get("size") or 0)
    if kind == "image":
        return IMAGE_TOKENS
    if kind == "pdf":
        return max(PDF_TOKENS_PER_100KB, size * PDF_TOKENS_PER_100KB // 102_400)
    if kind == "text":
        return min(size, TEXT_INLINE_CHARS) // 4 + 20
    return 60


def _link_or_copy(source: str, target: str) -> str:
    """A hard link to ``source`` at ``target``, or a copy where links do not work."""
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)
    return target


def describe(block: dict[str, Any]) -> str:
    """One line for text-only places: titles, search, summaries, memory."""
    return f"[attached {block.get('kind', 'file')}: {block.get('name', 'file')}]"


class Uploads:
    """The uploads folder of one Gary home."""

    def __init__(self, home: Path) -> None:
        self.root = Path(home) / "uploads"

    # storing ------------------------------------------------------------------------------------

    def save(self, name: str, data: bytes, media_type: str | None = None) -> Attachment:
        if not data:
            raise AttachmentError("the file is empty")
        name = safe_name(name)
        kind_type = media_type_for(name, media_type)
        kind = kind_for(name, kind_type)
        if kind == "video" and len(data) > MAX_VIDEO_BYTES:
            raise AttachmentError(
                f"{name} is {_mb(len(data))}; videos can be at most {_mb(MAX_VIDEO_BYTES)}"
            )
        if kind != "video" and len(data) > MAX_FILE_BYTES:
            raise AttachmentError(
                f"{name} is {_mb(len(data))}; files can be at most {_mb(MAX_FILE_BYTES)}"
            )
        if kind == "image" and len(data) > MAX_IMAGE_BYTES:
            raise AttachmentError(
                f"{name} is {_mb(len(data))}; images can be at most {_mb(MAX_IMAGE_BYTES)}"
            )
        if kind == "image" and not _looks_like_image(data, kind_type):
            raise AttachmentError(f"{name} is not a {kind_type.split('/')[1].upper()} image")
        if kind == "pdf" and not data.startswith(b"%PDF"):
            raise AttachmentError(f"{name} is not a PDF")
        self.prune_pending()
        attachment = Attachment(
            id=secrets.token_hex(8),
            name=name,
            media_type=kind_type,
            size=len(data),
            kind=kind,
            created_at=time.time(),
        )
        folder = self.root / "pending" / attachment.id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        (folder / "meta.json").write_text(json.dumps(asdict(attachment)), encoding="utf-8")
        return attachment

    def save_sent(self, source: Path) -> Attachment:
        """A file Gary sends the owner (send_file): copied in without reading it whole, any
        type up to MAX_SENT_BYTES. A big image is fine here; the model is not sent it again."""
        size = source.stat().st_size
        if not size:
            raise AttachmentError("the file is empty")
        name = safe_name(source.name)
        if size > MAX_SENT_BYTES:
            raise AttachmentError(
                f"{name} is {_mb(size)}; files sent to the chat can be at most "
                f"{_mb(MAX_SENT_BYTES)}"
            )
        kind_type = media_type_for(name, None)
        kind = kind_for(name, kind_type)
        with source.open("rb") as handle:
            head = handle.read(16)
        if kind == "image" and not _looks_like_image(head, kind_type):
            kind_type, kind = "application/octet-stream", "file"
        if kind == "pdf" and not head.startswith(b"%PDF"):
            kind = "file"
        self.prune_pending()
        attachment = Attachment(
            id=secrets.token_hex(8),
            name=name,
            media_type=kind_type,
            size=size,
            kind=kind,
            created_at=time.time(),
        )
        folder = self.root / "pending" / attachment.id
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, folder / name)
        (folder / "meta.json").write_text(json.dumps(asdict(attachment)), encoding="utf-8")
        return attachment

    def claim(self, session_id: str, ids: list[str], *, sent: bool = False) -> list[Attachment]:
        """Move pending uploads into a session's folder for a turn. Ids already in the session
        (sent again) are fine; unknown ones are an error, and nothing moves then."""
        if not _SESSION.match(session_id):
            raise AttachmentError("bad session id")
        if len(ids) > MAX_PER_TURN:
            raise AttachmentError(f"at most {MAX_PER_TURN} files per message")
        found: list[tuple[Attachment, Path]] = []
        for attachment_id in ids:
            if not isinstance(attachment_id, str) or not _ID.match(attachment_id):
                raise AttachmentError(f"no upload with id '{attachment_id}'")
            places = (self.root / "pending" / attachment_id, self.root / session_id / attachment_id)
            for folder in places:
                meta = _read_meta(folder)
                if meta is not None:
                    found.append((meta, folder))
                    break
            else:
                raise AttachmentError(f"no upload with id '{attachment_id}'")
        if not sent and sum(a.size for a, _ in found) > MAX_TURN_BYTES:
            raise AttachmentError(f"the files together can be at most {_mb(MAX_TURN_BYTES)}")
        out: list[Attachment] = []
        for attachment, folder in found:
            target = self.root / session_id / attachment.id
            if folder != target:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(folder), str(target))
            out.append(attachment)
        return out

    def path(self, session_id: str, block: dict[str, Any]) -> Path | None:
        """The stored file a reference block points at, or None when it is gone."""
        attachment_id = str(block.get("id") or "")
        if not _ID.match(attachment_id) or not _SESSION.match(session_id):
            return None
        meta = _read_meta(self.root / session_id / attachment_id)
        if meta is None:
            return None
        file = self.root / session_id / attachment_id / meta.name
        return file if file.is_file() else None

    def get(self, session_id: str, attachment_id: str) -> tuple[Attachment, Path] | None:
        if not _ID.match(attachment_id) or not _SESSION.match(session_id):
            return None
        folder = self.root / session_id / attachment_id
        meta = _read_meta(folder)
        if meta is None or not (folder / meta.name).is_file():
            return None
        return meta, folder / meta.name

    def copy_to(self, source_id: str, target_id: str, ids: list[str]) -> int:
        """Give ``target_id`` its own copy of files sent in ``source_id`` (a fork): hard links
        where the file system allows, else copies, so deleting either session's folder never
        takes the other's files. Ids that are not there are skipped. Returns how many."""
        if not (_SESSION.match(source_id) and _SESSION.match(target_id)):
            raise AttachmentError("bad session id")
        copied = 0
        for attachment_id in dict.fromkeys(ids):
            if not _ID.match(attachment_id):
                continue
            folder = self.root / source_id / attachment_id
            target = self.root / target_id / attachment_id
            if _read_meta(folder) is None or target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(folder, target, copy_function=_link_or_copy)
            copied += 1
        return copied

    def remove_session(self, session_id: str) -> bool:
        """Delete every file sent in a session (when the session is deleted). True when there
        was a folder to remove."""
        if not _SESSION.match(session_id) or session_id in ("pending", ".", ".."):
            return False
        folder = self.root / session_id
        if not folder.is_dir():
            return False
        shutil.rmtree(folder, ignore_errors=True)
        return True

    def prune_pending(self, now: float | None = None) -> int:
        """Remove uploads that were never sent, after a day."""
        pending = self.root / "pending"
        if not pending.is_dir():
            return 0
        cutoff = (now or time.time()) - PENDING_TTL_SECONDS
        removed = 0
        for folder in pending.iterdir():
            meta = _read_meta(folder)
            if meta is None or meta.created_at < cutoff:
                shutil.rmtree(folder, ignore_errors=True)
                removed += 1
        return removed

    # for the model ------------------------------------------------------------------------------

    def expand_for_model(
        self,
        session_id: str,
        messages: list[dict[str, Any]],
        *,
        images: bool = True,
        pdfs: bool = True,
    ) -> list[dict[str, Any]]:
        """The conversation with every attachment reference replaced by what the model reads.

        Messages without attachments are passed on as the same objects, so this costs nothing
        in a session that never had one.
        """
        out: list[dict[str, Any]] = []
        # Screenshots inside tool results (Gary's computer): only the newest few go to the model
        # as images; older ones become a line, so a long browsing session doesn't grow by an
        # image per step forever.
        nested = [
            (mi, bi)
            for mi, m in enumerate(messages)
            if isinstance(m.get("content"), list)
            for bi, b in enumerate(m["content"])
            if isinstance(b, dict)
            and b.get("type") == "tool_result"
            and isinstance(b.get("content"), list)
            and any(isinstance(x, dict) and x.get("type") == "attachment" for x in b["content"])
        ]
        recent = set(nested[-KEEP_TOOL_IMAGES:])
        for mi, message in enumerate(messages):
            content = message.get("content")
            if any(key[0] == mi for key in nested):
                new_blocks = []
                for bi, block in enumerate(content):
                    if (mi, bi) in nested:
                        inner = []
                        for part in block["content"]:
                            if isinstance(part, dict) and part.get("type") == "attachment":
                                if (mi, bi) in recent:
                                    inner.extend(
                                        self._for_model(session_id, part, images=images, pdfs=pdfs)
                                    )
                                else:
                                    inner.append(
                                        {"type": "text", "text": "[an earlier screenshot]"}
                                    )
                            else:
                                inner.append(part)
                        block = {**block, "content": inner}
                    new_blocks.append(block)
                message = {**message, "content": new_blocks}
                content = new_blocks
            if not isinstance(content, list) or not any(
                isinstance(b, dict) and b.get("type") == "attachment" for b in content
            ):
                out.append(message)
                continue
            blocks: list[dict[str, Any]] = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "attachment":
                    blocks.extend(self._for_model(session_id, block, images=images, pdfs=pdfs))
                else:
                    blocks.append(block)
            out.append({**message, "content": blocks})
        return out

    def _for_model(
        self, session_id: str, block: dict[str, Any], *, images: bool, pdfs: bool
    ) -> list[dict[str, Any]]:
        name = str(block.get("name") or "file")
        file = self.path(session_id, block)
        if file is None:
            return [{"type": "text", "text": f"[The attached file {name} is no longer stored.]"}]
        kind = block.get("kind")
        media_type = str(block.get("media_type") or "application/octet-stream")
        if kind == "image" and int(block.get("size") or 0) > MAX_IMAGE_BYTES:
            # a big picture Gary sent (a long GIF): too big for the model, the owner has it
            return [
                {
                    "type": "text",
                    "text": f"[Image {name}, {_mb(int(block.get('size') or 0))}, saved at {file}]",
                }
            ]
        if kind == "image" and images:
            data = base64.b64encode(file.read_bytes()).decode("ascii")
            return [
                {"type": "text", "text": f"[Attached image: {name}]"},
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": media_type, "data": data},
                },
            ]
        if kind == "pdf" and pdfs:
            data = base64.b64encode(file.read_bytes()).decode("ascii")
            return [
                {
                    "type": "document",
                    "source": {"type": "base64", "media_type": PDF_TYPE, "data": data},
                    "title": name,
                }
            ]
        if kind == "text":
            raw = file.read_bytes()
            text = raw.decode("utf-8", errors="replace")
            cut = len(text) > TEXT_INLINE_CHARS
            if cut:
                text = text[:TEXT_INLINE_CHARS]
            note = (
                f"\n[Only the first {TEXT_INLINE_CHARS} characters are shown. "
                f"The whole file is at {file}.]"
                if cut
                else ""
            )
            # the owner's message is his; the file is someone else's words
            return [
                {
                    "type": "text",
                    "text": (
                        f'<attached_file name="{name}" path="{file}">\n'
                        f"{untrusted.wrap(f'the attached file {name}', text)}\n"
                        f"</attached_file>{note}"
                    ),
                }
            ]
        return [
            {
                "type": "text",
                "text": (
                    f"[The user attached a file: {name} ({media_type}, "
                    f"{_mb(int(block.get('size') or 0))}). "
                    f"It is saved at {file}. Use your tools to read it if you need it.]"
                ),
            }
        ]


def attachment_blocks(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [b for b in content if isinstance(b, dict) and b.get("type") == "attachment"]


def _read_meta(folder: Path) -> Attachment | None:
    try:
        data = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        return Attachment(**data)
    except (OSError, ValueError, TypeError):
        return None


def _looks_like_image(data: bytes, media_type: str) -> bool:
    if media_type == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if media_type == "image/jpeg":
        return data.startswith(b"\xff\xd8")
    if media_type == "image/gif":
        return data[:6] in (b"GIF87a", b"GIF89a")
    if media_type == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def _mb(size: int) -> str:
    if size < 1024 * 1024:
        return f"{max(1, round(size / 1024))} kB"
    return f"{size / (1024 * 1024):.1f} MB".replace(".0 MB", " MB")
