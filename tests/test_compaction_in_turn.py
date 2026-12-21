"""Compaction inside one long turn, against docs/config.md ("Compaction of long sessions").

The owner gives Gary a job and Gary works on it for a hundred tool calls or more in one turn.
Gary used to keep the whole running turn as the tail, so inside such a turn nothing could be
summarized and every compaction was a trim of old tool output: one every few tool calls, each
rewriting the history, so the prompt cache was written again each time.
"""

from __future__ import annotations

import copy
import dataclasses
import itertools
import json

import pytest

from gary.agent.compression import (
    IN_TURN_RULES,
    SUMMARIZER_SYSTEM,
    Compressor,
    plan,
)
from gary.agent.events import ApprovalNeeded, ContextCompacted, TurnDone
from gary.agent.progress import ProgressWatch
from gary.config import CompressionConfig
from gary.providers.base import Completed, Usage
from gary.providers.codex import to_input
from gary.providers.openai_compat import to_openai_messages
from gary.store import IN_TURN_NOTE, SUMMARY_PREFIX, ContextRow, Store
from gary.tools.base import Tool, ToolResult
from gary.tools.todo import TODO
from gary.trust.checker import SYSTEM as TRUST_SYSTEM
from tests.conftest import FAKE_MODEL, FakeProvider, make_agent, text_turn

REQUEST = "Gå gjennom alle 150 filene i prosjektet og skriv ned hva hver av dem gjør."
TASKS = [
    {"content": "Les filene", "status": "in_progress"},
    {"content": "Skriv oversikten", "status": "pending"},
]


def text(value: str) -> list[dict]:
    return [{"type": "text", "text": value}]


def output_for(number: int, chars: int) -> str:
    """A large tool result, different in its words for every file (so the progress watch sees
    real work, not the same output again)."""
    words, i = [], 0
    while sum(len(w) + 1 for w in words) < chars:
        words.append("".join(chr(97 + (number * 7 + i * 13 + k * 5) % 26) for k in range(6)))
        i += 1
    return f"fil {number}\n" + " ".join(words)


def reader(chars: int | list[int]) -> Tool:
    """The terminal, reading one file a call: ``chars`` characters, or the n-th size of a list."""

    async def run(args, ctx) -> ToolResult:
        number = int(args["command"].split("fil")[1].split(".")[0])
        size = chars if isinstance(chars, int) else chars[(number - 1) % len(chars)]
        return ToolResult(output_for(number, size))

    return Tool(
        name="terminal",
        description="read a file",
        input_schema={
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
            "additionalProperties": False,
        },
        run=run,
        summarize=lambda a: str(a.get("command", "")),
    )


class LongTurn:
    """A model doing one job in one turn: it writes its task list, then reads ``rounds`` files,
    one tool call a request, then answers. It reports its input as a provider would (about four
    characters a token), so the session fills up for real. A request with the summarizer's
    system prompt is the helper model. Every request is kept exactly as it was sent."""

    name = "fake"

    def __init__(self, rounds: int, summary_chars: int = 2_000) -> None:
        self.rounds = rounds
        self.summary_chars = summary_chars
        self.requests: list[dict] = []
        self.calls = 0
        self.todo_written = False
        self.checks = 0

    async def stream(self, **request):
        if request["system"] == TRUST_SYSTEM:
            # the trust check: a file attached to the message is outside content, so the
            # turn's tool calls are checked; the owner asked for this job
            self.checks += 1
            answer = json.dumps({"decision": "allow", "reason": "The owner asked for it."})
            yield Completed(text(answer), "end_turn", Usage(40, 10), "fake-1")
            return
        self.requests.append(copy.deepcopy(request))
        sent = [request["system"], request["tools"], request["messages"]]
        size = len(json.dumps(sent, ensure_ascii=False)) // 4
        if request["system"] == SUMMARIZER_SYSTEM:
            summary = (
                "## Goal\nBeskrive filene.\n\n## Critical context\n" + "s" * self.summary_chars
            )
            yield Completed(text(summary), "end_turn", Usage(size, len(summary) // 4), "fake-1")
            return
        if not self.todo_written:
            self.todo_written = True
            call = {"type": "tool_use", "id": "todo1", "name": "todo", "input": {"todos": TASKS}}
            yield Completed([call], "tool_use", Usage(size, 20), "fake-1")
            return
        if self.calls >= self.rounds:
            answer = text(f"Ferdig: {self.calls} filer gjennomgått.")
            yield Completed(answer, "end_turn", Usage(size, 20), "fake-1")
            return
        self.calls += 1
        read = {"command": f"cat fil{self.calls}.py"}
        call = {"type": "tool_use", "id": f"c{self.calls}", "name": "terminal", "input": read}
        yield Completed([call], "tool_use", Usage(size, 20), "fake-1")

    async def aclose(self) -> None:
        pass


def agent_requests(requests: list[dict]) -> list[dict]:
    return [r for r in requests if r["system"] != SUMMARIZER_SYSTEM]


def segments(requests: list[dict]) -> list[list[dict]]:
    """The model's requests, split wherever the helper model was asked for a summary."""
    out: list[list[dict]] = [[]]
    for request in requests:
        if request["system"] == SUMMARIZER_SYSTEM:
            out.append([])
        else:
            out[-1].append(request)
    return out


def rewrites(requests: list[dict]) -> int:
    """Requests that do not start with every message of the request before, unchanged."""
    agent = agent_requests(requests)
    return sum(
        after["messages"][: len(before["messages"])] != before["messages"]
        or after["system"] != before["system"]
        for before, after in itertools.pairwise(agent)
    )


def compactions(store: Store, session_id: str) -> list[tuple[str, bool, int | None]]:
    rows = store.conn.execute(
        "SELECT reason, summary IS NOT NULL, k.kept_id FROM compactions c"
        " LEFT JOIN compaction_kept k ON k.compaction_id = c.id WHERE c.session_id = ?"
        " ORDER BY id",
        (session_id,),
    ).fetchall()
    return [(row[0], bool(row[1]), row[2]) for row in rows]


def assert_valid_for_every_provider(messages: list[dict]) -> None:
    """What each provider type in the repo needs: roles in order and every tool result right
    after the call it answers (Anthropic, as sent), every ``tool`` message after the assistant
    message with its call (Chat Completions), every function output after its call (Responses)."""
    assert messages[0]["role"] == "user"
    for before, after in itertools.pairwise(messages):
        assert not (before["role"] == after["role"] == "assistant")
        calls = {b["id"] for b in before["content"] if b.get("type") == "tool_use"}
        results = {b["tool_use_id"] for b in after["content"] if b.get("type") == "tool_result"}
        assert results <= calls if after["role"] == "user" else not results
        if calls:
            assert after["role"] == "user" and results == calls
    for message in messages:
        if message["role"] == "user":
            first_result = next(
                (i for i, b in enumerate(message["content"]) if b.get("type") == "tool_result"),
                None,
            )
            if first_result is not None:
                assert first_result == 0  # results come first in their message
    last = messages[-1]
    assert not any(b.get("type") == "tool_use" for b in last["content"])

    chat = to_openai_messages("system", messages)
    open_calls: set[str] = set()
    for entry in chat:
        if entry["role"] == "tool":
            assert entry["tool_call_id"] in open_calls
            open_calls.discard(entry["tool_call_id"])
        else:
            assert not open_calls  # every call answered before anything else
            open_calls = {c["id"] for c in entry.get("tool_calls", [])}

    seen: set[str] = set()
    for item in to_input(messages):
        if item.get("type") == "function_call":
            seen.add(item["call_id"])
        elif item.get("type") == "function_call_output":
            assert item["call_id"] in seen


def earlier_turns(store: Store, session_id: str) -> None:
    """A short chat before the job, so the job's message is not among the protected first."""
    for index in range(3):
        store.add_message(session_id, "user", text(f"Spørsmål {index} om prosjektet."))
        store.add_message(session_id, "assistant", text(f"Svar {index}."))


async def one_long_turn(
    config, store, *, rounds=150, output_chars=6_000, history=True, window=40_000
):
    settings = dataclasses.replace(config, compression=CompressionConfig(context_window=window))
    model = LongTurn(rounds)
    agent = make_agent(settings, store, model, [reader(output_chars), TODO])  # type: ignore[arg-type]
    session = store.create_session(model=FAKE_MODEL)
    if history:
        earlier_turns(store, session.id)
    upload = agent.uploads.save("krav.txt", b"KRAV-7: hver fil skal ha en linje.\n", "text/plain")
    blocks = [a.block() for a in agent.uploads.claim(session.id, [upload.id])]
    events = []
    async for event in agent.run_turn(session.id, REQUEST, attachments=blocks, speaker="owner"):
        events.append(event)
        if isinstance(event, ApprovalNeeded):
            event.resolve(True)  # an attached file is outside content: its turn is checked
    return model, session, events, agent


# the owner's case: one turn, 150 tool rounds -------------------------------------------------


async def test_one_long_turn_is_compacted_with_summaries_and_goes_on(config, store):
    # the trigger is 50 000 tokens; every round adds about 1 600
    model, session, events, _ = await one_long_turn(config, store, window=100_000)

    assert isinstance(events[-1], TurnDone)
    assert model.calls == 150  # the whole job was done, in one turn
    assert model.checks >= 150  # every call passed the trust check (the message has a file)
    done = compactions(store, session.id)
    # Compactions with a summary, several, and never a trim on its own.
    assert len(done) >= 4
    assert [(reason, summarized) for reason, summarized, _ in done] == [("auto", True)] * len(done)
    shown = [e for e in events if isinstance(e, ContextCompacted)]
    assert len(shown) == len(done) and all(e.summarized and not e.notice for e in shown)

    # The opening message is kept as the user wrote it, with what they attached.
    opening = store.messages(session.id)[6]
    assert opening["role"] == "user" and opening["content"][0] == text(REQUEST)[0]
    opening_id = store.conn.execute(
        "SELECT id FROM messages WHERE session_id = ? ORDER BY id LIMIT 1 OFFSET 6", (session.id,)
    ).fetchone()[0]
    assert {kept for _, _, kept in done} == {opening_id}

    parts = segments(model.requests)
    assert len(parts) == len(done) + 1
    for part in parts[1:]:
        for request in part:
            sent = request["messages"]
            at = next(i for i, m in enumerate(sent) if m["content"][:1] == text(REQUEST))
            assert sent[:at] == parts[0][0]["messages"][:at]  # the protected head
            assert "KRAV-7: hver fil skal ha en linje." in json.dumps(sent[at], ensure_ascii=False)
            summary = sent[at + 1]["content"][0]["text"]
            assert summary.startswith(SUMMARY_PREFIX + IN_TURN_NOTE)
            assert "## Task list (kept by the todo tool)\n[>] Les filene\n[ ] Skriv" in summary
            assert sent[at + 2]["role"] == "assistant"  # the turn's newest rounds follow
            assert_valid_for_every_provider(sent)
    # The first request after each compaction ends with the round that was just done, whole:
    # the call the last request before it asked for, and its result.
    for before, after in itertools.pairwise(parts):
        answered = before[-1]["messages"][-1]["content"][0]["tool_use_id"]
        last_call = f"c{int(answered[1:]) + 1}"
        sent = after[0]["messages"]
        assert sent[-2]["content"][0]["id"] == last_call
        assert sent[-1]["content"][0]["tool_use_id"] == last_call
        assert not sent[-1]["content"][0]["content"].endswith("save context space ...]")

    # Between compactions: a long run of requests whose earlier part is the same, byte for byte.
    for part in parts:
        for before, after in itertools.pairwise(part):
            sent = json.dumps(before["messages"], ensure_ascii=False)
            again = json.dumps(after["messages"][: len(before["messages"])], ensure_ascii=False)
            assert again == sent
            assert after["system"] == before["system"] and after["tools"] == before["tools"]
    # each compaction leaves room for more than 20 rounds (the most there can be is about 30)
    assert all(len(part) >= 20 for part in parts[1:-1])
    assert rewrites(model.requests) == len(done)

    # The helper model was told what the turn is working on, in the user's words.
    asked = [r for r in model.requests if r["system"] == SUMMARIZER_SYSTEM]
    for request in asked:
        prompt = request["messages"][0]["content"][0]["text"]
        assert IN_TURN_RULES in prompt
        assert f"<current_request>\nUSER: {REQUEST}\n\nUSER ATTACHED" in prompt
    # The second summary updates the first and reads on from where it ended.
    assert "<previous_summary>" in asked[1]["messages"][0]["content"][0]["text"]


async def test_a_long_first_turn_of_a_chat_is_compacted_too(config, store):
    # The job is the chat's first message, so it is in the protected head and stays there.
    model, session, events, _ = await one_long_turn(config, store, rounds=120, history=False)

    assert isinstance(events[-1], TurnDone) and model.calls == 120
    done = compactions(store, session.id)
    assert len(done) >= 3
    assert {(reason, summarized, kept) for reason, summarized, kept in done} == {
        ("auto", True, None)
    }
    for request in agent_requests(model.requests):
        assert request["messages"][0]["content"][0] == text(REQUEST)[0]
        assert_valid_for_every_provider(request["messages"])
    # the helper model is still told that the turn is running, and what it is about
    for request in model.requests:
        if request["system"] == SUMMARIZER_SYSTEM:
            prompt = request["messages"][0]["content"][0]["text"]
            assert IN_TURN_RULES in prompt and f"<current_request>\nUSER: {REQUEST}" in prompt


async def test_the_progress_watch_forgets_at_a_compaction_inside_a_turn(config, store, monkeypatch):
    forgotten: list[int] = []
    original = ProgressWatch.forget

    def forget(self):
        forgotten.append(self.rounds)
        original(self)

    monkeypatch.setattr(ProgressWatch, "forget", forget)
    model, session, events, _ = await one_long_turn(config, store, rounds=60)

    assert isinstance(events[-1], TurnDone)
    done = compactions(store, session.id)
    assert len(done) >= 2 and len(forgotten) == len(done)


# where the cut falls ---------------------------------------------------------------------------


def call(call_id: str) -> list[dict]:
    return [{"type": "tool_use", "id": call_id, "name": "terminal", "input": {"command": "ls"}}]


def result(call_id: str, output: str = "ok") -> list[dict]:
    return [{"type": "tool_result", "tool_use_id": call_id, "content": output}]


def long_turn_rows(rounds: int, size: int = 4_000) -> list[ContextRow]:
    rows = [ContextRow(1, "user", text("hei")), ContextRow(2, "assistant", text("hei"))]
    rows += [ContextRow(3, "user", text("første")), ContextRow(4, "assistant", text("svar"))]
    rows.append(ContextRow(5, "user", text("jobben")))
    for i in range(rounds):
        rows.append(ContextRow(6 + 2 * i, "assistant", call(f"c{i}")))
        rows.append(ContextRow(7 + 2 * i, "user", result(f"c{i}", "x" * size)))
    return rows


def test_a_cut_inside_a_turn_keeps_its_opening_message_and_whole_rounds():
    rows = long_turn_rows(30)
    split = plan(rows, CompressionConfig(), tail_tokens=2_000)

    assert [r.id for r in split.head] == [1, 2, 3]
    assert split.kept is not None and split.kept.id == 5
    assert split.tail[0].role == "assistant" and split.tail[0].content[0]["type"] == "tool_use"
    assert 3 <= len(split.tail) <= 6 and split.tail[-1].id == rows[-1].id
    assert [r.id for r in split.middle] == [4] + list(range(6, split.tail[0].id))


def test_the_message_the_loop_names_is_the_one_kept():
    rows = long_turn_rows(30)
    # a message the loop added inside the turn (asking for the answer) is not the opening one
    rows[20:20] = [ContextRow(0, "user", text("svar nå")), ContextRow(0, "assistant", text("ok"))]
    rows = [ContextRow(i + 1, r.role, r.content) for i, r in enumerate(rows)]
    assert plan(rows, CompressionConfig(), tail_tokens=2_000).kept.id == 21
    assert plan(rows, CompressionConfig(), tail_tokens=2_000, turn_id=5).kept.id == 5


def test_a_short_turn_is_kept_whole_and_without_a_size_bound_nothing_changes():
    rows = long_turn_rows(2, size=10)
    split = plan(rows, CompressionConfig(protect_last_n=4), tail_tokens=2_000)
    assert split.kept is None and split.tail[0].id == 5
    rows = long_turn_rows(30)
    split = plan(rows, CompressionConfig(protect_last_n=4))
    assert split.kept is None and split.tail[0].id == 5  # it grows back to the user's message


def test_the_context_puts_the_kept_message_before_the_summary(store):
    session = store.create_session(model=FAKE_MODEL)
    ids = [
        store.add_message(session.id, role, content)
        for role, content in [
            ("user", text("hei")),
            ("assistant", text("hei")),
            ("user", text("jobben")),
            ("assistant", call("a")),
            ("user", result("a")),
            ("assistant", call("b")),
            ("user", result("b")),
        ]
    ]
    store.apply_compaction(
        session.id,
        head_last_id=ids[0],
        tail_first_id=ids[5],
        kept_id=ids[2],
        summary="OPPSUMMERT",
        overrides={},
        tokens_before=10,
        tokens_after=5,
        attempts=1,
        reason="auto",
    )
    sent = store.context(session.id)
    assert [m["content"] for m in sent] == [
        text("hei"),
        text("jobben"),
        text(SUMMARY_PREFIX + IN_TURN_NOTE + "OPPSUMMERT"),
        call("b"),
        result("b"),
    ]


# room: a compaction that cannot make enough of it does not come back a few calls later ---------


def test_the_next_compaction_waits_when_the_last_one_left_too_little_room(config, store):
    settings = dataclasses.replace(
        config, compression=CompressionConfig(context_window=128_000)
    )  # the trigger is 64 000, the room a compaction must leave 16 000
    compressor = Compressor(settings, store, None)
    session = store.create_session(model=FAKE_MODEL)

    def compacted_to(tokens: int) -> None:
        store.apply_compaction(
            session.id,
            head_last_id=0,
            tail_first_id=0,
            summary="s",
            overrides={},
            tokens_before=64_000,
            tokens_after=tokens,
            attempts=1,
            reason="auto",
        )

    compacted_to(40_000)  # 24 000 below the trigger: enough
    assert compressor.due_tokens(session) == 64_000
    compacted_to(52_000)  # 12 000 below: not enough, so it waits until 68 000
    assert compressor.due_tokens(session) == 68_000
    compacted_to(110_000)  # never past 90 % of the window
    assert compressor.due_tokens(session) == 115_200


async def test_a_compaction_that_cannot_make_room_says_why_and_is_not_repeated(config, store):
    # The system prompt alone takes most of the trigger: no compaction can leave a quarter of
    # it free. It makes what room it can, says so once, and the next one waits.
    settings = dataclasses.replace(config, compression=CompressionConfig(context_window=40_000))
    model = LongTurn(60)
    agent = make_agent(settings, store, model, [reader(6_000), TODO])  # type: ignore[arg-type]
    session = store.create_session(model=FAKE_MODEL)
    store.set_system_prompt(session.id, "Du er Gary. " + "regel " * 9_000)  # about 13 500 tokens
    earlier_turns(store, session.id)

    events = [e async for e in agent.run_turn(session.id, REQUEST, speaker="owner")]

    assert isinstance(events[-1], TurnDone) and model.calls == 60
    shown = [e for e in events if isinstance(e, ContextCompacted)]
    assert shown and all(e.summarized for e in shown)
    assert all("system prompt and the tools alone take about" in e.notice for e in shown)
    # Each compaction is followed by at least a quarter of the trigger's growth (5 000 tokens,
    # here three rounds of 1 500) before the next one: never one round later.
    parts = segments(model.requests)
    assert all(len(part) >= 3 for part in parts[1:-1])
    done = store.conn.execute(
        "SELECT tokens_before, tokens_after FROM compactions WHERE session_id = ? ORDER BY id",
        (session.id,),
    ).fetchall()
    for (_, after), (before, _) in itertools.pairwise(done):
        assert before - after >= 5_000


# spoken turns ----------------------------------------------------------------------------------


async def test_a_spoken_turn_never_waits_for_a_summary(config, store):
    settings = dataclasses.replace(config, compression=CompressionConfig(context_window=1_000))
    session = store.create_session(model=FAKE_MODEL)
    for index in range(30):
        role = "user" if index % 2 == 0 else "assistant"
        store.add_message(session.id, role, text(f"melding {index}"))
    store.record_usage(session_id=session.id, model=FAKE_MODEL, input_tokens=600, output_tokens=0)
    provider = FakeProvider([text_turn("Hei."), text_turn("OPPSUMMERT"), text_turn("Svar.")])
    agent = make_agent(settings, store, provider)

    spoken = [e async for e in agent.run_turn(session.id, "hei", voice=True)]

    # past the threshold, but the spoken turn answers at once: no request to the helper model
    assert isinstance(spoken[-1], TurnDone)
    assert not any(isinstance(e, ContextCompacted) for e in spoken)
    assert len(provider.requests) == 1 and provider.requests[0]["system"] != SUMMARIZER_SYSTEM
    # the next typed turn compacts as usual
    store.record_usage(session_id=session.id, model=FAKE_MODEL, input_tokens=600, output_tokens=0)
    typed = [e async for e in agent.run_turn(session.id, "videre")]
    assert next(e for e in typed if isinstance(e, ContextCompacted)).summarized
    assert provider.requests[1]["system"] == SUMMARIZER_SYSTEM


async def test_a_spoken_turn_past_the_hard_limit_trims_without_a_model_call(config, store):
    settings = dataclasses.replace(config, compression=CompressionConfig(context_window=1_000))
    session = store.create_session(model=FAKE_MODEL)
    for index in range(6):
        store.add_message(session.id, "user" if index % 2 == 0 else "assistant", text("m"))
    store.add_message(session.id, "assistant", call("big"))
    store.add_message(session.id, "user", result("big", "LOGG " * 4000))
    for index in range(22):
        store.add_message(session.id, "assistant" if index % 2 == 0 else "user", text("hale"))
    store.record_usage(session_id=session.id, model=FAKE_MODEL, input_tokens=950, output_tokens=0)
    provider = FakeProvider([text_turn("Hei.")])
    agent = make_agent(settings, store, provider)

    spoken = [e async for e in agent.run_turn(session.id, "hei", voice=True)]

    compacted = next(e for e in spoken if isinstance(e, ContextCompacted))
    assert not compacted.summarized and compacted.tokens_after < compacted.tokens_before
    assert [r["system"] != SUMMARIZER_SYSTEM for r in provider.requests] == [True]
    assert store.latest_compaction(session.id).reason == "trim"


# A chat on a model with a 1M window whose spoken turns run on one with 200K.
BIG_CHAT = "fake/claude-opus-5-5"
SMALL_VOICE = "fake/claude-haiku-4-5"


def full_session(store: Store, model: str, tokens: int):
    session = store.create_session(model=model)
    for index in range(6):
        store.add_message(session.id, "user" if index % 2 == 0 else "assistant", text("m"))
    store.add_message(session.id, "assistant", call("big"))
    store.add_message(session.id, "user", result("big", "LOGG " * 4000))
    for index in range(22):
        store.add_message(session.id, "assistant" if index % 2 == 0 else "user", text("hale"))
    store.record_usage(session_id=session.id, model=model, input_tokens=tokens, output_tokens=0)
    return session


@pytest.mark.parametrize(("voice_model", "trimmed"), [(SMALL_VOICE, True), ("chat", False)])
async def test_a_spoken_turn_measures_the_hard_limit_by_the_model_that_answers_it(
    config, store, voice_model, trimmed
):
    # 190 000 tokens: far below 90 % of the chat model's 1M window, but past 90 % of the 200K
    # of the model that answers the spoken turn, whose request would not fit.
    settings = dataclasses.replace(
        config,
        compression=CompressionConfig(),
        voice=dataclasses.replace(config.voice, model=voice_model),
    )
    session = full_session(store, BIG_CHAT, 190_000)
    provider = FakeProvider([text_turn("Hei.")])
    agent = make_agent(settings, store, provider)

    spoken = [e async for e in agent.run_turn(session.id, "hei", voice=True)]

    assert isinstance(spoken[-1], TurnDone)
    compacted = [e for e in spoken if isinstance(e, ContextCompacted)]
    assert bool(compacted) is trimmed
    assert [r["system"] != SUMMARIZER_SYSTEM for r in provider.requests] == [True]
    expected = SMALL_VOICE if trimmed else BIG_CHAT
    assert provider.requests[0]["model"] == expected.partition("/")[2]
    if trimmed:
        assert not compacted[0].summarized
        assert compacted[0].tokens_after < compacted[0].tokens_before
        assert store.latest_compaction(session.id).reason == "trim"


# the owner's record ----------------------------------------------------------------------------

# One of the owner's sessions: one long turn, a trigger of about 64 000 tokens. After its first
# compaction the context grew by these amounts between compactions, over these seconds, and every
# one of those eleven compactions rewrote the history (ten trims, then a summary).
GROWTH = [30941, 24697, 15298, 8573, 4319, 4916, 7582, 21159, 10590, 10734, 4276]
SECONDS = [54, 25, 19, 8, 6, 9, 23, 39, 51, 76, 91]
# The part of every request that compaction cannot shrink. With 28 000 tokens the code before
# this change, replayed on the record, gives what the owner saw: trims down to 40 000 to 61 000
# tokens and eleven rewrites after the first compaction. (A bare install measures about 3 700:
# 18 tools and a short system prompt; memory, MCP servers, skills and project files add to it.)
FIXED_TOKENS = 28_000


def record_sizes() -> list[int]:
    """The record as tool results, one call every ~6 s: each interval's growth in equal calls."""
    sizes = []
    for growth, seconds in zip(GROWTH, SECONDS, strict=True):
        calls = max(1, round(seconds / 6))
        sizes += [growth // calls - 30] * calls  # less the call message itself
    return sizes


async def test_the_owners_long_turn_is_compacted_a_few_times_not_trimmed_eleven(config, store):
    settings = dataclasses.replace(config, compression=CompressionConfig(context_window=128_000))
    sizes: dict[int, int] = {}  # call number -> tokens of its result; 4 000 until the record

    async def run(args, ctx) -> ToolResult:
        number = int(args["command"].split("fil")[1].split(".")[0])
        return ToolResult(output_for(number, sizes.get(number, 4_000) * 4))

    tool = dataclasses.replace(reader(0), run=run)
    model = LongTurn(10_000)
    agent = make_agent(settings, store, model, [tool, TODO])  # type: ignore[arg-type]
    session = store.create_session(model=FAKE_MODEL)
    store.set_system_prompt(session.id, "Du er Gary. " + "regel " * (FIXED_TOKENS * 4 // 6))
    earlier_turns(store, session.id)

    events, first = [], None
    async for event in agent.run_turn(session.id, REQUEST, speaker="owner"):
        events.append(event)
        if isinstance(event, ContextCompacted) and first is None:
            # the record starts here: its results, then the job is done
            first = len(model.requests)
            stretch = record_sizes()
            for offset, tokens in enumerate(stretch, start=1):
                sizes[model.calls + offset] = tokens
            model.rounds = model.calls + len(stretch)

    assert isinstance(events[-1], TurnDone) and first is not None
    done = store.conn.execute(
        "SELECT reason, summary IS NOT NULL, tokens_after FROM compactions WHERE session_id = ?",
        (session.id,),
    ).fetchall()
    # Every compaction is a summary, and each leaves at least a quarter of the trigger free.
    assert all(reason == "auto" and summarized for reason, summarized, _ in done)
    assert all(after <= 64_000 - 16_000 for _, _, after in done)
    assert not any(e.notice for e in events if isinstance(e, ContextCompacted))
    # Over the same stretch, the history is rewritten a few times instead of eleven.
    after_first = rewrites(model.requests[first:])
    assert 1 <= after_first <= 5
