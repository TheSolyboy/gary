"""How much of the Claude subscription is used: the 5-hour window and the week.

Anthropic answers this for the logged-in account at ``/api/oauth/usage``, the same numbers
Claude Code's ``/usage`` shows. Only asked when a provider runs on the subscription, at most once a
minute, and never in the way of a turn: a failure just means no numbers.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any

from gary.config import Config

URL = "https://api.anthropic.com/api/oauth/usage"
FRESH_SECONDS = 60.0
FAILED_SECONDS = 300.0  # after a failure, wait this long before asking again
TIMEOUT_SECONDS = 8.0

# The windows worth showing, in order, with the label the UI uses.
WINDOWS = (
    ("five_hour", "5h"),
    ("seven_day", "week"),
    ("seven_day_opus", "week opus"),
    ("seven_day_sonnet", "week sonnet"),
)


@dataclass(frozen=True)
class Window:
    key: str
    label: str
    percent: float  # 0 to 100, used
    resets_at: str | None  # ISO time

    @property
    def left(self) -> float:
        return max(0.0, 100.0 - self.percent)


@dataclass(frozen=True)
class PlanUsage:
    windows: tuple[Window, ...]
    fetched_at: float

    def to_json(self) -> dict[str, Any]:
        return {
            "windows": [{**asdict(w), "left": w.left} for w in self.windows],
            "fetched_at": self.fetched_at,
        }


def uses_subscription(config: Config) -> bool:
    return any(
        p.type == "anthropic" and p.options.get("subscription") for p in config.providers.values()
    )


def parse(data: dict[str, Any], now: float | None = None) -> PlanUsage:
    windows = []
    for key, label in WINDOWS:
        window = data.get(key)
        if not isinstance(window, dict) or window.get("utilization") is None:
            continue
        windows.append(
            Window(key, label, float(window["utilization"]), window.get("resets_at") or None)
        )
    return PlanUsage(tuple(windows), time.time() if now is None else now)


_lock = threading.Lock()
_cached: PlanUsage | None = None
_cached_at = 0.0
_failed_at = 0.0


def _request() -> dict[str, Any]:
    from gary.subscription import identity_headers, resolve_token

    token, _source = resolve_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
        **identity_headers(),
    }
    request = urllib.request.Request(URL, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.load(response)


def fetch(*, fresh: float = FRESH_SECONDS) -> PlanUsage | None:
    """The newest numbers, from a cache younger than ``fresh`` seconds when there is one.

    Blocking (a short HTTPS call); call it from a thread. None when it cannot be had.
    """
    global _cached, _cached_at, _failed_at
    now = time.time()
    with _lock:
        if _cached is not None and now - _cached_at < fresh:
            return _cached
        if now - _failed_at < FAILED_SECONDS:
            return _cached
    try:
        usage = parse(_request(), now)
    except Exception:  # noqa: BLE001  numbers are a help, never a reason to fail
        with _lock:
            _failed_at = now
            return _cached
    with _lock:
        _cached, _cached_at = usage, now
    return usage


def reset_cache() -> None:
    """For tests."""
    global _cached, _cached_at, _failed_at
    with _lock:
        _cached, _cached_at, _failed_at = None, 0.0, 0.0
