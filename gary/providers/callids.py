"""Tool call ids that another provider takes.

A chat can change model, and its history then goes to a provider that did not write it. Each has
its own rules for the id of a tool call: Kimi writes ``terminal:0`` and starts over from 0 now
and then, so one id can stand for several calls; Claude refuses the colon and a repeated id. The
history is stored as it was written, and what goes out is changed here, on the way.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

_REFUSED = re.compile(r"[^a-zA-Z0-9_-]")


def _fresh(raw: str, used: set[str], limit: int) -> str:
    """``raw`` itself when it may be sent, else the nearest id that may and is not used."""
    name = _REFUSED.sub("_", raw) or "call"
    if len(name) > limit:
        name = name[: limit - 9] + "_" + hashlib.sha256(raw.encode()).hexdigest()[:8]
    fresh, number = name, 2
    while fresh in used:
        tail = f"_{number}"
        fresh, number = name[: limit - len(tail)] + tail, number + 1
    return fresh


def with_call_ids(messages: list[dict[str, Any]], limit: int = 64) -> list[dict[str, Any]]:
    """The history with every tool call under an id of its own, of letters, digits, ``_`` and
    ``-``, at most ``limit`` long, and each result under its call's id. An id that may be sent is
    left alone, and the same history always gives the same ids (the provider's cache needs it).
    ``messages`` itself is not changed."""
    used: set[str] = set()
    # the calls of the last answer that wait for their result, by the stored id
    sent: dict[str, list[str]] = {}
    last: dict[str, str] = {}
    out: list[dict[str, Any]] = []
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            out.append(message)
            continue
        if message.get("role") == "assistant":
            sent = {}  # results come right after their calls: an older one never got its own
        blocks: list[Any] = []
        for block in content:
            kind = block.get("type") if isinstance(block, dict) else None
            if kind == "tool_use":
                raw = str(block.get("id") or "")
                fresh = _fresh(raw, used, limit)
                used.add(fresh)
                sent.setdefault(raw, []).append(fresh)
                last[raw] = fresh
                if fresh != raw:
                    block = {**block, "id": fresh}
            elif kind == "tool_result":
                raw = str(block.get("tool_use_id") or "")
                waiting = sent.get(raw)
                fresh = waiting.pop(0) if waiting else last.get(raw, _fresh(raw, set(), limit))
                if fresh != raw:
                    block = {**block, "tool_use_id": fresh}
            blocks.append(block)
        same = all(new is old for new, old in zip(blocks, content, strict=True))
        out.append(message if same else {**message, "content": blocks})
    return out
