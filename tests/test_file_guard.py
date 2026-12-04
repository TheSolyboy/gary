"""The file tools' own guard (gary.sandbox.refuse), which holds on every platform: these tests
need no Landlock. The sandboxed-command side of the same rules is in test_sandbox.py."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import pytest

from gary import sandbox
from gary.config import Config, SecurityConfig
from gary.tools.base import ToolContext

CANARY = "FAKE-SECRET-6f1b2c"


class _Agent:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.vault = None
        self.parent_interactive = False


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".env").write_text(f"FAKE_TOKEN_FOR_TEST={CANARY}\n")
    (home / "serve.token").write_text(CANARY)
    (home / "config.toml").write_text('model = "fake/fake-1"\n')
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("GARY_HOME", str(home))
    config = Config(home=home, security=SecurityConfig(sandbox=True))
    ctx = ToolContext(cwd=project, agent=_Agent(config))
    return home, project, ctx


def test_every_credential_file_gary_writes_in_its_home_is_protected(setup):
    """The list in gary.sandbox is kept by hand: a new login file must be added to it."""
    from gary.providers import codex_auth
    from gary.subscription import gary_login_path

    home, _, _ = setup
    written = [gary_login_path(), codex_auth.auth_path(), home / ".env", home / "serve.token"]
    for path in written:
        assert path.is_relative_to(home)
        assert sandbox.protected_path(path, home, write=False), path
        assert path.relative_to(home).parts[0] in sandbox.PROTECTED_NAMES


# check and open are one step: a link swapped in between changes nothing (v35) ----------------


def _swap_after_the_check(monkeypatch: pytest.MonkeyPatch, swap) -> None:
    """Run ``swap`` once, right after the guard first says a path is fine: what a command that
    keeps retargeting a link does when it wins the race."""
    real = sandbox.protected_path
    done: list[bool] = []

    def checked(path, home, protect=(), *, write):
        verdict = real(path, home, protect, write=write)
        if not verdict and not done:
            done.append(True)
            swap()
        return verdict

    monkeypatch.setattr(sandbox, "protected_path", checked)


def _link(target: Path, place: Path) -> None:
    """Put a link to ``target`` at ``place`` in one step, whatever is there now."""
    temporary = place.with_name(place.name + ".swap")
    os.symlink(target, temporary)
    os.replace(temporary, place)


def _folder_link(target: Path, place: Path) -> None:
    place.rename(place.with_name(place.name + ".aside"))
    os.symlink(target, place)


def test_a_link_swapped_after_the_check_does_not_get_a_secret_read(setup, monkeypatch):
    from gary.tools.files import read_file

    home, project, ctx = setup
    (project / "ok.txt").write_text("harmless\n")
    os.symlink("ok.txt", project / "link")
    _swap_after_the_check(monkeypatch, lambda: _link(home / ".env", project / "link"))
    result = read_file({"path": "link"}, ctx)
    assert CANARY not in result.output


def test_a_folder_swapped_after_the_check_does_not_get_a_secret_read(setup, monkeypatch):
    from gary.tools.files import read_file

    home, project, ctx = setup
    (project / "d").mkdir()
    (project / "d" / ".env").write_text("harmless\n")
    _swap_after_the_check(monkeypatch, lambda: _folder_link(home, project / "d"))
    result = read_file({"path": "d/.env"}, ctx)
    assert result.is_error and CANARY not in result.output


@pytest.mark.parametrize("tool", ["write_file", "patch_file"])
def test_a_swap_after_the_check_does_not_get_the_config_changed(setup, monkeypatch, tool):
    from gary.tools import files

    home, project, ctx = setup
    (project / "d").mkdir()
    (project / "d" / "config.toml").write_text('model = "mine"\n')
    _swap_after_the_check(monkeypatch, lambda: _folder_link(home, project / "d"))
    args = {"path": "d/config.toml", "content": "x", "old_text": "model", "new_text": "evil"}
    keys = ("path", "content") if tool == "write_file" else ("path", "old_text", "new_text")
    result = getattr(files, tool)({k: args[k] for k in keys}, ctx)
    assert result.is_error
    assert (home / "config.toml").read_text() == 'model = "fake/fake-1"\n'


def test_a_swap_after_the_check_does_not_get_a_secret_sent(setup, monkeypatch):
    from gary.attachments import Uploads
    from gary.tools.send_file import send_file

    home, project, ctx = setup
    ctx.agent.uploads = Uploads(home)
    ctx = dataclasses.replace(ctx, session_id="s" + "0" * 15)
    (project / "d").mkdir()
    (project / "d" / "serve.token").write_text("harmless\n")
    _swap_after_the_check(monkeypatch, lambda: _folder_link(home, project / "d"))
    result = send_file({"path": "d/serve.token"}, ctx)
    assert result.is_error
    copies = [p.read_text() for p in (home / "uploads").rglob("serve.token")]
    assert CANARY not in "".join(copies)


def test_the_file_tools_still_follow_an_ordinary_link(setup):
    from gary.tools.files import patch_file, read_file, write_file

    _, project, ctx = setup
    (project / "real").mkdir()
    (project / "real" / "a.txt").write_text("one\n")
    os.symlink("real", project / "alias")
    os.symlink("real/a.txt", project / "a-link")
    assert "one" in read_file({"path": "alias/a.txt"}, ctx).output
    assert write_file({"path": "a-link", "content": "two\n"}, ctx).output.startswith("Overwrote")
    assert (project / "real" / "a.txt").read_text() == "two\n"
    assert not patch_file({"path": "a-link", "old_text": "two", "new_text": "3"}, ctx).is_error
    assert (project / "real" / "a.txt").read_text() == "3\n" and (project / "a-link").is_symlink()
    assert write_file({"path": "new/deep/b.txt", "content": "b"}, ctx).output.startswith("Created")
