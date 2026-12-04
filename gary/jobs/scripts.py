"""A job's script: where it lives, how it runs, and what its output means (Hermes' rules).

A script is a file in ``$GARY_HOME/scripts/`` (never a command line, as in Hermes): ``.py`` runs
with ``python3``, ``.sh`` with ``bash``, anything else must be executable. It runs in the job's
directory (or the scripts folder), with a time limit, its process group killed on timeout, and
in the same Landlock sandbox as the terminal tool unless the job is marked ``trusted`` (a script
that needs ``sudo``, for example: the sandbox sets no_new_privs, so sudo can't elevate inside
it). Its environment never holds the secrets from Gary's ``.env``; a job's ``env_file`` adds
names of its own.

What the output means, copied from Hermes' cron (``cron/scheduler*.py``):

- stdout and stderr are stripped; a non-zero exit is a failure whose text names the code and
  both streams;
- a script job (Hermes' ``no_agent``) delivers its stdout as it is; empty stdout, or a last line
  that is the JSON ``{"wakeAgent": false}``, delivers nothing; a failure is delivered as an alert;
- a gate job runs its agent only when the script printed something and did not say
  ``wakeAgent: false``; a failed script still wakes the agent, with the error to report;
- an agent's answer that is a silence marker (``[SILENT]``, ``SILENT``, ``NO_REPLY``,
  ``NO REPLY``) on its own, as its first or last line, or a ``[SILENT]`` that opens it, is not
  delivered; ``[CRON_FAILURE]`` alone on the first line marks the run failed.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import string
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from gary import sandbox

SCRIPTS = "scripts"
DEFAULT_TIMEOUT = 3600  # seconds, Hermes' default for a job's script
OUTPUT_MAX = 64_000  # characters of a script's output kept and passed on
SILENT_MARKERS = frozenset({"[SILENT]", "SILENT", "NO_REPLY", "NO REPLY"})
MARKER_MAX = 64
FAILURE_MARKER = "[CRON_FAILURE]"
GATE_FALSE = {"wakeAgent": False}


class ScriptError(ValueError):
    """The job's script can't be used (missing, outside the scripts folder, a command line)."""


@dataclass(frozen=True)
class ScriptResult:
    ok: bool
    output: str  # stdout when ok; the failure's text otherwise
    seconds: float = 0.0


def scripts_dir(home: Path) -> Path:
    return Path(home) / SCRIPTS


def resolve(home: Path, name: str) -> Path:
    """The script file for a job's ``script``: a name or path inside the scripts folder."""
    name = (name or "").strip()
    if not name:
        raise ScriptError("the job has no script")
    if any(ch.isspace() for ch in name) and not Path(name).expanduser().exists():
        raise ScriptError("a script is a file in the scripts folder, not a command line")
    folder = scripts_dir(home).resolve()
    candidate = Path(name).expanduser()
    path = (candidate if candidate.is_absolute() else folder / candidate).resolve()
    if path != folder and folder not in path.parents:
        raise ScriptError(f"the script must be in {folder}")
    if not path.is_file():
        raise ScriptError(f"no script at {path}")
    return path


def argv_for(path: Path) -> list[str]:
    suffix = path.suffix.lower()
    if suffix == ".py":
        return ["python3", str(path)]
    if suffix in (".sh", ".bash"):
        return ["bash", str(path)]
    if not os.access(path, os.X_OK):
        raise ScriptError(f"{path.name} is not executable (or name it .py or .sh)")
    return [str(path)]


def read_env_file(path: str, home: Path | None = None) -> dict[str, str]:
    """``NAME=value`` lines (``export`` and quotes allowed); comments and blanks skipped.
    Never one of Gary's protected files (its own ``.env``), also not through a link: the
    daemon reads this outside the sandbox and hands the values to the script."""
    if not path:
        return {}
    values: dict[str, str] = {}
    file = Path(path).expanduser()
    if file.exists() and not sandbox.readable(file, home):
        raise ScriptError(f"can't read env file {path}: it is not a file a job may read")
    try:
        text = file.read_text(encoding="utf-8")
    except OSError as exc:
        raise ScriptError(f"can't read env file {path}: {exc.strerror or exc}") from exc
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if name:
            values[name] = value
    return values


def _clip(text: str) -> str:
    return text if len(text) <= OUTPUT_MAX else text[:OUTPUT_MAX] + "\n... [output cut]"


async def run(
    path: Path,
    *,
    home: Path,
    cwd: str = "",
    timeout: float | None = None,  # noqa: ASYNC109 - the script's own limit, killed on expiry
    trusted: bool = False,
    sandbox_on: bool = True,
    protect: tuple[str, ...] = (),
    env: dict[str, str] | None = None,
) -> ScriptResult:
    """Run one script to the end (or its time limit) and say how it went."""
    started = time.monotonic()
    limit = timeout if timeout and timeout > 0 else DEFAULT_TIMEOUT
    try:
        argv = argv_for(path)
    except ScriptError as exc:
        return ScriptResult(False, str(exc))
    boxed = sandbox_on and not trusted
    if boxed:
        argv = sandbox.wrap(argv, home, protect)
    child = sandbox.child_env(home, sandboxed=True, extra=env)
    if not boxed:
        child.pop(sandbox.SANDBOX_MARK, None)
    workdir = cwd if cwd and Path(cwd).is_dir() else str(path.parent)  # noqa: ASYNC240
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=workdir,
            env=child,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        return ScriptResult(False, f"Script could not start: {exc}")
    try:
        out, err = await asyncio.wait_for(proc.communicate(), limit)
    except (TimeoutError, asyncio.CancelledError) as exc:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), 5)
        if isinstance(exc, asyncio.CancelledError):
            raise
        return ScriptResult(
            False, f"Script timed out after {limit:.0f}s: {path}", time.monotonic() - started
        )
    stdout = out.decode("utf-8", errors="replace").strip()
    stderr = err.decode("utf-8", errors="replace").strip()
    seconds = time.monotonic() - started
    if proc.returncode != 0:
        parts = [f"Script exited with code {proc.returncode}"]
        if stderr:
            parts.append(f"stderr:\n{stderr}")
        if stdout:
            parts.append(f"stdout:\n{stdout}")
        return ScriptResult(False, _clip("\n".join(parts)), seconds)
    return ScriptResult(True, _clip(stdout), seconds)


def wakes(output: str) -> bool:
    """False only when the last non-empty line is JSON with ``"wakeAgent": false``."""
    lines = [line for line in (output or "").splitlines() if line.strip()]
    if not lines:
        return True
    try:
        gate = json.loads(lines[-1].strip())
    except ValueError:
        return True
    return not isinstance(gate, dict) or gate.get("wakeAgent", True) is not False


def _edge(ch: str) -> bool:
    return ch not in "[]" and unicodedata.category(ch).startswith("P")


def _canon(text: str) -> tuple[str, ...]:
    stripped = text.strip()
    if not 0 < len(stripped) <= MARKER_MAX:
        return ()
    start, end = 0, len(stripped)
    while start < end and _edge(stripped[start]):
        start += 1
    while end > start and _edge(stripped[end - 1]):
        end -= 1
    bare = stripped[start:end].strip()
    forms = (stripped,) if bare == stripped else (stripped, bare)
    return tuple(" ".join(f.upper().split()) for f in forms)


def _marker(text: str) -> bool:
    return any(form in SILENT_MARKERS for form in _canon(text))


def is_silent(answer: str) -> bool:
    """Whether an agent's answer means "nothing to report" (Hermes'
    ``is_autonomous_silence_response``): a marker alone, as its own first or last line, or
    ``[SILENT]`` opening the answer. A marker inside a sentence is content."""
    stripped = (answer or "").strip()
    if not stripped:
        return False
    lines = [line for line in stripped.splitlines() if line.strip()]
    return stripped.upper().startswith("[SILENT]") or any(
        _marker(candidate) for candidate in (stripped, lines[0], lines[-1])
    )


def strip_trailing_marker(answer: str) -> str:
    """``"Report.\\n\\nNO_REPLY"`` delivers ``"Report."``: a closing marker line is not for the
    reader. A bare marker stays (that is the silence verdict)."""
    head, _, tail = answer.rstrip().rpartition("\n")
    if head.strip() and _marker(tail):
        return head.rstrip()
    return answer


def failure(answer: str) -> str | None:
    """The failure an answer declares with ``[CRON_FAILURE]`` alone on its first line."""
    lines = (answer or "").splitlines()
    if not lines or lines[0].rstrip() != FAILURE_MARKER:
        return None
    return "\n".join(lines[1:]).strip() or "The job's agent reported a failure."


def safe_name(name: str) -> str:
    """A file name for a copied script: letters, digits, dot, dash and underscore."""
    allowed = set(string.ascii_letters + string.digits + "._-")
    cleaned = "".join(ch if ch in allowed else "_" for ch in name)
    return cleaned.strip(".") or "script"
