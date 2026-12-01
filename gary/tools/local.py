"""An agent's own tools, from ``[agents.<id>.local_tools.<name>]``.

Two kinds, both owner-written config the model can't change (the sandbox keeps ``config.toml``
read-only):

- ``url``: one HTTP endpoint on this machine. The url is checked at config load and again for
  every call: http on the loopback interface only, ``{placeholders}`` filled from the call's input
  in the path alone (quoted, so an argument can't reach another host), and no redirects followed.
  The rest of the input is the JSON body (POST/PUT/PATCH) or the query (GET/DELETE). The response
  body is the result.
- ``script``: a file in the scripts folder, run like a job's script (in the terminal sandbox, its
  time limit, Gary's ``.env`` names left out), with the call's input as JSON in ``GARY_TOOL_ARGS``.
  Its stdout is the result.

Useful for a small agent with a few fixed abilities, say a voice assistant whose alarm and
light tools are endpoints of a service on 127.0.0.1, and whose weather tool is a script.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx2

from gary.config import LOOPBACK_HOSTS, Config, LocalTool
from gary.tools.base import Tool, ToolContext, ToolResult, truncate

OUTPUT_MAX = 8_000
_HOLE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_BODY_METHODS = ("POST", "PUT", "PATCH")


def build(spec: LocalTool, config: Config) -> Tool:
    """The Tool for one local tool of an agent in this Gary."""

    async def run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if spec.url:
            return await call_http(spec, args, ctx)
        return await call_script(spec, args, config)

    return Tool(
        name=spec.name,
        description=spec.description,
        input_schema=spec.parameters,
        run=run,
        summarize=lambda args: json.dumps(args, ensure_ascii=False),
        read_only=spec.read_only,
    )


def fill_url(template: str, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The url with its path holes filled, and the arguments that are left over."""
    rest = dict(args)
    parts = urlsplit(template)

    def hole(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in rest or rest[key] in (None, ""):
            raise ValueError(f"'{key}' is missing")
        return quote(str(rest.pop(key)), safe="")

    path = _HOLE.sub(hole, parts.path)
    url = parts._replace(path=path).geturl()
    if urlsplit(url).hostname not in LOOPBACK_HOSTS or urlsplit(url).scheme != "http":
        raise ValueError("a local tool only reaches this machine")
    return url, rest


def _token(path: str) -> str:
    if not path:
        return ""
    return Path(os.path.expanduser(path)).read_text(encoding="utf-8").strip()


async def call_http(spec: LocalTool, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    try:
        url, rest = fill_url(spec.url, args)
    except ValueError as exc:
        return ToolResult(f"{spec.name}: {exc}", True)
    headers = {"Accept": "application/json"}
    try:
        token = _token(spec.token_file)
    except OSError as exc:
        return ToolResult(f"{spec.name}: can't read its token file ({exc.strerror})", True)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = {k: v for k, v in rest.items() if v is not None}
    request: dict[str, Any] = {"headers": headers}
    if spec.method in _BODY_METHODS:
        request["json"] = body
    elif body:
        request["params"] = {k: str(v) for k, v in body.items()}
    try:
        async with httpx2.AsyncClient(
            timeout=spec.timeout,
            follow_redirects=False,
            trust_env=False,  # never through a proxy: this is the machine itself
            transport=ctx.http_transport,
        ) as client:
            response = await client.request(spec.method, url, **request)
    except httpx2.HTTPError as exc:
        return ToolResult(f"{spec.name}: no answer from {_where(url)} ({type(exc).__name__})", True)
    text = _clean(response.text, token)
    if response.status_code >= 400:
        return ToolResult(f"{spec.name}: HTTP {response.status_code}: {_detail(text)}", True)
    return ToolResult(truncate(text or "(empty answer)", OUTPUT_MAX))


async def call_script(spec: LocalTool, args: dict[str, Any], config: Config) -> ToolResult:
    from gary import sandbox
    from gary.jobs import scripts

    try:
        path = scripts.resolve(config.home, spec.script)
    except scripts.ScriptError as exc:
        return ToolResult(f"{spec.name}: {exc}", True)
    on, home, protect = sandbox.settings(config)
    result = await scripts.run(
        path,
        home=home,
        timeout=spec.timeout,
        sandbox_on=on,
        protect=protect,
        env={"GARY_TOOL_ARGS": json.dumps(args, ensure_ascii=False), "GARY_TOOL": spec.name},
    )
    if not result.ok:
        return ToolResult(f"{spec.name}: {truncate(result.output, OUTPUT_MAX)}", True)
    return ToolResult(truncate(result.output or "(no output)", OUTPUT_MAX))


def _where(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.hostname}:{parts.port}" if parts.port else str(parts.hostname)


def _clean(text: str, token: str) -> str:
    text = text.strip()
    return text.replace(token, "***") if token and len(token) >= 8 else text


def _detail(text: str) -> str:
    try:
        data = json.loads(text)
    except ValueError:
        return truncate(text, 500) or "no detail"
    if isinstance(data, dict) and data.get("detail"):
        return str(data["detail"])[:500]
    return truncate(text, 500)
