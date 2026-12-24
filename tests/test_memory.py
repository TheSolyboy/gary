"""Memory: Hindsight as a process Gary owns. A stand-in server is started as a real process."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import socket
import sys
import time
from pathlib import Path
from unittest.mock import ANY, AsyncMock

import httpx2
import pytest

from gary.agent.compression import estimate_tokens
from gary.agent.events import MemoryRecalled, ToolFinished, TurnDone, from_wire, to_wire
from gary.cli.main import main
from gary.config import Config, ConfigError, MemoryConfig, load_config
from gary.memory.client import MemoryClient, MemoryEngineError
from gary.memory.manager import DOWN, OK, RECALL_HEADER, TIMEOUT, MemoryManager
from gary.memory.service import MemoryService, MemoryServiceError
from gary.providers import registry
from gary.runtime import Runtime
from gary.store import week_start
from tests.conftest import FAKE_MODEL, FakeProvider, collect, make_agent, text_turn, tool_turn

FAKE = str(Path(__file__).with_name("fake_hindsight.py"))


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "hindsight-state.json"


@pytest.fixture
def config(home: Path, state: Path) -> Config:
    home.mkdir(parents=True)
    (home / "config.toml").write_text(
        f"""
model = "fake/fake-1"
[providers.fake]
type = "fake"

[memory]
port = {free_port()}
idle_timeout = 2
recall_timeout_ms = 1500
first_recall_timeout_ms = 1500
command = [{json.dumps(sys.executable)}, {json.dumps(FAKE)}]

[memory.env]
FAKE_HINDSIGHT_STATE = {json.dumps(str(state))}
""",
        encoding="utf-8",
    )
    return load_config()


def read_state(state: Path) -> dict:
    return json.loads(state.read_text(encoding="utf-8"))


async def wait_until(check, seconds: float = 15.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if await check():
            return True
        await asyncio.sleep(0.1)
    return False


@pytest.fixture
async def manager(config: Config):
    memory = MemoryManager(config)
    assert memory.service is not None
    assert await memory.service.ensure_running(30)
    yield memory
    await memory.aclose()


# the service ---------------------------------------------------------------------------------


def test_memory_is_off_until_the_engine_is_installed(home: Path):
    plain = load_config()
    service = MemoryService(plain)
    assert not service.installed and plain.memory.enabled
    assert service.venv == home / "memory" / "venv"
    assert service.executable.name.startswith("gary-memory")
    assert service.base_url == "http://127.0.0.1:7318"

    runtime = Runtime(plain, can_ask=True)
    try:
        assert runtime.memory is None and "memory_recall" not in runtime.tools.names()
    finally:
        runtime.close()


def test_how_the_engine_is_started(config: Config, home: Path):
    service = MemoryService(config)
    command = service.command()
    assert command[:2] == [sys.executable, FAKE]
    assert command[2:] == [
        "--daemon",
        "--idle-timeout",
        "2",
        "--host",
        "127.0.0.1",
        "--port",
        str(config.memory.port),
    ]
    env = service.environment()
    assert env["GARY_MEMORY_LLM_PROVIDER"] == "claude-code"
    assert env["GARY_MEMORY_LLM_MODEL"] == "claude-haiku-5-5"
    assert env["GARY_MEMORY_DATABASE_URL"] == "pg0://gary"  # its own database, not Hermes's
    assert env["GARY_MEMORY_DAEMON_LOG"] == str(home / "memory" / "daemon.log")

    # settings written for upstream Hindsight keep working under the engine's own prefix
    old = dataclasses.replace(
        config, memory=dataclasses.replace(config.memory, env={"HINDSIGHT_API_X": "1", "Y": "2"})
    )
    assert MemoryService(old).environment()["GARY_MEMORY_X"] == "1"
    assert MemoryService(old).environment()["Y"] == "2"


def test_the_reranker_runs_one_thread_per_core_in_small_batches(config, monkeypatch):
    monkeypatch.delenv("GARY_MEMORY_RERANKER_ONNX_THREADS", raising=False)
    monkeypatch.setattr("gary.memory.service.os.cpu_count", lambda: 8)
    env = MemoryService(config).environment()
    assert env["GARY_MEMORY_RERANKER_ONNX_THREADS"] == "4"
    assert env["GARY_MEMORY_RERANKER_ONNX_BATCH_SIZE"] == "4"
    monkeypatch.setattr("gary.memory.service.os.cpu_count", lambda: None)
    assert MemoryService(config).environment()["GARY_MEMORY_RERANKER_ONNX_THREADS"] == "1"

    # the environment and memory.env still win
    monkeypatch.setenv("GARY_MEMORY_RERANKER_ONNX_THREADS", "2")
    assert MemoryService(config).environment()["GARY_MEMORY_RERANKER_ONNX_THREADS"] == "2"
    mine = dataclasses.replace(
        config,
        memory=dataclasses.replace(
            config.memory, env={"HINDSIGHT_API_RERANKER_ONNX_BATCH_SIZE": "16"}
        ),
    )
    assert MemoryService(mine).environment()["GARY_MEMORY_RERANKER_ONNX_BATCH_SIZE"] == "16"


def test_turns_wait_long_enough_for_a_recall_and_prefer_recall_over_reflect(config):
    assert MemoryConfig().recall_timeout_ms == 4000
    manager = MemoryManager(config)
    prompt = manager.prompt_section()
    assert "use it only when the user asks for a judgement" in prompt
    assert "also for broad questions" in prompt
    reflect = next(t for t in manager.gary_tools() if t.name == "memory_reflect")
    assert "use memory_recall" in reflect.description

    external = dataclasses.replace(
        config, memory=dataclasses.replace(config.memory, url="http://minne.test:9000/", command=())
    )
    assert MemoryService(external).installed and MemoryService(external).external
    assert MemoryService(external).base_url == "http://minne.test:9000"


async def test_started_on_demand_stops_when_idle_and_keeps_its_memories(config, state):
    service = MemoryService(config)
    client = MemoryClient(service.base_url, config.memory.bank)
    try:
        assert not await service.healthy()

        first, second = await asyncio.gather(service.ensure_running(30), service.ensure_running(30))
        assert first and second and read_state(state)["starts"] == 1  # one start for both callers
        started = read_state(state)
        assert started["args"]["daemon"] and started["args"]["idle_timeout"] == 2
        assert started["env"]["GARY_MEMORY_LLM_PROVIDER"] == "claude-code"

        await client.retain("Serveren heter atlas og kjører Ubuntu.", context="oppsett")
        assert await client.memory_count() == 1

        async def gone() -> bool:
            return not await service.healthy()

        assert await wait_until(gone), "it should have exited after being idle"

        assert await service.ensure_running(30) and read_state(state)["starts"] == 2
        assert [m.text for m in await client.recall("hva heter serveren")] == [
            "Serveren heter atlas og kjører Ubuntu."
        ]
    finally:
        await client.aclose()


async def test_two_gary_processes_starting_at_once_start_one_engine(config, state):
    # The daemon and a terminal starting memory at the same moment once started two engines;
    # the one that lost the port stopped the shared Postgres and took the other's database.
    slow = dataclasses.replace(
        config,
        memory=dataclasses.replace(
            config.memory, env={**config.memory.env, "FAKE_HINDSIGHT_BOOT": "1"}
        ),
    )
    daemon, terminal = MemoryService(slow), MemoryService(slow)
    first, second = await asyncio.gather(daemon.ensure_running(30), terminal.ensure_running(30))
    assert first and second and read_state(state)["starts"] == 1
    assert not (daemon.home / "starting").exists()  # the claim is let go once it answers


def test_a_start_that_died_does_not_block_the_next(config):
    service = MemoryService(config)
    service.home.mkdir(parents=True, exist_ok=True)
    claim = service.home / "starting"
    claim.touch()
    assert not service._claim_start(30)  # someone is starting it right now
    old = time.time() - 60
    os.utime(claim, (old, old))
    assert service._claim_start(30)  # that start died: take it over


async def test_a_hindsight_that_cannot_start_is_reported_not_fatal(config, tmp_path):
    broken = dataclasses.replace(
        config, memory=dataclasses.replace(config.memory, command=(str(tmp_path / "finnes-ikke"),))
    )
    assert not await MemoryService(broken).ensure_running(1)

    silent = dataclasses.replace(
        config,
        memory=dataclasses.replace(config.memory, command=(sys.executable, "-c", "pass")),
    )
    started = time.monotonic()
    assert not await MemoryService(silent).ensure_running(1)
    assert time.monotonic() - started < 5


async def test_an_unreachable_external_engine_never_starts_the_local_one(config, state):
    # A local command is still configured. The URL takes precedence even when it is down.
    settings = dataclasses.replace(config.memory, url=f"http://127.0.0.1:{free_port()}/")
    service = MemoryService(dataclasses.replace(config, memory=settings))
    assert service.installed and not await service.ensure_running(1)
    assert not state.exists()
    assert service.stop() == 0


def test_install_creates_the_environment_and_installs_the_package(config, home, monkeypatch):
    from gary.memory import service as service_module

    plain = dataclasses.replace(config, memory=dataclasses.replace(config.memory, command=()))
    service = MemoryService(plain)
    ran: list[list[str]] = []

    def fake_run(command, check=False):
        ran.append([str(part) for part in command])
        return type("Done", (), {"returncode": 0})()

    monkeypatch.setattr(service_module.subprocess, "run", fake_run)
    monkeypatch.setattr(service_module.shutil, "which", lambda name: None)
    old_venv = home / "hindsight" / "venv"  # upstream Hindsight from before; its venv goes
    (old_venv / "bin").mkdir(parents=True)
    service.install(echo=lambda line: None)
    assert ran[0] == [sys.executable, "-m", "venv", str(service.venv)]
    source = service_module.engine_source()
    assert source is not None and (source / "gary_memory" / "main.py").is_file()
    assert ran[1][1:] == ["-m", "pip", "install", f"{source}[gary]"]
    assert ran[1][0].startswith(str(service.venv))
    assert not old_venv.exists()

    ran.clear()
    monkeypatch.setattr(service_module.shutil, "which", lambda name: "/usr/bin/uv")
    service.install(upgrade=True, echo=lambda line: None)
    assert ran[0] == ["/usr/bin/uv", "venv", str(service.venv)]
    assert ran[1][:4] == ["/usr/bin/uv", "pip", "install", "--python"]
    assert ran[1][-3:] == [f"{source}[gary]", "--upgrade", "--reinstall"]

    ran.clear()
    pinned = dataclasses.replace(plain, memory=dataclasses.replace(plain.memory, package="x==1"))
    MemoryService(pinned).install(echo=lambda line: None)
    assert ran[-1][-1] == "x==1"

    monkeypatch.setattr(
        service_module.subprocess, "run", lambda c, check=False: type("D", (), {"returncode": 1})()
    )
    with pytest.raises(MemoryServiceError):
        service.install(echo=lambda line: None)


# recall before the answer --------------------------------------------------------------------


async def test_recall_for_a_turn(manager: MemoryManager):
    assert manager.client is not None
    await manager.client.retain("Alex foretrekker korte svar på norsk.")
    await manager.client.retain("Backup av serveren går klokka tre om natta.")

    found = await manager.recall_for_turn("når går backup av serveren?")
    assert found.outcome == OK and len(found.memories) == 1 and found.ms < 1500
    assert found.block == (
        f"{RECALL_HEADER}\n- Backup av serveren går klokka tre om natta. (2026-11-01)"
    )
    nothing = await manager.recall_for_turn("xyzzy")
    assert nothing.outcome == OK and nothing.block is None


async def test_a_resumed_chat_gets_the_long_wait_on_its_first_search(config):
    seen = []

    async def reply(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        await asyncio.sleep(0.05)  # longer than the wait for a later turn
        return httpx2.Response(200, json={"results": [{"id": 7, "text": "Blue."}]})

    settings = dataclasses.replace(
        config.memory,
        url="http://h.test/",
        bank="notes",
        recall_budget="low",
        recall_max_tokens=321,
        recall_timeout_ms=10,
    )
    memory = MemoryManager(
        dataclasses.replace(config, memory=settings), transport=httpx2.MockTransport(reply)
    )
    try:
        # A resumed chat has history, but this manager has no earlier search to fall back on.
        found = await memory.recall_for_turn("colour", session_id="resumed", first=False)
        assert found.outcome == OK and found.memories[0].id == "7"
        [request] = seen
        assert request.method == "POST"
        assert str(request.url) == "http://h.test/v1/default/banks/notes/memories/recall"
        assert json.loads(request.content) == {
            "query": "colour",
            "budget": "low",
            "max_tokens": 321,
        }
        assert request.extensions["timeout"]["read"] == 90
    finally:
        await memory.aclose()


async def test_recall_that_is_too_slow_is_dropped_at_the_deadline(config):
    quick = dataclasses.replace(
        config,
        memory=dataclasses.replace(
            config.memory, recall_timeout_ms=300, first_recall_timeout_ms=300
        ),
    )
    memory = MemoryManager(quick)
    try:
        assert memory.service is not None
        assert await memory.service.ensure_running(30)
        started = time.monotonic()
        late = await memory.recall_for_turn("en treg forespørsel")  # the stand-in sleeps 2 s
        assert late.outcome == TIMEOUT and late.block is None
        assert time.monotonic() - started < 1.5 and 250 <= late.ms < 1500
    finally:
        await memory.aclose()


async def test_the_first_message_waits_longer_than_later_ones(config):
    patient = dataclasses.replace(
        config,
        memory=dataclasses.replace(
            config.memory,
            recall_timeout_ms=300,
            first_recall_timeout_ms=5000,
            idle_timeout=60,
        ),
    )
    memory = MemoryManager(patient)
    try:
        assert memory.service is not None and memory.client is not None
        assert await memory.service.ensure_running(30)
        await memory.client.retain("En treg forespørsel om backup av serveren.")
        first = await memory.recall_for_turn("en treg forespørsel", session_id="s1", first=True)
        assert first.outcome == OK and len(first.memories) == 1 and first.ms >= 1900
    finally:
        await memory.aclose()


async def test_a_late_search_falls_back_to_the_previous_one_and_serves_the_next_turn(config):
    quick = dataclasses.replace(
        config,
        memory=dataclasses.replace(
            config.memory,
            recall_timeout_ms=300,
            first_recall_timeout_ms=5000,
            idle_timeout=60,
        ),
    )
    memory = MemoryManager(quick)
    try:
        assert memory.service is not None and memory.client is not None
        assert await memory.service.ensure_running(30)
        await memory.client.retain("Backup av serveren går klokka tre om natta.")
        await memory.client.retain("Treg disk på NAS-en er byttet.")

        # turn 1: in time, and remembered for the session
        one = await memory.recall_for_turn("backup av serveren", session_id="s1", first=True)
        assert one.outcome == OK and [m.text for m in one.memories] == [
            "Backup av serveren går klokka tre om natta."
        ]
        # turn 2: its own search is late (the stand-in sleeps 2 s); turn 1's memories were shown
        # already, so nothing is added again, and it does not wait for the slow search
        started = time.monotonic()
        two = await memory.recall_for_turn("treg disk", session_id="s1", first=False)
        assert time.monotonic() - started < 1.5
        assert two.outcome in (TIMEOUT, OK) and not two.memories
        # the late search kept running: turn 3 (late too) gets what it found
        await asyncio.sleep(2.5)
        three = await memory.recall_for_turn("en treg forespørsel", session_id="s1", first=False)
        assert three.outcome == OK
        assert [m.text for m in three.memories] == ["Treg disk på NAS-en er byttet."]
    finally:
        await memory.aclose()


async def test_memories_already_in_the_session_are_not_added_again(manager: MemoryManager):
    assert manager.client is not None
    await manager.client.retain("Backup av serveren går klokka tre om natta.")
    once = await manager.recall_for_turn("backup av serveren", session_id="s9", first=True)
    again = await manager.recall_for_turn("backup av serveren", session_id="s9", first=False)
    other = await manager.recall_for_turn("backup av serveren", session_id="s10", first=True)
    assert len(once.memories) == 1 and not again.memories and len(other.memories) == 1


async def test_recall_while_hindsight_is_down_answers_at_once_and_starts_it(config):
    memory = MemoryManager(config)
    try:
        started = time.monotonic()
        down = await memory.recall_for_turn("noe som helst")
        # Linux refuses the connection at once; Windows takes so long that the deadline wins.
        assert down.outcome in (DOWN, TIMEOUT) and time.monotonic() - started < 2.5
        assert down.block is None
        assert memory.service is not None
        assert await wait_until(memory.service.healthy), "it should be starting in the background"
    finally:
        await memory.aclose()


async def test_memories_reach_the_model_in_the_new_message_only(config, store, manager):
    await manager.client.retain("Vaultwarden kjører på port 8080.")
    provider = FakeProvider([text_turn("Port 8080."), text_turn("Ja.")])
    agent = make_agent(config, store, provider)
    agent.memory = manager
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "hvilken port bruker vaultwarden?")

    recalled = next(e for e in events if isinstance(e, MemoryRecalled))
    assert (recalled.outcome, recalled.results) == (OK, 1)
    # where the memories came from, for a client to point at them
    assert recalled.bank == "gary" and recalled.ids == ["i0"]
    assert recalled.memories == [
        {"id": "i0", "text": "Vaultwarden kjører på port 8080.", "kind": "world", "when": ANY}
    ]
    sent = provider.requests[0]["messages"][0]["content"]
    assert sent[0] == {"type": "text", "text": "hvilken port bruker vaultwarden?"}
    assert sent[1]["text"].startswith(RECALL_HEADER) and "port 8080" in sent[1]["text"]
    assert RECALL_HEADER not in provider.requests[0]["system"]
    # what it put into the context, by the compaction code's estimate
    assert recalled.tokens == estimate_tokens([[sent[1]]]) > 0
    assert store.memory_tokens(session.id) == recalled.tokens
    assert store.get_session(session.id).title == "hvilken port bruker vaultwarden?"

    # The next turn leaves the first message exactly as it was sent.
    await collect(agent, session.id, "sikker?")
    assert provider.requests[1]["messages"][0]["content"] == sent
    measured = store.recall_latency_since(week_start().timestamp())
    assert measured["answered"] == 2 and measured["median_ms"] is not None


async def test_a_turn_never_waits_longer_than_the_deadline_for_memory(config, store):
    quick = dataclasses.replace(
        config,
        memory=dataclasses.replace(
            config.memory, recall_timeout_ms=300, first_recall_timeout_ms=300
        ),
    )
    memory = MemoryManager(quick)
    try:
        assert memory.service is not None
        assert await memory.service.ensure_running(30)
        provider = FakeProvider([text_turn("Svar uten minne.")])
        agent = make_agent(quick, store, provider)
        agent.memory = memory
        session = store.create_session(model=FAKE_MODEL)

        started = time.monotonic()
        events = await collect(agent, session.id, "en treg forespørsel")
        elapsed = time.monotonic() - started

        assert isinstance(events[-1], TurnDone) and elapsed < 1.5
        assert next(e for e in events if isinstance(e, MemoryRecalled)).outcome == TIMEOUT
        assert len(provider.requests[0]["messages"][0]["content"]) == 1  # nothing was added
        assert store.recall_latency_since(0)["too_late"] == 1
    finally:
        await memory.aclose()


async def test_automatic_recall_can_be_switched_off(config, store, manager):
    off = dataclasses.replace(
        config, memory=dataclasses.replace(config.memory, recall_timeout_ms=0)
    )
    manager.settings = off.memory
    provider = FakeProvider([text_turn("Svar.")])
    agent = make_agent(off, store, provider)
    agent.memory = manager
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "hei")
    assert not any(isinstance(e, MemoryRecalled) for e in events)


async def test_an_agent_without_auto_memory_neither_recalls_nor_saves(
    config, store, manager, state
):
    """[agents.<id>] auto_memory = false (the phone agent): Hermes' memory_mode "tools"."""
    provider = FakeProvider([text_turn("Ja.")])
    agent = make_agent(config, store, provider)
    agent.memory = manager
    agent.auto_memory = False
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "er jeg påkledd?")
    await manager.drain()

    assert isinstance(events[-1], TurnDone)
    assert not any(isinstance(e, MemoryRecalled) for e in events)
    assert read_state(state).get("items", []) == []  # nothing was saved


# the tools -----------------------------------------------------------------------------------


async def test_the_model_can_retain_recall_and_reflect(config, store, manager):
    provider = FakeProvider(
        [
            tool_turn(("t1", "memory_retain", {"content": "Garagebook bygges med Codemagic."})),
            tool_turn(("t2", "memory_recall", {"query": "hvordan bygges Garagebook"})),
            tool_turn(("t3", "memory_reflect", {"query": "hva vet du om byggene"})),
            text_turn("Notert."),
        ]
    )
    agent = make_agent(config, store, provider, manager.gary_tools())
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "husk dette")

    results = [request["messages"][-1]["content"][0] for request in provider.requests[1:]]
    assert results[0]["content"].startswith("Saved.")
    assert results[1]["content"] == "- Garagebook bygges med Codemagic. (2026-11-01)"
    assert results[2]["content"] == "Basert på 1 minner."
    assert not any(result.get("is_error") for result in results)

    # memory_recall tells a client which memories it found; the model sees only the text
    finished = {e.name: e for e in events if isinstance(e, ToolFinished)}
    found = finished["memory_recall"].memory
    assert found is not None and found["bank"] == "gary" and found["ids"] == ["i0"]
    assert found["memories"][0]["text"] == "Garagebook bygges med Codemagic."
    assert found["tokens"] == estimate_tokens([[{"type": "text", "text": results[1]["content"]}]])
    assert finished["memory_retain"].memory is None
    assert "memory" not in to_wire(finished["memory_retain"])
    assert to_wire(finished["memory_recall"])["memory"] == found
    # it counts toward the memory in the session's context, not toward recall latency
    assert store.memory_tokens(session.id) == found["tokens"]
    assert store.recall_latency_since(0)["answered"] == 0

    # memory_retain is tagged with the session and followed until it lands
    async def landed() -> bool:
        return manager.save_state(session.id)["saves"] == 1

    assert await wait_until(landed)
    saved = manager.save_state(session.id)["saved"]
    assert [m["text"] for m in saved] == ["Garagebook bygges med Codemagic."]


def test_memory_fields_go_over_the_wire_and_old_clients_ignore_new_ones():
    event = MemoryRecalled(
        12, 1, OK, bank="b", ids=["x"], memories=[{"id": "x", "text": "t"}], tokens=9
    )
    assert from_wire(to_wire(event)) == event
    # an older daemon sends only the count
    assert from_wire({"type": "memory_recalled", "ms": 5, "results": 0, "outcome": "ok"}) == (
        MemoryRecalled(5, 0, OK)
    )
    # a newer daemon's extra fields are dropped, not the event
    newer = {**to_wire(event), "something_new": True}
    assert from_wire(newer) == event
    done = ToolFinished("t", "memory_recall", False, 0.1, "p", {"ids": ["x"]})
    assert from_wire(to_wire(done)) == done


async def test_memory_tools_say_so_when_hindsight_cannot_run(config, ctx, tmp_path):
    from gary.memory import manager as manager_module

    broken = dataclasses.replace(
        config, memory=dataclasses.replace(config.memory, command=(str(tmp_path / "nope"),))
    )
    memory = MemoryManager(broken)
    original = manager_module.TOOL_START_SECONDS
    manager_module.TOOL_START_SECONDS = 0.5
    try:
        for tool, args in zip(
            memory.gary_tools(), ({"content": "x"}, {"query": "x"}, {"query": "x"}), strict=False
        ):
            result = await tool.run(args, ctx)
            assert result.is_error and "not running" in result.output
    finally:
        manager_module.TOOL_START_SECONDS = original
        await memory.aclose()


async def test_runtime_registers_memory_when_it_is_installed(config):
    runtime = Runtime(config, can_ask=True)
    try:
        await runtime.start()
        assert {"memory_retain", "memory_recall", "memory_reflect"} <= set(runtime.tools.names())
        assert any(s.startswith("## Memory") for s in runtime.agent.prompt_sections)
        assert (
            runtime.agent.memory is runtime.memory and runtime.unattended.memory is runtime.memory
        )
        assert runtime.memory is not None and runtime.memory.service is not None
        assert await wait_until(runtime.memory.service.healthy)  # warmed up in the background
    finally:
        await runtime.aclose()
        runtime.close()


async def test_client_errors(config):
    client = MemoryClient(f"http://127.0.0.1:{free_port()}", "gary")
    with pytest.raises(MemoryEngineError, match="Connect"):
        await client.recall("x")
    await client.aclose()


# config and cli -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        '[memory]\nrecall_budget = "enorm"',
        "[memory]\nrecall_timeout_ms = -1",
        '[memory]\nbank = "med mellomrom"',
        "[memory]\nukjent = 1",
    ],
)
def test_bad_memory_config_is_rejected(home: Path, text: str):
    home.mkdir(parents=True)
    (home / "config.toml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config()


def test_memory_from_the_command_line(config, state, capsys, tmp_path, monkeypatch):
    provider = FakeProvider([text_turn("Svar.")])
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda c: provider)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(""))

    assert main(["memory"]) == 0
    assert "not running" in capsys.readouterr().out
    assert main(["memory", "start"]) == 0
    assert "Bank gary has 0 memories." in capsys.readouterr().out

    archive = tmp_path / "hermes-eksport.zip"
    archive.write_text("fact:Første minne\nfact:Andre minne\nfact:Tredje minne\n", encoding="utf-8")
    flags = ["--without-observations"]  # the fake archives are not real zip files
    assert main(["memory", "import", str(archive), "--on-conflict", "replace", *flags]) == 0
    out = capsys.readouterr().out
    assert "Memories before import: 0" in out and "Memories after import: 3 (+3)" in out
    assert "Import finished." in out
    assert read_state(state)["operations"]["op-1"]["on_conflict"] == "on_conflict=replace"

    assert main(["memory", "recall", "første"]) == 0
    assert "- Første minne" in capsys.readouterr().out
    assert main(["memory", "status"]) == 0
    assert "has 3 memories" in capsys.readouterr().out

    broken = tmp_path / "ødelagt.zip"
    broken.write_text("ødelagt", encoding="utf-8")
    assert main(["memory", "import", str(broken), *flags]) == 1
    assert "Import did not finish: bad archive" in capsys.readouterr().err
    assert main(["memory", "import", str(tmp_path / "finnes-ikke.zip")]) == 1

    assert main(["-p", "hva var det første minnet?"]) == 0
    assert "memory" in capsys.readouterr().err
    assert main(["usage"]) == 0
    assert "Memory recall, median this week:" in capsys.readouterr().out


def test_memory_commands_without_an_installation(home: Path, capsys):
    # A port of its own: on the default one, `memory stop` would stop a real Hindsight that
    # happens to run on the machine.
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(f"[memory]\nport = {free_port()}\n")
    assert main(["memory"]) == 0
    assert "Memory is not installed. Run: gary memory install" in capsys.readouterr().out
    assert main(["memory", "recall", "x"]) == 1
    assert main(["memory", "stop"]) == 0
    assert "Stopped 0" in capsys.readouterr().out


# saving turns by itself ------------------------------------------------------------------------


async def test_every_finished_turn_is_saved_the_way_hermes_does_it(config, store, manager, state):
    provider = FakeProvider([text_turn("Backupen går klokka tre."), text_turn("Ja, hver natt.")])
    agent = make_agent(config, store, provider)
    agent.memory = manager
    session = store.create_session(model=FAKE_MODEL)

    await collect(agent, session.id, "når går backupen?")
    await collect(agent, session.id, "hver natt?")
    await manager.drain()

    saved = read_state(state)["items"]
    assert len(saved) == 2
    first = json.loads(saved[0]["content"])
    assert [m["role"] for m in first] == ["user", "assistant"]
    assert first[0]["content"] == "User: når går backupen?"
    assert first[1]["content"] == "Assistant: Backupen går klokka tre."
    assert RECALL_HEADER not in saved[0]["content"]  # recalled memories are not saved again
    for item in saved:  # one document per session, added to turn by turn
        assert item["document_id"] == session.id and item["update_mode"] == "append"
        assert item["tags"] == [f"session:{session.id}"] and item["context"]


async def test_saving_can_be_switched_off_and_failed_turns_are_not_saved(
    config, store, manager, state
):
    from gary.providers.base import ProviderError

    session = store.create_session(model=FAKE_MODEL)
    provider = FakeProvider(
        [
            [ProviderError("kvoten er brukt opp")],
            tool_turn(("t1", "terminal", {"command": "ls"}), stop_reason="refusal"),
            text_turn("Dette skal ikke lagres."),
        ]
    )
    agent = make_agent(config, store, provider)
    agent.memory = manager
    await collect(agent, session.id, "feiler")
    await collect(agent, session.id, "avslås")
    await manager.drain()
    assert "items" not in read_state(state)

    manager.settings = dataclasses.replace(config.memory, auto_retain=False)
    await collect(agent, session.id, "av")
    await manager.drain()
    assert "items" not in read_state(state)
    assert "saved to it by themselves" not in manager.prompt_section()


async def test_saving_never_holds_a_turn_back_even_when_hindsight_is_gone(config, store, tmp_path):
    broken = dataclasses.replace(
        config,
        memory=dataclasses.replace(
            config.memory,
            command=(str(tmp_path / "finnes-ikke"),),
            recall_timeout_ms=200,
            first_recall_timeout_ms=200,
        ),
    )
    memory = MemoryManager(broken)
    provider = FakeProvider([text_turn("Svar.")])
    agent = make_agent(broken, store, provider)
    agent.memory = memory
    session = store.create_session(model=FAKE_MODEL)

    started = time.monotonic()
    events = await collect(agent, session.id, "hei")
    assert isinstance(events[-1], TurnDone) and time.monotonic() - started < 3
    await memory.aclose()  # gives up on what could not be saved instead of hanging
    assert time.monotonic() - started < 15


async def test_turns_are_saved_in_the_order_they_happened(config, manager, state):
    """Saves run in the background, but one document is appended to, so order matters."""
    for index in range(12):
        manager.retain_turn("en-okt", f"spørsmål {index}", f"svar {index}")
    await manager.drain(30)

    saved = [json.loads(item["content"])[0]["content"] for item in read_state(state)["items"]]
    assert saved == [f"User: spørsmål {index}" for index in range(12)]


async def test_only_a_turn_appends_to_the_session_document(config, ctx, state, monkeypatch):
    memory = MemoryManager(config)
    ctx.session_id = "s1"
    retain = next(t for t in memory.gary_tools() if t.name == "memory_retain")
    assert memory.client is not None
    close = AsyncMock(wraps=memory.client.aclose)
    monkeypatch.setattr(memory.client, "aclose", close)
    try:
        result = await retain.run({"content": "The cover is blue.", "context": "book"}, ctx)
        assert not result.is_error
        memory.retain_turn("s1", "Ready.", "Thanks.", speaker="Editor")
    finally:
        await memory.aclose()  # drains the submission, without waiting for extraction
    close.assert_awaited_once()
    note, turn = read_state(state)["items"]
    assert note == {
        "content": "The cover is blue.",
        "context": "book",
        "tags": ["session:s1"],
        "timestamp": ANY,
    }
    assert turn["document_id"] == "s1" and turn["update_mode"] == "append"
    assert turn["context"] == "conversation between the user and the AI agent Gary"
    assert json.loads(turn["content"]) == [
        {"role": "user", "content": "Editor: Ready.", "timestamp": ANY},
        {"role": "assistant", "content": "Assistant: Thanks.", "timestamp": ANY},
    ]


async def test_save_receipts_and_missing_operations(config, monkeypatch):
    # Missing operations and incomplete async replies cannot confirm a save.
    replies = {
        "now": {"success": True, "async": False},
        "empty": {},
        "untracked": {"success": True, "async": True},
        "rejected": {"success": False},
    }
    polls = []

    def reply(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            session = json.loads(request.content)["items"][0]["document_id"]
            return httpx2.Response(200, json=replies.get(session, {"operation_id": session}))
        if request.url.path.endswith("/memories/list"):
            return httpx2.Response(200, json={"items": []})
        operation = request.url.path.rsplit("/", 1)[1]
        polls.append(operation)
        return httpx2.Response(404 if operation == "gone" else 200, json={"status": operation})

    memory = MemoryManager(config, transport=httpx2.MockTransport(reply))
    monkeypatch.setattr(memory.service, "ensure_running", AsyncMock(return_value=True))
    events = {}
    memory.on_saved = lambda session, event: events.update({session: event})
    expected = {
        "now": "saved",
        "completed": "saved",
        "gone": "",
        "not_found": "",
        "empty": "",
        "untracked": "",
        "rejected": "failed",
        "failed": "failed",
        "cancelled": "failed",
    }
    try:
        for session in expected:
            memory.retain_turn(session, "Question", "Answer")
        await memory.drain()

        async def done():
            return all(memory.save_state(session)["saving"] == 0 for session in expected)

        assert await wait_until(done)
        assert sorted(polls) == sorted(set(expected) - replies.keys())
        assert set(events) == {session for session, result in expected.items() if result}
        for session, result in expected.items():
            state = memory.save_state(session)
            assert state["last"] == result
            assert state["saves"] == int(bool(result))
            if result:
                assert events[session] == {
                    "bank": "gary",
                    "outcome": result,
                    "saves": 1,
                    "memories": [],
                }
    finally:
        await memory.aclose()


@pytest.mark.parametrize(
    ("error", "last"),
    [
        (httpx2.ConnectTimeout, "failed"),
        (httpx2.ConnectError, "failed"),
        (httpx2.PoolTimeout, "failed"),
        (httpx2.ReadTimeout, ""),
        (httpx2.ReadError, ""),
        (httpx2.WriteTimeout, ""),
        (httpx2.RemoteProtocolError, ""),
        (None, "failed"),  # an explicit HTTP rejection
    ],
)
async def test_a_lost_reply_is_not_a_rejected_save(config, monkeypatch, error, last):
    def reply(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            return httpx2.Response(200, json={"items": []})
        if error is not None:
            raise error("connection lost", request=request)
        return httpx2.Response(403, text="denied")

    memory = MemoryManager(config, transport=httpx2.MockTransport(reply))
    monkeypatch.setattr(memory.service, "ensure_running", AsyncMock(return_value=True))
    events = []
    memory.on_saved = lambda session, event: events.append(event["outcome"])
    try:
        memory.retain_turn("s1", "Question", "Answer")
        await memory.drain()
        state = memory.save_state("s1")
        assert state["saving"] == 0 and state["last"] == last
        assert events == ([last] if last else [])
    finally:
        await memory.aclose()


@pytest.mark.parametrize("body", [b"<html>Proxy error</html>", b"[]", b'{"results":[null]}'])
async def test_invalid_memory_reply_does_not_interrupt_the_turn(config, store, monkeypatch, body):
    def reply(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            return httpx2.Response(200, json={"items": []})
        return httpx2.Response(200, content=body)

    memory = MemoryManager(config, transport=httpx2.MockTransport(reply))
    monkeypatch.setattr(memory.service, "ensure_running", AsyncMock(return_value=True))
    agent = make_agent(config, store, FakeProvider([text_turn("Here.")]), [])
    agent.memory = memory
    session = store.create_session(model=FAKE_MODEL).id
    try:
        events = await collect(agent, session, "Where?")
        assert isinstance(events[-1], TurnDone)
        assert any(
            isinstance(event, MemoryRecalled) and event.outcome == "error" for event in events
        )
        await memory.drain()
        state = memory.save_state(session)
        assert state["saving"] == state["saves"] == 0
    finally:
        await memory.aclose()


@pytest.mark.parametrize("confirmed", [False, True])
async def test_closing_preserves_a_confirmed_save_even_if_its_preview_is_late(
    config, monkeypatch, confirmed
):
    monkeypatch.setattr("gary.memory.hindsight.POLL_SECONDS", 0)
    waiting = asyncio.Event()
    submitted = False

    async def reply(request: httpx2.Request) -> httpx2.Response:
        nonlocal submitted
        if request.method == "POST":
            submitted = True
            return httpx2.Response(200, json={"operation_id": "one"})
        if not submitted:
            return httpx2.Response(200, json={"items": []})
        if confirmed and request.url.path.endswith("/operations/one"):
            return httpx2.Response(200, json={"status": "completed"})
        # Still waiting for the operation, or already fetching the preview.
        waiting.set()
        return await asyncio.Future()

    memory = MemoryManager(config, transport=httpx2.MockTransport(reply))
    monkeypatch.setattr(memory.service, "ensure_running", AsyncMock(return_value=True))
    events = []
    memory.on_saved = lambda session, event: events.append(event)
    try:
        memory.retain_turn("s1", "Question", "Answer")
        await asyncio.wait_for(waiting.wait(), 10)
    finally:
        await memory.aclose()
    assert memory.save_state("s1")["saving"] == 0
    saved = {"bank": "gary", "outcome": "saved", "saves": 1, "memories": []}
    assert events == ([saved] if confirmed else [])


def test_is_engine_on_port():
    from gary.memory.service import is_engine_on_port

    module = ["/venv/bin/python", "-m", "gary_memory.main", "--port", "7318"]
    script = ["/venv/bin/python", "/venv/bin/gary-memory", "--daemon", "--port", "7318"]
    assert is_engine_on_port(module, "7318") and is_engine_on_port(script, "7318")
    old = ["/venv/bin/python", "-m", "hindsight_api.main", "--port", "7318"]
    assert is_engine_on_port(old, "7318")  # `gary memory stop` also stops an old Hindsight
    assert not is_engine_on_port(module, "9177")
    shell = ["bash", "-c", "pkill -f 'python -m hindsight_api.main --port 7318'"]
    assert not is_engine_on_port(shell, "7318")


def test_an_archive_without_observations_is_refused_unless_asked(config, capsys, tmp_path):
    import zipfile

    from gary.cli.memory import archive_contents

    bare = tmp_path / "uten.zip"
    with zipfile.ZipFile(bare, "w") as zf:
        zf.writestr("manifest.json", "{}")
        zf.writestr("documents/a.json", "{}")
        zf.writestr("documents/b.json", "{}")
    full = tmp_path / "med.zip"
    with zipfile.ZipFile(full, "w") as zf:
        zf.writestr("manifest.json", "{}")
        zf.writestr("documents/a.json", "{}")
        zf.writestr("observations.json", "[]")

    assert archive_contents(bare).documents == 2 and not archive_contents(bare).observations
    assert archive_contents(full).observations
    assert main(["memory", "import", str(bare)]) == 1
    assert "include_observations=true" in capsys.readouterr().err


async def test_import_shows_progress_in_documents(tmp_path, capsys, monkeypatch):
    import argparse
    import zipfile

    from gary.cli import memory as cli_memory

    monkeypatch.setattr(cli_memory, "IMPORT_POLL_SECONDS", 0)
    archive = tmp_path / "med.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for name in ("a", "b", "c", "d"):
            zf.writestr(f"documents/{name}.json", "{}")
        zf.writestr("observations.json", "[]")

    class Client:
        polls = 0

        async def memory_count(self):
            return 0

        async def stats(self):
            return {"total_documents": min(self.polls * 2, 4)}

        async def import_archive(self, path, *, on_conflict):
            return "op-1"

        async def operation(self, operation_id):
            self.polls += 1
            return {"status": "completed" if self.polls > 2 else "processing"}

    args = argparse.Namespace(file=str(archive), on_conflict="skip", timeout=10)
    assert await cli_memory._import(args, Client()) == 0
    out = capsys.readouterr().out
    assert "Imported 2 of 4 documents" in out and "Imported 4 of 4 documents" in out


async def test_the_daemon_tells_watching_clients_when_a_save_lands(config):
    from gary.server.app import API_LEVEL, App

    runtime = Runtime(config, can_ask=False)
    try:
        app = App(runtime, "token")
        queue: asyncio.Queue[dict] = asyncio.Queue()
        app.hub.watchers["s1"] = {queue}
        # every bank's manager reports to the same place
        assert runtime._bank("another").on_saved == runtime._memory_saved
        runtime._memory_saved("s1", {"bank": "gary", "saves": 1, "memories": []})
        assert queue.get_nowait() == {
            "type": "memory_saved",
            "bank": "gary",
            "saves": 1,
            "memories": [],
        }
        session = runtime.store.create_session(model=FAKE_MODEL)
        assert app._describe(session)["memory_tokens"] == 0
        assert API_LEVEL >= 11
    finally:
        for manager in runtime._banks.values():
            await manager.aclose()
