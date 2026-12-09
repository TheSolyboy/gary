"""Themes on disk: `$GARY_HOME/themes/`.

    themes/<name>.json                       a file the user dropped in by hand, id file/<name>
    themes/market/<owner>~<repo>[~dir...].json   an installed marketplace theme

`~` is not allowed in an id, so a file name maps back to its id. A hand-made file is a theme
as the author wrote it (`gary-theme.json`'s contents). A marketplace theme is stored as the
theme the daemon fetched from GitHub and validated itself, with where it came from:

    {"installed": {"repo", "path", "sha", "installed_at"}, "theme": {...as published...}}

Every file is validated again each time it is read, so a file that was edited, or that a newer
schema no longer accepts, shows up with a `problem` and cannot be made active. It never breaks
the list. Nothing here runs or fetches anything: a theme is data (see schema.py).
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gary.strings import t
from gary.themes import schema
from gary.themes.ids import BUILTIN, SHA, ThemeId, ThemeIdError, parse_id

MARKET_DIR = "market"
LISTED_MAX = 300  # themes listed, at most; a folder with more is cut
# the installed record wraps a theme, so its file may hold a little more than the theme's own limit
MAX_STORED = schema.MAX_BYTES + 2048


class ThemeInvalid(ValueError):
    """A theme that does not pass schema.validate. ``errors`` is the validator's list."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__(errors[0] if errors else t("themes.invalid"))
        self.errors = errors


def parse_theme_text(raw: bytes) -> Any:
    """The JSON in a theme file's bytes. ValueError with a plain sentence when it is not."""
    if len(raw) > schema.MAX_BYTES:
        raise ValueError(t("themes.too_big", kb=schema.MAX_BYTES // 1024))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(t("themes.not_utf8")) from exc
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError(t("themes.not_json")) from exc


def check(data: Any) -> dict:
    """The full theme for ``data``, or ThemeInvalid with the validator's errors."""
    theme, errors = schema.validate(data)
    if theme is None:
        raise ThemeInvalid(errors)
    return theme


def builtin_entry() -> dict[str, Any]:
    return {"id": BUILTIN, "source": "builtin", "theme": schema.default_theme()}


def _market_file(tid: ThemeId) -> str:
    return tid.id.replace("/", "~") + ".json"


def _id_from_market_file(name: str) -> ThemeId | None:
    if not name.endswith(".json"):
        return None
    try:
        tid = parse_id(name[: -len(".json")].replace("~", "/"))
    except ThemeIdError:
        return None
    return tid if tid.kind == "market" and _market_file(tid) == name else None


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class ThemeStore:
    def __init__(self, home: Path) -> None:
        self.dir = Path(home) / "themes"

    # reading ----------------------------------------------------------------------------------

    def _read(self, path: Path, limit: int) -> bytes | None:
        """The file's bytes, at most ``limit`` + 1 of them. None for a link, a folder or
        anything else that is not a plain file."""
        try:
            if path.is_symlink() or not path.is_file():
                return None
            with path.open("rb") as handle:
                return handle.read(limit + 1)
        except OSError:
            return None

    def _file_entry(self, tid: ThemeId, path: Path) -> dict[str, Any] | None:
        raw = self._read(path, schema.MAX_BYTES)
        if raw is None:
            return None
        entry: dict[str, Any] = {"id": tid.id, "source": "file", "theme": None}
        try:
            entry["theme"] = check(parse_theme_text(raw))
        except ValueError as exc:  # ThemeInvalid too: its message is the first error
            entry["problem"] = str(exc)
        return entry

    def _market_entry(self, tid: ThemeId, path: Path) -> dict[str, Any] | None:
        raw = self._read(path, MAX_STORED)
        if raw is None:
            return None
        entry: dict[str, Any] = {
            "id": tid.id,
            "source": "market",
            "theme": None,
            "repo": tid.full_repo,
            "path": tid.folder.lower(),
        }
        try:
            if len(raw) > MAX_STORED:
                raise ValueError(t("themes.too_big", kb=MAX_STORED // 1024))
            try:
                record = json.loads(raw.decode("utf-8"))
            except (ValueError, RecursionError) as exc:
                raise ValueError(t("themes.not_json")) from exc
            if not isinstance(record, dict) or not isinstance(record.get("installed"), dict):
                raise ValueError(t("themes.unreadable"))
            where = record["installed"]
            entry["repo"], entry["path"] = tid.full_repo, str(where.get("path") or "")
            sha, when = where.get("sha"), where.get("installed_at")
            if isinstance(sha, str) and SHA.fullmatch(sha):
                entry["sha"] = sha
            if isinstance(when, str) and len(when) <= 40:
                entry["installed_at"] = when
            entry["theme"] = check(record.get("theme"))
        except ValueError as exc:  # ThemeInvalid too: its message is the first error
            entry["problem"] = str(exc)
        return entry

    def list(self) -> list[dict[str, Any]]:
        """The built-in theme, then installed marketplace themes, then the user's own files."""
        found: list[dict[str, Any]] = []
        try:
            market = sorted((self.dir / MARKET_DIR).iterdir())
        except OSError:
            market = []
        for path in market:
            tid = _id_from_market_file(path.name)
            entry = self._market_entry(tid, path) if tid else None
            if entry is not None:
                found.append(entry)
        try:
            own = sorted(self.dir.iterdir())
        except OSError:
            own = []
        for path in own:
            if not path.name.endswith(".json"):
                continue
            try:
                tid = parse_id(f"file/{path.name[: -len('.json')]}")
            except ThemeIdError:
                continue
            entry = self._file_entry(tid, path)
            if entry is not None:
                found.append(entry)
        return [builtin_entry(), *found[:LISTED_MAX]]

    def get(self, tid: ThemeId) -> dict[str, Any] | None:
        """One theme's entry, or None when nothing is stored under that id."""
        if tid.kind == "builtin":
            return builtin_entry()
        if tid.kind == "file":
            return self._file_entry(tid, self.dir / f"{tid.name}.json")
        return self._market_entry(tid, self.dir / MARKET_DIR / _market_file(tid))

    # writing ----------------------------------------------------------------------------------

    def save_market(self, tid: ThemeId, sha: str, data: Any) -> tuple[dict[str, Any], bool]:
        """Validate ``data`` (the theme as published at ``sha``) and keep it. Returns its entry
        and whether it was installed for the first time. ThemeInvalid when it does not pass."""
        from gary.configedit import write_atomic

        if tid.kind != "market" or not SHA.fullmatch(sha):
            raise ValueError("a marketplace id and a commit id are needed")
        check(data)
        path = self.dir / MARKET_DIR / _market_file(tid)
        first = not path.exists()
        record = {
            "installed": {
                "repo": tid.full_repo,
                "path": tid.folder,
                "sha": sha,
                "installed_at": _now(),
            },
            "theme": data,
        }
        write_atomic(path, json.dumps(record, indent=2, ensure_ascii=False) + "\n")
        entry = self._market_entry(tid, path)
        assert entry is not None
        return entry, first

    def remove(self, tid: ThemeId) -> bool:
        """Take a marketplace or file theme away. False when there was none."""
        if tid.kind == "builtin":
            raise ValueError(t("themes.builtin_stays"))
        path = (
            self.dir / f"{tid.name}.json"
            if tid.kind == "file"
            else self.dir / MARKET_DIR / _market_file(tid)
        )
        try:
            if path.is_symlink() or path.is_file():
                os.unlink(path)
                return True
        except OSError:
            pass
        return False


def active_id(configured: str, entries: list[dict[str, Any]]) -> str:
    """The id that is in use: the configured one if it is installed and passes the checks,
    else Gary's own."""
    for entry in entries:
        if entry["id"] == configured and not entry.get("problem"):
            return configured
    return BUILTIN
