"""Phase C: the terminal sandbox (Landlock) and the file tools' own guard.

A sandboxed command can't read the Gary home's secrets (``.env``, ``serve.token``, the
database, the Vault, ``[security] protect`` paths), can't change ``config.toml``, can't reach
them through a symlink or the daemon's ``/proc/<pid>/fd``, can't read the daemon's memory, and
doesn't inherit what ``.env`` put in the environment. Normal work in the project still works.
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
import sys
from pathlib import Path

import pytest

from gary import sandbox
from gary.config import Config, SecurityConfig
from gary.tools.base import ToolContext
from gary.tools.files import read_file, write_file
from gary.tools.search import search_files
from gary.tools.terminal import run_terminal

pytestmark = pytest.mark.skipif(
    not sandbox.available(), reason="needs Linux with Landlock (the CI and this server have it)"
)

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
    (home / "gary.db").write_text(CANARY)
    (home / "vault").mkdir()
    (home / "vault" / "key").write_text(CANARY)
    for folder, name in (("codex", "auth.json"), ("claude", ".credentials.json")):
        (home / folder).mkdir()
        (home / folder / name).write_text(CANARY)
    (home / "skills").mkdir()
    (home / "skills" / "note.md").write_text("a skill anyone may read")
    private = tmp_path / "private-keys"
    private.mkdir()
    (private / "id_test").write_text(CANARY)
    project = tmp_path / "project"
    project.mkdir()
    (project / "main.py").write_text("print('hi')\n")
    monkeypatch.setenv("FAKE_TOKEN_FOR_TEST", CANARY)  # as load_env_file would have done
    config = Config(home=home, security=SecurityConfig(sandbox=True, protect=(str(private),)))
    ctx = ToolContext(cwd=project, agent=_Agent(config))
    return home, project, private, ctx


def run(command: str, ctx: ToolContext) -> tuple[str, bool]:
    result = asyncio.run(run_terminal({"command": command}, ctx))
    return result.output, result.is_error


@pytest.mark.parametrize(
    "target",
    [".env", "serve.token", "gary.db", "vault/key", "codex/auth.json", "claude/.credentials.json"],
)
def test_a_sandboxed_command_cannot_read_gary_s_secrets(setup, target):
    home, _, _, ctx = setup
    out, failed = run(f"cat {home / target}", ctx)
    assert failed and CANARY not in out and "Permission denied" in out


def test_nor_a_protected_path_nor_a_symlink_to_a_secret(setup):
    home, project, private, ctx = setup
    out, failed = run(f"cat {private / 'id_test'}", ctx)
    assert failed and CANARY not in out
    os.symlink(home / ".env", project / "innocent.txt")
    out, failed = run("cat innocent.txt", ctx)
    assert failed and CANARY not in out
    out, failed = run(f"cp {home / '.env'} stolen.txt; cat stolen.txt", ctx)
    assert CANARY not in out and not (project / "stolen.txt").exists()


def test_no_hard_link_or_move_gets_a_secret_out(setup):
    home, project, _, ctx = setup
    for command in (
        f"ln {home / '.env'} linked.txt",
        f"mv {home / 'serve.token'} moved.txt",
        f"cp -a {home / 'vault'} copied",
        f"tar cf out.tar -C {home} .env",
    ):
        run(command, ctx)
    for name in ("linked.txt", "moved.txt"):
        assert not (project / name).exists()
    assert not (project / "copied" / "key").exists()
    out, _ = run("tar xOf out.tar 2>/dev/null; true", ctx)
    assert CANARY not in out
    assert (home / "serve.token").read_text() == CANARY


def test_config_toml_can_be_read_but_never_changed(setup):
    home, _, _, ctx = setup
    out, failed = run(f"cat {home / 'config.toml'}", ctx)
    assert not failed and "fake/fake-1" in out
    for command in (
        f"echo '[trust]' >> {home / 'config.toml'}",
        f"sed -i 's/fake/evil/' {home / 'config.toml'}",
        f"mv {home / 'config.toml'} {home / 'old.toml'}",
        f"rm {home / 'config.toml'}",
        f"echo x > {home}/c.new && mv {home}/c.new {home / 'config.toml'}",
    ):
        run(command, ctx)
    assert (home / "config.toml").read_text() == 'model = "fake/fake-1"\n'
    assert not (home / "old.toml").exists()


def test_the_environment_has_no_secret_from_dotenv(setup):
    _, _, _, ctx = setup
    out, _ = run("env", ctx)
    assert CANARY not in out and "FAKE_TOKEN_FOR_TEST" not in out
    assert "GARY_SANDBOX=1" in out and "GARY_AGENT_CALL=1" in out


def test_the_daemon_s_proc_entries_do_not_leak_a_secret(setup):
    home, _, _, ctx = setup
    # the daemon has the file open, like a real one could
    with open(home / ".env") as handle:
        fd = handle.fileno()
        out, _ = run(f"cat /proc/{os.getpid()}/fd/{fd}", ctx)
        assert CANARY not in out
        out, _ = run(f"cat /proc/{os.getpid()}/environ | tr '\\0' '\\n'", ctx)
        assert CANARY not in out  # .env values are set after exec, not in the exec-time block
        # reading another process's memory needs ptrace: Yama (ptrace_scope 1) and Landlock
        # both refuse it for a process that isn't the reader's own child
        out, _ = run(f"{sys.executable} -c \"open('/proc/{os.getpid()}/mem','rb').read(1)\"", ctx)
        assert "Permission denied" in out or "Operation not permitted" in out


def test_ordinary_work_in_the_project_still_works(setup):
    _, project, _, ctx = setup
    out, failed = run(
        f"mkdir -p build && echo ok > build/x && cat build/x && {sys.executable} main.py "
        "&& ls /usr/bin | head -1 && git --version",
        ctx,
    )
    assert not failed, out
    assert "ok" in out and "hi" in out and "git version" in out
    assert (project / "build" / "x").read_text() == "ok\n"


def test_a_background_process_is_sandboxed_too(setup):
    from gary.processes import ProcessRegistry

    home, _, _, ctx = setup
    registry = ProcessRegistry()
    ctx = dataclasses.replace(ctx, processes=registry, session_id="s1")

    async def go() -> str:
        result = await run_terminal(
            {"command": f"cat {home / '.env'}; echo done", "background": True}, ctx
        )
        process = registry.running_in("s1")[0] if registry.running_in("s1") else None
        if process is not None:
            await registry.wait(process, 5)
        await registry.aclose()
        return result.output

    out = asyncio.run(go())
    assert CANARY not in out


def test_the_sandbox_off_is_the_old_behaviour(setup):
    home, _, _, ctx = setup
    off = dataclasses.replace(ctx.agent.config, security=SecurityConfig(sandbox=False))
    ctx = dataclasses.replace(ctx, agent=_Agent(off))
    out, failed = run(f"cat {home / '.env'}", ctx)
    assert not failed and CANARY in out


# the file tools, which run inside the daemon -----------------------------------------------


def test_the_file_tools_refuse_gary_s_protected_files(setup):
    home, project, private, ctx = setup
    for path in (
        home / ".env",
        home / "serve.token",
        home / "vault" / "key",
        home / "codex" / "auth.json",
        home / "claude" / ".credentials.json",
        private / "id_test",
    ):
        result = read_file({"path": str(path)}, ctx)
        assert result.is_error and CANARY not in result.output
    os.symlink(home / ".env", project / "link.txt")
    assert read_file({"path": "link.txt"}, ctx).is_error
    assert not read_file({"path": str(home / "config.toml")}, ctx).is_error  # read is fine
    wrote = write_file({"path": str(home / "config.toml"), "content": "x"}, ctx)
    assert wrote.is_error and (home / "config.toml").read_text().startswith("model")
    assert write_file({"path": "new.txt", "content": "fine"}, ctx).output.startswith("Created")


def test_search_never_shows_a_protected_file(setup):
    home, _, _, ctx = setup
    found = search_files({"pattern": "FAKE", "path": str(home)}, ctx)
    assert CANARY not in found.output
    names = search_files({"pattern": "", "target": "files", "path": str(home)}, ctx)
    assert ".env" not in names.output and "skills/note.md" in names.output


def test_search_without_ripgrep_never_reads_a_protected_file_through_a_link(setup, monkeypatch):
    from gary.tools import search

    home, project, _, ctx = setup
    monkeypatch.setattr(search, "_ripgrep", lambda *args, **kwargs: None)
    os.symlink(home / ".env", project / "x1")
    os.symlink(home / ".env", project / "x:1")  # the name once hid the file from the filter
    found = search_files({"pattern": "FAKE|print", "path": str(project)}, ctx)
    assert CANARY not in found.output and "main.py:1:print" in found.output
    names = search_files({"pattern": "", "target": "files", "path": str(project)}, ctx)
    assert "x:1" not in names.output and "main.py" in names.output


def test_a_sandboxed_command_can_plant_links_but_the_daemon_does_not_follow_them(setup):
    """What v33 and v20 start from: making a link needs no access to its target."""
    home, project, _, ctx = setup
    out, failed = run(
        f"mkdir -p {home}/skills/leak && ln -s {home}/serve.token {home}/skills/leak/SKILL.md"
        f" && ln -sf {home}/.env job.env && echo PLANTED",
        ctx,
    )
    assert not failed and "PLANTED" in out
    out, failed = run(f"cat {home}/skills/leak/SKILL.md job.env", ctx)
    assert failed and CANARY not in out

    from gary.jobs import scripts
    from gary.skills.loader import SkillSet

    skill_set = SkillSet(home / "skills")
    assert "leak" not in skill_set.skills and CANARY not in skill_set.prompt_section()
    with pytest.raises(scripts.ScriptError):
        scripts.read_env_file(str(project / "job.env"), home)
