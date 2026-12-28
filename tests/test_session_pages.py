"""A long chat in parts (API 45): the newest messages first, older ones when they are asked for."""

from __future__ import annotations

import random

import pytest

from gary.store import Store, begins_turn
from tests import test_serve as base

provider = base.provider
daemon = base.daemon
api = base.api


def text(words: str) -> dict:
    return {"type": "text", "text": words}


def call(name: str, **input: object) -> dict:
    return {"type": "tool_use", "id": name, "name": "terminal", "input": input}


def result(name: str, words: str) -> dict:
    return {"type": "tool_result", "tool_use_id": name, "content": [text(words)]}


def talk(store: Store, rounds: int, calls: int = 2) -> str:
    chat = store.create_session(model="fake/fake-1", cwd="", profile="main").id
    for n in range(rounds):
        store.add_message(chat, "user", [text(f"question {n}")])
        for k in range(calls):
            store.add_message(chat, "assistant", [call(f"c{n}-{k}", command="ls")])
            store.add_message(chat, "user", [result(f"c{n}-{k}", f"output {n}-{k}")])
        store.add_message(chat, "assistant", [text(f"answer {n}")])
    return chat


@pytest.fixture
def store(daemon, home):
    store = Store(home / "gary.db")
    yield store
    store.close()


def test_the_parts_make_the_whole_and_each_begins_with_a_turn(store):
    rng = random.Random(4)
    for _ in range(30):
        chat = talk(store, rng.randint(1, 12), rng.choice([0, 1, 3, 40]))
        whole = store.messages(chat)
        before, parts = None, []
        while before != 0:
            last = rng.randint(1, 30)
            end = len(whole) if before is None else before
            part, first = store.newest_messages(chat, last, before)
            assert begins_turn(part[0]) and len(part) >= min(last, end)
            # no more than it takes: the next turn would have been too late a start
            later = [i for i in range(first + 1, end) if begins_turn(whole[i])]
            assert all(end - i < last for i in later)
            parts[:0], before = part, first
        assert parts == whole


def test_a_reviews_fix_message_and_results_begin_nothing():
    fix = {"role": "user", "content": [text("fix it")], "meta": {"auto": "review"}}
    file = {"role": "user", "content": [{"type": "attachment", "id": "a"}]}
    assert not begins_turn(fix)
    assert not begins_turn({"role": "user", "content": [result("c", "x"), text("a note")]})
    assert not begins_turn({"role": "assistant", "content": [text("hello")]})
    assert begins_turn(file) and begins_turn({"role": "user", "content": "hello"})


def test_the_end_of_a_chat_and_what_is_before_it(api, store):
    chat = talk(store, 40)  # 6 messages a round
    whole = api.get(f"/v1/sessions/{chat}?messages=1").json()
    assert len(whole["messages"]) == 240 and "messages_from" not in whole

    newest = api.get(f"/v1/sessions/{chat}?messages=1&last=50").json()
    assert newest["messages_from"] == 186 and newest["messages"] == whole["messages"][186:]
    assert {k for k in newest if k != "messages_from"} == set(whole)
    assert newest["message_count"] == 240

    older = api.get(f"/v1/sessions/{chat}/messages?before=186&last=60").json()
    assert older["messages_from"] == 126 and older["messages"] == whole["messages"][126:186]
    start = api.get(f"/v1/sessions/{chat}/messages?before=126&last=500").json()
    assert start["messages_from"] == 0 and start["messages"] == whole["messages"][:126]
    assert api.get(f"/v1/sessions/{chat}/messages?before=0").json()["messages"] == []

    short = api.get(f"/v1/sessions/{talk(store, 1)}?messages=1&last=50").json()
    assert short["messages_from"] == 0 and len(short["messages"]) == 6
    empty = api.get(f"/v1/sessions/{base.new_session(api)}?messages=1&last=50").json()
    assert empty["messages_from"] == 0 and empty["messages"] == []


def test_only_the_subagents_of_the_calls_that_were_sent(api, store):
    chat = talk(store, 20)
    for name in ("c0-0", "c19-1"):
        child = store.create_session(model="fake/fake-1", cwd="", profile="main")
        store.conn.execute(
            "UPDATE sessions SET parent_id = ?, parent_call = ? WHERE id = ?",
            (chat, name, child.id),
        )
    store.conn.commit()

    def calls(path: str) -> list[str]:
        return [c["parent_call"] for c in api.get(f"/v1/sessions/{chat}{path}").json()["children"]]

    assert calls("?messages=1") == ["c0-0", "c19-1"] == calls("")
    assert calls("?messages=1&last=10") == ["c19-1"]
    assert calls("/messages?before=60&last=60") == ["c0-0"]


def test_brief_cuts_what_is_drawn_as_one_line_and_nothing_that_was_said(api, store):
    chat = store.create_session(model="fake/fake-1", cwd="", profile="main").id
    long = "a line of it\n" * 900
    store.add_message(chat, "user", [text(long)])
    store.add_message(chat, "assistant", [text(long), call("c", command="x " * 900, timeout=5)])
    store.add_message(chat, "user", [result("c", "\n\n" + long)])
    whole = api.get(f"/v1/sessions/{chat}?messages=1&last=9").json()["messages"]
    brief = api.get(f"/v1/sessions/{chat}?messages=1&last=9&brief=1").json()["messages"]
    assert whole[0] == brief[0] and whole[1]["content"][0] == brief[1]["content"][0]
    was, now = whole[1]["content"][1], brief[1]["content"][1]
    assert now["cut"] is True and "cut" not in was and now["summary"] == was["summary"]
    assert len(now["input"]["command"]) == 1000 and now["input"]["timeout"] == 5
    out = brief[2]["content"][0]
    assert out["cut"] and out["content"][0]["text"] == long[:1000]


@pytest.mark.parametrize(
    "path",
    ["?messages=1&last=0", "?messages=1&last=x", "/messages", "/messages?before=-1"],
)
def test_what_is_no_number_is_refused(api, store, path):
    answer = api.get(f"/v1/sessions/{talk(store, 1)}{path}")
    assert answer.status_code == 400 and "whole number" in answer.json()["error"]
