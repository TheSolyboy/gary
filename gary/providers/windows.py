"""The context window of models behind OpenRouter, as OpenRouter itself states it.

Gary's built-in table only knows Claude models, and everything else used to count as 128K. A
1M model such as Kimi K3.1 Pro was then compacted at a tenth of its window. OpenRouter's public
model list (no key needed) gives ``context_length`` for every model, so that is asked once and
kept in ``~/.gary/context_windows.json`` for a day. Later lookups read the copy in memory.

A lookup never waits more than one short network call, and only when there is no copy at all;
a stale copy is used while a fresh one is fetched in the background.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from pathlib import Path

OPENROUTER_MODELS = "https://openrouter.ai/api/v1/models"
CACHE_FILE = "context_windows.json"
FRESH_SECONDS = 24 * 3600
RETRY_SECONDS = 3600
TIMEOUT_SECONDS = 5.0

_lock = threading.Lock()
_windows: dict[str, int] | None = None
_fetched_at = 0.0
_failed_at = 0.0
_refreshing = False


def is_openrouter(base_url: str | None) -> bool:
    return bool(base_url) and "openrouter.ai" in str(base_url)


def _fetch() -> dict[str, int]:
    import httpx2

    from gary.net import tls_options

    with httpx2.Client(timeout=TIMEOUT_SECONDS, **tls_options(OPENROUTER_MODELS)) as client:
        response = client.get(OPENROUTER_MODELS)
    response.raise_for_status()
    out: dict[str, int] = {}
    for entry in response.json().get("data") or []:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        length = entry.get("context_length") or (entry.get("top_provider") or {}).get(
            "context_length"
        )
        if isinstance(length, int) and length > 0:
            out[str(entry["id"])] = length
    if not out:
        raise ValueError("no context lengths in OpenRouter's model list")
    return out


def _read(path: Path) -> tuple[dict[str, int], float]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): int(v) for k, v in data["windows"].items()}, float(data["fetched_at"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}, 0.0


def _write(path: Path, windows: dict[str, int], fetched_at: float) -> None:
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(
            json.dumps({"fetched_at": fetched_at, "windows": windows}), encoding="utf-8"
        )
        os.replace(temporary, path)


def _refresh(path: Path) -> None:
    global _windows, _fetched_at, _failed_at, _refreshing
    try:
        windows = _fetch()
    except Exception:
        with _lock:
            _failed_at = time.time()
            _refreshing = False
        return
    now = time.time()
    _write(path, windows, now)
    with _lock:
        _windows, _fetched_at, _refreshing = windows, now, False


def lookup(model: str, home: Path | None) -> int | None:
    """OpenRouter's context length for ``model`` (e.g. ``moonshotai/kimi-k3.1-pro``), or None."""
    global _windows, _fetched_at, _refreshing
    path = (home or Path.home() / ".gary") / CACHE_FILE
    now = time.time()
    with _lock:
        if _windows is None:
            _windows, _fetched_at = _read(path)
        have = bool(_windows)
        due = now - _fetched_at >= FRESH_SECONDS and now - _failed_at >= RETRY_SECONDS
        start = due and not _refreshing
        if start:
            _refreshing = True
    if start:
        if have:
            threading.Thread(target=_refresh, args=(path,), daemon=True).start()
        else:
            _refresh(path)  # nothing known yet: one short call is better than a wrong window
    with _lock:
        windows = _windows or {}
    name = model.removesuffix(":batch").removesuffix(":free").removesuffix(":tee")
    return windows.get(model) or windows.get(name)


def _reset_for_tests() -> None:
    global _windows, _fetched_at, _failed_at, _refreshing
    with _lock:
        _windows, _fetched_at, _failed_at, _refreshing = None, 0.0, 0.0, False
