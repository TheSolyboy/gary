"""Themes on disk: `$GARY_HOME/themes/`.

    themes/<name>.json                       a file the user dropped in by hand, id file/<name>
    themes/<name>/gary-theme.json (+ files)  the same as a folder: the stylesheet and the pictures
                                             sit next to it, by the names the JSON lists
    themes/market/<owner>~<repo>[~dir...].json   an installed marketplace theme
    themes/market/<owner>~<repo>[~dir...].files/ its stylesheet and pictures

`~` is not allowed in an id, so a file name maps back to its id. A hand-made theme is as the
author wrote it (`gary-theme.json`'s contents). A marketplace theme is stored as the theme the
daemon fetched from GitHub and validated itself, with where it came from:

    {"installed": {"repo", "path", "sha", "installed_at"}, "theme": {...as published...}}

Every theme is validated again each time it is read, files included (a file's check is kept
until the file changes), so a theme that was edited, or that a newer schema no longer accepts,
shows up with a `problem` and cannot be made active. It never breaks the list. Nothing here runs
or fetches anything: a theme is data and a stylesheet (see schema.py), and a file is only ever
read by a name the validated JSON lists, never by a path from outside.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import threading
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
CHECKED_KEPT = LISTED_MAX  # packages whose check is remembered until a file changes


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


class ThemeFileMissing(LookupError):
    """The theme has no such file (or no theme with files is stored under that id)."""


def builtin_entry() -> dict[str, Any]:
    return {"id": BUILTIN, "source": "builtin", "theme": schema.default_theme()}


def _market_file(tid: ThemeId) -> str:
    return tid.id.replace("/", "~") + ".json"


def _market_files(tid: ThemeId) -> str:
    return tid.id.replace("/", "~") + ".files"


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
        # (what the files were like) -> (what was wrong with them, a short id of them)
        self._checked: dict[tuple[Any, ...], tuple[list[str], str]] = {}
        self._lock = threading.Lock()  # an install checks in a thread while a list checks here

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

    def _plain_dir(self, path: Path) -> bool:
        try:
            return path.is_dir() and not path.is_symlink()
        except OSError:
            return False

    def _package(self, folder: Path | None, theme: dict) -> tuple[list[str], str]:
        """What is wrong with the files ``theme`` lists in ``folder`` (all of them, as
        schema.validate_package would say), and a short id of what they are now. The answer is
        kept while no file changes, so listing themes does not read every picture each time."""
        names = schema.package_files(theme)
        if not names:
            return [], ""
        key: list[Any] = [folder and str(folder), json.dumps(theme, sort_keys=True)]
        for name in names:
            try:
                info = (folder / name).lstat() if folder else None
            except OSError:
                info = None
            if info is None or not stat.S_ISREG(info.st_mode):
                key.append((name, None))
            else:
                key.append((name, info.st_size, info.st_mtime_ns, info.st_ino))
        with self._lock:
            kept = self._checked.get(tuple(map(str, key)))
        if kept is not None:
            return kept
        files: dict[str, bytes] = {}
        for name in names:
            cap = schema.CSS_MAX_BYTES if name == theme["css"] else schema.ASSET_MAX_BYTES
            raw = self._read(folder / name, cap) if folder else None
            if raw is not None:
                files[name] = raw
        errors = schema.validate_package(_without_scheme(theme), files)[1]
        rev = hashlib.sha256(repr(key).encode()).hexdigest()[:16]
        with self._lock:
            if len(self._checked) >= CHECKED_KEPT:
                self._checked.pop(next(iter(self._checked)))
            self._checked[tuple(map(str, key))] = (errors, rev)
        return errors, rev

    def _check_package(self, entry: dict[str, Any], folder: Path | None) -> None:
        """Put the theme's files through their checks. A package that fails loses its theme
        and gets a problem; one that passes gets a `rev` when it has files."""
        theme = entry["theme"]
        if theme is None:
            return
        errors, rev = self._package(folder, theme)
        if errors:
            entry["theme"], entry["problem"] = None, errors[0]
        elif rev:
            entry["rev"] = rev

    def _file_source(self, name: str) -> tuple[Path | None, Path | None, str]:
        """(the manifest, the folder with the files or None, a problem). A theme is either
        `<name>.json` or a folder `<name>/` with `gary-theme.json` in it."""
        single, folder = self.dir / f"{name}.json", self.dir / name
        has_folder = (
            name != MARKET_DIR
            and self._plain_dir(folder)
            and (folder / schema.FILE_NAME).is_file()
            and not (folder / schema.FILE_NAME).is_symlink()
        )
        has_single = single.is_file() and not single.is_symlink()
        if has_folder and has_single:
            return None, None, t("themes.both_forms", name=name)
        if has_folder:
            return folder / schema.FILE_NAME, folder, ""
        return (single, None, "") if has_single else (None, None, "")

    def _file_entry(self, tid: ThemeId) -> dict[str, Any] | None:
        manifest, folder, problem = self._file_source(tid.name)
        entry: dict[str, Any] = {"id": tid.id, "source": "file", "theme": None}
        if problem:
            entry["problem"] = problem
            return entry
        raw = self._read(manifest, schema.MAX_BYTES) if manifest else None
        if raw is None:
            return None
        try:
            entry["theme"] = check(parse_theme_text(raw))
        except ValueError as exc:  # ThemeInvalid too: its message is the first error
            entry["problem"] = str(exc)
            return entry
        self._check_package(entry, folder)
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
        folder = path.with_name(_market_files(tid))
        self._check_package(entry, folder if self._plain_dir(folder) else None)
        return entry

    def list(self) -> list[dict[str, Any]]:
        """The built-in theme, then installed marketplace themes, then the user's own."""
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
        names: dict[str, None] = {}  # file theme names, in the order the files are met
        for path in own:
            if path.name.endswith(".json"):
                names[path.name[: -len(".json")]] = None
            elif path.name != MARKET_DIR and self._plain_dir(path):
                names[path.name] = None
        for name in names:
            try:
                tid = parse_id(f"file/{name}")
            except ThemeIdError:
                continue
            entry = self._file_entry(tid)
            if entry is not None:
                found.append(entry)
        return [builtin_entry(), *found[:LISTED_MAX]]

    def get(self, tid: ThemeId) -> dict[str, Any] | None:
        """One theme's entry, or None when nothing is stored under that id."""
        if tid.kind == "builtin":
            return builtin_entry()
        if tid.kind == "file":
            return self._file_entry(tid)
        return self._market_entry(tid, self.dir / MARKET_DIR / _market_file(tid))

    def _folder(self, tid: ThemeId) -> Path | None:
        if tid.kind == "file":
            return self._file_source(tid.name)[1]
        folder = self.dir / MARKET_DIR / _market_files(tid)
        return folder if self._plain_dir(folder) else None

    def read_file(self, tid: ThemeId, name: str) -> tuple[bytes, str]:
        """One file of an installed theme (its stylesheet or a picture), checked again as it is
        read, and its content type. ``name`` has to be one the theme's own JSON lists: it is
        never used as a path. ThemeFileMissing when there is no such file, ThemeInvalid when
        the theme or the file no longer passes."""
        entry = self.get(tid)
        if entry is None or entry["theme"] is None:
            if entry is not None and entry.get("problem"):
                raise ThemeInvalid([entry["problem"]])
            raise ThemeFileMissing(name)
        theme = entry["theme"]
        folder = self._folder(tid)
        if name not in schema.package_files(theme) or folder is None:
            raise ThemeFileMissing(name)
        is_css = name == theme["css"]
        raw = self._read(folder / name, schema.CSS_MAX_BYTES if is_css else schema.ASSET_MAX_BYTES)
        if raw is None:
            raise ThemeFileMissing(name)
        errors = schema.check_file(theme, name, raw)
        if errors:
            raise ThemeInvalid(errors)
        if is_css:
            return raw, "text/css; charset=utf-8"
        return raw, f"image/{schema.sniff_image(raw)}"

    # writing ----------------------------------------------------------------------------------

    def save_market(
        self, tid: ThemeId, sha: str, data: Any, files: dict[str, bytes] | None = None
    ) -> tuple[dict[str, Any], bool]:
        """Validate ``data`` (the theme as published at ``sha``) and its ``files`` (name to
        bytes) and keep them. Returns its entry and whether it was installed for the first time.
        ThemeInvalid when it does not pass."""
        from gary.configedit import write_atomic

        if tid.kind != "market" or not SHA.fullmatch(sha):
            raise ValueError("a marketplace id and a commit id are needed")
        theme, errors = schema.validate_package(data, files or {})
        if theme is None:
            raise ThemeInvalid(errors)
        market = self.dir / MARKET_DIR
        path = market / _market_file(tid)
        folder = market / _market_files(tid)
        first = not path.exists()
        names = schema.package_files(theme)
        if names:
            market.mkdir(parents=True, exist_ok=True)
            fresh = Path(tempfile.mkdtemp(prefix=f".{folder.name}.", dir=market))
            try:
                for name in names:
                    assert Path(name).name == name  # the schema only lets plain names through
                    (fresh / name).write_bytes((files or {})[name])
                _drop(folder)
                os.replace(fresh, folder)
            except BaseException:
                shutil.rmtree(fresh, ignore_errors=True)
                raise
        else:
            _drop(folder)  # an update that no longer has files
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
        """Take a marketplace or file theme away, with its stylesheet and pictures. False when
        there was none."""
        if tid.kind == "builtin":
            raise ValueError(t("themes.builtin_stays"))
        removed = False
        if tid.kind == "market":
            removed = _unlink(self.dir / MARKET_DIR / _market_file(tid))
            removed = _drop(self.dir / MARKET_DIR / _market_files(tid)) or removed
        else:
            removed = _unlink(self.dir / f"{tid.name}.json")
            folder = self.dir / tid.name
            if tid.name != MARKET_DIR and self._plain_dir(folder):
                # a folder the user made: the files in it go, a folder inside it is theirs
                try:
                    for path in folder.iterdir():
                        if path.is_symlink() or path.is_file():
                            os.unlink(path)
                    folder.rmdir()
                    removed = True
                except OSError:
                    removed = True
        return removed


def _unlink(path: Path) -> bool:
    try:
        if path.is_symlink() or path.is_file():
            os.unlink(path)
            return True
    except OSError:
        pass
    return False


def _drop(folder: Path) -> bool:
    """Remove a folder the daemon made (never what a link points to). True when there was one."""
    try:
        if folder.is_symlink():
            os.unlink(folder)
            return True
        if folder.is_dir():
            shutil.rmtree(folder)
            return True
    except OSError:
        pass
    return False


def _without_scheme(theme: dict) -> dict:
    """A validated theme as the JSON that gives it again (`scheme` is worked out, not given)."""
    return {key: value for key, value in theme.items() if key != "scheme"}


def active_id(configured: str, entries: list[dict[str, Any]]) -> str:
    """The id that is in use: the configured one if it is installed and passes the checks,
    else Gary's own."""
    for entry in entries:
        if entry["id"] == configured and not entry.get("problem"):
            return configured
    return BUILTIN
