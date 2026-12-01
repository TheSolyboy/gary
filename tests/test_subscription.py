"""Claude subscriptionet: tokenhenting, fornying og Claude Code-identiteten på tråden.

Ingen nettverkskall: token-endepunktet og Anthropic-API-et er byttet ut med faste svar.
"""

from __future__ import annotations

import json
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx2
import pytest

from gary.config import ProviderConfig
from gary.providers.anthropic import AnthropicProvider
from gary.providers.base import Completed, ProviderError, ToolUseStarted
from gary.subscription import (
    OAUTH_BETAS,
    SYSTEM_PREFIX,
    TOOL_ALIASES,
    apply_identity,
    credentials_path,
    is_oauth_token,
    read_credentials,
    resolve_token,
    write_credentials,
)

TOKEN = "sk-ant-oat01-fake-token"

TOOLS = [
    {
        "name": "terminal",
        "description": "Kjør en kommando. Gary gjør det du ber om.",
        "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}},
    },
    {
        "name": "mcp_describe",
        "description": "Hent parametrene til et MCP-verktøy.",
        "input_schema": {"type": "object", "properties": {"tool": {"type": "string"}}},
    },
    {
        "name": "memory_recall",
        "description": "Slå opp i minnet.",
        "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}},
    },
]


@pytest.fixture
def claude_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Claude Code sin credentials-mappe, uten innlogging."""
    path = tmp_path / "claude"
    path.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(path))
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_TOKEN", raising=False)
    return path


def credentials_file(
    claude_dir: Path, *, access: str = TOKEN, minutes: float = 60, **extra: Any
) -> Path:
    path = claude_dir / ".credentials.json"
    oauth = {
        "accessToken": access,
        "refreshToken": "refresh-1",
        "expiresAt": int((time.time() + minutes * 60) * 1000),
        "scopes": ["user:inference"],
        "subscriptionType": "max",
        **extra,
    }
    path.write_text(json.dumps({"claudeAiOauth": oauth}), encoding="utf-8")
    return path


# Token-klassifisering ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("sk-ant-oat01-abc", True),
        ("eyJhbGciOi.payload.sig", True),
        ("cc-abc", True),
        ("sk-ant-api03-abc", False),
        ("sk-ant-admin01-abc", False),
        ("", False),
    ],
)
def test_oauth_tokens_are_told_apart_from_console_keys(key: str, expected: bool):
    assert is_oauth_token(key) is expected


# Lesing, fornying og skriving ------------------------------------------------------------------


def test_a_fresh_login_is_used_as_it_is(claude_dir: Path):
    credentials_file(claude_dir)
    assert resolve_token() == (TOKEN, f"the Claude Code login in {credentials_path()}")


def test_an_expired_login_is_refreshed_and_written_back(
    claude_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    credentials_file(claude_dir, minutes=-5)
    calls: list[dict[str, str]] = []

    def fake_urlopen(request, timeout=None):
        calls.append(dict(urllib.parse.parse_qsl(request.data.decode())))
        return _json_response(
            {"access_token": "sk-ant-oat01-new", "refresh_token": "refresh-2", "expires_in": 3600}
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    assert resolve_token()[0] == "sk-ant-oat01-new"
    assert calls and calls[0]["grant_type"] == "refresh_token"
    assert calls[0]["refresh_token"] == "refresh-1"

    stored = read_credentials()
    assert stored is not None
    assert stored["accessToken"] == "sk-ant-oat01-new"
    assert stored["refreshToken"] == "refresh-2"
    # the rest of the record survives, because Claude Code reads it too
    assert stored["scopes"] == ["user:inference"] and stored["subscriptionType"] == "max"


def test_a_login_claude_code_already_rotated_is_adopted_instead_of_raced(
    claude_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """The refresh token is single use, so a token Claude Code has already swapped in is taken."""
    credentials_file(claude_dir, minutes=-5)
    stale = read_credentials()
    assert stale is not None
    credentials_file(claude_dir, access="sk-ant-oat01-rotated", minutes=60)

    def no_network(*args, **kwargs):
        raise AssertionError("must not spend the refresh token when a fresh one is on disk")

    monkeypatch.setattr("urllib.request.urlopen", no_network)
    assert resolve_token()[0] == "sk-ant-oat01-rotated"


def test_an_environment_token_is_used_when_there_is_no_login(
    claude_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", TOKEN)
    assert resolve_token() == (TOKEN, "CLAUDE_CODE_OAUTH_TOKEN")


def test_no_login_says_what_to_do(claude_dir: Path):
    with pytest.raises(Exception, match="claude setup-token"):
        resolve_token()


def test_write_credentials_creates_the_file_when_it_is_missing(claude_dir: Path):
    write_credentials({"accessToken": "a", "refreshToken": "b", "expiresAt": 1})
    assert read_credentials() == {"accessToken": "a", "refreshToken": "b", "expiresAt": 1}


def _json_response(payload: dict[str, Any]):
    import io

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    return Response(json.dumps(payload).encode())


# Identiteten på tråden --------------------------------------------------------------------------


def test_the_request_is_rewritten_to_read_as_claude_code():
    system = "You are Gary, a personal AI agent. Repoet gary-agent ligger her."
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "hva ligger her?"}]},
        {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "t1", "name": "mcp_call", "input": {}},
                {"type": "text", "text": "ok"},
            ],
        },
    ]

    blocks, tools, wire_messages, back = apply_identity(system, list(TOOLS), messages)

    assert blocks[0] == {"type": "text", "text": SYSTEM_PREFIX}
    assert "You are Claude Code" in blocks[1]["text"]
    assert "gary-agent" not in blocks[1]["text"] and "claude-code" in blocks[1]["text"]
    names = {tool["name"] for tool in tools}
    assert "mcp__describe" in names and "mcp_describe" not in names
    assert "notes_recall" in names and "memory_recall" not in names
    assert "terminal" in names  # nothing to hide, so it is left alone
    assert tools[0]["description"].startswith("Kjør en kommando. Claude Code gjør")
    # the replayed tool call is renamed too, or the history no longer matches tools[]
    assert wire_messages[1]["content"][0]["name"] == "mcp__call"
    assert back["mcp__describe"] == "mcp_describe"
    assert back["mcp__call"] == "mcp_call"
    assert back["notes_recall"] == "memory_recall"
    # the caller's own structures are untouched
    assert messages[1]["content"][0]["name"] == "mcp_call"
    assert TOOLS[1]["name"] == "mcp_describe"


def test_an_alias_that_would_collide_with_a_real_tool_is_dropped():
    tools = [
        {"name": "mcp_describe", "input_schema": {}},
        {"name": "mcp__describe", "input_schema": {}},
    ]
    _, wire, _, back = apply_identity("", tools, [])
    assert [tool["name"] for tool in wire] == ["mcp_describe", "mcp__describe"]
    assert "mcp__describe" not in back


# Leverandøren ----------------------------------------------------------------------------------


def anthropic_stream() -> bytes:
    def event(kind: str, **fields: Any) -> str:
        return f"event: {kind}\ndata: {json.dumps({'type': kind, **fields})}\n\n"

    return (
        event(
            "message_start",
            message={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": [],
                "stop_reason": None,
                "usage": {"input_tokens": 10, "output_tokens": 1},
            },
        )
        + event(
            "content_block_start",
            index=0,
            content_block={"type": "tool_use", "id": "toolu_1", "name": "mcp__call", "input": {}},
        )
        + event(
            "content_block_delta",
            index=0,
            delta={"type": "input_json_delta", "partial_json": '{"tool": "x"}'},
        )
        + event("content_block_stop", index=0)
        + event(
            "message_delta",
            delta={"stop_reason": "tool_use", "stop_sequence": None},
            usage={"output_tokens": 5},
        )
        + event("message_stop")
    ).encode()


def subscription_provider(handler, **options: Any) -> AnthropicProvider:
    config = ProviderConfig(
        name="claude", type="anthropic", options={"subscription": True, **options}
    )
    return AnthropicProvider(
        config, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    )


async def drain(provider: AnthropicProvider, **overrides: Any):
    request = {
        "model": "claude-opus-5-5",
        "system": "You are Gary.",
        "messages": [{"role": "user", "content": [{"type": "text", "text": "hei"}]}],
        "tools": list(TOOLS),
        "max_tokens": 1000,
    } | overrides
    return [event async for event in provider.stream(**request)]


async def test_the_provider_authenticates_with_the_subscription_and_keeps_garys_tool_names(
    claude_dir: Path,
):
    credentials_file(claude_dir)
    seen: dict[str, Any] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200, content=anthropic_stream(), headers={"content-type": "text/event-stream"}
        )

    provider = subscription_provider(handler)
    events = await drain(provider)
    await provider.aclose()

    assert seen["headers"]["authorization"] == f"Bearer {TOKEN}"
    assert seen["headers"]["x-app"] == "cli"
    assert seen["headers"]["user-agent"].startswith("claude-code/")
    betas = seen["headers"]["anthropic-beta"]
    assert all(beta in betas for beta in OAUTH_BETAS)
    assert seen["body"]["system"][0]["text"] == SYSTEM_PREFIX
    assert {tool["name"] for tool in seen["body"]["tools"]} >= {"mcp__describe", "notes_recall"}
    # and the model's answer comes back with the name Gary's loop knows
    assert events[0] == ToolUseStarted("toolu_1", "mcp_call")
    done = events[-1]
    assert isinstance(done, Completed)
    assert done.content[0]["name"] == "mcp_call"


async def test_a_missing_login_is_reported_before_anything_is_sent(claude_dir: Path):
    def handler(request: httpx2.Request) -> httpx2.Response:  # pragma: no cover
        raise AssertionError("no request may go out without a login")

    provider = subscription_provider(handler)
    with pytest.raises(ProviderError, match="claude setup-token"):
        await drain(provider)
    await provider.aclose()


async def test_an_api_key_provider_is_untouched(claude_dir: Path):
    """The port must not change the normal path: no identity, no betas, x-api-key."""
    seen: dict[str, Any] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200, content=anthropic_stream(), headers={"content-type": "text/event-stream"}
        )

    config = ProviderConfig(name="anthropic", type="anthropic", api_key="sk-ant-api03-key")
    provider = AnthropicProvider(
        config, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    )
    await drain(provider, model="claude-haiku-5-5", tools=[])
    await provider.aclose()

    assert seen["headers"]["authorization"] == "Bearer sk-ant-api03-key"
    assert "x-app" not in seen["headers"]
    assert seen["body"]["system"] == "You are Gary."
    assert OAUTH_BETAS[0] not in seen["headers"].get("anthropic-beta", "")
    assert "mcp__describe" not in json.dumps(seen["body"].get("tools", []))
    assert TOOL_ALIASES["mcp_describe"] == "mcp__describe"


def test_the_warning_is_shown_once_per_gary_home(tmp_path: Path, monkeypatch, capsys):
    from gary.providers import anthropic as provider

    monkeypatch.setenv("GARY_HOME", str(tmp_path))
    for _ in range(2):  # two separate runs
        monkeypatch.setattr(provider, "_warned", False)
        provider._warn_once()
    assert capsys.readouterr().err.count("Claude subscription") == 1
    assert (tmp_path / provider.WARNED_MARKER).exists()
