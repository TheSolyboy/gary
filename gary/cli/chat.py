"""Interactive chat and the one-shot ``-p`` mode.

The terminal is just one frontend. It prints the event stream of a turn, and gets that stream
from a backend: the agent in this process, or a running ``gary serve`` (see ``backend.py``).

There are two ways to print. In a real terminal the chat has a look (``rolig.py``), a prompt
with a slash menu and a status line (``prompt.py``). Everywhere else, with ``-p``, with output
piped to another program or with ``NO_COLOR`` set, it prints plain text without escape codes.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import signal
import sys
import threading
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

from gary import __version__
from gary.agent.compression import CompactionResult, context_window
from gary.agent.events import (
    ApprovalNeeded,
    ClarifyNeeded,
    ContextCompacted,
    Event,
    FromOrchestrator,
    MemoryRecalled,
    ModelFallback,
    ProcessNote,
    ProjectContext,
    Retrying,
    ReviewFinished,
    ReviewStarted,
    SecretNeeded,
    SessionsReported,
    SkillChanged,
    SkillLoaded,
    StepUsage,
    SubagentFinished,
    SubagentsReported,
    SubagentStarted,
    SubagentUpdate,
    Suggestions,
    TextDelta,
    TodoUpdated,
    ToolFinished,
    ToolStarted,
    TurnDone,
    TurnError,
)
from gary.artifacts import artifact_row
from gary.cli import commands
from gary.cli.backend import LocalBackend, RemoteBackend, connect
from gary.cli.main import number, orchestrator_lines, sessions_text, usage_line
from gary.config import DEFAULT_AGENT, Config, ConfigError, load_config
from gary.providers.base import MAX_TOKENS, REFUSAL
from gary.providers.registry import parse_model
from gary.skills import slash
from gary.store import Session
from gary.strings import t
from gary.tools.clarify import CLARIFY_TOOL, choice_answer
from gary.tools.sessions import SESSIONS_TOOL
from gary.tools.todo import TODO_TOOL

SILENT_TOOLS = (TODO_TOOL, CLARIFY_TOOL)  # drawn as themselves, not as tool rows

DIM = "\x1b[2m"
ACCENT = "\x1b[38;5;208m"
RED = "\x1b[31m"
RESET = "\x1b[0m"
SUMMARY_CHARS = 160
MAX_FROM_CHARS = 2000  # of what the orchestrator wrote, shown above the turn it started
# sources of a turn that starts by itself the moment the chat's own turn ends (ActiveTurn.source)
OWN_SOURCES = ("notify", "sessions", "orchestrator")
RECENT_SESSIONS = 15
SAVED_SECONDS = 6.0  # how long "saved to memory" stays in the status line
FAILED_SECONDS = 12.0
SAVING_POLL_SECONDS = 1.0
MEMORY_STATE_SECONDS = 3.0  # the status line gives up on memory after this; the prompt never waits
PLAN_SECONDS = 10.0  # and on the Claude plan's numbers after this
NOTIFY_LINE = "\x1e"  # what _read returns when a turn started without this chat

Backend = LocalBackend | RemoteBackend


class Console:
    """Prints a turn as plain text. Model text goes to ``out``; tool lines and status go to
    ``status``. ``RoligConsole`` has the same methods and draws the same turn with a look."""

    styled = False

    def __init__(self, out: TextIO, status: TextIO, *, color: bool) -> None:
        self.out = out
        self.status = status
        self.color = color
        self._mid_line = False
        self._running: dict[str, ToolStarted] = {}  # calls that started and have not finished
        self._children: dict[str, str] = {}  # subagents' names, by session id
        self.last_steps: list[dict[str, str]] = []  # the next steps the last turn offered

    def paint(self, code: str, text: str) -> str:
        return f"{code}{text}{RESET}" if self.color else text

    def text(self, chunk: str) -> None:
        self.out.write(chunk)
        self.out.flush()
        if chunk:
            self._mid_line = not chunk.endswith("\n")

    def line(self, text: str = "", code: str = DIM) -> None:
        if self._mid_line:
            self.out.write("\n")
            self.out.flush()
            self._mid_line = False
        self.status.write(self.paint(code, text) + "\n")
        self.status.flush()

    def begin_turn(self) -> None:
        pass

    def end_turn(self) -> None:
        if self._mid_line:
            self.out.write("\n")
            self.out.flush()
            self._mid_line = False

    def tool_started(self, event: ToolStarted) -> None:
        if event.name in SILENT_TOOLS:
            return  # the task list and questions are printed as themselves
        self._running[event.id] = event
        self.line(f"  {event.name}  {_short(event.summary)}")

    def tool_finished(self, event: ToolFinished) -> None:
        if event.name in SILENT_TOOLS and not event.is_error:
            return
        started = self._running.pop(event.id, None)
        # Calls that run side by side can finish in any order: then say which one this was.
        which = ""
        if self._running and started is not None:
            which = f"  {started.name}  {_short(started.summary)[:60]}"
        if event.is_error:
            self.line(
                f"    {t('cli.tool_error')}{which}  {event.seconds:.1f} s  {_short(event.preview)}",
                RED,
            )
        else:
            checked = f"  {t('trust.checked')}" if event.trust else ""
            self.line(f"    {t('cli.tool_ok')}{which}  {event.seconds:.1f} s{checked}")
            if event.name == SESSIONS_TOOL and event.preview:  # which session, and what it does
                self.line(f"    {_short(event.preview)}")
            if event.artifact:
                self.line(f"    {artifact_row(event.artifact)}")

    def todos(self, items: list[dict[str, str]]) -> None:
        from gary.tools.todo import progress, render

        self.line(f"  {t('cli.todo_title', progress=progress(items))}")
        for line in render(items).splitlines():
            self.line(f"    {line}")

    def ask_approval(self, request: ApprovalNeeded) -> bool:
        """Ask on the terminal. Ctrl+C here raises KeyboardInterrupt, which stops the turn."""
        self.line(t("approval.needed", reason=request.reason), ACCENT)
        if request.trust_reason and request.trust_reason != request.reason:
            self.line(f"  {request.trust_reason}", ACCENT)
        who = f"{request.child}: " if request.child else ""
        self.line(f"  {who}{request.name}  {request.summary}", RESET)
        # asyncio.Runner swallows the first Ctrl+C to cancel the running task; while we block
        # on input() nothing can be cancelled, so put the normal handler back for the question.
        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            answer = input(t("approval.ask"))
        except EOFError:
            answer = ""
        finally:
            signal.signal(signal.SIGINT, previous)
        approved = answer.strip().lower() in ("y", "yes")
        if not approved:
            self.line(t("approval.denied"))
        return approved

    def ask_clarify(self, request: ClarifyNeeded) -> str:
        """Ask the model's question. Returns the answer, or "" to let Gary decide."""
        self.line(t("question.title"), ACCENT)
        self.line(f"  {request.question}", RESET)
        for index, choice in enumerate(request.choices, start=1):
            self.line(f"  {index}) {choice}", RESET)
        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            typed = input(t("question.ask"))
        except EOFError:
            typed = ""
        finally:
            signal.signal(signal.SIGINT, previous)
        return choice_answer(typed, request.choices)

    def subagent_started(self, event: SubagentStarted) -> None:
        self._children[event.child_id] = event.name
        self.line(f"  {t('cli.subagent_started', name=event.name, goal=_short(event.goal))}")

    def subagent_update(self, event: SubagentUpdate) -> None:
        pass  # a line per step would bury the answer; the end of each child is printed

    def subagent_finished(self, event: SubagentFinished) -> None:
        name = self._children.get(event.child_id, event.child_id[-4:])
        seconds = f"{event.seconds:.0f}"
        if event.state == "done":
            text = t("cli.subagent_done", name=name, seconds=seconds, steps=event.steps)
            self.line(f"    {text}")
            return
        state = t(f"subagent.{event.state}")
        error = _short(event.error) or state
        text = t("cli.subagent_failed", name=name, state=state, seconds=seconds, error=error)
        self.line(f"    {text}", RED)

    def process_note(self, event: ProcessNote) -> None:
        self.line(process_note_text(event), ACCENT)

    def subagents_reported(self, event: SubagentsReported) -> None:
        self.line(subagents_reported_text(event), ACCENT)

    def sessions_reported(self, event: SessionsReported) -> None:
        self.line(sessions_reported_text(event), ACCENT)

    def from_orchestrator(self, event: FromOrchestrator) -> None:
        self.line(from_orchestrator_text(event), ACCENT)

    def review_started(self, event: ReviewStarted) -> None:
        self.line(f"  {review_started_text(event)}")

    def review_finished(self, event: ReviewFinished) -> None:
        title, rows = review_block(event)
        self.line(f"  {title}", RED if event.verdict == "error" else ACCENT)
        for row in rows:
            self.line(f"    {row}")

    def suggestions(self, event: Suggestions) -> None:
        self.last_steps = list(event.steps)
        self.line(f"  {steps_line(event.steps)}")

    def step_usage(self, event: StepUsage) -> None:
        pass

    def recalled(self, event: MemoryRecalled) -> None:
        self.line(f"  ◇ {recall_text(event)}")

    def compacted(self, event: ContextCompacted, text: str) -> None:
        self.line(text)

    def notice(self, text: str) -> None:
        self.line(text)

    def error(self, text: str) -> None:
        self.line(text, RED)

    def stats(self, text: str) -> None:
        self.line(text)

    def info(self, text: str) -> None:
        self.line(text, RESET)


def _files(files: list[str]) -> str:
    if len(files) == 1:
        return files[0]
    return t("cli.review_files_many", count=len(files))


def review_started_text(event: ReviewStarted) -> str:
    return t("cli.review_started", round=event.round, files=_files(list(event.files)))


def review_block(event: ReviewFinished) -> tuple[str, list[str]]:
    """The review card in the terminal: a title, then one row per finding (blockers first),
    the error when the review failed, and whether Gary fixes them now."""
    from gary.agent.review import SEVERITIES, where

    verdict = {"pass": "cli.review_pass", "fix": "cli.review_fix"}.get(
        event.verdict, "cli.review_error"
    )
    title = t("cli.review_title", round=event.round, verdict=t(verdict))
    rows: list[str] = []
    if event.error:
        rows.append(_short(event.error))
    order = {severity: index for index, severity in enumerate(SEVERITIES)}
    findings = sorted(event.findings, key=lambda f: order.get(str(f.get("severity")), 9))
    for finding in findings:
        place = where(finding)
        severity = str(finding.get("severity", ""))
        rows.append(f"{severity:<8}{place + '  ' if place else ''}{_short(finding['problem'])}")
    if not event.error and not findings:
        rows.append(t("cli.review_no_findings"))
    if event.fixing:
        rows.append(t("cli.review_fixing"))
    elif event.verdict == "fix" and not event.error:
        rows.append(t("cli.review_left_open"))
    return title, rows


def steps_line(steps: list[dict[str, str]]) -> str:
    """The next steps under an answer: ``1 Label  2 Label``. Typing the number sends one."""
    return "  ".join(f"{index} {step['label']}" for index, step in enumerate(steps, start=1))


def pick_step(line: str, steps: list[dict[str, str]]) -> dict[str, str] | None:
    """The step a typed line picks: exactly 1, 2 or 3 while that many are offered."""
    text = line.strip()
    if text in ("1", "2", "3") and int(text) <= len(steps):
        return steps[int(text) - 1]
    return None


def subagents_reported_text(event: SubagentsReported) -> str:
    """A delegate turn's first line: whose reports it brings (API 36)."""
    names = ", ".join(
        f"{c.get('name')} ({t('subagent.' + str(c.get('state')))})"
        if c.get("state") != "done"
        else str(c.get("name"))
        for c in event.children
    )
    key = "cli.subagents_interrupted" if event.interrupted else "cli.subagents_reported"
    return t(key, names=names)


def sessions_reported_text(event: SessionsReported) -> str:
    """First in a turn of the orchestrator: which of its sessions it heard from (API 38)."""
    names = []
    for session in event.sessions:
        kind, state = session.get("kind"), str(session.get("state") or "")
        if kind == "waits":
            word = t("cli.session_waits")
        elif kind == "restarted":
            word = t("cli.session_restarted")
        elif state in ("stopped", "failed"):
            word = t(f"orchestration.ended_{state}")
        else:
            word = t("cli.session_done")
        if session.get("by") == "owner":
            word += ", " + t("cli.session_by_owner")
        names.append(f"{session.get('title') or t('sessions.untitled')} ({word})")
    return t("cli.sessions_reported", names=", ".join(names))


def from_orchestrator_text(event: FromOrchestrator) -> str:
    """What the orchestrator wrote in this session, under its name: not the owner's words."""
    text = event.text.strip()
    if len(text) > MAX_FROM_CHARS:
        text = text[:MAX_FROM_CHARS].rstrip() + " ..."
    return t("cli.from_orchestrator", name=event.name, text=text)


def process_note_text(event: ProcessNote) -> str:
    if event.exit_code is None:
        return t("cli.process_stopped", id=event.process_id, command=event.command)
    return t("cli.process_ended", id=event.process_id, code=event.exit_code, command=event.command)


def ask_secret_value(console: Any, request: Any) -> str | None:
    """The secret input card in the terminal: a hidden prompt. The value goes to the server
    only; nothing of it is printed or kept."""
    import getpass

    console.notice(request.prompt)
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        value = getpass.getpass(t("secret.prompt"))
    except EOFError:
        value = ""
    finally:
        signal.signal(signal.SIGINT, previous)
    return value or None


def computer_text(state: dict[str, Any]) -> str:
    """/computer: on or off, running, who has control, the page. The live view is in the app."""
    if not state.get("enabled"):
        return "Gary's computer is off (Settings > Features in the app, or [computer] enabled)."
    lines = [
        f"Gary's computer: {'running' if state.get('running') else 'stopped'}"
        + (", the owner has control" if state.get("owner_control") else "")
        + f". {state.get('size', ['?', '?'])[0]}x{state.get('size', ['?', '?'])[1]}, stops after "
        f"{state.get('idle_minutes')} idle minutes.",
    ]
    if state.get("url"):
        lines.append(f"  page: {state['url']}")
    lines.append("  Watch it or take it over on the Computer screen in the app or the web UI.")
    return "\n".join(lines)


def artifacts_text(found: list[dict[str, Any]], empty: str) -> str:
    """/artifacts and gary artifacts list: one line each, newest first. They open in the app."""
    if not found:
        return empty
    lines = []
    for a in found:
        what = f"{a['kind']}/{a['language']}" if a.get("language") else a["kind"]
        pin = "* " if a.get("pinned") else "  "
        when = datetime.fromtimestamp(a["updated_at"]).strftime("%d.%m %H:%M")
        lines.append(f"{pin}{a['id']}  {what:<14} v{a['version']:<3} {when}  {a['title']}")
    lines.append(t("artifacts.open_hint"))
    return "\n".join(lines)


def vault_text(state: dict[str, Any], items: dict[str, Any]) -> str:
    """/vault and gary vault: the state and the item names, never a value."""
    if state.get("state") == "absent":
        return t("vault.absent")
    mode = f", {state.get('unlock')} unlock" if state.get("unlock") else ""
    lines = [t("vault.state", state=state.get("state"), mode=mode, count=state.get("items", 0))]
    for item in items.get("items", []):
        extra = item.get("origin") or (
            f"{item.get('brand', '')} {item.get('last4', '')}".strip()
            if item.get("type") == "card"
            else ""
        )
        lines.append(f"  {item.get('type', ''):<7} {item.get('name', '')}  {extra}".rstrip())
    return "\n".join(lines)


def trust_text(state: dict[str, Any]) -> str:
    """/trust: whether the check is on, its model, and the last decisions of this session."""
    trust = state.get("trust") or {}
    model = trust.get("model") or t("trust.session_model")
    lines = [
        t(
            "trust.state",
            state=t("trust.state_on") if trust.get("enabled") else t("trust.state_off"),
            model=model,
            mode=trust.get("approval_mode", "ask"),
        )
    ]
    security = state.get("security") or {}
    if security:
        if not security.get("sandbox_available"):
            sandbox = t("trust.sandbox_missing")
        else:
            sandbox = t("trust.sandbox_on") if security.get("sandbox") else t("trust.sandbox_off")
        lines.append(t("trust.sandbox", state=sandbox))
    entries = state.get("entries") or []
    if not entries:
        lines.append(t("trust.none"))
    for entry in entries[:10]:
        when = datetime.fromtimestamp(float(entry.get("ts") or 0)).strftime("%H:%M")
        outcome = entry.get("outcome") or ""
        line = f"  {when}  {entry.get('decision')}{'/' + outcome if outcome else ''}  "
        line += f"{entry.get('tool')}  {_short(str(entry.get('action') or ''))[:70]}"
        lines.append(line)
        quotes = entry.get("quotes") or []
        if quotes:
            said = ", ".join(f"'{q.get('quote')}'" for q in quotes)
            lines.append(f"      {t('trust.because', quotes=said)}")
        elif entry.get("reason"):
            lines.append(f"      {entry.get('reason')}")
    return "\n".join(lines)


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= SUMMARY_CHARS else text[: SUMMARY_CHARS - 3] + "..."


# How an MCP server that is switched off or out of reach shows up in its error.
_DOWN = ("no answer within", "down at a recent start", "ConnectError", "ConnectTimeout")


def report_mcp(console: Any, failed: list[tuple[str, str]]) -> None:
    """Servers that did not answer at the start. One that is off is often off on purpose, so
    it gets one quiet line; a server that answered with an error is an error."""
    down = [server for server, error in failed if any(mark in error for mark in _DOWN)]
    if len(down) == 1:
        console.stats(t("cli.mcp_down", server=down[0]))
    elif down:
        console.stats(t("cli.mcp_down_many", servers=", ".join(down)))
    for server, error in failed:
        if server not in down:
            console.error(t("cli.mcp_failed", server=server, error=error))


def gate_score(score: float | None) -> str:
    """A recall gate score as the rows show it: two decimals."""
    return "?" if score is None else f"{score:.2f}"


def recall_text(event: MemoryRecalled) -> str:
    """The quiet row that says what automatic recall brought into the turn."""
    ms = number(event.ms)
    if event.outcome == "skipped":
        return t("recall.skipped", score=gate_score(event.score))
    if event.outcome == "ok":
        if not event.results:
            return t("recall.none", ms=ms)
        if event.results == 1:
            return t("recall.one", ms=ms)
        return t("recall.ok", count=number(event.results), ms=ms)
    if event.outcome in ("timeout", "down"):
        return t(f"recall.{event.outcome}", ms=ms)
    return t("recall.error")


def plan_status(
    plan: dict[str, Any] | None, grok: dict[str, Any] | None = None
) -> list[tuple[str, float]] | None:
    """The status line's part of the plans, percent used: Claude's 5-hour window and week, and
    Grok's week."""
    windows = [*(plan or {}).get("windows", []), *(grok or {}).get("windows", [])]
    shown = [
        (t(f"status.plan_{w['key']}"), float(w["percent"]))
        for w in windows
        if w.get("key") in ("five_hour", "seven_day", "grok_week", "grok_month")
    ]
    return shown or None


def _resets(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        when = datetime.fromisoformat(iso).astimezone()
    except ValueError:
        return ""
    left = when.timestamp() - datetime.now().timestamp()
    if left < 0:
        return ""
    if left < 86400:
        hours, minutes = divmod(int(left // 60), 60)
        text = f"in {hours} h {minutes} min" if hours else f"in {minutes} min"
    else:
        text = when.strftime("%a %H:%M")
    return t("usage.plan_resets", when=text)


def plan_text(plan: dict[str, Any], title: str = "usage.plan") -> str:
    """/usage's part about a plan: every window, used and left, and when it resets."""
    windows = plan.get("windows") or []
    if not windows:
        return t("usage.plan_unknown")
    lines = [t(title)]
    for w in windows:
        lines.append(
            t(
                "usage.plan_line",
                label=t(f"plan.{w['key']}"),
                used=round(float(w["percent"])),
                left=round(float(w["left"])),
                resets=_resets(w.get("resets_at")),
            )
        )
    return "\n".join(lines)


def memory_status(state: dict[str, Any]) -> tuple[list[tuple[str, str]], float | None]:
    """What the status line says about memory, and in how many seconds to ask again (None
    when nothing will change by itself). Nothing at all when memory is off."""
    if not state.get("enabled"):
        return [], None
    parts: list[tuple[str, str]] = []
    count = state.get("count")
    if count is not None:
        parts += [("·", "d"), (t("status.memory"), "d"), (number(int(count)), "m")]
    age = state.get("age")
    news, again = None, None
    if state.get("saving"):
        news, again = (t("status.memory_saving"), "o2"), SAVING_POLL_SECONDS
    elif state.get("last") == "saved" and age is not None and age < SAVED_SECONDS:
        news, again = (t("status.memory_saved"), "ok"), SAVED_SECONDS - age + 0.1
    elif state.get("last") == "failed" and age is not None and age < FAILED_SECONDS:
        news, again = (t("status.memory_failed"), "d"), FAILED_SECONDS - age + 0.1
    if news is not None:
        parts += [("·", "d"), news]
    return parts, again


def compaction_line(result: ContextCompacted | CompactionResult) -> str:
    key = "cli.compacted" if result.summarized else "cli.pruned"
    line = t(key, before=number(result.tokens_before), after=number(result.tokens_after))
    return f"{line} {result.notice}" if result.notice else line


async def render_turn(
    backend: Backend,
    session_id: str,
    text: str,
    console: Any,
    *,
    interactive: bool,
    stream: AsyncIterator[Event] | None = None,
) -> bool:
    """Run one turn and print it, or print ``stream`` (a turn that is already running).
    Returns False if the turn ended in an error."""
    ok = True
    interrupted = False
    usage = [0, 0, 0]  # input, output, cached
    first_token: int | None = None
    answered_by: str | None = None  # a fallback model, when one took over
    if stream is None:
        stream = backend.run_turn(session_id, text, Path.cwd())
    finish = getattr(console, "finish", None)  # Quiff's done or error, before the status goes
    console.begin_turn()
    try:
        async for event in stream:
            if isinstance(event, TextDelta):
                console.text(event.text)
            elif isinstance(event, ToolStarted):
                console.tool_started(event)
            elif isinstance(event, ApprovalNeeded):
                if not interactive:
                    await backend.approve(session_id, event, False)
                    continue
                try:
                    approved = console.ask_approval(event)
                except KeyboardInterrupt:
                    interrupted = True
                    break
                await backend.approve(session_id, event, approved)
            elif isinstance(event, ClarifyNeeded):
                if not interactive:
                    await backend.answer(session_id, event, None)  # nobody: the model decides
                    continue
                try:
                    answer = console.ask_clarify(event)
                except KeyboardInterrupt:
                    interrupted = True
                    break
                await backend.answer(session_id, event, answer)
            elif isinstance(event, SecretNeeded):
                value = None
                if interactive:
                    try:
                        value = ask_secret_value(console, event)
                    except KeyboardInterrupt:
                        interrupted = True
                        await backend.give_secret(session_id, event, None)
                        break
                await backend.give_secret(session_id, event, value)
            elif isinstance(event, SubagentStarted):
                console.subagent_started(event)
            elif isinstance(event, SubagentUpdate):
                console.subagent_update(event)
            elif isinstance(event, SubagentFinished):
                console.subagent_finished(event)
            elif isinstance(event, SkillChanged):
                key = "cli.skill_changed" if event.file == "SKILL.md" else "cli.skill_changed_file"
                console.stats(t(key, name=event.name, action=event.action, file=event.file))
            elif isinstance(event, SkillLoaded):
                console.stats(t("cli.skill_loaded", name=event.name))
            elif isinstance(event, ProcessNote):
                console.process_note(event)
            elif isinstance(event, SubagentsReported):
                console.subagents_reported(event)
            elif isinstance(event, SessionsReported):
                console.sessions_reported(event)
            elif isinstance(event, FromOrchestrator):
                console.from_orchestrator(event)
            elif isinstance(event, ReviewStarted):
                console.review_started(event)
            elif isinstance(event, ReviewFinished):
                console.review_finished(event)
            elif isinstance(event, Suggestions):
                console.suggestions(event)
            elif isinstance(event, ToolFinished):
                console.tool_finished(event)
            elif isinstance(event, StepUsage):
                usage[0] += event.usage.input_tokens + event.usage.cache_write_tokens
                usage[1] += event.usage.output_tokens
                usage[2] += event.usage.cache_read_tokens
                if first_token is None:
                    first_token = event.first_token_ms
                console.step_usage(event)
            elif isinstance(event, ContextCompacted):
                console.compacted(event, compaction_line(event))
            elif isinstance(event, MemoryRecalled):
                console.recalled(event)
            elif isinstance(event, Retrying):
                console.notice(
                    t(
                        "cli.retrying",
                        seconds=f"{event.seconds:g}",
                        attempt=event.attempt,
                        attempts=event.attempts,
                        reason=_short(event.reason),
                    )
                )
            elif isinstance(event, ModelFallback):
                answered_by = event.fallback
                console.notice(
                    t(
                        "cli.fallback",
                        model=event.model,
                        fallback=event.fallback,
                        reason=_short(event.reason),
                    )
                )
            elif isinstance(event, ProjectContext):
                key = "cli.project_system" if event.where == "system" else "cli.project_message"
                console.stats(t(key, files=", ".join(event.files)))
            elif isinstance(event, TodoUpdated):
                console.todos(event.items)
            elif isinstance(event, TurnDone):
                if finish is not None:
                    await finish(event.stop_reason not in (REFUSAL, MAX_TOKENS))
                console.end_turn()
                if event.stop_reason == REFUSAL:
                    detail = f" ({event.detail})" if event.detail else ""
                    console.error(t("cli.refusal") + detail)
                elif event.stop_reason == MAX_TOKENS:
                    console.error(t("cli.max_tokens"))
            elif isinstance(event, TurnError):
                ok = False
                console.error(t("cli.error", message=event.message))
                if finish is not None:
                    await finish(False)
    finally:
        console.end_turn()
        await stream.aclose()  # type: ignore[attr-defined]

    if interrupted:
        console.notice(t("cli.interrupted"))
    if usage[0] or usage[1] or usage[2]:
        if first_token is None:
            stats = t("cli.turn_stats_no_first", input=number(usage[0]), output=number(usage[1]))
        else:
            stats = t(
                "cli.turn_stats",
                first=number(first_token),
                input=number(usage[0]),
                output=number(usage[1]),
            )
        if usage[2]:
            stats += t("cli.turn_stats_cache", cached=number(usage[2]))
        if answered_by:
            stats += " · " + t("cli.answered_by", model=answered_by)
        console.stats(stats)
    return ok


def session_agent(session: Session) -> str:
    """The agent a session belongs to (its profile; "default" from before agents is Gary)."""
    return DEFAULT_AGENT if session.profile in ("", "default") else session.profile


async def _pick_session(args: argparse.Namespace, backend: Backend) -> Session | None:
    """The session to use, or None when the one asked for does not exist (or belongs to
    another agent than ``-a`` names: a session keeps the agent it started with)."""
    agent = getattr(args, "agent", None)
    if args.resume or args.continue_latest:
        session = await backend.find_session(args.resume or None)
        if session is None:
            if args.resume:
                print(t("cli.session_not_found", ref=args.resume), file=sys.stderr)
            else:
                print(t("cli.no_session_to_resume"), file=sys.stderr)
            return None
        known = (DEFAULT_AGENT, backend.config.profile)
        owner = session_agent(session)
        if agent and agent != owner and not (agent in known and owner in known):
            print(
                t("cli.wrong_agent", session=session.id, owner=owner, agent=agent), file=sys.stderr
            )
            return None
        return session
    return await backend.create_session(args.model, str(Path.cwd()), agent)


def skill_preface(config: Config, names: list[str]) -> tuple[list[str], list[str]]:
    """``--skill``: the skills' SKILL.md files as texts that go before the message (the way a
    job loads its skills; the session keeps the message's own title), and the names that were
    not found (a text says so too)."""
    from gary.skills import SkillSet

    wanted = [n.strip() for part in names for n in part.split(",") if n.strip()]
    if not wanted:
        return [], []
    known = SkillSet(config.home / "skills").skills
    blocks: list[str] = []
    missing: list[str] = []
    for name in dict.fromkeys(wanted):
        skill = known.get(name)
        try:
            text = skill.file.read_text(encoding="utf-8", errors="replace") if skill else None
        except OSError:
            text = None
        if text is None:
            missing.append(name)
            continue
        blocks.append(
            f'[The caller loads the skill "{name}". Its SKILL.md follows.]\n\n{text.rstrip()}\n\n'
            f'[End of the skill "{name}". The message follows.]'
        )
    if missing:
        blocks.insert(
            0,
            f"[IMPORTANT: the skill(s) {', '.join(missing)} the caller asked for could not be "
            "found. Start your answer with a short notice so the owner knows.]",
        )
    return blocks, missing


def read_files(paths: list[str]) -> list[tuple[str, bytes]]:
    """``--attach``: each file's name and bytes, or a ConfigError naming the one that fails."""
    found: list[tuple[str, bytes]] = []
    for raw in paths:
        path = Path(raw).expanduser()
        try:
            found.append((path.name, path.read_bytes()))
        except OSError as exc:
            raise ConfigError(t("cli.no_file", path=raw, error=exc.strerror or exc)) from exc
    return found


async def upload_files(backend: Backend, paths: list[str]) -> list[str]:
    """``--attach``: each file uploaded for the next message. Returns their ids."""
    files = await asyncio.to_thread(read_files, paths) if paths else []
    return [await backend.upload(name, data) for name, data in files]


class Prepared:
    """What ``-p`` sends besides the message: the upload ids of ``--attach``, the ``--skill``
    texts that go before it, and the skills that were not found."""

    def __init__(self, ids: list[str], preface: list[str], missing: list[str]) -> None:
        self.ids, self.preface, self.missing = ids, preface, missing

    def turn(self, backend: Backend, session_id: str, text: str) -> AsyncIterator[Event]:
        extra: dict[str, Any] = {}
        if self.ids:
            extra["attachments"] = self.ids
        if self.preface:
            extra["preface"] = self.preface
        return backend.run_turn(session_id, text, Path.cwd(), **extra)


async def prepare_turn(
    args: argparse.Namespace, config: Config, backend: Backend, session: Session
) -> tuple[Session, Prepared]:
    """``-p``: the session with ``--effort`` set, and the files and skills to send."""
    effort = getattr(args, "effort", None)
    if effort and session.effort != effort:
        session = await backend.set_effort(session.id, effort)
    preface, missing = skill_preface(config, list(getattr(args, "skills", None) or []))
    ids = await upload_files(backend, list(getattr(args, "attach", None) or []))
    return session, Prepared(ids, preface, missing)


def wants_style(stream: TextIO, env: Any = os.environ) -> bool:
    """Whether the chat may draw: a real terminal on the other end, and nobody said no."""
    if env.get("NO_COLOR") or env.get("TERM") == "dumb":
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def run_chat(args: argparse.Namespace) -> int:
    config = load_config()
    if args.model:
        parse_model(args.model)

    prompt = args.prompt
    piped = not sys.stdin.isatty()
    if prompt is None and piped:
        prompt = sys.stdin.read()
    one_shot = prompt is not None
    if one_shot and not prompt.strip():
        print(t("cli.empty_prompt"), file=sys.stderr)
        return 2
    if getattr(args, "output_format", "text") == "stream-json":
        if not one_shot:
            print(t("cli.stream_json_needs_prompt"), file=sys.stderr)
            return 2
        from gary.cli.stream_json import run_stream_json

        return run_stream_json(args, config, prompt)

    interactive = not one_shot and not piped
    color = wants_style(sys.stdout)
    if color and sys.platform == "win32":
        os.system("")  # turns on ANSI escape handling in the Windows console
    console: Any
    if interactive and color:
        from gary.cli import theme
        from gary.cli.rolig import RoligConsole

        console = RoligConsole(sys.stdout, theme.color_depth(os.environ), mascot=config.ui.mascot)
    else:
        console = Console(sys.stdout, sys.stderr if one_shot else sys.stdout, color=color)

    # Nobody can answer in one-shot mode, so what needs approval does not run there.
    backend = connect(config, can_ask=interactive)
    try:
        with asyncio.Runner() as runner:
            try:
                session = runner.run(_pick_session(args, backend))
                if session is None:
                    return 1
                if args.model and session.model != args.model:
                    session = runner.run(backend.set_model(session.id, args.model))
                if getattr(args, "effort", None) and session.effort != args.effort:
                    session = runner.run(backend.set_effort(session.id, args.effort))
                failed = sorted(runner.run(backend.start()).items())
                if one_shot:
                    report_mcp(console, failed)
                    session, prepared = runner.run(prepare_turn(args, config, backend, session))
                    if prepared.missing:
                        console.notice(
                            t(
                                "cli.skill_missing",
                                names=", ".join(prepared.missing),
                                folder=config.home / "skills",
                            )
                        )
                    stream = prepared.turn(backend, session.id, prompt)
                    ok = runner.run(
                        render_turn(
                            backend, session.id, prompt, console, interactive=False, stream=stream
                        )
                    )
                    return 0 if ok else 1
                chat = Chat(runner, backend, session, console, config)
                try:
                    return chat.run(failed)
                finally:
                    # A chat opened and closed without a word leaves no session behind.
                    with contextlib.suppress(Exception):
                        runner.run(backend.discard_if_empty(chat.session.id))
            except KeyboardInterrupt:
                console.end_turn()
                console.notice(t("cli.interrupted"))
                return 130
            finally:
                with contextlib.suppress(Exception):
                    runner.run(backend.aclose())
    finally:
        backend.close()


class Chat:
    """The interactive loop: read a line, run it as a command or as a turn, and again."""

    def __init__(
        self,
        runner: asyncio.Runner,
        backend: Backend,
        session: Session,
        console: Any,
        config: Config,
    ) -> None:
        self.runner = runner
        self.backend = backend
        self.session = session
        self.console = console
        self.config = config
        self.prompt: Any = None  # a gary.cli.prompt.Prompt when the chat is styled
        self._fetched: dict[str, list[str]] = {}  # what the providers say they offer
        self._used: list[str] = [config.model, session.model]
        self._memory_watch: asyncio.Task[None] | None = None
        self._plan_watch: asyncio.Task[None] | None = None
        # The session's own events while the prompt is open: a background process ended, or a
        # turn started elsewhere. See _watch_session.
        self._session_watch: asyncio.Task[None] | None = None
        self._watched = ""
        self._in_turn = False
        self._waiting_turn = False  # a turn waits to be shown (something was typed meanwhile)
        self._waiting_source = ""  # notify (a background process ended) or user (another app)
        self._running_processes = 0
        # next steps the last answer offered: typing exactly 1, 2 or 3 sends one
        self._steps: list[dict[str, str]] = []

    # what the status line and the menu show ------------------------------------------------------

    def _access(self) -> str:
        return commands.access(self.config, self.session.model.partition("/")[0])

    def _sessions_text(self) -> str:
        sessions = self.runner.run(self.backend.list_sessions(10))
        made = self.runner.run(self.backend.made_sessions())
        return sessions_text(sessions, made, self.runner.run(self.backend.orchestrators()))

    def _sync_session(self) -> None:
        """A new session or another model: the context window and what the status line says."""
        from gary.cli import theme

        console, session = self.console, self.session
        console.window = context_window(session.model, self.config.compression)
        tokens = self.runner.run(self.backend.context_tokens(session.id))
        console.context = None if tokens is None else min(tokens / console.window, 1.0)
        self.prompt.left = [
            (session.model.partition("/")[2], "m"),
            (theme.access_label(self._access()), "d"),
        ]
        # another agent than Gary: its name first
        agent = self.config.agent(session.profile)
        if agent.id != "gary":
            self.prompt.left.insert(0, (agent.name, "o2"))
        effort = session.effort or self.config.effort
        if effort:
            self.prompt.left.append((effort, "m"))
        self.prompt.menu.model = session.model
        self.prompt.menu.session_id = session.id
        self.prompt.menu.effort = session.effort or ""
        self.prompt.menu.agent = agent.id
        self.prompt.menu.agents = [
            (a.id, a.name, self.config.agent(a.id).model or self.config.model)
            for a in (self.config.agents or {"gary": agent}).values()
        ]
        self.prompt.menu.config_effort = self.config.effort or ""

    def _refresh(self) -> None:
        """What changes with every turn: the week's tokens and the list of sessions."""
        _, week, _ = self.runner.run(self.backend.usage(self.session.id))
        self.console.week = week.input_tokens + week.cache_write_tokens + week.output_tokens
        sessions = self.runner.run(self.backend.list_sessions(RECENT_SESSIONS))
        self._used = [self.config.model, self.session.model, *(s.model for s in sessions)]
        self.prompt.menu.sessions = sessions
        self.prompt.menu.groups = self._groups()
        self.prompt.context = self.console.context
        self.prompt.week = self.console.week
        self._watch_plan()

    def _watch_plan(self) -> None:
        """Ask for the Claude plan's windows in a thread; the status line shows them when they come.

        Only does anything on the subscription. The answer is cached for a minute, so asking after
        every turn costs nothing.
        """

        if self._plan_watch is not None and not self._plan_watch.done():
            return
        self._plan_watch = self.runner.get_loop().create_task(self._follow_plan())

    async def _follow_plan(self) -> None:
        try:
            async with asyncio.timeout(PLAN_SECONDS):
                claude, grok = await self.backend.plans()
        except Exception:
            return  # keep what is shown
        shown = plan_status(claude, grok)
        self.console.plan = shown
        self.prompt.set_plan(shown)

    def _groups(self) -> list[commands.ModelGroup]:
        return commands.in_picker_order(
            commands.model_groups(self.config, self._used, self._fetched)
        )

    def _load_models(self) -> None:
        """Fill the model picker with what the providers themselves offer.

        What was learned earlier is read from disk at once. Providers whose answer is a day
        old are asked again in a thread, so the prompt never waits for the network, and the
        picker is updated when the answers come, also while it is open.
        """
        from gary.providers.catalog import Catalog

        self._fetched = Catalog(self.config).known()

        def ask() -> None:
            with contextlib.suppress(Exception):  # the picker works without the answers
                fetched = self.backend.fetch_models()
                if fetched:
                    self._fetched = {**self._fetched, **fetched}
                    self.prompt.update_menu(lambda menu: setattr(menu, "groups", self._groups()))

        threading.Thread(target=ask, name="gary-models", daemon=True).start()

    def _watch_memory(self) -> None:
        """Keep the memory part of the status line up to date, in the background.

        Asks once when the prompt is shown, and again every second while a turn is being saved,
        so the count grows as Hindsight extracts the facts. A slow or dead Hindsight only means
        the count is not shown; the prompt never waits for it.
        """
        if self._memory_watch is not None and not self._memory_watch.done():
            return
        self._memory_watch = self.runner.get_loop().create_task(self._follow_memory())

    async def _follow_memory(self) -> None:
        while True:
            try:
                async with asyncio.timeout(MEMORY_STATE_SECONDS):
                    state = await self.backend.memory_state(self.session.id)
            except Exception:
                return  # keep what is shown; the next prompt asks again
            parts, again = memory_status(state)
            self.console.memory_on = bool(state.get("enabled"))
            self.prompt.set_memory(parts)
            if again is None:
                return
            await asyncio.sleep(again)

    def _watch_session(self) -> None:
        """Follow the session while the prompt is open (styled chat only)."""
        if (
            self._watched == self.session.id
            and self._session_watch
            and not self._session_watch.done()
        ):
            return
        if self._session_watch is not None:
            self._session_watch.cancel()
        self._watched = self.session.id
        self._session_watch = self.runner.get_loop().create_task(self._follow_session())

    async def _follow_session(self) -> None:
        session_id = self.session.id
        with contextlib.suppress(Exception):
            self._running_processes = sum(
                1 for p in await self.backend.processes(session_id) if p["state"] == "running"
            )
            self._show_notes()
        try:
            async for event in self.backend.watch(session_id):
                kind = event.get("type")
                if kind in ("hello", "processes"):
                    items = event.get("processes") if kind == "hello" else event.get("items")
                    self._running_processes = sum(
                        1 for p in items or [] if p.get("state") == "running"
                    )
                started = kind == "note" or kind == "turn_started"
                started = started or (kind == "hello" and bool(event.get("running")))
                # A turn this chat did not start. While its own turn runs, only one that Gary
                # starts the moment the chat's turn ends can be that.
                if started and (not self._in_turn or event.get("source") in OWN_SOURCES):
                    self._waiting_turn = True
                    self._waiting_source = str(event.get("source") or "notify")
                    if not self._in_turn and self.prompt is not None:
                        self.prompt.interrupt_if_empty()
                self._show_notes()
        except Exception:
            return  # an older daemon, or the connection went: the next prompt asks again

    def _show_notes(self) -> None:
        if self.prompt is None:
            return
        parts: list[tuple[str, str]] = []
        if self._running_processes:
            text = t("status.running_processes", count=self._running_processes)
            parts += [("·", "d"), (text, "o2")]
        if self._waiting_turn and not self._in_turn:
            parts += [("·", "d"), (t("cli.notify_waiting"), "o2")]
        self.prompt.set_notes(parts)

    def _run_turn(self, text: str, stream: Any = None) -> None:
        self._in_turn = True
        self._waiting_turn = False
        self.console.last_steps = []
        try:
            self.runner.run(
                render_turn(
                    self.backend,
                    self.session.id,
                    text,
                    self.console,
                    interactive=True,
                    stream=stream,
                )
            )
        finally:
            self._in_turn = False
            self._steps = list(self.console.last_steps)

    def _show_waiting_turn(self) -> None:
        """A turn this chat did not start: a background process ended, or another app sent a
        message. Draw it like any turn."""
        if self._waiting_source == "user":
            self.console.notice(t("cli.turn_elsewhere"))
        self._run_turn("", self.backend.notify_turn(self.session.id, Path.cwd()))

    # the loop ------------------------------------------------------------------------------------

    def run(self, failed: list[tuple[str, str]]) -> int:
        console = self.console
        self._follow_bank()
        if console.styled:
            from gary.cli.theme import Row

            self._welcome_styled()
            console.add(lambda width: [*self._hint(width), Row(width)])
        else:
            with contextlib.suppress(ImportError):
                import readline  # noqa: F401  line editing and history where the platform has it
            console.line(
                t(
                    "cli.banner",
                    version=__version__,
                    model=self.session.model,
                    session=self.session.id,
                )
            )
        if self.backend.remote:
            console.notice(t("cli.connected", url=self.backend.base_url))
        count = self.runner.run(self.backend.message_count(self.session.id))
        if count:
            console.notice(t("cli.resumed", title=self.session.title, count=count))
        report_mcp(console, failed)
        if not console.styled:
            console.line(t("cli.help_hint"))

        while True:
            line = self._read()
            if line is None:
                return 0
            if not line:
                continue
            word, _, rest = line.partition(" ")
            command = commands.find(word) if line.startswith("/") else None
            # "/name" that is no command of the terminal's is a message: the turn loads the
            # skill of that name, or says there is none (gary/skills/slash.py)
            if line.startswith("/") and (command is not None or slash.command_word(line) is None):
                if command is not None and command.name == "/exit":
                    return 0
                try:
                    self._command(command, word, rest.strip())
                except ConfigError as exc:
                    console.error(t("cli.error", message=exc))
                except KeyboardInterrupt:
                    console.notice(t("cli.interrupted"))
                continue
            if line == NOTIFY_LINE:
                try:
                    self._show_waiting_turn()
                except KeyboardInterrupt:
                    console.end_turn()
                    console.notice(t("cli.interrupted"))
                continue
            step = pick_step(line, self._steps)
            self._steps = []  # anything typed after the buttons makes them go
            try:
                if step is not None:
                    self._run_turn(
                        step["label"],
                        self.backend.run_turn(self.session.id, "", Path.cwd(), step=step),
                    )
                else:
                    self._run_turn(line)
            except KeyboardInterrupt:
                # Ctrl+C stops the turn, not the program. The loop has already saved what it had.
                console.end_turn()
                console.notice(t("cli.interrupted"))

    def _read(self) -> str | None:
        """The next line from the user. None means the chat is over."""
        console = self.console
        if console.styled:
            from gary.cli import theme
            from gary.cli.prompt import EXIT, INTERRUPT, NOTIFY

            self._refresh()
            console.gap()
            console.check_size()
            prompt = self.prompt

            def resized() -> None:
                console.redraw()
                prompt.top = console.row

            prompt.top = console.row
            prompt.on_resize = resized
            self._watch_memory()
            self._watch_session()
            self._show_notes()
            if self._waiting_turn and self.backend.has_notes(self.session.id) is not False:
                pass
            console.below = lambda: prompt.peak
            console.animate(self.runner.get_loop())
            line = self.runner.run(prompt.ask_async())
            prompt.on_resize = None
            console.below = lambda: 0
            if prompt.origin is not None:
                console.scrolled_to(prompt.origin)
            if line == EXIT:
                return None
            if line == NOTIFY:
                return NOTIFY_LINE
            if line == INTERRUPT:
                console.notice(t("cli.exit_hint"))
                return ""
            console.add(lambda width: theme.message(width, line))
            return line
        try:
            return input(console.paint(ACCENT, t("cli.prompt"))).strip()
        except EOFError:
            print()
            return None
        except KeyboardInterrupt:
            print()
            console.line(t("cli.exit_hint"))
            return ""

    def _welcome_styled(self) -> None:
        from gary.cli import theme
        from gary.cli.prompt import Prompt, history_file
        from gary.cli.rolig import tilde

        console = self.console
        self.prompt = Prompt(console.depth, history_file(self.config.home))
        self._sync_session()
        self._load_models()
        model, access, session = self.session.model, self._access(), self.session.id[-4:]
        cwd = tilde(Path.cwd())

        logo = None
        if console.mascot:
            from gary.cli import quiff
            from gary.cli.rolig import HEAD

            logo = (quiff.columns(quiff.FULL, HEAD), quiff.lines(quiff.FULL, HEAD))

        def header(width: int) -> list[Any]:
            rows = theme.header(
                width,
                version=__version__,
                model=model,
                access=access,
                session=session,
                cwd=cwd,
                logo=logo,
            )
            if logo is not None:
                quiff.put(rows, theme.MARGIN, quiff.FULL, "idle", console.header_frame(), HEAD)
            return [theme.Row(width), *rows, theme.Row(width)]

        console.start()
        console.header_quiff(1, theme.MARGIN)
        console.add(header)

    def _hint(self, width: int) -> list[Any]:
        from gary.cli import theme

        row = theme.Row(width)
        end = row.put(theme.MARGIN, t("cli.hint"), "m")
        row.put(end + 1, theme.clip(t("cli.keys"), width - theme.MARGIN - end - 1), "d")
        return [row]

    # slash commands ------------------------------------------------------------------------------

    def _switch(self, session: Session) -> None:
        self.session = session
        self._follow_bank()
        if self.console.styled:
            self._sync_session()

    def _follow_bank(self) -> None:
        """/memory-view and the memory count read the bank of the session's agent."""
        agent = self.config.agent(self.session.profile)
        own = agent.bank if agent.bank and agent.bank != self.config.memory.bank else None
        self.backend.memory_bank = own

    def _agent(self, ref: str) -> None:
        """Talk to another agent: a session belongs to one, so this starts a new session with it
        (and drops the current one if nothing was said in it)."""
        console, backend, run = self.console, self.backend, self.runner.run
        current = self.config.agent(self.session.profile)
        agents = self.config.agents or {current.id: current}
        if not ref:
            known = ", ".join(a.name for a in agents.values())
            console.info(t("cli.agent_is", name=current.name, known=known))
            return
        wanted = next(
            (a for a in agents.values() if ref.lower() in (a.id.lower(), a.name.lower())), None
        )
        if wanted is None:
            console.error(t("cli.no_agent", agent=ref, known=", ".join(agents)))
            return
        if wanted.id == current.id:
            console.info(t("cli.agent_same", name=wanted.name))
            return
        with contextlib.suppress(Exception):
            run(backend.discard_if_empty(self.session.id))
        # the new agent's own model, not the one the old session ran on
        self._switch(run(backend.create_session(None, str(Path.cwd()), wanted.id)))
        console.notice(t("cli.agent_set", name=wanted.name))

    def _effort(self, level: str) -> None:
        console, backend, run = self.console, self.backend, self.runner.run
        configured = self.config.effort or t("cli.effort_model_default")
        if not level:
            console.info(t("cli.effort_is", effort=self.session.effort or configured))
            return
        choice = None if level == "default" else level
        self._switch(run(backend.set_effort(self.session.id, choice)))
        if choice is None:
            console.notice(t("cli.effort_default", effort=configured))
        else:
            console.notice(t("cli.effort_set", effort=choice))
        provider = self.session.model.partition("/")[0]
        kind = self.config.providers.get(provider)
        takes_effort = kind is not None and (
            kind.type == "anthropic" or kind.options.get("reasoning_effort") is True
        )
        if choice and kind is not None and not takes_effort:
            console.notice(t("cli.effort_not_used", provider=provider))

    def _memory_view(self) -> None:
        """Open the memory view, or say in one line why it cannot open."""
        from gary.memory.browse import MemoryUnavailable

        console, run = self.console, self.runner.run
        if not console.styled:
            try:
                stats = run(self.backend.memory_stats())
                from gary.cli.memview import plain_summary

                page = run(self.backend.memory_list(session_id=self.session.id, limit=20))
            except MemoryUnavailable as exc:
                console.notice(exc.message)
                return
            console.info(plain_summary(stats, page))
            return
        from gary.cli.memview import MemoryView, show

        cache = self.config.home / "cache" / "constellation.json"
        view = MemoryView(self.backend, self.session.id, {}, cache=cache)

        async def stats() -> dict[str, Any]:
            view.prefetch()  # the bank's picture is on its way while the counts are asked for
            return await self.backend.memory_stats()

        try:
            view.stats = run(stats())
        except MemoryUnavailable as exc:
            view.cancel()
            console.notice(exc.message)
            return
        console.paused = True  # Quiff must not draw over the view
        try:
            run(show(view, console.out, console.depth, self.config.memory.view_graphics))
        finally:
            console.paused = False
            console.redraw()

    def _processes(self, rest: str) -> None:
        """/ps lists the session's background processes; /ps stop ID stops one."""
        console, run, session_id = self.console, self.runner.run, self.session.id
        verb, _, ref = rest.partition(" ")
        if verb in ("stop", "kill") and ref.strip():
            stopped = run(self.backend.kill_process(session_id, ref.strip()))
            if stopped is None:
                console.error(t("cli.process_not_found", id=ref.strip()))
            else:
                console.notice(t("cli.process_stop_done", id=stopped["id"]))
            return
        found = run(self.backend.processes(session_id))
        if not found:
            console.info(t("cli.processes_none"))
            return
        import time

        lines = []
        for item in found:
            if item["state"] == "running":
                age = int(time.time() - float(item["started"]))
                state = t(
                    "cli.process_running", age=f"{age // 60} min" if age >= 60 else f"{age} s"
                )
            elif item["state"] == "killed":
                state = t("cli.process_killed")
            else:
                state = t("cli.process_exited", code=item["exit_code"])
            lines.append(t("cli.process_line", id=item["id"], state=state, command=item["command"]))
        if any(item["state"] == "running" for item in found):
            lines.append(t("cli.processes_hint"))
        console.info("\n".join(lines))

    def _vault(self, action: str) -> None:
        """/vault: lock state and item names; /vault lock; /vault unlock (hidden prompt)."""
        import getpass

        console, backend, run = self.console, self.backend, self.runner.run
        if action == "lock":
            run(backend.vault_call("POST", "lock"))
            console.notice(t("vault.locked_now"))
            return
        if action == "unlock":
            try:
                passphrase = getpass.getpass(t("vault.passphrase"))
            except (EOFError, KeyboardInterrupt):
                return
            try:
                run(backend.vault_call("POST", "unlock", {"passphrase": passphrase}))
            except Exception as exc:  # a wrong passphrase, a lockout: say it in one line
                console.error(str(exc))
                return
            console.notice(t("vault.unlocked_now"))
            return
        console.info(
            vault_text(run(backend.vault_call("GET", "")), run(backend.vault_call("GET", "items")))
        )

    def _orchestrator(self, rest: str) -> None:
        """List them, open one by its name, or make one (``new NAME``)."""
        console, backend, run = self.console, self.backend, self.runner.run
        word, _, name = rest.partition(" ")
        found = run(backend.orchestrators())
        named = next((o for o in found if o["name"].casefold() == rest.casefold()), None)
        if not rest:
            console.info("\n".join(orchestrator_lines(found)) or t("sessions.no_orchestrators"))
            return
        if named is None and word == "new" and name.strip():
            session = run(backend.create_orchestrator(name.strip()))
            said = t("sessions.orchestrator_made", name=session.title, id=session.id)
        elif named is None:
            console.error(t("sessions.no_orchestrator", name=rest))
            return
        else:
            opened = run(backend.find_session(named["id"]))
            if opened is None:
                console.error(t("cli.session_not_found", ref=rest))
                return
            session = opened
            count = run(backend.message_count(session.id))
            said = t("cli.resumed", title=session.title, count=count)
        with contextlib.suppress(Exception):
            run(backend.discard_if_empty(self.session.id))
        self._switch(session)
        console.notice(said)

    def _command(self, command: commands.Command | None, word: str, rest: str) -> None:
        console, backend, run = self.console, self.backend, self.runner.run
        name = command.name if command else ""
        if name == "/help":
            console.info(commands.help_text())
        elif name == "/new":
            with contextlib.suppress(Exception):
                run(backend.discard_if_empty(self.session.id))
            agent = None if self.session.profile in ("", "default") else self.session.profile
            self._switch(run(backend.create_session(self.session.model, str(Path.cwd()), agent)))
            console.notice(t("cli.new_session", session=self.session.id))
        elif name == "/model":
            if rest:
                self._switch(run(backend.set_model(self.session.id, rest)))
                console.notice(t("cli.model_set", model=rest))
            else:
                console.info(t("cli.model_is", model=self.session.model))
        elif name == "/effort":
            self._effort(rest.strip().lower())
        elif name == "/agent":
            self._agent(rest.strip())
        elif name == "/orchestrator":
            self._orchestrator(" ".join(rest.split()))
        elif name == "/resume":
            if not rest:
                console.info(self._sessions_text())
                return
            found = run(backend.find_session(rest))
            if found is None:
                console.error(t("cli.session_not_found", ref=rest))
                return
            self._switch(found)
            count = run(backend.message_count(found.id))
            console.notice(t("cli.resumed", title=found.title, count=count))
        elif name == "/fork":
            word = rest.strip()
            if word and not word.isdigit():
                console.error(t("cli.fork_back"))
                return
            original = self.session
            forked = run(backend.fork(original.id, int(word or 0)))
            if forked is None:
                console.error(t("cli.fork_none"))
                return
            self._switch(forked)
            count = run(backend.message_count(forked.id))
            console.notice(
                t(
                    "cli.forked",
                    session=forked.id,
                    title=forked.title,
                    count=count,
                    original=original.id,
                )
            )
        elif name == "/compress":
            result = run(backend.compact(self.session.id))
            if result is None:
                console.notice(t("cli.nothing_to_compact"))
            else:
                console.notice(compaction_line(result))
                if console.styled:
                    self._sync_session()
        elif name == "/usage":
            in_session, in_week, since = run(backend.usage(self.session.id))
            start = datetime.fromtimestamp(since).strftime("%d.%m")
            lines = [
                t("usage.session", line=usage_line(in_session)),
                t("usage.week", start=start, line=usage_line(in_week)),
            ]
            plan, grok = run(backend.plans())
            if plan:
                lines.append(plan_text(plan))
            if grok and grok.get("windows"):
                lines.append(plan_text(grok, "usage.grok_plan"))
            console.info("\n".join(lines))
        elif name == "/sessions":
            console.info(self._sessions_text())
        elif name == "/memory-view":
            self._memory_view()
        elif name == "/processes":
            self._processes(rest)
        elif name == "/trust":
            console.info(trust_text(run(backend.trust(self.session.id))))
        elif name == "/vault":
            self._vault(rest.strip().lower())
        elif name == "/artifacts":
            try:
                found = run(backend.artifacts(self.session.id))
            except Exception as exc:
                console.error(str(exc))
                return
            console.info(artifacts_text(found, t("artifacts.none_session")))
        elif name == "/computer":
            action = rest.strip().lower()
            try:
                state = run(backend.computer_call(action))
            except Exception as exc:
                console.error(str(exc))
                return
            console.info(computer_text(state))
        else:
            console.error(t("cli.unknown_command", command=word))
