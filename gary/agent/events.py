"""Everything a frontend can observe during one turn.

The CLI prints these, and ``gary serve`` will send the same objects over SSE, so the terminal,
desktop and phone all see one event stream.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from dataclasses import fields as dataclass_fields
from typing import Any

from gary.providers.base import Usage


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolStarted:
    id: str
    name: str
    summary: str


@dataclass(frozen=True)
class ToolWriting:
    """The model has begun writing a call to ``name`` (its input is still streaming). Sent for
    tools whose input is long enough to be worth showing early: today only ``artifact``, so a
    client can show its card as "writing…" while the content streams."""

    id: str
    name: str


@dataclass
class ApprovalNeeded:
    """A tool call is waiting. Call ``resolve`` and keep reading events."""

    id: str
    name: str
    summary: str
    reason: str
    # Set when a subagent asks: its name, and its session id.
    child: str = ""
    child_id: str = ""
    # Set when the trust check asked: its one-line reason ("You didn't name this recipient").
    trust_reason: str = ""
    _future: asyncio.Future[bool] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._future = asyncio.get_running_loop().create_future()

    def resolve(self, approved: bool) -> None:
        if not self._future.done():
            self._future.set_result(approved)

    @property
    def pending(self) -> bool:
        return not self._future.done()

    def on_answer(self, callback: object) -> None:
        self._future.add_done_callback(callback)  # type: ignore[arg-type]

    async def wait(self) -> bool:
        return await self._future


@dataclass(frozen=True)
class ToolWaiting:
    """A tool call waits for a yes somewhere else than here: at the PC it would run on
    (``where``, its name), which asks for the reason ``why``. The call goes on, or ends, with its
    ``tool_finished``."""

    id: str
    where: str
    why: str = ""


@dataclass
class ClarifyNeeded:
    """The model asks the user a question (the ``clarify`` tool). Call ``resolve`` with the
    answer, or with None when nobody can answer; the tool then tells the model to decide."""

    id: str
    question: str
    choices: list[str] = field(default_factory=list)
    _future: asyncio.Future[str | None] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._future = asyncio.get_running_loop().create_future()

    def resolve(self, answer: str | None) -> None:
        if not self._future.done():
            self._future.set_result(answer)

    @property
    def pending(self) -> bool:
        return not self._future.done()

    async def wait(self) -> str | None:
        return await self._future


@dataclass
class SecretNeeded:
    """The server needs a value from the owner that the model must never see: the Vault's
    passphrase, a card's security code, a one-time code from the owner's phone, a password that
    isn't in the Vault. Call ``resolve`` with the value, or None to cancel. The value goes to
    the server only: it is never in an event, a transcript or a log ("Security code entered").
    """

    id: str
    kind: str  # passphrase | cvc | otp | password
    prompt: str
    item: str = ""  # the Vault item it is for, by name
    origin: str = ""  # the website it is for
    _future: asyncio.Future[str | None] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._future = asyncio.get_running_loop().create_future()

    def resolve(self, value: str | None) -> None:
        if not self._future.done():
            self._future.set_result(value)

    @property
    def pending(self) -> bool:
        return not self._future.done()

    async def wait(self) -> str | None:
        return await self._future


@dataclass(frozen=True)
class SecretDone:
    """A secret request ended: ``outcome`` is entered, cancelled or timeout. Never the value."""

    id: str
    outcome: str


@dataclass(frozen=True)
class ComputerState:
    """Gary's computer is in use in this turn (the chat shows its live view), or the owner
    took it over or gave it back."""

    state: str  # running | stopped
    owner_control: bool = False
    url: str = ""


@dataclass(frozen=True)
class SubagentStarted:
    """The ``delegate`` call ``call_id`` started a child agent in session ``child_id``."""

    call_id: str
    child_id: str
    name: str
    goal: str
    model: str


@dataclass(frozen=True)
class SubagentUpdate:
    """What a child does now: its current tool call, or ``writing``."""

    child_id: str
    doing: str


@dataclass(frozen=True)
class SubagentFinished:
    """A child ended: ``state`` is done, failed, timeout or stopped."""

    child_id: str
    state: str
    seconds: float
    steps: int
    error: str = ""


@dataclass(frozen=True)
class SubagentsReported:
    """The subagents of one delegate call that ran in the background are all done (or a
    restart cut them off: ``interrupted``): their reports start this turn (a delegate turn).
    ``children``: ``{child_id, name, state}`` of each, in order."""

    call_id: str
    children: list[dict[str, Any]]
    interrupted: bool = False


@dataclass(frozen=True)
class JobsReported:
    """Jobs that deliver to the orchestrator have run, and their results start this turn (a job
    turn). ``jobs``: ``{job, run, status, text}`` of each; ``text`` is its line in the chat."""

    jobs: list[dict[str, Any]]


@dataclass(frozen=True)
class SessionsReported:
    """Sessions the orchestrator made have news (gary/orchestration.py): a turn there ended, one
    waits on the owner, or a restart cut one off. Their answers start this turn in the
    orchestrator. ``sessions``: ``{session, title, agent, kind, state, by, text}`` of each,
    where ``kind`` is ended, waits or restarted, ``by`` who wrote the message the turn answered
    (orchestrator, owner, gary) and ``text`` the answer as one short line. Stored too, in
    ``meta.sessions_reported`` of the turn's message."""

    sessions: list[dict[str, Any]]


@dataclass(frozen=True)
class FromOrchestrator:
    """The first event of a turn the orchestrator started in one of its sessions: what it wrote
    there (``text``) and the name it writes under (``name``, Gary's)."""

    name: str
    text: str


@dataclass(frozen=True)
class SkillChanged:
    """``skill_manage`` created or changed a skill (``action`` create, patch or write_file)."""

    name: str
    action: str
    file: str


@dataclass(frozen=True)
class SkillLoaded:
    """The message started with ``/name`` and that skill was put before it (gary/skills/slash)."""

    name: str


@dataclass(frozen=True)
class ProcessNote:
    """A background process ended and its note starts this turn (a notify turn)."""

    process_id: str
    command: str
    exit_code: int | None
    tail: str


@dataclass(frozen=True)
class ToolFinished:
    id: str
    name: str
    is_error: bool
    seconds: float
    preview: str
    # memory_recall: the memories it found, so a client can show where they came from
    # (``{bank, ids, memories, tokens}``, see MemoryRecalled). Not part of what the model sees.
    memory: dict[str, Any] | None = None
    # The trust check let this call run: ``{decision, quotes: [{message_id, quote}], ms}``.
    trust: dict[str, Any] | None = None
    # The artifact tool made or changed an artifact: ``{id, version, title, kind, language,
    # action}``, so a client can open it at once.
    artifact: dict[str, Any] | None = None
    # send_file put files in the chat: their reference blocks (``{type: attachment, id, name,
    # media_type, size, kind}``), for a client to draw at once.
    sent: list[dict[str, Any]] | None = None


@dataclass(frozen=True)
class StepStarted:
    """A model step begins on ``model`` (``provider/model``): the model that writes what follows
    until the next ``StepStarted`` or a ``ModelFallback``. A client names it over the answer
    while it streams; the finished message keeps it as ``meta.model``."""

    model: str


@dataclass(frozen=True)
class StepUsage:
    """One model request has finished."""

    usage: Usage
    model: str
    first_token_ms: int | None
    total_ms: int


@dataclass(frozen=True)
class ContextCompacted:
    """The session was compacted. ``summarized`` is False when no usable summary came back and
    pruning tool results, the fallback, was all that happened. ``notice`` (newer servers) says
    why the compaction could not make enough room, when it could not: a client shows it."""

    tokens_before: int
    tokens_after: int
    summarized: bool
    notice: str = ""


@dataclass(frozen=True)
class MemoryRecalled:
    """Recall before the answer has finished. ``outcome`` is ok, timeout, down, error or
    skipped (the recall gate said no search was needed); only ok brought memories into the
    turn.

    ``bank`` is the bank searched, ``ids`` the memories found (best first), ``memories`` each
    one as ``{id, text, kind, when}`` for a client to show, and ``tokens`` an estimate of what
    they added to the message (the compaction code's estimate)."""

    ms: int
    results: int
    outcome: str
    bank: str = ""
    ids: list[str] = field(default_factory=list)
    memories: list[dict[str, Any]] = field(default_factory=list)
    tokens: int = 0
    # The recall gate (API 16): ``skipped`` when it said the message needs no memory (outcome
    # is then ``skipped`` too), and its score whenever it was asked and answered.
    skipped: bool = False
    score: float | None = None


@dataclass(frozen=True)
class Retrying:
    """A model request failed in a way that may pass (overloaded, rate limited, a dropped
    connection) before any text came. The loop waits ``seconds`` and sends it again; this is
    try ``attempt`` of ``attempts`` on ``model``."""

    seconds: float
    attempt: int
    attempts: int
    model: str
    reason: str


@dataclass(frozen=True)
class ModelFallback:
    """``model`` kept failing, so the rest of the turn runs on ``fallback`` (from the
    agent's ``fallback`` list)."""

    model: str
    fallback: str
    reason: str


@dataclass(frozen=True)
class ProjectContext:
    """Project instructions (AGENTS.md, CLAUDE.md) were read into the session: into its
    system prompt at the start (``where`` is ``system``), or into the message when the working
    directory changed (``message``). ``files`` are their paths."""

    files: list[str]
    where: str


@dataclass(frozen=True)
class TodoUpdated:
    """The session's task list after the model wrote it with the ``todo`` tool. Each item is
    ``{content, status}`` with status pending, in_progress or completed."""

    items: list[dict[str, str]]


@dataclass(frozen=True)
class ReviewStarted:
    """Review after build: the turn changed code in these ``files``, and a separate reviewer
    checks the diff (round 1, 2, ...)."""

    round: int
    files: list[str]


@dataclass(frozen=True)
class ReviewFinished:
    """The reviewer's verdict for ``round``: pass or fix, its ``findings`` (each ``{severity,
    file, line, problem, fix}``, severity blocker, should or nit), and ``error`` when the review
    itself failed (then verdict is ``error``). ``fixing``: Gary now runs an automatic turn to
    fix the blocker and should findings."""

    round: int
    verdict: str
    findings: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""
    fixing: bool = False


@dataclass(frozen=True)
class Suggestions:
    """Next steps the model offered with the ``suggest`` tool, sent when the turn ends (the last
    set only). Each is ``{label, prompt, action}``; a client shows them as buttons under the
    last answer."""

    steps: list[dict[str, str]]


@dataclass(frozen=True)
class TurnDone:
    stop_reason: str
    detail: str | None = None


@dataclass(frozen=True)
class TurnError:
    message: str


Event = (
    TextDelta
    | ToolWriting
    | ToolStarted
    | ApprovalNeeded
    | ToolWaiting
    | ToolFinished
    | StepStarted
    | StepUsage
    | ContextCompacted
    | MemoryRecalled
    | Retrying
    | ModelFallback
    | ProjectContext
    | TodoUpdated
    | ClarifyNeeded
    | SecretNeeded
    | SecretDone
    | ComputerState
    | SubagentStarted
    | SubagentUpdate
    | SubagentFinished
    | SubagentsReported
    | JobsReported
    | SessionsReported
    | FromOrchestrator
    | SkillChanged
    | ProcessNote
    | ReviewStarted
    | ReviewFinished
    | Suggestions
    | TurnDone
    | TurnError
)


# On the wire -------------------------------------------------------------------------------
# `gary serve` sends events as JSON objects with a "type", and clients turn them back into the
# classes above, so the terminal prints a remote turn with the same code as a local one.

_WIRE_NAMES: dict[type, str] = {
    TextDelta: "text_delta",
    ToolWriting: "tool_writing",
    ToolStarted: "tool_started",
    ApprovalNeeded: "approval_needed",
    ToolWaiting: "tool_waiting",
    ToolFinished: "tool_finished",
    StepStarted: "step_started",
    StepUsage: "step_usage",
    ContextCompacted: "context_compacted",
    MemoryRecalled: "memory_recalled",
    Retrying: "retrying",
    ModelFallback: "model_fallback",
    ProjectContext: "project_context",
    TodoUpdated: "todo_updated",
    ClarifyNeeded: "clarify_needed",
    SecretNeeded: "secret_needed",
    SecretDone: "secret_done",
    ComputerState: "computer_state",
    SubagentStarted: "subagent_started",
    SubagentUpdate: "subagent_update",
    SubagentFinished: "subagent_finished",
    SubagentsReported: "subagents_reported",
    JobsReported: "jobs_reported",
    SessionsReported: "sessions_reported",
    FromOrchestrator: "from_orchestrator",
    SkillChanged: "skill_changed",
    SkillLoaded: "skill_loaded",
    ProcessNote: "process_note",
    ReviewStarted: "review_started",
    ReviewFinished: "review_finished",
    Suggestions: "suggestions",
    TurnDone: "turn_done",
    TurnError: "turn_error",
}


def to_wire(event: Event) -> dict[str, object]:
    name = _WIRE_NAMES[type(event)]
    if isinstance(event, StepUsage):
        return {
            "type": name,
            "input_tokens": event.usage.input_tokens,
            "output_tokens": event.usage.output_tokens,
            "cache_read_tokens": event.usage.cache_read_tokens,
            "cache_write_tokens": event.usage.cache_write_tokens,
            "model": event.model,
            "first_token_ms": event.first_token_ms,
            "total_ms": event.total_ms,
        }
    if isinstance(event, ApprovalNeeded):
        return {
            "type": name,
            "id": event.id,
            "name": event.name,
            "summary": event.summary,
            "reason": event.reason,
            **({"child": event.child, "child_id": event.child_id} if event.child_id else {}),
            **({"trust_reason": event.trust_reason} if event.trust_reason else {}),
        }
    if isinstance(event, ClarifyNeeded):
        return {
            "type": name,
            "id": event.id,
            "question": event.question,
            "choices": list(event.choices),
        }
    if isinstance(event, SecretNeeded):
        # what is asked for, never a value (there is none in the event)
        return {
            "type": name,
            "id": event.id,
            "kind": event.kind,
            "prompt": event.prompt,
            "item": event.item,
            "origin": event.origin,
            # for a client that can't show the card (the iPhone app, a chat)
            "fallback": "Open Gary on the desktop or the web to continue.",
        }
    if isinstance(event, ToolFinished):
        # most tool calls have no memory, trust check or artifact; their events stay as they were
        return {
            "type": name,
            **{
                k: v
                for k, v in vars(event).items()
                if not (k in ("memory", "trust", "artifact", "sent") and v is None)
            },
        }
    return {"type": name, **{key: value for key, value in vars(event).items()}}


_PLAIN: dict[str, type] = {
    "step_started": StepStarted,
    "tool_writing": ToolWriting,
    "tool_waiting": ToolWaiting,
    "subagent_started": SubagentStarted,
    "subagent_update": SubagentUpdate,
    "subagent_finished": SubagentFinished,
    "subagents_reported": SubagentsReported,
    "jobs_reported": JobsReported,
    "sessions_reported": SessionsReported,
    "from_orchestrator": FromOrchestrator,
    "skill_changed": SkillChanged,
    "skill_loaded": SkillLoaded,
    "process_note": ProcessNote,
    "review_started": ReviewStarted,
    "review_finished": ReviewFinished,
    "suggestions": Suggestions,
}


def _make(cls: type, data: dict[str, Any]) -> Any:
    """``cls`` from the fields it knows. A newer server may add fields to an event; an older
    client then still gets the event, without them."""
    known = {f.name for f in dataclass_fields(cls) if f.init}
    return cls(**{key: value for key, value in data.items() if key in known})


def from_wire(data: dict) -> Event | None:
    """The event a server sent, or None for a type this version does not know."""
    kind = data.get("type")
    fields = {key: value for key, value in data.items() if key != "type"}
    try:
        if kind == "text_delta":
            return _make(TextDelta, fields)
        if kind == "tool_started":
            return _make(ToolStarted, fields)
        if kind == "approval_needed":
            return _make(ApprovalNeeded, fields)
        if kind == "tool_finished":
            return _make(ToolFinished, fields)
        if kind == "step_usage":
            usage = Usage(
                fields["input_tokens"],
                fields["output_tokens"],
                fields["cache_read_tokens"],
                fields["cache_write_tokens"],
            )
            return StepUsage(usage, fields["model"], fields["first_token_ms"], fields["total_ms"])
        if kind == "context_compacted":
            return _make(ContextCompacted, fields)
        if kind == "memory_recalled":
            return _make(MemoryRecalled, fields)
        if kind == "retrying":
            return _make(Retrying, fields)
        if kind == "model_fallback":
            return _make(ModelFallback, fields)
        if kind == "project_context":
            return _make(ProjectContext, fields)
        if kind == "todo_updated":
            return _make(TodoUpdated, fields)
        if kind == "clarify_needed":
            return _make(ClarifyNeeded, fields)
        if kind == "secret_needed":
            return _make(SecretNeeded, fields)
        if kind == "secret_done":
            return _make(SecretDone, fields)
        if kind == "computer_state":
            return _make(ComputerState, fields)
        if kind in _PLAIN:
            return _make(_PLAIN[kind], fields)  # type: ignore[no-any-return]
        if kind == "turn_done":
            return _make(TurnDone, fields)
        if kind == "turn_error":
            return _make(TurnError, fields)
    except (TypeError, KeyError):
        return None
    return None
