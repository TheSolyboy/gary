"""The two small files that let clients on the same machine find a running ``gary serve``.

``serve.token`` holds the bearer token. It is created on first start and readable only by the
owner. ``serve.json`` says where the daemon listens and exists only while it runs. A daemon that
was killed leaves the file behind, so it also names the daemon's process (its pid and when that
process started): a client sends the token only while that very process is alive, never to
whatever listens on the port afterwards. This module imports nothing heavy, because every
``gary`` start reads it.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any

from gary import __version__

TOKEN_FILE = "serve.token"
INFO_FILE = "serve.json"


def load_or_create_token(home: Path) -> str:
    path = home / TOKEN_FILE
    if path.is_file():
        token = path.read_text(encoding="ascii").strip()
        if token:
            return token
    home.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    # Created with owner-only permissions from the start, not tightened afterwards.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as handle:
        handle.write(token + "\n")
    return token


def read_token(home: Path) -> str | None:
    try:
        return (home / TOKEN_FILE).read_text(encoding="ascii").strip() or None
    except OSError:
        return None


def read_info(home: Path) -> dict[str, Any] | None:
    """Where a daemon says it is listening, or None when the file is missing or unreadable."""
    try:
        info = json.loads((home / INFO_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return info if isinstance(info, dict) and info.get("port") else None


def write_info(home: Path, host: str, port: int) -> None:
    info = {
        "host": host,
        "port": port,
        "pid": os.getpid(),
        "process_start": process_start(os.getpid()),
        "started_at": time.time(),
        "version": __version__,
    }
    (home / INFO_FILE).write_text(json.dumps(info), encoding="utf-8")


def remove_info(home: Path) -> None:
    with contextlib.suppress(OSError):
        (home / INFO_FILE).unlink()


def process_start(pid: int) -> str | None:
    """When the process with this pid started, as text that is the same every time it is asked
    and differs for a later process with the same pid. None when there is no such process (or
    nothing here can tell)."""
    if pid <= 0:
        return None
    try:
        if sys.platform == "win32":
            return _start_windows(pid)
        if sys.platform.startswith("linux"):
            return _start_linux(pid)
        return _start_ps(pid)
    except (OSError, ValueError, IndexError):
        return None


def _start_linux(pid: int) -> str | None:
    stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    # after "pid (name) " come the fields from the third on; the start time is the 22nd
    ticks = stat.rsplit(")", 1)[1].split()[19]
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    except OSError:
        boot = ""
    return f"{boot}:{ticks}"


def _start_ps(pid: int) -> str | None:
    import subprocess

    # the same words whatever language and time zone the caller runs in
    env = os.environ | {"LC_ALL": "C", "LANG": "C", "TZ": "UTC"}
    try:
        done = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=2,
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return None
    return " ".join(done.stdout.split()) or None if done.returncode == 0 else None


def _start_windows(pid: int) -> str | None:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        code = wintypes.DWORD()
        if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:
            return None  # it has ended (259 is STILL_ACTIVE); a handle elsewhere keeps the pid
        made, ended, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(made),
            ctypes.byref(ended),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            return None
        return str((made.dwHighDateTime << 32) | made.dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


def daemon_alive(info: dict[str, Any]) -> bool:
    """Is the process that wrote this ``serve.json`` still the one running? A file from a Gary
    that recorded no start time counts while its pid is alive."""
    pid = info.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool):
        return False
    now = process_start(pid)
    if now is None:
        return False
    recorded = info.get("process_start")
    return recorded is None or recorded == now


def remove_stale_info(home: Path) -> None:
    """Remove a ``serve.json`` whose daemon is gone (it was killed and could not tidy up)."""
    if not (home / INFO_FILE).exists():
        return
    info = read_info(home)
    if info is None or not daemon_alive(info):
        remove_info(home)
