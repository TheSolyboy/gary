"""Push to the iPhone app through Apple's APNs.

Five things send a notification: a job delivered into its Inbox chat (titled with the job's
name, with the first line of what it delivered; ``inbox_message``), Gary needs
an approval (with Approve and Deny, which the app answers straight from the notification), Gary
asks a question (clarify; the turn waits for the answer in the app), Gary wrote in the
orchestrator without being asked (``orchestrator_message``), and a turn finished while the app was
in the background (the app says which session it watches when it goes there). Tapping one
opens its session.

Off until configured. ``[push]`` in config.toml names the token key from the Apple developer
account (a ``.p8`` file kept in Gary's home, never in a repo), its key id, the team id and the
app's bundle id. The phones that want notifications register with ``POST /v1/devices`` and are
kept in ``devices.json`` in Gary's home.

APNs speaks HTTP/2 and wants a JWT signed with ES256, so this needs the ``push`` extra (``h2``
and ``cryptography``); both are imported when the first notification goes.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from gary.config import PushConfig

PRODUCTION_URL = "https://api.push.apple.com"
SANDBOX_URL = "https://api.sandbox.push.apple.com"
# APNs refuses a token older than an hour and too many new ones: make one every 50 minutes.
TOKEN_SECONDS = 50 * 60
APPROVAL_CATEGORY = "GARY_APPROVAL"
DEVICES_FILE = "devices.json"
ENVIRONMENTS = ("production", "sandbox")
_TOKEN = re.compile(r"[0-9a-fA-F]{32,200}")


@dataclass
class Device:
    token: str
    name: str = ""
    environment: str = "production"
    # the session whose turn should notify when it ends (the app is in the background)
    watch: str | None = None
    updated_at: float = 0.0


class DeviceError(ValueError):
    pass


def check_device(body: dict[str, Any]) -> Device:
    token = str(body.get("token") or "").strip()
    if not _TOKEN.fullmatch(token):
        raise DeviceError("token must be the device token in hex")
    environment = str(body.get("environment") or "production")
    if environment not in ENVIRONMENTS:
        raise DeviceError(f"environment must be one of {', '.join(ENVIRONMENTS)}")
    watch = body.get("watch")
    if watch is not None and not isinstance(watch, str):
        raise DeviceError("watch must be a session id or null")
    return Device(
        token=token.lower(),
        name=str(body.get("name") or "")[:80],
        environment=environment,
        watch=watch or None,
        updated_at=time.time(),
    )


class DeviceStore:
    """The phones that want notifications, in ``devices.json`` in Gary's home (mode 600: a
    device token is not a secret, but it is nobody else's business)."""

    def __init__(self, home: Path) -> None:
        self.path = home / DEVICES_FILE

    def all(self) -> list[Device]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        devices = []
        for entry in raw if isinstance(raw, list) else []:
            with contextlib.suppress(TypeError):
                devices.append(Device(**entry))
        return devices

    def save(self, device: Device) -> Device:
        devices = [d for d in self.all() if d.token != device.token]
        devices.append(device)
        self._write(devices)
        return device

    def remove(self, token: str) -> bool:
        devices = self.all()
        kept = [d for d in devices if d.token != token.lower()]
        if len(kept) != len(devices):
            self._write(kept)
        return len(kept) != len(devices)

    def unwatch(self, token: str) -> None:
        devices = self.all()
        changed = [replace(d, watch=None) if d.token == token else d for d in devices]
        if changed != devices:
            self._write(changed)

    def _write(self, devices: list[Device]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump([asdict(d) for d in devices], handle, indent=2)
        os.replace(temp, self.path)
        with contextlib.suppress(OSError):
            os.chmod(self.path, 0o600)


# --- the token APNs wants -------------------------------------------------------------------


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_token(key_pem: bytes, key_id: str, team_id: str, now: int | None = None) -> str:
    """A JWT for APNs: ES256, the key id in the header, the team id and the time in the claims."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils

    key = serialization.load_pem_private_key(key_pem, password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise ValueError("the APNs key must be an EC (P-256) key, as Apple's .p8 files are")
    header = _b64(json.dumps({"alg": "ES256", "kid": key_id}, separators=(",", ":")).encode())
    claims = _b64(
        json.dumps({"iss": team_id, "iat": int(now or time.time())}, separators=(",", ":")).encode()
    )
    signing_input = f"{header}.{claims}".encode("ascii")
    r, s = utils.decode_dss_signature(key.sign(signing_input, ec.ECDSA(hashes.SHA256())))
    signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{header}.{claims}.{_b64(signature)}"


# --- what a notification says ---------------------------------------------------------------


def payload(
    kind: str,
    title: str,
    body: str,
    *,
    session: str | None = None,
    approval: str | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    aps: dict[str, Any] = {"alert": {"title": title, "body": body}, "sound": "default"}
    if session:
        aps["thread-id"] = session
    if category:
        aps["category"] = category
    data: dict[str, Any] = {"aps": aps, "kind": kind}
    if session:
        data["session"] = session
    if approval:
        data["approval"] = approval
    return data


def first_line(text: str, limit: int = 160) -> str:
    for line in text.splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"
    return ""


def approval_message(agent: str, session: str, event: dict[str, Any]) -> dict[str, Any]:
    reason = str(event.get("reason") or "").strip()
    why = str(event.get("trust_reason") or "").strip()
    if why and why != reason:
        reason = f"{reason}. {why}" if reason else why
    summary = str(event.get("summary") or "").strip()
    body = f"{reason}: {summary}" if reason and summary else reason or summary or "A tool waits."
    return payload(
        "approval",
        f"{agent} needs an answer",
        first_line(body, 200),
        session=session,
        approval=str(event.get("id") or ""),
        category=APPROVAL_CATEGORY,
    )


def question_message(agent: str, session: str, event: dict[str, Any]) -> dict[str, Any]:
    """The model asks something (clarify) and the turn waits: a tap opens the chat to answer."""
    question = first_line(str(event.get("question") or ""), 200) or "A question waits."
    return payload("question", f"{agent} asks", question, session=session)


def turn_message(
    agent: str, session: str, title: str, events: list[dict[str, Any]]
) -> dict[str, Any]:
    closing = events[-1].get("type") if events else None
    errors = [e for e in events if e.get("type") == "turn_error"]
    text = "".join(str(e.get("text") or "") for e in events if e.get("type") == "text_delta")
    if closing == "interrupted":
        head, body = f"{agent} stopped", title or "The turn was interrupted."
    elif errors:
        head, body = f"{agent} ran into a problem", first_line(str(errors[-1].get("message") or ""))
    else:
        head, body = f"{agent} is done", first_line(text) or title or "The turn is finished."
    return payload("turn", head, body, session=session)


def orchestrator_message(agent: str, session: str, answer: str) -> dict[str, Any]:
    """Gary wrote in the orchestrator by himself: his name and the first line. A tap opens it."""
    return payload("turn", agent, first_line(answer, 200), session=session)


def job_message(
    name: str, status: str, output: str, error: str | None, session: str | None
) -> dict[str, Any]:
    if error or status != "ok":
        return payload(
            "job", f"Job failed: {name}", first_line(error or output) or status, session=session
        )
    return payload(
        "job", f"Job finished: {name}", first_line(output) or "No answer.", session=session
    )


def inbox_message(
    name: str, status: str, output: str, error: str | None, session: str
) -> dict[str, Any]:
    """A job delivered into its chat in the Inbox: the job's name, the answer's first line.
    A tap opens that chat (``session``)."""
    if error or status != "ok":
        body = f"Failed: {first_line(error or output) or status}"
    else:
        body = first_line(output) or "Delivered to the Inbox."
    return payload("job", name, body, session=session)


# --- sending --------------------------------------------------------------------------------


@dataclass
class Sent:
    device: str
    status: int
    reason: str = ""


@dataclass
class Pusher:
    """Sends notifications to the registered phones. Never raises into the caller: a push that
    fails is logged in ``last_error`` and the turn or job goes on."""

    config: PushConfig
    home: Path
    devices: DeviceStore = field(init=False)
    last_error: str | None = None
    sent: list[Sent] = field(default_factory=list)  # the latest few, for tests and status
    _client: Any = None
    _token: tuple[str, float] | None = None
    _tasks: set[asyncio.Task[Any]] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.devices = DeviceStore(self.home)

    @property
    def enabled(self) -> bool:
        return self.config.ready

    def _auth(self) -> str:
        now = time.time()
        if self._token is None or now - self._token[1] > TOKEN_SECONDS:
            pem = self.config.key_path(self.home).read_bytes()
            self._token = (make_token(pem, self.config.key_id, self.config.team_id, int(now)), now)
        return self._token[0]

    def _http(self) -> Any:
        if self._client is None:
            import httpx2

            plain = bool(self.config.url and self.config.url.startswith("http://"))
            # Apple's servers: HTTP/2 over TLS. A test server on http://: HTTP/2 straight away.
            self._client = httpx2.AsyncClient(http2=True, http1=not plain, timeout=15)
        return self._client

    def _base(self, device: Device) -> str:
        if self.config.url:
            return self.config.url.rstrip("/")
        return SANDBOX_URL if device.environment == "sandbox" else PRODUCTION_URL

    async def send(
        self, device: Device, data: dict[str, Any], *, collapse: str | None = None
    ) -> Sent:
        headers = {
            "authorization": f"bearer {self._auth()}",
            "apns-topic": self.config.topic,
            "apns-push-type": "alert",
            "apns-priority": "10",
        }
        if collapse:
            headers["apns-collapse-id"] = collapse[:64]
        url = f"{self._base(device)}/3/device/{device.token}"
        response = await self._http().post(url, content=json.dumps(data).encode(), headers=headers)
        reason = ""
        if response.status_code != 200:
            with contextlib.suppress(ValueError):
                reason = str(response.json().get("reason") or "")
        sent = Sent(device.token, response.status_code, reason)
        # The phone deleted the app, or the token is from another environment: forget it.
        if response.status_code == 410 or reason in ("BadDeviceToken", "Unregistered"):
            self.devices.remove(device.token)
        self.sent = [*self.sent[-19:], sent]
        return sent

    async def notify(
        self,
        data: dict[str, Any],
        *,
        only: Callable[[Device], bool] | None = None,
        collapse: str | None = None,
    ) -> list[Sent]:
        if not self.enabled:
            return []
        out = []
        for device in self.devices.all():
            if only is not None and not only(device):
                continue
            try:
                out.append(await self.send(device, data, collapse=collapse))
            except Exception as exc:  # a notification must never stop a turn or a job
                self.last_error = f"{type(exc).__name__}: {exc}"
                print(f"gary serve: push failed: {self.last_error}", file=sys.stderr)
        return out

    def spawn(self, data: dict[str, Any], **kwargs: Any) -> None:
        """Send in the background; the caller does not wait."""
        if not self.enabled:
            return
        task = asyncio.get_running_loop().create_task(self.notify(data, **kwargs))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """Wait for the notifications on their way (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def aclose(self) -> None:
        await self.drain()
        if self._client is not None:
            await self._client.aclose()
            self._client = None
