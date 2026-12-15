from __future__ import annotations

import asyncio
import dataclasses

import pytest

from gary.agent.approval import DENY, ApprovalPolicy
from gary.agent.events import (
    ApprovalNeeded,
    StepUsage,
    TextDelta,
    ToolFinished,
    ToolStarted,
    TurnDone,
    TurnError,
)
from gary.agent.loop import BLOCKED, CUT_OFF, DENIED, INTERRUPTED
from gary.providers.base import ProviderError
from gary.providers.base import TextDelta as WireText
from gary.store import Store
from gary.tools.base import Tool, ToolResult
from tests.conftest import (
    FAKE_MODEL,
    FakeProvider,
    Recorder,
    collect,
    make_agent,
    text_turn,
    tool_turn,
)


def kinds(events):
    return [type(e).__name__ for e in events]


def last_results(store: Store, session_id: str):
    message = store.messages(session_id)[-1]
    assert message["role"] == "user"
    return [b for b in message["content"] if b["type"] == "tool_result"]


async def test_plain_answer_is_streamed_stored_and_measured(config, store):
    provider = FakeProvider([text_turn("Hei på deg")])
    agent = make_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "Si hei\nmed mer tekst")

    assert kinds(events) == ["StepStarted", "TextDelta", "StepUsage", "TurnDone"]
    assert events[0].model == FAKE_MODEL  # the model that writes the step, before its first word
    assert isinstance(events[1], TextDelta) and events[1].text == "Hei på deg"
    assert isinstance(events[2], StepUsage) and events[2].first_token_ms is not None
    assert isinstance(events[3], TurnDone) and events[3].stop_reason == "end_turn"

    assert [m["role"] for m in store.messages(session.id)] == ["user", "assistant"]
    assert store.get_session(session.id).title == "Si hei"
    totals = store.usage_for_session(session.id)
    assert (totals.input_tokens, totals.output_tokens, totals.requests) == (10, 5, 1)


async def test_tool_call_runs_and_result_goes_back_to_the_model(config, store):
    recorder = Recorder(output="README.md")
    provider = FakeProvider(
        [tool_turn(("t1", "terminal", {"command": "ls"})), text_turn("Det ligger en README der.")]
    )
    agent = make_agent(config, store, provider, [recorder.tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "hva ligger her?")

    assert recorder.calls == [{"command": "ls"}]
    assert kinds(events) == [
        "StepStarted",
        "StepUsage",
        "ToolStarted",
        "ToolFinished",
        "StepStarted",
        "TextDelta",
        "StepUsage",
        "TurnDone",
    ]
    started = next(e for e in events if isinstance(e, ToolStarted))
    assert (started.name, started.summary) == ("terminal", "ls")
    second_request = provider.requests[1]["messages"]
    assert second_request[-1]["content"] == [
        {"type": "tool_result", "tool_use_id": "t1", "content": "README.md"}
    ]
    assert [t["name"] for t in provider.requests[0]["tools"]] == ["terminal"]


async def test_dangerous_command_waits_for_a_yes(config, store):
    recorder = Recorder()
    provider = FakeProvider(
        [tool_turn(("t1", "terminal", {"command": "rm -rf build"})), text_turn("Slettet.")]
    )
    agent = make_agent(config, store, provider, [recorder.tool])
    session = store.create_session(model=FAKE_MODEL)

    seen_before_answer = None
    events = []
    async for event in agent.run_turn(session.id, "rydd opp"):
        events.append(event)
        if isinstance(event, ApprovalNeeded):
            seen_before_answer = list(recorder.calls)
            assert "deletes files" in event.reason
            event.resolve(True)

    assert seen_before_answer == []  # nothing ran while the question was open
    assert recorder.calls == [{"command": "rm -rf build"}]
    assert "ApprovalNeeded" in kinds(events)


async def test_denied_command_does_not_run(config, store):
    recorder = Recorder()
    provider = FakeProvider(
        [tool_turn(("t1", "terminal", {"command": "git push --force"})), text_turn("Ok.")]
    )
    agent = make_agent(config, store, provider, [recorder.tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "push", approve=False)

    assert recorder.calls == []
    finished = next(e for e in events if isinstance(e, ToolFinished))
    assert finished.is_error
    result = provider.requests[1]["messages"][-1]["content"][0]
    assert result["content"] == DENIED and result["is_error"] is True


async def test_deny_mode_blocks_without_asking(config, store):
    recorder = Recorder()
    provider = FakeProvider(
        [tool_turn(("t1", "terminal", {"command": "rm -rf /tmp/x"})), text_turn("Ok.")]
    )
    agent = make_agent(config, store, provider, [recorder.tool], ApprovalPolicy(mode=DENY))
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "rydd")

    assert "ApprovalNeeded" not in kinds(events)
    assert recorder.calls == []
    assert provider.requests[1]["messages"][-1]["content"][0]["content"] == BLOCKED


async def test_safe_command_runs_without_asking(config, store):
    recorder = Recorder()
    provider = FakeProvider(
        [tool_turn(("t1", "terminal", {"command": "git status"})), text_turn("Rent.")]
    )
    agent = make_agent(config, store, provider, [recorder.tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "status")

    assert "ApprovalNeeded" not in kinds(events)
    assert recorder.calls == [{"command": "git status"}]


async def test_unknown_tool_and_bad_input_are_reported_not_run(config, store):
    recorder = Recorder()
    provider = FakeProvider(
        [
            tool_turn(
                ("t1", "nope", {"x": 1}),
                ("t2", "terminal", {"cmd": "ls"}),
                ("t3", "terminal", {"command": 5}),
            ),
            text_turn("Beklager."),
        ]
    )
    agent = make_agent(config, store, provider, [recorder.tool])
    session = store.create_session(model=FAKE_MODEL)

    await collect(agent, session.id, "gjør noe")

    assert recorder.calls == []
    results = provider.requests[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2", "t3"]
    assert all(r["is_error"] for r in results)
    assert "Unknown tool 'nope'" in results[0]["content"]
    assert "INVALID_INPUT" in results[1]["content"]
    assert "must be of type string" in results[2]["content"]


async def test_tool_input_cut_off_by_output_limit_is_not_run(config, store):
    recorder = Recorder()
    provider = FakeProvider(
        [
            tool_turn(("t1", "terminal", {"command": "ech"}), stop_reason="max_tokens"),
            text_turn("Prøver på nytt."),
        ]
    )
    agent = make_agent(config, store, provider, [recorder.tool])
    session = store.create_session(model=FAKE_MODEL)

    await collect(agent, session.id, "kjør")

    assert recorder.calls == []
    assert provider.requests[1]["messages"][-1]["content"][0]["content"] == CUT_OFF


async def test_a_crashing_tool_becomes_an_error_result(config, store):
    async def boom(args, ctx):
        raise RuntimeError("disk full")

    tool = dataclasses.replace(Recorder().tool, run=boom)
    provider = FakeProvider(
        [tool_turn(("t1", "terminal", {"command": "ls"})), text_turn("Det feilet.")]
    )
    agent = make_agent(config, store, provider, [tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "kjør")

    assert isinstance(events[-1], TurnDone)
    result = provider.requests[1]["messages"][-1]["content"][0]
    assert "RuntimeError: disk full" in result["content"] and result["is_error"]


async def test_interrupt_during_a_tool_leaves_a_history_the_next_turn_can_use(config, store):
    running = asyncio.Event()

    async def hang(args, ctx):
        running.set()
        await asyncio.Event().wait()
        return ToolResult("never")

    tool = dataclasses.replace(Recorder().tool, run=hang)
    provider = FakeProvider(
        [
            tool_turn(
                ("t1", "terminal", {"command": "sleep 999"}), ("t2", "terminal", {"command": "ls"})
            ),
            text_turn("Videre."),
        ]
    )
    agent = make_agent(config, store, provider, [tool])
    session = store.create_session(model=FAKE_MODEL)

    task = asyncio.create_task(collect(agent, session.id, "vent"))
    await asyncio.wait_for(running.wait(), 5)
    task.cancel()  # what Ctrl+C does
    with pytest.raises(asyncio.CancelledError):
        await task

    results = last_results(store, session.id)
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]
    assert all(r["content"] == INTERRUPTED for r in results)

    events = await collect(agent, session.id, "fortsett")
    assert isinstance(events[-1], TurnDone)
    roles = [m["role"] for m in provider.requests[1]["messages"]]
    assert roles == ["user", "assistant", "user", "user"]


async def test_interrupt_while_the_model_writes_keeps_what_was_shown(config, store):
    writing = asyncio.Event()

    async def stall():
        writing.set()
        await asyncio.Event().wait()

    provider = FakeProvider([[WireText("Halvveis i en"), stall]])
    agent = make_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)

    task = asyncio.create_task(collect(agent, session.id, "fortell"))
    await asyncio.wait_for(writing.wait(), 5)
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    messages = store.messages(session.id)
    assert messages[-1] == {
        "role": "assistant",
        "content": [{"type": "text", "text": "Halvveis i en"}],
        "meta": {"model": FAKE_MODEL},
    }


async def test_session_resumes_after_a_restart(config):
    first_store = Store(config.db_path)
    provider = FakeProvider([text_turn("Jeg heter Gary.")])
    session = first_store.create_session(model=FAKE_MODEL)
    await collect(make_agent(config, first_store, provider), session.id, "hva heter du?")
    first_store.close()  # the process goes away

    second_store = Store(config.db_path)
    try:
        provider = FakeProvider([text_turn("Gary, som sagt.")])
        agent = make_agent(config, second_store, provider)
        resumed = second_store.resolve_session(session.id[-4:])
        assert resumed is not None and resumed.id == session.id

        await collect(agent, resumed.id, "og en gang til?")

        sent = provider.requests[0]["messages"]
        assert [m["role"] for m in sent] == ["user", "assistant", "user"]
        assert sent[1]["content"][0]["text"] == "Jeg heter Gary."
        assert second_store.get_session(session.id).title == "hva heter du?"
    finally:
        second_store.close()


async def test_tool_calls_left_open_by_a_crash_are_answered_first(config, store):
    session = store.create_session(model=FAKE_MODEL)
    store.add_message(session.id, "user", [{"type": "text", "text": "kjør"}])
    store.add_message(
        session.id,
        "assistant",
        [{"type": "tool_use", "id": "t9", "name": "terminal", "input": {"command": "ls"}}],
    )
    provider = FakeProvider([text_turn("Ok.")])

    await collect(make_agent(config, store, provider), session.id, "er du der?")

    sent = provider.requests[0]["messages"]
    assert sent[2]["content"][0]["tool_use_id"] == "t9"
    assert sent[2]["content"][0]["content"] == INTERRUPTED
    assert sent[3]["content"] == [{"type": "text", "text": "er du der?"}]


async def test_provider_error_ends_the_turn_with_a_message(config, store):
    provider = FakeProvider([[WireText("Start"), ProviderError("kvoten er brukt opp")]])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(make_agent(config, store, provider), session.id, "hei")

    assert isinstance(events[-1], TurnError) and events[-1].message == "kvoten er brukt opp"
    assert store.messages(session.id)[-1]["content"][0]["text"] == "Start"


async def test_refusal_stops_without_running_tools(config, store):
    recorder = Recorder()
    provider = FakeProvider(
        [tool_turn(("t1", "terminal", {"command": "ls"}), stop_reason="refusal")]
    )
    agent = make_agent(config, store, provider, [recorder.tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "noe")

    assert recorder.calls == []
    assert isinstance(events[-1], TurnDone) and events[-1].stop_reason == "refusal"
    assert last_results(store, session.id)[0]["tool_use_id"] == "t1"


async def test_the_loop_gives_up_after_max_steps(config, store):
    config = dataclasses.replace(config, max_steps=2)
    recorder = Recorder()
    provider = FakeProvider([tool_turn((f"t{i}", "terminal", {"command": "ls"})) for i in range(5)])
    agent = make_agent(config, store, provider, [recorder.tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "loop")

    assert isinstance(events[-1], TurnError) and "2 steps" in events[-1].message
    assert len(recorder.calls) == 2


async def test_the_step_limit_is_kept_in_history_and_continue_works(config, store):
    config = dataclasses.replace(config, max_steps=2)
    recorder = Recorder()
    provider = FakeProvider(
        [tool_turn((f"t{i}", "terminal", {"command": "ls"})) for i in range(2)]
        + [text_turn("Done now.")]
    )
    agent = make_agent(config, store, provider, [recorder.tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "loop")
    notice = events[-1].message
    assert isinstance(events[-1], TurnError)

    # a reopened chat shows why it stopped, and every tool call has its answer before it
    stored = store.messages(session.id)
    assert stored[-1]["role"] == "assistant"
    assert stored[-1]["content"] == [{"type": "text", "text": notice}]
    assert "Stopped after 2 steps" in notice and "continue" in notice
    assert stored[-2]["role"] == "user"
    assert all(b["type"] == "tool_result" for b in stored[-2]["content"])

    events = await collect(agent, session.id, "continue")
    assert isinstance(events[-1], TurnDone)
    sent = provider.requests[-1]["messages"]
    roles = [m["role"] for m in sent]
    assert all(a != b for a, b in zip(roles, roles[1:], strict=False))  # turns alternate
    assert sent[-2]["content"] == [{"type": "text", "text": notice}]
    assert not any(
        b.get("type") == "tool_result" and b.get("is_error") for b in sent[-1]["content"]
    )


async def test_unknown_session_and_provider(config, store):
    agent = make_agent(config, store, FakeProvider())
    events = await collect(agent, "finnes-ikke", "hei")
    assert isinstance(events[0], TurnError)


def test_tool_registry_order_is_stable():
    from gary.tools.base import ToolRegistry

    def tool(name: str) -> Tool:
        return dataclasses.replace(Recorder().tool, name=name)

    registry = ToolRegistry([tool("b"), tool("a"), tool("c")])
    assert [s["name"] for s in registry.specs()] == ["a", "b", "c"]


async def test_the_system_prompt_is_frozen_for_the_life_of_the_session(config, store, tmp_path):
    provider = FakeProvider([text_turn("En."), text_turn("To."), text_turn("Tre.")])
    agent = make_agent(config, store, provider)
    agent.prompt_sections = ["## Skills\n- deploy: ruller ut"]
    session = store.create_session(model=FAKE_MODEL)
    first_dir, second_dir = tmp_path / "a", tmp_path / "b"

    async for _ in agent.run_turn(session.id, "første", cwd=first_dir):
        pass
    agent.prompt_sections = ["## Skills\n- noe helt annet"]  # e.g. a skill added later
    async for _ in agent.run_turn(session.id, "andre", cwd=first_dir):
        pass
    async for _ in agent.run_turn(session.id, "tredje", cwd=second_dir):
        pass

    prompts = [request["system"] for request in provider.requests]
    assert prompts[0] == prompts[1] == prompts[2]
    assert "- deploy: ruller ut" in prompts[0] and str(first_dir) in prompts[0]
    assert store.get_session(session.id).system_prompt == prompts[0]
    # Earlier messages are untouched; the move to another directory is said in the new message.
    assert provider.requests[1]["messages"][-1]["content"] == [{"type": "text", "text": "andre"}]
    moved = provider.requests[2]["messages"][-1]["content"]
    assert moved[0]["text"] == f"[The working directory is now {second_dir}]"
    assert moved[1]["text"] == "tredje"
    assert provider.requests[2]["messages"][:4] == provider.requests[1]["messages"] + [
        {"role": "assistant", "content": [{"type": "text", "text": "To."}]}
    ]


async def test_rejected_thinking_blocks_are_dropped_once_and_the_request_retried(config, store):
    from gary.providers.base import ThinkingRejected

    thinking = {"type": "thinking", "thinking": "", "signature": "gammel"}
    session = store.create_session(model=FAKE_MODEL)
    store.add_message(session.id, "user", [{"type": "text", "text": "hei"}])
    store.add_message(session.id, "assistant", [thinking, {"type": "text", "text": "hei selv"}])
    provider = FakeProvider(
        [[ThinkingRejected("bound to a different conversation")], text_turn("Nå går det.")]
    )

    events = await collect(make_agent(config, store, provider), session.id, "videre")

    assert isinstance(events[-1], TurnDone)
    assert provider.requests[0]["messages"][1]["content"][0] == thinking
    assert provider.requests[1]["messages"][1]["content"] == [{"type": "text", "text": "hei selv"}]
    assert store.messages(session.id)[1]["content"][0] == thinking  # the original is kept

    # A second rejection in the same turn is an error, not a loop.
    provider.turns = [[ThinkingRejected("x")], [ThinkingRejected("x")]]
    events = await collect(make_agent(config, store, provider), session.id, "igjen")
    assert isinstance(events[-1], TurnError)


REASONING = {"type": "reasoning", "reasoning": "Jeg ser i mappen.", "provider": "p", "model": "m"}


async def test_reasoning_from_a_step_is_in_the_history_of_the_next_and_survives_the_store(
    config, store
):
    from gary.providers.base import Completed, Usage

    call = {"type": "tool_use", "id": "t1", "name": "terminal", "input": {"command": "ls"}}
    provider = FakeProvider(
        [
            [Completed([REASONING, call], "tool_use", Usage(1, 1), "fake-1")],
            text_turn("Ferdig."),
            text_turn("Igjen."),
        ]
    )
    session = store.create_session(model=FAKE_MODEL)
    await collect(
        make_agent(config, store, provider, [Recorder().tool]), session.id, "hva ligger her?"
    )
    # the second step of the same turn sees what the first thought
    assert provider.requests[1]["messages"][1]["content"][0] == REASONING

    # and so does a later turn, which loads it from the database again
    reopened = Store(config.db_path)
    try:
        await collect(make_agent(config, reopened, provider, [Recorder().tool]), session.id, "mer")
    finally:
        reopened.close()
    assert provider.requests[2]["messages"][1]["content"][0] == REASONING


async def test_rejected_thinking_takes_reasoning_out_as_well(config, store):
    from gary.providers.base import ThinkingRejected

    session = store.create_session(model=FAKE_MODEL)
    store.add_message(session.id, "user", [{"type": "text", "text": "hei"}])
    store.add_message(session.id, "assistant", [REASONING, {"type": "text", "text": "hei selv"}])
    provider = FakeProvider([[ThinkingRejected("signature")], text_turn("Nå går det.")])

    await collect(make_agent(config, store, provider), session.id, "videre")

    assert provider.requests[1]["messages"][1]["content"] == [{"type": "text", "text": "hei selv"}]
    assert store.messages(session.id)[1]["content"][0] == REASONING  # the original stays


def test_a_spoken_turn_on_another_model_is_not_sent_the_chats_reasoning():
    from gary.agent.loop import _without_thinking

    message = {"role": "assistant", "content": [REASONING, {"type": "text", "text": "svar"}]}
    assert _without_thinking(message)["content"] == [{"type": "text", "text": "svar"}]
