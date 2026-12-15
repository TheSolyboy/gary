"""Compaction of long sessions, against docs/config.md ("Compaction of long sessions")."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest

from gary.agent.compression import (
    PRUNE_KEEP_CHARS,
    Compressor,
    build_summary_prompt,
    context_window,
    plan,
    prune_old_tail_results,
    prune_tool_results,
    strip_thinking,
)
from gary.agent.events import ContextCompacted, TurnDone
from gary.config import CompressionConfig
from gary.providers.base import ProviderError
from gary.store import SUMMARY_PREFIX, ContextRow, Store
from tests.conftest import (
    FAKE_MODEL,
    FakeProvider,
    FakeRegistry,
    Recorder,
    collect,
    make_agent,
    text_turn,
    tool_turn,
)

WINDOW = 1000  # tokens, so the 50 % trigger is 500


def text(value: str) -> list[dict]:
    return [{"type": "text", "text": value}]


def row(index: int, role: str, content: list[dict]) -> ContextRow:
    return ContextRow(index, role, content)


def call(call_id: str) -> list[dict]:
    return [{"type": "tool_use", "id": call_id, "name": "terminal", "input": {"command": "ls"}}]


def result(call_id: str, output: str = "ok") -> list[dict]:
    return [{"type": "tool_result", "tool_use_id": call_id, "content": output}]


@pytest.fixture
def small(config):
    return dataclasses.replace(config, compression=CompressionConfig(context_window=WINDOW))


def fill(store: Store, session_id: str, count: int) -> list[dict]:
    """A plain conversation of ``count`` messages, numbered so each one can be recognised."""
    for index in range(count):
        role = "user" if index % 2 == 0 else "assistant"
        store.add_message(session_id, role, text(f"melding {index} ord{index}"))
    return store.messages(session_id)


def over_the_limit(store: Store, session_id: str, tokens: int = 600) -> None:
    """Pretend the provider reported this many tokens for the last request."""
    store.record_usage(
        session_id=session_id, model=FAKE_MODEL, input_tokens=tokens, output_tokens=0
    )


# boundaries ----------------------------------------------------------------------------------


def test_plan_protects_the_first_three_and_the_last_twenty():
    rows = [row(i + 1, "user" if i % 2 == 0 else "assistant", text(f"m{i}")) for i in range(40)]
    split = plan(rows, CompressionConfig())
    assert [r.id for r in split.head] == [1, 2, 3]
    assert [r.id for r in split.middle] == list(range(4, 21))
    assert [r.id for r in split.tail] == list(range(21, 41))


def test_plan_returns_none_when_there_is_no_middle():
    rows = [row(i + 1, "user", text("m")) for i in range(23)]
    assert plan(rows, CompressionConfig()) is None
    assert plan([], CompressionConfig()) is None


def test_plan_never_separates_a_tool_call_from_its_result():
    rows = [
        row(1, "user", text("start")),
        row(2, "assistant", text("ser på det")),
        row(3, "assistant", call("a")),  # the head would end here ...
        row(4, "user", result("a")),  # ... so its result comes along
        row(5, "assistant", text("midt")),
        row(6, "user", text("midt")),
        row(7, "assistant", call("b")),
        row(8, "user", result("b")),  # the tail would start here ...
        row(9, "assistant", text("slutt")),
        row(10, "user", text("siste")),
    ]
    split = plan(rows, CompressionConfig(protect_last_n=3))
    assert [r.id for r in split.head] == [1, 2, 3, 4]
    assert [r.id for r in split.middle] == [5, 6]
    assert [r.id for r in split.tail] == [7, 8, 9, 10]  # ... so the call comes along


def test_plan_keeps_at_least_one_user_message_in_the_tail():
    rows = [row(1, "user", text("første"))]
    rows += [row(2, "assistant", text("a")), row(3, "user", text("den siste fra brukeren"))]
    for i in range(4, 12, 2):  # a long run of tool rounds with no word from the user
        rows += [row(i, "assistant", call(f"c{i}")), row(i + 1, "user", result(f"c{i}"))]
    split = plan(rows, CompressionConfig(protect_first_n=1, protect_last_n=2))
    assert split.tail[0].id == 3
    assert [r.id for r in split.middle] == [2]


def test_prune_shortens_only_large_tool_results():
    big = "x" * 5000
    content = [*result("a", big), *result("b", "kort"), *text("y" * 5000)]
    pruned = prune_tool_results(content)
    assert pruned[0]["content"].startswith("x" * PRUNE_KEEP_CHARS)
    assert "4800 characters of old tool output cleared" in pruned[0]["content"]
    assert pruned[1:] == content[1:]
    assert content[0]["content"] == big  # the input is not changed


def test_strip_thinking():
    thinking = {"type": "thinking", "thinking": "", "signature": "s"}
    assert strip_thinking([thinking, *text("svar")]) == text("svar")
    assert strip_thinking([thinking])[0]["type"] == "text"  # never an empty message
    assert strip_thinking([]) == []


def test_context_window_table_and_override():
    settings = CompressionConfig()
    assert context_window("anthropic/claude-opus-5-5", settings) == 1_000_000
    assert context_window("openrouter/anthropic/claude-sonnet-5-5", settings) == 1_000_000
    assert context_window("anthropic/claude-haiku-4-5", settings) == 200_000
    assert context_window("lokal/qwen3", settings) == 128_000
    assert context_window("lokal/qwen3", CompressionConfig(context_window=32_000)) == 32_000


def test_summary_prompt_carries_the_date_and_the_honesty_rules():
    prompt = build_summary_prompt(
        previous=None, turns="USER: hei", today=date(2026, 11, 23), budget_tokens=2000
    )
    assert "Today's date: 2026-11-23" in prompt
    assert "## Verified" in prompt and "## Unverified / working hypotheses" in prompt
    assert "Never restate a guess" in prompt and "<previous_summary>" not in prompt


# the acceptance test -------------------------------------------------------------------------


async def test_a_session_past_half_the_window_is_compacted_and_goes_on(small, store):
    session = store.create_session(model=FAKE_MODEL)
    originals = fill(store, session.id, 30)
    over_the_limit(store, session.id)
    provider = FakeProvider([text_turn("## Goal\nRydde på serveren."), text_turn("Videre.")])
    agent = make_agent(small, store, provider)

    events = await collect(agent, session.id, "fortsett der vi slapp")

    compacted = next(e for e in events if isinstance(e, ContextCompacted))
    assert compacted.summarized and compacted.tokens_before == 600
    assert compacted.tokens_after < compacted.tokens_before
    assert isinstance(events[-1], TurnDone)  # it carried on without errors

    # What the model was then sent: the first 3 and the newest messages word for word, and the
    # summary. The tail is up to 20 messages, fewer when they would take too much room.
    sent = provider.requests[1]["messages"]
    kept = len(sent) - 3 - 1 - 1
    assert 3 <= kept <= 20
    assert sent[:3] == originals[:3]
    assert sent[3]["role"] == "user"
    assert sent[3]["content"][0]["text"] == SUMMARY_PREFIX + "## Goal\nRydde på serveren."
    assert sent[4 : 4 + kept] == originals[30 - kept :]
    assert sent[-1]["content"] == text("fortsett der vi slapp")

    # The helper model was asked first, with only the middle of the conversation.
    asked = provider.requests[0]["messages"][0]["content"][0]["text"]
    assert provider.requests[0]["tools"] == []
    assert "melding 3 " in asked and f"melding {29 - kept} " in asked
    assert "melding 2 " not in asked and f"melding {30 - kept} " not in asked
    assert f"Today's date: {date.today().isoformat()}" in asked

    # Same session, and the original history is all there and searchable.
    assert store.get_session(session.id).id == session.id
    assert store.messages(session.id)[:30] == originals
    assert [h.session.id for h in store.search("ord5")] == [session.id]
    assert len(store.list_sessions()) == 1

    # The next turn starts from the compacted context.
    provider.turns = [text_turn("Og videre.")]
    events = await collect(agent, session.id, "og så?")
    assert isinstance(events[-1], TurnDone)
    assert not any(isinstance(e, ContextCompacted) for e in events)
    assert len(provider.requests[2]["messages"]) == len(sent) + 2


async def test_the_next_compaction_updates_the_previous_summary(small, store):
    session = store.create_session(model=FAKE_MODEL)
    fill(store, session.id, 30)
    over_the_limit(store, session.id)
    provider = FakeProvider([text_turn("FØRSTE OPPSUMMERING"), text_turn("Svar 1.")])
    agent = make_agent(small, store, provider)
    await collect(agent, session.id, "første runde")

    for index in range(30, 60):
        role = "user" if index % 2 == 0 else "assistant"
        store.add_message(session.id, role, text(f"melding {index} ord{index}"))
    over_the_limit(store, session.id)
    provider.turns = [text_turn("ANDRE OPPSUMMERING"), text_turn("Svar 2.")]

    await collect(agent, session.id, "andre runde")

    asked = provider.requests[2]["messages"][0]["content"][0]["text"]
    assert "<previous_summary>\nFØRSTE OPPSUMMERING\n</previous_summary>" in asked
    assert "Update the summary with the new turns" in asked
    assert "første runde" in asked  # what came after the last cut
    assert "melding 5 " not in asked  # already inside the first summary

    sent = provider.requests[3]["messages"]
    assert [m["content"][0]["text"] for m in sent[:3]] == [
        "melding 0 ord0",
        "melding 1 ord1",
        "melding 2 ord2",
    ]
    assert sent[3]["content"][0]["text"] == SUMMARY_PREFIX + "ANDRE OPPSUMMERING"
    assert 3 + 1 + 3 + 1 <= len(sent) <= 3 + 1 + 20 + 1
    assert sum("OPPSUMMERING" in str(m) for m in sent) == 1
    assert store.message_count(session.id) == 30 + 2 + 30 + 2  # nothing was thrown away


async def test_pruning_alone_is_used_when_it_gives_enough_room(small, store):
    session = store.create_session(model=FAKE_MODEL)
    fill(store, session.id, 6)
    store.add_message(session.id, "assistant", call("big"))
    store.add_message(session.id, "user", result("big", "LOGG " * 4000))
    for index in range(22):
        store.add_message(session.id, "user" if index % 2 else "assistant", text(f"hale {index}"))
    over_the_limit(store, session.id)
    provider = FakeProvider([text_turn("Svar.")])
    agent = make_agent(small, store, provider)

    events = await collect(agent, session.id, "videre")

    compacted = next(e for e in events if isinstance(e, ContextCompacted))
    assert not compacted.summarized and compacted.tokens_after < 500
    assert len(provider.requests) == 1  # no helper model was needed
    sent = provider.requests[0]["messages"]
    assert len(sent) == 31  # every message is still there
    shortened = sent[7]["content"][0]["content"]
    assert len(shortened) < 400 and "old tool output cleared" in shortened
    assert store.messages(session.id)[7]["content"][0]["content"] == "LOGG " * 4000


async def test_a_failing_summary_is_tried_three_times_then_the_turn_goes_on(small, store):
    session = store.create_session(model=FAKE_MODEL)
    originals = fill(store, session.id, 30)
    over_the_limit(store, session.id)
    failure = [ProviderError("hjelpemodellen er nede")]
    provider = FakeProvider([failure, failure, failure, text_turn("Svar likevel.")])
    agent = make_agent(small, store, provider)

    events = await collect(agent, session.id, "videre")

    assert len(provider.requests) == 4
    compacted = next(e for e in events if isinstance(e, ContextCompacted))
    assert not compacted.summarized
    assert isinstance(events[-1], TurnDone)
    assert provider.requests[3]["messages"][:30] == originals  # nothing was dropped
    assert store.latest_compaction(session.id).attempts == 3

    # It does not hammer the helper model again on the very next turn.
    over_the_limit(store, session.id)
    provider.turns = [text_turn("Neste svar.")]
    await collect(agent, session.id, "en gang til")
    assert len(provider.requests) == 5


async def test_compaction_between_steps_when_a_tool_round_fills_the_window(small, store):
    session = store.create_session(model=FAKE_MODEL)
    fill(store, session.id, 30)
    recorder = Recorder()
    step = tool_turn(("t1", "terminal", {"command": "ls"}))
    step[-1] = dataclasses.replace(
        step[-1], usage=dataclasses.replace(step[-1].usage, input_tokens=700)
    )
    provider = FakeProvider([step, text_turn("OPPSUMMERT"), text_turn("Ferdig.")])
    agent = make_agent(small, store, provider, [recorder.tool])

    events = await collect(agent, session.id, "kjør ls")

    kinds = [type(e).__name__ for e in events]
    assert kinds.index("ToolFinished") < kinds.index("ContextCompacted") < kinds.index("TurnDone")
    sent = provider.requests[2]["messages"]
    assert sent[3]["content"][0]["text"].endswith("OPPSUMMERT")
    # The tool round that just finished is in the tail, call and result together.
    assert sent[-2]["content"][0]["type"] == "tool_use"
    assert sent[-1]["content"][0]["type"] == "tool_result"


async def test_kept_messages_lose_their_thinking_blocks_but_the_originals_do_not(small, store):
    session = store.create_session(model=FAKE_MODEL)
    thinking = {"type": "thinking", "thinking": "", "signature": "sig"}
    store.add_message(session.id, "user", text("start"))
    store.add_message(session.id, "assistant", [thinking, *text("første svar")])
    fill(store, session.id, 26)
    store.add_message(session.id, "assistant", [thinking, *text("siste svar")])
    over_the_limit(store, session.id)
    provider = FakeProvider([text_turn("OPPSUMMERT"), text_turn("Svar.")])

    await collect(make_agent(small, store, provider), session.id, "videre")

    sent = provider.requests[1]["messages"]
    assert not any(b.get("type") == "thinking" for m in sent for b in m["content"])
    assert sent[1]["content"] == text("første svar")
    stored = store.messages(session.id)
    assert stored[1]["content"][0] == thinking and stored[28]["content"][0] == thinking


async def test_manual_compaction_and_sessions_too_short_for_it(small, store):
    agent = make_agent(small, store, FakeProvider([text_turn("MANUELL")]))
    short = store.create_session(model=FAKE_MODEL)
    fill(store, short.id, 10)
    assert await agent.compact(short.id) is None
    assert await agent.compact("finnes-ikke") is None

    session = store.create_session(model=FAKE_MODEL)
    fill(store, session.id, 30)
    done = await agent.compact(session.id)  # far below the limit, but asked for
    assert done.summarized and done.messages_before == 30
    assert 3 + 1 + 3 <= done.messages_after <= 3 + 1 + 20
    assert store.context(session.id)[3]["content"][0]["text"].endswith("MANUELL")
    assert store.latest_compaction(session.id).reason == "manual"


async def test_compaction_can_be_turned_off_and_uses_its_own_model(small, store):
    session = store.create_session(model=FAKE_MODEL)
    fill(store, session.id, 30)
    over_the_limit(store, session.id)

    off = dataclasses.replace(
        small, compression=CompressionConfig(enabled=False, context_window=WINDOW)
    )
    assert not Compressor(off, store, FakeRegistry(FakeProvider())).should_compact(session)

    seen: list[str] = []

    class Registry(FakeRegistry):
        def resolve(self, spec: str):
            seen.append(spec)
            return super().resolve(spec)

    helper = dataclasses.replace(
        small, compression=CompressionConfig(context_window=WINDOW, model="fake/billig")
    )
    provider = FakeProvider([text_turn("OPPSUMMERT")])
    compressor = Compressor(helper, store, Registry(provider))
    assert compressor.should_compact(session)
    assert (await compressor.compact(session)).summarized
    assert seen == ["fake/billig"] and provider.requests[0]["model"] == "billig"
    # the helper model's tokens are counted on the session
    assert store.usage_by_model_since(0)[-1][0] == "fake/billig"


def test_context_tokens_prefers_the_newest_count(store):
    session = store.create_session(model=FAKE_MODEL)
    assert store.context_tokens(session.id) == 0
    store.record_usage(
        session_id=session.id,
        model=FAKE_MODEL,
        input_tokens=100,
        output_tokens=20,
        cache_read_tokens=300,
        cache_write_tokens=80,
    )
    assert store.context_tokens(session.id) == 500
    store.apply_compaction(
        session.id,
        head_last_id=0,
        tail_first_id=0,
        summary=None,
        overrides={},
        tokens_before=500,
        tokens_after=120,
        attempts=0,
        reason="prune",
    )
    assert store.context_tokens(session.id) == 120


# found on the server: tool-heavy sessions ------------------------------------------------------


def test_plan_bounds_the_tail_by_size_but_keeps_at_least_three():
    rows = [row(i + 1, "user" if i % 2 == 0 else "assistant", text("x" * 400)) for i in range(40)]
    split = plan(rows, CompressionConfig(), tail_tokens=250)
    assert 3 <= len(split.tail) < 20
    assert split.tail[-1].id == 40
    huge = [
        row(i + 1, "user" if i % 2 == 0 else "assistant", text("x" * 40_000)) for i in range(40)
    ]
    assert len(plan(huge, CompressionConfig(), tail_tokens=250).tail) == 3


def test_old_large_tool_results_in_the_tail_are_shortened():
    contents = []
    for i in range(8):
        contents += [call(f"c{i}"), result(f"c{i}", "x" * 5000)]
    pruned = prune_old_tail_results(contents)
    shortened = [i for i, c in enumerate(pruned) if c != contents[i]]
    assert shortened == [1, 3]  # the two oldest results; the newest six stay whole
    assert "old tool output cleared" in pruned[1][0]["content"]


def tool_heavy_session(store: Store, session_id: str, turns: int, size: int) -> None:
    """Turns like the one that failed on the server: read a file, then answer in one sentence."""
    for i in range(turns):
        store.add_message(session_id, "user", text(f"les fil {i} og oppsummer"))
        store.add_message(session_id, "assistant", call(f"c{i}"))
        store.add_message(session_id, "user", result(f"c{i}", f"fil {i}\n" + "kode " * (size // 5)))
        store.add_message(session_id, "assistant", text(f"fil {i} handler om noe."))


async def test_a_tool_heavy_session_gets_under_the_trigger(config, store):
    settings = dataclasses.replace(config, compression=CompressionConfig(context_window=30_000))
    session = store.create_session(model=FAKE_MODEL)
    tool_heavy_session(store, session.id, turns=8, size=12_000)
    over_the_limit(store, session.id, tokens=29_000)
    compressor = Compressor(
        settings, store, FakeRegistry(FakeProvider([text_turn("## Goal\nLese filer.")]))
    )

    assert compressor.should_compact(session)
    done = await compressor.compact(session)

    assert done.tokens_after < 15_000 < done.tokens_before
    context = store.context(session.id)
    assert context[0]["content"] == text("les fil 0 og oppsummer")
    assert context[-1]["content"] == text("fil 7 handler om noe.")
    assert not compressor.should_compact(session)


async def test_a_compaction_never_makes_the_session_larger(small, store):
    session = store.create_session(model=FAKE_MODEL)
    originals = fill(store, session.id, 30)
    over_the_limit(store, session.id)
    padded = "## Goal\n" + "Ingen ting å melde. " * 400
    compressor = Compressor(small, store, FakeRegistry(FakeProvider([text_turn(padded)])))

    done = await compressor.compact(session)

    assert not done.summarized and done.tokens_after <= done.tokens_before
    assert store.context(session.id) == originals  # nothing was replaced
    assert store.latest_compaction(session.id).reason == "no_gain"
    assert not compressor.should_compact(session)  # and it waits before trying again


def test_the_summary_prompt_asks_for_no_filler():
    prompt = build_summary_prompt(
        previous=None, turns="USER: hei", today=date.today(), budget_tokens=500
    )
    assert "Leave out a section you have nothing for" in prompt
    assert 'If none, write "None."' not in prompt


async def test_kept_messages_lose_their_reasoning_the_same_way(small, store):
    reasoning = {"type": "reasoning", "reasoning": "tenkte", "provider": "p", "model": "m"}
    session = store.create_session(model=FAKE_MODEL)
    store.add_message(session.id, "user", text("start"))
    store.add_message(session.id, "assistant", [reasoning, *text("første svar")])
    fill(store, session.id, 26)
    store.add_message(session.id, "assistant", [reasoning, *text("siste svar")])
    over_the_limit(store, session.id)
    provider = FakeProvider([text_turn("OPPSUMMERT"), text_turn("Svar.")])

    await collect(make_agent(small, store, provider), session.id, "videre")

    sent = provider.requests[1]["messages"]
    assert not any(b.get("type") == "reasoning" for m in sent for b in m["content"])
    assert sent[1]["content"] == text("første svar")
    assert store.messages(session.id)[1]["content"][0] == reasoning  # the original is kept
    assert strip_thinking([reasoning, *text("x")]) == text("x")
