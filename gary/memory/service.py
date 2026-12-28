"""Gary's memory engine as a process that Gary owns.

The engine is Gary's own fork of Hindsight (``memory/`` in the repo, package ``gary_memory``, see
``memory/NOTICE.md``). It runs embedding and reranking models and its own Postgres, and takes
over a gigabyte of RAM, so it does not live inside the Gary process. Gary installs it from the
source it ships with into its own virtual environment under ``~/.gary/memory/``, starts it when
memory is needed, and lets it exit by itself after it has been idle (``--daemon
--idle-timeout``). To the user memory is built in: one command installs it, and Gary runs it.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gary.config import Config, MemoryConfig
from gary.memory.client import MemoryAuthenticationError, MemoryClient, MemoryEngineError

logger = logging.getLogger(__name__)

STARTUP_SECONDS = 180.0  # loading the embedding models on a cold start takes a while
HEALTH_SECONDS = 0.5


ENGINE_EXTRA = "gary"  # the extra that runs the models on ONNX Runtime, without torch
OLD_HOME = "hindsight"  # where Gary kept upstream Hindsight before it had its own engine
_NAMES = ("gary-memory", "hindsight-api")  # console scripts, ours and the one we used to run
_MODULES = ("gary_memory.main", "hindsight_api.main")


def reranker_defaults() -> dict[str, str]:
    """How the engine runs its reranker, unless memory.env says otherwise. Recall spends almost
    all its time there (6.4 of 6.5 s for 195 candidates on an i7-4770). Its own default
    spreads each pass over every logical CPU, and on a hyperthreaded CPU that is slower than one
    thread per core; small batches pad less. Measured on a copy of a real bank: 5.0 s -> 3.4 s a
    recall, with the same results in the same order."""
    cores = max(1, (os.cpu_count() or 2) // 2)
    return {
        "GARY_MEMORY_RERANKER_ONNX_THREADS": str(cores),
        "GARY_MEMORY_RERANKER_ONNX_BATCH_SIZE": "4",
    }


class MemoryServiceError(Exception):
    """The memory engine could not be installed, started or reached."""


def is_engine_on_port(arguments: list[str], port: str) -> bool:
    """Whether a command line is a memory engine server on this port.

    The engine runs as the console script (``gary-memory``) or as the module (``python -m
    gary_memory.main``, which is what ``--daemon`` does). Upstream Hindsight, which Gary ran
    before, matches too, so ``gary memory stop`` also stops an old one. Whole arguments are
    compared, so a shell whose script merely mentions the engine does not match.
    """
    engine = any(a.endswith(_NAMES) or a in _MODULES for a in arguments)
    if not engine or "--port" not in arguments:
        return False
    at = arguments.index("--port")
    return arguments[at + 1 : at + 2] == [port]


def engine_source() -> Path | None:
    """The engine's source as it ships with Gary: inside the installed package, or ``memory/``
    next to the ``gary`` package when Gary runs from a checkout."""
    package = Path(__file__).resolve().parent.parent
    for place in (package / "memory_engine", package.parent / "memory"):
        if (place / "pyproject.toml").is_file() and (place / "gary_memory").is_dir():
            return place
    return None


class MemoryService:
    def __init__(self, config: Config) -> None:
        self.settings: MemoryConfig = config.memory
        self.home = config.home / "memory"
        self.old_home = config.home / OLD_HOME
        self.venv = self.home / "venv"
        self.log = self.home / "daemon.log"
        self._starting: asyncio.Task[bool] | None = None
        self._claimed = False
        self.auth_error: str | None = None

    # where things are ------------------------------------------------------------------------

    @property
    def external(self) -> bool:
        """True when the config points at an engine that somebody else runs."""
        return bool(self.settings.url)

    @property
    def base_url(self) -> str:
        return (self.settings.url or f"http://127.0.0.1:{self.settings.port}").rstrip("/")

    def client(self, *, bank: str | None = None, transport: Any = None) -> MemoryClient:
        # Explicit CLI commands can still contact the engine when automatic memory is off.
        return MemoryClient(
            self.base_url,
            bank if bank is not None else self.settings.bank,
            api_key_env=self.settings.api_key_env if self.external else None,
            transport=transport,
        )

    @property
    def executable(self) -> Path:
        folder, suffix = ("Scripts", ".exe") if sys.platform == "win32" else ("bin", "")
        return self.venv / folder / f"gary-memory{suffix}"

    @property
    def installed(self) -> bool:
        return self.external or bool(self.settings.command) or self.executable.is_file()

    def command(self) -> list[str]:
        base = list(self.settings.command) or [str(self.executable)]
        return [
            *base,
            "--daemon",
            "--idle-timeout", str(self.settings.idle_timeout),
            "--host", "127.0.0.1",
            "--port", str(self.settings.port),
        ]  # fmt: skip

    def environment(self) -> dict[str, str]:
        # Settings written for upstream Hindsight (HINDSIGHT_API_*) keep working under our prefix.
        old = "HINDSIGHT_API_"
        extra = {
            "GARY_MEMORY_" + key.removeprefix(old) if key.startswith(old) else key: value
            for key, value in self.settings.env.items()
        }
        return {
            **reranker_defaults(),  # under the environment and memory.env, so either can override
            **os.environ,
            "GARY_MEMORY_LLM_PROVIDER": self.settings.llm_provider,
            "GARY_MEMORY_LLM_MODEL": self.settings.llm_model,
            "GARY_MEMORY_DATABASE_URL": self.settings.database_url,
            "GARY_MEMORY_DAEMON_LOG": str(self.log),
            **extra,
        }

    def package(self) -> str:
        """What to install: ``memory.package`` when it is set, else the engine Gary ships with."""
        if self.settings.package:
            return self.settings.package
        source = engine_source()
        if source is None:
            raise MemoryServiceError("this Gary was built without its memory engine")
        return f"{source}[{ENGINE_EXTRA}]"

    # install ---------------------------------------------------------------------------------

    def install(self, *, upgrade: bool = False, echo: Callable[[str], None] = print) -> None:
        """Create the virtual environment and install the engine into it. The first time this
        downloads its libraries (under a gigabyte) and, on the first start, its models.

        Once it is in, the environment of the upstream Hindsight that Gary used before is
        removed. Only the environment: the memories live in the database, which stays."""
        self.home.mkdir(parents=True, exist_ok=True)
        python = self.venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        uv = shutil.which("uv")
        steps: list[list[str]] = []
        if not python.is_file():
            steps.append(
                [uv, "venv", str(self.venv)]
                if uv
                else [sys.executable, "-m", "venv", str(self.venv)]
            )
        package = [self.package(), *(["--upgrade", "--reinstall"] if upgrade else [])]
        steps.append(
            [uv, "pip", "install", "--python", str(python), *package]
            if uv
            else [str(python), "-m", "pip", "install", *package]
        )
        for step in steps:
            echo("$ " + " ".join(step))
            done = subprocess.run(step, check=False)
            if done.returncode != 0:
                raise MemoryServiceError(f"'{step[0]}' ended with exit code {done.returncode}")
        old_venv = self.old_home / "venv"
        if old_venv.is_dir():
            echo(f"Removing the old Hindsight environment in {old_venv}")
            shutil.rmtree(old_venv, ignore_errors=True)

    # run -------------------------------------------------------------------------------------

    async def healthy(self, wait: float = HEALTH_SECONDS) -> bool:
        client = self.client()
        try:
            ready = await client.healthy(wait)
        except MemoryAuthenticationError as exc:
            if self.auth_error != str(exc):
                logger.warning("%s", exc)
            self.auth_error = str(exc)
            return False
        except MemoryEngineError:
            self.auth_error = None
            return False
        finally:
            await client.aclose()
        self.auth_error = None
        return ready

    def _spawn(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        kwargs: dict[str, object] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True  # it must outlive this gary process
        try:
            with self.log.open("ab") as log:
                subprocess.Popen(
                    self.command(),
                    env=self.environment(),
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    cwd=str(self.home),
                    **kwargs,  # type: ignore[arg-type]
                )
        except OSError as exc:
            raise MemoryServiceError(f"could not start the memory engine: {exc}") from exc

    def _claim_start(self, wait: float) -> bool:
        """Claim the start, so two Gary processes (the daemon and a terminal, say) never start
        two engines at once. The loser of that race stops the shared Postgres on its way out
        and takes the winner's database with it. Returns False when another start is under way;
        a claim older than ``wait`` is from a start that died and is taken over."""
        self.home.mkdir(parents=True, exist_ok=True)
        claim = self.home / "starting"
        try:
            if time.time() - claim.stat().st_mtime < wait:
                return False
            claim.unlink()
        except FileNotFoundError:
            pass
        try:
            os.close(os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            return False
        return True

    async def _start(self, wait: float) -> bool:
        if await self.healthy():
            return True
        if self.external or not self.installed:
            return False
        try:
            return await self._spawn_and_wait(wait)
        finally:
            if self._claimed:
                self._claimed = False
                (self.home / "starting").unlink(missing_ok=True)

    async def _spawn_and_wait(self, wait: float) -> bool:
        self._claimed = self._claim_start(wait)
        if self._claimed:
            self._spawn()
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            await asyncio.sleep(0.25)
            if await self.healthy():
                return True
        return False

    async def ensure_running(self, wait: float = STARTUP_SECONDS) -> bool:
        """Make sure the engine answers, starting it if it is installed and not running.

        Several callers share one start. A caller that will not wait should use ``healthy``.
        """
        if self._starting is None or self._starting.done():
            self._starting = asyncio.create_task(self._start(wait))
        try:
            return await asyncio.shield(self._starting)
        except MemoryServiceError:
            return False

    def start_in_background(self) -> None:
        """Begin starting the engine without waiting for it."""
        if self.installed and (self._starting is None or self._starting.done()):
            self._starting = asyncio.create_task(self._start(STARTUP_SECONDS))
            self._starting.add_done_callback(lambda task: task.exception())

    def stop(self) -> int:
        """Stop Gary's own engine now. Returns how many processes were told to stop.

        It normally stops by itself when idle. This looks for the process by its command line,
        which only Linux lets us read without extra packages.
        """
        if self.external:
            return 0
        port = str(self.settings.port)
        stopped = 0
        for entry in Path("/proc").glob("[0-9]*/cmdline") if sys.platform == "linux" else []:
            try:
                arguments = entry.read_bytes().split(b"\0")
            except OSError:
                continue
            text = [a.decode("utf-8", "replace") for a in arguments if a]
            if is_engine_on_port(text, port):
                try:
                    os.kill(int(entry.parent.name), signal.SIGTERM)
                    stopped += 1
                except (OSError, ValueError):
                    continue
        return stopped
