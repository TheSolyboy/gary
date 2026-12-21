"""The ``delegate`` tool: hand self-contained tasks to subagents that run at the same time.

Each child is an agent of its own (``Agent.for_child``) in a session of its own that points at
the parent. It has the parent's tools except delegate and clarify, the parent's approvals (asked
through the parent's chat, marked with the child), its working directory, a step budget and a
clock. The parent gets each child's final answer and nothing else.

In a chat someone is in (the daemon, an interactive turn) the call returns at once and the
children run on in the background (gary/agent/delegations.py): their reports come back as a turn
of their own when the last one is done. Where nobody is talking (jobs, the standalone terminal,
``-p``) the call waits for them as before. See ``docs/design/agentic.md``.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass, field, replace
from typing import Any

from gary.agent.events import (
    ApprovalNeeded,
    StepUsage,
    SubagentFinished,
    SubagentStarted,
    SubagentUpdate,
    TextDelta,
    ToolStarted,
    TurnError,
)
from gary.config import ConfigError
from gary.strings import t
from gary.tools.base import Tool, ToolContext, ToolResult

DELEGATE_TOOL = "delegate"
MAX_TASKS = 6
RESULT_CHARS = 8000
DOING_CHARS = 90
WATCH_SECONDS = 0.5

CHILD_SECTION = """\
## You are a subagent
Another agent gave you one task. You cannot delegate, and nobody can answer questions while \
you work, so decide for yourself and say what you assumed. Do the task, check the result, and \
end with a short report for that agent: what you did, what you found, and which files you \
changed. Only that report reaches it. Stop background processes you started before you \
finish."""

DONE, FAILED, TIMEOUT, STOPPED = "done", "failed", "timeout", "stopped"


@dataclass
class _Child:
    index: int
    name: str
    goal: str
    context: str
    model: str
    session_id: str = ""
    state: str = "queued"
    error: str = ""
    seconds: float = 0.0
    steps: int = 0
    doing: str = ""  # the last tool it ran
    left_running: list[str] = field(default_factory=list)
    # the task that runs it (also while it waits for its turn): cancelling it stops this child
    task: asyncio.Task[None] | None = field(default=None, repr=False, compare=False)


def _tasks(raw: Any) -> list[dict[str, Any]] | str:
    if not isinstance(raw, list) or not raw:
        return "tasks must be a list with at least one {goal} object"
    if len(raw) > MAX_TASKS:
        return f"give at most {MAX_TASKS} tasks in one call"
    out = []
    for index, task in enumerate(raw, start=1):
        if not isinstance(task, dict) or not str(task.get("goal") or "").strip():
            return f"task {index} needs a goal"
        out.append(task)
    return out


def _brief(child: _Child) -> str:
    parts = [child.goal.strip()]
    if child.context.strip():
        parts.append("Context from the agent that sent you:\n" + child.context.strip())
    return "\n\n".join(parts)


def _last_answer(messages: list[dict[str, Any]], skip: str = "") -> str:
    """The child's last text, past ``skip`` (the stop notice the loop stores at the step limit,
    or after the answer of a turn that made no progress)."""
    for message in reversed(messages):
        if message["role"] != "assistant":
            continue
        text = "\n".join(
            b.get("text", "") for b in message["content"] if b.get("type") == "text"
        ).strip()
        if skip and text.endswith(skip):
            text = text[: -len(skip)].strip()
        if text:
            return text
    return ""


def _doing(event: ToolStarted) -> str:
    summary = " ".join(event.summary.split())
    text = f"{event.name} {summary}".strip()
    return text if len(text) <= DOING_CHARS else text[: DOING_CHARS - 3] + "..."


async def run_delegate(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    parent_agent = ctx.agent
    store = ctx.store
    if parent_agent is None or store is None:
        return ToolResult("Subagents are not available here.", True)
    tasks = _tasks(args.get("tasks"))
    if isinstance(tasks, str):
        return ToolResult(tasks, True)
    parent = store.get_session(ctx.session_id)
    if parent is None:
        return ToolResult("The session is gone.", True)
    settings = parent_agent.config.delegate

    children: list[_Child] = []
    for index, task in enumerate(tasks, start=1):
        # A spoken turn hands over to the chat's own model (and, through create_child, its
        # effort), whatever the voice model asks for: the point is a smarter one.
        asked = None if ctx.state.get("voice") else task.get("model")
        model = str(asked or parent.model)
        try:
            parent_agent.providers.resolve(model)
        except ConfigError as exc:
            return ToolResult(f"Task {index}: the model {model} cannot be used: {exc}", True)
        name = " ".join(str(task.get("name") or "").split())[:40] or f"task {index}"
        children.append(
            _Child(index, name, str(task["goal"]), str(task.get("context") or ""), model)
        )

    for child in children:
        session = store.create_child(
            parent=parent,
            call_id=ctx.call_id,
            model=child.model,
            cwd=str(ctx.cwd),
            title=f"Subagent: {child.name}"[:60],
        )
        child.session_id = session.id
        ctx.send(SubagentStarted(ctx.call_id, session.id, child.name, child.goal, child.model))

    delegations = getattr(parent_agent, "delegations", None)
    if delegations is not None and ctx.interactive and parent.parent_id is None:
        # someone is in this chat: the children run on, and this turn ends now
        delegations.start(parent.id, ctx, children, settings)
        return ToolResult(_started(children))
    await run_children(children, ctx, settings)
    return ToolResult(_report(children, store), all(c.state != DONE for c in children))


def _started(children: list[_Child]) -> str:
    names = ", ".join(child.name for child in children)
    return t("delegate.started", count=len(children), names=names)


async def run_children(children: list[_Child], ctx: ToolContext, settings: Any) -> None:
    """Run the children, at most ``max_children`` at once. A child whose own task is cancelled
    (Stop on its card) ends ``stopped`` and the others go on; cancelling this call stops them
    all and is raised again."""
    gate = asyncio.Semaphore(settings.max_children)

    async def one(child: _Child) -> None:
        async with gate:
            await _run_child(child, ctx, settings.timeout)

    runs = []
    for child in children:
        child.task = asyncio.create_task(one(child))
        runs.append(child.task)
    try:
        await asyncio.gather(*runs, return_exceptions=True)
    except BaseException:
        for run in runs:
            run.cancel()
        with contextlib.suppress(BaseException):
            await asyncio.wait_for(asyncio.gather(*runs, return_exceptions=True), 15)
        _settle(children, ctx)
        raise
    _settle(children, ctx)


def _settle(children: list[_Child], ctx: ToolContext) -> None:
    """A child stopped before it started (still queued) has not said so itself."""
    for child in children:
        if child.state in ("queued", "running"):
            child.state = STOPPED
            ctx.store.set_run_state(child.session_id, STOPPED)
            ctx.send(SubagentFinished(child.session_id, STOPPED, child.seconds, child.steps))


def report(children: list[_Child], store: Any) -> str:
    """Each child's state, time and final answer: what the parent model gets."""
    return _report(children, store)


def _report(children: list[_Child], store: Any) -> str:
    parts = []
    for child in children:
        answer = _last_answer(store.messages(child.session_id), skip=child.error)
        if len(answer) > RESULT_CHARS:
            answer = answer[:RESULT_CHARS] + "\n[... the rest of the report was left out ...]"
        how = {
            DONE: "done",
            FAILED: "failed",
            TIMEOUT: "ran out of time",
            STOPPED: "was stopped",
        }.get(child.state, child.state)
        head = f"## {child.name}: {how} in {child.seconds:.0f} s, {child.steps} requests"
        lines = [head]
        if child.error:
            lines.append(f"Error: {child.error}")
        if child.left_running:
            lines.append(
                "It left background processes running; they were stopped: "
                + ", ".join(child.left_running)
            )
        if child.state != DONE and child.doing:
            lines.append(t("delegate.was_doing", doing=child.doing))
        lines.append(answer or "[no report]")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


async def _run_child(child: _Child, ctx: ToolContext, budget: float) -> None:
    parent_agent = ctx.agent
    store = ctx.store
    config = parent_agent.config
    agent = parent_agent.for_child(replace(config, model=child.model))
    sink = parent_agent.on_child(child.session_id) if parent_agent.on_child else None
    child.state = "running"
    started = time.monotonic()
    paused = 0.0  # seconds spent waiting for the user's approval: not counted
    waiting: dict[str, float] = {}  # approvals waiting now, and since when
    doing = ""

    def tell(text: str) -> None:
        nonlocal doing
        if text != doing:
            doing = text
            ctx.send(SubagentUpdate(child.session_id, text))

    def answered(call_id: str) -> None:
        nonlocal paused
        since = waiting.pop(call_id, None)
        if since is not None:
            paused += time.monotonic() - since

    async def consume() -> None:
        # the brief is the parent model's words, never the owner's; after outside content the
        # child's side effects are checked like the parent's
        async for event in agent.run_turn(
            child.session_id,
            _brief(child),
            cwd=ctx.cwd,
            tainted=bool(ctx.state.get("tainted")),
        ):
            if sink is not None:
                sink(event)
            if isinstance(event, ApprovalNeeded):
                event.child, event.child_id = child.name, child.session_id
                waiting[event.id] = time.monotonic()
                event.on_answer(lambda _, call_id=event.id: answered(call_id))
                tell("waiting for approval")
                ctx.send(event)
            elif isinstance(event, ToolStarted):
                child.doing = _doing(event)
                tell(child.doing)
            elif isinstance(event, TextDelta):
                tell("writing")
            elif isinstance(event, StepUsage):
                child.steps += 1
            elif isinstance(event, TurnError):
                child.error = event.message

    def active() -> float:
        now = time.monotonic()
        held = sum(now - since for since in waiting.values())
        return now - started - paused - held

    task = asyncio.create_task(consume())
    timed_out = False
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=WATCH_SECONDS)
            if not task.done() and active() > budget:
                timed_out = True
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
        if not timed_out:
            task.result()
        child.state = TIMEOUT if timed_out else (FAILED if child.error else DONE)
        if timed_out:
            child.error = f"stopped after {budget:.0f} s of work"
    except asyncio.CancelledError:
        task.cancel()
        with contextlib.suppress(BaseException):
            await task
        child.state = STOPPED
        raise
    except Exception as exc:  # a child that breaks must not take its parent down
        child.state, child.error = FAILED, f"{type(exc).__name__}: {exc}"
    finally:
        child.seconds = time.monotonic() - started
        for request_id in list(waiting):
            answered(request_id)
        if ctx.processes is not None:
            with contextlib.suppress(Exception):
                left = await asyncio.shield(ctx.processes.kill_session(child.session_id))
                child.left_running = [f"{p.id} `{p.command}`" for p in left]
        store.set_run_state(child.session_id, child.state if child.state != "running" else STOPPED)
        if sink is not None:
            sink(None)
        ctx.send(
            SubagentFinished(child.session_id, child.state, child.seconds, child.steps, child.error)
        )


def _summary(args: dict[str, Any]) -> str:
    tasks = args.get("tasks")
    if not isinstance(tasks, list):
        return ""
    names = [str(t.get("name") or t.get("goal") or "")[:40] for t in tasks if isinstance(t, dict)]
    label = "1 task" if len(names) == 1 else f"{len(names)} tasks"
    return f"{label}: " + "; ".join(names)


DELEGATE = Tool(
    name=DELEGATE_TOOL,
    description=(
        "Hand self-contained tasks to subagents that work at the same time, each with your "
        "tools (except delegate and clarify) in your working directory. Give each a goal and "
        "the context it needs: it knows nothing of this conversation. In a chat the call "
        "returns at once and the subagents work in the background: tell the person you handed "
        "the work off and carry on; when all are done their final reports come to this chat as "
        "a message, and you report them then. You get only each one's final report. Up to "
        f"{MAX_TASKS} tasks; use it for parts of a bigger job that do not depend on each other, "
        "not for one quick step."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "tasks": {
                "type": "array",
                "description": "The tasks, one subagent each.",
                "items": {
                    "type": "object",
                    "properties": {
                        "goal": {"type": "string", "description": "What to do and finish."},
                        "context": {
                            "type": "string",
                            "description": "Facts, paths and constraints it needs.",
                        },
                        "name": {"type": "string", "description": "A short label, 1-3 words."},
                        "model": {
                            "type": "string",
                            "description": "provider/model, if not your own model.",
                        },
                    },
                    "required": ["goal"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["tasks"],
        "additionalProperties": False,
    },
    run=run_delegate,
    summarize=_summary,
)
