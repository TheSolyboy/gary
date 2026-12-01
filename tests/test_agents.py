"""Named agents in one Gary: [agents.<id>] in the config, Gary always there, each agent's
model, effort, prompt and memory bank, sessions that belong to one, and the API and CLI."""

from __future__ import annotations

import pytest

from gary.config import ConfigError, parse_config
from gary.configedit import ChangeError, ConfigEditor
from tests import test_serve as serve
from tests.conftest import FAKE_MODEL, FakeProvider, make_agent, text_turn

AGENTS = """
model = "fake/fake-1"
effort = "medium"

[providers.fake]
type = "fake"

[agents.merlin]
name = "Merlin"
colour = "#8F78F0"
model = "fake/fake-2"
effort = "high"
prompt = "agents/merlin.md"

[agents.seneca]
colour = "#5bd68a"
bank = "seneca"
"""


def test_agents_in_the_config_and_gary_is_always_there(home):
    config = parse_config(home, AGENTS)
    assert list(config.agents) == ["gary", "merlin", "seneca"]
    merlin = config.agent("merlin")
    assert (merlin.name, merlin.colour, merlin.model, merlin.effort) == (
        "Merlin",
        "#8f78f0",
        "fake/fake-2",
        "high",
    )
    seneca = config.agent("seneca")
    assert seneca.name == "Seneca" and seneca.model == "fake/fake-1" and seneca.effort == "medium"
    assert seneca.bank == "seneca" and config.agent("merlin").bank == "gary"
    # sessions from before agents, and agents that were removed, are Gary's
    assert config.agent("default").id == "gary" and config.agent("gone").id == "gary"
    # no [agents] at all: Gary alone, as before
    assert list(parse_config(home, 'model = "fake/fake-1"').agents) == ["gary"]


@pytest.mark.parametrize(
    "table, message",
    [
        ('[agents."Bad Id"]\n', "lowercase"),
        ('[agents.x]\ncolour = "orange"\n', "hex colour"),
        ('[agents.x]\nmodel = "nope"\n', "provider/model"),
        ('[agents.x]\neffort = "loud"\n', "effort"),
        ('[agents.x]\nprompt = "../../etc/passwd"\n', "inside the Gary home"),
        ("[agents.x]\nwhat = 1\n", "unknown keys"),
    ],
)
def test_bad_agents_are_refused(home, table, message):
    with pytest.raises(ConfigError, match=message):
        parse_config(home, table)


async def test_an_agents_prompt_and_name_go_into_its_new_sessions(home, store):
    from dataclasses import replace

    (home / "agents").mkdir(parents=True)
    (home / "agents" / "merlin.md").write_text("You plan things carefully.", encoding="utf-8")
    config = parse_config(home, AGENTS)
    provider = FakeProvider([text_turn("Planned."), text_turn("Hi.")])
    merlin = make_agent(replace(config, model="fake/fake-2"), store, provider)
    merlin.agent_id = "merlin"
    session = store.create_session(model=FAKE_MODEL, profile="merlin")
    [_ async for _ in merlin.run_turn(session.id, "plan my week")]
    system = provider.requests[0]["system"]
    assert "In this Gary your name is Merlin." in system and "You plan things carefully." in system
    # Gary's prompt is what it always was
    gary = make_agent(config, store, provider)
    other = store.create_session(model=FAKE_MODEL)
    [_ async for _ in gary.run_turn(other.id, "hi")]
    assert "Who you are" not in provider.requests[1]["system"]


def test_editing_agents_writes_the_table_and_the_prompt_file(home):
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text('# mine\nmodel = "fake/fake-1"\n', encoding="utf-8")
    editor = ConfigEditor(home)
    config, restart = editor.change(
        {"agents": {"merlin": {"name": "Merlin", "colour": "#8f78f0", "prompt_text": "Plan."}}}
    )
    assert restart == [] and config.agent("merlin").prompt == "agents/merlin.md"
    assert (home / "agents" / "merlin.md").read_text(encoding="utf-8") == "Plan.\n"
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "# mine" in text and "[agents.merlin]" in text
    assert editor.prompt_text("agents/merlin.md") == "Plan.\n"
    assert editor.prompt_text("../../etc/passwd") == ""
    config, _ = editor.change({"agents": {"merlin": {"model": "fake/fake-2", "effort": "low"}}})
    assert config.agent("merlin").effort == "low"
    with pytest.raises(ChangeError, match="hex colour"):
        editor.change({"agents": {"merlin": {"colour": "blue"}}})
    with pytest.raises(ChangeError, match="cannot be removed"):
        editor.change({"agents": {"gary": None}})
    with pytest.raises(ChangeError, match="defaults under General"):
        editor.change({"agents": {"gary": {"model": "fake/fake-2"}}})
    config, _ = editor.change({"agents": {"merlin": None}})
    assert list(config.agents) == ["gary"]
    assert "[agents" not in (home / "config.toml").read_text(encoding="utf-8")
    assert (home / "agents" / "merlin.md").exists()  # the prompt stays, like the sessions


# over the API --------------------------------------------------------------------------------

provider = serve.provider
daemon = serve.daemon
api = serve.api


@pytest.fixture
def with_agents(provider, home):
    (home / "config.toml").write_text(AGENTS, encoding="utf-8")
    (home / "agents").mkdir()
    (home / "agents" / "merlin.md").write_text("You plan things carefully.", encoding="utf-8")
    return provider


def test_the_api_lists_agents_and_sessions_belong_to_one(with_agents, api):
    listed = api.get("/v1/agents").json()["agents"]
    assert [a["id"] for a in listed] == ["gary", "merlin", "seneca"]
    merlin = listed[1]
    assert merlin["colour"] == "#8f78f0" and merlin["model"] == "fake/fake-2"
    assert merlin["state"] == "idle"

    made = api.post("/v1/sessions", json={"agent": "merlin"}).json()
    assert made["agent"] == "merlin" and made["profile"] == "merlin"
    assert made["model"] == "fake/fake-2"
    gary = api.post("/v1/sessions", json={}).json()
    assert gary["agent"] == "gary" and gary["profile"] == "default"
    assert api.post("/v1/sessions", json={"agent": "nobody"}).status_code == 400

    with_agents.turns = [text_turn("Planned.")]
    serve.run_turn(api, made["id"], "plan")
    assert "In this Gary your name is Merlin." in with_agents.requests[0]["system"]
    sessions = api.get("/v1/sessions").json()["sessions"]
    assert {s["id"]: s["agent"] for s in sessions}[made["id"]] == "merlin"


def test_agents_are_added_and_removed_through_settings_without_a_restart(with_agents, api):
    changed = api.patch(
        "/v1/config",
        json={
            "agents": {
                "percival": {"name": "Percival", "colour": "#6cb6ff", "prompt_text": "Guard."}
            }
        },
    ).json()
    assert changed["restart"] == []
    assert [a["id"] for a in changed["agents"]] == ["gary", "merlin", "seneca", "percival"]
    assert changed["agents"][3]["prompt_text"] == "Guard.\n"
    made = api.post("/v1/sessions", json={"agent": "percival"}).json()
    with_agents.turns = [text_turn("On guard.")]
    serve.run_turn(api, made["id"], "hello")
    assert "Guard." in with_agents.requests[-1]["system"]
    removed = api.patch("/v1/config", json={"agents": {"percival": None}}).json()
    assert [a["id"] for a in removed["agents"]] == ["gary", "merlin", "seneca"]
    # its session is still there, and belongs to Gary from now on
    again = api.get(f"/v1/sessions/{made['id']}").json()
    assert again["id"] == made["id"]


def test_the_cli_starts_a_session_with_an_agent(with_agents, home, monkeypatch, capsys):
    from gary.cli.main import main

    monkeypatch.setenv("GARY_HOME", str(home))
    with_agents.turns = [text_turn("Planned.")]
    assert main(["--agent", "merlin", "-p", "plan"]) == 0
    assert "Planned." in capsys.readouterr().out
    assert main(["--agent", "nobody", "-p", "x"]) == 2
    assert "no agent named 'nobody'" in capsys.readouterr().err


def test_the_chat_switches_agent_with_a_command(with_agents, home, monkeypatch, capsys):
    """/agent in the chat: lists them, refuses an unknown one, and starts a new session with
    the one picked, which then answers with its own model and prompt."""
    from gary.cli.main import main
    from gary.store import Store

    monkeypatch.setenv("GARY_HOME", str(home))
    monkeypatch.setenv("NO_COLOR", "1")
    with_agents.turns = [text_turn("Seneca here.")]
    typed = iter(["/agent", "/agent nobody", "/agent Seneca", "/agent seneca", "hei", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    monkeypatch.setattr("gary.cli.chat.sys.stdin.isatty", lambda: True, raising=False)
    assert main([]) == 0
    out = capsys.readouterr()
    text = out.out + out.err
    assert "Talking to Gary. Agents: Gary, Merlin, Seneca" in text
    assert "no agent named 'nobody'" in text
    assert "Now talking to Seneca, in a new session." in text
    assert "Already talking to Seneca." in text and "Seneca here." in text
    store = Store(home / "gary.db")
    try:
        used = store.list_sessions()
        assert [s.profile for s in used] == ["seneca"]  # the empty Gary session was dropped
    finally:
        store.close()


def test_the_cli_reads_the_memory_bank_of_the_sessions_agent(with_agents, home):
    """/memory-view in a Seneca session reads Seneca's bank; in Gary's or Merlin's, Gary's."""
    from gary.cli.backend import LocalBackend
    from gary.config import load_config

    config = load_config(home)
    backend = LocalBackend(config, can_ask=False)
    try:
        assert config.agent("seneca").bank == "seneca"
        assert config.agent("merlin").bank == config.memory.bank
        backend.memory_bank = "seneca"
        if backend.runtime.memory is not None:
            assert backend.browser.bank == "seneca"
        backend.memory_bank = None
        assert backend.browser.bank == config.memory.bank
    finally:
        backend.close()
