from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx2
import pytest

from gary.agent.events import ApprovalNeeded, TurnDone
from gary.config import ConfigError, McpServerConfig, load_config
from gary.mcp.client import McpClient, McpError, render_result
from gary.mcp.manager import McpManager, one_line
from gary.runtime import Runtime
from gary.trust.untrusted import unwrap_for_display
from tests.conftest import FAKE_MODEL, FakeProvider, collect, make_agent, text_turn, tool_turn

FAKE_SERVER = str(Path(__file__).with_name("fake_mcp_server.py"))


def stdio_config(**extra: Any) -> McpServerConfig:
    return McpServerConfig(name="fake", command=sys.executable, args=(FAKE_SERVER,), **extra)


# stdio: a real child process -----------------------------------------------------------------


async def test_stdio_server_handshake_list_and_call():
    client = McpClient(stdio_config(env={"FAKE_MCP_SECRET": "hemmelig"}))
    try:
        await client.connect()
        tools = await client.list_tools()
        assert [tool["name"] for tool in tools] == ["echo", "big", "ask", "env"]

        result = await client.call_tool("echo", {"message": "hei"})
        assert (result.text, result.is_error) == ("echo: hei", False)
        assert (await client.call_tool("env", {})).text == "hemmelig"
        # a single 200 kB line would not fit in asyncio's default buffer
        assert len((await client.call_tool("big", {})).text) == 200_000
        # the server asks the client for something; the client says no, and the call still ends
        assert (await client.call_tool("ask", {})).text == "client said -32601"
        with pytest.raises(McpError, match="Unknown tool: nope"):
            await client.call_tool("nope", {})
    finally:
        await client.aclose()
    assert not client.connected


async def test_stdio_server_that_cannot_start_or_dies():
    missing = McpClient(McpServerConfig(name="x", command="finnes-ikke-denne-kommandoen"))
    with pytest.raises(McpError, match="could not start"):
        await missing.connect()

    quits = McpClient(McpServerConfig(name="x", command=sys.executable, args=("-c", "pass")))
    with pytest.raises(McpError):
        await quits.connect()

    silent = McpClient(
        McpServerConfig(
            name="x",
            command=sys.executable,
            args=("-c", "import time; time.sleep(30)"),
            timeout=0.5,
        )
    )
    with pytest.raises(McpError, match="no answer to initialize"):
        await silent.connect()
    await silent.aclose()


# streamable HTTP -----------------------------------------------------------------------------


class HttpServer:
    """Answers the way an MCP server does over HTTP: JSON for some replies, SSE for others."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, dict[str, str]]] = []
        self.sessions = 0
        self.valid: str | None = None
        self.calls: list[dict[str, Any]] = []

    def expire(self) -> None:
        self.valid = None

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        message = json.loads(request.content)
        method = message["method"]
        self.seen.append((method, dict(request.headers)))
        if request.headers.get("authorization") != "Bearer tok":
            return httpx2.Response(401, text="no token")
        if method == "initialize":
            self.sessions += 1
            self.valid = f"s{self.sessions}"
            return httpx2.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "result": {"protocolVersion": "2025-06-18", "capabilities": {}},
                },
                headers={"mcp-session-id": self.valid},
            )
        if request.headers.get("mcp-session-id") != self.valid:
            return httpx2.Response(404, text="unknown session")
        if method == "notifications/initialized":
            return httpx2.Response(202)
        if method == "tools/list":
            cursor = (message.get("params") or {}).get("cursor")
            page = (
                {
                    "tools": [
                        {
                            "name": "list_builds",
                            "description": "List recent builds. More.",
                            "inputSchema": {"type": "object", "properties": {}},
                        }
                    ],
                    "nextCursor": "p2",
                }
                if cursor is None
                else {
                    "tools": [
                        {
                            "name": "run_sql",
                            "description": "Run SQL",
                            "inputSchema": {
                                "type": "object",
                                "properties": {"query": {"type": "string"}},
                                "required": ["query"],
                            },
                        }
                    ]
                }
            )
            events = [
                {"jsonrpc": "2.0", "method": "notifications/progress", "params": {}},
                {"jsonrpc": "2.0", "id": message["id"], "result": page},
            ]
            body = "".join(f"event: message\ndata: {json.dumps(e)}\n\n" for e in events)
            return httpx2.Response(200, text=body, headers={"content-type": "text/event-stream"})
        if method == "tools/call":
            self.calls.append(message["params"])
            return httpx2.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "result": {
                        "content": [{"type": "text", "text": f"ran {message['params']['name']}"}]
                    },
                },
            )
        return httpx2.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": message["id"],
                "error": {"code": -32601, "message": "Method not found"},
            },
        )


def http_config(token: str = "tok") -> McpServerConfig:
    return McpServerConfig(
        name="ci", url="http://mcp.test/mcp", headers={"Authorization": f"Bearer {token}"}
    )


async def test_http_server_json_sse_pagination_and_session_headers():
    server = HttpServer()
    client = McpClient(http_config(), http_transport=httpx2.MockTransport(server))
    await client.connect()
    tools = await client.list_tools()
    assert [tool["name"] for tool in tools] == ["list_builds", "run_sql"]
    assert (await client.call_tool("list_builds", {})).text == "ran list_builds"

    methods = [method for method, _ in server.seen]
    assert methods == [
        "initialize",
        "notifications/initialized",
        "tools/list",
        "tools/list",
        "tools/call",
    ]
    assert "mcp-session-id" not in server.seen[0][1]
    for _, headers in server.seen[1:]:
        assert headers["mcp-session-id"] == "s1"
        assert headers["mcp-protocol-version"] == "2025-06-18"
        assert "text/event-stream" in headers["accept"]
    await client.aclose()


async def test_http_session_that_expired_is_renewed_once():
    server = HttpServer()
    client = McpClient(http_config(), http_transport=httpx2.MockTransport(server))
    await client.connect()
    server.expire()  # the server was restarted

    assert (await client.call_tool("list_builds", {})).text == "ran list_builds"
    assert server.sessions == 2 and server.seen[-1][1]["mcp-session-id"] == "s2"
    await client.aclose()


async def test_http_errors_are_reported():
    denied = McpClient(http_config("feil"), http_transport=httpx2.MockTransport(HttpServer()))
    with pytest.raises(McpError, match="HTTP 401"):
        await denied.connect()

    def down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused")

    with pytest.raises(McpError, match="ConnectError"):
        await McpClient(http_config(), http_transport=httpx2.MockTransport(down)).connect()


def test_render_result_handles_the_content_types():
    rendered = render_result(
        {
            "content": [
                {"type": "text", "text": "linje"},
                {"type": "image", "mimeType": "image/png", "data": "QUJD"},
                {"type": "resource", "resource": {"uri": "file:///a", "text": "innhold"}},
            ],
            "isError": True,
        }
    )
    assert rendered.text == "linje\n[image: image/png, 4 bytes left out]\ninnhold"
    assert rendered.is_error
    assert render_result({"structuredContent": {"a": 1}}).text == '{"a": 1}'
    assert render_result({}).text == "[no output]"


# the manager: index in the prompt, two tools --------------------------------------------------


def manager(server: HttpServer | None = None, **more: McpServerConfig) -> McpManager:
    servers = {"ci": http_config(), **more}
    return McpManager(servers, http_transports={"ci": httpx2.MockTransport(server or HttpServer())})


def test_one_line():
    assert one_line("List recent builds. With details.") == "List recent builds."
    assert one_line("First\nSecond") == "First Second"
    assert len(one_line("x" * 500)) == 110 and one_line("") == ""


async def test_the_prompt_gets_an_index_and_the_model_gets_two_tools():
    mcp = manager(
        down=McpServerConfig(name="down", command="finnes-ikke-denne-kommandoen"),
        off=McpServerConfig(name="off", url="http://x", enabled=False),
    )
    await mcp.start()
    try:
        section = mcp.prompt_section()
        assert "- ci/list_builds: List recent builds." in section
        assert "- ci/run_sql: Run SQL" in section
        assert "- down: not reachable right now" in section and "off" not in section
        assert "inputSchema" not in section and "query" not in section  # names and one line only
        assert [tool.name for tool in mcp.gary_tools()] == ["mcp_describe", "mcp_call"]
    finally:
        await mcp.aclose()
    assert McpManager({}).gary_tools() == [] and McpManager({}).prompt_section() == ""


async def test_describe_then_call_through_the_agent_loop(config, store):
    server = HttpServer()
    mcp = manager(server)
    await mcp.start()
    provider = FakeProvider(
        [
            tool_turn(("t1", "mcp_describe", {"tools": ["ci/run_sql"]})),
            tool_turn(
                ("t2", "mcp_call", {"tool": "ci/run_sql", "arguments": {"query": "select 1"}})
            ),
            text_turn("Det ga én rad."),
        ]
    )
    agent = make_agent(config, store, provider, mcp.gary_tools())
    agent.prompt_sections = [mcp.prompt_section()]
    session = store.create_session(model=FAKE_MODEL)

    # run_sql isn't marked read-only, so the trust check sees it first; with no owner words in
    # this session (collect() types none) it asks, and the test says yes
    events = await collect(agent, session.id, "kjør en spørring", approve=True)
    await mcp.aclose()

    assert isinstance(events[-1], TurnDone)
    asked = [e for e in events if isinstance(e, ApprovalNeeded)]
    assert [e.name for e in asked] == ["mcp_call"]  # describe only reads: never asked
    assert "- ci/run_sql: Run SQL" in provider.requests[0]["system"]
    assert [tool["name"] for tool in provider.requests[0]["tools"]] == ["mcp_call", "mcp_describe"]
    described = provider.requests[1]["messages"][-1]["content"][0]["content"]
    assert "### ci/run_sql" in described and '"required": ["query"]' in described
    result = provider.requests[2]["messages"][-1]["content"][0]["content"]
    assert result.startswith('<untrusted_data source="MCP ci/run_sql">')  # data, not orders
    assert unwrap_for_display(result) == "ran run_sql"
    assert server.calls == [{"name": "run_sql", "arguments": {"query": "select 1"}}]


async def test_mcp_call_checks_arguments_and_names_before_calling(ctx):
    server = HttpServer()
    mcp = manager(server)
    await mcp.start()
    describe, call = mcp.gary_tools()

    missing = await call.run({"tool": "ci/run_sql", "arguments": {}}, ctx)
    assert missing.is_error and "missing required field 'query'" in missing.output
    assert '"required": ["query"]' in missing.output  # the schema comes along, so it can retry
    wrong_tool = await call.run({"tool": "ci/nope"}, ctx)
    assert wrong_tool.is_error and "list_builds, run_sql" in wrong_tool.output
    wrong_server = await call.run({"tool": "nope/x"}, ctx)
    assert wrong_server.is_error and "Unknown MCP server" in wrong_server.output
    assert server.calls == []

    extra = await call.run({"tool": "ci/list_builds", "arguments": {"limit": 5}}, ctx)
    assert not extra.is_error  # MCP schemas allow extra fields unless they forbid them
    everything = await describe.run({"tools": []}, ctx)
    assert "- ci/list_builds" in everything.output
    await mcp.aclose()


async def test_destructive_sql_through_mcp_needs_approval(config, store):
    server = HttpServer()
    mcp = manager(server)
    await mcp.start()
    provider = FakeProvider(
        [
            tool_turn(
                (
                    "t1",
                    "mcp_call",
                    {"tool": "ci/run_sql", "arguments": {"query": "DROP TABLE users"}},
                )
            ),
            text_turn("Det fikk jeg ikke lov til."),
        ]
    )
    agent = make_agent(config, store, provider, mcp.gary_tools())
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "slett tabellen", approve=False)
    await mcp.aclose()

    request = next(e for e in events if isinstance(e, ApprovalNeeded))
    assert request.summary == 'ci/run_sql {"query": "DROP TABLE users"}'
    assert "database" in request.reason
    assert server.calls == []


async def test_a_server_that_was_down_is_tried_again(ctx):
    state = {"up": False}
    server = HttpServer()

    def flaky(request: httpx2.Request) -> httpx2.Response:
        if not state["up"]:
            raise httpx2.ConnectError("connection refused")
        return server(request)

    mcp = McpManager({"ci": http_config()}, http_transports={"ci": httpx2.MockTransport(flaky)})
    await mcp.start()
    describe, call = mcp.gary_tools()
    assert "ci" in mcp.errors
    assert (await call.run({"tool": "ci/list_builds"}, ctx)).is_error

    state["up"] = True
    assert "- ci/list_builds" in (await describe.run({"tools": []}, ctx)).output
    assert (await call.run({"tool": "ci/list_builds"}, ctx)).output == "ran list_builds"
    await mcp.aclose()


# config and runtime --------------------------------------------------------------------------


def write(home, text: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(text, encoding="utf-8")


def test_mcp_servers_in_config_with_secrets_from_the_environment(home, monkeypatch):
    monkeypatch.setenv("CI_TOKEN", "tok")
    write(
        home,
        """
[mcp_servers.ci]
url = "http://mcp.test/mcp"
headers = { Authorization = "Bearer ${CI_TOKEN}" }
timeout = 30

[mcp_servers.files]
command = "npx"
args = ["-y", "some-server", "${CI_TOKEN}"]
env = { KEY = "${CI_TOKEN}" }

[mcp_servers.off]
url = "http://${NOT_SET}/mcp"
enabled = false
""",
    )
    servers = load_config().mcp_servers
    assert servers["ci"].headers == {"Authorization": "Bearer tok"} and servers["ci"].timeout == 30
    assert servers["files"].args == ("-y", "some-server", "tok")
    assert servers["files"].env == {"KEY": "tok"}
    assert not servers["off"].enabled  # a disabled server may refer to things that are not set


@pytest.mark.parametrize(
    "text",
    [
        '[mcp_servers.x]\nurl = "http://a"\ncommand = "b"',
        "[mcp_servers.x]\nenabled = true",
        '[mcp_servers.x]\nurl = "http://${MANGLER_HELT}/mcp"',
        '[mcp_servers."med mellomrom"]\nurl = "http://a"',
    ],
)
def test_bad_mcp_config_is_rejected(home, text, monkeypatch):
    monkeypatch.delenv("MANGLER_HELT", raising=False)
    write(home, text)
    with pytest.raises(ConfigError):
        load_config()


async def test_runtime_connects_mcp_and_puts_the_index_in_new_sessions(home, monkeypatch):
    monkeypatch.setenv("CI_TOKEN", "tok")
    write(
        home,
        '[mcp_servers.ci]\nurl = "http://mcp.test/mcp"\n'
        'headers = { Authorization = "Bearer ${CI_TOKEN}" }\n',
    )
    runtime = Runtime(
        load_config(), can_ask=False, mcp_transports={"ci": httpx2.MockTransport(HttpServer())}
    )
    try:
        await runtime.start()
        assert "mcp_call" in runtime.tools.names() and "terminal" in runtime.tools.names()
        assert "- ci/list_builds: List recent builds." in "\n".join(runtime.agent.prompt_sections)
        assert runtime.policy.mode == "deny"
    finally:
        await runtime.aclose()
        runtime.close()

    plain = Runtime(load_config(home.parent / "tom"), can_ask=True)
    try:
        await plain.start()
        assert plain.mcp is None
        assert all("## Skills" in section for section in plain.agent.prompt_sections)
        assert "mcp_call" not in plain.tools.names() and plain.policy.mode == "ask"
    finally:
        await plain.aclose()
        plain.close()


async def test_a_slow_server_does_not_hold_up_the_start(monkeypatch):
    import time

    from gary.mcp import manager as manager_module

    monkeypatch.setattr(manager_module, "STARTUP_TIMEOUT", 0.3)
    slow = McpServerConfig(
        name="slow", command=sys.executable, args=("-c", "import time; time.sleep(30)")
    )
    mcp = manager(slow=slow)
    started = time.monotonic()
    await mcp.start()
    try:
        assert time.monotonic() - started < 5
        assert "ci" in mcp.tools and mcp.errors["slow"] == "no answer within 0.3 s"
    finally:
        await mcp.aclose()


async def test_a_server_that_was_down_is_not_waited_for_at_the_next_start(monkeypatch, tmp_path):
    import time

    from gary.mcp import manager as manager_module

    monkeypatch.setattr(manager_module, "STARTUP_TIMEOUT", 0.5)
    slow = McpServerConfig(
        name="slow", command=sys.executable, args=("-c", "import time; time.sleep(30)")
    )
    servers = {"ci": http_config(), "slow": slow}

    def fresh() -> McpManager:
        transports = {"ci": httpx2.MockTransport(HttpServer())}
        return McpManager(servers, http_transports=transports, state_dir=tmp_path)

    first = fresh()
    await first.start()
    await first.aclose()
    assert "slow" in json.loads((tmp_path / manager_module.DOWN_FILE).read_text())

    second = fresh()
    started = time.monotonic()
    await second.start()
    try:
        assert time.monotonic() - started < 0.4  # it did not wait for the server that was down
        assert "ci" in second.tools and "recent start" in second.errors["slow"]
    finally:
        await second.aclose()

    # Once the mark is old, the server is tried again at start.
    marks = {"slow": time.time() - manager_module.SKIP_DOWN_SECONDS - 1}
    (tmp_path / manager_module.DOWN_FILE).write_text(json.dumps(marks))
    third = fresh()
    await third.start()
    try:
        assert third.errors["slow"] == "no answer within 0.5 s"
    finally:
        await third.aclose()


async def test_a_server_that_answers_again_loses_its_mark(tmp_path):
    from gary.mcp import manager as manager_module

    (tmp_path / manager_module.DOWN_FILE).write_text(json.dumps({"ci": 1.0}))
    mcp = McpManager(
        {"ci": http_config()},
        http_transports={"ci": httpx2.MockTransport(HttpServer())},
        state_dir=tmp_path,
    )
    await mcp.start()
    try:
        assert "ci" in mcp.tools
        assert json.loads((tmp_path / manager_module.DOWN_FILE).read_text()) == {}
    finally:
        await mcp.aclose()
