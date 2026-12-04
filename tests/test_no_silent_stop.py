"""A turn never just stops: one that ends without words for the owner is asked once for its
answer, and a chat whose turn a restart cut off says so when Gary comes back."""

from __future__ import annotations

from gary.agent.events import TurnDone, TurnError
from gary.agent.loop import INTERRUPTED, NO_ANSWER
from gary.providers.base import Completed, Usage
from gary.strings import t
from gary.tools.suggest import SUGGEST
from tests.conftest import (
    FakeProvider,
    Recorder,
    collect,
    make_agent,
    text_turn,
    tool_turn,
)

THINKING = {"type": "thinking", "thinking": "", "signature": "sig"}


def thinking_then(*blocks: dict) -> list:
    stop = "tool_use" if any(b.get("type") == "tool_use" for b in blocks) else "end_turn"
    return [Completed([THINKING, *blocks], stop, Usage(10, 5), "fake-1")]


async def test_a_turn_that_only_suggests_is_asked_for_its_answer(config, store):
    suggest = {"steps": [{"label": "Next", "prompt": "do the next thing"}]}
    provider = FakeProvider(
        [
            tool_turn(("c1", "terminal", {"command": "ls"})),
            thinking_then({"type": "tool_use", "id": "c2", "name": "suggest", "input": suggest}),
            thinking_then(),  # the reply went into thinking: nothing for the owner
            text_turn("Done: the list is ready."),
        ]
    )
    agent = make_agent(config, store, provider, [Recorder().tool, SUGGEST])
    session = store.create_session(model="fake/fake-1")

    events = await collect(agent, session.id, "list it")

    assert isinstance(events[-1], TurnDone)
    assert len(provider.requests) == 4
    asked = provider.requests[3]["messages"][-1]
    assert asked["role"] == "user" and "no answer" in asked["content"][0]["text"]
    stored = store.messages(session.id)
    nudge = [m for m in stored if (m.get("meta") or {}).get("auto") == NO_ANSWER]
    assert len(nudge) == 1  # hidden by every client
    assert stored[-1]["content"][0]["text"] == "Done: the list is ready."


async def test_narration_before_tools_is_not_the_answer(config, store):
    provider = FakeProvider(
        [
            [
                Completed(
                    [
                        {"type": "text", "text": "Checking."},
                        {"type": "tool_use", "id": "c1", "name": "terminal", "input": {}},
                    ],
                    "tool_use",
                    Usage(10, 5),
                    "fake-1",
                )
            ],
            thinking_then(),
            text_turn("All good."),
        ]
    )
    agent = make_agent(config, store, provider, [Recorder().tool])
    session = store.create_session(model="fake/fake-1")
    events = await collect(agent, session.id, "check")
    assert isinstance(events[-1], TurnDone) and len(provider.requests) == 3


async def test_a_turn_with_an_answer_is_not_asked_again(config, store):
    provider = FakeProvider([tool_turn(("c1", "terminal", {})), text_turn("Here it is.")])
    agent = make_agent(config, store, provider, [Recorder().tool])
    session = store.create_session(model="fake/fake-1")
    await collect(agent, session.id, "go")
    assert len(provider.requests) == 2


async def test_still_silent_after_asking_says_so_in_the_chat(config, store):
    provider = FakeProvider([tool_turn(("c1", "terminal", {})), thinking_then(), thinking_then()])
    agent = make_agent(config, store, provider, [Recorder().tool])
    session = store.create_session(model="fake/fake-1")
    events = await collect(agent, session.id, "go")
    assert isinstance(events[-1], TurnError)
    assert store.messages(session.id)[-1]["content"][0]["text"] == t("error.no_completion")


def test_a_turn_cut_off_by_a_restart_says_why(store):
    notice = t("error.restarted")
    # cut off while a tool ran: the call gets a result, then the notice
    call = {"type": "tool_use", "name": "t", "input": {}}
    a = store.create_session(model="fake/fake-1")
    store.add_message(a.id, "user", [{"type": "text", "text": "go"}])
    store.add_message(a.id, "assistant", [{**call, "id": "x"}])
    # cut off between steps
    b = store.create_session(model="fake/fake-1")
    store.add_message(b.id, "user", [{"type": "text", "text": "go"}])
    store.add_message(b.id, "assistant", [{**call, "id": "y"}])
    store.add_message(b.id, "user", [{"type": "tool_result", "tool_use_id": "y", "content": "ok"}])
    # finished: left alone
    c = store.create_session(model="fake/fake-1")
    store.add_message(c.id, "user", [{"type": "text", "text": "hi"}])
    store.add_message(c.id, "assistant", [{"type": "text", "text": "hello"}])

    closed = store.close_interrupted_turns(notice, INTERRUPTED, since=0)

    assert sorted(closed) == sorted([a.id, b.id])
    first = store.messages(a.id)
    assert first[-2]["content"][0]["tool_use_id"] == "x"
    assert first[-2]["content"][0]["is_error"] is True
    assert first[-1]["content"][0]["text"] == notice
    assert store.messages(b.id)[-1]["content"][0]["text"] == notice
    assert store.messages(c.id)[-1]["content"][0]["text"] == "hello"
    # a second start changes nothing
    assert store.close_interrupted_turns(notice, INTERRUPTED, since=0) == []


async def test_an_empty_reply_after_a_tool_is_asked_for_its_answer(config, store):
    empty = [Completed([], "end_turn", Usage(10, 0), "fake-1")]
    provider = FakeProvider([tool_turn(("c1", "terminal", {})), empty, text_turn("Done.")])
    agent = make_agent(config, store, provider, [Recorder().tool])
    session = store.create_session(model="fake/fake-1")
    events = await collect(agent, session.id, "go")
    assert isinstance(events[-1], TurnDone)
    assert len(provider.requests) == 3
    assert store.messages(session.id)[-1]["content"][0]["text"] == "Done."


def test_a_note_after_tool_results_rides_inside_the_last_result():
    from gary.agent.loop import fold_notes

    note = {"type": "text", "text": "Background process p3 ended."}
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "go"}]},
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "a", "content": "one"},
                {
                    "type": "tool_result",
                    "tool_use_id": "b",
                    "content": [{"type": "text", "text": "two"}],
                },
                note,
            ],
        },
    ]
    out = fold_notes(messages)
    assert out[0] is messages[0]
    blocks = out[1]["content"]
    assert [b["type"] for b in blocks] == ["tool_result", "tool_result"]
    assert blocks[0]["content"] == "one"
    assert blocks[1]["content"] == [{"type": "text", "text": "two"}, note]
    # the stored history is untouched
    assert messages[1]["content"][-1] is note
