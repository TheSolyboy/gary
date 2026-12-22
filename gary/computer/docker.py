"""Gary's computer in Docker: one hardened container per Gary home, started on demand.

The daemon talks to it only through ``docker exec -i`` (computerd.py rpc, JSON lines); no port is
published. See docs/design/security.md §6 and scripts/computer/.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Any

RPC = ["python3", "-I", "/opt/gary/computerd.py", "rpc"]
BLOCKED_RANGES = (
    "10.0.0.0/8",
    "100.64.0.0/10 (NetBird)",
    "127.0.0.0/8 (the host's loopback)",
    "169.254.0.0/16",
    "172.16.0.0/12 (Docker)",
    "192.168.0.0/16",
    "the host's own addresses",
    "all IPv6",
)


class ComputerError(Exception):
    """What went wrong, in words for the model. ``notes`` is what else happened on the way."""

    def __init__(self, message: str, notes: list[str] | None = None) -> None:
        super().__init__(message)
        self.notes = notes or []


class ComputerStopped(ComputerError):
    """The box itself is gone (killed, removed); the next start makes a new one."""


def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        done = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and bool(done.stdout.strip())


def host_addresses() -> list[str]:
    """The host's IPv4 addresses, so the container's firewall can refuse them too."""
    out: set[str] = set()
    try:
        done = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=3)
        out.update(a for a in done.stdout.split() if "." in a)
    except (OSError, subprocess.TimeoutExpired):
        pass
    with contextlib.suppress(OSError):
        out.update(
            info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        )
    return sorted(out)


def image_context() -> Path | None:
    """The image's build folder: inside the installed package, or scripts/computer in a checkout."""
    here = Path(__file__).resolve().parent
    for folder in (here / "image", here.parent.parent / "scripts" / "computer"):
        if (folder / "Dockerfile").is_file():
            return folder
    return None


def image_revision(context: Path | None = None) -> str:
    """A hash of the image's files, so a Gary with a newer computerd.py rebuilds the image."""
    context = context or image_context()
    if context is None:
        return ""
    digest = hashlib.sha256()
    files = (p for p in context.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    for path in sorted(files):
        digest.update(str(path.relative_to(context)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


REV_LABEL = "gary.computer.rev"


class DockerComputer:
    def __init__(
        self,
        home: Path,
        *,
        image: str = "gary-computer",
        name: str = "",
        width: int = 1280,
        height: int = 800,
        testsite: bool = False,
        memory_mb: int = 0,
    ) -> None:
        tag = hashlib.sha1(str(Path(home).resolve()).encode()).hexdigest()[:8]
        self.name = name or f"gary-computer-{tag}"
        self.image = image
        self.width, self.height = width, height
        self.testsite = testsite
        self.memory_mb = memory_mb  # 0: see memory()
        self.volumes = (f"{self.name}-profile", f"{self.name}-downloads")
        self._proc: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._starting = asyncio.Lock()
        self._current = False  # the box behind _proc was started or checked by start()
        self._seq = 0

    # lifecycle ------------------------------------------------------------------------------

    async def _docker(self, *args: str, timeout: float = 120) -> tuple[int, str]:  # noqa: ASYNC109
        proc = await asyncio.create_subprocess_exec(
            "docker",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except TimeoutError:
            proc.kill()
            raise ComputerError(f"docker {args[0]} took too long") from None
        return proc.returncode or 0, out.decode(errors="replace")

    def memory(self) -> int:
        """The box's memory limit in MB: the setting, or 2 GB, or half of a smaller machine."""
        if self.memory_mb:
            return self.memory_mb
        try:
            total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 1048576
        except (OSError, ValueError):
            return 2048
        return max(1024, min(2048, total // 2))

    def _connected(self) -> bool:
        """The rpc process ends with the box, so while it lives there is nothing to ask Docker."""
        return self._proc is not None and self._proc.returncode is None

    async def running(self) -> bool:
        if self._connected():
            return True
        code, out = await self._docker(
            "inspect", "--format", "{{.State.Running}}", self.name, timeout=15
        )
        return code == 0 and out.strip() == "true"

    async def _label(self, kind: str, name: str) -> str | None:
        """The image revision a container or image was made from; None when it doesn't exist."""
        code, out = await self._docker(
            kind, "inspect", "--format", f'{{{{index .Config.Labels "{REV_LABEL}"}}}}', name,
            timeout=15,
        )  # fmt: skip
        return out.strip().replace("<no value>", "") if code == 0 else None

    async def start(self) -> bool:
        """Have the box running. True when it wasn't: it shows an empty page then."""
        if self._current and self._connected():
            return False
        async with self._starting:
            return await self._start()

    async def _start(self) -> bool:
        rev = image_revision()
        if await self.running():
            # one made from an older image is replaced (the profile volume keeps sign-ins)
            if not rev or await self._label("container", self.name) == rev:
                await self.call({"op": "ping"}, timeout=10)
                self._current = True
                return False
            await self.stop()
        await self._docker("rm", "-f", self.name, timeout=30)  # a stopped or outdated one
        have = await self._label("image", self.image)
        if have is None or (rev and have != rev):
            await self._build()
        args = [
            "run", "-d", "--name", self.name,
            "--read-only",
            "--tmpfs", "/tmp:size=256m,mode=1777",
            "--tmpfs", "/run:size=8m",
            "--tmpfs", "/home/gary/.cache:uid=1000,gid=1000,size=256m",
            "--tmpfs", "/home/gary/.config:uid=1000,gid=1000,size=32m",
            "--tmpfs", "/home/gary/.local:uid=1000,gid=1000,size=32m",
            "--tmpfs", "/home/gary/.pki:uid=1000,gid=1000,size=8m",
            "--cap-drop", "ALL",
            # only for the root entrypoint's firewall, then dropped from every set
            "--cap-add", "NET_ADMIN", "--cap-add", "NET_RAW",
            "--cap-add", "SETUID", "--cap-add", "SETGID",
            "--security-opt", "no-new-privileges",
            "--init", "--pids-limit", "1024", "--memory", f"{self.memory()}m",
            "--cpus", "1.5",
            "--shm-size", "256m",
            "--dns", "1.1.1.1", "--dns", "9.9.9.9",
            "-v", f"{self.volumes[0]}:/home/gary/profile",
            "-v", f"{self.volumes[1]}:/home/gary/Downloads",
            "-e", f"GARY_HOST_ADDRS={' '.join(host_addresses())}",
            "-e", f"GARY_COMPUTER_WIDTH={self.width}",
            "-e", f"GARY_COMPUTER_HEIGHT={self.height}",
            "--label", "gary.computer=1",
            "--label", f"{REV_LABEL}={image_revision()}",
        ]  # fmt: skip
        if self.testsite:
            args += ["-e", "GARY_COMPUTER_TESTSITE=1"]
        code, out = await self._docker(*args, self.image)
        if code != 0:
            raise ComputerError(f"Gary's computer didn't start: {out.strip()[-300:]}")
        for _ in range(60):
            try:
                await self.call({"op": "ping"}, timeout=10)
                self._current = True
                return True
            except ComputerError:
                await asyncio.sleep(0.5)
        raise ComputerError("Gary's computer started but doesn't answer.")

    async def _build(self) -> None:
        """Build the image when it is missing (a fresh install, or a `docker image prune` that
        removed it while no container used it). Its files ship inside the package."""
        context = image_context()
        if context is None:
            raise ComputerError(
                f"The image {self.image} isn't built and its files aren't here. Build it with "
                f"`docker build -t {self.image} scripts/computer`."
            )
        code, out = await self._docker(
            "build", "-t", self.image, "--label", f"{REV_LABEL}={image_revision(context)}",
            str(context), timeout=1200,
        )  # fmt: skip
        if code != 0:
            raise ComputerError(f"Building the image {self.image} failed: {out.strip()[-300:]}")

    async def stop(self) -> None:
        # the browser first, cleanly: a killed Chromium loses cookies it hadn't written yet
        with contextlib.suppress(ComputerError, OSError, ValueError):
            if await self.running():
                await self.call({"op": "close_browser"}, timeout=15)
        await self._close_rpc()
        await self._docker("rm", "-f", self.name, timeout=30)

    async def reset(self) -> None:
        """Stop it and wipe the browser profile and downloads (sign-ins, cookies)."""
        await self.stop()
        for volume in self.volumes:
            await self._docker("volume", "rm", "-f", volume, timeout=30)

    async def stats(self) -> dict[str, Any]:
        code, out = await self._docker(
            "stats", "--no-stream", "--format", "{{json .}}", self.name, timeout=20
        )
        if code != 0:
            return {}
        try:
            data = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {}
        return {"memory": data.get("MemUsage", ""), "cpu": data.get("CPUPerc", "")}

    # rpc ------------------------------------------------------------------------------------

    async def _close_rpc(self) -> None:
        proc, self._proc = self._proc, None
        self._current = False
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await proc.wait()

    async def _rpc(self) -> asyncio.subprocess.Process:
        if self._proc is None or self._proc.returncode is not None:
            self._proc = await asyncio.create_subprocess_exec(
                "docker", "exec", "-i", "-u", "1000", self.name, *RPC,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=32 * 1024 * 1024,
            )  # fmt: skip
        return self._proc

    async def call(self, request: dict[str, Any], timeout: float = 30) -> dict[str, Any]:  # noqa: ASYNC109
        """One request to computerd.py, which ends each in its own time (28 s at most, plus the
        seconds a wait asks for); ``timeout`` is for a computerd.py that is stuck itself."""
        async with self._lock:
            proc = await self._rpc()
            self._seq += 1
            line = json.dumps({**request, "id": self._seq}) + "\n"
            assert proc.stdin is not None and proc.stdout is not None
            try:
                async with asyncio.timeout(timeout):
                    proc.stdin.write(line.encode())
                    await proc.stdin.drain()
                    while raw := await proc.stdout.readline():
                        answer = json.loads(raw)
                        # an answer to a step the owner stopped is still in the pipe: not this one's
                        if answer.get("id") in (self._seq, None):
                            break
            except TimeoutError as exc:
                await self._close_rpc()
                raise ComputerError(
                    f"Gary's computer didn't answer within {timeout:.0f} seconds. The connection "
                    "to it starts afresh with the next step. Open the page again."
                ) from exc
            except (ConnectionError, BrokenPipeError):
                raw = b""
            if not raw:
                await self._close_rpc()
                raise ComputerStopped("Gary's computer stopped.")
            notes = [str(n) for n in answer.pop("notes", None) or []]
            if not answer.get("ok"):
                raise ComputerError(str(answer.get("error") or "the computer failed"), notes)
            if notes:
                answer["notes"] = notes
            return answer
