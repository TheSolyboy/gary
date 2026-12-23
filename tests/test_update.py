"""gary update: what it installs, when it refuses, and what it brings along."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from gary.cli import update as up

NEW = up.Commit(sha="b" * 40, date="2026-12-03", subject="feat: something new")
OLD = "a" * 40


def receipt(extras=None, withs=None, directory=None):
    gary = {"name": "gary-agent"}
    if extras:
        gary["extras"] = extras
    if directory:
        gary["directory"] = directory
    return {"tool": {"requirements": [gary, *(withs or [])]}}


def test_install_args_keep_extras_and_with_packages():
    args = up.install_args(
        receipt(extras=["push"], withs=[{"name": "h2", "specifier": ">=4.1,<5"}]),
        "https://x/archive/b.tar.gz",
    )
    assert args[:5] == ["tool", "install", "--quiet", "--force", "--reinstall-package"]
    assert "gary-agent[push] @ https://x/archive/b.tar.gz" in args
    assert args[-2:] == ["--with", "h2>=4.1,<5"]


def test_install_args_without_extras_install_the_archive_itself():
    args = up.install_args(receipt(), "https://x/archive/b.tar.gz")
    assert "https://x/archive/b.tar.gz" in args and "--with" not in args


def test_a_checkout_install_is_recognised():
    assert up.local_checkout(receipt(directory="/src/gary")) == "/src/gary"
    assert up.local_checkout(receipt()) is None


def test_the_stamp_round_trips_and_shows_in_the_version(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(up, "tool_dir", lambda: tmp_path)
    assert up.installed_commit() is None and up.version_note() == ""
    up.write_stamp(NEW)
    assert up.installed_commit()["commit"] == NEW.sha
    assert up.version_note() == " (bbbbbbb, 2026-12-03)"


@pytest.fixture
def world(tmp_path: Path, monkeypatch):
    """A tool dir with a receipt, GitHub answering NEW, and no real installs or restarts."""
    (tmp_path / "uv-receipt.toml").write_text('[tool]\nrequirements = [{ name = "gary-agent" }]\n')
    monkeypatch.setattr(up, "tool_dir", lambda: tmp_path)
    monkeypatch.setattr(up, "latest", lambda ref="main": NEW)
    monkeypatch.setattr(up, "changes", lambda old, new: ([NEW], ["gary/cli/chat.py"]))
    monkeypatch.setattr(up, "find_uv", lambda: "uv")
    monkeypatch.setattr(up, "service_kind", lambda: None)
    monkeypatch.delenv(up.SESSION_MARK, raising=False)
    calls: list[list[str]] = []

    def run(cmd, **kwargs):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(up.subprocess, "run", run)
    monkeypatch.setenv("GARY_HOME", str(tmp_path / "home"))
    return tmp_path, calls


def test_up_to_date_does_nothing(world, capsys):
    folder, calls = world
    up.write_stamp(NEW, folder)
    assert up.update_command([]) == 0
    assert "up to date" in capsys.readouterr().out and calls == []


def test_check_only_tells(world, capsys):
    folder, calls = world
    up.write_stamp(up.Commit(OLD, "2026-12-01", "old"), folder)
    assert up.update_command(["--check"]) == 0
    assert "A newer Gary is out: bbbbbbb" in capsys.readouterr().out and calls == []


def test_an_update_installs_the_exact_commit_and_stamps_it(world, capsys):
    folder, calls = world
    up.write_stamp(up.Commit(OLD, "2026-12-01", "old"), folder)
    assert up.update_command([]) == 0
    install = calls[0]
    assert (
        install[0] == "uv" and f"https://github.com/{up.REPO}/archive/{NEW.sha}.tar.gz" in install
    )
    assert up.installed_commit(folder)["commit"] == NEW.sha
    out = capsys.readouterr().out
    assert "from aaaaaaa to bbbbbbb (1 changes)" in out
    # the memory engine did not change and is not installed: left alone
    assert not any("memory" in c for c in calls)


def test_it_refuses_inside_a_gary_chat_and_for_a_checkout(world, monkeypatch, capsys):
    folder, calls = world
    monkeypatch.setenv(up.SESSION_MARK, "s1")
    assert up.update_command([]) == 1
    assert "not through Gary" in capsys.readouterr().err
    monkeypatch.delenv(up.SESSION_MARK)
    (folder / "uv-receipt.toml").write_text(
        '[tool]\nrequirements = [{ name = "gary-agent", directory = "/src/gary" }]\n'
    )
    assert up.update_command([]) == 1
    assert "checkout in /src/gary" in capsys.readouterr().err
    assert calls == []


def test_a_running_service_is_restarted(world, monkeypatch, capsys):
    folder, calls = world
    monkeypatch.setattr(up, "service_kind", lambda: "systemd")
    asked: list[str] = []
    # never a real gary serve, which a developer's machine may have on the usual port
    monkeypatch.setattr(up, "answers", lambda url: not asked.append(url))
    monkeypatch.setattr(up, "HEALTH_STEADY", 0.0)
    monkeypatch.setattr(up.time, "sleep", lambda seconds: None)
    up.write_stamp(up.Commit(OLD, "2026-12-01", "old"), folder)
    assert up.update_command([]) == 0
    assert asked and ["systemctl", "--user", "restart", "gary.service"] in calls
    assert "Restarted gary serve" in capsys.readouterr().out


# the backup and the way back ---------------------------------------------------------------


def make_home(home: Path) -> sqlite3.Connection:
    """A Gary home with a config and a database in WAL mode, a row in it not yet checkpointed,
    and the writer still open: what a running gary serve leaves."""
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text('model = "fake/old"\n', encoding="utf-8")
    db = sqlite3.connect(home / "gary.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA wal_autocheckpoint=0")
    db.execute("CREATE TABLE notes (text TEXT)")
    db.execute("INSERT INTO notes VALUES ('before the update')")
    db.commit()
    return db


def rows(path: Path, table: str = "notes") -> list[str]:
    db = sqlite3.connect(path)
    try:
        return [r[0] for r in db.execute(f"SELECT text FROM {table}")]
    finally:
        db.close()


def tables(path: Path) -> set[str]:
    db = sqlite3.connect(path)
    try:
        return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        db.close()


def test_the_backup_copies_a_live_database_and_keeps_the_last_few(tmp_path: Path):
    home = tmp_path / "home"
    writer = make_home(home)
    try:
        # the row is still only in the WAL: a copy of gary.db alone would not have it
        assert (home / "gary.db-wal").stat().st_size > 0
        folder = up.backup_home(home, OLD, NEW.sha, old_date="2026-12-01", now=1_000_000)
        assert rows(folder / "gary.db") == ["before the update"]
        assert (folder / "config.toml").read_text(encoding="utf-8") == 'model = "fake/old"\n'
        note = json.loads((folder / up.BACKUP_NOTE).read_text(encoding="utf-8"))
        assert note["from"] == OLD and note["to"] == NEW.sha and note["date"] == "2026-12-01"
        assert folder.parent == home / up.BACKUPS and folder.name.endswith("-aaaaaaa")
        for hour in range(1, 6):
            up.backup_home(home, OLD, NEW.sha, now=1_000_000 + hour * 3600)
    finally:
        writer.close()
    kept = up.backups(home)
    assert len(kept) == up.KEEP_BACKUPS == 3
    assert folder not in kept  # the oldest went first
    assert kept == sorted(kept)


def test_two_backups_in_one_second_do_not_overwrite_each_other(tmp_path: Path):
    home = tmp_path / "home"
    make_home(home).close()
    first = up.backup_home(home, OLD, NEW.sha, now=1_000_000)
    second = up.backup_home(home, OLD, NEW.sha, now=1_000_000)
    assert first != second and first.is_dir() and second.is_dir()


def test_serve_url_reads_serve_from_the_config(tmp_path: Path):
    assert up.serve_url(tmp_path) == "http://127.0.0.1:7317"
    (tmp_path / "config.toml").write_text('[serve]\nhost = "0.0.0.0"\nport = 7731\n')
    assert up.serve_url(tmp_path) == "http://127.0.0.1:7731"
    (tmp_path / "config.toml").write_text("not toml [")
    assert up.serve_url(tmp_path) == "http://127.0.0.1:7317"


def test_wait_healthy_waits_for_an_answer_that_holds(monkeypatch):
    class Health(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = json.dumps({"status": "ok", "api": 34}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        assert up.answers(url)
        assert up.wait_healthy(url, wait=5, steady=0.1)
    finally:
        server.shutdown()
        server.server_close()
    assert not up.answers(url)
    assert not up.wait_healthy(url, wait=0.5, steady=0.1)


@pytest.fixture
def serving(world, monkeypatch):
    """The world with gary serve as a systemd service, a home with a config and a database, and
    a new Gary whose start migrates the database and rewrites the config."""
    folder, calls = world
    home = folder / "home"
    make_home(home).close()
    up.write_stamp(up.Commit(OLD, "2026-12-01", "old"), folder)
    monkeypatch.setattr(up, "service_kind", lambda: "systemd")
    plain = up.subprocess.run

    def run(cmd, **kwargs):
        done = plain(cmd, **kwargs)
        if list(cmd) == ["systemctl", "--user", "restart", "gary.service"]:
            # the new version starts: it migrates the database and rewrites its config
            db = sqlite3.connect(home / "gary.db")
            db.execute("CREATE TABLE migrated (n INTEGER)")
            db.commit()
            db.close()
            (home / "config.toml").write_text('model = "fake/new"\n', encoding="utf-8")
        return done

    monkeypatch.setattr(up.subprocess, "run", run)
    return folder, home, calls


def test_an_update_backs_up_before_it_installs_and_says_where(serving, monkeypatch, capsys):
    folder, home, calls = serving
    order: list[str] = []
    backup = up.backup_home

    def recorded(*args, **kwargs):
        order.append(f"backup after {len(calls)} calls")
        return backup(*args, **kwargs)

    monkeypatch.setattr(up, "backup_home", recorded)
    monkeypatch.setattr(up, "wait_healthy", lambda url, **kw: True)
    assert up.update_command([]) == 0
    assert order == ["backup after 0 calls"]  # before uv ran
    (kept,) = up.backups(home)
    out = capsys.readouterr().out
    assert f"Backed up config.toml and gary.db to {kept}" in out
    assert "Restarted gary serve." in out
    # the new Gary answered: it stays, migrated database and all
    assert up.installed_commit(folder)["commit"] == NEW.sha
    assert "migrated" in tables(home / "gary.db")
    assert ["systemctl", "--user", "stop", "gary.service"] not in calls


def test_a_new_gary_that_does_not_answer_is_rolled_back(serving, monkeypatch, capsys):
    folder, home, calls = serving
    asked: list[str] = []
    answers = iter([False, True])  # the new one does not answer; the old one again does

    def healthy(url, **kwargs):
        asked.append(url)
        return next(answers)

    monkeypatch.setattr(up, "wait_healthy", healthy)
    assert up.update_command([]) == 1

    assert asked == ["http://127.0.0.1:7317"] * 2
    installs = [c for c in calls if c[:3] == ["uv", "tool", "install"]]
    assert [next(a for a in c if "archive" in a) for c in installs] == [
        f"https://github.com/{up.REPO}/archive/{NEW.sha}.tar.gz",
        f"https://github.com/{up.REPO}/archive/{OLD}.tar.gz",
    ]
    service = [c for c in calls if c[0] == "systemctl"]
    assert service == [
        ["systemctl", "--user", "restart", "gary.service"],
        ["systemctl", "--user", "stop", "gary.service"],
        ["systemctl", "--user", "start", "gary.service"],
    ]
    # the old commit, config and database are back
    assert up.installed_commit(folder)["commit"] == OLD
    assert up.installed_commit(folder)["date"] == "2026-12-01"
    assert (home / "config.toml").read_text(encoding="utf-8") == 'model = "fake/old"\n'
    assert "migrated" not in tables(home / "gary.db")
    assert rows(home / "gary.db") == ["before the update"]
    captured = capsys.readouterr()
    (kept,) = up.backups(home)
    assert "did not answer after the restart" in captured.err
    assert f"Gary aaaaaaa is back and answers. The backup stays in {kept}" in captured.out


def test_when_the_old_gary_does_not_answer_either_it_says_so(serving, monkeypatch, capsys):
    folder, home, calls = serving
    monkeypatch.setattr(up, "wait_healthy", lambda url, **kw: False)
    assert up.update_command([]) == 1
    (kept,) = up.backups(home)
    err = capsys.readouterr().err
    assert "does not answer after putting the old Gary back either" in err and str(kept) in err
    assert up.installed_commit(folder)["commit"] == OLD


def test_a_failed_backup_changes_nothing(serving, monkeypatch, capsys):
    folder, home, calls = serving

    def broken(source, target):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(up, "_copy_db", broken)
    assert up.update_command([]) == 1
    assert "Could not back up" in capsys.readouterr().err
    assert calls == [] and up.backups(home) == []
    assert up.installed_commit(folder)["commit"] == OLD


def test_rollback_by_hand_puts_the_newest_backup_back(serving, monkeypatch, capsys):
    folder, home, calls = serving
    monkeypatch.setattr(up, "service_kind", lambda: None)
    assert up.update_command(["--rollback"]) == 1  # nothing to put back yet
    assert "There is no update backup" in capsys.readouterr().err
    up.backup_home(home, OLD, NEW.sha, old_date="2026-12-01", now=1_000_000)
    # the update went on without a service: the new Gary was installed and migrated by hand
    up.write_stamp(NEW, folder)
    (home / "config.toml").write_text('model = "fake/new"\n', encoding="utf-8")
    assert up.update_command(["--rollback"]) == 0
    assert up.installed_commit(folder)["commit"] == OLD
    assert (home / "config.toml").read_text(encoding="utf-8") == 'model = "fake/old"\n'
    assert any(f"archive/{OLD}.tar.gz" in " ".join(c) for c in calls)
    assert "If gary serve is running, restart it." in capsys.readouterr().out


def test_a_restart_that_fails_is_rolled_back_too(serving, monkeypatch, capsys):
    folder, home, calls = serving

    def refused(kind):
        raise up.UpdateError("Could not restart gary serve: unit failed")

    monkeypatch.setattr(up, "restart_service", refused)
    monkeypatch.setattr(up, "wait_healthy", lambda url, **kw: True)  # the old one answers
    assert up.update_command([]) == 1
    assert "unit failed" in capsys.readouterr().err
    assert up.installed_commit(folder)["commit"] == OLD
