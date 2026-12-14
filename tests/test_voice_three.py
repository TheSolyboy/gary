"""Voice, third round (phase 14): what broke on the owner's own Gary, each cause shown first as it
was (a typed turn still does it) and then gone in a spoken turn.

1. A spoken turn is over when its answer is: next steps after the answer do not ask the model
   again, a spoken turn is not reviewed, and a "no answer" nudge only ever comes before the
   answer.
2. (The apps' loop: apps/desktop/src/lib/voiceLoop.test.ts.)
3. Memory never holds a spoken answer back for more than about a second, the first message
   included; what comes later is used in the turn's next request or in the next turn.
4. With no voice model chosen a spoken turn runs on a fast model of the chat's provider.
5. The language reaches the model and the voice (and the trace keeps no words).
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from gary.agent import voice as voice_rules
from gary.agent.events import (
    MemoryRecalled,
    ReviewStarted,
    StepStarted,
    Suggestions,
    TextDelta,
    TurnDone,
)
from gary.agent.loop import VOICE_RECALL_SECONDS, spoken
from gary.config import ConfigError, ProviderConfig, VoiceConfig, parse_config
from gary.memory.client import Memory
from gary.memory.manager import RecallOutcome
from gary.providers.base import Completed, Usage
from gary.providers.base import TextDelta as WireDelta
from gary.strings import t
from gary.voice import Voice, short_language
from gary.voice.service import default_voice
from gary.voice.trace import MAX_FILE_BYTES, MAX_SESSIONS, TraceError, Traces
from tests.conftest import FAKE_MODEL, text_turn, tool_turn
from tests.test_agentic import RoutingProvider
from tests.test_review import BLOCKER, _agent, _repo, _verdict, _write

STEPS = {"steps": [{"label": "Add cheese", "prompt": "add cheese"}]}


def said_then_steps(text: str, call: str = "s1") -> list[Any]:
    """A step that answers and then offers a next step (what Opus does after a task)."""
    content = [
        {"type": "text", "text": text},
        {"type": "tool_use", "id": call, "name": "suggest", "input": STEPS},
    ]
    return [WireDelta(text), Completed(content, "tool_use", Usage(20, 8), "fake-1")]


async def turn(agent, session_id: str, text: str, cwd: Path, **kwargs: Any) -> list[Any]:
    kwargs.setdefault("speaker", "owner")
    return [e async for e in agent.run_turn(session_id, text, cwd=cwd, **kwargs)]


def after_answer(events: list[Any]) -> list[str]:
    """What the turn did after the last words it said."""
    last = max(i for i, e in enumerate(events) if isinstance(e, TextDelta) and e.text)
    return [
        type(e).__name__
        for e in events[last + 1 :]
        if not (isinstance(e, TextDelta) and not e.text) and not isinstance(e, StepStarted)
    ]


# 1. a spoken turn ends with its answer ---------------------------------------------------------


async def test_next_steps_after_the_answer_ask_the_model_again_only_in_a_typed_turn(
    config, store, tmp_path
):
    provider = RoutingProvider({"PARENT": [said_then_steps("Done."), text_turn("")] * 2})
    agent = _agent(config, store, provider, enabled=False)
    typed = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    events = await turn(agent, typed.id, "PARENT add milk", tmp_path)
    # as it was: the steps are run, the model is asked again, then the buttons and the end
    assert len(provider.requests) == 2
    assert after_answer(events) == [
        "StepUsage",
        "ToolStarted",
        "ToolFinished",
        "StepUsage",
        "Suggestions",
        "TurnDone",
    ]

    talked = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    events = await turn(agent, talked.id, "PARENT add milk", tmp_path, voice=True)
    # spoken: the answer's own step is the last request, and the turn is over with it
    assert len(provider.requests) == 3
    assert after_answer(events) == ["StepUsage", "TurnDone"]
    assert not any(isinstance(e, Suggestions) for e in events)
    assert events[-1] == TurnDone("end_turn", None)
    # stored: the answer without the steps it offered, so the history has no call without a
    # result and the next message follows the answer
    last = store.messages(talked.id)[-1]
    assert last["role"] == "assistant" and last["content"] == [{"type": "text", "text": "Done."}]
    assert "suggestions" not in last.get("meta", {})
    # and the model was told not to offer them
    note = provider.requests[-1]["messages"][-1]["content"]
    assert any("Do not offer next steps with suggest" in b.get("text", "") for b in note)


async def test_steps_before_any_words_still_get_the_answer_after_them(config, store, tmp_path):
    # no words yet: the steps are not the answer, so the turn goes on as it always did
    provider = RoutingProvider(
        {"PARENT": [tool_turn(("s1", "suggest", STEPS)), text_turn("Done.")]}
    )
    agent = _agent(config, store, provider, enabled=False)
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    events = await turn(agent, session.id, "PARENT go", tmp_path, voice=True)
    assert len(provider.requests) == 2 and after_answer(events) == ["StepUsage", "TurnDone"]
    # and no buttons come in a spoken turn at all
    assert not any(isinstance(e, Suggestions) for e in events)


async def test_a_spoken_turn_that_changed_code_is_not_reviewed_a_typed_one_is(
    config, store, tmp_path
):
    config = replace(config, voice=VoiceConfig(read_only=False))  # it may write itself
    repo = _repo(tmp_path / "repo")
    target = repo / "calc.py"
    provider = RoutingProvider(
        {
            "Review this change": [_verdict(BLOCKER), _verdict()],
            "PARENT": [
                _write("w1", target, "def add(a, b):\n    return a - b\n"),
                text_turn("Done."),
                text_turn("Fixed."),
                _write("w2", target, "def add(a, b):\n    return a + b\n"),
                text_turn("Done again."),
            ],
        }
    )
    agent = _agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL, cwd=str(repo))
    started = time.monotonic()
    typed = await turn(agent, session.id, "PARENT make add", repo)
    # as it was: two reviews and a fix turn after the answer
    assert sum(isinstance(e, ReviewStarted) for e in typed) == 2
    assert "ReviewStarted" in after_answer(typed)[:3] or "ReviewStarted" in [
        type(e).__name__ for e in typed[typed.index(TextDelta("Done.")) :]
    ]
    assert time.monotonic() - started < 30

    spoken_events = await turn(agent, session.id, "PARENT fix it back", repo, voice=True)
    assert not any(isinstance(e, ReviewStarted) for e in spoken_events)
    assert after_answer(spoken_events) == ["StepUsage", "TurnDone"]
    assert target.read_text() == "def add(a, b):\n    return a + b\n"


async def test_a_nudge_comes_before_the_answer_never_after_it(config, store, tmp_path):
    # the model read a file and then said nothing: it is asked once for its answer, and the turn
    # ends with that answer's own step
    (tmp_path / "notes.txt").write_text("bread\n")
    provider = RoutingProvider(
        {
            "PARENT": [
                tool_turn(("r1", "read_file", {"path": str(tmp_path / "notes.txt")})),
                text_turn(""),
                text_turn("Bread."),
            ]
        }
    )
    agent = _agent(config, store, provider, enabled=False)
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    events = await turn(agent, session.id, "PARENT what is on the list?", tmp_path, voice=True)
    assert len(provider.requests) == 3
    assert t("nudge.no_answer") in json.dumps(provider.requests[2]["messages"][-1])
    assert after_answer(events) == ["StepUsage", "TurnDone"]


# 3. memory -------------------------------------------------------------------------------------


class SlowMemory:
    """A memory whose recall takes ``seconds``; records when each recall and request began."""

    def __init__(self, seconds: float, text: str = "Ola's car is a Volvo") -> None:
        self.seconds = seconds
        self.text = text
        self.settings = SimpleNamespace(recall_timeout_ms=4000, bank="gary")
        self.retained: list[tuple[str, str, str]] = []
        self.cancelled = 0

    async def recall_for_turn(self, said: str, **_: Any) -> RecallOutcome:
        try:
            await asyncio.sleep(self.seconds)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        memory = Memory(self.text, "world", None, f"m-{len(said)}")
        return RecallOutcome("ok", int(self.seconds * 1000), (memory,))

    def retain_turn(self, session_id: str, said: str, answer: str) -> None:
        self.retained.append((session_id, said, answer))


class TimedProvider(RoutingProvider):
    def __init__(self, routes: dict[str, list[list[Any]]]) -> None:
        super().__init__(routes)
        self.times: list[float] = []

    async def stream(self, **request: Any):
        self.times.append(time.monotonic())
        async for item in super().stream(**request):
            yield item


def memory_texts(request: dict[str, Any]) -> list[str]:
    return [
        b["text"]
        for m in request["messages"]
        for b in (m["content"] if isinstance(m["content"], list) else [])
        if isinstance(b, dict) and "Memories from earlier" in str(b.get("text", ""))
    ] + [
        str(inner.get("text"))
        for m in request["messages"]
        for b in (m["content"] if isinstance(m["content"], list) else [])
        if isinstance(b, dict)
        and b.get("type") == "tool_result"
        and isinstance(b.get("content"), list)
        for inner in b["content"]
        if isinstance(inner, dict) and "Memories from earlier" in str(inner.get("text", ""))
    ]


async def test_slow_memory_holds_a_typed_first_message_back_but_a_spoken_one_a_second_at_most(
    config, store, tmp_path
):
    provider = TimedProvider({"PARENT": [text_turn("Hei.")] * 2})
    agent = _agent(config, store, provider, enabled=False)
    agent.memory = SlowMemory(2.5)
    typed = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    began = time.monotonic()
    await turn(agent, typed.id, "PARENT hallo", tmp_path)
    # as it was: the first message waits for the whole search
    assert provider.times[0] - began >= 2.4
    assert memory_texts(provider.requests[0])

    talked = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    began = time.monotonic()
    events = await turn(agent, talked.id, "PARENT hallo", tmp_path, voice=True)
    waited = provider.times[1] - began
    assert waited < VOICE_RECALL_SECONDS + 0.3
    assert not memory_texts(provider.requests[1])
    assert not any(isinstance(e, MemoryRecalled) for e in events)
    await asyncio.sleep(0.05)
    assert agent.memory.cancelled == 1  # the search itself goes on in the memory manager


async def test_memory_that_comes_late_goes_into_the_turns_next_request(config, store, tmp_path):
    (tmp_path / "notes.txt").write_text("bread\n")

    async def slow_read() -> None:
        await asyncio.sleep(1.5)  # the tool round outlasts the recall

    provider = TimedProvider(
        {
            "PARENT": [
                [
                    slow_read,
                    *tool_turn(("r1", "read_file", {"path": str(tmp_path / "notes.txt")})),
                ],
                text_turn("Bread, and your Volvo."),
            ]
        }
    )
    agent = _agent(config, store, provider, enabled=False)
    agent.memory = SlowMemory(1.8)
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    began = time.monotonic()
    events = await turn(agent, session.id, "PARENT what do I have?", tmp_path, voice=True)
    assert provider.times[0] - began < VOICE_RECALL_SECONDS + 0.3
    assert not memory_texts(provider.requests[0])
    # with the tool results, so nothing already sent changes
    late = memory_texts(provider.requests[1])
    assert late and "Volvo" in late[0]
    recalled = [e for e in events if isinstance(e, MemoryRecalled)]
    assert len(recalled) == 1 and recalled[0].results == 1
    assert after_answer(events) == ["StepUsage", "TurnDone"]


async def test_memory_found_after_the_turn_ended_goes_into_the_next_turn(config, store, tmp_path):
    provider = TimedProvider({"PARENT": [[_pause(1.6), *text_turn("Hei.")], text_turn("Ja.")]})
    agent = _agent(config, store, provider, enabled=False)
    agent.memory = SlowMemory(1.4)
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    await turn(agent, session.id, "PARENT hallo", tmp_path, voice=True)
    assert not memory_texts(provider.requests[0])
    agent.memory.seconds = 5.0  # the next turn's own search is late too
    began = time.monotonic()
    events = await turn(agent, session.id, "PARENT og bilen?", tmp_path, voice=True)
    assert provider.times[1] - began < VOICE_RECALL_SECONDS + 0.3
    carried = memory_texts(provider.requests[1])
    assert carried and "Volvo" in carried[0]
    assert sum(isinstance(e, MemoryRecalled) for e in events) == 1


def _pause(seconds: float):
    async def wait() -> None:
        await asyncio.sleep(seconds)

    return wait


# 4. the voice model ----------------------------------------------------------------------------


def test_the_fast_model_is_found_by_whole_words():
    assert voice_rules.fast_in(["claude-opus-5-5", "claude-haiku-5-5"]) == "claude-haiku-5-5"
    assert voice_rules.fast_in(["gemini-2.5-pro"]) is None  # "gemini" is not "mini"
    assert voice_rules.fast_in(["gpt-5", "gpt-5-nano", "gpt-5-mini"]) == "gpt-5-mini"
    assert voice_rules.fast_in(["text-embedding-3-small", "gpt-4o-mini-tts"]) is None
    assert voice_rules.fast_in(["gemini-2.5-pro", "gemini-2.5-flash"]) == "gemini-2.5-flash"
    assert voice_rules.fast_in([]) is None


def _claude(home: Path, voice: dict[str, Any] | None = None) -> Any:
    lines = [
        'model = "claude/claude-opus-5-5"',
        'effort = "medium"',
        "[providers.claude]",
        'type = "anthropic"',
        "subscription = true",
        "[providers.lokal]",
        'type = "openai"',
        'base_url = "http://127.0.0.1:9/v1"',
        'models = ["big-1"]',
    ]
    if voice:
        lines.append("[voice]")
        lines += [f"{k} = {json.dumps(v)}" for k, v in voice.items()]
    return parse_config(home, "\n".join(lines) + "\n")


def test_with_no_voice_model_a_spoken_turn_runs_on_the_chats_providers_fast_model(home):
    session = SimpleNamespace(model="claude/claude-opus-5-5", effort=None)
    config = _claude(home)
    # as the owner's Gary was: nothing chosen, and before this the chat's Opus at medium
    assert voice_rules.model_and_effort(config, session) == ("claude/claude-haiku-5-5", "low")
    assert voice_rules.fast_models(config) == {"claude": "claude/claude-haiku-5-5"}
    # an effort he chose goes with it
    assert voice_rules.model_and_effort(_claude(home, {"effort": "high"}), session) == (
        "claude/claude-haiku-5-5",
        "high",
    )
    # "Same as the chat"
    assert voice_rules.model_and_effort(_claude(home, {"model": "chat"}), session) == (
        "claude/claude-opus-5-5",
        "medium",
    )
    # one he picked
    picked = _claude(home, {"model": "claude/claude-sonnet-5-5"})
    assert voice_rules.model_and_effort(picked, session) == ("claude/claude-sonnet-5-5", "medium")
    # a chat on a provider with no small model talks on its own model, at its own effort
    local = SimpleNamespace(model="lokal/big-1", effort="high")
    assert voice_rules.model_and_effort(config, local) == ("lokal/big-1", "high")


def test_chat_is_a_voice_model_and_anything_else_without_a_slash_is_not(home):
    assert _claude(home, {"model": "chat"}).voice.model == "chat"
    with pytest.raises(ConfigError, match='provider/model, "chat" or empty'):
        _claude(home, {"model": "haiku"})
    with pytest.raises(ConfigError, match="trace must be true or false"):
        _claude(home, {"trace": "yes"})
    assert _claude(home).voice.trace is True


# 5. the language -------------------------------------------------------------------------------


def test_language_codes_become_the_short_ones_text_to_speech_takes():
    assert [short_language(c) for c in ("nor", "nob", "nb-NO", "no", "eng", "en-US", "EN")] == [
        "no",
        "no",
        "no",
        "no",
        "en",
        "en",
        "en",
    ]
    assert short_language("") == "" and short_language("not a code") == ""


def test_the_heard_language_is_in_each_spoken_messages_notes_for_good():
    history = [
        {"role": "user", "content": [{"type": "text", "text": "Hallo?"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "Hei!"}]},
        {"role": "user", "content": [{"type": "text", "text": "Hello?"}]},
    ]
    out = spoken(history, marked={0: "no", 2: "en"})
    first, current = out[0]["content"], out[2]["content"]
    assert first[-1]["text"] == t("voice.language_note", name="Norwegian")
    assert current[-1]["text"] == t("voice.language_note", name="English")
    # a message heard in no known language says so, instead of naming a guess
    plain = spoken(history, marked={0: "", 2: ""})
    assert [b["text"] for b in plain[2]["content"][-2:]] == [
        t("voice.turn_note"),
        t("voice.language_unsure"),
    ]


async def test_a_spoken_turn_keeps_the_language_it_was_heard_in_and_the_set_one_wins(
    config, store, tmp_path
):
    provider = RoutingProvider({"PARENT": [text_turn("Hei!"), text_turn("Hallo!")]})
    agent = _agent(config, store, provider, enabled=False)
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    await turn(agent, session.id, "PARENT Hallo?", tmp_path, voice=True, language="no")
    assert store.messages(session.id)[0]["meta"] == {"voice": True, "language": "no"}
    assert "[The user spoke Norwegian. Answer in Norwegian.]" in json.dumps(provider.requests[0])
    agent.config = replace(agent.config, voice=VoiceConfig(language="de"))
    await turn(agent, session.id, "PARENT Hallo?", tmp_path, voice=True, language="no")
    second = provider.requests[1]["messages"]
    # the earlier message keeps its own note (the prompt cache), the new one has the set one
    assert second[0]["content"][-1]["text"] == t("voice.language_note", name="Norwegian")
    assert second[-1]["content"][-1]["text"] == t("voice.language_note", name="German")


async def test_words_too_few_to_tell_go_on_in_the_language_he_was_talking(config, store, tmp_path):
    provider = RoutingProvider(
        {
            "PARENT": [
                text_turn("Hei."),
                text_turn("Oslo."),
                text_turn("Ja."),
                text_turn("Hei igjen."),
            ]
        }
    )
    agent = _agent(config, store, provider, enabled=False)
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    # the first word of a chat, heard in no language: the model is told so, not a guess
    await turn(agent, session.id, "PARENT Hallo?", tmp_path, voice=True, language="")
    assert provider.requests[0]["messages"][-1]["content"][-1]["text"] == t("voice.language_unsure")
    await turn(
        agent, session.id, "PARENT hva er hovedstaden i Norge", tmp_path, voice=True, language="no"
    )
    # a short word after that goes on in Norwegian, and is kept as such
    await turn(agent, session.id, "PARENT Ja.", tmp_path, voice=True, language="")
    last = provider.requests[2]["messages"][-1]["content"][-1]["text"]
    assert last == t("voice.language_note", name="Norwegian")
    spoke = [m["meta"].get("language") for m in store.messages(session.id) if m["role"] == "user"]
    assert spoke == [None, "no", "no"]
    # and so does the first word of his next chat: the language he last spoke to Gary in
    other = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    await turn(agent, other.id, "PARENT Hallo?", tmp_path, voice=True, language="")
    note = provider.requests[-1]["messages"][-1]["content"][-1]["text"]
    assert note == t("voice.language_note", name="Norwegian")
    assert store.last_spoken_language(session.id) == "no" and store.last_spoken_language() == "no"
    assert store.last_spoken_language("no-such-chat") == ""


class _Provider:
    label = "ElevenLabs"


def test_with_no_voice_chosen_the_voice_is_one_checked_in_the_language_spoken():
    voices = [
        Voice("clone", "Mine", category="cloned", verified=(("no", "eleven_flash_v2_5"),)),
        Voice("rachel", "Rachel", category="premade", verified=(("en", "eleven_flash_v2_5"),)),
        Voice("ingrid", "Ingrid", category="professional", verified=(("no", "eleven_v3"),)),
        Voice("nils", "Nils", category="premade", verified=(("no", "eleven_flash_v2_5"),)),
        Voice("label", "Labelled", category="generated", labels={"language": "sv"}),
    ]
    p = _Provider()
    # Norwegian with the model in use: the stock voice checked in it with that model
    assert default_voice(voices, p, "no", "eleven_flash_v2_5") == "nils"
    # with another model: one checked in Norwegian at all (stock first)
    assert default_voice(voices, p, "no", "eleven_multilingual_v2") == "nils"
    assert default_voice(voices[:3], p, "no", "eleven_multilingual_v2") == "ingrid"
    # by its language label, then the first stock voice; a clone never by itself
    assert default_voice(voices, p, "sv", "") == "label"
    assert default_voice(voices, p, "fi", "") == "rachel"
    assert default_voice(voices[:1], p, "no", "") == "clone"  # the only voice there is
    assert default_voice(voices, p) == "rachel"


# the trace -------------------------------------------------------------------------------------


def test_the_trace_keeps_timings_and_levels_and_never_words(tmp_path):
    traces = Traces(tmp_path)
    answer = traces.add(
        {
            "id": "abc123def",
            "client": "web",
            "events": [
                {"t": 0, "kind": "phase", "from": "off", "to": "opening", "reason": "open"},
                {"t": 812.5, "kind": "speech_start", "db": -31.2, "floor": -52.0},
                {"t": 900, "kind": "heard", "text": "my secret words", "ms": 640, "chars": 15},
                {"t": 1000, "kind": "speak", "saying": "Hei!", "ms": 210, "status": 200},
                {"kind": "no time"},
                "not an object",
                {"t": 5, "kind": "Bad Kind"},
                {"t": 6, "kind": "nested", "x": {"a": 1}, "y": [1]},
            ],
        }
    )
    assert answer == {"kept": 5, "dropped": 3}
    lines = [json.loads(line) for line in (tmp_path / "cache/voice-traces/abc123def.jsonl").open()]
    assert lines[0]["kind"] == "trace" and lines[0]["client"] == "web"
    assert lines[1]["to"] == "opening" and lines[2]["db"] == -31.2
    assert "text" not in lines[3] and lines[3]["chars"] == 15
    assert "saying" not in lines[4] and lines[4]["ms"] == 210
    assert lines[5] == {"t": 6, "kind": "nested", "at": lines[5]["at"]}
    raw = (tmp_path / "cache/voice-traces/abc123def.jsonl").read_text()
    assert "secret" not in raw and "Hei!" not in raw
    for bad in ({"id": "x", "client": "web", "events": []}, {"id": "abcdefg", "events": []}, []):
        with pytest.raises(TraceError):
            traces.add(bad)


def test_the_trace_is_small_and_only_the_newest_sessions_are_kept(tmp_path):
    traces = Traces(tmp_path)
    big = [{"t": i, "kind": "level", "note": "x" * 190} for i in range(200)]
    kept = 0
    for _ in range(40):
        kept += traces.add({"id": "onesession", "client": "ios", "events": big})["kept"]
    path = tmp_path / "cache/voice-traces/onesession.jsonl"
    assert path.stat().st_size <= MAX_FILE_BYTES and kept < 40 * 200
    for n in range(MAX_SESSIONS + 5):
        traces.add({"id": f"session{n:03d}", "client": "web", "events": big[:1]})
        time.sleep(0.002)
    files = sorted(p.stem for p in (tmp_path / "cache/voice-traces").glob("*.jsonl"))
    assert len(files) == MAX_SESSIONS and "session000" not in files and "onesession" not in files
    assert traces.list()[0]["id"] == f"session{MAX_SESSIONS + 4:03d}"


def test_a_provider_without_a_fast_model_keeps_the_chats(home):
    config = _claude(home)
    config = replace(
        config, providers={"lokal": ProviderConfig(name="lokal", type="openai", models=["x-1"])}
    )
    assert voice_rules.fast_models(config) == {}
