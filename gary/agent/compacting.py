"""Which sessions are being compacted right now.

A compaction can take a while (a helper model writes the summary), and it starts in three ways:
the owner presses Compact, a turn finds its session over the threshold before its next request,
or the agent passes the threshold in the middle of a turn. The apps show a spinner for it, and
only in the chat that is being compacted, so the daemon is what says which sessions those are
(``compacting`` on a session, ``compacting`` in ``GET /v1/status``, and the ``compaction_started``
and ``compaction_ended`` events on a session's ``/watch``).

``TrackedCompressor`` is the one place that knows: whatever asks for a compaction goes through
it, and a second request for a session that is already being compacted waits for the first and
gets its result instead of starting another. It adds nothing to the compaction itself, which
stays in ``gary.agent.compression``.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any

from gary.agent.compression import CompactionResult, Compressor


class CompactionTracker:
    """The compactions that are running, by session id. Shared by every agent of one daemon."""

    def __init__(self) -> None:
        self.running: dict[str, asyncio.Task[CompactionResult | None]] = {}
        # told when one starts or ends: (session id, started, result). The daemon sends them to
        # the clients that watch the session. A listener must never break a compaction.
        self.listener: Callable[[str, bool, CompactionResult | None], None] | None = None

    def active(self, session_id: str) -> bool:
        return session_id in self.running

    def sessions(self) -> list[str]:
        return sorted(self.running)

    def _tell(self, session_id: str, started: bool, result: CompactionResult | None) -> None:
        if self.listener is None:
            return
        with contextlib.suppress(Exception):  # a listener must never break a compaction
            self.listener(session_id, started, result)

    def begin(self, session_id: str, task: asyncio.Task[CompactionResult | None]) -> None:
        self.running[session_id] = task
        self._tell(session_id, True, None)

        def ended(done: asyncio.Task[CompactionResult | None]) -> None:
            # Whoever asked may have been cancelled meanwhile (a turn that was interrupted); the
            # compaction itself goes on, and the state says so until it is really over.
            if self.running.get(session_id) is done:
                del self.running[session_id]
            failed = done.cancelled() or done.exception() is not None
            self._tell(session_id, False, None if failed else done.result())

        task.add_done_callback(ended)


class TrackedCompressor(Compressor):
    """A ``Compressor`` that says when it is compacting a session, and never compacts one
    session twice at the same time."""

    tracker: CompactionTracker

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.tracker = CompactionTracker()

    async def compact(self, session: Any, *args: Any, **kwargs: Any) -> CompactionResult | None:
        running = self.tracker.running.get(session.id)
        if running is None:
            running = asyncio.ensure_future(super().compact(session, *args, **kwargs))
            self.tracker.begin(session.id, running)
        # shielded: a caller that is cancelled does not cancel the compaction for the others
        return await asyncio.shield(running)
