"""Delegation in the background: a ``delegate`` call in a chat returns at once and its children
run on here, after the turn that made them has ended (docs/design/agentic.md).

One ``Delegations`` per daemon. Each call is a ``Run``: the chat it belongs to, its children and
the task that runs them. While it runs, what the children send (progress, an approval they wait
for, the end of each) goes to ``on_event`` with the chat's id: the daemon puts it into the chat's
running turn, or holds an approval on screen, or tells the clients that watch the chat. When the
last child of a call is done, ``on_done`` gets the report the model reads in the chat's next
turn (one turn per call). A child can be stopped on its own, or all of a chat's children at once;
a stopped child still counts as done, and the report says it was stopped.

A call's row in ``delegate_runs`` stays open until its report is handed over, so a restart that
cut it off is told in that chat on the next start (``interrupted``).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from gary.agent.delegate import DONE, FAILED, STOPPED, TIMEOUT, _Child, report, run_children
from gary.agent.events import ApprovalNeeded, Event, SubagentFinished
from gary.processes import NOTE_PREFIX
from gary.strings import t

log = logging.getLogger(__name__)


@dataclass
class Run:
    """One delegate call whose children run in the background."""

    session_id: str  # the chat
    call_id: str
    children: list[_Child]
    task: asyncio.Task[None] | None = field(default=None, repr=False)
    # approvals its children wait for, by id: answered through the chat
    approvals: dict[str, ApprovalNeeded] = field(default_factory=dict, repr=False)

    def info(self) -> list[dict[str, Any]]:
        return [{"child_id": c.session_id, "name": c.name, "state": c.state} for c in self.children]


class Delegations:
    def __init__(self, store: Any) -> None:
        self.store = store
        self.runs: dict[str, Run] = {}  # by delegate call id
        # (chat id, event): a child's progress, approval or end, for the chat's clients
        self.on_event: Callable[[str, Event], None] | None = None
        # (run, report): the last child of a call is done
        self.on_done: Callable[[Run, str], None] | None = None
        self.closing = False
        self._changed: asyncio.Event | None = None

    @property
    def changed(self) -> asyncio.Event:
        """Set whenever a child asks for an approval or one is answered."""
        if self._changed is None:
            self._changed = asyncio.Event()
        return self._changed

    # starting --------------------------------------------------------------------------------

    def start(self, session_id: str, ctx: Any, children: list[_Child], settings: Any) -> Run:
        """Run ``children`` of the delegate call ``ctx.call_id`` in chat ``session_id``, after
        the call has returned. ``ctx`` is the call's context; its events go to ``on_event``."""
        run = Run(session_id, ctx.call_id, children)
        self.store.open_delegation(run.call_id, session_id)
        own = replace(
            ctx,
            emit=lambda event: self._event(run, event),
            # the turn's own flags (tainted, voice) as they were when it delegated
            state=dict(ctx.state),
        )
        self.runs[run.call_id] = run
        run.task = asyncio.get_running_loop().create_task(self._run(run, own, settings))
        return run

    def _event(self, run: Run, event: Event) -> None:
        if isinstance(event, SubagentFinished):
            # an approval a child still waited for when it ended (stopped, out of time) is moot
            for approval in list(run.approvals.values()):
                if approval.child_id == event.child_id:
                    approval.resolve(False)
        if isinstance(event, ApprovalNeeded):
            run.approvals[event.id] = event

            def answered(_: object, key: str = event.id) -> None:
                run.approvals.pop(key, None)
                self.changed.set()

            event.on_answer(answered)
            self.changed.set()
        if self.on_event is not None:
            with contextlib.suppress(Exception):  # a listener must never break a child
                self.on_event(run.session_id, event)

    async def _run(self, run: Run, ctx: Any, settings: Any) -> None:
        try:
            await run_children(run.children, ctx, settings)
        except asyncio.CancelledError:
            if self.closing:
                return  # Gary stops: the open row tells the next start
        except Exception:  # never lose the report because of one broken part
            log.exception("delegate call %s failed", run.call_id)
        if self.closing:
            return
        self.runs.pop(run.call_id, None)
        self.changed.set()  # its approvals are gone with it
        self.store.close_delegation(run.call_id)
        if self.on_done is not None:
            self.on_done(run, result_text(run.children, self.store))

    # what is running ---------------------------------------------------------------------------

    def of_session(self, session_id: str) -> list[Run]:
        return [run for run in self.runs.values() if run.session_id == session_id]

    def child(self, child_id: str) -> _Child | None:
        for run in self.runs.values():
            for child in run.children:
                if child.session_id == child_id:
                    return child
        return None

    def child_state(self, child_id: str) -> str | None:
        """``queued`` or ``running`` for a child of a call that runs now; None otherwise."""
        child = self.child(child_id)
        return child.state if child is not None and child.state in ("queued", "running") else None

    def approval(self, session_id: str, approval_id: str) -> ApprovalNeeded | None:
        for run in self.of_session(session_id):
            found = run.approvals.get(approval_id)
            if found is not None:
                return found
        return None

    def pending_approvals(self, session_id: str) -> list[ApprovalNeeded]:
        return [
            approval
            for run in self.of_session(session_id)
            for approval in run.approvals.values()
            if approval.pending
        ]

    # stopping --------------------------------------------------------------------------------

    def stop_child(self, child_id: str) -> bool:
        """Stop one child (its card's Stop). Its call goes on with the others."""
        child = self.child(child_id)
        if child is None or child.state not in ("queued", "running") or child.task is None:
            return False
        child.task.cancel()
        return True

    def stop_session(self, session_id: str) -> int:
        """Stop every child the chat has running (the chat's Stop while no turn runs). Each
        call still gives its report, which says they were stopped."""
        stopped = 0
        for run in self.of_session(session_id):
            for child in run.children:
                if self.stop_child(child.session_id):
                    stopped += 1
        return stopped

    async def aclose(self) -> None:
        """Gary stops: the children stop with it, and their calls stay open in the database."""
        self.closing = True
        tasks = [run.task for run in self.runs.values() if run.task is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 20)

    # after a restart ---------------------------------------------------------------------------

    def interrupted(self) -> list[tuple[str, str, list[dict[str, Any]], str]]:
        """The calls a restart cut off: (chat, call, children, the report for the chat's next
        turn). Each is closed, so it is told once."""
        found = []
        for call_id, session_id in self.store.open_delegations():
            sessions = self.store.children_of_call(session_id, call_id)
            children = [
                {"child_id": s.id, "name": _name(s.title), "state": STOPPED} for s in sessions
            ]
            found.append((session_id, call_id, children, interrupted_text(sessions, self.store)))
            self.store.close_delegation(call_id)
        return found


def _name(title: str) -> str:
    return title.removeprefix("Subagent: ").strip() or "subagent"


def result_text(children: list[_Child], store: Any) -> str:
    """The message of a delegate turn: a note (drawn as one in the apps), each child's report,
    and what the model should do with them."""
    names = ", ".join(f"{c.name} ({_word(c.state)})" for c in children)
    return (
        NOTE_PREFIX
        + t("delegate.done", names=names)
        + "\n\n"
        + report(children, store)
        + "\n\n"
        + t("delegate.report_ask")
    )


def interrupted_text(sessions: list[Any], store: Any) -> str:
    from gary.agent.delegate import _last_answer

    names = ", ".join(_name(s.title) for s in sessions) or "?"
    parts = []
    for session in sessions:
        answer = _last_answer(store.messages(session.id))
        parts.append(
            f"## {_name(session.title)}: {t('delegate.cut_off')}\n" + (answer or "[no report]")
        )
    return (
        NOTE_PREFIX
        + t("delegate.interrupted", names=names)
        + "\n\n"
        + "\n\n".join(parts)
        + "\n\n"
        + t("delegate.report_ask")
    )


def _word(state: str) -> str:
    return {DONE: "done", FAILED: "failed", TIMEOUT: "ran out of time", STOPPED: "stopped"}.get(
        state, state
    )
