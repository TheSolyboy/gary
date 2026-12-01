"""Artifacts: a page, an SVG, a document or a code file Gary made for the owner to look at, keep
or reuse. Each one has a title, a kind and versions (every change is a new version), the session
and agent that made it, and timestamps. They live in SQLite (migration 15) next to the sessions,
and outlive the chat that made them.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
import time
from dataclasses import asdict, dataclass
from typing import Any

KINDS = ("html", "svg", "markdown", "code")
MAX_BYTES = 2 * 1024 * 1024  # one version, UTF-8
MAX_TITLE = 200
EXCERPT_CHARS = 160

# What /raw answers with: an artifact opened on its own is a document of its own, never the app.
CONTENT_TYPES = {
    "html": "text/html; charset=utf-8",
    "svg": "image/svg+xml; charset=utf-8",
    "markdown": "text/plain; charset=utf-8",
    "code": "text/plain; charset=utf-8",
}
# A document in a sandbox without allow-same-origin has an opaque origin: its scripts can't
# read the web UI's cookie, the token or anything else of Gary's, even on Gary's own host.
# Its scripts and styles are inline, and it loads nothing from the network (the artifacts skill
# says so): an artifact can't send what it holds to someone else's server by an image or a fetch.
RAW_CSP = (
    "sandbox allow-scripts allow-popups allow-forms; default-src 'none'; "
    "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
    "font-src data:; media-src data: blob:; connect-src 'none'; form-action 'none'; "
    "base-uri 'none'"
)
# An svg shown in a frame (/raw?frame=1): put in a page that scales it to fit the frame.
SVG_FRAME = (
    '<!doctype html><meta charset="utf-8"><style>html,body{margin:0;height:100%;'
    "background:#120d0a}body{display:grid;place-items:center}body>svg{max-width:100%;"
    "max-height:100vh;width:auto;height:auto}</style>"
)
EXTENSIONS = {"html": "html", "svg": "svg", "markdown": "md"}
LANGUAGE_EXTENSIONS = {
    "python": "py",
    "javascript": "js",
    "typescript": "ts",
    "tsx": "tsx",
    "jsx": "jsx",
    "bash": "sh",
    "shell": "sh",
    "sh": "sh",
    "rust": "rs",
    "go": "go",
    "swift": "swift",
    "json": "json",
    "yaml": "yaml",
    "toml": "toml",
    "css": "css",
    "sql": "sql",
    "c": "c",
    "cpp": "cpp",
    "java": "java",
    "kotlin": "kt",
    "ruby": "rb",
    "php": "php",
    "lua": "lua",
}


class ArtifactError(ValueError):
    """A change that can't be made. The message is for the model or the person."""


class NotFound(ArtifactError):
    pass


@dataclass(frozen=True)
class Artifact:
    id: str
    session_id: str | None
    agent: str
    title: str
    kind: str
    language: str
    created_at: float
    updated_at: float
    pinned_at: float | None
    version: int  # the newest
    size: int  # of the newest version, in bytes

    def public(self) -> dict[str, Any]:
        data = asdict(self)
        data["pinned"] = self.pinned_at is not None
        data["versions"] = self.version
        return data


def excerpt(kind: str, content: str, limit: int = EXCERPT_CHARS) -> str:
    """A short line of what is in it: the text of a page or a document, the start of code."""
    text = content
    if kind in ("html", "svg"):
        text = re.sub(r"(?is)<(script|style|head)\b.*?</\1\s*>", " ", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = re.sub(r"&nbsp;", " ", text)
    elif kind == "markdown":
        text = re.sub(r"(?m)^\s{0,3}(#{1,6}|[-*+>]|\d+\.)\s+", "", text)
        text = re.sub(r"[*_`]+", "", text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def file_name(title: str, kind: str, language: str = "") -> str:
    """A file name to save it under: the title, made safe, and an extension for the kind."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", title).strip("-.")[:80] or "artifact"
    if kind == "code":
        ext = LANGUAGE_EXTENSIONS.get(language.lower(), "txt")
    else:
        ext = EXTENSIONS.get(kind, "txt")
    return f"{stem}.{ext}"


def check_content(content: str) -> int:
    size = len(content.encode("utf-8"))
    if size > MAX_BYTES:
        raise ArtifactError(
            f"The content is {size / 1024 / 1024:.1f} MB; an artifact version holds at most "
            f"{MAX_BYTES // 1024 // 1024} MB. Make it smaller (split it, or leave data out)."
        )
    if not content.strip():
        raise ArtifactError("The content is empty.")
    return size


def apply_edits(content: str, edits: list[Any]) -> str:
    """Each edit replaces one exact, unique piece of the text (like patch_file), in order."""
    if not edits:
        raise ArtifactError("edits is empty: give at least one {old, new}.")
    for number, edit in enumerate(edits, start=1):
        if not isinstance(edit, dict) or not isinstance(edit.get("old"), str):
            raise ArtifactError(f"Edit {number} must be an object with 'old' and 'new' text.")
        old, new = edit["old"], edit.get("new", "")
        if not isinstance(new, str):
            raise ArtifactError(f"Edit {number}: 'new' must be text.")
        if not old:
            raise ArtifactError(f"Edit {number}: 'old' must not be empty.")
        count = content.count(old)
        if count == 0:
            raise ArtifactError(
                f"Edit {number}: 'old' was not found. It must match the current version exactly, "
                "including whitespace. read the artifact if you don't have it in front of you."
            )
        if count > 1:
            raise ArtifactError(
                f"Edit {number}: 'old' matches {count} places. Add more context to make it unique."
            )
        content = content.replace(old, new, 1)
    return content


class ArtifactStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    # reading ---------------------------------------------------------------------------------

    _SELECT = """
        SELECT a.*, v.version AS version, v.size AS size
        FROM artifacts a
        JOIN artifact_versions v ON v.artifact_id = a.id
            AND v.version = (SELECT MAX(version) FROM artifact_versions WHERE artifact_id = a.id)
    """

    @staticmethod
    def _row(row: sqlite3.Row) -> Artifact:
        return Artifact(
            id=row["id"],
            session_id=row["session_id"],
            agent=row["agent"],
            title=row["title"],
            kind=row["kind"],
            language=row["language"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            pinned_at=row["pinned_at"],
            version=row["version"],
            size=row["size"],
        )

    def get(self, artifact_id: str) -> Artifact:
        row = self.conn.execute(f"{self._SELECT} WHERE a.id = ?", (artifact_id,)).fetchone()
        if row is None:
            raise NotFound(f"There is no artifact '{artifact_id}'.")
        return self._row(row)

    def content(self, artifact_id: str, version: int | None = None) -> tuple[int, str]:
        """(version, content): the newest, or the one asked for."""
        if version is None:
            row = self.conn.execute(
                "SELECT version, content FROM artifact_versions WHERE artifact_id = ? "
                "ORDER BY version DESC LIMIT 1",
                (artifact_id,),
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT version, content FROM artifact_versions "
                "WHERE artifact_id = ? AND version = ?",
                (artifact_id, version),
            ).fetchone()
        if row is None:
            if version is not None and self.exists(artifact_id):
                raise NotFound(f"Artifact '{artifact_id}' has no version {version}.")
            raise NotFound(f"There is no artifact '{artifact_id}'.")
        return int(row["version"]), str(row["content"])

    def exists(self, artifact_id: str) -> bool:
        found = self.conn.execute("SELECT 1 FROM artifacts WHERE id = ?", (artifact_id,))
        return found.fetchone() is not None

    def versions(self, artifact_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT version, size, created_at FROM artifact_versions WHERE artifact_id = ? "
            "ORDER BY version",
            (artifact_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def list(
        self,
        *,
        query: str = "",
        kind: str = "",
        agent: str = "",
        session: str = "",
        limit: int = 200,
    ) -> list[Artifact]:
        """Newest first, pinned ones before the rest. ``query`` looks in the title and in the
        newest version's content."""
        where, params = [], []
        if kind:
            where.append("a.kind = ?")
            params.append(kind)
        if agent:
            where.append("a.agent = ?")
            params.append(agent)
        if session:
            where.append("a.session_id = ?")
            params.append(session)
        if query:
            like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(a.title LIKE ? ESCAPE '\\' OR v.content LIKE ? ESCAPE '\\')")
            params += [like, like]
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        rows = self.conn.execute(
            f"{self._SELECT}{clause} ORDER BY a.pinned_at IS NULL, a.pinned_at DESC, "
            "a.updated_at DESC LIMIT ?",
            (*params, max(1, limit)),
        ).fetchall()
        return [self._row(row) for row in rows]

    def count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0])

    def excerpts(self, artifacts: list[Artifact]) -> dict[str, str]:
        out: dict[str, str] = {}
        for artifact in artifacts:
            _, content = self.content(artifact.id, artifact.version)
            out[artifact.id] = excerpt(artifact.kind, content)
        return out

    def heads(self, artifacts: list[Artifact], lines: int = 14) -> dict[str, str]:
        """The first lines of each (for a markdown or code card's picture)."""
        out: dict[str, str] = {}
        for artifact in artifacts:
            _, content = self.content(artifact.id, artifact.version)
            out[artifact.id] = "\n".join(content[:4000].splitlines()[:lines])
        return out

    # changing --------------------------------------------------------------------------------

    def create(
        self,
        *,
        title: str,
        kind: str,
        content: str,
        language: str = "",
        session_id: str | None = None,
        agent: str = "gary",
    ) -> Artifact:
        title = _title(title)
        kind, language = _kind(kind, language)
        size = check_content(content)
        now = time.time()
        artifact_id = "art-" + secrets.token_hex(4)
        while self.exists(artifact_id):
            artifact_id = "art-" + secrets.token_hex(4)
        self.conn.execute("BEGIN")
        try:
            self.conn.execute(
                "INSERT INTO artifacts (id, session_id, agent, title, kind, language, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (artifact_id, session_id or None, agent or "gary", title, kind, language, now, now),
            )
            self.conn.execute(
                "INSERT INTO artifact_versions (artifact_id, version, content, size, created_at) "
                "VALUES (?, 1, ?, ?, ?)",
                (artifact_id, content, size, now),
            )
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        return self.get(artifact_id)

    def update(
        self,
        artifact_id: str,
        *,
        content: str | None = None,
        edits: list[Any] | None = None,
        title: str | None = None,
    ) -> Artifact:
        """A new version from the whole new ``content`` or from ``edits`` to the newest one."""
        current = self.get(artifact_id)
        if content is not None and edits is not None:
            raise ArtifactError("Give either content (a rewrite) or edits, not both.")
        if content is None and edits is None:
            raise ArtifactError("Give the new content, or edits to the current version.")
        _, before = self.content(artifact_id)
        after = content if content is not None else apply_edits(before, edits or [])
        size = check_content(after)
        if after == before and (title is None or _title(title) == current.title):
            raise ArtifactError("Nothing changed: the new version would be the same as the last.")
        now = time.time()
        version = current.version + 1
        self.conn.execute("BEGIN")
        try:
            self.conn.execute(
                "INSERT INTO artifact_versions (artifact_id, version, content, size, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (artifact_id, version, after, size, now),
            )
            self.conn.execute(
                "UPDATE artifacts SET updated_at = ?, title = ? WHERE id = ?",
                (now, _title(title) if title is not None else current.title, artifact_id),
            )
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        return self.get(artifact_id)

    def rename(self, artifact_id: str, title: str) -> Artifact:
        self.get(artifact_id)
        self.conn.execute(
            "UPDATE artifacts SET title = ? WHERE id = ?", (_title(title), artifact_id)
        )
        return self.get(artifact_id)

    def set_pinned(self, artifact_id: str, pinned: bool) -> Artifact:
        self.get(artifact_id)
        self.conn.execute(
            "UPDATE artifacts SET pinned_at = ? WHERE id = ?",
            (time.time() if pinned else None, artifact_id),
        )
        return self.get(artifact_id)

    def delete(self, artifact_id: str) -> None:
        self.get(artifact_id)
        self.conn.execute("DELETE FROM artifacts WHERE id = ?", (artifact_id,))


def _title(title: Any) -> str:
    if not isinstance(title, str) or not title.strip():
        raise ArtifactError("An artifact needs a title that says what it is.")
    title = " ".join(title.split())
    return title if len(title) <= MAX_TITLE else title[: MAX_TITLE - 1] + "…"


def _kind(kind: Any, language: Any) -> tuple[str, str]:
    if kind not in KINDS:
        raise ArtifactError(f"kind must be one of {', '.join(KINDS)}.")
    language = str(language or "").strip().lower()[:40]
    if kind == "code" and not language:
        raise ArtifactError("A code artifact needs its language (python, bash, typescript...).")
    return kind, language if kind == "code" else ""


def summary_line(artifact: Artifact) -> str:
    what = f"{artifact.kind}, {artifact.language}" if artifact.language else artifact.kind
    return f'{artifact.id} v{artifact.version}: "{artifact.title}" ({what}, {_size(artifact.size)})'


def _size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def artifact_row(made: dict[str, Any]) -> str:
    """The artifact tool's row in the terminal: what it made, and where to see it."""
    from gary.strings import t

    if made.get("action") == "create":  # the row's summary already says the kind and title
        return t("artifacts.row_made", version=made.get("version"))
    kind = f"{made.get('kind')}/{made['language']}" if made.get("language") else made.get("kind")
    return t("artifacts.row", title=made.get("title"), kind=kind, version=made.get("version"))


def event(artifact: Artifact, action: str, content: str = "") -> dict[str, Any]:
    """What a client is told when the tool made or changed one (tool_finished.artifact)."""
    return {
        "excerpt": excerpt(artifact.kind, content),
        "id": artifact.id,
        "version": artifact.version,
        "title": artifact.title,
        "kind": artifact.kind,
        "language": artifact.language,
        "action": action,
    }
