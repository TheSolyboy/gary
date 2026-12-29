"""Deleting for good: a deleted chat's words leave the database's files, its memories stay, and a
deleted job's chats are kept where they can be found, or deleted with it when that is asked."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest

from gary.config import load_config
from gary.jobs.runner import OK, JobStore, Scheduler
from gary.server.app import App
from gary.store import WIPE_MARK, Store
from tests import test_serve as serve
from tests.conftest import text_turn
from tests.test_serve import new_session, run_turn

provider = serve.provider
daemon = serve.daemon
api = serve.api

WORD = "zqxhemmelig"


def in_files(path: Path, word: str = WORD) -> int:
    files = [path, Path(f"{path}-wal")]
    return sum(f.read_bytes().lower().count(word.encode()) for f in files if f.is_file())


def wipe(store: Store) -> int:
    return sum(1 for _ in store.wipe())


def talk(store: Store, session_id: str, count: int, word: str) -> None:
    for i in range(count):
        text = f"{word}{i} " + " ".join(f"ord{i * j % 997}" for j in range(80))
        store.add_message(session_id, "user", [{"type": "text", "text": text}])


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "gary.db")
    yield store
    store.close()


def secret_chat(store: Store) -> tuple[str, str]:
    """A chat and its subagent's, with the word everywhere a chat's words are kept."""
    chat = store.create_session(model="m")
    talk(store, chat.id, 60, WORD)
    child = store.create_child(parent=chat, call_id="c", model="m", cwd="", title=f"{WORD}child")
    talk(store, child.id, 20, WORD)
    store.set_title(chat.id, f"{WORD} title")
    store.set_system_prompt(chat.id, f"{WORD} prompt")
    store.log_trust(
        session_id=child.id, call_id="x", tool="terminal", action=f"echo {WORD}", decision="ask"
    )
    store.conn.execute(
        "INSERT INTO computer_log (ts, session_id, action, decision, url)"
        " VALUES (1, ?, ?, 'ok', ?)",
        (chat.id, json.dumps({"text": WORD}), f"http://{WORD}"),
    )
    return chat.id, child.id


# the words -------------------------------------------------------------------------------------


def test_a_deleted_chats_words_leave_the_file_and_the_others_stay(store, tmp_path):
    other = store.create_session(model="m")
    talk(store, other.id, 60, "behold")
    chat, child = secret_chat(store)
    talk(store, other.id, 60, "behold")
    assert in_files(tmp_path / "gary.db") > 100
    assert store.delete_session(chat) == [chat, child]
    # gone from every search at once, before the file is wiped
    assert store.search(WORD) == [] and store.search(f"{WORD}7") == []
    assert store.wipe_waits()
    wipe(store)
    assert in_files(tmp_path / "gary.db") == 0
    assert Path(f"{tmp_path}/gary.db-wal").stat().st_size == 0
    assert not store.wipe_waits() and wipe(store) == 0
    assert [h.session.id for h in store.search("behold7")] == [other.id]
    assert store.message_count(other.id) == 120
    count = "SELECT (SELECT COUNT(*) FROM messages), (SELECT COUNT(*) FROM messages_fts)"
    assert tuple(store.conn.execute(count).fetchone()) == (120, 120)
    store.conn.execute("INSERT INTO messages_fts (messages_fts) VALUES ('integrity-check')")
    # the logs keep that something was done, not what
    row = store.conn.execute("SELECT * FROM trust_log").fetchone()
    assert (row["tool"], row["action"], row["session_id"]) == ("terminal", "", None)


def test_a_wipe_cut_off_halfway_goes_on_the_next_time(store, tmp_path):
    chat, _ = secret_chat(store)
    store.delete_session(chat)
    steps = store.wipe()
    for _ in range(4):
        next(steps)
    steps.close()
    store.close()
    again = Store(tmp_path / "gary.db")
    assert again.wipe_waits() and again.search(WORD) == []
    wipe(again)
    assert in_files(tmp_path / "gary.db") == 0
    again.close()


def test_a_chat_deleted_while_another_is_wiped_goes_too(store, tmp_path):
    first, _ = secret_chat(store)
    second, _ = secret_chat(store)
    store.delete_session(first)
    steps = store.wipe()
    next(steps)
    next(steps)
    store.delete_session(second)
    for _ in steps:
        pass
    assert in_files(tmp_path / "gary.db") == 0 and not store.wipe_waits()


def test_a_reader_never_makes_the_wipe_wait(store, tmp_path, monkeypatch):
    monkeypatch.setattr("gary.store.WIPE_TRIES", 3)
    chat, _ = secret_chat(store)
    reader = sqlite3.connect(tmp_path / "gary.db", isolation_level=None)
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM messages").fetchone()
    store.delete_session(chat)
    began = time.monotonic()
    wipe(store)
    assert time.monotonic() - began < 5  # the connection's own patience is 10 s, each time
    assert store.conn.execute("PRAGMA busy_timeout").fetchone()[0] == 10_000
    reader.close()


def test_the_mark_is_no_message(store):
    chat, _ = secret_chat(store)
    store.delete_session(chat)
    row = store.conn.execute("SELECT * FROM messages_fts WHERE rowid = ?", (WIPE_MARK,)).fetchone()
    assert row["body"] == ""
    after = store.create_session(model="m")
    talk(store, after.id, 1, "etterpå")
    assert [h.session.id for h in store.search("etterpå0")] == [after.id]


def wait_until(true, seconds: float = 15.0) -> None:
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.05)


def test_the_daemon_wipes_by_itself_and_answers_meanwhile(api, daemon, provider):
    provider.turns = [text_turn(f"{WORD} svar")]
    session = new_session(api)
    run_turn(api, session, f"si {WORD}")
    path = load_config().db_path
    assert in_files(path) > 0
    assert api.delete(f"/v1/sessions/{session}").json() == {"deleted": [session]}
    assert api.get("/v1/health").status_code == 200
    wait_until(lambda: in_files(path) == 0)


# a job's chats ---------------------------------------------------------------------------------


def job_with_chats(store: Store, *, delivered: int = 1, silent: int = 2):
    jobs = JobStore(store)
    job = jobs.add(name="Nattjobb", schedule="0 3 * * *", prompt="gjør det", deliver="silent")
    ids = []
    for i in range(delivered + silent):
        chat = store.create_job_session(
            job_id=job.id, title=job.name, model="m", cwd="", profile="default"
        )
        talk(store, chat.id, 2, WORD)
        run = jobs.start_run(job, chat.id)
        jobs.finish_run(run, OK, f"{WORD} svar", None, session_id=chat.id)
        if i < delivered:
            store.mark_delivered(chat.id)
        ids.append(chat.id)
    return jobs, job, ids


def test_kept_chats_of_a_deleted_job_can_be_found(store):
    jobs, job, (inbox, *silent) = job_with_chats(store)
    assert store.job_chat_counts() == {job.id: 3}
    assert store.left_job_chats() == ([], 0)  # its runs lead to them
    jobs.remove(job.id)
    chats, total = store.left_job_chats()
    assert [c.id for c in chats] == silent[::-1] and total == 2
    assert [c.title for c in chats] == ["Nattjobb"] * 2
    assert [c.id for c in store.inbox()] == [inbox]  # that one was in the lists all along
    assert store.left_job_chats(1)[1] == 2


def test_a_new_job_of_the_same_name_does_not_hide_them(store):
    jobs, job, (_, *silent) = job_with_chats(store)
    jobs.remove(job.id)
    assert jobs.add(name="Nattjobb", schedule="0 3 * * *", prompt="x").id == job.id
    assert {c.id for c in store.left_job_chats()[0]} == set(silent)


def test_a_deleted_chats_run_stays_without_its_words(store):
    jobs, job, ids = job_with_chats(store)
    store.delete_session(ids[1])
    runs = {r.session_id: r for r in jobs.runs(job.id)}
    assert runs[ids[1]].output == "" and runs[ids[1]].status == OK
    assert WORD in runs[ids[2]].output


def make_job(api, daemon) -> tuple[str, list[str], Path]:
    """A job in the daemon with three chats, made by another connection as a run would leave it."""
    path = load_config().db_path
    other = Store(path)
    _, job, ids = job_with_chats(other)
    other.close()
    answers = load_config().home / "jobs" / "output" / job.id
    answers.mkdir(parents=True)
    (answers / "one.md").write_text(WORD)
    return job.id, ids, answers


def test_deleting_a_job_keeps_its_chats_unless_asked(api, daemon):
    job, (inbox, *silent), answers = make_job(api, daemon)
    assert [j["chats"] for j in api.get("/v1/jobs").json()["jobs"]] == [3]
    assert api.get(f"/v1/jobs/{job}").json()["chats"] == 3
    assert api.get("/v1/job-chats").json() == {"chats": [], "total": 0}
    assert api.delete(f"/v1/jobs/{job}").json() == {"removed": job, "chats": 0}
    left = api.get("/v1/job-chats").json()
    assert [c["id"] for c in left["chats"]] == silent[::-1] and left["total"] == 2
    assert left["chats"][0]["job"] == job and answers.exists()
    # one by one, as any chat
    assert api.delete(f"/v1/sessions/{silent[0]}").status_code == 200
    assert api.get("/v1/job-chats").json()["total"] == 1
    assert api.get(f"/v1/sessions/{inbox}").status_code == 200


def test_deleting_a_job_with_its_chats(api, daemon):
    job, ids, answers = make_job(api, daemon)
    chat = new_session(api)
    assert api.delete(f"/v1/jobs/{job}?chats=1").json() == {"removed": job, "chats": 3}
    assert [api.get(f"/v1/sessions/{i}").status_code for i in ids] == [404] * 3
    assert api.get("/v1/jobs").json()["jobs"] == [] and not answers.exists()
    assert api.get(f"/v1/sessions/{chat}").status_code == 200
    wait_until(lambda: in_files(load_config().db_path) == 0)
    assert api.delete(f"/v1/jobs/{job}?chats=1").status_code == 404


def test_a_running_job_is_not_deleted_with_its_chats(api, daemon, monkeypatch):
    job, ids, _ = make_job(api, daemon)
    monkeypatch.setattr(Scheduler, "running", lambda self, job_id: True)
    assert api.delete(f"/v1/jobs/{job}?chats=1").status_code == 409
    assert api.get("/v1/jobs").json()["jobs"][0]["chats"] == 3


def test_the_terminal_lists_and_deletes_them(home, capsys):
    from gary.cli.jobs import jobs_command

    path = load_config().db_path
    store = Store(path)
    _, job, ids = job_with_chats(store)
    assert jobs_command(["remove", job.id]) == 0
    assert "gary jobs chats" in capsys.readouterr().out
    assert jobs_command(["chats"]) == 0
    listed = capsys.readouterr().out
    assert ids[1] in listed and ids[2] in listed and ids[0] not in listed
    _, job, more = job_with_chats(store)
    assert jobs_command(["remove", job.id, "--chats"]) == 0
    # a job of the same name: every chat with its name goes, also the ones kept before
    assert [store.get_session(i) for i in [*ids, *more]] == [None] * 6
    assert in_files(path) == 0
    assert jobs_command(["remove", "finnes-ikke", "--chats"]) == 1
    store.close()


def test_memories_are_not_touched(api, provider, monkeypatch):
    """Deleting a chat asks nothing of the memory engine: what was remembered from it stays."""
    touched: list[str] = []

    class Memory:
        def __getattr__(self, name):
            touched.append(name)
            raise AssertionError(name)

    delete = App._delete_session

    async def watched(self, session):
        kept, self.runtime.memory = self.runtime.memory, Memory()
        try:
            return await delete(self, session)
        finally:
            self.runtime.memory = kept

    monkeypatch.setattr(App, "_delete_session", watched)
    provider.turns = [text_turn("hei")]
    session = new_session(api)
    run_turn(api, session, "hei")
    assert api.delete(f"/v1/sessions/{session}").json() == {"deleted": [session]}
    assert touched == []
