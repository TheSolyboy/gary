"""Session titles by a small model ([titles] model): the config, the settings API, the naming
itself beside the first turn, and the event the daemon sends the clients."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

import httpx2
import pytest

from gary.agent import titles
from gary.agent.approval import ApprovalPolicy
from gary.agent.loop import Agent
from gary.config import ConfigError, TitlesConfig, load_config, parse_config
from gary.configedit import ChangeError, ConfigEditor
from gary.providers.base import Completed, TextDelta, Usage
from gary.server.info import TOKEN_FILE
from gary.store import title_from_text
from gary.tools.base import ToolRegistry
from tests import test_serve as serve
from tests.conftest import JUDGE_TOML, FakeProvider, collect, text_turn

TITLER = "titler/small-1"


class Titler:
    """The titles model: answers ``answer``, after ``delay`` seconds, or raises ``fail``."""

    name = "titler"

    def __init__(self, answer: str = "Paris weekend plans", delay: float = 0.0) -> None:
        self.answer = answer
        self.delay = delay
        self.fail: Exception | None = None
        self.requests: list[dict[str, Any]] = []

    async def stream(self, **request: Any):
        self.requests.append(request)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail is not None:
            raise self.fail
        yield TextDelta(self.answer)
        yield Completed(
            [{"type": "text", "text": self.answer}], "end_turn", Usage(40, 6), "small-1"
        )

    async def aclose(self) -> None:
        pass


class Registry:
    """The fake provider for the session's model, the titler for the titles model."""

    def __init__(self, main: FakeProvider, titler: Titler) -> None:
        self.main, self.titler = main, titler

    def resolve(self, spec: str):
        name, _, model = spec.partition("/")
        if name == "titler":
            return self.titler, model
        if name == "fake":
            return self.main, model
        raise ConfigError(f"there is no provider '{name}'")

    def media_support(self, spec: str) -> tuple[bool, bool]:
        return True, True

    async def aclose(self) -> None:
        pass


def agent_with(config, store, main: FakeProvider, titler: Titler, model: str = TITLER) -> Agent:
    return Agent(
        config=replace(config, titles=TitlesConfig(model=model)),
        store=store,
        providers=Registry(main, titler),  # type: ignore[arg-type]
        tools=ToolRegistry([]),
        policy=ApprovalPolicy(),
    )


async def owner_turn(agent: Agent, session_id: str, text: str) -> list[Any]:
    return [e async for e in agent.run_turn(session_id, text, speaker="owner")]


async def settle() -> None:
    if titles.running:
        await asyncio.gather(*list(titles.running))


# the config -------------------------------------------------------------------------------------


def test_titles_are_off_unless_a_model_is_set(home):
    assert parse_config(home, "").titles.model == ""
    config = parse_config(home, '[titles]\nmodel = " anthropic/claude-haiku-5-5 "\n')
    assert config.titles.model == "anthropic/claude-haiku-5-5"


@pytest.mark.parametrize(
    "text",
    [
        '[titles]\nmodel = "haiku"\n',
        "[titles]\nmodel = 3\n",
        "[titles]\nfast = true\n",
        "titles = 1\n",
    ],
)
def test_a_bad_titles_table_is_refused(home, text):
    with pytest.raises(ConfigError, match=r"\[titles\]"):
        parse_config(home, text)


def test_the_settings_api_sets_and_clears_the_titles_model(home):
    home.mkdir(parents=True)
    (home / "config.toml").write_text('model = "fake/fake-1"\n', encoding="utf-8")
    editor = ConfigEditor(home)
    config, restart = editor.change({"titles": {"model": "fake/small"}})
    assert config.titles.model == "fake/small" and restart == []
    assert "[titles]" in (home / "config.toml").read_text()
    config, _ = editor.change({"titles": {"model": ""}})
    assert config.titles.model == ""
    assert "[titles]" not in (home / "config.toml").read_text()
    for bad in ({"titles": {"model": "small"}}, {"titles": {"fast": True}}, {"titles": "x"}):
        with pytest.raises(ChangeError, match="titles"):
            editor.change(bad)


# cleaning the answer -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, title",
    [
        ('"Paris weekend plans."', "Paris weekend plans"),
        ("Title: Fixing the parser\n\nIt is about a parser.", "Fixing the parser"),
        ("  **Planlegge tur til Bergen**  ", "Planlegge tur til Bergen"),
        ("\u201cHelg i Paris\u201d", "Helg i Paris"),
        ("", ""),
        ('"."', ""),
    ],
)
def test_the_answer_is_cleaned(raw, title):
    assert titles.clean(raw) == title


def test_a_long_answer_is_cut_at_a_word():
    title = titles.clean("word " * 40)
    assert 0 < len(title) <= 60 and title.endswith("word")


# the naming ------------------------------------------------------------------------------------


async def test_the_first_turn_gets_a_model_title_without_waiting_for_it(config, store):
    main = FakeProvider([text_turn("Here are some ideas.")])
    titler = Titler(delay=0.2)
    named: list[tuple[str, str]] = []
    agent = agent_with(config, store, main, titler)
    agent.on_title = lambda sid, title: named.append((sid, title))
    session = store.create_session(model="fake/fake-1", cwd=".")
    message = "can you help me plan a weekend in Paris\nwith kids"
    await owner_turn(agent, session.id, message)
    # the turn did not wait: the first line is the title until the model answers
    assert store.get_session(session.id).title == title_from_text(message)
    await settle()
    assert store.get_session(session.id).title == "Paris weekend plans"
    assert named == [(session.id, "Paris weekend plans")]
    request = titler.requests[0]
    assert request["model"] == "small-1" and request["tools"] == []
    assert "same language" in request["system"]
    assert message in request["messages"][0]["content"][0]["text"]
    # its tokens count in the month, not in the chat's context meter
    assert store.models_used(session.id) == ["fake/fake-1"]


async def test_only_the_first_turn_is_named(config, store):
    main = FakeProvider([text_turn("One."), text_turn("Two.")])
    titler = Titler()
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, "first")
    await settle()
    await owner_turn(agent, session.id, "second")
    await settle()
    assert len(titler.requests) == 1


async def test_a_rename_meanwhile_is_kept(config, store):
    main = FakeProvider([text_turn("Sure.")])
    titler = Titler(delay=0.2)
    named: list[Any] = []
    agent = agent_with(config, store, main, titler)
    agent.on_title = lambda sid, title: named.append(title)
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, "plan a weekend in Paris")
    store.set_title(session.id, "My own name")
    await settle()
    assert store.get_session(session.id).title == "My own name"
    assert named == []


@pytest.mark.parametrize("problem", ["error", "timeout", "empty", "bad model"])
async def test_a_failure_keeps_the_first_line(config, store, monkeypatch, problem):
    main = FakeProvider([text_turn("Sure.")])
    titler = Titler(answer="" if problem == "empty" else "Paris weekend plans")
    if problem == "error":
        titler.fail = RuntimeError("HTTP 500")
    if problem == "timeout":
        titler.delay = 1.0
        monkeypatch.setattr(titles, "TIMEOUT", 0.05)
    model = "nobody/small" if problem == "bad model" else TITLER
    agent = agent_with(config, store, main, titler, model=model)
    session = store.create_session(model="fake/fake-1", cwd=".")
    events = await owner_turn(agent, session.id, "plan a weekend in Paris")
    await settle()
    assert store.get_session(session.id).title == "plan a weekend in Paris"
    assert not any(type(e).__name__ == "TurnError" for e in events)


async def test_nothing_is_asked_when_no_model_is_set(config, store):
    main = FakeProvider([text_turn("Sure.")])
    titler = Titler()
    agent = agent_with(config, store, main, titler, model="")
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, "plan a weekend in Paris")
    await settle()
    assert titler.requests == []
    assert store.get_session(session.id).title == "plan a weekend in Paris"


async def test_turns_no_human_started_are_not_named(config, store):
    main = FakeProvider([text_turn("Noted."), text_turn("Ran.")])
    titler = Titler()
    agent = agent_with(config, store, main, titler)
    note = store.create_session(model="fake/fake-1", cwd=".")
    await collect(agent, note.id, "a background process ended")  # speaker None
    job = store.create_session(model="fake/fake-1", cwd=".")
    events = [e async for e in agent.run_turn(job.id, "run the job", speaker="job:j1")]
    assert events
    await settle()
    assert titler.requests == []


def test_who_gets_a_title():
    class S:
        kind = None
        parent_id = None

    child, dream, job = S(), S(), S()
    child.parent_id = "parent"
    dream.kind = "dream"
    job.kind = "job"
    assert titles.wanted(TITLER, S(), "owner")
    assert titles.wanted(TITLER, S(), "channel:telegram:1")
    assert not titles.wanted("", S(), "owner")
    assert not titles.wanted(TITLER, child, "owner")
    assert not titles.wanted(TITLER, dream, "owner")
    assert not titles.wanted(TITLER, job, "owner")
    assert not titles.wanted(TITLER, S(), None)
    assert not titles.wanted(TITLER, S(), "job:j1")


# through gary serve ------------------------------------------------------------------------------


@pytest.fixture
def titled_provider(home, monkeypatch):
    from gary.providers import registry

    home.mkdir(parents=True)
    (home / "config.toml").write_text(
        'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\n'
        '[providers.titler]\ntype = "titler"\n[titles]\nmodel = "titler/small-1"\n' + JUDGE_TOML,
        encoding="utf-8",
    )
    fake, titler = FakeProvider(), Titler()
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: fake)
    monkeypatch.setitem(registry.PROVIDER_TYPES, "titler", lambda config: titler)
    return fake


@pytest.fixture
def titled_api(titled_provider, home):
    running = serve.Daemon().start()
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    try:
        with httpx2.Client(
            base_url=f"http://127.0.0.1:{running.port}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        ) as client:
            yield client
    finally:
        running.close()


def test_the_daemon_sends_the_new_title_in_the_turn(titled_api, titled_provider):
    async def slow() -> None:
        await asyncio.sleep(0.5)  # the answer comes after the title

    titled_provider.turns = [[slow, *text_turn("Have fun.")]]
    api = titled_api
    assert api.get("/v1/config").json()["titles"] == {"model": "titler/small-1"}
    assert api.get("/v1/health").json()["api"] >= 23
    session_id = serve.new_session(api)
    got = serve.run_turn(api, session_id, "plan a weekend in Paris")
    sent = [e for e in got if e["type"] == "session_title"]
    assert sent and sent[0]["title"] == "Paris weekend plans"
    assert api.get(f"/v1/sessions/{session_id}").json()["title"] == "Paris weekend plans"
    off = api.patch("/v1/config", json={"titles": {"model": ""}})
    assert off.status_code == 200 and off.json()["titles"] == {"model": ""}


def test_load_config_reads_the_titles_table(home):
    home.mkdir(parents=True)
    (home / "config.toml").write_text('[titles]\nmodel = "fake/small"\n', encoding="utf-8")
    assert load_config(home).titles.model == "fake/small"
