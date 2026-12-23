"""Forking a chat (docs/design/fork.md): the copy, its independence from the original, the
compaction state it carries, its files, the API and the rollback to an older Gary."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import httpx2
import pytest

from gary import forks
from gary.config import CompressionConfig
from gary.store import Store, summary_message
from gary.tools.todo import TODO
from tests import test_serve as serve
from tests.conftest import FAKE_MODEL, make_agent, text_turn
from tests.test_compaction_in_turn import (
    LongTurn,
    agent_requests,
    compactions,
    one_long_turn,
    reader,
)

provider = serve.provider
daemon = serve.daemon
api = serve.api


def text(value: str) -> list[dict[str, Any]]:
    return [{"type": "text", "text": value}]


def chat(store: Store, turns: int = 3) -> str:
    """A chat of ``turns`` questions and answers, plus a tool round in the second."""
    session = store.create_session(model=FAKE_MODEL, cwd="/work")
    store.set_title(session.id, "Backup plans")
    store.set_effort(session.id, "high")
    store.set_system_prompt(session.id, "You are Gary.")
    for n in range(turns):
        store.add_message(session.id, "user", text(f"question {n}"), speaker="owner", said=f"q{n}")
        if n == 1:
            call = {"type": "tool_use", "id": "t1", "name": "terminal", "input": {"command": "ls"}}
            store.add_message(session.id, "assistant", [call])
            result = {"type": "tool_result", "tool_use_id": "t1", "content": "a b"}
            store.add_message(session.id, "user", [result])
        store.add_message(session.id, "assistant", text(f"answer {n}"))
    return session.id


def answer_index(store: Store, session_id: str, n: int) -> int:
    return next(
        i
        for i, m in enumerate(store.messages(session_id))
        if m["role"] == "assistant" and m["content"] == text(f"answer {n}")
    )


# the copy ----------------------------------------------------------------------------------------


def test_a_fork_is_a_copy_up_to_the_answer_and_the_original_is_untouched(store):
    source = chat(store)
    before = store.messages(source)
    original = store.get_session(source)
    at = answer_index(store, source, 1)
    fork = forks.fork(store, None, original, at)
    assert fork.id != source
    assert store.messages(fork.id) == before[: at + 1]
    assert fork.title == "Backup plans (fork)"
    assert (fork.model, fork.effort, fork.cwd, fork.profile, fork.system_prompt) == (
        original.model,
        "high",
        "/work",
        original.profile,
        "You are Gary.",
    )
    assert store.messages(source) == before and store.get_session(source) == original
    assert store.forked_from(fork.id) == {"id": source, "message": store.message_ids(source)[at]}
    assert store.forked_from(source) is None
    # the spoken words and who said them come along
    row = store.conn.execute(
        "SELECT speaker, said FROM messages WHERE session_id = ? ORDER BY id LIMIT 1", (fork.id,)
    ).fetchone()
    assert tuple(row) == ("owner", "q0")
    # it is in the lists and in search, like any chat
    assert fork.id in [s.id for s in store.list_sessions(50)]
    assert fork.id in [h.session.id for h in store.search("question 1")]


def test_without_a_message_the_fork_goes_to_the_last_answer(store):
    source = chat(store)
    store.add_message(source, "user", text("one more"))
    call = {"type": "tool_use", "id": "t9", "name": "terminal", "input": {"command": "x"}}
    store.add_message(source, "assistant", [call])  # a turn that broke off
    fork = forks.fork(store, None, store.get_session(source))
    assert store.messages(fork.id)[-1]["content"] == text("answer 2")


@pytest.mark.parametrize("where", ["question", "tool call", "tool result", "outside", "bool"])
def test_a_fork_is_made_from_an_answer_only(store, where):
    source = chat(store)
    messages = store.messages(source)
    index = {
        "question": 0,
        "tool call": next(
            i for i, m in enumerate(messages) if m["content"][0]["type"] == "tool_use"
        ),
        "tool result": next(
            i for i, m in enumerate(messages) if m["content"][0]["type"] == "tool_result"
        ),
        "outside": len(messages),
        "bool": True,
    }[where]
    with pytest.raises(forks.ForkError) as raised:
        forks.fork(store, None, store.get_session(source), index)  # type: ignore[arg-type]
    assert raised.value.status == 400
    assert len(store.list_sessions(50)) == 1


def test_a_running_turn_and_a_subagent_or_dream(store):
    source = chat(store)
    session = store.get_session(source)
    with pytest.raises(forks.ForkError) as raised:
        forks.fork(store, None, session, running=True)
    assert raised.value.status == 409
    # from an answer that is already there, it works while the turn runs
    assert forks.fork(store, None, session, answer_index(store, source, 0), running=True)
    child = store.create_child(
        parent=session, call_id="call1", model=FAKE_MODEL, cwd="", title="sub"
    )
    store.add_message(child.id, "user", text("brief"))
    store.add_message(child.id, "assistant", text("done"))
    with pytest.raises(forks.ForkError, match="subagent"):
        forks.fork(store, None, store.get_session(child.id))
    dream = chat(store)
    store.set_kind(dream, "dream")
    with pytest.raises(forks.ForkError):
        forks.fork(store, None, store.get_session(dream))


def test_answered_is_what_a_fork_can_start_from(store):
    """The lists say which chats Gary has answered in (API 35): exactly those a fork without a
    message can be made from, by the same rule (an answer with no tool call in it)."""
    answered = chat(store)
    asked = store.create_session(model=FAKE_MODEL, cwd="")
    store.add_message(asked.id, "user", text("a question with no answer yet"))
    working = store.create_session(model=FAKE_MODEL, cwd="")
    store.add_message(working.id, "user", text("look at the disks"))
    call = {"type": "tool_use", "id": "t1", "name": "terminal", "input": {"command": "df"}}
    store.add_message(working.id, "assistant", [text("Let me look.")[0], call])
    store.add_message(working.id, "user", [{"type": "tool_result", "tool_use_id": "t1"}])
    empty = store.create_session(model=FAKE_MODEL, cwd="")
    ids = [answered, asked.id, working.id, empty.id, "no-such-session"]
    assert store.answered(ids) == {answered}
    assert store.answered([]) == set()
    for sid in ids[:4]:
        has = any(forks.is_answer(m) for m in store.messages(sid))
        assert (sid in store.answered([sid])) is has
    # and a fork without a message is refused where it says no, made where it says yes
    for sid in (asked.id, working.id):
        with pytest.raises(forks.ForkError):
            forks.fork(store, None, store.get_session(sid))  # type: ignore[arg-type]
    assert forks.fork(store, None, store.get_session(answered))  # type: ignore[arg-type]
    # a message stored as something other than a list of blocks is no answer
    store.conn.execute(
        "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, 0)",
        (asked.id, "assistant", "not json"),
    )
    store.conn.execute(
        "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, 0)",
        (asked.id, "assistant", json.dumps("a plain string")),
    )
    assert store.answered([asked.id]) == set()


def test_a_job_chat_forks_into_a_plain_chat(store):
    job = store.create_job_session(
        model=FAKE_MODEL, cwd="", job_id="j1", title="Nightly", profile="default"
    )
    store.add_message(job.id, "user", text("run"))
    store.add_message(job.id, "assistant", text("ran"))
    store.mark_delivered(job.id)
    fork = forks.fork(store, None, store.get_session(job.id))
    assert fork.kind is None and fork.job_id is None and not fork.unread
    assert fork.title == "Nightly (fork)"


@pytest.mark.parametrize(
    "title, forked",
    [("Plans", "Plans (fork)"), ("Plans (fork)", "Plans (fork)"), ("", "Fork"), ("x" * 200, None)],
)
def test_the_title_says_it_is_a_fork(title, forked):
    got = forks.fork_title(title)
    assert got == forked if forked else (len(got) <= 200 and got.endswith(" (fork)"))


def test_the_task_list_is_the_one_at_the_answer(store):
    source = chat(store, turns=1)
    first = [{"content": "a", "status": "in_progress"}]
    later = [{"content": "a", "status": "completed"}, {"content": "b", "status": "pending"}]
    for n, items in ((1, first), (2, later)):
        store.add_message(source, "user", text(f"step {n}"))
        call = {"type": "tool_use", "id": f"d{n}", "name": "todo", "input": {"todos": items}}
        store.add_message(source, "assistant", [call])
        result = {"type": "tool_result", "tool_use_id": f"d{n}", "content": "saved"}
        store.add_message(source, "user", [result])
        store.add_message(source, "assistant", text(f"did {n}"))
        store.set_todos(source, items)
    at = next(i for i, m in enumerate(store.messages(source)) if m["content"] == text("did 1"))
    fork = forks.fork(store, None, store.get_session(source), at)
    assert fork.todos == first and store.get_session(source).todos == later
    assert forks.fork(store, None, store.get_session(source), 1).todos is None


# independence ------------------------------------------------------------------------------------


def test_original_and_fork_are_independent(store, tmp_path):
    from gary.attachments import Uploads

    uploads = Uploads(tmp_path)
    source = store.create_session(model=FAKE_MODEL).id
    upload = uploads.save("plan.txt", b"the plan\n", "text/plain")
    blocks = [a.block() for a in uploads.claim(source, [upload.id])]
    store.add_message(source, "user", [*text("read this"), *blocks])
    store.add_message(source, "assistant", text("read it"))
    fork = forks.fork(store, uploads, store.get_session(source))
    # new messages in one never show in the other
    store.add_message(fork.id, "user", text("only in the fork"))
    store.add_message(source, "user", text("only in the original"))
    assert text("only in the fork") not in [m["content"] for m in store.messages(source)]
    assert text("only in the original") not in [m["content"] for m in store.messages(fork.id)]
    # renaming one leaves the other
    store.set_title(fork.id, "Mine")
    assert store.get_session(source).title != "Mine"
    # a compaction of one is not the other's
    ids = store.message_ids(fork.id)
    store.apply_compaction(
        fork.id,
        head_last_id=ids[0],
        tail_first_id=ids[-1],
        summary="sum",
        overrides={},
        tokens_before=10,
        tokens_after=5,
        attempts=1,
        reason="manual",
    )
    assert store.latest_compaction(source) is None
    # the file is the fork's own: deleting the original keeps it, and the other way round
    assert uploads.path(fork.id, blocks[0]) is not None
    store.delete_session(source)
    uploads.remove_session(source)
    assert uploads.path(fork.id, blocks[0]).read_bytes() == b"the plan\n"
    assert store.messages(fork.id)[0]["content"][1]["id"] == upload.id
    assert store.forked_from(fork.id)["id"] == source  # still says where it came from
    second = forks.fork(store, uploads, store.get_session(fork.id), 1)
    store.delete_session(fork.id)
    uploads.remove_session(fork.id)
    assert uploads.path(second.id, blocks[0]).read_bytes() == b"the plan\n"


# compaction state --------------------------------------------------------------------------------


def compact(store: Store, session_id: str, head: int, tail: int, summary: str, overrides=None):
    return store.apply_compaction(
        session_id,
        head_last_id=head,
        tail_first_id=tail,
        summary=summary,
        overrides=overrides or {},
        tokens_before=100,
        tokens_after=40,
        attempts=1,
        reason="auto",
    )


def test_a_fork_sends_what_the_original_sent_at_that_answer(store):
    """Compacted before the answer: the fork has that compaction. Compacted after it (which
    also shortened earlier messages): the fork has neither the compaction nor the change."""
    source = chat(store, turns=3)
    ids = store.message_ids(source)
    shortened = {ids[6]: text("[q2, shortened]")}
    compact(store, source, ids[0], ids[5], "first summary", shortened)
    at = answer_index(store, source, 2)
    then = store.context(source)  # what the original sent after this answer
    store.add_message(source, "user", text("question 3"))
    store.add_message(source, "assistant", text("answer 3"))
    later = {ids[1]: text("[answer 0, pruned]"), ids[6]: text("[gone]")}
    compact(store, source, ids[1], store.message_ids(source)[-2], "second summary", later)
    assert store.context(source) != then

    fork = forks.fork(store, None, store.get_session(source), at)
    assert store.context(fork.id) == then
    assert store.messages(fork.id) == store.messages(source)[: at + 1]  # as stored, untouched
    assert summary_message("first summary") in [m["content"] for m in then]
    assert text("[q2, shortened]") in [m["content"] for m in then]


async def test_a_fork_of_a_chat_compacted_inside_a_turn_sends_the_same_history(config, store):
    """Through the real loop: a long turn compacted between tool rounds, then a fork from its
    answer. The fork's next request is exactly the original's next request."""
    model, session, events, agent = await one_long_turn(config, store, rounds=40)
    done = compactions(store, session.id)
    assert done and all(kept is not None for _, _, kept in done)  # inside the turn
    fork = forks.fork(store, agent.uploads, store.get_session(session.id))
    # usage is not copied (no tokens were spent), but the fork knows how full the context was
    assert store.usage_for_session(session.id).requests > 0
    assert store.usage_for_session(fork.id).requests == 0
    assert store.context_tokens(fork.id) == store.context_tokens(session.id)
    assert compactions(store, fork.id) == [
        (reason, summarized, store.message_ids(fork.id)[store.message_ids(session.id).index(k)])
        for reason, summarized, k in done
    ]

    sent: dict[str, Any] = {}
    for sid in (fork.id, session.id):
        start = len(model.requests)
        async for _ in agent.run_turn(sid, "Og nå: hvilken fil er størst?", speaker="owner"):
            pass
        sent[sid] = agent_requests(model.requests[start:])[0]
    # both compacted at the start of the new turn (the fork knows how full it was)
    assert len(compactions(store, fork.id)) == len(compactions(store, session.id)) == len(done) + 1
    # the same, word for word, but for the path of the attached file: the fork's own copy
    fork_sent = json.dumps(sent[fork.id]["messages"]).replace(fork.id, session.id)
    assert fork_sent == json.dumps(sent[session.id]["messages"])
    assert fork.id in json.dumps(sent[fork.id]["messages"])
    assert sent[fork.id]["system"] == sent[session.id]["system"]
    # the attached file came along, and the original is as it was (but for its own new turn)
    assert agent.uploads.path(fork.id, {"id": json.dumps(None)}) is None
    blocks = [
        b
        for m in store.messages(fork.id)
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "attachment"
    ]
    assert blocks and agent.uploads.path(fork.id, blocks[0]) is not None


async def test_new_turns_and_compaction_in_the_fork_leave_the_original(config, store):
    settings = dataclasses.replace(config, compression=CompressionConfig(context_window=40_000))
    model = LongTurn(rounds=30)
    agent = make_agent(settings, store, model, [reader(6_000), TODO])  # type: ignore[arg-type]
    session = store.create_session(model=FAKE_MODEL)
    store.add_message(session.id, "user", text("hei"))
    store.add_message(session.id, "assistant", text("Hei!"))
    fork = forks.fork(store, agent.uploads, store.get_session(session.id))
    before = (store.messages(session.id), compactions(store, session.id))
    async for _ in agent.run_turn(fork.id, "Les alle filene.", speaker="owner"):
        pass
    assert compactions(store, fork.id)  # the fork was compacted
    assert (store.messages(session.id), compactions(store, session.id)) == before
    assert store.get_session(session.id).todos is None and store.get_session(fork.id).todos


# the API -----------------------------------------------------------------------------------------


def test_the_fork_endpoint(api, provider):
    assert api.get("/v1/health").json()["api"] >= 34
    provider.turns = [text_turn("First answer."), text_turn("Second answer.")]
    session_id = serve.new_session(api)
    serve.run_turn(api, session_id, "first question here")
    serve.run_turn(api, session_id, "second question here")
    whole = api.get(f"/v1/sessions/{session_id}?messages=1").json()
    at = next(i for i, m in enumerate(whole["messages"]) if m["role"] == "assistant")

    made = api.post(f"/v1/sessions/{session_id}/fork", json={"message": at})
    assert made.status_code == 201, made.text
    fork = made.json()
    assert fork["id"] != session_id and fork["title"].endswith(" (fork)")
    assert fork["forked_from"] == {"id": session_id, "title": whole["title"], "message": at}
    got = api.get(f"/v1/sessions/{fork['id']}?messages=1").json()
    assert got["messages"] == whole["messages"][: at + 1]
    assert fork["id"] in [s["id"] for s in api.get("/v1/sessions").json()["sessions"]]
    assert "forked_from" not in api.get(f"/v1/sessions/{session_id}").json()

    # the whole chat, with no body at all
    whole_fork = api.post(f"/v1/sessions/{session_id}/fork")
    assert whole_fork.status_code == 201
    copied = api.get(f"/v1/sessions/{whole_fork.json()['id']}?messages=1").json()["messages"]
    assert len(copied) == 4

    # it is a chat like any other: it takes a turn, the original does not see it
    provider.turns = [text_turn("Only in the fork.")]
    serve.run_turn(api, fork["id"], "go on here")
    assert len(api.get(f"/v1/sessions/{session_id}?messages=1").json()["messages"]) == 4
    assert api.delete(f"/v1/sessions/{session_id}").status_code == 200
    gone = api.get(f"/v1/sessions/{fork['id']}").json()["forked_from"]
    assert gone == {"id": session_id, "title": None, "message": None}

    assert api.post(f"/v1/sessions/{fork['id']}/fork", json={"message": 1.0}).status_code == 201
    for body, status in (
        ({"message": 0}, 400),
        ({"message": "x"}, 400),
        ([1], 400),
        ({"message": 1.5}, 400),
    ):
        assert api.post(f"/v1/sessions/{fork['id']}/fork", json=body).status_code == status
    assert api.post("/v1/sessions/nope/fork", json={}).status_code == 404


def test_a_fork_while_a_turn_runs(api, provider):
    import threading
    import time

    gate = threading.Event()

    async def wait() -> None:
        import asyncio

        while not gate.is_set():  # noqa: ASYNC110 (set from another thread)
            await asyncio.sleep(0.02)

    provider.turns = [text_turn("First."), [wait, *text_turn("Second.")]]
    session_id = serve.new_session(api)
    serve.run_turn(api, session_id, "first question here")
    port = api.base_url
    done: list[Any] = []
    thread = threading.Thread(
        target=lambda: done.append(
            serve.run_turn(
                httpx2.Client(base_url=port, headers=dict(api.headers), timeout=20),
                session_id,
                "second question",
            )
        )
    )
    thread.start()
    deadline = time.monotonic() + 5
    while not api.get(f"/v1/sessions/{session_id}").json()["running"]:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert api.post(f"/v1/sessions/{session_id}/fork").status_code == 409
    early = api.post(f"/v1/sessions/{session_id}/fork", json={"message": 1})
    assert early.status_code == 201
    gate.set()
    thread.join(10)
    assert done
    assert len(api.get(f"/v1/sessions/{early.json()['id']}?messages=1").json()["messages"]) == 2


def test_a_family_of_forks_begins_with_the_chat_still_there(store):
    source = chat(store)
    first = forks.fork(store, None, store.get_session(source)).id
    second = forks.fork(store, None, store.get_session(first)).id  # a fork of the fork
    assert store.fork_roots() == {first: source, second: source}
    # a list too short for all of them is filled up with the family, and with nobody else
    other = chat(store)
    store.conn.execute("UPDATE sessions SET updated_at = 5 WHERE id = ?", (source,))
    store.conn.execute("UPDATE sessions SET updated_at = 4 WHERE id = ?", (first,))
    listed = [s for s in store.list_sessions(10) if s.id == second]
    assert [s.id for s in store.with_families(listed)] == [second, source, first]
    assert [s.id for s in store.with_families([store.get_session(other)])] == [other]
    store.delete_session(source)
    assert store.fork_roots() == {second: first}
    store.delete_session(first)
    assert store.fork_roots() == {}


def test_the_list_says_which_chat_a_fork_belongs_to(api, provider):
    provider.turns = [text_turn("One."), text_turn("Two.")]
    source, other = serve.new_session(api), serve.new_session(api)
    serve.run_turn(api, source, "a")
    serve.run_turn(api, other, "b")
    fork = api.post(f"/v1/sessions/{source}/fork", json={}).json()["id"]

    def rows(query=""):
        found = api.get(f"/v1/sessions{query}").json()["sessions"]
        return {s["id"]: s["fork_of"] for s in found}

    assert rows() == {source: None, other: None, fork: source}
    assert rows("?limit=1") == {fork: None}  # what it came from is not in this list
    assert rows("?limit=1&families=1") == {fork: source, source: None}
    api.delete(f"/v1/sessions/{source}")
    assert rows() == {other: None, fork: None}


def test_the_lists_say_whether_gary_has_answered(api, provider, home):
    """API 35: `answered` on each session of GET /v1/sessions, of its search and of GET one."""
    assert api.get("/v1/health").json()["api"] >= 35
    provider.turns = [text_turn("Here are the backup plans.")]
    done = serve.new_session(api)
    serve.run_turn(api, done, "tell me about the backup plans")
    store = Store(home / "gary.db")
    waiting = store.create_session(model=FAKE_MODEL, cwd="")
    store.add_message(waiting.id, "user", text("backup question with no answer yet"))
    rows = {s["id"]: s for s in api.get("/v1/sessions").json()["sessions"]}
    assert rows[done]["answered"] is True and rows[waiting.id]["answered"] is False
    hits = {s["id"]: s for s in api.get("/v1/sessions?q=backup").json()["sessions"]}
    assert hits[done]["answered"] is True and hits[waiting.id]["answered"] is False
    assert api.get(f"/v1/sessions/{done}").json()["answered"] is True
    assert api.get(f"/v1/sessions/{waiting.id}").json()["answered"] is False
    assert api.post(f"/v1/sessions/{waiting.id}/fork").status_code == 400


# a rollback to an older Gary ---------------------------------------------------------------------

# What an older Gary reads with SELECT * into a fixed set of fields. A new column in any of these
# breaks every chat after a rollback (see test_an_older_gary_reads_the_compactions_table).
OLDER_READS = {
    "sessions": {
        "id",
        "profile",
        "title",
        "model",
        "cwd",
        "created_at",
        "updated_at",
        "system_prompt",
        "effort",
        "todos",
        "context_files",
        "parent_id",
        "parent_call",
        "run_state",
        "skill_changes",
        "kind",
        "lessons",
        "pinned_at",
        "job_id",
        "delivered_at",
        "seen_at",
    },
    "messages": {
        "id",
        "session_id",
        "role",
        "content",
        "created_at",
        "context",
        "speaker",
        "said",
        "meta",
    },
}


@pytest.mark.parametrize("table", sorted(OLDER_READS))
def test_an_older_gary_reads_the_table(table):
    """Forks are kept in session_forks, and what a compaction replaced in compaction_undo:
    these tables are unchanged on purpose."""
    store = Store(":memory:")
    columns = {row[1] for row in store.conn.execute(f"PRAGMA table_info({table})")}
    assert columns == OLDER_READS[table]


# the terminal ------------------------------------------------------------------------------------


def test_fork_in_the_terminal(home, monkeypatch, capsys):
    from gary.cli import chat
    from gary.cli.main import main
    from gary.providers import registry
    from tests.conftest import FakeProvider
    from tests.test_cli import CONFIG

    home.mkdir(parents=True)
    (home / "config.toml").write_text(CONFIG, encoding="utf-8")
    provider = FakeProvider([text_turn("Svar en."), text_turn("Svar to."), text_turn("Ny vei.")])
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: provider)
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)
    typed = iter(["første spørsmål her", "andre spørsmål her", "/fork 1", "/fork x", "/branch 9",
                  "en annen vei", "/exit"])  # fmt: skip
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    assert main([]) == 0
    out = capsys.readouterr().out
    store = Store(home / "gary.db")
    try:
        listed = store.list_sessions(10)
        assert len(listed) == 2
        fork, original = listed  # the fork was written in last
        assert store.forked_from(fork.id)["id"] == original.id
        said = [m["content"][0]["text"] for m in store.messages(fork.id)]
        assert said == ["første spørsmål her", "Svar en.", "en annen vei", "Ny vei."]
        assert len(store.messages(original.id)) == 4
    finally:
        store.close()
    assert f"Forked into {fork.id}" in out and f"/resume {original.id}" in out
    assert "as a number" in out and "no answer that far back" in out


def test_fork_in_the_terminal_through_the_daemon(api, daemon, provider, capsys, monkeypatch):
    from gary.cli import chat
    from gary.cli.main import main

    provider.turns = [text_turn("Svar en."), text_turn("Ny vei.")]
    typed = iter(["første spørsmål her", "/fork", "videre her", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)
    assert main([]) == 0
    out = capsys.readouterr().out
    sessions = api.get("/v1/sessions").json()["sessions"]
    assert len(sessions) == 2 and "Forked into" in out
    fork = api.get(f"/v1/sessions/{sessions[0]['id']}?messages=1").json()
    assert fork["forked_from"]["id"] == sessions[1]["id"]
    assert [m["content"][0]["text"] for m in fork["messages"]][-2:] == ["videre her", "Ny vei."]
