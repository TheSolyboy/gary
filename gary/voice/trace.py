"""Voice mode's traces: what the apps' voice loop did, kept on the daemon so that "it does not work
on my phone" can be answered from the server.

The apps send their trace in small batches (`POST /v1/voice/trace`): every phase change with its
reason, what was asked of the daemon and how long it took, the microphone's level when the loop
decided someone spoke or stopped, clip timings and errors. Never audio and never words: an
event is a flat object of short values, and the keys that could carry words are dropped here
too. One file per voice-mode session under ``cache/voice-traces/`` in the Gary home (JSON lines,
a header first), at most ``MAX_FILE_BYTES`` each, and only the newest ``MAX_SESSIONS`` files are
kept. ``[voice] trace = false`` keeps nothing.
"""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gary import __version__

FOLDER = "cache/voice-traces"
MAX_SESSIONS = 20  # files kept, the newest
MAX_FILE_BYTES = 256 * 1024  # a session's file stops growing here
MAX_EVENTS = 200  # in one request
MAX_KEYS = 16  # in one event
MAX_VALUE = 200  # characters of a text value
ID = re.compile(r"[A-Za-z0-9_-]{6,64}")
KEY = re.compile(r"[a-z][a-z0-9_]{0,31}")
CLIENT = re.compile(r"[a-z0-9_.-]{1,40}")
# Keys that could carry what was said: never kept, whatever an app sends
WORDS = frozenset(
    {"text", "heard", "saying", "said", "words", "transcript", "answer", "question", "prompt"}
)


class TraceError(ValueError):
    """A request the trace cannot take (said in plain words)."""


class Traces:
    def __init__(self, home: Path) -> None:
        self.folder = home / FOLDER

    def add(self, body: Any) -> dict[str, Any]:
        """Keep one batch: ``{id, client, events: [{t, kind, ...}]}``. Answers how many events
        were kept and how many were left out (too big, or the file is full)."""
        if not isinstance(body, dict):
            raise TraceError("send {id, client, events}")
        trace_id, client, events = body.get("id"), body.get("client"), body.get("events")
        if not isinstance(trace_id, str) or not ID.fullmatch(trace_id):
            raise TraceError("id is 6 to 64 letters, digits, - or _")
        if not isinstance(client, str) or not CLIENT.fullmatch(client):
            raise TraceError("client is a short name such as web, desktop or ios")
        if not isinstance(events, list) or len(events) > MAX_EVENTS:
            raise TraceError(f"events is a list of at most {MAX_EVENTS}")
        lines = [line for line in map(_line, events) if line is not None]
        dropped = len(events) - len(lines)
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{trace_id}.jsonl"
        new = not path.exists()
        size = 0 if new else path.stat().st_size
        out: list[str] = []
        if new:
            header = {
                "kind": "trace",
                "id": trace_id,
                "client": client,
                "started": datetime.now(UTC).isoformat(timespec="seconds"),
                "gary": __version__,
            }
            out.append(json.dumps(header))
        kept = 0
        for line in lines:
            if size + sum(len(o) + 1 for o in out) + len(line) + 1 > MAX_FILE_BYTES:
                break
            out.append(line)
            kept += 1
        dropped += len(lines) - kept
        if out:
            with path.open("a", encoding="utf-8") as fh:
                fh.write("\n".join(out) + "\n")
        if new:
            self._prune()
        return {"kept": kept, "dropped": dropped}

    def _prune(self) -> None:
        files = sorted(self.folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[MAX_SESSIONS:]:
            old.unlink(missing_ok=True)

    def list(self) -> list[dict[str, Any]]:
        """The kept traces, newest first: {id, bytes, modified (Unix seconds)}."""
        if not self.folder.is_dir():
            return []
        files = sorted(self.folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
        return [
            {"id": p.stem, "bytes": p.stat().st_size, "modified": int(p.stat().st_mtime)}
            for p in files
        ]


def _line(event: Any) -> str | None:
    """One event as kept, or None when it is not one: a flat object with a time ``t`` (ms since
    voice mode opened) and a ``kind``, short values only, nothing that could hold words."""
    if not isinstance(event, dict) or len(event) > MAX_KEYS:
        return None
    t, kind = event.get("t"), event.get("kind")
    if not _number(t) or not isinstance(kind, str) or not KEY.fullmatch(kind):
        return None
    kept: dict[str, Any] = {}
    for key, value in event.items():
        if not isinstance(key, str) or not KEY.fullmatch(key) or key in WORDS:
            continue
        if isinstance(value, str):
            kept[key] = value[:MAX_VALUE]
        elif value is None or isinstance(value, bool) or _number(value):
            kept[key] = value
    kept.setdefault("at", round(time.time(), 3))
    return json.dumps(kept, ensure_ascii=False)


def _number(value: Any) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and value == value
        and abs(value) < 1e12
    )
