"""The settings API: config.toml changed with its comments kept, checked by the loader first,
written atomically; secrets in .env that are never read back."""

from __future__ import annotations

import os
import stat

import pytest

from gary.config import load_config
from gary.configedit import ChangeError, ConfigEditor
from tests import test_serve as serve

HAND_WRITTEN = """\
# Alex's Gary. Keep this comment.
model = "fake/fake-1"   # the everyday model

[providers.fake]
type = "fake"

# servers
[mcp_servers.notes]
url = "http://127.0.0.1:9/mcp"   # a dead one, on purpose

[memory]
enabled = false
bank = "gary"
"""


@pytest.fixture
def editor(home):
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(HAND_WRITTEN, encoding="utf-8")
    return ConfigEditor(home)


def test_a_change_keeps_comments_order_and_the_rest(editor, home):
    config, restart = editor.change({"model": "fake/fake-2", "effort": "high"})
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "# Alex's Gary. Keep this comment." in text
    assert 'model = "fake/fake-2"   # the everyday model' in text
    assert "# a dead one, on purpose" in text
    assert (
        text.index("[providers.fake]") < text.index("[mcp_servers.notes]") < text.index("[memory]")
    )
    assert config.model == "fake/fake-2" and config.effort == "high"
    assert restart == []
    assert load_config(home).effort == "high"
    editor.change({"effort": None})
    assert "effort" not in (home / "config.toml").read_text(encoding="utf-8")


def test_memory_and_mcp_changes_say_they_need_a_restart(editor, home):
    config, restart = editor.change(
        {
            "memory": {"enabled": True, "bank": "test-bank"},
            "mcp_servers": {"notes": {"enabled": False}},
        }
    )
    assert sorted(restart) == ["mcp_servers", "memory"]
    assert config.memory.enabled and config.memory.bank == "test-bank"
    assert config.mcp_servers["notes"].enabled is False
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "enabled = false" in text.split("[mcp_servers.notes]")[1].split("[memory]")[0]


@pytest.mark.parametrize(
    "change, message",
    [
        ({"model": "no-slash"}, "provider/model"),
        ({"effort": "loud"}, "effort must be"),
        ({"memory": {"bank": "../x"}}, "bank"),
        ({"memory": {"enabled": "yes"}}, "true or false"),
        ({"mcp_servers": {"ghost": {"enabled": True}}}, "no MCP server"),
        ({"approval": {"mode": "sometimes"}}, "ask, deny or allow"),
        ({"serve": {"port": 1}}, "cannot be changed here"),
        ({}, "at least one"),
    ],
)
def test_bad_changes_are_refused_and_nothing_is_written(editor, home, change, message):
    before = (home / "config.toml").read_bytes()
    with pytest.raises(ChangeError, match=message):
        editor.change(change)
    assert (home / "config.toml").read_bytes() == before


def test_the_loader_has_the_last_word(editor, home):
    # a value the editor lets through but the loader refuses: nothing is written
    (home / "config.toml").write_text(
        HAND_WRITTEN + "\n[compression]\nthreshold = 0.5\n", encoding="utf-8"
    )
    before = (home / "config.toml").read_bytes()
    editor.sections["compression"] = lambda doc, value: doc["compression"].update(value)
    with pytest.raises(ChangeError, match="threshold"):
        editor.change({"compression": {"threshold": 7}})
    assert (home / "config.toml").read_bytes() == before


def test_the_file_mode_is_kept(editor, home):
    os.chmod(home / "config.toml", 0o640)
    editor.change({"model": "fake/fake-3"})
    assert stat.S_IMODE((home / "config.toml").stat().st_mode) == 0o640
    assert not [p for p in home.iterdir() if p.name.startswith(".config.toml.")]


def test_secrets_are_written_600_and_never_read_back(editor, home, monkeypatch):
    monkeypatch.delenv("GARY_TELEGRAM_TOKEN", raising=False)
    (home / ".env").write_text("# mine\nOTHER=keep\n", encoding="utf-8")
    assert editor.secrets()["GARY_TELEGRAM_TOKEN"] is False
    editor.set_secret("GARY_TELEGRAM_TOKEN", "123:fake-token")
    env = (home / ".env").read_text(encoding="utf-8")
    assert "# mine" in env and "OTHER=keep" in env and "GARY_TELEGRAM_TOKEN=123:fake-token" in env
    assert stat.S_IMODE((home / ".env").stat().st_mode) == 0o600
    assert editor.secrets()["GARY_TELEGRAM_TOKEN"] is True
    assert os.environ["GARY_TELEGRAM_TOKEN"] == "123:fake-token"
    editor.set_secret("GARY_TELEGRAM_TOKEN", "456:other")
    assert (home / ".env").read_text(encoding="utf-8").count("GARY_TELEGRAM_TOKEN") == 1
    editor.set_secret("GARY_TELEGRAM_TOKEN", None)
    assert "GARY_TELEGRAM_TOKEN" not in (home / ".env").read_text(encoding="utf-8")
    assert "GARY_TELEGRAM_TOKEN" not in os.environ
    with pytest.raises(ChangeError, match="not a secret"):
        editor.set_secret("PATH", "/tmp")
    with pytest.raises(ChangeError, match="one line"):
        editor.set_secret("GARY_DISCORD_TOKEN", "a\nb")


# over the API --------------------------------------------------------------------------------


def test_the_claude_subscription_is_switched_on_and_off(editor, home):
    config, restart = editor.change({"claude_subscription": True})
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "[providers.claude]" in text and "subscription = true" in text
    assert config.providers["claude"].options.get("subscription") is True
    assert restart == []  # the next turn builds the provider
    assert editor.change({"claude_subscription": True})[0].providers["claude"]  # twice is once
    # while something uses it, it stays
    editor.change({"model": "claude/claude-sonnet-5-5"})
    with pytest.raises(ChangeError, match="still uses the Claude subscription"):
        editor.change({"claude_subscription": False})
    config, _ = editor.change({"model": "fake/fake-1", "claude_subscription": False})
    assert "claude" not in config.providers
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "providers.claude" not in text and "[providers.fake]" in text
    assert "# Alex's Gary. Keep this comment." in text
    with pytest.raises(ChangeError, match="true or false"):
        editor.change({"claude_subscription": "yes"})


provider = serve.provider
daemon = serve.daemon
api = serve.api


def test_the_settings_api_reads_changes_and_applies(api, home, monkeypatch):
    monkeypatch.delenv("GARY_DISCORD_TOKEN", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    state = api.get("/v1/config").json()
    assert state["model"] == "fake/fake-1" and state["approval"]["mode"] == "ask"
    assert state["secrets"]["GARY_DISCORD_TOKEN"] is False and state["restart"] == []
    changed = api.patch("/v1/config", json={"model": "fake/fake-9", "effort": "low"}).json()
    assert changed["model"] == "fake/fake-9" and changed["restart"] == []
    # applied without a restart: a new session starts with it
    assert api.post("/v1/sessions", json={}).json()["model"] == "fake/fake-9"
    assert api.get("/v1/status").json()["model"] == "fake/fake-9"
    later = api.patch("/v1/config", json={"memory": {"auto_retain": False}}).json()
    assert later["restart"] == ["memory"]
    # changed back: nothing waits for a restart any more
    back = api.patch("/v1/config", json={"memory": {"auto_retain": True}}).json()
    assert back["restart"] == []
    bad = api.patch("/v1/config", json={"effort": "loud"})
    assert bad.status_code == 400 and "effort" in bad.json()["error"]

    key = api.put("/v1/config/secrets/OPENAI_API_KEY", json={"value": "sk-fake-test"}).json()
    assert key["restart"] == ["secrets"]
    assert api.delete("/v1/config/secrets/OPENAI_API_KEY").json()["restart"] == []
    put = api.put("/v1/config/secrets/GARY_DISCORD_TOKEN", json={"value": "fake.discord.token"})
    assert put.status_code == 200 and put.json()["secrets"]["GARY_DISCORD_TOKEN"] is True
    assert "fake.discord.token" not in put.text
    assert "fake.discord.token" not in api.get("/v1/config").text
    assert (
        api.delete("/v1/config/secrets/GARY_DISCORD_TOKEN").json()["secrets"]["GARY_DISCORD_TOKEN"]
        is False
    )
    assert api.put("/v1/config/secrets/HOME", json={"value": "x"}).status_code == 400


def test_settings_show_the_providers_and_the_claude_code_login(api, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    state = api.get("/v1/config").json()["providers"]
    assert {"name": "fake", "type": "fake", "access": "none"} in state["list"]
    assert state["subscription"] is None and state["claude_code_login"] is False
    (tmp_path / "claude").mkdir()
    (tmp_path / "claude" / ".credentials.json").write_text(
        '{"claudeAiOauth": {"accessToken": "not-a-real-token"}}', encoding="utf-8"
    )
    on = api.patch("/v1/config", json={"claude_subscription": True}).json()["providers"]
    assert on["subscription"] == "claude" and on["claude_code_login"] is True
    assert {"name": "claude", "type": "anthropic", "access": "subscription"} in on["list"]
    assert "not-a-real-token" not in api.get("/v1/config").text


def test_approval_mode_applies_at_once(api):
    changed = api.patch("/v1/config", json={"approval": {"mode": "deny"}}).json()
    assert changed["approval"]["mode"] == "deny" and changed["restart"] == []


def test_approval_mode_goes_back_from_deny_to_ask(api, provider, tmp_path):
    """Settings switched to deny and back to ask: the daemon asks again, without a restart."""
    from tests.conftest import text_turn, tool_turn

    (tmp_path / "keep").mkdir()
    provider.turns = [
        tool_turn(("t1", "terminal", {"command": "rm -rf keep"})),
        text_turn("Left it."),
    ]
    api.patch("/v1/config", json={"approval": {"mode": "deny"}})
    back = api.patch("/v1/config", json={"approval": {"mode": "ask"}}).json()
    assert back["approval"]["mode"] == "ask" and back["restart"] == []
    session = serve.new_session(api)
    seen = []
    body = {"text": "tidy", "cwd": str(tmp_path)}
    with api.stream("POST", f"/v1/sessions/{session}/turns", json=body) as response:
        for event in serve.events(response):
            seen.append(event["type"])
            if event["type"] == "approval_needed":
                api.post(
                    f"/v1/sessions/{session}/approvals/{event['id']}", json={"approved": False}
                )
    assert "approval_needed" in seen
    assert (tmp_path / "keep").is_dir()


def test_the_web_ui_and_the_mascot_are_switched_from_the_api(tmp_path):
    from gary.configedit import ChangeError, ConfigEditor

    (tmp_path / "config.toml").write_text("# mine\n[serve]\nport = 7517 # kept\n", encoding="utf-8")
    editor = ConfigEditor(tmp_path)
    config, restart = editor.change({"serve": {"web": False}, "ui": {"mascot": False}})
    assert config.serve_web is False and config.ui.mascot is False
    assert restart == ["serve"]
    text = (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert "port = 7517 # kept" in text and "# mine" in text
    for bad in ({"serve": {"port": 1}}, {"serve": {"web": "no"}}, {"ui": {}}, {"ui": "off"}):
        try:
            editor.change(bad)
        except ChangeError:
            continue
        raise AssertionError(f"{bad} was taken")
