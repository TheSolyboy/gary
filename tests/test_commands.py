from __future__ import annotations

from gary.cli import commands
from gary.cli.commands import COMMAND, HEADING, MODEL, SESSION, MenuContext, ModelGroup
from gary.config import load_config
from gary.store import Session


def names(rows) -> list[str]:
    return [row.label for row in rows]


def session(ident: str, title: str, updated: float = 1_800_000_000.0) -> Session:
    return Session(
        id=ident,
        profile="default",
        title=title,
        model="a/b",
        cwd="",
        created_at=0,
        updated_at=updated,
    )


CONTEXT = MenuContext(
    groups=[
        ModelGroup("claude", commands.SUBSCRIPTION, ("claude-opus-5-5", "claude-sonnet-5-5")),
        ModelGroup("anthropic", commands.KEY, ("claude-opus-5-5", "claude-haiku-5-5")),
        ModelGroup("lokal", commands.NO_KEY, ("qwen3:14b",)),
    ],
    sessions=[
        session("20261123-140211-c4e1", "Testene feiler etter oppgraderingen"),
        session("20261122-091500-9a0b", "Rydd opp etter bygget"),
        session("20261121-180000-77fe", ""),
    ],
    model="claude/claude-sonnet-5-5",
    session_id="20261123-140211-c4e1",
)


def test_a_slash_alone_lists_every_command_in_order():
    rows = commands.menu("/", CONTEXT)
    assert names(rows) == [
        "/help", "/new", "/model", "/effort", "/agent", "/orchestrator", "/resume", "/compress",
        "/fork", "/usage", "/sessions", "/memory-view", "/processes", "/trust", "/vault",
        "/computer", "/artifacts", "/exit",
    ]  # fmt: skip
    assert all(row.kind == COMMAND and row.about for row in rows)
    assert commands.menu_kind("/") == COMMAND


def test_typing_narrows_the_list_and_marks_what_was_typed():
    (row,) = commands.menu("/mo", CONTEXT)
    assert (row.label, row.hint, row.aside) == ("/model", "[name]", "")
    assert row.typed == 3
    assert row.opens and row.text == "/model "  # choosing it opens the list of models

    assert names(commands.menu("/c", CONTEXT)) == ["/compress", "/computer"]
    assert names(commands.menu("/comm", CONTEXT)) == []
    assert names(commands.menu("/MO", CONTEXT)) == ["/model"]
    assert commands.menu("/finnesikke", CONTEXT) == []


def test_aliases_match_too():
    (row,) = commands.menu("/q", CONTEXT)
    assert row.label == "/exit"
    assert row.typed == 0  # nothing of the main name was typed
    assert row.text == "/exit" and row.aside == "/quit"
    assert names(commands.menu("/se", CONTEXT)) == ["/sessions"]


def test_memory_view_has_a_short_alias_and_runs_at_once():
    assert commands.find("/memory").name == "/memory-view"
    assert commands.find("/memory-view").name == "/memory-view"
    assert commands.find("/mem").name == "/memory-view"
    (row,) = commands.menu("/mem", CONTEXT)
    assert row.aside == "/memory" and row.text == "/memory-view" and not row.opens
    assert names(commands.menu("/m", CONTEXT)) == ["/model", "/memory-view"]


def test_find_takes_exact_names_and_unique_starts():
    assert commands.find("/model").name == "/model"
    assert commands.find("/model").name == "/model"
    assert commands.find("/mo").name == "/model"
    assert commands.find("/quit").name == "/exit"
    assert commands.find("/exit").name == "/exit"
    assert commands.find("/finnesikke") is None
    assert commands.find("/") is None  # a slash alone is not a command


def test_models_are_listed_by_provider_with_the_one_in_use_marked():
    rows = commands.menu("/model ", CONTEXT)
    assert commands.menu_kind("/model ") == MODEL
    assert [(row.kind, row.label) for row in rows] == [
        (HEADING, "claude"),
        (MODEL, "claude-opus-5-5"),
        (MODEL, "claude-sonnet-5-5"),
        (HEADING, "anthropic"),
        (MODEL, "claude-opus-5-5"),
        (MODEL, "claude-haiku-5-5"),
        (HEADING, "lokal"),
        (MODEL, "qwen3:14b"),
    ]
    assert rows[0].access == commands.SUBSCRIPTION and rows[3].access == commands.KEY
    assert [row.label for row in rows if row.current] == ["claude-sonnet-5-5"]
    assert rows[2].text == "/model claude/claude-sonnet-5-5"
    assert commands.first_choice(rows) == 2  # the cursor starts on the model in use


def test_models_are_filtered_by_every_word_typed():
    assert names(commands.menu("/model opus", CONTEXT)) == [
        "claude", "claude-opus-5-5", "anthropic", "claude-opus-5-5",
    ]  # fmt: skip
    assert names(commands.menu("/model anthropic hai", CONTEXT)) == [
        "anthropic",
        "claude-haiku-5-5",
    ]
    assert names(commands.menu("/mo qwen", CONTEXT)) == ["lokal", "qwen3:14b"]
    assert commands.menu("/model gpt", CONTEXT) == []
    assert commands.menu_kind("/model gpt") == MODEL  # still a list, with nothing in it


def test_sessions_can_be_completed_for_a_resume():
    rows = commands.menu("/resume ", CONTEXT)
    assert commands.menu_kind("/resume ") == SESSION
    assert names(rows) == ["c4e1", "9a0b", "77fe"]
    assert rows[1].about == "Rydd opp etter bygget"
    assert rows[1].text == "/resume 20261122-091500-9a0b"
    assert rows[2].about == "(untitled)"
    assert rows[0].current and commands.first_choice(rows) == 0
    assert names(commands.menu("/resume bygget", CONTEXT)) == ["9a0b"]
    assert names(commands.menu("/resume 77", CONTEXT)) == ["77fe"]


def test_commands_without_a_list_have_no_menu_after_a_space():
    assert commands.menu("/ny noe", CONTEXT) == []
    assert commands.menu_kind("/ny noe") == ""
    assert commands.menu("hei /modell", CONTEXT) == []
    assert commands.menu_kind("vanlig tekst") == ""


def test_stepping_skips_headings_and_wraps_around():
    rows = commands.menu("/model ", CONTEXT)
    assert commands.step(rows, 2, 1) == 4  # past the heading "anthropic"
    assert commands.step(rows, 1, -1) == 7  # from the first model to the last
    assert commands.step(rows, 7, 1) == 1
    assert commands.step(rows, -1, 1) == 1
    assert commands.step([], -1, 1) == -1
    assert commands.first_choice([]) == -1


def test_help_text_has_every_command():
    text = commands.help_text()
    for command in commands.COMMANDS:
        assert command.name in text
    assert "/model [name]    Switch model" in text


def write(home, text: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(text, encoding="utf-8")


def test_only_providers_that_are_set_up_are_offered(home, monkeypatch):
    write(
        home,
        """
[providers.claude]
type = "anthropic"
subscription = true

[providers.lokal]
type = "openai"
base_url = "http://localhost:11434/v1"
models = ["qwen3:14b", "llama3.3"]
""",
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    config = load_config()

    groups = commands.model_groups(config)

    assert [(g.provider, g.access) for g in groups] == [
        ("claude", commands.SUBSCRIPTION),
        ("lokal", commands.NO_KEY),
    ]  # anthropic and openai have no key; openrouter has a key but no models to offer
    assert groups[0].models == commands.ANTHROPIC_MODELS
    assert groups[1].models == ("qwen3:14b", "llama3.3")
    assert commands.access(config, "anthropic") == commands.MISSING
    assert commands.access(config, "openrouter") == commands.KEY
    assert commands.access(config, "finnesikke") == commands.MISSING


def test_models_that_have_been_used_are_added_to_their_provider(home, monkeypatch):
    write(home, '[providers.anthropic]\nmodels = ["claude-opus-5-5"]\n')
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    config = load_config()

    used = ["openrouter/google/gemini-2.5-pro", "anthropic/claude-opus-5-5", "openai/gpt-x"]
    groups = {g.provider: g for g in commands.model_groups(config, used)}

    assert groups["anthropic"].models == ("claude-opus-5-5",)  # the list in config replaces ours
    assert groups["openrouter"].models == ("google/gemini-2.5-pro",)
    # Used once without a key: still listed, so the session's own model is always there.
    assert groups["openai"].access == commands.MISSING


def test_a_bad_models_list_is_a_config_error(home):
    import pytest

    from gary.config import ConfigError

    write(home, '[providers.anthropic]\nmodels = "claude-opus-5-5"\n')
    with pytest.raises(ConfigError, match="models must be a list"):
        load_config()


def test_agent_lists_the_agents_with_the_one_in_use_marked():
    context = commands.MenuContext(
        agents=[
            ("gary", "Gary", "claude/claude-sonnet-5-5"),
            ("seneca", "Seneca", "claude/claude-opus-5-5"),
        ],
        agent="gary",
    )
    rows = commands.menu("/agent ", context)
    assert [row.label for row in rows] == ["Gary", "Seneca"]
    assert rows[0].current and commands.first_choice(rows) == 0
    assert rows[1].text == "/agent seneca" and rows[1].about == "claude-opus-5-5"
    assert [row.label for row in commands.menu("/agents sen", context)] == ["Seneca"]
    assert commands.menu_kind("/agent ") == commands.AGENT


def test_effort_is_a_list_of_levels_with_the_one_in_use_marked():
    context = commands.MenuContext(effort="", config_effort="medium")
    rows = commands.menu("/effort ", context)
    assert [row.label for row in rows] == ["default", "low", "medium", "high", "xhigh", "max"]
    assert rows[0].current and "medium" in rows[0].about
    assert commands.first_choice(rows) == 0
    assert rows[3].text == "/effort high"

    context.effort = "high"
    rows = commands.menu("/reasoning ", context)
    assert [row.label for row in rows if row.current] == ["high"]
    assert commands.first_choice(rows) == 3
    assert [row.label for row in commands.menu("/effort xh", context)] == ["xhigh"]
    assert commands.menu_kind("/effort ") == commands.EFFORT
    assert commands.find("/reasoning").name == "/effort"
