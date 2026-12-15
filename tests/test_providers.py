"""Provider adapters against canned HTTP responses. No network is used."""

from __future__ import annotations

import json
from typing import Any

import httpx2
import pytest

from gary.config import EFFORTS, ProviderConfig
from gary.providers.anthropic import FALLBACK_BETA, AnthropicProvider
from gary.providers.base import Completed, ProviderError, TextDelta, ToolUseStarted, Usage
from gary.providers.openai_compat import OpenAICompatProvider, to_openai_messages

TOOLS = [
    {
        "name": "terminal",
        "description": "Run a command",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    }
]

HISTORY = [
    {"role": "user", "content": [{"type": "text", "text": "hva ligger her?"}]},
    {
        "role": "assistant",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "sig-1"},
            {"type": "text", "text": "Jeg sjekker."},
            {"type": "tool_use", "id": "t1", "name": "terminal", "input": {"command": "ls"}},
        ],
    },
    {
        "role": "user",
        "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "README.md"}],
    },
]


def sse(events: list[tuple[str | None, Any]]) -> bytes:
    out = []
    for name, data in events:
        if name:
            out.append(f"event: {name}")
        out.append(f"data: {data if isinstance(data, str) else json.dumps(data)}")
        out.append("")
    return ("\n".join(out) + "\n").encode()


async def drain(provider, **overrides):
    request = {
        "model": "m-1",
        "system": "Du er Gary.",
        "messages": HISTORY,
        "tools": TOOLS,
        "max_tokens": 1000,
    } | overrides
    return [event async for event in provider.stream(**request)]


# Anthropic ---------------------------------------------------------------------------------


def anthropic_stream(stop_reason: str = "tool_use") -> bytes:
    def event(kind: str, **fields: Any) -> tuple[str, dict[str, Any]]:
        return kind, {"type": kind, **fields}

    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 12,
            "output_tokens": 1,
            "cache_read_input_tokens": 900,
            "cache_creation_input_tokens": 40,
        },
    }
    return sse(
        [
            event("message_start", message=message),
            event(
                "content_block_start",
                index=0,
                content_block={"type": "thinking", "thinking": "", "signature": ""},
            ),
            event(
                "content_block_delta",
                index=0,
                delta={"type": "signature_delta", "signature": "sig-2"},
            ),
            event("content_block_stop", index=0),
            event("content_block_start", index=1, content_block={"type": "text", "text": ""}),
            event("content_block_delta", index=1, delta={"type": "text_delta", "text": "Ser "}),
            event("content_block_delta", index=1, delta={"type": "text_delta", "text": "etter."}),
            event("content_block_stop", index=1),
            event(
                "content_block_start",
                index=2,
                content_block={
                    "type": "tool_use",
                    "id": "toolu_1",
                    "name": "terminal",
                    "input": {},
                },
            ),
            event(
                "content_block_delta",
                index=2,
                delta={"type": "input_json_delta", "partial_json": '{"command": '},
            ),
            event(
                "content_block_delta",
                index=2,
                delta={"type": "input_json_delta", "partial_json": '"cat README.md"}'},
            ),
            event("content_block_stop", index=2),
            event(
                "message_delta",
                delta={"stop_reason": stop_reason, "stop_sequence": None},
                usage={"output_tokens": 33},
            ),
            event("message_stop"),
        ]
    )


def anthropic_provider(handler, **options: Any) -> AnthropicProvider:
    config = ProviderConfig(name="anthropic", type="anthropic", api_key="sk-test", options=options)
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return AnthropicProvider(config, http_client=client)


async def test_anthropic_streams_text_tool_calls_and_usage():
    seen: dict[str, Any] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200, content=anthropic_stream(), headers={"content-type": "text/event-stream"}
        )

    provider = anthropic_provider(handler)
    events = await drain(provider, model="claude-opus-5-5", effort="medium")
    await provider.aclose()

    assert events[:-1] == [
        TextDelta("Ser "),
        TextDelta("etter."),
        ToolUseStarted("toolu_1", "terminal"),
    ]
    done = events[-1]
    assert isinstance(done, Completed) and done.stop_reason == "tool_use"
    assert done.usage == Usage(12, 33, 900, 40)
    assert done.content == [
        {"type": "thinking", "thinking": "", "signature": "sig-2"},
        {"type": "text", "text": "Ser etter."},
        {
            "type": "tool_use",
            "id": "toolu_1",
            "name": "terminal",
            "input": {"command": "cat README.md"},
        },
    ]

    body = seen["body"]
    assert seen["url"].endswith("/v1/messages?beta=true") or seen["url"].endswith("/v1/messages")
    assert seen["headers"]["authorization"] == "Bearer sk-test"  # how SDK 2.x sends a key
    assert body["stream"] is True and body["max_tokens"] == 1000
    assert body["system"] == "Du er Gary."
    assert body["cache_control"] == {"type": "ephemeral"}
    assert body["output_config"] == {"effort": "medium"}
    assert body["tools"][0]["eager_input_streaming"] is True
    assert body["messages"] == HISTORY  # thinking blocks go back untouched
    assert body["fallbacks"] == "default"
    assert FALLBACK_BETA in seen["headers"]["anthropic-beta"]
    assert "thinking" not in body and "temperature" not in body


async def test_anthropic_fallbacks_only_where_the_model_supports_them():
    bodies: list[dict[str, Any]] = []
    headers: list[dict[str, str]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        headers.append(dict(request.headers))
        return httpx2.Response(
            200, content=anthropic_stream("end_turn"), headers={"content-type": "text/event-stream"}
        )

    await drain(anthropic_provider(handler), model="claude-haiku-5-5")
    await drain(anthropic_provider(handler, fallbacks=False), model="claude-opus-5-5")

    for body, header in zip(bodies, headers, strict=True):
        assert "fallbacks" not in body
        assert FALLBACK_BETA not in header.get("anthropic-beta", "")
    assert "output_config" not in bodies[0]


@pytest.mark.parametrize(
    ("status", "expected"),
    [(401, "did not accept the key"), (429, "rate limiting requests"), (400, "error 400")],
)
async def test_anthropic_errors_become_readable_messages(status: int, expected: str):
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            status,
            json={"type": "error", "error": {"type": "x", "message": "bad thing"}},
            headers={"retry-after": "7", "x-should-retry": "false"},
        )

    with pytest.raises(ProviderError) as caught:
        await drain(anthropic_provider(handler), model="claude-opus-5-5")
    assert expected in str(caught.value) and caught.value.status == status
    if status == 429:
        assert "7 s" in str(caught.value)


# OpenAI-compatible -------------------------------------------------------------------------


def chunk(delta: dict[str, Any] | None = None, finish: str | None = None, **extra: Any) -> tuple:
    choices = (
        []
        if delta is None and finish is None
        else [{"index": 0, "delta": delta or {}, "finish_reason": finish}]
    )
    return None, {"id": "c1", "model": "served-model", "choices": choices, **extra}


def openai_provider(handler, **options: Any) -> OpenAICompatProvider:
    config = ProviderConfig(
        name="lokal",
        type="openai",
        base_url="http://localhost:11434/v1/",
        api_key="k",
        options=options,
    )
    return OpenAICompatProvider(config, transport=httpx2.MockTransport(handler))


async def test_openai_streams_text_tool_calls_and_usage():
    seen: dict[str, Any] = {}
    stream = sse(
        [
            chunk({"role": "assistant", "content": "Ser "}),
            chunk({"content": "etter."}),
            chunk(
                {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "terminal", "arguments": ""},
                        }
                    ]
                }
            ),
            chunk({"tool_calls": [{"index": 0, "function": {"arguments": '{"command": '}}]}),
            chunk({"tool_calls": [{"index": 0, "function": {"arguments": '"ls"}'}}]}),
            chunk(
                {
                    "tool_calls": [
                        {
                            "index": 1,
                            "id": "call_2",
                            "type": "function",
                            "function": {"name": "terminal", "arguments": "{oops"},
                        }
                    ]
                }
            ),
            chunk({}, finish="tool_calls"),
            chunk(
                usage={
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "prompt_tokens_details": {"cached_tokens": 60},
                }
            ),
            (None, "[DONE]"),
        ]
    )

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx2.Response(200, content=stream, headers={"content-type": "text/event-stream"})

    provider = openai_provider(handler, max_tokens_field="max_completion_tokens")
    events = await drain(provider)
    await provider.aclose()

    assert events[:-1] == [
        TextDelta("Ser "),
        TextDelta("etter."),
        ToolUseStarted("call_1", "terminal"),
        ToolUseStarted("call_2", "terminal"),
    ]
    done = events[-1]
    assert isinstance(done, Completed)
    assert done.stop_reason == "tool_use" and done.model == "served-model"
    assert done.usage == Usage(input_tokens=40, output_tokens=20, cache_read_tokens=60)
    assert done.content == [
        {"type": "text", "text": "Ser etter."},
        {"type": "tool_use", "id": "call_1", "name": "terminal", "input": {"command": "ls"}},
        {
            "type": "tool_use",
            "id": "call_2",
            "name": "terminal",
            "input": {"INVALID_JSON": "{oops"},
        },
    ]

    body = seen["body"]
    assert seen["url"] == "http://localhost:11434/v1/chat/completions"
    assert seen["auth"] == "Bearer k"
    assert body["stream"] is True and body["stream_options"] == {"include_usage": True}
    assert body["max_completion_tokens"] == 1000 and "max_tokens" not in body
    assert body["tools"][0] == {
        "type": "function",
        "function": {
            "name": "terminal",
            "description": "Run a command",
            "parameters": TOOLS[0]["input_schema"],
        },
    }
    assert body["messages"] == to_openai_messages("Du er Gary.", HISTORY)


def test_openai_message_conversion():
    assert to_openai_messages("Du er Gary.", HISTORY) == [
        {"role": "system", "content": "Du er Gary."},
        {"role": "user", "content": "hva ligger her?"},
        {
            "role": "assistant",
            "content": "Jeg sjekker.",
            "tool_calls": [
                {
                    "id": "t1",
                    "type": "function",
                    "function": {"name": "terminal", "arguments": '{"command": "ls"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "t1", "content": "README.md"},
    ]
    # an assistant turn that only held blocks other providers cannot read disappears
    only_thinking = [{"role": "assistant", "content": [{"type": "thinking", "thinking": ""}]}]
    assert to_openai_messages("", only_thinking) == []


async def test_openai_plain_answer_and_servers_that_say_stop_on_tool_calls():
    def plain(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=sse([chunk({"content": "Hei"}), chunk({}, "stop")]))

    def sloppy(request: httpx2.Request) -> httpx2.Response:
        call = {"index": 0, "id": "c", "function": {"name": "terminal", "arguments": "{}"}}
        return httpx2.Response(200, content=sse([chunk({"tool_calls": [call]}, "stop")]))

    done = (await drain(openai_provider(plain)))[-1]
    assert done.stop_reason == "end_turn" and done.content == [{"type": "text", "text": "Hei"}]
    body_done = (await drain(openai_provider(sloppy)))[-1]
    assert body_done.stop_reason == "tool_use"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, "did not accept the key"),
        (429, "rate limiting requests"),
        (500, "modellen finnes ikke"),
    ],
)
async def test_openai_errors_become_readable_messages(status: int, expected: str):
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, json={"error": {"message": "modellen finnes ikke"}})

    with pytest.raises(ProviderError) as caught:
        await drain(openai_provider(handler))
    assert expected in str(caught.value) and caught.value.status == status


async def test_openai_connection_failure():
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused")

    with pytest.raises(ProviderError, match="Could not reach lokal"):
        await drain(openai_provider(handler))


async def test_anthropic_reports_rejected_thinking_blocks_as_their_own_error():
    from gary.providers.base import ThinkingRejected

    message = (
        "messages.5.content.0: Invalid `signature` in `thinking` block. "
        "The block is bound to a different conversation."
    )

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            400,
            json={"type": "error", "error": {"type": "invalid_request_error", "message": message}},
        )

    with pytest.raises(ThinkingRejected):
        await drain(anthropic_provider(handler), model="claude-opus-5-5")


# OpenAI-compatible: reasoning effort and reasoning_content ---------------------------------


def recording(seen: list[dict[str, Any]], replies: list[bytes] | None = None):
    """A handler that keeps every request body; it answers with the replies in turn, or a plain
    "Hei" when there are none left."""
    queue = list(replies or [])

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        content = queue.pop(0) if queue else sse([chunk({"content": "Hei"}, "stop")])
        return httpx2.Response(200, content=content, headers={"content-type": "text/event-stream"})

    return handler


@pytest.mark.parametrize("effort", EFFORTS)
async def test_openai_sends_the_chosen_effort_when_the_provider_accepts_it(effort: str):
    seen: list[dict[str, Any]] = []
    await drain(openai_provider(recording(seen), reasoning_effort=True), effort=effort)
    # Every effort Gary has maps onto one the endpoints accept: they stop at low, medium, high.
    assert (
        seen[0]["reasoning_effort"]
        == {
            "low": "low",
            "medium": "medium",
            "high": "high",
            "xhigh": "high",
            "max": "high",
        }[effort]
    )


async def test_openai_sends_no_effort_unless_the_provider_is_set_up_for_it():
    seen: list[dict[str, Any]] = []
    await drain(openai_provider(recording(seen)), effort="high")  # nothing said
    await drain(openai_provider(recording(seen), reasoning_effort=False), effort="high")
    await drain(openai_provider(recording(seen), reasoning_effort=True), effort=None)  # none chosen
    assert len(seen) == 3
    assert all("reasoning_effort" not in body for body in seen)


async def test_openai_extra_body_wins_over_the_chosen_effort():
    seen: list[dict[str, Any]] = []
    own = openai_provider(
        recording(seen), reasoning_effort=True, extra_body={"reasoning_effort": "minimal"}
    )
    await drain(own, effort="high")
    assert seen[0]["reasoning_effort"] == "minimal"

    # The OpenRouter spelling is the user's own choice as well: nothing is added beside it.
    nested = {"reasoning": {"effort": "low"}}
    await drain(
        openai_provider(recording(seen), reasoning_effort=True, extra_body=nested), effort="high"
    )
    assert seen[1]["reasoning"] == {"effort": "low"} and "reasoning_effort" not in seen[1]


def reasoning_turn() -> bytes:
    call = {
        "index": 0,
        "id": "c1",
        "function": {"name": "terminal", "arguments": '{"command": "ls"}'},
    }
    return sse(
        [
            chunk({"reasoning_content": "Jeg bør "}),
            chunk({"reasoning_content": "se i mappen."}),
            chunk({"content": "Ser etter."}),
            chunk({"tool_calls": [call]}, "tool_calls"),
        ]
    )


async def next_request(provider, seen, first: list[dict[str, Any]], **overrides):
    """Run one step, put its answer and a tool result into the history, run the next step."""
    events = await drain(provider, messages=first, **overrides)
    done = events[-1]
    assert isinstance(done, Completed)
    history = [
        *first,
        {"role": "assistant", "content": done.content},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "a"}]},
    ]
    await drain(provider, messages=history, **overrides)
    return done, seen[-1]


START = [{"role": "user", "content": [{"type": "text", "text": "hva ligger her?"}]}]


async def test_openai_hands_the_reasoning_back_with_its_tool_call_when_switched_on():
    seen: list[dict[str, Any]] = []
    provider = openai_provider(recording(seen, [reasoning_turn()]), reasoning_content=True)
    done, second = await next_request(provider, seen, START)

    assert done.content[0] == {
        "type": "reasoning",
        "reasoning": "Jeg bør se i mappen.",
        "provider": "lokal",
        "model": "m-1",
    }
    assistant = second["messages"][-2]
    assert assistant["role"] == "assistant"
    assert assistant["reasoning_content"] == "Jeg bør se i mappen."
    assert assistant["tool_calls"][0]["id"] == "c1"
    assert second["messages"][-1]["role"] == "tool"  # the reasoning rides before the result


async def test_openai_keeps_reasoning_out_when_not_switched_on():
    seen: list[dict[str, Any]] = []
    provider = openai_provider(recording(seen, [reasoning_turn()]))
    done, second = await next_request(provider, seen, START)

    assert not any(b["type"] == "reasoning" for b in done.content)  # not even stored
    assert "reasoning_content" not in json.dumps(second)


async def test_openai_reads_the_reasoning_field_under_either_name():
    turn = sse([chunk({"reasoning": "Tenker."}), chunk({"content": "Ja."}, "stop")])
    done = (await drain(openai_provider(recording([], [turn]), reasoning_content=True)))[-1]
    assert done.content[0]["reasoning"] == "Tenker."
    assert done.content[1] == {"type": "text", "text": "Ja."}


def test_reasoning_goes_only_to_the_provider_and_model_that_wrote_it():
    mine = {"type": "reasoning", "reasoning": "A", "provider": "lokal", "model": "m-1"}
    other_provider = {**mine, "provider": "annen"}
    other_model = {**mine, "model": "m-2"}
    history = [
        {"role": "assistant", "content": [mine, {"type": "text", "text": "x"}]},
        {"role": "assistant", "content": [other_provider, {"type": "text", "text": "y"}]},
        {"role": "assistant", "content": [other_model, {"type": "text", "text": "z"}]},
        # signed Anthropic thinking is not reasoning_content either
        {
            "role": "assistant",
            "content": [
                {"type": "thinking", "thinking": "T", "signature": "s"},
                {"type": "text", "text": "w"},
            ],
        },
    ]
    sent = to_openai_messages("", history, reasoning_for=("lokal", "m-1"))
    assert [m.get("reasoning_content") for m in sent] == ["A", None, None, None]
    # With it off, or for a provider that never asked, none of it is sent
    for plain in (
        to_openai_messages("", history),
        to_openai_messages("", history, reasoning_for=None),
    ):
        assert not any("reasoning_content" in m for m in plain)


async def test_the_other_providers_never_see_the_reasoning_block():
    block = {"type": "reasoning", "reasoning": "A", "provider": "lokal", "model": "m-1"}
    history = [
        *START,
        {"role": "assistant", "content": [block, {"type": "text", "text": "Hei"}]},
        {"role": "user", "content": [{"type": "text", "text": "mer"}]},
    ]
    seen: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(
            200, content=anthropic_stream(), headers={"content-type": "text/event-stream"}
        )

    await drain(anthropic_provider(handler), model="claude-opus-5-5", messages=history)
    assert seen[0]["messages"][1]["content"] == [{"type": "text", "text": "Hei"}]

    from gary.providers.codex import to_input

    assert "reasoning" not in json.dumps(to_input(history))


async def test_reasoning_survives_the_store_and_a_second_provider_with_it_off(store):
    seen: list[dict[str, Any]] = []
    provider = openai_provider(recording(seen, [reasoning_turn()]), reasoning_content=True)
    done = (await drain(provider, messages=START))[-1]
    session = store.create_session(model="lokal/m-1")
    store.add_message(session.id, "user", START[0]["content"])
    store.add_message(session.id, "assistant", done.content)
    store.add_message(
        session.id,
        "user",
        [{"type": "tool_result", "tool_use_id": "c1", "content": "a"}],
    )
    loaded = store.context(session.id)  # stored as JSON and loaded again

    await drain(provider, messages=loaded)
    assert seen[-1]["messages"][-2]["reasoning_content"] == "Jeg bør se i mappen."
    # the same chat on the same server with the setting off, or on another provider name
    off = openai_provider(recording(seen))
    await drain(off, messages=loaded)
    assert "reasoning_content" not in json.dumps(seen[-1])
    elsewhere = ProviderConfig(
        name="annen", type="openai", base_url="http://x/v1", options={"reasoning_content": True}
    )
    other = OpenAICompatProvider(elsewhere, transport=httpx2.MockTransport(recording(seen)))
    await drain(other, messages=loaded)
    assert "reasoning_content" not in json.dumps(seen[-1])
