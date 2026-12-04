"""The file tools' own guard (gary.sandbox.refuse), which holds on every platform: these tests
need no Landlock. The sandboxed-command side of the same rules is in test_sandbox.py."""

from __future__ import annotations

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
