"""Session titles by a small model (``[titles] model``).

A new chat is named after the first line of its first message at once (``title_from_text``).
With a titles model set, that model writes a short title in the background as well, and it
replaces the first-line title, unless the owner renamed the chat meanwhile. It never holds up
the turn: it runs as its own task, gives up after ``TIMEOUT`` seconds, and any failure leaves
the first-line title as it is.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Callable
from typing import Any

from gary.providers import base as wire
from gary.store import TITLE_MAX

log = logging.getLogger(__name__)

TIMEOUT = 20.0  # seconds before the title model is given up on
MAX_TOKENS = 64
MESSAGE_CHARS = 2000  # of the first message, what the title model reads

# the naming tasks still running: held here, so none is collected halfway (an agent that is
# rebuilt by a config change must not take its tasks with it)
running: set[asyncio.Task[Any]] = set()

SYSTEM = (
    "You name chat sessions. Write a title of 2 to 6 words for the conversation that starts "
    "with the user's message below, in the same language as that message. Answer with the "
    "title only: no quotes, no trailing period, no explanation."
)

QUOTES = "\"'`\u201c\u201d\u2018\u2019\u00ab\u00bb*_#"


def clean(text: str) -> str:
    """The model's answer as a title: its first line, without quotes, a label, markdown or a
    trailing period, cut at ``TITLE_MAX``. Empty when nothing usable is left."""
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    line = re.sub(r"^(title|titel|tittel)\s*:\s*", "", line, flags=re.IGNORECASE)
    line = " ".join(line.strip(QUOTES + " ").split())
    line = line.rstrip(" .").strip(QUOTES + " ")
    if len(line) > TITLE_MAX:
        line = (line[:TITLE_MAX].rsplit(" ", 1)[0] or line[:TITLE_MAX]).rstrip(" ,.;:")
    return line


def spawn(work: Any) -> asyncio.Task[Any]:
    """Run ``work`` (a ``name_session`` call) beside the turn."""
    task = asyncio.get_running_loop().create_task(work)
    running.add(task)
    task.add_done_callback(running.discard)
    return task


def wanted(spec: str, session: Any, speaker: str | None) -> bool:
    """Whether this session's first turn gets a model-written title: a model is set, and it is
    a top-level chat a human started (no job, subagent, review or dream)."""
    if not spec or session is None:
        return False
    if getattr(session, "kind", None) is not None or getattr(session, "parent_id", None):
        return False
    return speaker is not None and not speaker.startswith("job:")


async def ask(providers: Any, spec: str, message: str) -> tuple[str, Any]:
    """The title model's raw answer to ``message``, and its token usage (or None)."""
    provider, model = providers.resolve(spec)
    parts: list[str] = []
    usage = None
    async for item in provider.stream(
        model=model,
        system=SYSTEM,
        messages=[{"role": "user", "content": [{"type": "text", "text": message}]}],
        tools=[],
        max_tokens=MAX_TOKENS,
    ):
        if isinstance(item, wire.TextDelta):
            parts.append(item.text)
        elif isinstance(item, wire.Completed):
            usage = item.usage
            if not parts:
                parts = [b.get("text", "") for b in item.content if b.get("type") == "text"]
    return "".join(parts), usage


async def name_session(
    *,
    store: Any,
    providers: Any,
    spec: str,
    session_id: str,
    message: str,
    auto_title: str,
    on_title: Callable[[str, str], None] | None = None,
) -> str | None:
    """Ask ``spec`` for a title and set it, if the session still has ``auto_title`` (the
    first-line title). Returns the new title, or None when nothing changed. Never raises."""
    started = time.monotonic()
    try:
        text, usage = await asyncio.wait_for(
            ask(providers, spec, message[:MESSAGE_CHARS]), timeout=TIMEOUT
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # a timeout, a provider or config error: the first line stays
        log.info("session title for %s failed: %s", session_id, type(exc).__name__)
        return None
    if usage is not None:
        with contextlib.suppress(Exception):  # usage is a nicety, the title is not
            # not under the session: its context meter reads the last row of its own usage
            store.record_usage(
                session_id=None,
                model=spec,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_tokens,
                cache_write_tokens=usage.cache_write_tokens,
                first_token_ms=None,
                total_ms=int((time.monotonic() - started) * 1000),
            )
    title = clean(text)
    if not title or title == auto_title:
        return None
    try:
        session = store.get_session(session_id)
        if session is None or session.title != auto_title:
            return None  # deleted, or renamed by the owner meanwhile
        store.set_title(session_id, title)
    except Exception as exc:
        log.info("session title for %s not saved: %s", session_id, type(exc).__name__)
        return None
    if on_title is not None:
        with contextlib.suppress(Exception):  # a listener must never matter here
            on_title(session_id, title)
    return title
