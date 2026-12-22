"""Finished, not seen yet (docs/design/orchestrator.md, API 39), over the daemon's API with the
fake provider: a chat is unread when a turn in it ended after the owner last had it open, on any
device, until POST .../seen; what it waits on; and a session's answer as one line on its card."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

import pytest

import gary.orchestration
from gary.db import MIGRATIONS
from gary.orchestration import plain_line
from gary.providers.base import ProviderError
from gary.store import Store
from tests.conftest import text_turn, tool_turn
from tests.test_compacting import eventually
from tests.test_orchestration import MADE, MAIN, draw, one_made, routed, start_call
from tests.test_orchestrator import (  # noqa: F401
    add_job,
    idle,
    listed,
    main_id,
    messages,
    provider,
    pushes,
    run_job,
    start,
)
from tests.test_serve import new_session, run_turn
from tests.test_serve_agentic import _slow

__all__ = ["provider", "pushes", "routed", "start"]  # fixtures


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(gary.orchestration, "REPORT_WAIT", 0.3)
    monkeypatch.setattr(gary.orchestration, "PANEL_WAIT", 0.05)


@pytest.fixture
def api(start):  # noqa: F811
    return start()


def row(api, session: str) -> dict[str, Any]:
    every = listed(api) + api.get("/v1/orchestrators").json()["orchestrators"]
    return next(s for s in every if s["id"] == session)


def marks(api, session: str) -> tuple[bool, bool]:
    """(unread, unread_error), the same in the list and on the session itself."""
    detail = api.get(f"/v1/sessions/{session}").json()
    found = row(api, session)
    assert (found["unread"], found["unread_error"]) == (detail["unread"], detail["unread_error"])
    return detail["unread"], detail["unread_error"]


def see(api, session: str) -> None:
    assert api.post(f"/v1/sessions/{session}/seen").json() == {"unread": False}


def test_a_finished_turn_is_unread_until_it_is_seen_on_any_device(api, provider):
    provider.turns = [text_turn("One."), text_turn("Two.")]
    chat = new_session(api)
    run_turn(api, chat, "count")
    assert marks(api, chat) == (True, False)
    assert api.get("/v1/status").json()["inbox_unread"] == 0  # job chats only
    see(api, chat)  # another device's app: the daemon keeps it, so every list agrees
    assert marks(api, chat) == (False, False)
    run_turn(api, chat, "again")
    assert marks(api, chat) == (True, False)


def test_a_turn_followed_in_the_terminal_is_seen(api, home, provider):
    provider.turns = [text_turn("One."), text_turn("Two.")]
    chat = new_session(api)
    run_turn(api, chat, "elsewhere")
    assert marks(api, chat) == (True, False)
    assert "Two." in draw(api, home, chat, say="count")
    assert marks(api, chat) == (False, False)


def test_a_search_hit_has_the_marks_too(api, provider):
    provider.turns = [text_turn("The lighthouse is old.")]
    chat = new_session(api)
    run_turn(api, chat, "lighthouse")
    hit = api.get("/v1/sessions?q=lighthouse").json()["sessions"][0]
    assert (hit["unread"], hit["unread_error"], hit["waiting_on"]) == (True, False, None)


def test_a_turn_that_failed_is_an_error_to_see(api, provider):
    provider.turns = [[ProviderError("no credit left")], text_turn("Works.")]
    chat = new_session(api)
    run_turn(api, chat, "go")
    assert marks(api, chat) == (True, True)
    run_turn(api, chat, "again")  # he wrote there: the error is seen, the new answer is not
    assert marks(api, chat) == (True, False)
    see(api, chat)
    assert marks(api, chat) == (False, False)


def running(api, chat: str, text: str) -> None:
    """Send ``text`` and leave: the turn goes on in the daemon."""
    with api.stream("POST", f"/v1/sessions/{chat}/turns", json={"text": text}) as response:
        next(response.iter_lines())


def test_a_turn_he_stopped_is_not_unread_and_a_restart_does_not_make_it(start, provider):
    api = start()
    provider.turns = [[_slow(5), *text_turn("Late.")]]
    chat = new_session(api)
    running(api, chat, "go")
    assert api.post(f"/v1/sessions/{chat}/interrupt").json()["interrupted"]
    eventually(lambda: idle(api, chat))
    assert marks(api, chat) == (False, False)
    api = start()
    assert marks(api, chat) == (False, False)


def test_a_turn_a_restart_cut_off_is_an_error_to_see(start, provider):
    api = start()
    provider.turns = [[_slow(5), *text_turn("Late.")]]
    chat = new_session(api)
    running(api, chat, "go")
    eventually(lambda: row(api, chat)["running"])
    api = start()
    assert marks(api, chat) == (True, True)


def test_one_a_crash_cut_off_too(start, provider, home):
    api = start()
    provider.turns = [text_turn("One.")]
    chat = new_session(api)
    run_turn(api, chat, "go")
    see(api, chat)
    start.stop()
    store = Store(home / "gary.db")  # as a killed Gary leaves it: a message and no answer
    store.add_message(chat, "user", [{"type": "text", "text": "more"}], speaker="owner")
    store.close()
    api = start()
    assert marks(api, chat) == (True, True)


def test_a_subagents_session_never_is(api, provider):
    provider.turns = [
        tool_turn(("d1", "delegate", {"tasks": [{"goal": "look", "name": "looker"}]})),
        text_turn("Looked."),
        text_turn("Done."),
        text_turn("It looked."),
    ]
    chat = new_session(api)
    run_turn(api, chat, "delegate it")
    children = eventually(lambda: api.get(f"/v1/sessions/{chat}").json()["children"])
    eventually(lambda: idle(api, children[0]["id"]) and idle(api, chat))
    assert api.get(f"/v1/sessions/{children[0]['id']}").json()["unread"] is False
    assert marks(api, chat)[0] is True


def test_only_chats_in_the_lists_are_marked(home):
    store = Store(home / "gary.db")
    chat = store.create_session(model="fake/fake-1")
    dream = store.create_session(model="fake/fake-1")
    store.conn.execute("UPDATE sessions SET kind = 'dream' WHERE id = ?", (dream.id,))
    child = store.create_child(parent=chat, call_id="d1", model="fake/fake-1", cwd="", title="Look")
    for session in (chat, dream, child):
        store.mark_ended(session.id)
    assert store.unread([chat.id, dream.id, child.id]) == {chat.id: False}
    store.mark_seen(chat.id)
    # an unseen answer stays unseen when someone stops the next turn there
    store.mark_ended(chat.id)
    store.mark_stopped(chat.id)
    assert store.unread([chat.id]) == {chat.id: False}
    store.close()


def test_the_orchestrators_answer_to_him_is_unread_and_its_silence_is_not(api, provider):
    main = main_id(api)
    assert marks(api, main) == (False, False)
    provider.turns = [text_turn("Hello."), text_turn("All fine."), text_turn("[SILENT]")]
    run_turn(api, main, "hi")
    assert marks(api, main) == (True, False)
    see(api, main)
    run_job(api, add_job(api))
    eventually(lambda: len(provider.requests) == 3 and idle(api, main))
    assert marks(api, main) == (False, False)


def test_a_failed_job_is_an_error_to_see_in_the_inbox(api, provider):
    provider.turns = [text_turn("[CRON_FAILURE]\nno disk"), text_turn("All fine.")]
    failed = run_job(api, add_job(api, deliver="inbox"))
    good = run_job(api, add_job(api, name="Mail", deliver="inbox"))
    assert marks(api, failed["session_id"]) == (True, True)
    assert marks(api, good["session_id"]) == (True, False)
    assert api.get("/v1/status").json()["inbox_unread"] == 2
    see(api, failed["session_id"])
    assert marks(api, failed["session_id"]) == (False, False)
    assert api.get("/v1/status").json()["inbox_unread"] == 1


def test_a_chat_that_waits_says_on_what(api, provider):
    provider.turns = [
        tool_turn(("c1", "clarify", {"question": "Blue or red?", "choices": ["Blue", "Red"]})),
        text_turn("Blue it is."),
    ]
    chat = new_session(api)
    running(api, chat, "paint it")
    assert eventually(lambda: row(api, chat)["waiting_on"]) == "question"
    api.post(f"/v1/sessions/{chat}/questions/c1", json={"answer": "Blue"})
    eventually(lambda: idle(api, chat))
    assert row(api, chat)["waiting_on"] is None
    assert marks(api, chat) == (True, False)


def test_a_sessions_answer_is_on_its_card_live_and_stored(api, provider, routed):  # noqa: F811
    routed[MAIN] += [start_call(), text_turn("On it."), text_turn("It is built.")]
    routed[MADE] += [
        text_turn("## Built\n\n**All** of `it`, see [the log](http://x/y)." + " x" * 200)
    ]
    main = main_id(api)
    run_turn(api, main, "build it")
    made = one_made(api)["id"]

    def stored() -> list[dict[str, Any]] | None:
        found = [m["meta"] for m in messages(api, main) if "sessions_reported" in m.get("meta", {})]
        return found[0]["sessions_reported"] if found and idle(api, main) else None

    cards = eventually(stored, 15)
    assert cards[0]["session"] == made and cards[0]["state"] == "done"
    assert cards[0]["text"].startswith("Built All of it, see the log. x x")
    assert len(cards[0]["text"]) <= 200
    with api.stream("GET", f"/v1/sessions/{main}/events") as response:
        live = next(line for line in response.iter_lines() if '"sessions_reported"' in line)
    assert cards[0]["text"] in live
    # the panel shows what he has not seen, and hears when he has
    entry = api.get("/v1/orchestrator/sessions").json()["idle"][0]
    assert (entry["unread"], entry["unread_error"]) == (True, False)
    see(api, made)
    assert api.get("/v1/orchestrator/sessions").json()["idle"][0]["unread"] is False


def test_plain_line():
    assert plain_line("# Done\n\n- one\n- two\n\n```sh\nls -la\n```") == "Done one two ls -la"
    assert plain_line("a_b * c and *this* or _that_") == "a_b * c and this or that"
    assert plain_line("| a | b |\n|---|---|\n| 1 | 2 |") == "| a | b | | 1 | 2 |"
    assert plain_line("") == ""


def test_after_the_upgrade_no_old_chat_is_unread_and_an_older_gary_still_opens_it(home):
    path = home / "gary.db"
    home.mkdir(exist_ok=True)
    old = sqlite3.connect(path)
    old.executescript("".join(MIGRATIONS[:24]) + "PRAGMA user_version = 24;")
    columns = [r[1] for r in old.execute("PRAGMA table_info(sessions)")]
    now = time.time()
    for name in ("chat", "job"):
        old.execute(
            "INSERT INTO sessions (id, profile, title, model, cwd, created_at, updated_at, kind,"
            " delivered_at) VALUES (?, 'default', ?, 'fake/fake-1', '', ?, ?, ?, ?)",
            (name, name, now, now, *(("job", now) if name == "job" else (None, None))),
        )
        old.execute(
            "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, 'assistant',"
            " '[]', ?)",
            (name, now),
        )
    old.commit()
    old.close()
    store = Store(path)
    assert store.unread(["chat", "job"]) == {"job": False}  # the Inbox as it was
    assert [r[1] for r in store.conn.execute("PRAGMA table_info(sessions)")] == columns
    # rolled back, an older Gary marks a job seen in `sessions` alone: that counts here again
    store.conn.execute("UPDATE sessions SET seen_at = ? WHERE id = 'job'", (time.time() + 1,))
    assert store.unread(["chat", "job"]) == {}
    store.close()
