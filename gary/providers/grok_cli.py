"""xAI's own ``grok`` command, held to being a model and nothing more.

A Grok subscription (SuperGrok, X Premium+, The X Subscription) may be used from other programs
through Grok Build's CLI: xAI documents it for "scripts or bots, or through the Agent Client
Protocol (ACP) in other apps" (https://docs.x.ai/build/overview and
https://docs.x.ai/build/cli/headless-scripting). Gary therefore never touches the login's tokens
or xAI's servers itself: the CLI signs in, refreshes and sends, and Gary talks ACP to it.

The CLI is an agent with a shell and file tools of its own. None of them may be used here, since
Gary's approvals and sandbox would not see them. What holds it:

- its own home (``<GARY_HOME>/grok``), an empty working folder, and an environment made from a
  short list, so no key, config, plugin, hook or MCP server of the owner's is picked up;
- ``LOCKED``: every feature with tools off, every built-in tool denied, no API key accepted;
- a session profile (``PROFILE``) whose only tool is the one that calls Gary's tools, and Gary
  answers those calls itself (``gary.providers.grok``);
- every request from the CLI that is not one of those calls is refused.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from gary.config import ProviderConfig, gary_home
from gary.strings import t

INSTALL = "curl -fsSL https://x.ai/cli/install.sh | bash"
START_SECONDS = 45.0
CALL_SECONDS = 45.0
LOGIN_SECONDS = 15 * 60
LOG_LIMIT = 5 * 1024 * 1024  # the CLI never trims its log
LINE_LIMIT = 64 * 1024 * 1024  # one line of the protocol can carry a whole chat's images

# config.toml and requirements.toml in the CLI's home. The second one pins what can be pinned.
LOCKED = """\
# Written by Gary each time it starts grok. Changes here are lost.
[cli]
auto_update = false
use_leader = false
session_registry = false

[auth]
preferred_method = "oidc"
disable_api_key_auth = true

[features]
telemetry = "off"
feedback = false
title_refresh = false
turn_summary = false
session_recap = false
session_search = false
backend_tools = false
image_gen = false
video_gen = false
web_fetch = false
write_file = false
ask_user_question = false
auto_wake = false
campaigns = false
codebase_indexing = false
lsp_tools = false
voice_mode = false

[workflows]
enabled = false

[subagents]
enabled = false

[memory]
enabled = false

[memory_v2]
enabled = false

[managed_mcps]
enabled = false

[telemetry]
trace_upload = false

[session]
auto_compact_threshold_percent = 100
load_envrc = false

[ui]
permission_mode = "ask"
yolo = false

[permission]
deny = ["Bash", "Edit", "Write", "Read", "Grep", "WebFetch"]
"""

# What of Gary's environment the CLI gets. No keys: XAI_API_KEY would be billed per token.
ENVIRONMENT = (
    "PATH", "LANG", "LC_ALL", "TZ", "TMPDIR", "SYSTEMROOT", "TEMP", "TMP",
    "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR",
)  # fmt: skip

SERVER = "gary"  # the name Gary's tools have in the CLI: gary__terminal
CALL_TOOL = "use_tool"


# The agent a session runs as: one tool, which reaches Gary's tools and nothing else. The CLI wants
# at least one, so a request without tools has it too, with nothing behind it.
PROFILE: dict[str, Any] = {
    "name": "gary",
    "description": "Gary",
    "promptMode": "full",
    "toolConfig": {"tools": [{"id": f"GrokBuild:{CALL_TOOL}"}]},
    "injectDefaultTools": False,
    "discoverSkills": False,
    "inheritSkills": False,
    "agentsMd": False,
    "permissionMode": "default",
    "userMessageTemplate": {"custom": " "},
}


class GrokError(Exception):
    """The CLI could not do what was asked. ``status`` is xAI's HTTP status when known."""

    def __init__(self, message: str, *, status: int | None = None, gone: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.gone = gone  # the process ended


def home() -> Path:
    """The CLI's home, Gary's own: the login here is never shared with ``~/.grok``."""
    return gary_home() / "grok"


def find(config: ProviderConfig | None = None) -> str | None:
    """The ``grok`` command: the provider's ``command``, the PATH, or where xAI installs it."""
    named = str((config.options if config else {}).get("command") or "").strip()
    if named:
        return shutil.which(os.path.expanduser(named))
    found = shutil.which("grok")
    if found:
        return found
    for path in (Path.home() / ".grok/bin/grok", Path.home() / ".local/bin/grok"):
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def signed_in() -> bool:
    """Whether Gary's own Grok login is there. Reads no more than that a login exists."""
    try:
        data = json.loads((home() / "auth.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and any(
        isinstance(entry, dict) and entry.get("key") and entry.get("auth_mode") == "oidc"
        for entry in data.values()
    )


def forget() -> bool:
    """Take the login away. True when there was one."""
    path = home() / "auth.json"
    existed = path.is_file()
    path.unlink(missing_ok=True)
    return existed


def forget_models() -> None:
    """Drop the CLI's saved model list, so that its next start asks xAI."""
    (home() / "models_cache.json").unlink(missing_ok=True)


def prepare() -> Path:
    """Write the locked-down settings and return the working folder, which stays empty."""
    from gary.configedit import write_atomic

    root = home()
    work = root / "work"
    work.mkdir(parents=True, exist_ok=True)
    for folder in (root, work):
        with contextlib.suppress(OSError):
            os.chmod(folder, 0o700)
    for name in ("config.toml", "requirements.toml"):
        write_atomic(root / name, LOCKED, mode=0o600)
    log = root / "logs" / "unified.jsonl"
    with contextlib.suppress(OSError):
        if log.stat().st_size > LOG_LIMIT:
            log.unlink()
    return work.resolve()


def environment(config: ProviderConfig | None = None) -> dict[str, str]:
    env = {name: os.environ[name] for name in ENVIRONMENT if os.environ.get(name)}
    env.update(
        HOME=str(home()),  # nothing of the owner's other agents is looked up
        GROK_HOME=str(home()),
        GROK_DISABLE_AUTOUPDATER="1",
        GROK_TELEMETRY_ENABLED="false",
    )
    base = config.base_url if config else None
    if base:  # a stand-in for xAI in tests, or a proxy of the owner's
        env["GROK_CLI_CHAT_PROXY_BASE_URL"] = env["GROK_XAI_API_BASE_URL"] = base
    return env


# signing in ----------------------------------------------------------------------------------

_LINK = re.compile(r"https://[^\s\x1b]+")
_CODE = re.compile(r"^\s*([A-Z0-9]{3,8}-[A-Z0-9]{3,8})\s*$")


def _is_xai(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in ("x.ai", "grok.com"))


def device_login(
    show: Callable[[str, str], None],
    *,
    config: ProviderConfig | None = None,
    stop: threading.Event | None = None,
) -> None:
    """Sign in with a code the owner confirms at x.ai. ``show`` gets the link and the code.

    Blocks until xAI says yes, ``stop`` is set, or the code runs out. What the CLI prints is
    read for the link and the code only, and never kept.
    """
    command = find(config)
    if command is None:
        raise GrokError(t("grok.not_installed", command=INSTALL))
    work = prepare()
    before = _stamp()
    process = subprocess.Popen(
        [command, "login", "--device-auth"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=environment(config),
        cwd=work,
        text=True,
        errors="replace",
    )
    done = threading.Event()

    def watch() -> None:
        waited = 0.0
        while not done.wait(0.2):
            waited += 0.2
            if waited > LOGIN_SECONDS or (stop is not None and stop.is_set()):
                process.kill()
                return

    threading.Thread(target=watch, daemon=True).start()
    link = code = ""
    try:
        assert process.stdout is not None
        for line in process.stdout:
            if not link and (found := _LINK.search(line)) and _is_xai(found[0]):
                link = found[0]
            elif not code and (match := _CODE.match(line)):
                code = match[1]
                if link:
                    show(link, code)
        status = process.wait()
    finally:
        done.set()
        if process.poll() is None:
            process.kill()
            process.wait()
    if stop is not None and stop.is_set():
        raise GrokError(t("setup.cancelled_login"))
    if status != 0 or not signed_in() or _stamp() == before:
        raise GrokError(t("grok.login_failed"))


def _stamp() -> int:
    try:
        return (home() / "auth.json").stat().st_mtime_ns
    except OSError:
        return 0


# talking to it -------------------------------------------------------------------------------

Answer = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
Heard = Callable[[str, dict[str, Any]], None]


class Refused(Exception):
    """A request from the CLI that Gary does not take part in."""


class GrokProcess:
    """One ``grok agent stdio``: JSON-RPC, a line each way.

    ``answer`` is asked for each request the CLI makes, ``heard`` gets each notification, and
    ``ended`` is called once when the process is gone.
    """

    def __init__(
        self,
        config: ProviderConfig | None = None,
        *,
        answer: Answer | None = None,
        heard: Heard | None = None,
        ended: Callable[[], None] | None = None,
    ) -> None:
        self._config = config
        self._answer = answer
        self._heard = heard
        self._ended = ended
        self._process: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._waiting: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._answers: set[asyncio.Task[None]] = set()
        self._next = 0
        self.work = Path()
        self.models: dict[str, Any] = {}

    @property
    def alive(self) -> bool:
        return (
            self._process is not None
            and self._process.returncode is None
            and self._reader is not None
            and not self._reader.done()
        )

    async def start(self) -> None:
        command = find(self._config)
        if command is None:
            raise GrokError(t("grok.not_installed", command=INSTALL))
        if not signed_in():
            raise GrokError(t("grok.signed_out"), status=401)
        self.work = await asyncio.to_thread(prepare)
        try:
            self._process = await asyncio.create_subprocess_exec(
                command,
                "agent",
                "--no-leader",
                "stdio",
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,  # its log can name the account
                env=environment(self._config),
                cwd=self.work,
                limit=LINE_LIMIT,
            )
        except OSError as exc:
            raise GrokError(t("grok.no_start", error=exc.strerror or exc)) from exc
        self._reader = asyncio.create_task(self._read())
        try:
            hello = await self.call(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientCapabilities": {
                        "fs": {"readTextFile": False, "writeTextFile": False},
                        "terminal": False,
                    },
                },
                seconds=START_SECONDS,
            )
            meta = hello.get("_meta") or {}
            if not meta.get("x.ai/mcp/sdk"):
                raise GrokError(t("grok.too_old", command="grok update"))
            self._keep_models(meta.get("modelState"))
            methods = {m.get("id") for m in hello.get("authMethods") or []}
            if "cached_token" not in methods:
                raise GrokError(t("grok.signed_out"), status=401)
            await self.call(
                "authenticate",
                {"methodId": "cached_token", "_meta": {"headless": True}},
                seconds=START_SECONDS,
            )
        except BaseException:
            await self.close()
            raise

    def _keep_models(self, state: Any) -> None:
        if isinstance(state, dict) and state.get("availableModels"):
            self.models = state

    async def call(
        self, method: str, params: dict[str, Any], *, seconds: float | None = CALL_SECONDS
    ) -> dict[str, Any]:
        """One request, and its result. ``seconds`` None waits as long as the process lives."""
        if self._process is None or not self.alive:
            raise GrokError(t("grok.stopped"), gone=True)
        self._next += 1
        number = self._next
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._waiting[number] = future
        self._send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        try:
            async with asyncio.timeout(seconds):
                reply = await future
        except TimeoutError as exc:
            raise GrokError(t("grok.no_answer"), gone=True) from exc
        finally:
            self._waiting.pop(number, None)
        if "error" in reply:
            raise _error(reply["error"])
        result = reply.get("result")
        return result if isinstance(result, dict) else {}

    def tell(self, method: str, params: dict[str, Any]) -> None:
        """A notification: nothing comes back."""
        if self.alive:
            self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _send(self, message: dict[str, Any]) -> None:
        assert self._process is not None and self._process.stdin is not None
        with contextlib.suppress(ConnectionError, RuntimeError):
            self._process.stdin.write((json.dumps(message) + "\n").encode())

    async def _read(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        try:
            while line := await self._process.stdout.readline():
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if isinstance(message, dict):
                    self._take(message)
        except (ConnectionError, ValueError):
            pass  # a line past the limit: the stream cannot be followed any more
        finally:
            with contextlib.suppress(ProcessLookupError):
                self._process.kill()
            for future in self._waiting.values():
                if not future.done():
                    future.set_exception(GrokError(t("grok.stopped"), gone=True))
            if self._ended is not None:
                self._ended()

    def _take(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        params = message.get("params")
        params = params if isinstance(params, dict) else {}
        if method is None:
            future = self._waiting.get(message.get("id"))  # type: ignore[arg-type]
            if future is not None and not future.done():
                future.set_result(message)
            return
        name = str(method).removeprefix("_")  # ACP marks extensions with an underscore
        if "id" in message:
            task = asyncio.create_task(self._reply(message["id"], name, params))
            self._answers.add(task)
            task.add_done_callback(self._answers.discard)
            return
        if name == "x.ai/models/update":
            self._keep_models(params)
        if self._heard is not None:
            self._heard(name, params)

    async def _reply(self, number: Any, method: str, params: dict[str, Any]) -> None:
        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": number}
        try:
            if self._answer is None:
                raise Refused
            reply["result"] = await self._answer(method, params)
        except Refused:
            reply["error"] = {"code": -32601, "message": "Gary does not offer this"}
        if self.alive:
            self._send(reply)

    async def close(self) -> None:
        for task in list(self._answers):
            task.cancel()
        process = self._process
        if process is None:
            return
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
        with contextlib.suppress(Exception):
            await process.wait()
        if self._reader is not None:
            with contextlib.suppress(Exception):
                await self._reader


def _error(error: Any) -> GrokError:
    """The CLI's error as one sentence with xAI's status. The detail it adds below the first
    line (address, account kind) is left out."""
    error = error if isinstance(error, dict) else {}
    data = error.get("data")
    status = None
    message = str(error.get("message") or "")
    if isinstance(data, dict):
        message = str(data.get("message") or message)
        raw = data.get("http_status")
        status = raw if isinstance(raw, int) else None
    elif isinstance(data, str) and data:
        message = data
    message = message.strip().split("\n", 1)[0][:300]
    if status is None and (found := re.search(r"\bstatus (\d{3})\b", message)):
        status = int(found[1])
    if status is None and error.get("code") == -32000:
        status = 401  # ACP's "authentication required"
    if status is None and error.get("code") == -32003:
        status = 429
    return GrokError(message, status=status)


# questions outside a chat ----------------------------------------------------------------------


@dataclass(frozen=True)
class GrokModel:
    id: str
    window: int | None
    efforts: tuple[str, ...]


def parse_models(state: dict[str, Any]) -> list[GrokModel]:
    out = []
    for entry in state.get("availableModels") or []:
        if not isinstance(entry, dict) or not entry.get("modelId"):
            continue
        meta = entry.get("_meta") if isinstance(entry.get("_meta"), dict) else {}
        window = meta.get("totalContextTokens")
        efforts = tuple(
            str(e.get("value") or e.get("id"))
            for e in meta.get("reasoningEfforts") or []
            if isinstance(e, dict)
        )
        out.append(
            GrokModel(
                str(entry["modelId"]),
                window if isinstance(window, int) and window > 0 else None,
                efforts,
            )
        )
    current = str(state.get("currentModelId") or "")
    return sorted(out, key=lambda m: m.id != current)  # xAI's default first, then its order


WINDOWS_FILE = "windows.json"


def keep_windows(models: list[GrokModel], root: Path | None = None) -> None:
    """Remember each model's context window, for the meter and for compaction."""
    from gary.configedit import write_atomic

    windows = {m.id: m.window for m in models if m.window}
    if windows:
        with contextlib.suppress(OSError):
            write_atomic((root or home()) / WINDOWS_FILE, json.dumps(windows), mode=0o600)


def window(model: str, gary: Path | None) -> int | None:
    root = gary / "grok" if gary is not None else home()
    try:
        value = json.loads((root / WINDOWS_FILE).read_text(encoding="utf-8")).get(model)
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, int) and value > 0 else None


async def models_now(process: GrokProcess) -> list[GrokModel]:
    """The account's models, as xAI lists them right now."""
    answer = await process.call("_x.ai/models/list", {})
    answer = answer.get("result") if isinstance(answer.get("result"), dict) else answer
    models = parse_models(answer) or parse_models(process.models)
    await asyncio.to_thread(keep_windows, models)
    return models


def list_models(config: ProviderConfig | None = None) -> list[str]:
    """The same, from a thread: starts the CLI, asks, and ends it."""

    async def ask() -> list[str]:
        process = GrokProcess(config)
        try:
            await asyncio.to_thread(forget_models)
            await process.start()
            return [m.id for m in await models_now(process)]
        finally:
            await process.close()

    return asyncio.run(ask())


def ask_billing(config: ProviderConfig | None = None) -> dict[str, Any]:
    """The plan's usage as xAI counts it, from a thread."""

    async def ask() -> dict[str, Any]:
        process = GrokProcess(config)
        try:
            await process.start()
            return await process.call("_x.ai/billing", {})
        finally:
            await process.close()

    return asyncio.run(ask())
