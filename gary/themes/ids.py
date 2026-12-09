"""Theme ids: what names a theme, and nothing a path or a url could be made of.

    gary                    Gary's own theme, built in
    owner/repo              a marketplace theme: `gary-theme.json` at the root of a GitHub repo
    owner/repo/folder       the same, in a folder of the repo (up to 4 segments deep)
    file/<name>             a file the user put in `$GARY_HOME/themes/<name>.json` by hand

Market ids are lower case. The rules are the website's. Every part is checked with a full match
against a short list of characters, so an id cannot hold `..`, a slash where none belongs, an
encoded form (the daemon decodes the path before it gets here, so `%2e%2e` arrives as `..`), a
newline or anything else a file name or a url would treat in a special way.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

BUILTIN = "gary"
FILE_PREFIX = "file/"
MAX_FOLDER_DEPTH = 4

_OWNER = re.compile(r"[A-Za-z0-9-]{1,39}")
_REPO = re.compile(r"[A-Za-z0-9._-]{1,100}")
_SEGMENT = re.compile(r"[A-Za-z0-9._-]{1,60}")
_FILE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,59}")  # no leading dot: nothing hidden
SHA = re.compile(r"[0-9a-f]{40}")


class ThemeIdError(ValueError):
    """Not a theme id. The message is for the person."""


@dataclass(frozen=True)
class ThemeId:
    kind: str  # builtin, market or file
    id: str  # normalised: market ids in lower case
    owner: str = ""
    repo: str = ""
    folder: str = ""  # "" for the root of the repo; lower case, like the id
    name: str = ""  # the file's name without .json

    @property
    def full_repo(self) -> str:
        return f"{self.owner}/{self.repo}"


def parse_id(text: object) -> ThemeId:
    """The id `text` stands for, or ThemeIdError. Case does not matter for a market id."""
    if not isinstance(text, str) or not text or len(text) > 400:
        raise ThemeIdError("not a theme id")
    if text == BUILTIN:
        return ThemeId("builtin", BUILTIN)
    parts = text.split("/")
    if parts[0] == "file" and len(parts) == 2:
        if not _FILE.fullmatch(parts[1]):
            raise ThemeIdError("not a theme id")
        return ThemeId("file", f"{FILE_PREFIX}{parts[1]}", name=parts[1])
    if not 2 <= len(parts) <= 2 + MAX_FOLDER_DEPTH:
        raise ThemeIdError("not a theme id")
    owner, repo, *folder = parts
    if not _OWNER.fullmatch(owner) or not _REPO.fullmatch(repo) or repo in (".", ".."):
        raise ThemeIdError("not a theme id")
    for segment in folder:
        if not _SEGMENT.fullmatch(segment) or segment in (".", ".."):
            raise ThemeIdError("not a theme id")
    # The id is lower case, folder included: a path on GitHub's raw host is case sensitive, so
    # the website only lists themes whose folder is lower case and the id alone says where the
    # file is.
    path = "/".join(folder).lower()
    key = "/".join([owner, repo, *([path] if path else [])]).lower()
    return ThemeId("market", key, owner.lower(), repo.lower(), path)
