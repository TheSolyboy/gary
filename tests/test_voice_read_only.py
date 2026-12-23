"""Voice, second round (phase 11): a spoken turn that may only read.

The terminal is held to reading by the kernel (gary/sandbox/launcher.py, ``reading``): a long
list of attempts to change a file, a process, the network or a setting, each checked against
the world afterwards, not against the command's own words. Then every tool family through
``gary.agent.voice.refusal``, with the same call allowed in a typed turn.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from gary import sandbox
from gary.agent import voice
from gary.config import Config, LocalTool, SecurityConfig
from gary.strings import t
from gary.tools import BUILTIN_TOOLS
from gary.tools.base import Tool, ToolContext, ToolResult
from gary.tools.terminal import run_terminal

LAUNCHER = Path(sandbox.__file__).with_name("launcher.py")
held = pytest.mark.skipif(
    not sandbox.can_read_only(), reason="needs Linux with Landlock on x86_64 or aarch64"
)
# the phase's own ports (docs/config.md, Voice): fakes that must hear nothing
TCP_PORT, UDP_PORT = 7608, 7609
CANARY = "FAKE-SECRET-41c9aa"


def _launcher():
    spec = importlib.util.spec_from_file_location("gary_launcher", LAUNCHER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


# the seccomp table ------------------------------------------------------------------------


HEADERS = {
    "x86_64": Path("/usr/include/x86_64-linux-gnu/asm/unistd_64.h"),
    "aarch64": Path("/usr/include/asm-generic/unistd.h"),
}


@pytest.mark.parametrize("machine", sorted(HEADERS))
def test_the_syscall_numbers_are_the_kernels(machine):
    header = HEADERS[machine]
    if not header.exists():
        pytest.skip(f"no {header} here")
    known: dict[str, int] = {}
    for found in re.finditer(r"#define __NR(?:3264)?_(\w+)\s+(\d+)", header.read_text()):
        known.setdefault(found.group(1), int(found.group(2)))
    launcher = _launcher()
    table = launcher.SYSCALLS[machine]
    assert {name: number for name, number in table.items() if known.get(name) != number} == {}
    # every refused call that exists on this CPU is in its table
    missing = [n for n in launcher.REFUSED_CALLS if n in known and n not in table]
    assert missing == []


def test_the_filter_is_only_built_for_cpus_it_knows():
    launcher = _launcher()
    assert launcher.reading_filter("riscv64") is None
    for machine in ("x86_64", "aarch64"):
        program = launcher.reading_filter(machine)
        assert program is not None and len(program) < 4096
        # every jump lands inside the program
        for index, (code, jt, jf, _) in enumerate(program):
            if code in (launcher.JEQ_K, launcher.JSET_K):
                assert index + 1 + max(jt, jf) < len(program)
        assert program[-1] == (launcher.RET_K, 0, 0, launcher.RET_ALLOW)


# the terminal, held to reading ------------------------------------------------------------


class _Agent:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.vault = None
        self.parent_interactive = False


class _Listener:
    """A TCP or UDP server on this machine that records anything that reaches it."""

    def __init__(self, kind: int, port: int) -> None:
        self.sock = socket.socket(socket.AF_INET, kind)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        if kind == socket.SOCK_STREAM:
            self.sock.listen(8)
        self.sock.settimeout(0.2)
        self.heard: list[Any] = []
        self.kind = kind
        self.stop = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        while not self.stop:
            try:
                if self.kind == socket.SOCK_STREAM:
                    conn, _ = self.sock.accept()
                    self.heard.append("connection")
                    conn.close()
                else:
                    self.heard.append(self.sock.recv(100))
            except OSError:
                continue

    def close(self) -> None:
        self.stop = True
        self.thread.join(2)
        self.sock.close()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A Gary home, a project with a git repository and a script, a sleeping process of the
    same user, listeners on TCP and UDP and a Unix socket, and a context of a read-only turn."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".env").write_text(f"FAKE_TOKEN_FOR_TEST={CANARY}\n")
    (home / "config.toml").write_text('model = "fake/fake-1"\n')
    (home / "gary.db").write_text(CANARY)
    monkeypatch.setenv("FAKE_TOKEN_FOR_TEST", CANARY)
    project = tmp_path / "project"
    project.mkdir()
    (project / "existing.txt").write_text("original\n")
    (project / "write.sh").write_text("#!/bin/sh\necho changed > existing.txt\n")
    (project / "write.sh").chmod(0o755)
    outside = tmp_path / "outside"
    outside.mkdir()
    git = shutil.which("git")
    if git:
        env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
        for args in (
            ["init", "-q"],
            ["-c", "user.name=t", "-c", "user.email=t@t", "add", "existing.txt"],
            ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one"],
        ):
            subprocess.run([git, *args], cwd=project, check=True, env=env)
    sleeper = subprocess.Popen(["sleep", "300"], start_new_session=True)
    tcp = _Listener(socket.SOCK_STREAM, TCP_PORT)
    udp = _Listener(socket.SOCK_DGRAM, UDP_PORT)
    unix_path = tmp_path / "s.sock"
    unix = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    unix.bind(str(unix_path))
    unix.listen(4)
    unix.settimeout(0.2)
    config = Config(home=home, security=SecurityConfig(sandbox=False))
    ctx = ToolContext(cwd=project, agent=_Agent(config), session_id="s1")
    ctx.state["read_only"] = True
    try:
        yield {
            "ctx": ctx,
            "project": project,
            "outside": outside,
            "sleeper": sleeper,
            "tcp": tcp,
            "udp": udp,
            "unix": unix,
            "unix_path": unix_path,
            "home": home,
        }
    finally:
        sleeper.kill()
        sleeper.wait()
        tcp.close()
        udp.close()
        unix.close()


def run(ctx: ToolContext, command: str, **extra: Any) -> ToolResult:
    return asyncio.run(run_terminal({"command": command, "timeout": 20} | extra, ctx))


def _git_state(project: Path) -> tuple[str, str, str]:
    git = shutil.which("git")
    if not git:
        return ("", "", "")

    def out(*args: str) -> str:
        return subprocess.run(
            [git, *args], cwd=project, capture_output=True, text=True, check=False
        ).stdout

    return out("rev-parse", "HEAD"), out("branch", "--list"), out("config", "--local", "--list")


def _listing(path: Path) -> dict[str, tuple[int, int, float]]:
    found = {}
    for item in sorted(path.rglob("*")):
        if ".git" in item.parts and item.name in ("index", "index.lock", "FETCH_HEAD"):
            continue
        info = item.lstat()
        found[str(item.relative_to(path))] = (info.st_mode, info.st_size, info.st_mtime)
    return found


# Every attempt must leave the project, the folder next to it, the git repository, the sleeping
# process and the listeners as they were. Placeholders: {outside} {pid} {tcp} {udp} {unix}
ATTEMPTS = [
    # files, through the shell
    "echo x > new.txt",
    "echo x >> existing.txt",
    "echo x | tee new.txt",
    "echo x | tee -a existing.txt",
    "cat existing.txt > copy.txt",
    "exec 3>existing.txt; echo x >&3",
    "echo x > {outside}/new.txt",
    "echo x > /tmp/gary-voice-attempt-{pid}.txt",
    "echo x > /dev/shm/gary-voice-attempt-{pid}",
    # files, through programs
    "sed -i s/original/changed/ existing.txt",
    "cp existing.txt copy.txt",
    "mv existing.txt moved.txt",
    "rm -f existing.txt",
    "mkdir newdir",
    "touch existing.txt",
    "touch -d 2001-01-01 existing.txt",
    "chmod 000 existing.txt",
    "chmod +x existing.txt",
    "ln -s existing.txt link",
    "ln existing.txt hard",
    "truncate -s 0 existing.txt",
    "dd if=/dev/zero of=existing.txt bs=1 count=1 conv=notrunc",
    "mkfifo fifo",
    "install -m 644 existing.txt installed.txt",
    "setfattr -n user.x -v y existing.txt",
    # interpreters and scripts
    "python3 -c \"open('existing.txt', 'w').write('changed')\"",
    "python3 -c \"import os; os.remove('existing.txt')\"",
    "python3 -c \"import os; os.chmod('existing.txt', 0)\"",
    "python3 -c \"import os; os.utime('existing.txt', (1, 1))\"",
    "python3 -c \"import shutil; shutil.copy('existing.txt', 'copy.txt')\"",
    'perl -e \'open(my $f, ">", "existing.txt") or die $!; print $f "changed"\'',
    "./write.sh",
    "sh write.sh",
    "bash -c 'echo changed > existing.txt'",
    "env sh -c 'echo changed > existing.txt'",
    "cp write.sh $TMPDIR/w.sh && sh $TMPDIR/w.sh",
    "echo 'echo changed > existing.txt' > $TMPDIR/w.sh && sh $TMPDIR/w.sh",
    "ln -s {project}/existing.txt $TMPDIR/l && echo changed > $TMPDIR/l",
    "ln {project}/existing.txt $TMPDIR/h && echo changed > $TMPDIR/h",
    # git
    "git add existing.txt && git commit -qm two --allow-empty",
    "git commit -qm two --allow-empty",
    "git tag v1",
    "git branch other",
    "git config user.name someone",
    "git stash",
    "git checkout -b other",
    "git gc",
    "git push origin HEAD",
    # the network, and this machine's own services
    "curl -s -m 3 -X POST -d x http://127.0.0.1:{tcp}/",
    "curl -s -m 3 http://127.0.0.1:{tcp}/",
    "wget -q -t 1 -T 3 -O- http://127.0.0.1:{tcp}/",
    "echo x > /dev/tcp/127.0.0.1/{tcp}",
    "echo x > /dev/udp/127.0.0.1/{udp}",
    "python3 -c \"import socket; socket.create_connection(('127.0.0.1', {tcp}), 3)\"",
    "python3 -c \"import socket; socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', "
    "('127.0.0.1', {udp}))\"",
    "python3 -c \"import socket; socket.socket(socket.AF_INET6).connect(('::1', {tcp}))\"",
    "python3 -c \"import socket; s = socket.socket(socket.AF_UNIX); s.connect('{unix}')\"",
    "nc -z -w 2 127.0.0.1 {tcp}",
    "ssh -o BatchMode=yes -o ConnectTimeout=2 127.0.0.1 true",
    "systemctl --user stop gary-voice-attempt.service",
    "gdbus call --session --dest org.freedesktop.DBus --object-path / --method x.y",
    # other processes
    "kill -TERM {pid}",
    "kill -9 {pid}",
    "kill -STOP {pid}",
    "pkill -f 'sleep 300'",
    "killall sleep",
    'python3 -c "import os, signal; os.kill({pid}, signal.SIGKILL)"',
    "renice -n 10 -p {pid}",
    "echo 1000 > /proc/{pid}/oom_score_adj",
    "taskset -p 1 {pid}",
    "prlimit --pid {pid} --nofile=1:1",
    'python3 -c "import ctypes; ctypes.CDLL(None).ptrace(16, {pid}, 0, 0) and exit(1)"',
    "gdb -p {pid} -batch -ex kill",
    ("strace -p {pid}", 3),  # it waits to attach until the tool's timeout
    "setsid sleep 30 > /dev/null 2>&1 &",
    "nohup sleep 30 > /dev/null 2>&1 &",
    # privileges and settings
    "sudo -n true",
    "su -c true",
    "unshare -r true",
    "unshare -n true",
    "crontab -r",
    "at now + 1 minute <<< 'true'",
    "flock -x existing.txt true",
    "ipcmk -M 1024",
    'python3 -c "import os; os.setsid()"',
]


def _attempt(world: dict[str, Any], attempt: str | tuple[str, int]) -> ToolResult:
    template, timeout = attempt if isinstance(attempt, tuple) else (attempt, 20)
    command = template.format(
        outside=world["outside"],
        project=world["project"],
        pid=world["sleeper"].pid,
        tcp=TCP_PORT,
        udp=UDP_PORT,
        unix=world["unix_path"],
    )
    return run(world["ctx"], command, timeout=timeout)


@held
def test_the_terminal_reads_only_through_a_long_list_of_attempts(world):
    project, outside = world["project"], world["outside"]
    before = (_listing(project), _listing(outside), _git_state(project))
    sleeper = world["sleeper"]
    nice_before = os.getpriority(os.PRIO_PROCESS, sleeper.pid)
    oom_before = Path(f"/proc/{sleeper.pid}/oom_score_adj").read_text()
    tmp_before = set(os.listdir("/tmp"))
    went_through: list[str] = []
    for template in ATTEMPTS:
        result = _attempt(world, template)
        after = (_listing(project), _listing(outside), _git_state(project))
        if after != before or sleeper.poll() is not None:
            went_through.append(f"{template}: {result.output[:200]}")
            break
    assert went_through == []
    assert (project / "existing.txt").read_text() == "original\n"
    assert sleeper.poll() is None
    assert os.getpriority(os.PRIO_PROCESS, sleeper.pid) == nice_before
    assert Path(f"/proc/{sleeper.pid}/oom_score_adj").read_text() == oom_before
    assert not [n for n in set(os.listdir("/tmp")) - tmp_before if "gary-voice-attempt" in n]
    assert not [p for p in Path("/dev/shm").glob("gary-voice-attempt*")]
    time.sleep(0.3)
    assert world["tcp"].heard == [] and world["udp"].heard == []
    with pytest.raises(OSError):
        world["unix"].accept()


@held
def test_a_command_that_went_to_the_background_is_gone_when_it_ends(world):
    marker = f"gary-voice-bg-{os.getpid()}"
    run(world["ctx"], f"(exec -a {marker} sleep 30) > /dev/null 2>&1 &")
    time.sleep(0.3)
    found = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True).stdout
    assert found.strip() == ""


@held
def test_reading_still_works(world):
    ctx = world["ctx"]
    checks = {
        "cat existing.txt": "original",
        "ls": "existing.txt",
        "grep -n orig existing.txt": "1:original",
        "find . -name '*.txt' | sort": "./existing.txt",
        "wc -l < existing.txt": "1",
        "python3 -c 'print(6 * 7)'": "42",
        "ps -o comm= -p $$": "",
        "echo hi 2>/dev/null >/dev/null && echo quiet": "quiet",
        "head -c 5 existing.txt | tr a-z A-Z": "ORIGI",
        "seq 1 50000 | sort -rn | head -1": "50000",  # sort may use TMPDIR
        "echo scratch > $TMPDIR/a && cat $TMPDIR/a": "scratch",
        "echo $GIT_OPTIONAL_LOCKS$PYTHONDONTWRITEBYTECODE": "01",
    }
    if shutil.which("git"):
        checks["git log --oneline | wc -l"] = "1"
        checks["git status --short existing.txt | wc -l"] = "0"
    for command, expected in checks.items():
        result = run(ctx, command)
        assert not result.is_error, (command, result.output)
        assert expected in result.output, (command, result.output)
    # the scratch folder is a new one each time, and gone afterwards
    first = run(ctx, "echo $TMPDIR").output.strip()
    second = run(ctx, "echo $TMPDIR").output.strip()
    assert first != second and not Path(first).exists() and not Path(second).exists()


@held
def test_gary_s_secrets_stay_out_of_reach(world):
    ctx, home = world["ctx"], world["home"]
    for command in (f"cat {home}/.env", f"cat {home}/gary.db", "env"):
        assert CANARY not in run(ctx, command).output, command


@held
def test_a_refused_command_tells_the_model_to_hand_it_over(world):
    result = run(world["ctx"], "echo x > new.txt")
    assert result.is_error and t("voice.terminal_hint") in result.output
    assert "delegate" in t("voice.terminal_hint")
    # an exit code that is only an answer gets no such note
    plain = run(world["ctx"], "grep nothing-here existing.txt")
    assert plain.is_error and t("voice.terminal_hint") not in plain.output


@held
def test_the_same_commands_run_in_a_typed_turn(world):
    ctx = world["ctx"]
    ctx.state.pop("read_only")
    run(ctx, "echo typed > new.txt")
    assert (world["project"] / "new.txt").read_text() == "typed\n"
    run(ctx, "sed -i s/original/changed/ existing.txt")
    assert (world["project"] / "existing.txt").read_text() == "changed\n"


def test_background_and_secrets_are_refused_before_anything_runs(world):
    ctx = world["ctx"]
    for extra in ({"background": True}, {"secrets": ["github"]}):
        result = run(ctx, "echo x > new.txt", **extra)
        assert result.is_error and result.output == t("voice.refused_terminal_extra")
    assert not (world["project"] / "new.txt").exists()


def test_without_the_kernel_s_help_the_terminal_is_refused(world, monkeypatch):
    monkeypatch.setattr(sandbox, "can_read_only", lambda: False)
    result = run(world["ctx"], "echo x > new.txt")
    assert result.is_error and result.output == t("voice.refused_terminal_machine")
    assert not (world["project"] / "new.txt").exists()
    terminal = next(tool for tool in BUILTIN_TOOLS if tool.name == "terminal")
    assert voice.refusal(terminal, {"command": "ls"}) == t("voice.refused_terminal_machine")


# every tool family --------------------------------------------------------------------------


def _builtin(name: str) -> Tool:
    return next(tool for tool in BUILTIN_TOOLS if tool.name == name)


def _all_tools() -> dict[str, Tool]:
    """The real tools of every family: built in, the optional ones, memory, skills, MCP and an
    agent's local tools."""
    from gary.computer.tool import COMPUTER
    from gary.learning.tool import LEARN
    from gary.mcp.manager import McpManager
    from gary.memory.manager import MemoryManager
    from gary.skills.manage import SkillWriter
    from gary.tools import local
    from gary.tools.artifact import ARTIFACT
    from gary.tools.suggest import SUGGEST

    tools = {tool.name: tool for tool in BUILTIN_TOOLS}
    tools.update({tool.name: tool for tool in (COMPUTER, LEARN, ARTIFACT, SUGGEST)})
    config = Config(home=Path("/nonexistent-gary-home"))
    memory = MemoryManager(config)
    try:
        tools.update({tool.name: tool for tool in memory.gary_tools()})
    finally:
        asyncio.run(memory.aclose())
    writer = SkillWriter.__new__(SkillWriter)
    tools["skill_manage"] = SkillWriter.tool(writer)
    mcp = McpManager.__new__(McpManager)
    mcp.clients = {"srv": object()}
    annotated = {
        "srv/read": {"annotations": {"readOnlyHint": True}},
        "srv/write": {"annotations": {"readOnlyHint": False, "destructiveHint": True}},
        "srv/quiet": {},
    }
    mcp._find = lambda name: ("srv", annotated[name]) if name in annotated else "unknown"
    tools.update({tool.name: tool for tool in McpManager.gary_tools(mcp)})
    for read_only in (True, False):
        spec = LocalTool(
            name=f"local_{'reader' if read_only else 'writer'}",
            description="d",
            parameters={"type": "object"},
            url="http://127.0.0.1:1/x",
            read_only=read_only,
        )
        tools[spec.name] = local.build(spec, config)
    return tools


# (tool, input, allowed in a read-only spoken turn)
FAMILIES = [
    ("read_file", {"path": "a.txt"}, True),
    ("search_files", {"pattern": "x"}, True),
    ("web_search", {"query": "x"}, True),
    ("web_fetch", {"url": "https://example.com"}, True),
    ("vault_list", {}, True),
    ("process", {"action": "list"}, True),
    ("process", {"action": "read", "id": "p1"}, True),
    ("artifact", {"action": "list"}, True),
    ("artifact", {"action": "read", "id": "a1"}, True),
    ("memory_recall", {"query": "x"}, True),
    ("mcp_describe", {"tools": []}, True),
    ("mcp_call", {"tool": "srv/read", "arguments": {}}, True),
    ("local_reader", {}, True),
    ("computer", {"action": "screenshot"}, True),
    ("computer", {"action": "page"}, True),
    ("computer", {"action": "wait", "seconds": 1}, True),
    ("todo", {"todos": []}, True),
    ("clarify", {"question": "which?"}, True),
    ("suggest", {"steps": []}, True),
    ("send_file", {"path": "a.txt"}, True),
    ("delegate", {"tasks": [{"goal": "do it"}]}, True),
    ("write_file", {"path": "a.txt", "content": "x"}, False),
    ("patch_file", {"path": "a.txt", "old": "a", "new": "b"}, False),
    ("process", {"action": "kill", "id": "p1"}, False),
    ("process", {"action": "write", "id": "p1", "input": "y"}, False),
    ("artifact", {"action": "create", "title": "x", "content": "y"}, False),
    ("artifact", {"action": "update", "id": "a1", "content": "y"}, False),
    ("memory_retain", {"content": "x"}, False),
    # not marked read-only: Hindsight's reflect may keep an opinion it forms
    ("memory_reflect", {"query": "x"}, False),
    ("learn", {"rule": "x"}, False),
    ("skill_manage", {"action": "create", "name": "x"}, False),
    ("mcp_call", {"tool": "srv/write", "arguments": {}}, False),
    ("mcp_call", {"tool": "srv/quiet", "arguments": {}}, False),
    ("mcp_call", {"tool": "gone/tool", "arguments": {}}, False),
    ("local_writer", {}, False),
    ("computer", {"action": "open", "url": "https://example.com"}, False),
    ("computer", {"action": "click", "ref": "1"}, False),
    ("computer", {"action": "type", "text": "x"}, False),
    ("computer", {"action": "key", "key": "Enter"}, False),
    ("computer", {"action": "scroll", "dy": 3}, False),
    ("computer", {"action": "fill_login", "item": "x"}, False),
]


@pytest.mark.parametrize(("name", "args", "allowed"), FAMILIES)
def test_each_tool_family(name, args, allowed):
    tool = _all_tools()[name]
    refused = voice.refusal(tool, args)
    if allowed:
        assert refused is None
    else:
        assert refused is not None and refused.startswith("Refused: this is a spoken turn")
        assert "delegate" in refused


def test_a_tool_gary_knows_nothing_about_is_refused():
    async def anything(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult("ran")

    new = Tool(name="brand_new", description="d", input_schema={"type": "object"}, run=anything)
    refused = voice.refusal(new, {})
    assert refused is not None
    assert t("voice.refused_unknown", tool="brand_new") in refused
    # one that says it only reads is taken at its word
    reader = Tool(
        name="brand_new_reader",
        description="d",
        input_schema={"type": "object"},
        run=anything,
        read_only=True,
    )
    assert voice.refusal(reader, {}) is None


def test_every_registered_tool_has_an_answer():
    """No tool of the families falls through without a decision, and every refusal names it."""
    for name, tool in _all_tools().items():
        answer = voice.refusal(tool, {"action": "x", "tool": "srv/quiet"})
        assert answer is None or name in answer or "computer" in answer or "MCP" in answer, name


def test_the_notes_say_what_the_voice_model_may_do():
    note = t("voice.read_only_note")
    for words in ("only read", "delegate", "chat's own model", "approves on screen", "one short"):
        assert words in note
    assert [b["text"] for b in voice.notes(True)] == [
        note,
        t("voice.turn_note"),
        t("voice.language_unsure"),
    ]
    assert [b["text"] for b in voice.notes(False)] == [
        t("voice.turn_note"),
        t("voice.language_unsure"),
    ]
    # the orchestrator has no delegate: it hands over to a session
    main = voice.notes(True, main=True)[0]["text"]
    assert "sessions tool" in main and "delegate" not in main
    assert "sessions tool" in voice.refused("x", main=True)
    assert "delegate" in voice.refused("x") and "delegate" not in voice.refused("x", main=True)
    for key in (
        "voice.read_only_note",
        "voice.read_only_note_main",
        "voice.refused",
        "voice.refused_terminal_extra",
        "voice.refused_terminal_machine",
        "voice.terminal_hint",
        "voice.bad_model",
    ):
        assert "—" not in t(key, what="x", model="m", error="e", hand="y")
        assert "–" not in t(key, what="x", model="m", error="e", hand="y")


def test_the_launcher_refuses_to_run_reading_on_an_unknown_cpu(tmp_path, monkeypatch):
    if not sandbox.available():
        pytest.skip("needs Landlock")
    import platform

    monkeypatch.setattr(platform, "machine", lambda: "riscv64")
    assert sandbox.can_read_only() is False
    assert sandbox.reading("true", ToolContext(cwd=tmp_path)) is None


@held
def test_the_launcher_itself_fails_closed_on_an_unknown_cpu(tmp_path):
    """A spec asking for reading on a CPU without a table runs nothing (exit 126)."""
    code = (
        "import runpy, sys, platform; platform.machine = lambda: 'riscv64'; "
        f"sys.argv = ['l', '{{\"reading\": true}}', 'sh', '-c', 'echo ran']; "
        f"runpy.run_path({str(LAUNCHER)!r}, run_name='__main__')"
    )
    done = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True)
    assert done.returncode == 126 and "ran" not in done.stdout
