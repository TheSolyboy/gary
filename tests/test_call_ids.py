"""Tool call ids on their way to another provider (gary/providers/callids.py)."""

import copy
import re

from gary.providers.callids import with_call_ids
from gary.providers.codex import to_input


def call(*ids):
    return {
        "role": "assistant",
        "content": [{"type": "text", "text": "Looking."}]
        + [
            {"type": "tool_use", "id": i, "name": "terminal", "input": {"n": n}}
            for n, i in enumerate(ids)
        ],
    }


def results(*ids):
    return {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": i, "content": f"r{n}"} for n, i in enumerate(ids)
        ],
    }


def pairs(messages):
    """(the calls' ids, the results' ids), message by message."""
    calls, answers = [], []
    for m in messages:
        for b in m["content"]:
            if b["type"] == "tool_use":
                calls.append(b["id"])
            if b["type"] == "tool_result":
                answers.append(b["tool_use_id"])
    return calls, answers


def test_ids_that_may_be_sent_are_left_alone():
    history = [
        {"role": "user", "content": "hi"},
        call("toolu_01AbC", "call-3e73beac-3b99-4e9b-bbfa-aaaaaaaaaaaa"),
        results("toolu_01AbC", "call-3e73beac-3b99-4e9b-bbfa-aaaaaaaaaaaa"),
    ]
    out = with_call_ids(history)
    assert out == history and all(a is b for a, b in zip(out, history, strict=True))


def test_kimis_ids_get_through_and_a_repeated_one_is_told_apart():
    history = [
        call("terminal:0", "terminal:1"),
        results("terminal:0", "terminal:1"),
        call("terminal:0"),  # it counts from 0 again
        results("terminal:0"),
        call("terminal_0", "terminal:0", "terminal:0"),
        results("terminal_0", "terminal:0", "terminal:0"),
    ]
    before = copy.deepcopy(history)
    out = with_call_ids(history)
    calls, answers = pairs(out)
    assert calls == answers and len(set(calls)) == len(calls)
    assert all(re.fullmatch(r"[a-zA-Z0-9_-]+", i) for i in calls)
    assert history == before  # what is stored stays as it was written
    # what was sent before stays the same when the chat goes on
    assert with_call_ids([*history, call("terminal:0")])[: len(history)] == out


def test_a_call_that_never_got_its_result_does_not_take_a_later_ones():
    out = with_call_ids([call("terminal:3"), call("terminal:3"), results("terminal:3")])
    calls, answers = pairs(out)
    assert answers == [calls[1]] and calls[0] != calls[1]


def test_a_long_id_is_cut_and_two_stay_two():
    long = "call_" + "x" * 60
    calls, answers = pairs(
        with_call_ids([call(long + "a", long + "b"), results(long + "a", long + "b")], 40)
    )
    assert calls == answers and calls[0] != calls[1] and all(len(i) <= 40 for i in calls)


def test_the_codex_input_pairs_repeated_ids():
    items = to_input(
        [call("terminal:0"), results("terminal:0"), call("terminal:0"), results("terminal:0")]
    )
    ids = [i["call_id"] for i in items if "call_id" in i]
    assert ids[0] == ids[1] and ids[2] == ids[3] and ids[0] != ids[2]
