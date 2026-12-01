"""A small MCP client: JSON-RPC over Streamable HTTP or over a child process's stdio.

It covers what an agent needs from a server: the initialize handshake, listing tools and calling
them. Requests the server sends to the client (sampling, elicitation) are answered with "method
not found", and notifications are ignored.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import sys
from dataclasses import dataclass
from typing import Any

import httpx2

from gary import __version__
from gary.config import McpServerConfig
from gary.net import tls_options

PROTOCOL_VERSION = "2025-06-18"
STDIO_LINE_LIMIT = 32 * 1024 * 1024  # one tool result can be a single very long line


class McpError(Exception):
    """The server could not be reached, or it answered with an error."""


class _SessionExpired(McpError):
    pass


@dataclass(frozen=True)
class McpToolResult:
    text: str
    is_error: bool = False


def _unwrap(message: dict[str, Any]) -> Any:
    if "error" in message:
        error = message["error"] or {}
        raise McpError(str(error.get("message") or error))
    return message.get("result")


class _HttpTransport:
    def __init__(self, config: McpServerConfig, transport: Any = None) -> None:
        self._url = config.url or ""
        self._client = httpx2.AsyncClient(
            headers={**config.headers, "Accept": "application/json, text/event-stream"},
            timeout=httpx2.Timeout(config.timeout, connect=10.0),
            **tls_options(config.url),
            transport=transport,
        )
        self._next_id = 0
        self.session_id: str | None = None
        self.protocol_version: str | None = None

    async def start(self) -> None:
        pass

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.protocol_version:
            headers["MCP-Protocol-Version"] = self.protocol_version
        return headers

    async def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._next_id += 1
        request_id = self._next_id
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        try:
            async with self._client.stream(
                "POST", self._url, json=payload, headers=self._headers()
            ) as response:
                if response.status_code == 404 and self.session_id:
                    raise _SessionExpired("the server no longer knows this session")
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace").strip()
                    raise McpError(f"HTTP {response.status_code}: {body[:300]}")
                session_id = response.headers.get("mcp-session-id")
                if session_id:
                    self.session_id = session_id
                if "text/event-stream" in response.headers.get("content-type", ""):
                    return await self._read_sse(response, request_id)
                body = json.loads(await response.aread())
        except httpx2.HTTPError as exc:
            raise McpError(f"{type(exc).__name__}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise McpError(f"the server sent something that is not JSON: {exc}") from exc

        for message in body if isinstance(body, list) else [body]:
            if isinstance(message, dict) and message.get("id") == request_id:
                return _unwrap(message)
        raise McpError("the server answered without a response to the request")

    @staticmethod
    async def _read_sse(response: httpx2.Response, request_id: int) -> Any:
        data: list[str] = []
        async for line in response.aiter_lines():
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
                continue
            if line.strip() or not data:
                continue
            raw, data = "\n".join(data), []
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if (
                isinstance(message, dict)
                and message.get("id") == request_id
                and ("result" in message or "error" in message)
            ):
                return _unwrap(message)
        raise McpError("the stream ended before the server answered")

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        try:
            response = await self._client.post(self._url, json=payload, headers=self._headers())
        except httpx2.HTTPError as exc:
            raise McpError(f"{type(exc).__name__}: {exc}") from exc
        if response.status_code >= 400:
            raise McpError(f"HTTP {response.status_code} on {method}")

    async def aclose(self) -> None:
        await self._client.aclose()


class _StdioTransport:
    def __init__(self, config: McpServerConfig) -> None:
        self._config = config
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 0
        self._write_lock = asyncio.Lock()
        self.protocol_version: str | None = None

    async def start(self) -> None:
        command = self._config.command or ""
        kwargs: dict[str, Any] = {}
        if sys.platform != "win32":
            kwargs["start_new_session"] = True  # Ctrl+C in the chat must not kill the server
        try:
            self._proc = await asyncio.create_subprocess_exec(
                shutil.which(command) or command,
                *self._config.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env={**os.environ, **self._config.env},
                limit=STDIO_LINE_LIMIT,
                **kwargs,
            )
        except OSError as exc:
            raise McpError(f"could not start '{command}': {exc}") from exc
        self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        try:
            while line := await self._proc.stdout.readline():
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue  # servers sometimes print a banner on stdout
                if not isinstance(message, dict):
                    continue
                if "method" in message:
                    if "id" in message:  # a request to us: answer so the server does not hang
                        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
                        if message["method"] == "ping":
                            reply["result"] = {}
                        else:
                            reply["error"] = {"code": -32601, "message": "Method not found"}
                        await self._send(reply)
                    continue
                future = self._pending.pop(message.get("id"), None)  # type: ignore[arg-type]
                if future is not None and not future.done():
                    future.set_result(message)
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(McpError("the server process ended"))
            self._pending.clear()

    async def _send(self, payload: dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None or self._proc.returncode is not None:
            raise McpError("the server process is not running")
        async with self._write_lock:
            try:
                self._proc.stdin.write(json.dumps(payload).encode() + b"\n")
                await self._proc.stdin.drain()
            except (BrokenPipeError, ConnectionError) as exc:
                raise McpError("the server process closed its input") from exc

    async def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._next_id += 1
        request_id = self._next_id
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            await self._send(payload)
            message = await asyncio.wait_for(future, self._config.timeout)
        except TimeoutError as exc:
            raise McpError(f"no answer to {method} within {self._config.timeout:g} s") from exc
        finally:
            self._pending.pop(request_id, None)
        return _unwrap(message)

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        await self._send(payload)

    async def aclose(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.returncode is None:
            if proc.stdin is not None:
                with contextlib.suppress(Exception):
                    proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 2)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(proc.wait(), 2)
        if self._reader is not None:
            self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reader
            self._reader = None


def render_result(result: dict[str, Any]) -> McpToolResult:
    """A tool result as text. Images and other binary content are named, not included."""
    parts: list[str] = []
    for item in result.get("content") or []:
        kind = item.get("type")
        if kind == "text":
            parts.append(item.get("text", ""))
        elif kind == "resource":
            resource = item.get("resource") or {}
            parts.append(resource.get("text") or f"[resource {resource.get('uri', '')}]")
        elif kind == "resource_link":
            parts.append(f"[resource {item.get('uri', '')}]")
        else:
            size = len(item.get("data", ""))
            parts.append(f"[{kind}: {item.get('mimeType', 'unknown type')}, {size} bytes left out]")
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return McpToolResult("\n".join(parts) or "[no output]", bool(result.get("isError")))


class McpClient:
    def __init__(self, config: McpServerConfig, *, http_transport: Any = None) -> None:
        self.config = config
        self._http_transport = http_transport
        self._transport: _HttpTransport | _StdioTransport | None = None

    @property
    def connected(self) -> bool:
        return self._transport is not None

    async def connect(self) -> None:
        await self.aclose()
        transport: _HttpTransport | _StdioTransport
        if self.config.url:
            transport = _HttpTransport(self.config, self._http_transport)
        else:
            transport = _StdioTransport(self.config)
        try:
            await transport.start()
            result = await transport.request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "gary", "version": __version__},
                },
            )
            transport.protocol_version = (result or {}).get("protocolVersion") or PROTOCOL_VERSION
            await transport.notify("notifications/initialized")
        except BaseException:
            await transport.aclose()
            raise
        self._transport = transport

    async def _request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        if self._transport is None:
            await self.connect()
        assert self._transport is not None
        try:
            return await self._transport.request(method, params)
        except _SessionExpired:
            await self.connect()  # the server was restarted: start a new session and try once more
            assert self._transport is not None
            return await self._transport.request(method, params)

    async def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(100):
            result = await self._request("tools/list", {"cursor": cursor} if cursor else {})
            tools += (result or {}).get("tools") or []
            cursor = (result or {}).get("nextCursor")
            if not cursor:
                break
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> McpToolResult:
        result = await self._request("tools/call", {"name": name, "arguments": arguments})
        return render_result(result or {})

    async def aclose(self) -> None:
        transport, self._transport = self._transport, None
        if transport is not None:
            await transport.aclose()
