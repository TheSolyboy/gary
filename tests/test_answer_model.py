"""Phase 14c: the model that wrote an answer is the one named over it.

A spoken turn runs on the voice model, a typed one on the chat's, a fallback on the next model of
the list, and a chat may change model between two turns. So each model step says which model it
is (`step_started`, live) and each stored assistant message keeps it (`meta.model`, history);
a message of an old chat has none and a client falls back to the chat's model.
"""

from __future__ import annotations

import pytest

from gary.agent import loop as loop_module
from gary.agent.events import ModelFallback, StepStarted, from_wire
from gary.config import parse_config
from gary.providers.base import ProviderError
from gary.server.app import API_LEVEL
from gary.store import Store
from tests import test_serve as serve
from tests.conftest import FAKE_MODEL, FakeProvider, Recorder, collect, text_turn, tool_turn
from tests.test_harness import agent_with, overloaded
from tests.test_serve import new_session, run_turn

provider = serve.provider  # the real daemon's fake model, shared with test_serve
daemon = serve.daemon
api = serve.api


@pytest.fixture(autouse=True)
def instant_retries(monkeypatch):
    async def sleep(seconds: float) -> None:
        pass

    monkeypatch.setattr(loop_module, "_wait", sleep)


CHAT = "fake/big-1"
VOICE = "fake/small-1"


def started(events: list[dict]) -> list[str]:
    return [e["model"] for e in events if e["type"] == "step_started"]


def stored(api, session_id: str) -> list[dict]:
    return api.get(f"/v1/sessions/{session_id}", params={"messages": 1}).json()["messages"]


def written_by(messages: list[dict]) -> list[str | None]:
    return [m.get("meta", {}).get("model") for m in messages if m["role"] == "assistant"]


def test_the_api_level_says_a_client_may_read_the_model_of_an_answer(api):
    assert API_LEVEL >= 30
    assert api.get("/v1/health").json()["api"] == API_LEVEL


def test_a_typed_turn_names_the_chats_model_live_and_in_history(api, provider):
    provider.turns = [text_turn("Hello.")]
    session_id = api.post("/v1/sessions", json={"model": CHAT}).json()["id"]
    events = run_turn(api, session_id, "hi")
    assert started(events) == [CHAT]
    # before the first word, so a header can name it while the answer streams
    kinds = [e["type"] for e in events]
    assert kinds.index("step_started") < kinds.index("text_delta")
    assert written_by(stored(api, session_id)) == [CHAT]


def test_a_spoken_turn_in_a_chat_on_another_model_names_the_voice_model(api, provider, tmp_path):
    (tmp_path / "a.txt").write_text("hello")
    patched = api.patch("/v1/config", json={"voice": {"model": VOICE}})
    assert patched.status_code == 200, patched.text
    provider.turns = [
        tool_turn(("t1", "read_file", {"path": str(tmp_path / "a.txt")})),
        text_turn("It says hello."),
        text_turn("Typed, on the chat's own."),
    ]
    session_id = api.post("/v1/sessions", json={"model": CHAT}).json()["id"]

    spoken = run_turn(api, session_id, "what is in a.txt", voice=True)
    # both steps of the turn, the tool call and the answer, are the voice model's
    assert started(spoken) == [VOICE, VOICE]
    assert [r["model"] for r in provider.requests] == ["small-1", "small-1"]
    # and the chat's own model is still the chat's: the top bar and the pickers say so
    detail = api.get(f"/v1/sessions/{session_id}").json()
    assert detail["model"] == CHAT and detail["models_used"] == [VOICE]

    typed = run_turn(api, session_id, "and typed")
    assert started(typed) == [CHAT]
    assert written_by(stored(api, session_id)) == [VOICE, VOICE, CHAT]
    assert api.get(f"/v1/sessions/{session_id}").json()["models_used"] == [VOICE, CHAT]


def test_a_chat_that_changes_model_keeps_what_wrote_each_older_answer(api, provider):
    provider.turns = [text_turn("One."), text_turn("Two.")]
    session_id = api.post("/v1/sessions", json={"model": CHAT}).json()["id"]
    run_turn(api, session_id, "first")
    switched = api.post(f"/v1/sessions/{session_id}/model", json={"model": VOICE})
    assert switched.status_code == 200, switched.text
    run_turn(api, session_id, "second")
    assert written_by(stored(api, session_id)) == [CHAT, VOICE]


def test_an_old_chat_has_no_record_and_says_nothing_of_it(api, provider, home):
    session_id = new_session(api)
    store = Store(home / "gary.db")
    try:
        store.add_message(session_id, "user", [{"type": "text", "text": "old question"}])
        store.add_message(session_id, "assistant", [{"type": "text", "text": "old answer"}])
    finally:
        store.close()
    messages = stored(api, session_id)
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert "meta" not in messages[1]


async def test_a_fallback_that_answers_is_the_model_named_not_the_one_that_failed(home, store):
    config = parse_config(
        home,
        'model = "main/big"\nfallback = ["spare/small"]\n'
        '[providers.main]\ntype = "fake"\n[providers.spare]\ntype = "fake"\n',
    )
    main = FakeProvider([[overloaded()] for _ in range(4)])
    spare = FakeProvider(
        [tool_turn(("c1", "terminal", {"command": "ls"})), text_turn("Done on the spare.")]
    )
    agent = agent_with(config, store, {"main": main, "spare": spare}, [Recorder().tool])
    session = store.create_session(model="main/big")

    events = await collect(agent, session.id, "do it")

    steps = [e for e in events if isinstance(e, (StepStarted, ModelFallback))]
    # the turn began on the chat's model, it failed before it wrote anything, the spare took over
    assert steps == [
        StepStarted("main/big"),
        ModelFallback("main/big", "spare/small", steps[1].reason),
        StepStarted("spare/small"),
        StepStarted("spare/small"),
    ]
    assistants = [m for m in store.messages(session.id) if m["role"] == "assistant"]
    assert [m["meta"]["model"] for m in assistants] == ["spare/small", "spare/small"]


async def test_the_words_kept_when_a_step_fails_halfway_name_their_model(home, store):
    config = parse_config(home, 'model = "main/big"\n[providers.main]\ntype = "fake"\n')
    main = FakeProvider([[*text_turn("Half an ans")[:-1], ProviderError("boom", status=400)]])
    agent = agent_with(config, store, {"main": main})
    session = store.create_session(model="main/big")
    await collect(agent, session.id, "go")
    last = store.messages(session.id)[-1]
    assert last["role"] == "assistant" and last["meta"] == {"model": "main/big"}


def test_a_client_reads_the_event_and_an_older_one_would_skip_it():
    event = from_wire({"type": "step_started", "model": FAKE_MODEL})
    assert event == StepStarted(FAKE_MODEL)
    assert from_wire({"type": "step_started_in_the_future"}) is None
