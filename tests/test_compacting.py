"""Which sessions are being compacted (gary/agent/compacting.py), what the daemon says about it,
and the threshold the apps set by pressing on the context meter."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import threading
import time
from typing import Any

import httpx2
import pytest

from gary.agent.compacting import CompactionTracker, TrackedCompressor
from gary.config import THRESHOLD_MAX, THRESHOLD_MIN, CompressionConfig
from gary.providers.base import Usage
from gary.store import Store
from tests import test_serve as base
from tests.conftest import (
    FAKE_MODEL,
    FakeProvider,
    make_agent,
    text_turn,
)
from tests.test_serve import events, new_session

# The real daemon and a client for it, shared with test_serve.
provider = base.provider
daemon = base.daemon
api = base.api

# The daemon's own prompt and tool list are some thousands of tokens that compaction cannot
# shrink, so the window of these tests is a real size and the messages are real sizes too.
WINDOW = 100_000  # tokens, so the 50 % trigger is 50,000


def words(value: str) -> list[dict]:
    return [{"type": "text", "text": value}]


def fill(store: Store, session_id: str, count: int = 30, tokens: int = 60_000) -> None:
    """A conversation of ``count`` messages whose last request used ``tokens``."""
    for index in range(count):
        role = "user" if index % 2 == 0 else "assistant"
        store.add_message(session_id, role, words(f"melding {index} ord{index} " + "x " * 1000))
    store.record_usage(
        session_id=session_id, model=FAKE_MODEL, input_tokens=tokens, output_tokens=0
    )


class Gate:
    """A step of the fake provider that waits until the test lets it go."""

    def __init__(self) -> None:
        self.open = threading.Event()
        self.reached = threading.Event()

    async def wait(self) -> None:
        self.reached.set()
        await asyncio.get_running_loop().run_in_executor(None, self.open.wait)


def summary_turn(gate: Gate | None = None, text: str = "## Goal\nRydde.") -> list[Any]:
    turn = text_turn(text)
    return [gate.wait, *turn] if gate else turn


def eventually(check, seconds: float = 10.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("it did not happen in time")


# the tracker itself -------------------------------------------------------------------------


@pytest.fixture
def small(config):
    return dataclasses.replace(config, compression=CompressionConfig(context_window=WINDOW))


def test_the_tracker_tells_when_a_compaction_starts_and_ends():
    async def go() -> None:
        tracker = CompactionTracker()
        told: list[tuple[str, bool, Any]] = []
        tracker.listener = lambda sid, started, result: told.append((sid, started, result))
        release = asyncio.Event()

        async def work() -> str:
            await release.wait()
            return "done"

        task = asyncio.ensure_future(work())
        tracker.begin("s1", task)  # type: ignore[arg-type]
        assert tracker.active("s1") and not tracker.active("s2")
        assert tracker.sessions() == ["s1"] and told == [("s1", True, None)]
        release.set()
        await task
        await asyncio.sleep(0)
        assert not tracker.active("s1") and told[-1] == ("s1", False, "done")

    asyncio.run(go())


def test_a_listener_that_fails_never_breaks_a_compaction():
    async def go() -> None:
        tracker = CompactionTracker()

        def broken(*_: Any) -> None:
            raise RuntimeError("no")

        tracker.listener = broken
        task = asyncio.ensure_future(asyncio.sleep(0, "x"))
        tracker.begin("s1", task)  # type: ignore[arg-type]
        assert await task == "x"
        await asyncio.sleep(0)
        assert not tracker.active("s1")

    asyncio.run(go())


async def test_two_requests_for_one_session_make_one_compaction(small, store):
    session = store.create_session(model=FAKE_MODEL)
    fill(store, session.id)
    gate = Gate()
    fake = FakeProvider([summary_turn(gate)])
    agent = make_agent(small, store, fake)
    assert isinstance(agent.compressor, TrackedCompressor)
    told: list[tuple[bool]] = []
    agent.compressor.tracker.listener = lambda sid, started, result: told.append((started,))

    first = asyncio.ensure_future(agent.compact(session.id))
    await asyncio.sleep(0.05)
    assert agent.compressor.tracker.active(session.id)
    second = asyncio.ensure_future(agent.compact(session.id))  # pressed twice
    await asyncio.sleep(0.05)
    gate.open.set()
    one, two = await asyncio.gather(first, second)

    assert one is not None and one == two and one.summarized
    assert len(fake.requests) == 1  # one summary was asked for, not two
    assert told == [(True,), (False,)]
    assert not agent.compressor.tracker.active(session.id)


async def test_a_caller_that_is_cancelled_does_not_stop_the_compaction(small, store):
    session = store.create_session(model=FAKE_MODEL)
    fill(store, session.id)
    gate = Gate()
    agent = make_agent(small, store, FakeProvider([summary_turn(gate)]))

    caller = asyncio.ensure_future(agent.compact(session.id))
    await asyncio.sleep(0.05)
    caller.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await caller
    assert agent.compressor.tracker.active(session.id)  # still being compacted, and it says so
    gate.open.set()
    for _ in range(100):
        if not agent.compressor.tracker.active(session.id):
            break
        await asyncio.sleep(0.02)
    assert not agent.compressor.tracker.active(session.id)
    assert store.latest_compaction(session.id) is not None


async def test_a_compaction_that_fails_is_over_and_says_so(small, store):
    session = store.create_session(model=FAKE_MODEL)
    fill(store, session.id)
    agent = make_agent(small, store, FakeProvider([[RuntimeError("boom")]]))
    tracker = agent.compressor.tracker
    with pytest.raises(RuntimeError):
        await agent.compact(session.id)
    await asyncio.sleep(0)
    assert not tracker.active(session.id)


# over the daemon ----------------------------------------------------------------------------


def prepare(api: httpx2.Client, home, window: int = WINDOW) -> str:
    """A session that is over the threshold, in a daemon whose window is ``window``."""
    session = new_session(api)
    store = Store(home / "gary.db")
    fill(store, session)
    store.close()
    return session


@pytest.fixture
def small_daemon(home, provider, monkeypatch):
    (home / "config.toml").write_text(
        base.CONFIG + f"\n[compression]\ncontext_window = {WINDOW}\n", encoding="utf-8"
    )
    running = base.Daemon().start()
    yield running
    running.close()


@pytest.fixture
def small_api(small_daemon, home):
    token = (home / base.TOKEN_FILE).read_text(encoding="ascii").strip()
    with httpx2.Client(
        base_url=f"http://127.0.0.1:{small_daemon.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    ) as client:
        yield client


def watch(api: httpx2.Client, session: str) -> tuple[list[dict[str, Any]], threading.Event]:
    seen: list[dict[str, Any]] = []
    stop = threading.Event()

    def run() -> None:
        with (
            contextlib.suppress(httpx2.HTTPError),
            api.stream("GET", f"/v1/sessions/{session}/watch", timeout=30) as r,
        ):
            for line in r.iter_lines():
                if line.startswith("data:"):
                    seen.append(json.loads(line[5:]))
                if stop.is_set():
                    return

    threading.Thread(target=run, daemon=True).start()
    return seen, stop


def compacting(api: httpx2.Client, session: str) -> bool:
    return api.get(f"/v1/sessions/{session}").json()["compacting"]


def test_the_daemon_says_which_session_is_being_compacted(small_api, provider, home):
    api = small_api
    busy, other = prepare(api, home), new_session(api)
    gate = Gate()
    provider.turns = [summary_turn(gate)]
    assert api.get("/v1/health").json()["api"] >= 32
    assert not compacting(api, busy) and api.get("/v1/status").json()["compacting"] == []
    seen, stop = watch(api, busy)
    eventually(lambda: seen)
    assert seen[0]["type"] == "hello" and seen[0]["compacting"] is False

    answers: list[httpx2.Response] = []
    threading.Thread(
        target=lambda: answers.append(api.post(f"/v1/sessions/{busy}/compact")), daemon=True
    ).start()
    eventually(lambda: compacting(api, busy))

    # only that session: the other chat is not being compacted
    assert not compacting(api, other)
    assert api.get("/v1/status").json()["compacting"] == [busy]
    assert api.get(f"/v1/sessions/{busy}?messages=1").json()["compacting"] is True
    late, late_stop = watch(api, busy)  # a second device opening the chat now
    eventually(lambda: late)
    assert late[0]["type"] == "hello" and late[0]["compacting"] is True
    other_events, other_stop = watch(api, other)
    eventually(lambda: other_events)
    assert other_events[0]["compacting"] is False

    # pressed again while it runs: it waits for the first one, and no second summary is asked for
    twice: list[httpx2.Response] = []
    threading.Thread(
        target=lambda: twice.append(api.post(f"/v1/sessions/{busy}/compact")), daemon=True
    ).start()
    time.sleep(0.2)
    gate.open.set()
    eventually(lambda: len(answers) == 1 and len(twice) == 1)
    assert answers[0].json() == twice[0].json() and answers[0].json()["result"]["summarized"]
    assert len(provider.requests) == 1
    assert not compacting(api, busy) and api.get("/v1/status").json()["compacting"] == []

    kinds = eventually(lambda: [e["type"] for e in seen][1:] if len(seen) >= 3 else None)
    assert kinds == ["compaction_started", "compaction_ended"]
    ended = seen[-1]
    assert ended["result"]["summarized"] is True
    assert [e["type"] for e in other_events] == ["hello"]  # nothing happened in the other chat
    for flag in (stop, late_stop, other_stop):
        flag.set()


def test_a_compaction_the_agent_starts_in_a_turn_is_shown_too(small_api, provider, home):
    api = small_api
    busy = prepare(api, home)
    gate = Gate()
    provider.turns = [summary_turn(gate), text_turn("Videre.")]
    seen, stop = watch(api, busy)
    eventually(lambda: seen)

    done: list[list[dict]] = []

    def turn() -> None:
        with api.stream(
            "POST", f"/v1/sessions/{busy}/turns", json={"text": "fortsett"}
        ) as response:
            done.append(list(events(response)))

    threading.Thread(target=turn, daemon=True).start()
    eventually(lambda: compacting(api, busy))
    session = api.get(f"/v1/sessions/{busy}").json()
    assert session["running"] is True and session["compacting"] is True
    # the manual route is refused while a turn runs, as ever
    assert api.post(f"/v1/sessions/{busy}/compact").status_code == 409
    gate.open.set()
    eventually(lambda: done)
    assert [e["type"] for e in done[0] if e["type"] == "context_compacted"] == ["context_compacted"]
    assert not compacting(api, busy)
    types = [e["type"] for e in seen]
    assert types.index("compaction_started") < types.index("compaction_ended")
    stop.set()


def test_pressing_compact_while_the_agent_compacts_in_a_turn_waits_for_nothing_new(
    small_api, provider, home
):
    """A turn that starts while the owner's compaction runs joins it instead of making its own."""
    api = small_api
    busy = prepare(api, home)
    gate = Gate()
    provider.turns = [summary_turn(gate), text_turn("Videre.")]
    manual: list[httpx2.Response] = []
    threading.Thread(
        target=lambda: manual.append(api.post(f"/v1/sessions/{busy}/compact")), daemon=True
    ).start()
    eventually(lambda: compacting(api, busy))
    done: list[list[dict]] = []

    def turn() -> None:
        with api.stream("POST", f"/v1/sessions/{busy}/turns", json={"text": "hei"}) as r:
            done.append(list(events(r)))

    threading.Thread(target=turn, daemon=True).start()
    time.sleep(0.3)
    gate.open.set()
    eventually(lambda: manual and done)
    assert len(provider.requests) == 2  # one summary, one answer
    assert done[0][-1]["type"] == "stream_end"


# the threshold ------------------------------------------------------------------------------


def test_the_threshold_is_in_the_config_and_can_be_set(api, home):
    got = api.get("/v1/config").json()["compression"]
    assert got == {
        "enabled": True,
        "threshold": 0.5,
        "min": THRESHOLD_MIN,
        "max": THRESHOLD_MAX,
    }
    session = new_session(api)
    before = api.get(f"/v1/sessions/{session}").json()
    assert before["compact_at"] == before["context_window"] // 2

    saved = api.patch("/v1/config", json={"compression": {"threshold": 0.35}})
    assert saved.status_code == 200 and saved.json()["compression"]["threshold"] == 0.35
    assert saved.json()["restart"] == []  # applies at once
    after = api.get(f"/v1/sessions/{session}").json()
    assert after["compact_at"] == int(after["context_window"] * 0.35)
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "[compression]" in text and "threshold = 0.35" in text
    # kept: the rest of the file stays as it was
    assert 'model = "fake/fake-1"' in text


@pytest.mark.parametrize("value", [0.19, 0.91, 0, 1, -0.5, 5, "0.5", None, True, [0.5], {"a": 1}])
def test_a_threshold_outside_the_bounds_is_refused(api, value):
    refused = api.patch("/v1/config", json={"compression": {"threshold": value}})
    assert refused.status_code == 400
    assert api.get("/v1/config").json()["compression"]["threshold"] == 0.5


def test_only_the_threshold_can_be_changed_from_the_apps(api):
    for body in ({"enabled": False}, {"threshold": 0.4, "protect_last_n": 1}, {}):
        assert api.patch("/v1/config", json={"compression": body}).status_code == 400
    assert api.patch("/v1/config", json={"compression": {"threshold": 0.2}}).status_code == 200
    assert api.patch("/v1/config", json={"compression": {"threshold": 0.9}}).status_code == 200


def test_a_new_threshold_is_what_the_next_message_is_compacted_by(small_api, provider, home):
    """Lowered below what the chat uses, the chat is compacted with its next message, not before."""
    api = small_api
    session = new_session(api)
    store = Store(home / "gary.db")
    fill(store, session, tokens=30_000)  # 30 % of the window: under the mark at 50 %
    store.close()
    provider.turns = [text_turn("Hei.", Usage(30_000, 5))]
    with api.stream("POST", f"/v1/sessions/{session}/turns", json={"text": "hei"}) as r:
        kinds = [e["type"] for e in events(r)]
    assert "context_compacted" not in kinds

    assert api.get(f"/v1/sessions/{session}").json()["compact_due"] is False
    api.patch("/v1/config", json={"compression": {"threshold": 0.2}})
    info = api.get(f"/v1/sessions/{session}").json()
    assert info["compact_due"] is True  # the next message compacts it, and the apps say so
    assert info["compact_at"] == int(WINDOW * 0.2) and info["context_tokens"] > info["compact_at"]
    assert len(provider.requests) == 1  # setting it called no model: nothing was compacted

    provider.turns = [summary_turn(), text_turn("Videre.", Usage(100, 5))]
    with api.stream("POST", f"/v1/sessions/{session}/turns", json={"text": "og så?"}) as r:
        kinds = [e["type"] for e in events(r)]
    assert "context_compacted" in kinds


def test_pressing_compact_uses_the_sessions_own_agent(provider, home, monkeypatch):
    """POST /compact compacts with the agent the session belongs to (its tools, its config),
    as a compaction inside one of its turns does, not with Gary's."""
    from gary.agent.loop import Agent

    (home / "config.toml").write_text(
        base.CONFIG
        + f"\n[compression]\ncontext_window = {WINDOW}\n"
        + '\n[agents.merlin]\nmodel = "fake/fake-2"\ntools = ["read_file"]\n',
        encoding="utf-8",
    )
    used: list[tuple[str, int]] = []
    original = Agent.compact

    async def spy(self, session_id: str):
        used.append((self.agent_id, len(self.compressor.tool_specs())))
        return await original(self, session_id)

    monkeypatch.setattr(Agent, "compact", spy)
    running = base.Daemon().start()
    try:
        token = (home / base.TOKEN_FILE).read_text(encoding="ascii").strip()
        with httpx2.Client(
            base_url=f"http://127.0.0.1:{running.port}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        ) as api:
            made = api.post("/v1/sessions", json={"agent": "merlin"}).json()
            store = Store(home / "gary.db")
            fill(store, made["id"])
            store.close()
            provider.turns = [summary_turn()]
            result = api.post(f"/v1/sessions/{made['id']}/compact").json()["result"]
    finally:
        running.close()
    assert result is not None and result["summarized"]
    assert used == [("merlin", 1)]
    # the summary was written by the session's model, as inside a turn
    assert provider.requests[-1]["model"] == "fake-2"


def test_compress_in_the_terminal_uses_the_sessions_own_agent(provider, home, monkeypatch):
    """The terminal's /compress without a daemon (LocalBackend.compact) likewise."""
    from gary.agent.loop import Agent
    from gary.cli.backend import LocalBackend
    from gary.config import load_config

    (home / "config.toml").write_text(
        base.CONFIG + '\n[agents.merlin]\nmodel = "fake/fake-2"\n', encoding="utf-8"
    )
    used: list[str] = []

    async def spy(self, session_id: str):
        used.append(self.agent_id)
        return None

    monkeypatch.setattr(Agent, "compact", spy)
    backend = LocalBackend(load_config(home), can_ask=False)
    try:
        session = backend.store.create_session(model="fake/fake-2", profile="merlin")
        asyncio.run(backend.compact(session.id))
    finally:
        backend.close()
    assert used == ["merlin"]
