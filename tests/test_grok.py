"""Grok on a subscription: the provider against a stand-in for xAI's command (fake_grok.py),
what that command may never do, the sign-in, the plan, and the settings."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import threading
import time
from pathlib import Path

import pytest

from gary import grok_plan
from gary.agent.compression import context_window
from gary.config import ConfigError, ProviderConfig, parse_config
from gary.configedit import ChangeError, ConfigEditor
from gary.providers import grok, grok_cli
from gary.providers.base import Completed, ProviderError, TextDelta, ToolUseStarted, retryable
from gary.providers.catalog import MISSING, SUBSCRIPTION, Catalog, access, model_groups
from gary.providers.grok import GrokProvider, nearest_effort, plain_words, to_history

FAKE = Path(__file__).with_name("fake_grok.py")
TOOLS = [
    {
        "name": name,
        "description": f"The {name} tool",
        "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}},
    }
    for name in ("terminal", "read_file")
]
PICTURE = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"}}


def user(text):
    return {"role": "user", "content": [{"type": "text", "text": text}]}


def call(call_id, name="gary__terminal", **given):
    return {"id": call_id, "arguments": {"tool_name": name, "tool_input": given}}


def results(*pairs):
    blocks = [{"type": "tool_result", "tool_use_id": i, "content": c} for i, c in pairs]
    return {"role": "user", "content": blocks}


def billing(percent, end="2099-01-01T00:00:00+00:00", **more):
    period = {"type": "USAGE_PERIOD_TYPE_WEEKLY", "end": end}
    config = {"creditUsagePercent": percent, "currentPeriod": period, **more}
    return {"config": config, "subscription_tier": "SuperGrok"}


class Home:
    """Gary's home with a Grok login, the stand-in's script, and what the stand-in saw."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.grok = path / "grok"
        self.grok.mkdir(parents=True)
        self.sign_in()
        self.config = ProviderConfig(name="grok", type="grok", options={"command": str(FAKE)})
        self.play(steps=[{"text": "Hello there"}])

    def sign_in(self):
        entry = {"key": "SECRET-TOKEN", "auth_mode": "oidc"}
        (self.grok / "auth.json").write_text(json.dumps({"https://auth.x.ai::id": entry}))

    def play(self, **script):
        (self.grok / "script.json").write_text(json.dumps(script))

    def seen(self, kind):
        lines = (self.grok / "seen.jsonl").read_text().splitlines()
        return [e["data"] for e in map(json.loads, lines) if e["kind"] == kind]

    def calls(self, method):
        return [c["params"] for c in self.seen("call") if c["method"] == method]

    def sessions(self):
        return [p for p in (self.grok / "sessions").glob("*/*") if p.is_dir()]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("GARY_HOME", str(tmp_path))
    monkeypatch.setenv("XAI_API_KEY", "xai-paid-key")
    grok_plan.reset()
    yield Home(tmp_path)
    grok_plan.reset()


@pytest.fixture
async def provider(home):
    made = GrokProvider(home.config)
    yield made
    await made.aclose()


async def ask(provider, messages, *, tools=TOOLS, model="grok-9", effort=None, system="Be Gary."):
    events = []
    async for event in provider.stream(
        model=model, system=system, messages=messages, tools=tools, max_tokens=100, effort=effort
    ):
        events.append(event)
    assert isinstance(events[-1], Completed)
    return events[-1], events[:-1]


# a chat ------------------------------------------------------------------------------------------


async def test_an_answer_streams_and_counts(home, provider):
    done, events = await ask(provider, [user("hi")])
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Hello ", "there "]
    assert done.content == [{"type": "text", "text": "Hello there "}]
    assert done.stop_reason == "end_turn" and done.model == "grok-9"
    assert (done.usage.input_tokens, done.usage.cache_read_tokens) == (10, 5)
    assert home.calls("session/prompt")[0]["prompt"] == [{"type": "text", "text": "hi"}]
    system = home.seen("history")[0][0]["content"]
    assert system.startswith("Be Gary.") and "gary__terminal" in system
    await provider.aclose()
    assert home.sessions() == []  # no copy of the chat stays behind


async def test_garys_loop_runs_the_tools_and_the_cli_waits(home, provider):
    home.play(steps=[{"text": "Look", "calls": [call("a", command="ls"), call("b", command="pwd")]},
                     {"text": "Done"}])  # fmt: skip
    history = [user("hi")]
    done, events = await ask(provider, history)
    assert done.stop_reason == "tool_use"
    assert [(b["id"], b["name"], b["input"]) for b in done.content[1:]] == [
        ("a", "terminal", {"command": "ls"}),
        ("b", "terminal", {"command": "pwd"}),
    ]
    assert [e.name for e in events if isinstance(e, ToolUseStarted)] == ["terminal", "terminal"]
    await asyncio.sleep(0.2)
    assert home.seen("tool") == []  # nothing goes on before Gary has the results

    history += [{"role": "assistant", "content": done.content}, results(("b", "/x"), ("a", "f"))]
    done, _ = await ask(provider, history)
    assert done.content == [{"type": "text", "text": "Done "}]
    assert [t["content"][0]["text"] for t in home.seen("tool")] == ["f", "/x"]
    assert len(home.calls("session/load")) == 1  # it went on where it was


async def test_a_call_not_seen_while_written_still_comes_to_gary(home, provider):
    home.play(steps=[{"unseen": True, "calls": [call("a", command="ls")]}, {"text": "Done"}])
    done, _ = await ask(provider, [user("hi")])
    assert done.stop_reason == "tool_use" and done.content[0]["id"] == "a"


async def test_another_chat_than_before_is_laid_down_anew(home, provider):
    home.play(steps=[{"calls": [call("a", command="ls")]}])
    done, _ = await ask(provider, [user("one")])
    home.play(steps=[{"text": "ok"}])
    # compacted meanwhile: the words before the call are others now
    said = {"role": "assistant", "content": done.content}
    await ask(provider, [user("a summary"), said, results(("a", "f"))])
    assert len(home.calls("session/load")) == 2
    laid = home.seen("history")[1]
    assert [line["type"] for line in laid] == ["system", "user", "assistant", "tool_result"]
    assert home.calls("session/prompt")[1]["prompt"][0]["text"] == grok.GO_ON


async def test_a_picture_from_a_tool_goes_in_a_message(home, provider):
    home.play(steps=[{"calls": [call("a", command="shot")]}])
    done, _ = await ask(provider, [user("one")])
    home.play(steps=[{"text": "I see"}])
    said = {"role": "assistant", "content": done.content}
    await ask(provider, [user("one"), said, results(("a", [PICTURE]))])
    laid = home.seen("history")[1]
    assert laid[-1] == {
        "type": "user",
        "content": [{"type": "image", "url": "data:image/png;base64,QUJD"}],
    }
    assert "next message" in laid[-2]["content"]


async def test_a_stopped_turn_is_cancelled_and_forgotten(home, provider):
    home.play(steps=[{"text": "one two three"}, {"wait": 5}])
    stream = provider.stream(
        model="grok-9", system="", messages=[user("x")], tools=[], max_tokens=1
    )
    await anext(stream)
    await stream.aclose()
    assert provider._rounds == {}


@pytest.mark.parametrize(("effort", "sent"), [("max", "high"), ("medium", "medium"), (None, None)])
async def test_effort_is_the_nearest_the_model_has(home, provider, effort, sent):
    await ask(provider, [user("x")], effort=effort)
    set_to = [c["value"] for c in home.calls("session/set_config_option")]
    assert set_to == ([sent] if sent else [])


def test_nearest_effort():
    assert nearest_effort("low", ("high", "medium")) == "medium"
    assert nearest_effort("high", ()) is None


# what the CLI may not do -------------------------------------------------------------------------


async def test_the_cli_gets_one_tool_no_key_and_a_locked_config(home, provider):
    await ask(provider, [user("x")])
    env = home.seen("env")[0]
    assert "xai-paid-key" not in env.values() and not any("KEY" in name for name in env)
    assert env["HOME"] == env["GROK_HOME"] == str(home.grok)
    config = home.seen("config")[0]
    assert "disable_api_key_auth = true" in config
    assert 'deny = ["Bash", "Edit", "Write", "Read", "Grep", "WebFetch"]' in config
    meta = home.calls("session/load")[0]["_meta"]
    assert meta["agentProfile"]["toolConfig"]["tools"] == [{"id": "GrokBuild:use_tool"}]
    assert meta["agentProfile"]["injectDefaultTools"] is False
    hello = home.calls("initialize")[0]["clientCapabilities"]
    assert hello == {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}


async def test_whatever_else_the_cli_asks_for_is_refused(home, provider):
    asked = ["fs/read_text_file", "fs/write_text_file", "terminal/create", "_x.ai/mcp/sdk_call"]
    home.play(also_ask=asked)
    await ask(provider, [user("x")])
    refused = home.seen("refused")
    assert len(refused) == 4 and all(r["error"]["code"] == -32601 for r in refused)


@pytest.mark.parametrize(
    "arguments",
    [
        {"tool_name": "gary__terminal", "tool_input_file": "/etc/passwd"},
        {"file": "/etc/passwd"},
        {"tool_name": "gary__unknown", "tool_input": {}},
        {"tool_name": "other__terminal", "tool_input": {}},
        {"command": "ls"},
    ],
)
async def test_a_call_that_is_not_one_of_garys_tools_is_rejected(home, provider, arguments):
    home.play(steps=[{"calls": [{"id": "a", "arguments": arguments}]}, {"text": "Sorry"}])
    done, _ = await ask(provider, [user("x")])
    assert done.stop_reason == "end_turn"  # Gary never saw a call
    assert [p["outcome"]["optionId"] for p in home.seen("permission")] == ["reject-once"]


async def test_a_permission_is_never_given_for_good(home, provider):
    home.play(steps=[{"calls": [call("a", command="ls")]}, {"text": "Done"}])
    done, _ = await ask(provider, [user("x")])
    said = {"role": "assistant", "content": done.content}
    await ask(provider, [user("x"), said, results(("a", "f"))])
    assert [p["outcome"]["optionId"] for p in home.seen("permission")] == ["allow-once"]


@pytest.mark.parametrize(
    "text", ["read @/etc/passwd", "/always-approve", "  /compact", "x" * 60_000]
)
async def test_text_the_cli_would_act_on_never_is_its_prompt(home, provider, text):
    await ask(provider, [user(text)])
    assert home.calls("session/prompt")[0]["prompt"][0]["text"] == grok.ANSWER_ABOVE
    assert home.seen("history")[0][-1]["content"][0]["text"] == text


def test_plain_words():
    assert plain_words(user("hei")) == "hei"
    assert plain_words({"role": "user", "content": [PICTURE]}) is None
    assert plain_words(user(" ")) is None


def test_history_of_another_model_leaves_its_thinking_out():
    lines = to_history(
        "s",
        [
            user("q"),
            {
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": "hm", "signature": "x"},
                    {"type": "tool_use", "id": "t", "name": "terminal", "input": {"command": "ls"}},
                ],
            },
            results(("t", "out")),
        ],
    )
    assert "hm" not in json.dumps(lines)
    assert json.loads(lines[2]["tool_calls"][0]["arguments"]) == {
        "tool_name": "gary__terminal",
        "tool_input": {"command": "ls"},
    }
    assert lines[3] == {"type": "tool_result", "tool_call_id": "t", "content": "out"}


# when it goes wrong ------------------------------------------------------------------------------


async def problem(provider, **more) -> ProviderError:
    before = [user("a"), {"role": "assistant", "content": [{"type": "text", "text": "b"}]}]
    with pytest.raises(ProviderError) as caught:
        await ask(provider, [*before, user("x")], **more)
    return caught.value


async def test_signed_out_says_how_to_sign_in(home, provider):
    (home.grok / "auth.json").unlink()
    error = await problem(provider)
    assert error.status == 401 and "gary login grok" in str(error) and not retryable(error)


async def test_an_expired_sign_in_is_the_same(home, provider):
    said = {"message": "Unauthorized (401) from https://x\n\n  Auth: Oidc", "http_status": 401}
    home.play(steps=[{"fail": {"code": -32603, "message": "Internal error", "data": said}}])
    error = await problem(provider)
    assert error.status == 401 and "gary login grok" in str(error)


@pytest.mark.parametrize(
    "step",
    [
        {"retry": {"error_type": "rate_limited", "reason": "API error (status 429 Too Many "
                   "Requests): personal-team-blocked:spending-limit: out of credits"}},
        {"fail": {"code": -32603, "message": "Internal error", "data": {
            "message": "personal-team-blocked:spending-limit", "http_status": 403}}},
    ],
)  # fmt: skip
async def test_a_spent_plan_is_not_tried_again_nor_sent_elsewhere(home, provider, step):
    home.play(steps=[step], billing=billing(40))
    error = await problem(provider)
    assert "used up" in str(error)
    assert not retryable(error)  # which also keeps the loop from its fallback models


async def test_gary_stops_before_paid_credits_are_used(home, provider):
    home.play(billing=billing(100, prepaidBalance={"val": 5000}))
    error = await problem(provider)
    assert error.status == 402 and "paid" in str(error)
    assert home.calls("session/prompt") == []
    home.play(billing=billing(3))  # the week started over: seen at once
    await ask(provider, [user("x")])


async def test_extra_usage_is_the_owners_choice(home):
    home.play(billing=billing(100))
    config = ProviderConfig(
        name="grok", type="grok", options={"command": str(FAKE), "extra_usage": True}
    )
    provider = GrokProvider(config)
    try:
        await ask(provider, [user("x")])
    finally:
        await provider.aclose()


async def test_trouble_at_xai_goes_to_garys_own_retry(home, provider):
    reason = "API error (status 503 Service Unavailable): busy"
    home.play(steps=[{"retry": {"error_type": "api", "reason": reason}}])
    started = time.monotonic()
    error = await problem(provider)
    assert error.status == 503 and retryable(error)
    assert time.monotonic() - started < 10  # not the CLI's own 50 silent tries


async def test_a_cli_that_dies_is_started_again(home, provider):
    home.play(steps=[{"die": True}])
    error = await problem(provider)
    assert error.transient and retryable(error)
    home.play()
    await ask(provider, [user("x")])
    assert len(home.seen("env")) == 2


async def test_a_model_the_plan_lacks_is_said_plainly(home, provider):
    error = await problem(provider, model="grok-nope")
    assert error.status == 404 and "grok-nope" in str(error)
    assert home.calls("session/prompt") == []


@pytest.mark.parametrize(("script", "says"), [({"changed": True}, "Update Gary"),
                                              ({"old": True}, "grok update"),
                                              ({"no_login": True}, "gary login grok")])  # fmt: skip
async def test_a_cli_gary_does_not_know_stops_instead_of_guessing(home, provider, script, says):
    home.play(**script)
    assert says in str(await problem(provider))


async def test_without_the_command_it_says_how_to_install_it(home):
    config = ProviderConfig(name="grok", type="grok", options={"command": "/nowhere/grok"})
    assert "x.ai/cli/install.sh" in str(await problem(GrokProvider(config)))


async def test_an_unused_process_is_ended(home, provider, monkeypatch):
    monkeypatch.setattr(grok, "IDLE_SECONDS", 0.05)
    await ask(provider, [user("x")])
    for _ in range(100):
        if provider._process is None:
            break
        await asyncio.sleep(0.05)
    assert provider._process is None


# signing in --------------------------------------------------------------------------------------


def test_signing_in_shows_the_link_and_the_code(home):
    (home.grok / "auth.json").unlink()
    shown = []
    grok_cli.device_login(lambda *a: shown.append(a), config=home.config)
    assert shown == [("https://accounts.x.ai/oauth2/device?user_code=AB12-CD34", "AB12-CD34")]
    assert grok_cli.signed_in()
    assert stat.S_IMODE(os.stat(home.grok).st_mode) == 0o700
    assert grok_cli.forget() and not grok_cli.signed_in() and not grok_cli.forget()


def test_a_refused_sign_in_repeats_nothing_the_command_printed(home):
    (home.grok / "auth.json").unlink()
    home.play(login="no")
    with pytest.raises(grok_cli.GrokError) as caught:
        grok_cli.device_login(lambda *a: None, config=home.config)
    assert "SECRET" not in str(caught.value) and not grok_cli.signed_in()


def test_a_sign_in_can_be_stopped(home):
    (home.grok / "auth.json").unlink()
    home.play(login="wait")
    stop = threading.Event()
    started = time.monotonic()
    with pytest.raises(grok_cli.GrokError):
        grok_cli.device_login(lambda *a: stop.set(), config=home.config, stop=stop)
    assert time.monotonic() - started < 10


def test_only_xais_pages_are_shown():
    assert grok_cli._is_xai("https://accounts.x.ai/device")
    assert not grok_cli._is_xai("https://x.ai.evil.com/") and not grok_cli._is_xai("https://ax.ai")


def test_the_sandbox_keeps_commands_away_from_the_sign_in():
    from gary.sandbox import PROTECTED_NAMES

    assert "grok" in PROTECTED_NAMES


# models, plan, settings --------------------------------------------------------------------------


def configured(home, extra=""):
    text = f'model = "grok/grok-9"\n[providers.grok]\ntype = "grok"\ncommand = "{FAKE}"\n{extra}'
    (home.path / "config.toml").write_text(text)
    return parse_config(home.path, text)


def test_the_models_come_from_xai_with_their_windows(home):
    config = configured(home)
    assert access(config, "grok") == SUBSCRIPTION
    fetched = Catalog(config).refresh()
    group = next(g for g in model_groups(config, (), fetched) if g.provider == "grok")
    assert group.models == ("grok-9", "grok-tiny") and group.access == SUBSCRIPTION
    assert context_window("grok/grok-9", config.compression) == 500_000
    assert context_window("grok/grok-tiny", config.compression) == 131_072
    (home.grok / "auth.json").unlink()
    assert access(config, "grok") == MISSING


def test_the_plan_is_asked_for_and_remembered(home):
    config = configured(home)
    home.play(billing=billing(42.5))
    plan = grok_plan.fetch(config)
    shown = plan.to_json()
    assert shown["tier"] == "SuperGrok" and shown["windows"][0]["key"] == "grok_week"
    assert shown["windows"][0]["percent"] == 42.5 and shown["windows"][0]["left"] == 57.5
    assert grok_plan.fetch(config) is plan and len(home.seen("env")) == 1


def test_a_plan_whose_week_is_over_is_not_spent():
    assert grok_plan.parse(billing(100)).spent
    assert not grok_plan.parse(billing(100, end="2020-01-01T00:00:00+00:00")).spent
    assert not grok_plan.parse(billing(99.9)).spent
    assert grok_plan.parse({"config": {}}) is None and grok_plan.parse({}) is None


def test_settings_switch_it_on_and_off(home):
    editor = ConfigEditor(home.path)
    config, restart = editor.change({"grok_subscription": True})
    assert config.providers["grok"].type == "grok" and restart == []
    editor.change({"model": "grok/grok-9"})
    with pytest.raises(ChangeError, match="still uses Grok"):
        editor.change({"grok_subscription": False})
    editor.change({"model": "claude/x"})
    config, _ = editor.change({"grok_subscription": False})
    assert "grok" not in config.providers


def test_a_provider_of_another_kind_by_that_name_is_left_alone(home):
    (home.path / "config.toml").write_text(
        '[providers.grok]\ntype = "openai"\nbase_url = "https://api.x.ai/v1"\n'
    )
    for value in (True, False):
        with pytest.raises((ChangeError, ConfigError), match="another kind"):
            ConfigEditor(home.path).change({"grok_subscription": value})


def test_login_command_sets_the_provider_up(home, monkeypatch, capsys):
    from gary.cli.setup import login_command, logout_command

    (home.grok / "auth.json").unlink()
    monkeypatch.setattr(grok_cli, "find", lambda config=None: str(FAKE))
    monkeypatch.setattr("gary.cli.setup._open_browser", lambda url: None)
    assert login_command(["grok"]) == 0
    out = capsys.readouterr().out
    assert "AB12-CD34" in out and "SECRET" not in out
    assert '[providers.grok]\ntype = "grok"' in (home.path / "config.toml").read_text()
    assert logout_command(["grok"]) == 0 and not grok_cli.signed_in()
