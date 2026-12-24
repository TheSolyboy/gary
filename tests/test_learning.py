"""Learning (docs/design/learning.md): lessons, the learn tool, the learning log and undo,
dreaming, and memory tidying against the fake memory engine (never a real one)."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

from gary.cli.main import main
from gary.config import ConfigError, load_config
from gary.learning import dream as dreaming
from gary.learning.store import (
    ACTIVE,
    DREAMING,
    EDITED,
    LIVE,
    RETIRED,
    YOU,
    LearningError,
    LearningStore,
    Locked,
)
from gary.learning.tool import LEARN
from gary.memory.client import MemoryClient
from gary.providers import registry
from gary.providers.base import Completed, Usage
from gary.runtime import Runtime
from gary.store import Store
from tests.conftest import FakeProvider, collect, make_agent, text_turn, tool_turn
from tests.test_memory import FAKE, free_port, read_state

CONFIG = 'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\n[memory]\nenabled = false\n'


def write_config(home: Path, extra: str = "") -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(CONFIG + extra, encoding="utf-8")


@pytest.fixture
def learning(store: Store) -> LearningStore:
    return LearningStore(store.conn)


def chat(store: Store, *texts: str, profile: str = "default", at: float | None = None) -> str:
    """A session with user and agent messages, as if it happened ``at``."""
    session = store.create_session(model="fake/fake-1", profile=profile)
    store.set_title(session.id, texts[0][:60])
    for index, text in enumerate(texts):
        role = "user" if index % 2 == 0 else "assistant"
        store.add_message(session.id, role, [{"type": "text", "text": text}])
    if at is not None:
        store.conn.execute(
            "UPDATE messages SET created_at = ? WHERE session_id = ?", (at, session.id)
        )
        store.conn.execute(
            "UPDATE sessions SET created_at = ?, updated_at = ? WHERE id = ?", (at, at, session.id)
        )
    return session.id


# the store -------------------------------------------------------------------------------------


def test_a_lesson_is_added_once_and_a_repeat_counts_as_used(store, learning):
    sid = chat(store, "Dates are DD.MM.YYYY here.")
    lesson, added = learning.add("gary", "Write dates as DD.MM.YYYY.", source=LIVE, session_id=sid)
    assert added and lesson.status == ACTIVE and lesson.session_id == sid
    again, added = learning.add("gary", "write dates as dd.mm.yyyy", source=LIVE, session_id=sid)
    assert not added and again.id == lesson.id and again.times_used == 1
    other, added = learning.add("merlin", "Write dates as DD.MM.YYYY.", source=LIVE, session_id=sid)
    assert added and other.id != lesson.id  # another agent has lessons of its own
    with pytest.raises(LearningError):
        learning.add("gary", "x" * 301, source=LIVE, session_id=sid)
    with pytest.raises(LearningError):
        learning.add("gary", "   ", source=LIVE, session_id=sid)
    [entry] = learning.entries("gary")
    assert entry.action == "lesson_added" and entry.session_id == sid and entry.source == LIVE


def test_the_prompt_is_capped_and_the_oldest_unused_go_first(store, learning):
    ids = []
    topics = ["dates", "tabs in Makefiles", "commit messages", "the staging server", "emoji",
              "tests before done"]  # fmt: skip
    for n, topic in enumerate(topics):
        lesson, _ = learning.add("gary", f"Rule {n}: be careful about {topic}.", source=LIVE,
                                 session_id=None)  # fmt: skip
        ids.append(lesson.id)
    learning.mark_used("gary", [ids[0]])  # the oldest, but used
    chosen = learning.for_prompt("gary", max_rules=3, max_chars=2000)
    assert [lesson.id for lesson in chosen] == [ids[0], ids[4], ids[5]]
    tight = learning.for_prompt("gary", max_rules=10, max_chars=60)
    assert sum(len(lesson.text) + 3 for lesson in tight) <= 60
    learning.change("gary", ids[1], "Mine now.", source=YOU)
    assert ids[1] in [
        lesson.id for lesson in learning.for_prompt("gary", max_rules=1, max_chars=99)
    ]


def test_the_users_lessons_are_locked_against_dreaming(store, learning):
    lesson, _ = learning.add("gary", "Use tabs.", source=LIVE, session_id=None)
    edited = learning.change("gary", lesson.id, "Use four spaces.", source=YOU)
    assert edited.status == EDITED and edited.locked
    with pytest.raises(Locked):
        learning.change("gary", lesson.id, "Use tabs again.", source=DREAMING)
    with pytest.raises(Locked):
        learning.set_status("gary", lesson.id, RETIRED, source=DREAMING)
    other, _ = learning.add("gary", "Something else entirely.", source=LIVE, session_id=None)
    with pytest.raises(Locked):
        learning.merge("gary", [other.id, lesson.id], "Both.", source=DREAMING)
    assert learning.get(lesson.id).text == "Use four spaces."
    with pytest.raises(LearningError):
        learning.change("merlin", lesson.id, "Not yours.", source=DREAMING)  # other agent


def test_merge_keeps_the_evidence_and_undo_puts_everything_back(store, learning, tmp_path):
    a, _ = learning.add("gary", "Run the tests with pytest -q.", source=LIVE, session_id="s1")
    b, _ = learning.add("gary", "Always run tests before saying done.", source=LIVE,
                        session_id="s2")  # fmt: skip
    merged = learning.merge(
        "gary", [a.id, b.id], "Run pytest -q before saying done.", source=DREAMING, note="same"
    )
    assert merged.id == a.id and merged.evidence[0]["session_id"] == "s2"
    assert learning.get(b.id).status == RETIRED
    entry = learning.entries("gary")[0]
    assert entry.action == "lesson_merged" and entry.target == f"#{a.id}, #{b.id}"
    asyncio.run(learning.undo(entry.id, home=tmp_path, skills_root=tmp_path / "skills"))
    assert learning.get(a.id).text == "Run the tests with pytest -q."
    assert learning.get(b.id).status == ACTIVE and learning.get(b.id).locked
    assert learning.entry(entry.id).undone_at is not None
    assert learning.entries("gary")[0].action == "undo"
    with pytest.raises(LearningError, match="undone already"):
        asyncio.run(learning.undo(entry.id, home=tmp_path, skills_root=tmp_path / "skills"))


def test_undo_refuses_when_the_lesson_changed_since(store, learning, tmp_path):
    lesson, _ = learning.add("gary", "First text.", source=LIVE, session_id=None)
    first = learning.entries("gary")[0]
    learning.change("gary", lesson.id, "Second text.", source=DREAMING)
    with pytest.raises(LearningError, match="changed after"):
        asyncio.run(learning.undo(first.id, home=tmp_path, skills_root=tmp_path))
    asyncio.run(learning.undo(learning.entries("gary")[0].id, home=tmp_path, skills_root=tmp_path))
    asyncio.run(learning.undo(first.id, home=tmp_path, skills_root=tmp_path))
    assert learning.get(lesson.id).status == RETIRED and learning.get(lesson.id).locked


def test_retire_and_bring_back(store, learning):
    lesson, _ = learning.add("gary", "A rule.", source=LIVE, session_id=None)
    learning.set_status("gary", lesson.id, RETIRED, source=YOU)
    assert learning.for_prompt("gary", max_rules=5, max_chars=999) == []
    with pytest.raises(LearningError):
        learning.set_status("gary", lesson.id, ACTIVE, source=DREAMING)
    back = learning.set_status("gary", lesson.id, ACTIVE, source=YOU)
    assert back.status == ACTIVE and back.locked
    assert [e.action for e in learning.entries("gary")][:2] == ["lesson_restored", "lesson_retired"]


def test_bad_learning_config_is_refused(home):
    for text in (
        '[learning]\ndream_at = "3:30"',
        "[learning]\nlive = 1",
        '[learning]\ndream_model = "haiku"',
        "[learning]\nmax_rules = 99",
        "[learning]\nother = 1",
    ):
        write_config(home, text)
        with pytest.raises(ConfigError):
            load_config()
    write_config(home, '[learning]\ndream_at = "04:15"\ndream = false')
    settings = load_config().learning
    assert settings.dream_at == "04:15" and not settings.dream and settings.live


# live capture ----------------------------------------------------------------------------------


async def test_learn_saves_a_rule_that_the_next_session_carries(config, store):
    provider = FakeProvider(
        [
            tool_turn(("c1", "learn", {"rule": "Write dates as DD.MM.YYYY.", "why": "corrected"})),
            text_turn("Noted."),
            text_turn("Hello."),
        ]
    )
    agent = make_agent(config, store, provider, tools=[LEARN])
    first = store.create_session(model="fake/fake-1")
    await collect(agent, first.id, "No, dates are always DD.MM.YYYY here.")
    learning = LearningStore(store.conn)
    [lesson] = learning.lessons("gary")
    assert lesson.text == "Write dates as DD.MM.YYYY." and lesson.session_id == first.id
    assert lesson.message_id == store.message_rows(first.id)[0]["id"]  # the correction
    assert "learn" in provider.requests[0]["system"]  # the line that says when to use it

    second = store.create_session(model="fake/fake-1")
    await collect(agent, second.id, "hi")
    system = provider.requests[-1]["system"]
    assert "## Lessons learned" in system and "- Write dates as DD.MM.YYYY." in system
    assert store.get_session(second.id).lessons == [lesson.id]
    assert learning.get(lesson.id).times_shown == 1


async def test_learn_takes_three_per_session_and_subagents_do_not_get_it(config, store):
    rules = ["Dates are DD.MM.YYYY.", "Use tabs in Makefiles.", "Never push on Fridays.",
             "Answer in Norwegian."]  # fmt: skip
    calls = [tool_turn((f"c{n}", "learn", {"rule": rule})) for n, rule in enumerate(rules)]
    provider = FakeProvider([*calls, text_turn("ok")])
    agent = make_agent(config, store, provider, tools=[LEARN])
    session = store.create_session(model="fake/fake-1")
    await collect(agent, session.id, "lots of rules")
    assert len(LearningStore(store.conn).lessons("gary")) == 3
    last = provider.requests[-1]["messages"][-1]["content"][0]
    assert last["is_error"] and "3 lessons" in last["content"]
    assert agent.for_child().tools.get("learn") is None


def test_the_runtime_offers_learn_only_when_live_is_on(home):
    write_config(home, "[learning]\nlive = false\n")
    runtime = Runtime(load_config(), can_ask=False)
    try:
        assert runtime.tools.get("learn") is None
        write_config(home)
        runtime.reconfigure(load_config())
        assert runtime.tools.get("learn") is not None
    finally:
        runtime.close()


# skills in the log -----------------------------------------------------------------------------

SKILL = "---\nname: notes\ndescription: How notes are written.\n---\n\nEnd with a line.\n"


async def test_skill_changes_are_logged_and_can_be_undone(home, monkeypatch):
    write_config(home)
    provider = FakeProvider(
        [
            tool_turn(
                ("c1", "skill_manage", {"action": "create", "name": "notes", "content": SKILL})
            ),
            tool_turn(
                (
                    "c2",
                    "skill_manage",
                    {"action": "patch", "name": "notes", "old": "a line", "new": "the sign-off"},
                )
            ),
            text_turn("Saved."),
        ]
    )
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda c: provider)
    runtime = Runtime(load_config(), can_ask=False)
    try:
        session = runtime.store.create_session(model="fake/fake-1")
        await collect(runtime.agent, session.id, "keep this")
        learning = LearningStore(runtime.store.conn)
        patched, created = learning.entries("gary")
        assert (created.action, patched.action) == ("skill_created", "skill_patched")
        assert created.source == LIVE and created.session_id == session.id
        skill = home / "skills/notes/SKILL.md"
        assert "the sign-off" in skill.read_text()
        with pytest.raises(LearningError, match="changed after"):
            await learning.undo(created.id, home=home, skills_root=home / "skills")
        await learning.undo(patched.id, home=home, skills_root=home / "skills")
        assert skill.read_text() == SKILL
        await learning.undo(created.id, home=home, skills_root=home / "skills")
        assert not skill.exists()
        assert list((home / "learning/undone").iterdir())[0].name.startswith("notes-")
    finally:
        await runtime.aclose()
        runtime.close()


# dreaming --------------------------------------------------------------------------------------


@pytest.fixture
def dream_home(home, monkeypatch):
    write_config(home, '[agents.merlin]\nname = "Merlin"\n')
    provider = FakeProvider()
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda c: provider)
    runtime = Runtime(load_config(), can_ask=False)
    yield runtime, provider
    asyncio.run(runtime.aclose())
    runtime.close()


async def test_a_dream_without_new_sessions_skips_before_any_request(dream_home):
    runtime, provider = dream_home
    outcome = await dreaming.dream(runtime, "gary")
    assert outcome.status == dreaming.SKIPPED and provider.requests == []
    fresh = chat(runtime.store, "just now")  # newer than the quiet time: left for next time
    assert (await dreaming.dream(runtime, "gary")).status == dreaming.SKIPPED
    assert runtime.store.get_session(fresh) is not None and provider.requests == []


async def test_a_dream_adds_merges_retires_and_writes_a_skill(dream_home):
    runtime, provider = dream_home
    store = runtime.store
    learning = LearningStore(store.conn)
    hour = time.time() - 3600
    s1 = chat(store, "Write a note", "Done: 2026-11-02", "No: dates are DD.MM.YYYY.", "Fixed.",
              at=hour)  # fmt: skip
    s2 = chat(store, "Another note", "Done: 2026-11-03", "Again, DD.MM.YYYY please.", "Fixed.",
              at=hour + 60)  # fmt: skip
    merlin = chat(store, "Merlin's own talk", "ok", profile="merlin", at=hour)
    old, _ = learning.add("gary", "Dates use DD.MM.YYYY in notes.", source=LIVE, session_id=s1)
    dup, _ = learning.add("gary", "Notes must have a date line at the top.", source=LIVE,
                          session_id=s1)  # fmt: skip
    mine, _ = learning.add("gary", "Never use emoji.", source=LIVE, session_id=s1)
    learning.change("gary", mine.id, "Never use emoji in notes.", source=YOU)
    stale, _ = learning.add("gary", "Prefer yarn over npm.", source=LIVE, session_id=s1)
    learning.conn.execute("UPDATE lessons SET times_shown = 12 WHERE id = ?", (stale.id,))
    skill = "---\nname: dated-notes\ndescription: Writing dated notes.\n---\n\n1. Date.\n"
    provider.turns = [
        tool_turn(
            ("d1", "lesson_used", {"ids": [old.id], "session_id": s2}),
            ("d2", "lesson_change", {"id": mine.id, "text": "Emoji are fine.", "why": "x"}),
            (
                "d3",
                "lesson_merge",
                {
                    "ids": [old.id, dup.id],
                    "text": "Notes: date line on top, DD.MM.YYYY.",
                    "why": "same topic",
                },  # fmt: skip
            ),
            ("d4", "lesson_retire", {"id": stale.id, "why": "shown 12 times, never used"}),
            ("d5", "lesson_add", {"text": "Merlin rule", "session_id": merlin, "why": "x"}),
            (
                "d6",
                "skill_manage",
                {"action": "create", "name": "dated-notes", "content": skill},
            ),  # fmt: skip
            ("d7", "read_session", {"id": s1}),
        ),
        text_turn("Merged two note lessons, retired an unused one, wrote a skill."),
    ]
    outcome = await dreaming.dream(runtime, "gary")
    assert outcome.status == dreaming.DONE, outcome.message
    dream = outcome.dream
    assert dream.sessions == 2 and dream.requests == 2 and dream.summary.startswith("Merged")
    system = provider.requests[0]["system"]
    assert "dreaming pass of Gary" in system and "## Lessons learned" not in system
    digest = provider.requests[0]["messages"][0]["content"][0]["text"]
    assert s1 in digest and s2 in digest and merlin not in digest
    assert "set by the user" in digest and "No: dates are DD.MM.YYYY." in digest
    results = {b["tool_use_id"]: b for b in provider.requests[1]["messages"][-1]["content"]}
    assert results["d2"]["is_error"] and "set by the user" in results["d2"]["content"]
    assert results["d5"]["is_error"]  # evidence from another agent's session
    assert learning.get(old.id).text == "Notes: date line on top, DD.MM.YYYY."
    assert learning.get(dup.id).status == RETIRED
    assert learning.get(stale.id).status == RETIRED
    assert learning.get(mine.id).text == "Never use emoji in notes."
    assert learning.get(old.id).times_used == 1
    entries = learning.entries("gary")
    by_dream = [e for e in entries if e.dream_id == dream.id]
    assert {e.action for e in by_dream} == {"lesson_merged", "lesson_retired", "skill_created"}
    assert all(e.source == DREAMING for e in by_dream)
    assert (runtime.config.home / "skills/dated-notes/SKILL.md").is_file()
    # the dream's own session is hidden from lists, and the next dream starts after this one
    assert store.get_session(dream.session_id).kind == "dream"
    assert dream.session_id not in [s.id for s in store.list_sessions(50)]
    assert (await dreaming.dream(runtime, "gary")).status == dreaming.SKIPPED
    assert learning.lessons("merlin") == []


async def test_a_dream_stops_at_its_token_budget(dream_home, monkeypatch):
    runtime, provider = dream_home
    chat(runtime.store, "please", "ok", at=time.time() - 3600)
    call = {"type": "tool_use", "id": "d1", "name": "lesson_used", "input": {"ids": []}}
    provider.turns = [[Completed([call], "tool_use", Usage(400_000, 10), "fake-1")], text_turn("x")]
    outcome = await dreaming.dream(runtime, "gary")
    assert outcome.status == dreaming.PARTIAL and "token budget" in (outcome.dream.error or "")
    assert len(provider.requests) == 1


async def test_a_crashed_dream_is_failed_and_its_window_read_again(dream_home):
    runtime, provider = dream_home
    learning = LearningStore(runtime.store.conn)
    chat(runtime.store, "please", "ok", at=time.time() - 3600)
    learning.start_dream("gary", since=0, until=time.time(), status=dreaming.RUNNING)
    provider.turns = [text_turn("Nothing worth keeping.")]
    outcome = await dreaming.dream(runtime, "gary")
    assert outcome.status == dreaming.DONE and outcome.dream.sessions == 1
    assert learning.dreams("gary")[1].status == dreaming.FAILED


async def test_one_dream_per_agent_at_a_time(dream_home):
    runtime, _ = dream_home
    lock = dreaming.DreamLock(runtime.config.home, "gary")
    assert lock.acquire()
    try:
        assert (await dreaming.dream(runtime, "gary")).status == dreaming.BUSY
        assert (await dreaming.dream(runtime, "merlin")).status == dreaming.SKIPPED
    finally:
        lock.release()
    assert (await dreaming.dream(runtime, "gary")).status == dreaming.SKIPPED


async def test_a_session_with_a_turn_running_is_left_for_next_time(dream_home):
    runtime, provider = dream_home
    busy = chat(runtime.store, "busy", "ok", at=time.time() - 3600)
    outcome = await dreaming.dream(runtime, "gary", busy=lambda sid: sid == busy)
    assert outcome.status == dreaming.SKIPPED and provider.requests == []


def test_the_scheduler_plans_the_next_night_and_follows_the_switch(dream_home):
    from datetime import datetime

    runtime, _ = dream_home
    scheduler = dreaming.DreamScheduler(runtime)
    planned = scheduler.plan(datetime(2026, 11, 25, 12, 0))
    assert planned == datetime(2026, 11, 26, 3, 30)
    assert dreaming.next_dream_at("03:30", datetime(2026, 11, 25, 1, 0)) == datetime(
        2026, 11, 25, 3, 30
    )
    write_config(runtime.config.home, "[learning]\ndream = false\n")
    runtime.reconfigure(load_config())
    assert scheduler.plan() is None
    assert asyncio.run(scheduler.tick(datetime(2026, 11, 26, 4, 0))) == []


# memory tidying, on the fake engine only -------------------------------------------------------


@pytest.fixture
def memory_home(home, tmp_path, monkeypatch):
    state = tmp_path / "fake-memory.json"
    home.mkdir(parents=True)
    (home / "config.toml").write_text(
        f"""
model = "fake/fake-1"
[providers.fake]
type = "fake"

[memory]
port = {free_port()}
idle_timeout = 20
auto_retain = false
command = [{json.dumps(sys.executable)}, {json.dumps(FAKE)}]

[memory.env]
FAKE_HINDSIGHT_STATE = {json.dumps(str(state))}

[agents.merlin]
name = "Merlin"
bank = "merlin-bank"
""",
        encoding="utf-8",
    )
    provider = FakeProvider()
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda c: provider)
    return state, provider


async def test_memory_tidy_merges_deletes_and_undo_restores(memory_home, home):
    state, _ = memory_home
    config = load_config()
    from gary.memory.manager import MemoryManager

    manager = MemoryManager(config)
    assert manager.service is not None and manager.client is not None
    assert await manager.service.ensure_running(30)
    client: MemoryClient = manager.client
    try:
        for text in ("Alex uses Arch.", "Alex runs Arch Linux.", "Alex lives in Bergen."):
            await client.retain(text, tags=["session:s1"])
        store = Store(config.db_path)
        learning = LearningStore(store.conn)
        tidy = dreaming.MemoryTidy(client, learning, "gary", dream_id=1)
        listed = await tidy.facts(session_id="s1")
        assert "i0" in listed and "Bergen" in listed
        await tidy.merge("i1", ["i0"], "Alex runs Arch Linux on his laptop.", "dup", "s1")
        await tidy.delete("i2", "he moved", "s1")
        facts = {f["id"]: f for f in (await client.list_memories(limit=10))["items"]}
        assert set(facts) == {"i1"} and facts["i1"]["text"].endswith("laptop.")
        assert set(read_state(state)["banks"]) == {"gary"}
        merged, deleted = learning.entries("gary")[1], learning.entries("gary")[0]
        assert merged.undo == "partial" and "archive" in merged.json()["undo_note"]
        for entry in (deleted, merged):
            await learning.undo(entry.id, home=home, skills_root=home / "skills",
                                memory=lambda bank: client)  # fmt: skip
        facts = {f["id"]: f["text"] for f in (await client.list_memories(limit=10))["items"]}
        assert facts == {
            "i0": "Alex uses Arch.",
            "i1": "Alex runs Arch Linux.",
            "i2": "Alex lives in Bergen.",
        }
        with pytest.raises(LearningError, match="memory engine is off"):
            other = learning.log("gary", DREAMING, "memory_deleted", "x", {"bank": "gary"},
                                 {"bank": "gary"}, undo="partial")  # fmt: skip
            await learning.undo(other, home=home, skills_root=home, memory=lambda bank: None)
        store.close()
    finally:
        await manager.aclose()


async def test_a_dream_tidies_only_its_own_agents_bank(memory_home, home):
    state, provider = memory_home
    runtime = Runtime(load_config(), can_ask=False)
    await runtime.start()
    try:
        merlin_memory = runtime.agent_for("merlin").memory
        assert merlin_memory is not None and merlin_memory.client.bank == "merlin-bank"
        assert await merlin_memory.service.ensure_running(30)
        await merlin_memory.client.retain("Merlin watches the TSLA price.", tags=["session:m"])
        session = chat(runtime.store, "track TSLA", "ok", profile="merlin", at=time.time() - 3600)
        provider.turns = [
            tool_turn(("d1", "memory_list", {"session_id": session})),
            tool_turn(
                ("d2", "memory_delete", {"id": "i0", "why": "he sold", "session_id": session})
            ),
            text_turn("Deleted one fact."),
        ]
        outcome = await dreaming.dream(runtime, "merlin")
        assert outcome.status == dreaming.DONE, outcome.message
        assert "memory_delete" in [t["name"] for t in provider.requests[0]["tools"]]
        assert read_state(state)["banks"] == ["merlin-bank"]
        [entry] = LearningStore(runtime.store.conn).entries("merlin")
        assert entry.action == "memory_deleted" and entry.before["bank"] == "merlin-bank"
        assert LearningStore(runtime.store.conn).entries("gary") == []
    finally:
        await runtime.aclose()
        runtime.close()


async def test_without_memory_the_dream_gets_no_memory_tools(dream_home):
    runtime, provider = dream_home
    chat(runtime.store, "please", "ok", at=time.time() - 3600)
    provider.turns = [text_turn("Nothing.")]
    await dreaming.dream(runtime, "gary")
    names = [t["name"] for t in provider.requests[0]["tools"]]
    assert "memory_delete" not in names and "lesson_add" in names
    assert "memory engine is off" in provider.requests[0]["messages"][0]["content"][0]["text"]


# the terminal ----------------------------------------------------------------------------------


def test_gary_lessons_lists_edits_retires_restores_and_undoes(home, capsys):
    write_config(home)
    store = Store(load_config().db_path)
    sid = chat(store, "Use DD.MM.YYYY")
    lesson, _ = LearningStore(store.conn).add("gary", "Dates as DD.MM.YYYY.", source=LIVE,
                                              session_id=sid)  # fmt: skip
    store.close()
    assert main(["lessons"]) == 0
    out = capsys.readouterr().out
    assert f"* #{lesson.id}" in out and "Dates as DD.MM.YYYY." in out and sid in out
    assert main(["lessons", "edit", str(lesson.id), "Dates", "as", "DD.MM.YY."]) == 0
    assert "now says: Dates as DD.MM.YY." in capsys.readouterr().out
    assert main(["lessons", "retire", str(lesson.id)]) == 0
    assert main(["lessons"]) == 0
    assert "Dates as" not in capsys.readouterr().out.split("Retired")[-1].split("\n", 1)[1]
    assert main(["lessons", "restore", str(lesson.id)]) == 0
    assert main(["lessons", "log"]) == 0
    log = capsys.readouterr().out
    assert "Brought back lesson" in log and "Changed lesson" in log and "Added lesson" in log
    entries = LearningStore(Store(load_config().db_path).conn).entries("gary")
    assert main(["lessons", "undo", str(entries[0].id)]) == 0
    assert main(["lessons", "undo", str(entries[0].id)]) == 1
    assert "undone already" in capsys.readouterr().err
    assert main(["lessons", "show", str(lesson.id)]) == 0
    assert "Retired lesson" in capsys.readouterr().out


def test_gary_dream_says_when_there_is_nothing_new(home, capsys, monkeypatch):
    write_config(home)
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda c: FakeProvider())
    assert main(["dream"]) == 0
    assert "Gary: skipped. No new sessions." in capsys.readouterr().out


def test_the_computer_switch_needs_no_restart(home):
    write_config(home)
    runtime = Runtime(load_config(), can_ask=False)
    try:
        assert runtime.tools.get("computer") is None
        write_config(home, "[computer]\nenabled = true\n")
        runtime.reconfigure(load_config())
        assert runtime.tools.get("computer") is not None
        assert runtime.computer.enabled
        write_config(home, "[computer]\nenabled = false\n")
        runtime.reconfigure(load_config())
        assert runtime.tools.get("computer") is None
        assert not runtime.computer.enabled
    finally:
        runtime.close()
