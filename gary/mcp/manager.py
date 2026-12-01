"""All configured MCP servers behind two tools.

The system prompt only carries an index: one line per MCP tool. The model asks ``mcp_describe``
for the parameters of the tools it wants and runs them with ``mcp_call``. That keeps the prompt
short however many servers are connected, and the tool list sent to the model stays the same
when a server is added or is down.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from gary.config import McpServerConfig
from gary.mcp.client import McpClient, McpError
from gary.tools.base import Tool, ToolContext, ToolResult, validate_input

CONNECT_TIMEOUT = 15.0
# How long a chat waits for a server when it starts. A server that is switched off must not hold
# up every start; it gets the full timeout when its tools are asked for later.
STARTUP_TIMEOUT = 4.0
# A server that did not answer at a start is skipped at the next starts for this long, so a laptop
# that is switched off does not cost every `gary -p` the full wait. Its tools are still tried with
# the full timeout when the model asks for them, and the first answer clears the mark.
SKIP_DOWN_SECONDS = 600
DOWN_FILE = "mcp-down.json"
ONE_LINE_CHARS = 110


def one_line(description: str) -> str:
    """The first sentence of a description, short enough for an index."""
    text = " ".join((description or "").split())
    for stop in (". ", "\n"):
        if stop in text:
            text = text.split(stop, 1)[0] + "."
            break
    return text if len(text) <= ONE_LINE_CHARS else text[: ONE_LINE_CHARS - 3].rstrip() + "..."


class McpManager:
    def __init__(
        self,
        servers: dict[str, McpServerConfig],
        *,
        http_transports: dict[str, Any] | None = None,
        state_dir: Path | None = None,
    ) -> None:
        transports = http_transports or {}
        self.clients = {
            name: McpClient(config, http_transport=transports.get(name))
            for name, config in sorted(servers.items())
            if config.enabled
        }
        self.tools: dict[str, dict[str, dict[str, Any]]] = {}
        self.errors: dict[str, str] = {}
        # Where servers that were down are remembered. None (the default) remembers nothing.
        self.down_file = state_dir / DOWN_FILE if state_dir else None

    async def _load(self, name: str, budget: float = CONNECT_TIMEOUT) -> None:
        client = self.clients[name]
        try:
            async with asyncio.timeout(budget):
                await client.connect()
                listed = await client.list_tools()
        except (McpError, TimeoutError) as exc:
            self.errors[name] = (
                f"no answer within {budget:g} s" if isinstance(exc, TimeoutError) else str(exc)
            ) or type(exc).__name__
            self.tools.pop(name, None)
            await client.aclose()
            return
        self.errors.pop(name, None)
        self.tools[name] = {tool["name"]: tool for tool in listed if tool.get("name")}
        self._mark_down(name, False)

    async def start(self) -> None:
        """Connect to every server at once. One that fails is noted and does not stop the rest.

        Servers that were down at a recent start are not waited for; see SKIP_DOWN_SECONDS.
        """
        down = self._read_down()
        now = time.time()
        skipped = {n for n in self.clients if now - down.get(n, 0) < SKIP_DOWN_SECONDS}
        for name in skipped:
            self.errors[name] = "down at a recent start, tried again when its tools are needed"
        await asyncio.gather(
            *(self._load(name, STARTUP_TIMEOUT) for name in self.clients if name not in skipped)
        )
        for name in self.clients:
            if name in self.errors and name not in skipped:
                self._mark_down(name, True)

    def _read_down(self) -> dict[str, float]:
        if self.down_file is None:
            return {}
        try:
            data = json.loads(self.down_file.read_text())
        except (OSError, ValueError):
            return {}
        return {k: float(v) for k, v in data.items() if isinstance(v, int | float)}

    def _mark_down(self, name: str, down: bool) -> None:
        if self.down_file is None:
            return
        marks = self._read_down()
        if down:
            marks[name] = time.time()
        elif marks.pop(name, None) is None:
            return
        try:
            self.down_file.parent.mkdir(parents=True, exist_ok=True)
            self.down_file.write_text(json.dumps(marks))
        except OSError:
            pass  # only a speed-up; without the file every start waits as before

    async def aclose(self) -> None:
        await asyncio.gather(
            *(client.aclose() for client in self.clients.values()), return_exceptions=True
        )

    # what the model sees ---------------------------------------------------------------------

    def index(self) -> str:
        lines = []
        for server in sorted(self.tools):
            for name in sorted(self.tools[server]):
                summary = one_line(self.tools[server][name].get("description", ""))
                lines.append(f"- {server}/{name}: {summary}" if summary else f"- {server}/{name}")
        for server in sorted(self.errors):
            lines.append(f"- {server}: not reachable right now ({self.errors[server][:80]})")
        return "\n".join(lines)

    def prompt_section(self) -> str:
        if not self.clients:
            return ""
        return (
            "## MCP tools\n"
            "These tools live on MCP servers. Get the parameters with mcp_describe before the "
            "first use of a tool, then run it with mcp_call.\n" + (self.index() or "- (none)")
        )

    def _find(self, ref: str) -> tuple[str, dict[str, Any]] | str:
        server, _, name = ref.partition("/")
        if server not in self.clients:
            known = ", ".join(self.clients) or "none"
            return f"Unknown MCP server '{server}'. Servers: {known}."
        if server in self.errors and server not in self.tools:
            return f"MCP server '{server}' is not reachable: {self.errors[server]}"
        tool = self.tools.get(server, {}).get(name)
        if tool is None:
            known = ", ".join(sorted(self.tools.get(server, {}))) or "none"
            return f"Server '{server}' has no tool '{name}'. Its tools: {known}."
        return server, tool

    async def _describe(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        wanted = args.get("tools") or []
        for server in [name for name in self.clients if name in self.errors]:
            await self._load(server)  # give servers that were down another chance
        if not wanted:
            return ToolResult(self.index() or "No MCP tools are available.")
        parts, failed = [], False
        for ref in wanted:
            found = self._find(str(ref))
            if isinstance(found, str):
                parts.append(found)
                failed = True
                continue
            _, tool = found
            schema = json.dumps(tool.get("inputSchema") or {"type": "object"}, ensure_ascii=False)
            parts.append(
                f"### {ref}\n{tool.get('description', '').strip()}\nInput schema: {schema}"
            )
        # the servers' own descriptions: data, like their results
        return ToolResult(
            "\n\n".join(parts),
            is_error=failed and len(wanted) == 1,
            source="mcp_describe " + ", ".join(str(ref) for ref in wanted),
        )

    async def _call(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        ref = str(args["tool"])
        arguments = args.get("arguments") or {}
        found = self._find(ref)
        if isinstance(found, str):
            return ToolResult(found, is_error=True)
        server, tool = found
        schema = tool.get("inputSchema") or {}
        # MCP schemas allow extra fields unless they say otherwise.
        lenient = {**schema, "additionalProperties": schema.get("additionalProperties", True)}
        problem = validate_input(lenient, arguments)
        if problem:
            return ToolResult(
                f"Invalid arguments for {ref}: {problem}.\n"
                f"Input schema: {json.dumps(schema, ensure_ascii=False)}",
                is_error=True,
            )
        try:
            result = await self.clients[server].call_tool(tool["name"], arguments)
        except McpError as exc:
            # the error text can carry what the server sent: data too
            return ToolResult(
                f"MCP server '{server}' failed: {exc}", is_error=True, source=f"MCP {ref}"
            )
        return ToolResult(result.text, is_error=result.is_error, source=f"MCP {ref}")

    def _reads_only(self, args: dict[str, Any]) -> bool:
        """Whether an mcp_call only reads: the server marks the tool ``readOnlyHint`` in its
        annotations. Such calls may run at the same time as other reads."""
        found = self._find(str(args.get("tool", "")))
        if isinstance(found, str):
            return False
        annotations = found[1].get("annotations") or {}
        return isinstance(annotations, dict) and annotations.get("readOnlyHint") is True

    def gary_tools(self) -> list[Tool]:
        """The two tools, present whenever a server is configured, even if it is down."""
        if not self.clients:
            return []
        return [
            Tool(
                name="mcp_describe",
                description=(
                    "Get the full description and input schema of MCP tools, named server/tool. "
                    "With an empty list it returns the current index of all MCP tools."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "tools": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Names such as 'codemagic/list_builds'.",
                        }
                    },
                    "required": ["tools"],
                    "additionalProperties": False,
                },
                run=self._describe,
                summarize=lambda args: ", ".join(str(t) for t in args.get("tools") or []),
                read_only=True,  # it reads the servers' own docs: never a side effect
            ),
            Tool(
                name="mcp_call",
                description="Run an MCP tool, named server/tool, with its arguments as an object.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "tool": {"type": "string", "description": "server/tool"},
                        "arguments": {"type": "object", "description": "The tool's own input."},
                    },
                    "required": ["tool"],
                    "additionalProperties": False,
                },
                run=self._call,
                read_only=self._reads_only,
                # Approval rules are matched against this line, e.g. '^codemagic/start_build'.
                summarize=lambda args: (
                    f"{args.get('tool', '')} "
                    f"{json.dumps(args.get('arguments') or {}, ensure_ascii=False)}"
                ),
            ),
        ]
