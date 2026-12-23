"""The terminal sandbox: commands Gary runs can't read Gary's secrets or rewrite its config.

In a read-only spoken turn the launcher also holds a command to reading (``reading``): write
access only to a scratch folder, no sockets, no signals to other processes (docs/config.md,
Voice).

On Linux with Landlock, every ``terminal`` and ``process`` command starts through
``launcher.py``, which applies a ruleset and then execs the shell. The ruleset keeps out of reach
the files that would let a persuaded agent undo the rest of Gary's security: the keys in
``.env``, ``serve.token`` (Gary's own API), the database (owner messages, jobs), the Vault, and
write access to ``config.toml``. ``[security] protect`` adds the owner's own paths. The command's
environment also loses every name ``.env`` put there. See docs/design/security.md §5.4.

Elsewhere (macOS, Windows, an old kernel, ``[security] sandbox = false``) commands run as they
always did, and Settings > Security says so.
"""

from __future__ import annotations

import ctypes
import functools
import json
import os
import platform
import sys
from pathlib import Path
from typing import Any

LAUNCHER = Path(__file__).with_name("launcher.py")

# Files and folders in the Gary home a command may not open at all.
PROTECTED_NAMES = (
    ".env",
    "serve.token",
    "serve.json",
    "web-sessions.json",
    "channels.json",
    "gary.db",
    "gary.db-wal",
    "gary.db-shm",
    "gary.db-journal",
    "vault",
    "devices.json",
    "push",
    "grok",  # the Grok login and the CLI's copies of chats
)
# Files a command may read but not change.
READ_ONLY_NAMES = ("config.toml",)

# Set in every command Gary runs: `gary jobs add` from inside one makes an agent's job.
AGENT_MARK = "GARY_AGENT_CALL"
SESSION_MARK = "GARY_SESSION_ID"  # the session a command runs for
SANDBOX_MARK = "GARY_SANDBOX"


@functools.cache
def landlock_abi() -> int:
    """The kernel's Landlock ABI version, 0 when there is none."""
    if platform.system() != "Linux":
        return 0
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall.restype = ctypes.c_long
        abi = libc.syscall(444, None, ctypes.c_size_t(0), ctypes.c_uint32(1))
    except Exception:
        return 0
    return int(abi) if abi > 0 else 0


def available() -> bool:
    return landlock_abi() >= 1


def _real(path: Path) -> str:
    return os.path.realpath(os.path.expanduser(str(path)))


def spec(home: Path, protect: tuple[str, ...] = ()) -> dict[str, list[str]]:
    """The launcher's ruleset for a Gary home: real paths, symlinks resolved."""
    home = Path(home)
    protected = [_real(home / name) for name in PROTECTED_NAMES]
    protected += [_real(Path(p)) for p in protect]
    readonly = [_real(home / name) for name in READ_ONLY_NAMES]
    # a protected path that doesn't exist yet still gets no rule: its parent is walked, so a
    # file created there later is out of reach too (the parent itself has READ_DIR only)
    return {"protect": sorted(set(protected)), "readonly": sorted(set(readonly))}


def env_names_from_dotenv(home: Path) -> set[str]:
    """The names ``.env`` defines (read by the daemon, never by a command)."""
    names: set[str] = set()
    try:
        text = (Path(home) / ".env").read_text(encoding="utf-8")
    except OSError:
        return names
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name = line.split("=", 1)[0].strip()
        if name.startswith("export "):
            name = name[7:].strip()
        if name:
            names.add(name)
    return names


def child_env(
    home: Path, *, sandboxed: bool, extra: dict[str, str] | None = None
) -> dict[str, str]:
    """The environment of a command Gary runs: Gary's own, minus every secret from ``.env``
    and Gary's internal names, plus the marks and any vault values asked for."""
    env = dict(os.environ)
    if sandboxed:
        for name in env_names_from_dotenv(home):
            env.pop(name, None)
        for name in list(env):
            if name.startswith("GARY_") and name != "GARY_HOME":
                env.pop(name, None)
        env[SANDBOX_MARK] = "1"
    env[AGENT_MARK] = "1"
    env.update(extra or {})
    return env


def wrap(
    shell: list[str],
    home: Path,
    protect: tuple[str, ...] = (),
    *,
    scratch: Path | None = None,
) -> list[str]:
    """``shell`` (the program and its arguments) started through the launcher. With
    ``scratch`` the command may only read, and write only there (see ``reading``)."""
    python = sys.executable or "python3"
    rules: dict[str, Any] = dict(spec(home, protect))
    if scratch is not None:
        rules.update(reading=True, scratch=_real(scratch))
    return [python, "-I", "-S", str(LAUNCHER), json.dumps(rules), *shell]


# CPUs the launcher's seccomp table knows (gary/sandbox/launcher.py SYSCALLS)
READING_MACHINES = ("x86_64", "aarch64")


def can_read_only() -> bool:
    """Whether a command can be held to reading here (Linux, Landlock, a known CPU)."""
    return available() and sys.platform != "win32" and platform.machine() in READING_MACHINES


# Set for a command that may only read: no stray lock or cache files in what it reads.
READING_ENV = {"GIT_OPTIONAL_LOCKS": "0", "PYTHONDONTWRITEBYTECODE": "1"}


def reading(
    command: str, ctx: Any, extra_env: dict[str, str] | None = None
) -> tuple[list[str], dict[str, str], Path] | None:
    """How to start one command that may only read (a read-only spoken turn): (argv, env,
    scratch). Whatever ``[security] sandbox`` says, it goes through the launcher with Gary's
    protected files out of reach, no secret from ``.env``, and ``scratch``: a fresh folder,
    the only place it may write (``TMPDIR``), which the caller removes when the command ends.
    None where this cannot be held (``can_read_only``)."""
    import shutil
    import tempfile

    if not can_read_only():
        return None
    agent = getattr(ctx, "agent", None)
    config = getattr(agent, "config", None)
    if config is None:
        from gary.config import gary_home

        home, protect = gary_home(), ()
    else:
        security = getattr(config, "security", None)
        home = Path(config.home)
        protect = tuple(security.protect) if security is not None else ()
    scratch = Path(tempfile.mkdtemp(prefix="gary-reading-"))
    env = child_env(home, sandboxed=True, extra=extra_env)
    env.update(READING_ENV)
    for name in ("TMPDIR", "TMP", "TEMP"):
        env[name] = str(scratch)
    session_id = getattr(ctx, "session_id", "")
    if isinstance(session_id, str) and session_id:
        env[SESSION_MARK] = session_id
    shell = shutil.which("bash") or "/bin/sh"
    return wrap([shell, "-c", command], home, protect, scratch=scratch), env, scratch


def settings(config: Any) -> tuple[bool, Path, tuple[str, ...]]:
    """Whether commands are sandboxed for this config, the home, and the extra paths."""
    security = getattr(config, "security", None)
    on = bool(security is not None and security.sandbox and available())
    return on, Path(config.home), tuple(security.protect) if security is not None else ()


# the file tools run inside the daemon, not as a command: they check paths themselves -------


def protected_path(path: Path, home: Path, protect: tuple[str, ...] = (), *, write: bool) -> bool:
    """Whether a file tool may not touch ``path``: one of Gary's protected files (after
    resolving symlinks), or, for a write, ``config.toml`` too."""
    real = _real(path)
    names = list(PROTECTED_NAMES) + (list(READ_ONLY_NAMES) if write else [])
    blocked = [_real(Path(home) / name) for name in names] + [_real(Path(p)) for p in protect]
    return any(real == item or real.startswith(item.rstrip("/") + "/") for item in blocked)


def _home_and_protect(ctx: Any) -> tuple[Path, tuple[str, ...]]:
    agent = getattr(ctx, "agent", None)
    config = getattr(agent, "config", None)
    if config is not None:
        security = getattr(config, "security", None)
        return Path(config.home), tuple(security.protect) if security is not None else ()
    from gary.config import gary_home

    return gary_home(), ()


REFUSED = (
    "{path} is one of Gary's protected files (its keys, database, Vault or config). "
    "Gary's tools can't {verb} it."
)


def refuse(path: Path, ctx: Any, *, write: bool) -> str | None:
    """Why a file tool may not touch ``path``, or None. Applies with or without Landlock: the
    file tools run inside the daemon, so they check paths themselves."""
    home, protect = _home_and_protect(ctx)
    if protected_path(path, home, protect, write=write):
        return REFUSED.format(path=path, verb="change" if write else "read")
    return None


def visible(path: Path, ctx: Any) -> bool:
    """For search results: whether a file may be shown at all."""
    home, protect = _home_and_protect(ctx)
    return not protected_path(path, home, protect, write=False)


def prepare(
    command: str, ctx: Any, extra_env: dict[str, str] | None = None
) -> tuple[list[str] | None, dict[str, str]]:
    """How to start one command for a tool: (argv, env). argv is None for the plain shell (no
    Landlock here, or the sandbox is off); env always has the marks, and with the sandbox
    setting on it never has a secret from ``.env``."""
    import shutil

    agent = getattr(ctx, "agent", None)
    config = getattr(agent, "config", None)
    if config is None:
        from gary.config import gary_home

        home, setting, protect = gary_home(), True, ()
    else:
        security = getattr(config, "security", None)
        home = Path(config.home)
        setting = bool(security.sandbox) if security is not None else True
        protect = tuple(security.protect) if security is not None else ()
    env = child_env(home, sandboxed=setting, extra=extra_env)
    session_id = getattr(ctx, "session_id", "")
    if isinstance(session_id, str) and session_id:
        # Which session ran the command: a git hook can note it on a commit (Motionkit Studio
        # tells one conversation's commits from another's by it). Not a secret.
        env[SESSION_MARK] = session_id
    if not setting or not available() or sys.platform == "win32":
        return None, env
    shell = shutil.which("bash") or "/bin/sh"
    return wrap([shell, "-c", command], home, protect), env
