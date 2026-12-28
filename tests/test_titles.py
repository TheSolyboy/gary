"""Session titles by a small model ([titles] model): the config, the settings API, the naming
itself beside the first turn, and the event the daemon sends the clients."""

from __future__ import annotations

import asyncio
import time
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
    """The titles model: answers ``answer``, after ``delay`` seconds, or raises ``fail``.
    ``script``: what the next requests get instead, in turn: an answer, (answer, stop reason)
    or an exception."""

    name = "titler"

    def __init__(self, answer: str = "Paris weekend plans", delay: float = 0.0) -> None:
        self.answer = answer
        self.delay = delay
        self.fail: Exception | None = None
        self.script: list[Any] = []
        self.requests: list[dict[str, Any]] = []

    async def stream(self, **request: Any):
        self.requests.append(request)
        if self.delay:
            await asyncio.sleep(self.delay)
        answer, stop = self.answer, "end_turn"
        if self.script:
            step = self.script.pop(0)
            if isinstance(step, Exception):
                raise step
            answer, stop = step if isinstance(step, tuple) else (step, "end_turn")
        elif self.fail is not None:
            raise self.fail
        if answer:
            yield TextDelta(answer)
        yield Completed([{"type": "text", "text": answer}], stop, Usage(40, 6), "small-1")

    def read(self, index: int = 0) -> str:
        """What request ``index`` gave the model to read."""
        return self.requests[index]["messages"][0]["content"][0]["text"]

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


def namer(main: FakeProvider, *answers: Any) -> None:
    """What the chat's own model says when it is asked for a title (its turns are apart)."""
    main.routes["You name chat sessions"] = [
        [a] if isinstance(a, Exception) else text_turn(a) for a in answers
    ]


async def settle() -> None:
    while titles.running:
        await asyncio.gather(*list(titles.running))


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    """No real waits between tries."""
    monkeypatch.setattr(titles, "BACKOFF", (0.01, 0.01))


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
    namer(main, *[RuntimeError("down")] * 2)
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


# why titles were not written (TASK 5, A) --------------------------------------------------------
#
# Each test below failed on eb2754d: the title stayed the cut first line.

LOG = "x" * 80 + "\n"
PASTED = "Here is the log:\n" + LOG * 60 + "Why does the backup job fail every night?"


async def test_a_passing_failure_is_tried_again(config, store):
    """An overloaded or rate-limited model, a dropped connection, a slow answer: the title
    request was sent once, and any failure kept the first line."""
    from gary.providers.base import ProviderError

    main = FakeProvider([text_turn("Sure.")])
    titler = Titler()
    titler.script = [
        ProviderError("overloaded", status=529),
        ProviderError("rate limited", status=429, retry_after=0.01),
        "Paris weekend plans",
    ]
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, "plan a weekend in Paris with the kids")
    await settle()
    assert store.get_session(session.id).title == "Paris weekend plans"
    assert len(titler.requests) == 3


async def test_a_slow_answer_is_waited_for_and_tried_again(config, store, monkeypatch):
    monkeypatch.setattr(titles, "TIMEOUT", 0.05)

    class SlowOnce(Titler):
        async def stream(self, **request: Any):
            self.delay = 1.0 if not self.requests else 0.0
            async for item in super().stream(**request):
                yield item

    main = FakeProvider([text_turn("Sure.")])
    titler = SlowOnce()
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, "plan a weekend in Paris with the kids")
    await settle()
    assert store.get_session(session.id).title == "Paris weekend plans"
    assert len(titler.requests) == 2


async def test_the_question_after_a_pasted_block_is_read(config, store):
    """A long first message: the model read its first 2000 characters only, so a question
    after a pasted log or file never reached it."""
    main = FakeProvider([text_turn("The disk is full.")])
    titler = Titler("Nightly backup failure")
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, PASTED)
    await settle()
    read = titler.read()
    assert "Why does the backup job fail every night?" in read and "Here is the log:" in read
    assert len(read) < 2400
    assert store.get_session(session.id).title == "Nightly backup failure"


async def test_a_reply_instead_of_a_title_is_not_taken(config, store):
    """A long message with instructions in it: the model answered it instead of naming it.
    Cut off at the token limit, that is no title; the answer of the turn helps the next try."""
    main = FakeProvider([text_turn("I checked the backup log: the disk is full.")])
    titler = Titler()
    titler.script = [
        ("```bash\ndf -h /backup\n", "max_tokens"),
        "Backup disk full",
    ]
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, PASTED)
    await settle()
    assert store.get_session(session.id).title == "Backup disk full"
    assert "do not answer it" in titler.requests[0]["system"]
    assert "<conversation>" in titler.read(0)
    assert "the disk is full" in titler.read(1)


async def test_a_model_that_thinks_past_the_limit_is_not_a_failure_for_good(config, store):
    """A model that spends its few tokens before any text (64 were allowed) gave nothing."""
    main = FakeProvider([text_turn("Here is a plan for Paris.")])
    titler = Titler()
    titler.script = [("", "max_tokens"), "Paris weekend plans"]
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, "plan a weekend in Paris with the kids")
    await settle()
    assert titler.requests[0]["max_tokens"] >= 200
    assert store.get_session(session.id).title == "Paris weekend plans"


@pytest.mark.parametrize(
    "raw, title",
    [
        ("```\nBackup fails nightly\n```", "Backup fails nightly"),
        ("Title:\nBackup fails nightly", "Backup fails nightly"),
        ("**Title:** Fixing the parser", "Fixing the parser"),
        ("Here is a title: Backup fails nightly", "Backup fails nightly"),
        ("---\n# Backup fails nightly", "Backup fails nightly"),
    ],
)
def test_an_answer_with_a_fence_or_a_label_line_gives_its_title(raw, title):
    """These came out empty (no title) or as the label."""
    assert titles.clean(raw) == title


@pytest.mark.parametrize("text", ["hei", "/standup", "", "  ", "/review it"])
def test_a_message_that_says_too_little_waits_for_the_answer(text):
    assert titles.thin(text)


@pytest.mark.parametrize("text", ["plan a weekend", "/review the pull request now"])
def test_a_message_with_words_is_named_at_once(text):
    assert not titles.thin(text)


async def test_a_short_message_is_named_from_the_answer_too(config, store):
    """\"hei\" or a file alone: the model had nothing to name, and named it \"Greeting\"."""
    main = FakeProvider([text_turn("Hei! Vil du at jeg ser på backupen fra i natt?")])
    titler = Titler("Backup fra i natt")
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, "hei")
    await settle()
    assert len(titler.requests) == 1
    assert "<person>\nhei\n</person>" in titler.read() and "backupen" in titler.read()
    assert store.get_session(session.id).title == "Backup fra i natt"


async def test_no_title_shows_no_half_sentence_and_says_why_in_the_log(config, store, caplog):
    from gary.providers.base import ProviderError

    main = FakeProvider([text_turn("The disk is full.")])
    titler = Titler()
    titler.fail = ProviderError("HTTP 401", status=401)
    namer(main, *[ProviderError("HTTP 401", status=401)] * 2)
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    with caplog.at_level("WARNING", logger="gary.agent.titles"):
        await owner_turn(agent, session.id, PASTED.replace("\n", " ", 1))
        await settle()
    title = store.get_session(session.id).title
    assert title.startswith("\u201c") and title.endswith("\u2026\u201d") and len(title) <= 60
    lines = [r.getMessage() for r in caplog.records if r.name == "gary.agent.titles"]
    assert len(lines) == 1 and lines[0].startswith(f"session title for {session.id} not written:")
    assert "titler/small-1 failed, HTTP 401" in lines[0]
    assert len(titler.requests) == 2  # no retry for a 401: once at once, once after the answer
    assert "backup" not in lines[0]


async def test_a_rename_before_the_answer_stops_the_second_question(config, store):
    main = FakeProvider([text_turn("Hei!")])
    titler = Titler()
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    turn = agent.run_turn(session.id, "hei", speaker="owner")
    async for event in turn:
        if type(event).__name__ == "TextDelta":
            store.set_title(session.id, "Mine")
    await settle()
    assert titler.requests == [] and store.get_session(session.id).title == "Mine"


async def test_a_voice_turn_is_named(config, store):
    main = FakeProvider([text_turn("Det blir sol i morgen.")])
    titler = Titler("V\u00e6ret i morgen")
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    events = [
        e
        async for e in agent.run_turn(
            session.id, "hvordan blir været i morgen", speaker="owner", voice=True
        )
    ]
    assert events
    await settle()
    assert store.get_session(session.id).title == "V\u00e6ret i morgen"


# when the titles model cannot be asked (28 December 2026) ----------------------------------------
#
# The API account behind [titles] model ran out of credits: every request came back as HTTP 400,
# every new chat kept its first words as title, and the log said no more than "HTTP 400".

BROKE = "Your credit balance is too low to access the Anthropic API."


def broke():
    from gary.providers.base import ProviderError

    return ProviderError(f"anthropic answered with error 400: {BROKE}", status=400)


async def test_the_chats_own_model_names_it_when_the_titles_model_fails(config, store, caplog):
    main = FakeProvider([text_turn("Sure.")])
    namer(main, "Paris with kids")
    titler = Titler()
    titler.fail = broke()
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    with caplog.at_level("WARNING", logger="gary.agent.titles"):
        await owner_turn(agent, session.id, "plan a weekend in Paris with the kids")
        await settle()
    assert store.get_session(session.id).title == "Paris with kids"
    assert len(titler.requests) == 1  # not tried again: more tries give no credits
    (line,) = [r.getMessage() for r in caplog.records if r.name == "gary.agent.titles"]
    assert BROKE in line and "asked fake/fake-1 instead" in line and "weekend" not in line


async def test_a_chat_nobody_could_name_is_tried_again_on_its_next_message(config, store):
    main = FakeProvider([text_turn("Sure."), text_turn("Two.")])
    namer(main, broke(), broke())
    titler = Titler()
    titler.script = [broke(), broke()]
    agent = agent_with(config, store, main, titler)
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, "plan a weekend in Paris")
    await settle()
    assert store.get_session(session.id).title == "plan a weekend in Paris"
    await owner_turn(agent, session.id, "and a hotel")
    await settle()
    assert store.get_session(session.id).title == "Paris weekend plans"
    assert "plan a weekend in Paris" in titler.read(-1) and "Sure." in titler.read(-1)


async def test_a_chat_with_a_name_of_its_own_is_not_named_on_a_later_message(config, store):
    main = FakeProvider([text_turn("One."), text_turn("Two.")])
    titler = Titler()
    agent = agent_with(config, store, main, titler, model="")
    session = store.create_session(model="fake/fake-1", cwd=".")
    await owner_turn(agent, session.id, "plan a weekend in Paris")
    store.set_title(session.id, "Mine")
    agent.config = replace(agent.config, titles=TitlesConfig(model=TITLER))
    await owner_turn(agent, session.id, "and a hotel")
    await settle()
    assert titler.requests == [] and store.get_session(session.id).title == "Mine"


def test_later_tries_have_an_end():
    assert [titles.again("s-end") for _ in range(4)] == [True, True, True, False]


def test_the_routes_never_lead_to_another_paid_service(config):
    from gary.config import ProviderConfig

    def entry(name, kind="anthropic", **more):
        return ProviderConfig(name=name, type=kind, **more)

    providers = {
        "anthropic": entry("anthropic"),
        "work": entry("work", api_key="k"),
        "proxy": entry("proxy", base_url="http://x", options={"subscription": True}),
        "claude": entry("claude", options={"subscription": True}),
    }
    config = replace(
        config, providers=providers, titles=TitlesConfig(model="anthropic/claude-haiku-5-5")
    )
    assert titles.routes(config, "claude/claude-opus-5-6") == [
        "anthropic/claude-haiku-5-5",
        "claude/claude-haiku-5-5",
        "claude/claude-opus-5-6",
    ]


def test_the_reason_never_repeats_a_key_or_the_message():
    from gary.providers.base import ProviderError

    text = titles.conversation("my secret plan for Paris")
    assert BROKE in titles._reason(broke(), text)
    key = ProviderError("bad key sk-abc", status=401)
    echo = ProviderError("invalid: 'my secret plan for Paris'", status=400)
    assert titles._reason(key, text) == "HTTP 401"
    assert titles._reason(echo, text) == "HTTP 400"


# gary sessions retitle ---------------------------------------------------------------------------

LONG = (
    "Jeg trenger en mobilholder til bilen som ikke faller av når det er kaldt og veien er humpete"
)


def chat(store, first, title=None, *, speaker="owner", answer="Here you go.", **row):
    session = store.create_session(model="fake/fake-1")
    store.add_message(
        session.id, "user", [{"type": "text", "text": first}], speaker=speaker, said=first
    )
    store.add_message(session.id, "assistant", [{"type": "text", "text": answer}])
    store.set_title(session.id, title_from_text(first) if title is None else title)
    for key, value in row.items():
        store.conn.execute(f"UPDATE sessions SET {key} = ? WHERE id = ?", (value, session.id))
    return session.id


@pytest.fixture
def left(config, store):
    """Three chats without a title of their own, and all the kinds that must be left alone."""
    named = {
        chat(store, LONG),
        chat(store, "Hva skjer her?"),
        chat(store, LONG, "Jeg trenger en mobilholder til bilen som ikke faller av når..."),
    }
    others = [
        chat(store, LONG, "Mobilholder"),
        chat(store, LONG, "Min egen tittel"),
        chat(store, "Run the job", speaker="job:j1"),
        chat(store, "Dream", kind="dream"),
        chat(store, "A note", speaker=None),
    ]
    main_id = store.create_orchestrator(
        name="Hva skjer her?", model="fake/fake-1", profile="gary"
    ).id
    return named, {sid: store.get_session(sid).title for sid in [*others, main_id]}


def run(config, store, monkeypatch, titler, **how):
    from gary.cli.retitle import retitle
    from gary.providers import registry

    monkeypatch.setitem(registry.PROVIDER_TYPES, "titler", lambda c: titler)
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda c: titler)
    from gary.config import ProviderConfig

    providers = {**config.providers, "titler": ProviderConfig(name="titler", type="titler")}
    config = replace(config, titles=TitlesConfig(model=TITLER), providers=providers)
    return retitle(config, store, **how)


def test_retitle_only_counts_until_told(config, store, left, monkeypatch, capsys):
    titler = Titler()
    before = {sid: store.get_session(sid).title for sid in left[0]}
    assert run(config, store, monkeypatch, titler) == 0
    out = capsys.readouterr().out
    assert out.startswith("3 chats") and "Nothing is changed" in out and "mobil" not in out
    assert titler.requests == [] and not (config.home / "retitled").exists()
    assert before == {sid: store.get_session(sid).title for sid in left[0]}


def test_retitle_names_the_left_ones_only_and_can_be_undone(
    config, store, left, monkeypatch, capsys
):
    named, others = left
    before = {sid: store.get_session(sid).title for sid in named}
    times = {sid: store.get_session(sid).updated_at for sid in named}
    assert run(config, store, monkeypatch, Titler("Ny tittel"), apply=True) == 0
    assert {store.get_session(sid).title for sid in named} == {"Ny tittel"}
    assert others == {sid: store.get_session(sid).title for sid in others}
    assert times == {sid: store.get_session(sid).updated_at for sid in named}  # same order
    (path,) = (config.home / "retitled").iterdir()
    kept = next(iter(named))
    store.set_title(kept, "Mine now")
    assert run(config, store, monkeypatch, Titler(), undo=str(path)) == 0
    assert "2 of 3" in capsys.readouterr().out
    after = {sid: store.get_session(sid).title for sid in named}
    assert after == {**before, kept: "Mine now"}


def test_retitle_asks_one_model_only_and_says_numbers_only(
    config, store, left, monkeypatch, capsys
):
    from gary.agent import titles as module

    asked: list[Any] = []
    real = module.name_session

    async def name_session(**how):
        asked.append(how["specs"])
        return await real(**how)

    monkeypatch.setattr(module, "name_session", name_session)
    how = {"model": "fake/plan", "pause": 0.01, "quiet": True}
    assert run(config, store, monkeypatch, Titler("Ny tittel"), **how) == 0
    assert "fake/plan" in capsys.readouterr().out and asked == []
    assert run(config, store, monkeypatch, Titler("Ny tittel"), apply=True, **how) == 0
    out = capsys.readouterr().out
    assert asked == [["fake/plan"]] * 3 and "Named 3 of 3" in out and "Ny tittel" not in out


def test_retitle_stops_when_nobody_answers(config, store, monkeypatch):
    for number in range(6):
        chat(store, f"question number {number}")
    titler = Titler()
    titler.fail = broke()
    assert run(config, store, monkeypatch, titler, apply=True) == 1
    assert len(titler.requests) == 6  # three chats, the titles model and the chat's own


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


def test_the_apps_way_of_starting_a_chat_gets_a_title(titled_api, titled_provider):
    """The desktop, Home, the web UI and the iPhone all start a chat the same way: POST
    /v1/sessions, an upload or none, then the first turn (text, files, or spoken)."""
    api = titled_api
    cases = [
        {"text": PASTED},
        {"text": "what is in this file please"},
        {"text": "", "file": True},
        {"text": "hvordan blir været i morgen", "voice": True},
    ]
    for case in cases:
        titled_provider.turns.append(text_turn("Done."))
        session_id = serve.new_session(api)
        body: dict[str, Any] = {}
        if case.get("file"):
            up = api.post(
                "/v1/uploads", content=b"hello\n", headers={"X-Gary-Filename": "notes.txt"}
            )
            assert up.status_code == 201, up.text
            body["attachments"] = [up.json()["id"]]
        if case.get("voice"):
            body["voice"] = True
        serve.run_turn(api, session_id, case["text"], **body)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            title = api.get(f"/v1/sessions/{session_id}").json()["title"]
            if title == "Paris weekend plans":
                break
            time.sleep(0.05)
        assert title == "Paris weekend plans", case
