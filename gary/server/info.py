"""The two small files that let clients on the same machine find a running ``gary serve``.

``serve.token`` holds the bearer token. It is created on first start and readable only by the
owner. ``serve.json`` says where the daemon listens and exists only while it runs. This module
imports nothing heavy, because every ``gary`` start reads it.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

from gary import __version__

TOKEN_FILE = "serve.token"
INFO_FILE = "serve.json"


def load_or_create_token(home: Path) -> str:
    path = home / TOKEN_FILE
    if path.is_file():
        token = path.read_text(encoding="ascii").strip()
        if token:
            return token
    home.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    # Created with owner-only permissions from the start, not tightened afterwards.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as handle:
        handle.write(token + "\n")
    return token


def read_token(home: Path) -> str | None:
    try:
        return (home / TOKEN_FILE).read_text(encoding="ascii").strip() or None
    except OSError:
        return None


def read_info(home: Path) -> dict[str, Any] | None:
    """Where a daemon says it is listening, or None when the file is missing or unreadable."""
    try:
        info = json.loads((home / INFO_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return info if isinstance(info, dict) and info.get("port") else None


def write_info(home: Path, host: str, port: int) -> None:
    info = {
        "host": host,
        "port": port,
        "pid": os.getpid(),
        "started_at": time.time(),
        "version": __version__,
    }
    (home / INFO_FILE).write_text(json.dumps(info), encoding="utf-8")


def remove_info(home: Path) -> None:
    with contextlib.suppress(OSError):
        (home / INFO_FILE).unlink()
