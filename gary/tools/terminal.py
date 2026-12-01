"""Run a shell command with a timeout and bounded output."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import signal
import subprocess
import sys
from typing import Any

from gary import sandbox
from gary.tools.base import MAX_OUTPUT_CHARS, Tool, ToolContext, ToolResult
from gary.vault.use import VaultUseError, vault_env

DEFAULT_TIMEOUT = 120
SANDBOX_HINT = (
    "[The terminal sandbox may have refused this. Commands can't read Gary's own secrets, "
    "change its config, or create or remove entries directly in the folders that lead to the "
    "Gary home (such as / or the home folder); work inside a project folder instead.]"
)
MAX_TIMEOUT = 600
_HALF = MAX_OUTPUT_CHARS // 2


class _BoundedOutput:
    """Keeps the first and last part of a stream so a chatty command cannot eat memory."""

    def __init__(self) -> None:
        self.head = bytearray()
        self.tail = bytearray()
        self.dropped = 0

    def feed(self, chunk: bytes) -> None:
        room = _HALF - len(self.head)
        if room > 0:
            self.head += chunk[:room]
            chunk = chunk[room:]
        if chunk:
            self.tail += chunk
            overflow = len(self.tail) - _HALF
            if overflow > 0:
                del self.tail[:overflow]
                self.dropped += overflow

    def text(self) -> str:
        head = self.head.decode("utf-8", "replace")
        tail = self.tail.decode("utf-8", "replace")
        if self.dropped:
            return f"{head}\n\n[... {self.dropped} bytes left out ...]\n\n{tail}"
        return head + tail


def _kill_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)


async def _spawn(
    command: str,
    cwd: str,
    argv: list[str] | None = None,
    env: dict[str, str] | None = None,
) -> asyncio.subprocess.Process:
    """Start one command. ``argv``: the sandbox launcher's command line (gary.sandbox), which
    runs the shell itself; None runs ``command`` in the shell directly."""
    kwargs: dict[str, Any] = {
        "stdin": asyncio.subprocess.DEVNULL,
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.STDOUT,
        "cwd": cwd,
    }
    if env is not None:
        kwargs["env"] = env
    if argv is not None:
        kwargs["start_new_session"] = True
        return await asyncio.create_subprocess_exec(*argv, **kwargs)
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        # Its own process group: Ctrl+C in the terminal reaches Gary, and Gary decides what to
        # do with the command.
        kwargs["start_new_session"] = True
        bash = shutil.which("bash")
        if bash:
            kwargs["executable"] = bash
    return await asyncio.create_subprocess_shell(command, **kwargs)


async def run_terminal(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    command = args["command"]
    try:
        extra = await vault_env(args.get("secrets") or [], ctx)
    except VaultUseError as exc:
        return ToolResult(str(exc), is_error=True)
    argv, env = sandbox.prepare(command, ctx, extra)
    if args.get("background"):
        return await _run_background(command, bool(args.get("notify")), ctx, argv, env)
    timeout = max(1, min(int(args.get("timeout", DEFAULT_TIMEOUT)), MAX_TIMEOUT))
    try:
        proc = await _spawn(command, str(ctx.cwd), argv, env)
    except OSError as exc:
        return ToolResult(f"Could not start the command: {exc}", is_error=True)

    output = _BoundedOutput()

    async def pump() -> None:
        assert proc.stdout is not None
        while chunk := await proc.stdout.read(65536):
            output.feed(chunk)
        await proc.wait()

    try:
        await asyncio.wait_for(pump(), timeout)
    except TimeoutError:
        _kill_tree(proc)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), 5)
        return ToolResult(
            f"{output.text()}\n\n[timed out after {timeout} s and was killed]".strip(),
            is_error=True,
        )
    except BaseException:
        # Ctrl+C or shutdown: never leave the command running behind us.
        _kill_tree(proc)
        raise

    text = output.text().rstrip()
    if proc.returncode:
        hint = ""
        if argv is not None and ("Permission denied" in text or "not permitted" in text):
            hint = f"\n{SANDBOX_HINT}"
        return ToolResult(f"{text}\n\n[exit code {proc.returncode}]{hint}".strip(), is_error=True)
    return ToolResult(text or "[no output]")


FIRST_OUTPUT_SECONDS = 2.0


async def _run_background(
    command: str,
    notify: bool,
    ctx: ToolContext,
    argv: list[str] | None = None,
    env: dict[str, str] | None = None,
) -> ToolResult:
    registry = ctx.processes
    if registry is None:
        return ToolResult("Background processes are not available here.", is_error=True)
    try:
        process = await registry.start(
            ctx.session_id, command, str(ctx.cwd), notify=notify, argv=argv, env=env
        )
    except (OSError, RuntimeError) as exc:
        return ToolResult(f"Could not start the command: {exc}", is_error=True)
    await registry.wait(process, FIRST_OUTPUT_SECONDS)
    first, skipped = process.take_new()
    lines = [f"Started {process.id} (pid {process.pid}) in the background."]
    if not process.running:
        lines = [f"{process.id} already ended with exit code {process.exit_code}."]
        registry.drop_note(ctx.session_id, process.id)
    elif notify:
        lines.append("You will get a note when it ends.")
    lines.append(
        "Use the process tool to read its output, wait for it, write to it or kill it."
        if process.running
        else ""
    )
    if skipped:
        first = f"[... {skipped} bytes left out ...]\n{first}"
    body = first.rstrip() or "[no output yet]"
    return ToolResult("\n".join(line for line in lines if line) + f"\n\nOutput so far:\n{body}")


TERMINAL = Tool(
    name="terminal",
    description=(
        "Run a shell command in the working directory and return its combined stdout and stderr. "
        "No stdin is attached. Long output is cut in the middle. "
        "background: true starts it and returns at once with a process id and the first output "
        "(servers, watchers, long builds); then use the process tool. notify: true also tells "
        "you when it ends."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "The command line to run."},
            "timeout": {
                "type": "integer",
                "description": f"Seconds before the command is killed. Default {DEFAULT_TIMEOUT}, "
                f"max {MAX_TIMEOUT}. Not used with background.",
            },
            "background": {
                "type": "boolean",
                "description": "Start it and return at once; it keeps running.",
            },
            "notify": {
                "type": "boolean",
                "description": "With background: tell me when it ends (exit code, last lines).",
            },
            "secrets": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Vault item names (see vault_list). Each value is in the "
                "command's environment as GARY_SECRET_<NAME>; never write a value into the "
                "command itself.",
            },
        },
        "required": ["command"],
        "additionalProperties": False,
    },
    run=run_terminal,
    summarize=lambda args: (
        str(args.get("command", ""))
        + (" &" if args.get("background") else "")
        + (f"  [vault: {', '.join(map(str, args['secrets']))}]" if args.get("secrets") else "")
    ),
)
