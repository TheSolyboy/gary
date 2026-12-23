from __future__ import annotations

import time
from datetime import datetime

from gary.db import MIGRATIONS, connect
from gary.store import Store, blocks_to_text, title_from_text, week_start


def text(value: str) -> list[dict]:
    return [{"type": "text", "text": value}]


def test_messages_round_trip_in_order(store: Store):
    session = store.create_session(model="fake/m", cwd="/srv")
    store.add_message(session.id, "user", text("hei"))
    blocks = [
        {"type": "thinking", "thinking": "", "signature": "abc"},
        {"type": "tool_use", "id": "t1", "name": "terminal", "input": {"command": "ls"}},
    ]
    store.add_message(session.id, "assistant", blocks)

    messages = store.messages(session.id)
    assert messages == [
        {"role": "user", "content": text("hei")},
        {"role": "assistant", "content": blocks},
    ]
    assert store.message_count(session.id) == 2
    assert store.get_session(session.id).cwd == "/srv"


def test_sessions_are_listed_newest_first_and_found_by_part_of_the_id(store: Store):
    old = store.create_session(model="fake/m")
    time.sleep(0.05)
    new = store.create_session(model="fake/m")
    time.sleep(0.05)
    store.add_message(old.id, "user", text("eldst, men last used"))

    # `new` has no messages yet, so it is in no list
    assert [s.id for s in store.list_sessions()] == [old.id]
    store.add_message(new.id, "user", text("nå er den i bruk"))
    store.add_message(old.id, "user", text("og den gamle igjen"))
    assert [s.id for s in store.list_sessions()] == [old.id, new.id]
    assert store.latest_session().id == old.id
    assert store.resolve_session(new.id).id == new.id
    assert store.resolve_session(new.id[-4:]).id == new.id
    assert store.resolve_session("finnes-ikke") is None
    assert store.resolve_session("2") is None  # matches both, so it is not a match


def test_a_session_nobody_wrote_in_is_discarded_and_pruned(store: Store):
    used = store.create_session(model="fake/m")
    store.add_message(used.id, "user", text("hei"))
    empty = store.create_session(model="fake/m")
    assert store.latest_session().id == used.id  # gary -c skips the empty one
    assert not store.discard_if_empty(used.id)
    assert store.discard_if_empty(empty.id)
    assert store.get_session(empty.id) is None

    stale = store.create_session(model="fake/m")
    assert store.prune_empty_sessions(older_than=3600) == 0  # just opened: someone has it open
    store.conn.execute(
        "UPDATE sessions SET updated_at = updated_at - 7200 WHERE id = ?", (stale.id,)
    )
    store.create_session(model="fake/m")  # making a new one prunes the old empty ones
    assert store.get_session(stale.id) is None and store.get_session(used.id) is not None


def test_search_finds_text_tool_calls_and_titles(store: Store):
    a = store.create_session(model="fake/m")
    store.set_title(a.id, "Oppsett av Vaultwarden")
    store.add_message(a.id, "user", text("hvordan tar jeg backup av passordhvelvet?"))
    b = store.create_session(model="fake/m")
    store.add_message(
        b.id,
        "assistant",
        [{"type": "tool_use", "id": "t", "name": "terminal", "input": {"command": "docker ps"}}],
    )

    assert [h.session.id for h in store.search("passordhv")] == [a.id]
    assert "[passordhvelvet]" in store.search("passordhvelvet")[0].snippet
    assert [h.session.id for h in store.search("docker")] == [b.id]
    assert [h.session.id for h in store.search("vaultwarden")] == [a.id]
    assert store.search("finnes ikke her") == []
    assert store.search('"; DROP') == []  # odd input must not break the query


def test_norwegian_letters_are_searchable(store: Store):
    session = store.create_session(model="fake/m")
    store.add_message(session.id, "user", text("Kjør en økt på Værøy"))
    assert [h.session.id for h in store.search("økt")] == [session.id]
    assert [h.session.id for h in store.search("værøy")] == [session.id]


def test_usage_totals_per_session_and_week(store: Store):
    a = store.create_session(model="fake/m")
    b = store.create_session(model="fake/m")
    store.record_usage(
        session_id=a.id,
        model="fake/m",
        input_tokens=100,
        output_tokens=20,
        cache_read_tokens=1000,
        cache_write_tokens=50,
        first_token_ms=300,
        total_ms=900,
    )
    store.record_usage(
        session_id=a.id, model="fake/m", input_tokens=10, output_tokens=5, first_token_ms=500
    )
    store.record_usage(
        session_id=b.id, model="other/x", input_tokens=7, output_tokens=3, first_token_ms=700
    )
    # last week: must not count
    store.conn.execute(
        "INSERT INTO usage (session_id, ts, model, input_tokens, output_tokens)"
        " VALUES (?, ?, 'fake/m', 9999, 9999)",
        (a.id, week_start().timestamp() - 3600),
    )

    session_totals = store.usage_for_session(a.id)
    assert session_totals.input_tokens == 110 + 9999
    week = store.usage_this_week()
    assert (week.input_tokens, week.output_tokens, week.requests) == (117, 28, 3)
    assert (week.cache_read_tokens, week.cache_write_tokens) == (1000, 50)
    assert week.total_tokens == 117 + 28 + 1000 + 50

    by_model = dict(store.usage_by_model_since(week_start().timestamp()))
    assert by_model["fake/m"].requests == 2 and by_model["other/x"].input_tokens == 7
    assert store.latency_since(week_start().timestamp()) == (500, 3)
    assert store.latency_since(time.time() + 60) == (None, 0)


def test_week_starts_monday_midnight():
    friday = datetime(2026, 11, 20, 15, 30)
    assert week_start(friday) == datetime(2026, 11, 16, 0, 0)
    assert week_start(datetime(2026, 11, 16, 0, 0)) == datetime(2026, 11, 16, 0, 0)


def test_title_from_text():
    assert title_from_text("  \n  Hva er klokka?\nmer") == "Hva er klokka?"
    long = "Kan du se på hvorfor backup-jobben på serveren feiler hver natt klokka tre"
    title = title_from_text(long)
    # a cut line is a quote of what was written, never a half sentence that looks like a title
    assert len(title) <= 60 and title[0] == "\u201c" and title.endswith("\u2026\u201d")
    assert long.startswith(title[1:-2])
    assert title_from_text("x" * 60) == "x" * 60
    assert title_from_text("") == ""


def test_blocks_to_text_covers_tool_calls_and_results():
    body = blocks_to_text(
        [
            {"type": "text", "text": "ser på det"},
            {"type": "tool_use", "id": "t", "name": "read_file", "input": {"path": "a.txt"}},
            {"type": "tool_result", "tool_use_id": "t", "content": "innhold"},
            {"type": "thinking", "thinking": "", "signature": "x"},
        ]
    )
    assert "ser på det" in body and "read_file" in body and "a.txt" in body and "innhold" in body


def test_schema_is_created_once_and_survives_reopen(tmp_path):
    path = tmp_path / "sub" / "gary.db"
    connect(path).close()
    conn = connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    conn.close()


def test_a_database_from_the_first_version_is_upgraded_with_its_data(tmp_path):
    import sqlite3

    path = tmp_path / "gary.db"
    old = sqlite3.connect(path)
    old.executescript(MIGRATIONS[0] + "PRAGMA user_version = 1;")
    old.execute("INSERT INTO sessions VALUES ('s1', 'default', 'Gammel', 'fake/m', '', 1, 1)")
    old.execute(
        "INSERT INTO messages (session_id, role, content, created_at) VALUES ('s1', 'user', ?, 1)",
        ('[{"type": "text", "text": "fra før"}]',),
    )
    old.commit()
    old.close()

    store = Store(path)
    try:
        assert store.get_session("s1").title == "Gammel"
        assert store.context("s1") == [{"role": "user", "content": text("fra før")}]
        assert store.latest_compaction("s1") is None
    finally:
        store.close()


def test_pinned_sessions_come_first_and_keep_their_place(store: Store):
    a = store.create_session(model="fake/m")
    b = store.create_session(model="fake/m")
    c = store.create_session(model="fake/m")
    for session in (a, b, c):
        time.sleep(0.02)
        store.add_message(session.id, "user", text("hei"))
    assert [s.id for s in store.list_sessions()] == [c.id, b.id, a.id]

    store.set_pinned(a.id, True)
    time.sleep(0.02)
    store.set_pinned(b.id, True)
    pinned_at = store.get_session(b.id).pinned_at
    assert pinned_at is not None
    # the last pinned first, then the rest newest first
    assert [s.id for s in store.list_sessions()] == [b.id, a.id, c.id]
    # pinning again keeps the time it was first pinned
    store.set_pinned(b.id, True)
    assert store.get_session(b.id).pinned_at == pinned_at
    # a pinned session is still listed first with a small limit
    assert [s.id for s in store.list_sessions(limit=1)] == [b.id]

    store.set_pinned(b.id, False)
    assert store.get_session(b.id).pinned_at is None
    assert [s.id for s in store.list_sessions()] == [a.id, c.id, b.id]


def test_deleting_a_session_takes_its_messages_and_subagents_but_keeps_usage(store: Store):
    parent = store.create_session(model="fake/m")
    store.add_message(parent.id, "user", text("finn sitronen"))
    child = store.create_child(parent=parent, call_id="d1", model="fake/m", cwd="", title="sub")
    store.add_message(child.id, "user", text("sitronen i barnet"))
    grandchild = store.create_child(parent=child, call_id="d2", model="fake/m", cwd="", title="g")
    store.record_usage(session_id=parent.id, model="fake/m", input_tokens=100, output_tokens=5)
    store.record_usage(session_id=child.id, model="fake/m", input_tokens=40, output_tokens=2)
    store.record_recall(session_id=parent.id, ms=10, results=1, outcome="ok")
    store.apply_compaction(
        parent.id,
        head_last_id=1,
        tail_first_id=1,
        summary="s",
        overrides={},
        tokens_before=1,
        tokens_after=1,
        attempts=1,
        reason="test",
    )
    other = store.create_session(model="fake/m")
    store.add_message(other.id, "user", text("noe annet"))
    before = store.usage_since(0).total_tokens

    assert store.family(parent.id) == [parent.id, child.id, grandchild.id]
    assert store.delete_session(parent.id) == [parent.id, child.id, grandchild.id]

    for sid in (parent.id, child.id, grandchild.id):
        assert store.get_session(sid) is None
        assert store.messages(sid) == []
    assert store.latest_compaction(parent.id) is None
    assert store.search("sitronen") == []
    assert [s.id for s in store.list_sessions()] == [other.id]
    # the month's and week's totals do not drop when a chat is deleted
    assert store.usage_since(0).total_tokens == before == 147
    unlinked = store.conn.execute("SELECT COUNT(*) FROM usage WHERE session_id IS NULL").fetchone()
    assert unlinked[0] == 2
    assert store.conn.execute("SELECT session_id FROM recalls").fetchone()[0] is None
    # a session that is not there: nothing happens
    assert store.delete_session(parent.id) == []


def test_a_database_from_before_pins_gets_the_column(tmp_path):
    import sqlite3

    path = tmp_path / "gary.db"
    old = sqlite3.connect(path)
    old.executescript("".join(MIGRATIONS[:10]) + "PRAGMA user_version = 10;")
    old.execute(
        "INSERT INTO sessions (id, profile, title, model, cwd, created_at, updated_at)"
        " VALUES ('s1', 'default', 'Gammel', 'fake/m', '', 1, 1)"
    )
    old.commit()
    old.close()
    store = Store(path)
    try:
        assert store.get_session("s1").pinned_at is None
        store.set_pinned("s1", True)
        assert store.get_session("s1").pinned_at is not None
    finally:
        store.close()


def test_strip_thinking_takes_reasoning_blocks_with_it(store):
    reasoning = {"type": "reasoning", "reasoning": "tenkte", "provider": "p", "model": "m"}
    session = store.create_session(model="p/m")
    store.add_message(session.id, "assistant", [reasoning, {"type": "text", "text": "svar"}])
    assert store.strip_thinking(session.id) == 1
    assert store.context(session.id)[0]["content"] == [{"type": "text", "text": "svar"}]
    assert store.messages(session.id)[0]["content"][0] == reasoning


def test_the_context_size_is_the_conversations_own_not_a_trust_checks(store):
    # A trust check after every tool call left its own small request as the session's newest
    # usage, so a long turn that was checked never looked full and was never compacted.
    session = store.create_session(model="fake/fake-1")
    store.record_usage(
        session_id=session.id, model="fake/fake-1", input_tokens=60_000, output_tokens=5
    )
    store.record_usage(
        session_id=session.id, model="fake/fake-1", input_tokens=400, output_tokens=10, side=True
    )
    assert store.context_tokens(session.id) == 60_005
    # what the session cost still counts both
    assert store.usage_for_session(session.id).input_tokens == 60_400


def test_two_sessions_made_in_one_second_never_share_an_id(tmp_path, monkeypatch):
    import gary.store as module

    drawn = iter(["20261223-120000-aaaa", "20261223-120000-aaaa", "20261223-120000-bbbb"])
    monkeypatch.setattr(module, "new_session_id", lambda now=None: next(drawn))
    store = Store(tmp_path / "gary.db")
    first = store.create_session(model="fake/one")
    store.add_message(first.id, "user", [{"type": "text", "text": "hi"}])
    assert store.create_session(model="fake/one").id == "20261223-120000-bbbb"
    store.close()
