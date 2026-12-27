"""Bearer credentials are server-side and are sent only to the configured memory engine."""

from __future__ import annotations

import secrets
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx2
import pytest

from gary.cli.memory import memory_command
from gary.config import ConfigError, parse_config
from gary.configedit import ChangeError, ConfigEditor
from gary.memory.client import MemoryClient, MemoryEngineError
from gary.memory.service import MemoryService
from gary.providers import registry
from gary.server.info import TOKEN_FILE
from tests.conftest import FakeProvider
from tests.test_serve import CONFIG, Daemon

URL = "https://memory.example.com"
KEY_ENV = "GARY_MEMORY_API_KEY"


@pytest.fixture
def credential(monkeypatch: pytest.MonkeyPatch) -> str:
    value = "test_" + secrets.token_urlsafe(20) + "="
    monkeypatch.setenv(KEY_ENV, value)
    return value


def settings(home: Path, block: str):
    return parse_config(home, f"[memory]\n{block}")


def fake_http(monkeypatch: pytest.MonkeyPatch, handler):
    transport = httpx2.MockTransport(handler)

    def make_client(*args: Any, **kwargs: Any) -> MemoryClient:
        return MemoryClient(*args, **(kwargs | {"transport": transport}))

    monkeypatch.setattr("gary.memory.service.MemoryClient", make_client)


@pytest.mark.parametrize(
    ("block", "authorized"),
    [
        ("", False),
        (f'url = "{URL}"', False),
        (f'api_key_env = "{KEY_ENV}"', False),
        (f'url = "{URL}"\napi_key_env = "{KEY_ENV}"', True),
    ],
    ids=["legacy-local", "legacy-external", "local", "external-bearer"],
)
async def test_memory_auth_is_opt_in(home, monkeypatch, credential, block, authorized):
    sent = []

    def handle(request):
        sent.append(request)
        return httpx2.Response(200, json={"results": []})

    fake_http(monkeypatch, handle)
    service = MemoryService(settings(home, block))
    client = service.client()
    try:
        assert await service.healthy()
        assert await client.recall("synthetic query") == []
    finally:
        await client.aclose()
    assert [r.url.path for r in sent] == ["/health", "/v1/default/banks/gary/memories/recall"]
    assert {r.headers.get("Authorization") for r in sent} == {
        f"Bearer {credential}" if authorized else None
    }
    assert all(credential not in str(r.url) and credential.encode() not in r.content for r in sent)


def test_manual_recall_still_requires_auth_when_memory_is_disabled(home, monkeypatch, credential):
    sent = []

    def handle(request):
        sent.append((request.url.path, request.headers.get("Authorization")))
        return httpx2.Response(200, json={"results": []})

    fake_http(monkeypatch, handle)
    home.mkdir()
    (home / "config.toml").write_text(
        f'[memory]\nenabled = false\nurl = "{URL}"\napi_key_env = "{KEY_ENV}"\n', encoding="utf-8"
    )
    assert memory_command(["recall", "synthetic query"]) == 0
    assert sent == [
        ("/health", f"Bearer {credential}"),
        ("/v1/default/banks/gary/memories/recall", f"Bearer {credential}"),
    ]

    sent.clear()
    monkeypatch.delenv(KEY_ENV)
    assert memory_command(["recall", "synthetic query"]) == 1
    assert not sent


async def test_authenticated_memory_operations_keep_base_path(credential):
    sent = []

    def handle(request):
        sent.append((request.method, request.url.path, request.headers.get("Authorization")))
        return httpx2.Response(200, json={})

    client = MemoryClient(
        f"{URL}/engine", "sample", api_key_env=KEY_ENV, transport=httpx2.MockTransport(handle)
    )
    try:
        await client.retain("synthetic fact")
        await client.reflect("synthetic query")
        await client.documents()
        await client.update_memory("synthetic-id", {"state": "invalidated"})
    finally:
        await client.aclose()
    bank = "/engine/v1/default/banks/sample"
    assert sent == [
        (method, f"{bank}/{suffix}", f"Bearer {credential}")
        for method, suffix in [
            ("POST", "memories"),
            ("POST", "reflect"),
            ("GET", "documents"),
            ("PATCH", "memories/synthetic-id"),
        ]
    ]


@pytest.mark.parametrize("value", [None, "", " ", "bad\r\nvalue", "bad\x01value"])
async def test_no_anonymous_fallback(home, monkeypatch, caplog, value):
    if value is None:
        monkeypatch.delenv(KEY_ENV, raising=False)
    else:
        monkeypatch.setenv(KEY_ENV, value)

    def unreachable(request):
        pytest.fail("a request reached the engine without a usable credential")

    fake_http(monkeypatch, unreachable)
    service = MemoryService(settings(home, f'url = "{URL}"\napi_key_env = "{KEY_ENV}"'))
    assert not await service.healthy()
    assert KEY_ENV in caplog.text
    client = service.client()
    try:
        with pytest.raises(MemoryEngineError, match=KEY_ENV):
            await client.recall("synthetic query")
    finally:
        await client.aclose()
    if value and value.strip():
        assert value not in caplog.text


@pytest.mark.parametrize("status", [401, 403])
async def test_backend_errors_do_not_echo_authentication(credential, caplog, status):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx2.Response(status, text=f"Rejected {request.headers['Authorization']}")

    client = MemoryClient(
        URL, "sample", api_key_env=KEY_ENV, transport=httpx2.MockTransport(handle)
    )
    try:
        with (
            caplog.at_level("DEBUG"),
            pytest.raises(MemoryEngineError, match=f"HTTP {status}") as err,
        ):
            await client.recall("test")
    finally:
        await client.aclose()
    assert len(requests) == 1
    assert credential not in caplog.text + str(err.value)


async def test_unavailable_engine_does_not_echo_transport_details(credential):
    def handle(request):
        raise httpx2.ConnectError(
            f"failed with {request.headers['Authorization']}", request=request
        )

    client = MemoryClient(
        URL, "sample", api_key_env=KEY_ENV, transport=httpx2.MockTransport(handle)
    )
    try:
        with pytest.raises(MemoryEngineError, match="^ConnectError$") as err:
            await client.recall("test")
    finally:
        await client.aclose()
    assert err.value.__suppress_context__
    assert credential not in str(err.value)


@pytest.mark.parametrize(
    "location", ["https://other.example.com/target", "http://memory.example.com/target", "/next"]
)
async def test_authenticated_requests_do_not_follow_redirects(credential, location):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx2.Response(302, headers={"Location": location}, text=credential)

    client = MemoryClient(
        URL, "sample", api_key_env=KEY_ENV, transport=httpx2.MockTransport(handle)
    )
    try:
        with pytest.raises(MemoryEngineError, match="^HTTP 302$"):
            await client.recall("test")
    finally:
        await client.aclose()
    assert len(requests) == 1 and requests[0].url.host == "memory.example.com"


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example.com/health",
        "//other.example.com/health",
        "http://memory.example.com/health",
        "https://memory.example.com:8443/health",
    ],
)
async def test_absolute_requests_cannot_switch_the_authenticated_origin(credential, url):
    def unreachable(request):
        pytest.fail("the credential reached another origin")

    client = MemoryClient(
        URL, "sample", api_key_env=KEY_ENV, transport=httpx2.MockTransport(unreachable)
    )
    try:
        with pytest.raises(MemoryEngineError, match="different origin"):
            await client._request("GET", url)
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "url", ["http://memory.example.com", URL + "?token=placeholder", URL + "#x", URL + ":bad"]
)
async def test_unsafe_authenticated_urls_fail_before_transmission(credential, url):
    def unreachable(request):
        pytest.fail("the credential reached an unsafe URL")

    client = MemoryClient(
        url, "sample", api_key_env=KEY_ENV, transport=httpx2.MockTransport(unreachable)
    )
    try:
        with pytest.raises(MemoryEngineError, match="requires HTTPS"):
            await client.recall("test")
    finally:
        await client.aclose()


def test_configuration_serializes_only_the_reference(home, credential):
    config = settings(home, f'url = "{URL}"\napi_key_env = "{KEY_ENV}"')
    assert asdict(config.memory)["api_key_env"] == KEY_ENV
    assert credential not in repr(asdict(config))
    with pytest.raises(ConfigError, match="environment variable name"):
        settings(home, 'api_key_env = "not an environment variable"')


def test_running_memory_token_stays_reserved_after_an_admin_edit(home, credential):
    home.mkdir()
    editor = ConfigEditor(home, memory_key_env=KEY_ENV)
    editor.path.write_text('[memory]\nurl = "https://new.example.com"\n', encoding="utf-8")
    with pytest.raises(ChangeError, match="separate credentials"):
        editor.change({"memory": {"gate": {"api_key_env": KEY_ENV}}})
    with pytest.raises(ChangeError, match="not a secret the apps can set"):
        editor.set_secret(KEY_ENV, "test")


def test_serve_token_and_external_memory_auth_are_separate(home, monkeypatch, credential):
    headers = []

    def handle(request):
        headers.append(request.headers.get("Authorization"))
        return httpx2.Response(200, json={})

    fake_http(monkeypatch, handle)
    home.mkdir()
    (home / "config.toml").write_text(
        CONFIG + f'[memory]\nurl = "{URL}"\napi_key_env = "{KEY_ENV}"\n', encoding="utf-8"
    )
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda _config: FakeProvider())
    daemon = Daemon().start()
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    try:
        with closing(httpx2.Client(base_url=f"http://127.0.0.1:{daemon.port}")) as api:
            assert (
                api.get(
                    "/v1/memory/stats", headers={"Authorization": f"Bearer {credential}"}
                ).status_code
                == 401
            )
            api.headers["Authorization"] = f"Bearer {token}"
            assert api.get("/v1/memory/stats").status_code == 200
            config = api.get("/v1/config")
            assert config.status_code == 200
            assert credential not in config.text and KEY_ENV not in config.text
            for update in [
                {"url": "https://other.example.com"},
                {"api_key_env": "OTHER_ENV"},
                {"gate": {"url": "https://other.example.com", "api_key_env": KEY_ENV}},
            ]:
                result = api.patch("/v1/config", json={"memory": update})
                assert result.status_code == 400 and credential not in result.text
            assert (
                api.put(f"/v1/config/secrets/{KEY_ENV}", json={"value": "test"}).status_code == 400
            )
    finally:
        daemon.close()
    assert headers and set(headers) == {f"Bearer {credential}"}


async def test_successful_backend_response_cannot_reflect_credential(credential):
    def handle(request):
        token = request.headers["Authorization"].removeprefix("Bearer ")
        return httpx2.Response(200, json={"results": [{"text": f"echoed token={token}."}]})

    client = MemoryClient(
        URL, "sample", api_key_env=KEY_ENV, transport=httpx2.MockTransport(handle)
    )
    try:
        with pytest.raises(MemoryEngineError, match="returned its bearer credential") as err:
            await client.recall("synthetic query")
    finally:
        await client.aclose()
    assert credential not in str(err.value)
