"""Tool definitions, the registry the agent loop reads, and input validation.

The system prompt never carries tool bodies. A tool is its name, a short description and a JSON
schema; the work happens in ``run`` when the model calls it.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_OUTPUT_CHARS = 30_000


@dataclass
class ToolContext:
    """What a tool may know about its surroundings."""

    cwd: Path
    web: dict[str, Any] = field(default_factory=dict)
    http_transport: Any = None  # tests inject a mock transport here
    session_id: str = ""  # the session the call belongs to (the todo tool keeps its list there)
    store: Any = None  # the gary.store.Store of that session
    # Set by the agent loop for each call: a tool that waits (clarify, delegate) sends events to
    # the turn through ``emit`` while it runs.
    emit: Callable[[Any], None] | None = None
    interactive: bool = True  # someone can answer a question or an approval in this turn
    processes: Any = None  # the gary.processes.ProcessRegistry of this Gary
    agent: Any = None  # the gary.agent.loop.Agent running the turn (delegate builds children)
    call_id: str = ""  # the tool call being run
    # Shared by every call of one turn (a copy made with dataclasses.replace keeps the same
    # dict): "tainted" once outside content is in the turn (gary.trust).
    state: dict[str, Any] = field(default_factory=dict)
    # Set by the agent loop for a tool with ``confirm``: the owner said yes to this very call on
    # its approval card. Such a tool changes nothing without it.
    approved: bool = False

    def send(self, event: Any) -> None:
        if self.emit is not None:
            self.emit(event)


@dataclass(frozen=True)
class ToolResult:
    output: str
    is_error: bool = False
    # For a client, never for the model: the memories memory_recall found (see ToolFinished)
    memory: dict[str, Any] | None = None
    # Where outside content in ``output`` came from (a URL, an MCP tool, an attached file). Set,
    # the model gets the output inside a data block (gary.trust.untrusted); None for Gary's own
    # text and the workspace tools.
    source: str | None = None
    # Files the model sees with the result (reference blocks of this session's uploads, such as
    # a computer screenshot); they sit inside the result's data block.
    attachments: list[dict[str, Any]] | None = None
    # A tool that checked a step itself (the computer): the trust check's note for the row.
    trust: dict[str, Any] | None = None
    # The artifact tool made or changed one: ``{id, version, title, kind, language, action}``
    # for a client to open it at once (see ToolFinished). Not part of what the model sees.
    artifact: dict[str, Any] | None = None


ToolRun = Callable[[dict[str, Any], ToolContext], Awaitable[ToolResult]]


def in_thread(fn: Callable[[dict[str, Any], ToolContext], ToolResult]) -> ToolRun:
    """Wrap blocking work (file and directory access) so it does not stall the event loop."""

    async def run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return await asyncio.to_thread(fn, args, ctx)

    return run


def _default_summary(args: dict[str, Any]) -> str:
    return json.dumps(args, ensure_ascii=False)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    run: ToolRun
    # One line shown to the user for each call, and the text approval rules are matched against.
    summarize: Callable[[dict[str, Any]], str] = _default_summary
    # True for a tool that only reads, or a function of the call's input that says whether this
    # call only reads (mcp_call asks the MCP tool's readOnlyHint). Calls that only read may run
    # at the same time as other such calls in one answer.
    read_only: bool | Callable[[dict[str, Any]], bool] = False
    # For a call that must always have the owner's yes (the jobs tool's changes): the reason
    # shown on its approval card, or None when this call needs none. Such a call asks whatever
    # the approval mode or the trust check say, and is blocked when nobody can answer
    # (docs/design/security.md).
    confirm: Callable[[dict[str, Any], ToolContext], str | None] | None = None

    def reads_only(self, args: dict[str, Any]) -> bool:
        if callable(self.read_only):
            try:
                return bool(self.read_only(args))
            except Exception:  # a broken check means: run it on its own
                return False
        return bool(self.read_only)

    def spec(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool '{tool.name}' is already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def tools(self) -> list[Tool]:
        return list(self._tools.values())

    def specs(self) -> list[dict[str, Any]]:
        """Tool definitions in a fixed order, so the cached prompt prefix stays byte-identical."""
        return [self._tools[name].spec() for name in sorted(self._tools)]


_JSON_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
}


def validate_input(schema: dict[str, Any], value: Any) -> str | None:
    """Check tool input against the flat object schemas the built-in tools use.

    Returns a description of the first problem, or None when the input is fine. The API does not
    validate streamed tool input for us, so nothing runs before this passes.
    """
    if not isinstance(value, dict):
        return "input must be a JSON object"
    properties: dict[str, Any] = schema.get("properties", {})
    for name in schema.get("required", []):
        if name not in value:
            return f"missing required field '{name}'"
    for name, item in value.items():
        spec = properties.get(name)
        if spec is None:
            if schema.get("additionalProperties", False) is False and properties:
                return f"unknown field '{name}'"
            continue
        kind = spec.get("type") if isinstance(spec, dict) else None
        expected = _JSON_TYPES.get(kind) if isinstance(kind, str) else None
        if expected is None:
            continue
        if isinstance(item, bool) and bool not in expected:
            return f"field '{name}' must be of type {spec['type']}"
        if not isinstance(item, expected):
            return f"field '{name}' must be of type {spec['type']}"
        if "enum" in spec and item not in spec["enum"]:
            return f"field '{name}' must be one of {spec['enum']}"
    return None


def truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    """Keep the start and the end of long output, since errors tend to sit at the end."""
    if len(text) <= limit:
        return text
    half = limit // 2
    dropped = len(text) - 2 * half
    return f"{text[:half]}\n\n[... {dropped} characters left out ...]\n\n{text[-half:]}"


def resolve_path(raw: str, ctx: ToolContext) -> Path:
    path = Path(raw).expanduser()
    return path if path.is_absolute() else ctx.cwd / path
