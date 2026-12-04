"""gary setup, the ChatGPT login and the Codex provider, without the network."""

from __future__ import annotations

import asyncio
import base64
import json
import stat
import time
from pathlib import Path
from typing import Any

import httpx2
import pytest

from gary.config import load_config
from gary.providers import codex_auth
from gary.providers import presets as P
from gary.providers.base import Completed, TextDelta, ToolUseStarted
from gary.providers.codex import CodexProvider, to_input


def fake_jwt(exp_in: float = 3600, account: str = "acct-1", plan: str = "plus") -> str:
    def part(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    claims = {
        "exp": int(time.time() + exp_in),
        "https://api.openai.com/auth": {"chatgpt_account_id": account, "chatgpt_plan_type": plan},
    }
    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


class Script:
    """An Asker that answers from a list, and checks each choice was on offer."""

    def __init__(self, answers: list[Any]) -> None:
        self.answers = list(answers)
        self.said: list[str] = []
        self.asked: list[str] = []

    def say(self, text: str = "") -> None:
        self.said.append(text)

    def _next(self, question: str) -> Any:
        self.asked.append(question)
        assert self.answers, f"no answer left for: {question}"
        return self.answers.pop(0)

    def choose(self, question: str, options, default=None):
        answer = self._next(question)
        values = [value for value, _ in options]
        assert answer in values, f"{answer!r} not offered for {question!r}: {values}"
        return answer

    def text(self, question: str, default: str = "", secret: bool = False) -> str:
        answer = self._next(question)
        return default if answer is None else answer

    def confirm(self, question: str, default: bool = True) -> bool:
        return bool(self._next(question))

    def wait(self, text: str, work):
        self.say(text)
        return work()


class NoMemory:
    def __init__(self) -> None:
        self.installed = False

    def install(self, home: Path, say) -> None:
        self.installed = True


class FixedZones:
    """The machine is on UTC and nothing hints at the owner's zone."""

    def __init__(self, machine: str = "", guess: str = "") -> None:
        self._machine, self._guess = machine, guess

    def machine(self) -> str:
        return self._machine

    def guess(self) -> str:
        return self._guess

    def valid(self, name: str) -> bool:
        from gary.cli.setup import Zones

        return Zones().valid(name)


class NoService:
    def __init__(self, kind: str | None = "systemd") -> None:
        self._kind = kind
        self.installed: Path | None = None

    def kind(self) -> str | None:
        return self._kind

    def install(self, home: Path) -> str:
        self.installed = home
        return "gary.service"


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = tmp_path / "gary"
    monkeypatch.setenv("GARY_HOME", str(path))
    for name in [p.api_key_env for p in P.PRESETS if p.api_key_env] + ["GARY_MEMORY_LLM_API_KEY"]:
        monkeypatch.delenv(name, raising=False)
    return path


def wizard(home: Path, answers: list[Any], fetch=None, **more):
    from gary.cli.setup import Home, Wizard

    ask = Script(answers)
    memory, services = NoMemory(), NoService()
    w = Wizard(
        ask,  # type: ignore[arg-type]
        Home(home),
        fetch=fetch or (lambda provider: ["deepseek-chat", "deepseek-reasoner", "text-embed-1"]),
        open_url=lambda url: None,
        services=services,  # type: ignore[arg-type]
        memory=memory,  # type: ignore[arg-type]
        **{"zones": FixedZones(), **more},
    )
    return w, ask, memory, services


def test_api_key_path_writes_a_config_that_loads(home):
    w, ask, memory, services = wizard(
        home,
        [
            P.KEY, "deepseek", "sk-test-123",  # pay, provider, key
            False,  # another provider?
            "deepseek-reasoner",  # model
            "deepseek/deepseek-chat",  # session titles
            "",  # time zone: the machine's
            True,  # memory
            True,  # service
        ],
    )  # fmt: skip
    assert w.run() == 0
    assert not ask.answers
    config = load_config(home)
    assert config.model == "deepseek/deepseek-reasoner"
    assert config.titles.model == "deepseek/deepseek-chat"
    provider = config.providers["deepseek"]
    assert provider.base_url == "https://api.deepseek.com/v1"
    assert provider.resolve_api_key() == "sk-test-123"
    env = home / ".env"
    assert "DEEPSEEK_API_KEY=sk-test-123" in env.read_text()
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert config.memory.enabled and config.memory.llm_provider == "deepseek"
    assert config.memory.env["GARY_MEMORY_LLM_BASE_URL"] == "https://api.deepseek.com/v1"
    assert memory.installed and services.installed == home


def test_a_key_that_fails_can_be_saved_anyway(home):
    def refuse(provider):
        raise RuntimeError("HTTP 401")

    w, ask, _, _ = wizard(
        home,
        # the list of models is empty, so the model name is typed
        [P.KEY, "xai", "bad-key", "keep", False, "grok-test", "", "", False, False],
        fetch=refuse,
    )
    assert w.run() == 0
    config = load_config(home)
    assert config.model == "xai/grok-test"
    assert not config.memory.enabled
    assert any("didn't accept" in line for line in ask.said)


def test_chatgpt_signs_in_and_lists_the_plans_models(home):
    def login(show):
        show(codex_auth.VERIFY_URL, "ABCD-1234")
        codex_auth.write({"access_token": fake_jwt(), "refresh_token": "r1"})

    w, ask, _, _ = wizard(
        home,
        [P.SUBSCRIPTION, "chatgpt", False, "gpt-6-sol", "", "", False, False],
        fetch=lambda provider: ["gpt-6-sol", "gpt-6-luna"],
        chatgpt_login=login,
    )
    assert w.run() == 0
    assert any("ABCD-1234" in line for line in ask.said)
    config = load_config(home)
    assert config.model == "chatgpt/gpt-6-sol"
    assert config.providers["chatgpt"].type == "codex"
    saved = json.loads((home / "codex" / "auth.json").read_text())
    assert saved["tokens"]["account_id"] == "acct-1"
    assert stat.S_IMODE((home / "codex" / "auth.json").stat().st_mode) == 0o600


def test_claude_plan_needs_a_yes_after_the_warning(home):
    w, ask, _, _ = wizard(home, [P.SUBSCRIPTION, "claude", False, False])
    assert w.run() == 1  # said no, then no to trying again
    assert any("does not allow" in line for line in ask.said)
    assert not (home / "config.toml").exists()


def test_local_model(home):
    w, _, _, _ = wizard(
        home,
        [P.LOCAL, "ollama", None, False, "qwen3:14b", "", "", False, False],
        fetch=lambda provider: ["qwen3:14b", "nomic-embed-text"],
    )
    assert w.run() == 0
    config = load_config(home)
    assert config.model == "ollama/qwen3:14b"
    assert config.providers["ollama"].base_url == "http://localhost:11434/v1"


def test_running_it_again_adds_a_provider(home):
    w, _, _, _ = wizard(
        home, [P.KEY, "deepseek", "sk-1", False, "deepseek-chat", "", "", False, False]
    )
    assert w.run() == 0
    w, ask, _, _ = wizard(
        home,
        ["add", P.KEY, "groq", "gsk-2", "llama-x", "done"],
        fetch=lambda provider: ["llama-x"],
    )
    assert w.run() == 0
    config = load_config(home)
    assert set(config.providers) >= {"deepseek", "groq"}
    assert config.model == "groq/llama-x"
    assert "already" in ask.said[1]


def test_chat_models_hides_what_is_not_chat():
    preset = P.BY_ID["openai"]
    models = P.chat_models(
        preset, ["gpt-5", "text-embedding-3", "whisper-1", "gpt-6-sol", "dall-e-3"]
    )
    assert models == ["gpt-6-sol", "gpt-5"]


def test_presets_have_unique_ids_and_build_valid_tables(tmp_path):
    import tomlkit

    from gary.config import parse_config

    assert len(P.BY_ID) == len(P.PRESETS)
    doc = tomlkit.document()
    providers = tomlkit.table(is_super_table=True)
    for preset in P.PRESETS:
        table = {"type": preset.type, **preset.options}
        table["base_url"] = preset.base_url or "http://localhost:8000/v1"
        if preset.api_key_env:
            table["api_key_env"] = preset.api_key_env
        providers[preset.id] = table
    doc["providers"] = providers
    config = parse_config(tmp_path, tomlkit.dumps(doc))
    assert set(P.BY_ID) <= set(config.providers)


# the ChatGPT login ---------------------------------------------------------------------------


def test_device_login_polls_until_signed_in(home):
    polls = {"n": 0}

    def handler(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path.endswith("/deviceauth/usercode"):
            return httpx2.Response(
                200, json={"user_code": "WXYZ", "device_auth_id": "d1", "interval": 3}
            )
        if path.endswith("/deviceauth/token"):
            polls["n"] += 1
            if polls["n"] < 3:
                return httpx2.Response(403)
            return httpx2.Response(200, json={"authorization_code": "c", "code_verifier": "v"})
        if path == "/oauth/token":
            assert b"code_verifier=v" in request.content
            return httpx2.Response(200, json={"access_token": fake_jwt(), "refresh_token": "r"})
        return httpx2.Response(404)

    shown = []
    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        codex_auth.device_login(
            lambda url, code: shown.append(code), client=client, sleep=lambda s: None
        )
    assert shown == ["WXYZ"] and polls["n"] == 3
    assert codex_auth.read()["tokens"]["refresh_token"] == "r"


def test_an_expiring_token_is_refreshed_once(home):
    codex_auth.write({"access_token": fake_jwt(exp_in=30), "refresh_token": "old"})
    calls = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        calls.append(body["refresh_token"])
        return httpx2.Response(200, json={"access_token": fake_jwt(), "refresh_token": "new"})

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        first = codex_auth.access_token(client=client)
        second = codex_auth.access_token(client=client)
    assert first == second and calls == ["old"]
    assert codex_auth.read()["tokens"]["refresh_token"] == "new"


def test_a_spent_refresh_token_says_sign_in_again(home):
    codex_auth.write({"access_token": fake_jwt(exp_in=-10), "refresh_token": "spent"})
    transport = httpx2.MockTransport(
        lambda request: httpx2.Response(
            400, json={"error": "invalid_grant", "error_description": "refresh_token reused"}
        )
    )
    with (
        httpx2.Client(transport=transport) as client,
        pytest.raises(codex_auth.CodexAuthError) as err,
    ):
        codex_auth.access_token(client=client)
    assert "gary login chatgpt" in str(err.value)


# the Codex provider --------------------------------------------------------------------------


def test_conversation_becomes_responses_input():
    items = to_input(
        [
            {"role": "user", "content": [{"type": "text", "text": "hi"}]},
            {
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": "hmm"},
                    {"type": "text", "text": "Looking."},
                    {
                        "type": "tool_use",
                        "id": "c1",
                        "name": "terminal",
                        "input": {"command": "ls"},
                    },
                ],
            },
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "a.txt"}],
            },
        ]
    )
    assert [i["type"] for i in items] == [
        "message",
        "message",
        "function_call",
        "function_call_output",
    ]
    assert items[2]["arguments"] == '{"command": "ls"}'
    assert items[3] == {"type": "function_call_output", "call_id": "c1", "output": "a.txt"}


def _sse(events: list[dict[str, Any]]) -> bytes:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode()


def test_codex_stream_text_and_a_tool_call(home):
    codex_auth.write({"access_token": fake_jwt(), "refresh_token": "r"})
    seen: dict[str, Any] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        call = {"type": "function_call", "id": "fc1", "call_id": "call_1", "name": "terminal"}
        args = "response.function_call_arguments.delta"
        usage = {"input_tokens": 100, "output_tokens": 7}
        usage["input_tokens_details"] = {"cached_tokens": 40}
        events = [
            {"type": "response.output_text.delta", "delta": "Let me "},
            {"type": "response.output_text.delta", "delta": "check."},
            {"type": "response.output_item.added", "item": {**call, "arguments": ""}},
            {"type": args, "item_id": "fc1", "delta": '{"command":'},
            {"type": args, "item_id": "fc1", "delta": ' "ls"}'},
            {
                "type": "response.completed",
                "response": {"model": "gpt-6-sol", "status": "completed", "usage": usage},
            },
        ]
        return httpx2.Response(
            200, content=_sse(events), headers={"content-type": "text/event-stream"}
        )

    from gary.config import ProviderConfig

    provider = CodexProvider(
        ProviderConfig(
            name="chatgpt", type="codex", base_url="https://chatgpt.com/backend-api/codex"
        ),
        transport=httpx2.MockTransport(handler),
    )

    async def run():
        out = []
        async for event in provider.stream(
            model="gpt-6-sol",
            system="be brief",
            messages=[{"role": "user", "content": [{"type": "text", "text": "ls"}]}],
            tools=[{"name": "terminal", "description": "run", "input_schema": {"type": "object"}}],
            max_tokens=1000,
            effort="high",
        ):
            out.append(event)
        await provider.aclose()
        return out

    events = asyncio.run(run())
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Let me ", "check."]
    assert any(isinstance(e, ToolUseStarted) and e.name == "terminal" for e in events)
    done = events[-1]
    assert isinstance(done, Completed)
    assert done.stop_reason == "tool_use"
    assert done.content[1] == {
        "type": "tool_use",
        "id": "call_1",
        "name": "terminal",
        "input": {"command": "ls"},
    }
    assert done.usage.cache_read_tokens == 40 and done.usage.input_tokens == 60
    assert seen["headers"]["originator"] == "gary-agent"
    assert seen["headers"]["chatgpt-account-id"] == "acct-1"
    assert seen["body"]["store"] is False and seen["body"]["instructions"] == "be brief"
    assert seen["body"]["reasoning"]["effort"] == "high"


def test_codex_retries_once_with_a_fresh_token_on_401(home):
    codex_auth.write({"access_token": fake_jwt(), "refresh_token": "r"})
    tokens: list[str] = []
    refreshed = {"n": 0}

    def handler(request: httpx2.Request) -> httpx2.Response:
        tokens.append(request.headers["authorization"])
        if len(tokens) == 1:
            return httpx2.Response(401, json={"detail": "expired"})
        events = [
            {"type": "response.output_text.delta", "delta": "ok"},
            {"type": "response.completed", "response": {}},
        ]
        return httpx2.Response(200, content=_sse(events))

    def fake_access_token(*, client=None, force=False):
        if force:
            refreshed["n"] += 1
            return "fresh-token"
        return "old-token"

    original = codex_auth.access_token
    codex_auth.access_token = fake_access_token  # type: ignore[assignment]
    try:
        from gary.config import ProviderConfig

        provider = CodexProvider(
            ProviderConfig(name="chatgpt", type="codex"), transport=httpx2.MockTransport(handler)
        )

        async def run():
            return [
                e
                async for e in provider.stream(
                    model="m", system="", messages=[], tools=[], max_tokens=10
                )
            ]

        events = asyncio.run(run())
    finally:
        codex_auth.access_token = original  # type: ignore[assignment]
    assert tokens == ["Bearer old-token", "Bearer fresh-token"] and refreshed["n"] == 1
    assert isinstance(events[-1], Completed) and events[-1].content == [
        {"type": "text", "text": "ok"}
    ]


def test_needs_setup_only_on_a_bare_home(home, monkeypatch):
    from gary.cli.setup import needs_setup

    assert needs_setup(home)
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert not needs_setup(home)
    monkeypatch.delenv("OPENAI_API_KEY")
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text('model = "openai/x"\n')
    assert not needs_setup(home)


def test_systemd_unit_runs_gary_serve_with_this_home(tmp_path, monkeypatch):
    from gary.cli import setup

    calls = []
    monkeypatch.setattr(setup.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(setup.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        setup.subprocess,
        "run",
        lambda args, **kw: calls.append(args) or type("R", (), {"returncode": 0})(),
    )
    where = setup.Services()._systemd(tmp_path / "home")
    unit = (tmp_path / ".config/systemd/user/gary.service").read_text()
    assert where.endswith("gary.service")
    assert "ExecStart=/usr/bin/gary serve" in unit
    assert f"GARY_HOME={tmp_path / 'home'}" in unit
    assert ["systemctl", "--user", "enable", "--now", "gary.service"] in calls


def test_the_time_zone_is_asked_and_written(home):
    from gary.cli.setup import TYPE_IT

    w, ask, _, _ = wizard(
        home,
        [
            P.KEY,
            "deepseek",
            "sk-1",
            False,
            "deepseek-chat",
            "",  # session titles: off
            TYPE_IT,
            "Mars/Base",
            "America/New_York",
            False,
            False,
        ],
    )
    assert w.run() == 0
    assert any("isn't a time zone" in line for line in ask.said)
    assert load_config(home).timezone == "America/New_York"


def test_a_guessed_zone_is_offered_first(home):
    w, ask, _, _ = wizard(
        home,
        [P.KEY, "deepseek", "sk-1", False, "deepseek-chat", "", "Europe/Oslo", False, False],
        zones=FixedZones(machine="", guess="Europe/Oslo"),
    )
    assert w.run() == 0
    assert load_config(home).timezone == "Europe/Oslo"


def test_the_dream_keeps_the_owners_clock():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from gary.learning.dream import next_dream_at

    # 20:00 on the machine in UTC is 15:00 in New York: the next 03:30 there is 08:30 UTC
    now = datetime(2026, 12, 1, 20, 0)
    machine = datetime.now().astimezone().tzinfo
    found = next_dream_at(
        "03:30",
        now.replace(tzinfo=ZoneInfo("UTC")).astimezone(machine).replace(tzinfo=None),
        "America/New_York",
    )
    in_ny = found.replace(tzinfo=machine).astimezone(ZoneInfo("America/New_York"))
    assert (in_ny.hour, in_ny.minute) == (3, 30)
    assert in_ny.date().isoformat() == "2026-12-02"


def test_a_bad_time_zone_is_refused(tmp_path):
    from gary.config import ConfigError, parse_config

    with pytest.raises(ConfigError, match="unknown time zone"):
        parse_config(tmp_path, 'timezone = "Mars/Base"\n')


def test_session_titles_offer_a_cheap_model_first_and_can_be_off(home):
    from gary.cli.setup import Choice, title_models

    claude = Choice(P.BY_ID["claude"], "claude", {})
    models = title_models([claude], "claude/claude-opus-5-5")
    assert models[0] == "claude/claude-haiku-5-5"
    assert models[1] == "claude/claude-opus-5-5"
    assert len(models) == len(set(models))
    # nothing cheap: the default model comes first
    deepseek = Choice(P.BY_ID["deepseek"], "deepseek", {})
    deepseek.models = ("deepseek-chat", "deepseek-reasoner")
    assert title_models([deepseek], "deepseek/deepseek-reasoner")[0] == "deepseek/deepseek-reasoner"


def test_the_title_model_can_be_changed_and_turned_off_again(home):
    w, _, _, _ = wizard(
        home, [P.KEY, "deepseek", "sk-1", False, "deepseek-chat", "", "", False, False]
    )
    assert w.run() == 0
    assert load_config(home).titles.model == ""
    assert "[titles]" not in (home / "config.toml").read_text()
    w, ask, _, _ = wizard(home, ["titles", "deepseek/deepseek-reasoner", "done"])
    assert w.run() == 0
    assert load_config(home).titles.model == "deepseek/deepseek-reasoner"
    assert any("named by deepseek/deepseek-reasoner" in line for line in ask.said)
    w, ask, _, _ = wizard(home, ["titles", "", "done"])
    assert w.run() == 0
    assert load_config(home).titles.model == ""
    assert "[titles]" not in (home / "config.toml").read_text()
