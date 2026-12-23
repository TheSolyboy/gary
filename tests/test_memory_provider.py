"""The normal turn and session lifecycle with no Hindsight installation or client."""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from functools import partial
from unittest.mock import AsyncMock

import pytest

from gary.agent.events import MemoryRecalled, ToolFinished, TurnDone
from gary.config import AgentConfig
from gary.learning import dream as dreaming
from gary.memory.client import MemoryClient
from gary.memory.manager import RECALL_HEADER, SEARCH_SECONDS, MemoryManager
from gary.memory.provider import (
    Memory,
    MemoryCapabilities,
    MemoryProviderError,
    NoteToRemember,
    PendingSave,
    RecallRequest,
    RetainRequest,
    SaveReceipt,
    TurnToRemember,
)
from gary.memory.service import MemoryService
from gary.providers import registry
from gary.runtime import Runtime
from gary.server.app import App
from gary.server.http import HttpError, Request, Response
from tests.conftest import FakeProvider, collect, make_agent, text_turn
from tests.test_learning import chat
from tests.test_memory import wait_until


class FakeMemoryProvider:
    capabilities = MemoryCapabilities()

    def __init__(self, *matches: Memory) -> None:
        self.matches = list(matches)
        self.searches: list[RecallRequest] = []
        self.turns: list[TurnToRemember] = []
        self.notes: list[NoteToRemember] = []
        self.receipt: SaveReceipt | PendingSave = SaveReceipt("saved")
        self.closed = 0

    async def recall(self, request: RecallRequest) -> list[Memory]:
        self.searches.append(request)
        return self.matches

    async def retain(self, request: RetainRequest) -> SaveReceipt | PendingSave:
        if isinstance(request, TurnToRemember):
            self.turns.append(request)
        else:
            self.notes.append(request)
        return self.receipt

    async def aclose(self) -> None:
        self.closed += 1


@pytest.fixture(autouse=True)
def no_hindsight(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Tried to open Hindsight for another provider")

    monkeypatch.setattr(MemoryService, "__init__", unexpected)
    monkeypatch.setattr(MemoryClient, "__init__", unexpected)


async def test_a_turn_recalls_and_saves_without_giving_the_model_any_tools(config, monkeypatch):
    config = replace(config, agents={"gary": AgentConfig("gary", "Gary", tools=())})
    fact = Memory("Use a green cover.", kind="preference", id="cover")
    provider = FakeMemoryProvider(fact)
    saved = Memory("The cover is ready.", id="ready")
    provider.receipt = SaveReceipt("saved", (saved,))
    model = FakeProvider([text_turn("Ready.")])
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda cfg: model)
    runtime = Runtime(config, can_ask=True, memory_factory=lambda bank: provider)
    events = []
    runtime.on_memory_saved = lambda session, event: events.append((session, event))
    try:
        await runtime.start()
        manager = runtime.memory
        assert manager is not None and manager.available
        session = runtime.store.create_session(model=config.model).id
        turn = await collect(runtime.agent, session, "Finish the cover.")
        assert isinstance(turn[-1], TurnDone) and not any(isinstance(e, ToolFinished) for e in turn)
        [recalled] = [e for e in turn if isinstance(e, MemoryRecalled)]
        assert recalled.ids == ["cover"] and recalled.memories == [fact.wire()]
        assert recalled.tokens == runtime.store.memory_tokens(session) > 0
        [request] = model.requests
        assert not request["tools"]
        assert request["messages"][-1]["content"][-1]["text"] == RECALL_HEADER + "\n" + fact.line()
        assert provider.searches == [
            RecallRequest("Finish the cover.", session, "mid", 2000, SEARCH_SECONDS)
        ]
        await manager.drain()
        [sent] = provider.turns
        assert (sent.session_id, sent.speaker) == (session, "User")
        assert (sent.user_text, sent.answer) == ("Finish the cover.", "Ready.")
        assert not provider.notes
        assert events == [
            (session, {"bank": "gary", "outcome": "saved", "saves": 1, "memories": [saved.wire()]})
        ]
        assert manager.save_state(session)["saved"] == [saved.wire()]
    finally:
        await runtime.aclose()
        runtime.close()
    assert provider.closed == 1


async def test_banks_share_neither_results_nor_tools(config):
    agents = {
        "gary": AgentConfig("gary", "Gary"),
        "writer": AgentConfig("writer", "Writer", bank="books"),
        "editor": AgentConfig("editor", "Editor", bank="books"),
    }
    default = FakeMemoryProvider(Memory("Green.", id="1"))
    books = FakeMemoryProvider(Memory("Blue.", id="1"))
    books.capabilities = MemoryCapabilities(reflect=AsyncMock(return_value="Blue."))
    runtime = Runtime(
        replace(config, agents=agents),
        can_ask=False,
        memory_factory={"gary": default, "books": books}.__getitem__,
    )
    try:
        await runtime.start()
        main = runtime.memory
        other = runtime.agent_for("writer").memory
        assert main is not None and other is runtime.unattended_for("editor").memory
        assert main.gate is other.gate
        assert runtime.tools.get("memory_reflect") is None
        assert runtime.agent_for("writer").tools.get("memory_reflect") is not None
        assert "memory_reflect" not in "".join(runtime.agent.prompt_sections)
        assert "memory_reflect" in "".join(runtime.unattended_for("editor").prompt_sections)
        assert (await main.recall_for_turn("cover", session_id="one")).memories == tuple(
            default.matches
        )
        assert not (await main.recall_for_turn("cover", session_id="one")).memories
        assert (await main.recall_for_turn("cover", session_id="two")).memories == tuple(
            default.matches
        )
        assert (await other.recall_for_turn("cover", session_id="one")).memories == tuple(
            books.matches
        )
        other.retain_turn("one", "Cover?", "Blue.")
        await other.drain()
        assert len(books.turns) == 1 and not default.turns
        assert other.save_state("one")["bank"] == "books" and main.save_state("one")["saves"] == 0
    finally:
        await runtime.aclose()
        runtime.close()
    assert default.closed == books.closed == 1


async def test_disabled_memory_never_opens_a_provider(config):
    config = replace(config, memory=replace(config.memory, enabled=False))
    runtime = Runtime(config, can_ask=False, memory_factory=lambda bank: pytest.fail(bank))
    try:
        await runtime.start()
        assert runtime.memory is None and "memory_recall" not in runtime.tools.names()
    finally:
        await runtime.aclose()
        runtime.close()


async def test_manual_notes_and_searches_are_scoped_to_the_session(config, ctx, monkeypatch):
    ctx.session_id = "chat"
    provider = FakeMemoryProvider(Memory("Green.", id="cover"))
    manager = MemoryManager(config, provider=provider)
    tools = {tool.name: tool for tool in manager.gary_tools()}
    try:
        assert set(tools) == {"memory_retain", "memory_recall"}
        note = {"content": "Use green.", "context": "Design"}
        assert (await tools["memory_retain"].run(note, ctx)).output == "Saved."
        assert provider.notes == [NoteToRemember("chat", "Use green.", "Design")]
        found = await tools["memory_recall"].run({"query": "cover"}, ctx)
        assert found.memory and found.memory["ids"] == ["cover"]
        assert provider.searches == [RecallRequest("cover", "chat", "mid", 2000)]
        provider.receipt = SaveReceipt("failed")
        assert (await tools["memory_retain"].run(note, ctx)).is_error
        assert manager.save_state("chat")["last"] == "failed"
        with monkeypatch.context() as patch:
            patch.setattr(provider, "retain", AsyncMock(side_effect=TimeoutError))
            lost = await tools["memory_retain"].run(note, ctx)
            assert lost.is_error and "Could not confirm" in lost.output
            assert manager.save_state("chat")["saves"] == 2
        # Close immediately, before the receipt watcher gets its first chance to run.
        provider.receipt = PendingSave(AsyncMock(return_value=SaveReceipt("saved")))
        assert "pending" in (await tools["memory_retain"].run(note, ctx)).output
        assert manager.save_state("chat")["saving"] == 1
    finally:
        await manager.aclose()
    assert manager.save_state("chat")["saving"] == 0
    assert manager.save_state("chat")["last"] == "failed"


async def test_a_late_search_stays_in_its_session_and_is_cancelled_before_close(config):
    release, done = asyncio.Event(), asyncio.Event()
    order = []

    class Slow(FakeMemoryProvider):
        async def recall(self, request: RecallRequest) -> list[Memory]:
            if request.query == "first":
                await release.wait()
                done.set()
                return [Memory("Late.", id="one")]
            try:
                return await asyncio.Future()
            finally:
                order.append(request.session_id)

        async def aclose(self) -> None:
            order.append("closed")

    settings = replace(config.memory, recall_timeout_ms=10, first_recall_timeout_ms=20)
    manager = MemoryManager(replace(config, memory=settings), provider=Slow())
    try:
        assert (await manager.recall_for_turn("first", session_id="a")).outcome == "timeout"
        release.set()
        await asyncio.wait_for(done.wait(), 1)
        assert (await manager.recall_for_turn("second", session_id="b")).outcome == "timeout"
        found = await manager.recall_for_turn("third", session_id="a", first=False)
        assert found.memories == (Memory("Late.", id="one"),)
    finally:
        await manager.aclose()
    assert order[-1] == "closed" and sorted(order[:-1]) == ["a", "b"]


@pytest.mark.parametrize("outcome", ["error", "down", "timeout"])
async def test_provider_errors_do_not_break_a_turn(config, store, monkeypatch, outcome):
    provider = FakeMemoryProvider()
    failure = MemoryProviderError("unavailable", outcome=outcome)
    monkeypatch.setattr(provider, "recall", AsyncMock(side_effect=failure))
    monkeypatch.setattr(provider, "retain", AsyncMock(side_effect=failure))
    manager = MemoryManager(config, provider=provider)
    agent = make_agent(config, store, FakeProvider([text_turn("Ready.")]))
    agent.memory = manager
    try:
        session = store.create_session(model=config.model).id
        events = await collect(agent, session, "Finish.")
        assert isinstance(events[-1], TurnDone)
        [found] = [e for e in events if isinstance(e, MemoryRecalled)]
        assert found.outcome == outcome and not found.memories
        await manager.drain()
        state = manager.save_state(session)
        assert state["saving"] == 0
        if outcome == "timeout":
            assert state["saves"] == 0 and state["last"] == ""
        else:
            assert state["saves"] == 1 and state["last"] == "failed"
    finally:
        await manager.aclose()
    assert provider.closed == 1


async def test_pending_saves_do_not_block_submissions_or_announce_unconfirmed_success(config):
    started, release = asyncio.Event(), asyncio.Event()

    async def confirm() -> SaveReceipt:
        started.set()
        await release.wait()
        return SaveReceipt("unknown")

    provider = FakeMemoryProvider()
    provider.receipt = PendingSave(confirm)
    manager = MemoryManager(config, provider=provider)
    events = []
    manager.on_saved = lambda sid, event: events.append((sid, event["outcome"]))
    try:
        manager.retain_turn("one", "First", "OK")
        await asyncio.wait_for(started.wait(), 1)
        provider.receipt = SaveReceipt("saved")
        manager.retain_turn("two", "Second", "OK")
        await manager.drain(1)
        assert [r.user_text for r in provider.turns] == ["First", "Second"]
        assert manager.save_state("one")["saving"] == 1
        assert events == [("two", "saved")]
        release.set()

        async def finished():
            return not manager.save_state("one")["saving"]

        assert await wait_until(finished, seconds=1)
        state = manager.save_state("one")
        assert state["saving"] == state["saves"] == 0 and not state["last"]
        assert events == [("two", "saved")]
        # Shutdown also has to stop following a receipt that has no answer yet.
        started.clear()
        release.clear()
        provider.receipt = PendingSave(confirm)
        manager.retain_turn("three", "Third", "OK")
        await asyncio.wait_for(started.wait(), 1)
    finally:
        await manager.aclose()
    assert manager.save_state("three")["saving"] == 0 and events == [("two", "saved")]


async def test_shutdown_during_submission_cannot_tell_if_the_write_landed(config, monkeypatch):
    received = asyncio.Event()

    class Writing(FakeMemoryProvider):
        async def retain(self, request: RetainRequest) -> SaveReceipt:
            await super().retain(request)
            received.set()
            return await asyncio.Future()  # accepted, but the reply never reaches Gary

    provider = Writing()
    manager = MemoryManager(config, provider=provider)
    monkeypatch.setattr(manager, "drain", partial(manager.drain, seconds=0))
    events = []
    manager.on_saved = lambda sid, event: events.append((sid, event["outcome"]))
    try:
        manager.retain_turn("sent", "First", "OK")
        manager.retain_turn("queued", "Second", "OK")
        await asyncio.wait_for(received.wait(), 1)
    finally:
        await manager.aclose()
    assert [r.session_id for r in provider.turns] == ["sent"]
    assert manager.save_state("sent")["saving"] == manager.save_state("sent")["saves"] == 0
    assert events == [("queued", "failed")]  # Gary knows this one never left
    assert provider.closed == 1


async def test_browsing_and_tidying_never_fall_back_to_another_engine(config, monkeypatch):
    model = FakeProvider([text_turn("Nothing to change.")])
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda cfg: model)
    runtime = Runtime(config, can_ask=False, memory_factory=lambda bank: FakeMemoryProvider())
    app = App(runtime, "test")

    async def call(path, method="GET"):
        response = await app.handle(
            Request(method, path, {}, {"authorization": "Bearer test"}, b"")
        )
        assert isinstance(response, Response)
        return response

    try:
        await runtime.start()
        session = chat(runtime.store, "First", "OK", at=time.time() - 3600)
        status = await call(f"/v1/sessions/{session}/memory")
        assert status.data["enabled"] and status.data["count"] is None
        for path in ("/v1/memory/stats", "/v1/memory/graph"):
            result = await call(path)
            assert result.status == 503 and "does not support browsing" in result.data["error"]
        assert not (await call("/v1/learning")).data["memory"]
        entry = app.learning.log(
            "gary", "dreaming", "memory_deleted", "old", {"bank": "gary"}, {}, undo="partial"
        )
        with pytest.raises(HttpError, match="cannot undo") as refused:
            await call(f"/v1/learning/log/{entry}/undo", "POST")
        assert refused.value.status == 409
        original = app.learning.entry(entry)
        assert original is not None and original.undone_at is None
        assert (await dreaming.dream(runtime, "gary")).status == dreaming.DONE
        [request] = model.requests
        names = {t["name"] for t in request["tools"]}
        assert "lesson_add" in names and not any(name.startswith("memory_") for name in names)
        assert "does not support tidying" in str(request["messages"])
    finally:
        await app.aclose()
        await runtime.aclose()
        runtime.close()
