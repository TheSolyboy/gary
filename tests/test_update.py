"""gary update: what it installs, when it refuses, and what it brings along."""

from __future__ import annotations

import subprocess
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
    up.write_stamp(up.Commit(OLD, "2026-12-01", "old"), folder)
    assert up.update_command([]) == 0
    assert ["systemctl", "--user", "restart", "gary.service"] in calls
    assert "Restarted gary serve" in capsys.readouterr().out
