"""Background processes: commands the model starts with ``terminal`` and ``background: true``.

Each process belongs to a session and lives as long as the Gary that started it (the daemon, or
the terminal when no daemon runs). Output goes into a rolling buffer, so a command that writes
without end costs a fixed amount of memory. When a process the model asked to be told about
ends, a note for its session is queued; the agent loop and the daemon hand it to the model (see
``docs/design/agentic.md``).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

BUFFER_BYTES = 256 * 1024  # output kept per process, the newest
READ_BYTES = 8 * 1024  # the most one read hands the model
NOTE_LINES = 20
NOTE_BYTES = 2048
MAX_RUNNING = 8  # per session
KEEP_EXITED = 20  # per session, for listing
KILL_GRACE = 3.0  # seconds between TERM and KILL
NOTE_PREFIX = "[Gary note] "
# A model that keeps starting processes that tell it they ended must not run turns forever.
NOTIFY_TURNS_PER_HOUR = 10


@dataclass
class Process:
    id: str
    session_id: str
    command: str
    cwd: str
    notify: bool
    proc: Any = None  # the asyncio.subprocess.Process
    pid: int = 0
    started: float = field(default_factory=time.time)
    ended: float | None = None
    exit_code: int | None = None
    killed: bool = False  # ended because someone stopped it
    buffer: bytearray = field(default_factory=bytearray)
    total: int = 0  # bytes ever written
    cursor: int = 0  # how far the model has read, in ``total`` terms
    done: asyncio.Event = field(default_factory=asyncio.Event)
    pump: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self.exit_code is None and not self.done.is_set()

    def feed(self, chunk: bytes) -> None:
        self.buffer += chunk
        self.total += len(chunk)
        overflow = len(self.buffer) - BUFFER_BYTES
        if overflow > 0:
            del self.buffer[:overflow]

    def tail(self, limit: int) -> str:
        return bytes(self.buffer[-limit:]).decode("utf-8", "replace") if limit > 0 else ""

    def take_new(self, limit: int = READ_BYTES) -> tuple[str, int]:
        """Output the model has not read yet (the newest ``limit`` bytes of it), and how many
        new bytes were left out."""
        start = self.total - len(self.buffer)  # what the buffer still holds begins here
        new = self.total - max(self.cursor, start)
        lost = max(start - self.cursor, 0)
        self.cursor = self.total
        shown = min(new, limit)
        skipped = lost + (new - shown)
        return self.tail(shown), skipped

    def info(self, tail: int = 0) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "session_id": self.session_id,
            "command": self.command,
            "cwd": self.cwd,
            "pid": self.pid,
            "notify": self.notify,
            "state": "running" if self.running else ("killed" if self.killed else "exited"),
            "exit_code": self.exit_code,
            "started": self.started,
            "ended": self.ended,
            "output_bytes": self.total,
        }
        if tail:
            data["tail"] = self.tail(tail)
        return data

    def note(self) -> str:
        """What the model is told when it ends."""
        lines = self.tail(NOTE_BYTES * 2).rstrip().splitlines()[-NOTE_LINES:]
        last = "\n".join(lines)[-NOTE_BYTES:]
        how = "was stopped" if self.killed else f"ended with exit code {self.exit_code}"
        text = f"{NOTE_PREFIX}Background process {self.id} (`{self.command}`) {how}."
        if last:
            text += f" Its last output:\n{last}"
        else:
            text += " It wrote no output."
        return text


def notify_text(notices: list[Notice]) -> str:
    """The message of a turn that only tells the model what ended (a notify turn)."""
    body = "\n\n".join(n.text for n in notices)
    return (
        f"{body}\n\nThis note comes from Gary, not from the user. Act on it if something "
        "needs doing; if not, answer in one short line."
    )


@dataclass(frozen=True)
class Notice:
    """A notify process ended: the note for the model, and what the UIs show."""

    session_id: str
    process_id: str
    command: str
    exit_code: int | None
    tail: str
    text: str


def _parent_death_signal() -> Callable[[], None] | None:
    """On Linux, a child that dies with its parent: a Gary killed hard leaves nothing behind."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
    except OSError:
        return None

    def set_signal() -> None:
        libc.prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG

    return set_signal


class ProcessRegistry:
    def __init__(self) -> None:
        self._by_id: dict[str, Process] = {}
        self._count = 0
        self.pending: dict[str, list[Notice]] = {}  # notes nobody has taken yet, by session
        # Called (in the event loop) when a notify process ends or a process starts or ends.
        self.on_notice: Callable[[Notice], None] | None = None
        self.on_change: Callable[[str], None] | None = None
        self._notify_turns: dict[str, list[float]] = {}
        # Sessions with a turn running anywhere in this Gary (chats, jobs, subagents): a note
        # for one of them waits for that turn instead of starting a turn of its own.
        self.busy: set[str] = set()

    # starting --------------------------------------------------------------------------------

    def running_in(self, session_id: str) -> list[Process]:
        return [p for p in self._by_id.values() if p.session_id == session_id and p.running]

    async def start(
        self,
        session_id: str,
        command: str,
        cwd: str,
        *,
        notify: bool,
        argv: list[str] | None = None,
        env: dict[str, str] | None = None,
    ) -> Process:
        """Start a background process. ``argv`` and ``env`` come from gary.sandbox: the
        launcher's command line and the scrubbed environment (None: the plain shell)."""
        if len(self.running_in(session_id)) >= MAX_RUNNING:
            raise RuntimeError(
                f"{MAX_RUNNING} background processes already run in this session; stop one "
                "with the process tool first"
            )
        kwargs: dict[str, Any] = {
            "stdin": asyncio.subprocess.PIPE,
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.STDOUT,
            "cwd": cwd,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
            bash = shutil.which("bash")
            if bash:
                kwargs["executable"] = bash
            hook = _parent_death_signal()
            if hook is not None:
                kwargs["preexec_fn"] = hook
        if env is not None:
            kwargs["env"] = env
        if argv is not None:
            kwargs.pop("executable", None)
            proc = await asyncio.create_subprocess_exec(*argv, **kwargs)
        else:
            proc = await asyncio.create_subprocess_shell(command, **kwargs)
        self._count += 1
        process = Process(
            id=f"p{self._count}",
            session_id=session_id,
            command=command,
            cwd=cwd,
            notify=notify,
            proc=proc,
            pid=proc.pid,
        )
        self._by_id[process.id] = process
        process.pump = asyncio.create_task(self._pump(process))
        self._trim(session_id)
        self._changed(session_id)
        return process

    async def _pump(self, process: Process) -> None:
        proc = process.proc
        try:
            assert proc.stdout is not None
            while chunk := await proc.stdout.read(65536):
                process.feed(chunk)
            process.exit_code = await proc.wait()
        except asyncio.CancelledError:
            raise
        except Exception:  # a broken pipe must not leave the process looking alive
            with contextlib.suppress(Exception):
                process.exit_code = await asyncio.wait_for(proc.wait(), 5)
        finally:
            if process.exit_code is None and proc.returncode is not None:
                process.exit_code = proc.returncode
            process.ended = time.time()
            process.done.set()
        self._changed(process.session_id)
        if process.notify and not process.killed:
            notice = Notice(
                session_id=process.session_id,
                process_id=process.id,
                command=process.command,
                exit_code=process.exit_code,
                tail=process.tail(NOTE_BYTES),
                text=process.note(),
            )
            self.pending.setdefault(process.session_id, []).append(notice)
            if self.on_notice is not None:
                self.on_notice(notice)

    def _changed(self, session_id: str) -> None:
        if self.on_change is not None:
            with contextlib.suppress(Exception):
                self.on_change(session_id)

    def _trim(self, session_id: str) -> None:
        exited = [p for p in self._by_id.values() if p.session_id == session_id and not p.running]
        for process in exited[: max(0, len(exited) - KEEP_EXITED)]:
            del self._by_id[process.id]

    # looking ---------------------------------------------------------------------------------

    def get(self, process_id: str, session_id: str | None = None) -> Process | None:
        process = self._by_id.get(process_id.strip())
        if process is None or (session_id is not None and process.session_id != session_id):
            return None
        return process

    def of_session(self, session_id: str) -> list[Process]:
        return [p for p in self._by_id.values() if p.session_id == session_id]

    # notes -----------------------------------------------------------------------------------

    def drop_note(self, session_id: str, process_id: str) -> None:
        """The model already knows this one ended (it saw it end)."""
        kept = [n for n in self.pending.get(session_id, []) if n.process_id != process_id]
        if kept:
            self.pending[session_id] = kept
        else:
            self.pending.pop(session_id, None)

    def take_notes(self, session_id: str) -> list[Notice]:
        return self.pending.pop(session_id, [])

    def may_notify(self, session_id: str, now: float | None = None) -> bool:
        """Whether one more notify turn may run in this session (and count it if so)."""
        now = time.time() if now is None else now
        recent = [t for t in self._notify_turns.get(session_id, []) if now - t < 3600]
        if len(recent) >= NOTIFY_TURNS_PER_HOUR:
            self._notify_turns[session_id] = recent
            return False
        self._notify_turns[session_id] = [*recent, now]
        return True

    # acting ----------------------------------------------------------------------------------

    async def write(self, process: Process, text: str, eof: bool = False) -> None:
        stdin = process.proc.stdin
        if not process.running or stdin is None or stdin.is_closing():
            raise RuntimeError(f"{process.id} does not take input any more")
        if text:
            stdin.write(text.encode())
            await stdin.drain()
        if eof:
            stdin.close()

    async def wait(self, process: Process, seconds: float) -> bool:
        """Wait until it ends or ``seconds`` pass. True when it ended."""
        try:
            await asyncio.wait_for(process.done.wait(), seconds)
        except TimeoutError:
            return False
        return True

    async def kill(self, process: Process) -> None:
        if not process.running:
            return
        process.killed = True
        self._signal(process, signal.SIGTERM)
        if not await self.wait(process, KILL_GRACE):
            self._signal(process, getattr(signal, "SIGKILL", signal.SIGTERM))
            await self.wait(process, KILL_GRACE)

    @staticmethod
    def _signal(process: Process, sig: int) -> None:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True,
                check=False,
            )
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, sig)

    async def kill_session(self, session_id: str) -> list[Process]:
        """Stop what still runs in a session (a subagent or a job that is over). Returns what
        had to be stopped."""
        running = self.running_in(session_id)
        await asyncio.gather(*(self.kill(p) for p in running), return_exceptions=True)
        self.pending.pop(session_id, None)
        return running

    async def aclose(self) -> None:
        running = [p for p in self._by_id.values() if p.running]
        await asyncio.gather(*(self.kill(p) for p in running), return_exceptions=True)
        for process in self._by_id.values():
            if process.pump is not None and not process.pump.done():
                process.pump.cancel()
