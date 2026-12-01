"""Discord, through its REST API and the gateway (a WebSocket, see ``gary.channels.ws``).

A DM channel, or a server channel where the bot is mentioned, is a Gary session (/new starts
another). Only user ids on the allow-list are answered. Approvals come as two buttons; images
and files sent to the bot go in as attachments. The gateway connection heartbeats, resumes after
a drop when Discord allows it and identifies again when not. ``api_url`` (default
https://discord.com/api/v10) and ``gateway_url`` can point elsewhere; the tests use fakes.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
import re
from typing import Any

import httpx2

from gary.channels.base import Channel, Incoming
from gary.channels.ws import WebSocket, WebSocketClosed
from gary.net import tls_options

API = "https://discord.com/api/v10"
INTENTS = (1 << 9) | (1 << 12) | (1 << 15)  # server messages, DMs, message content
MAX_FILE = 20 * 1024 * 1024
# close codes after which identifying again cannot help
FATAL = {
    4004: "the bot token was refused",
    4013: "invalid intents",
    4014: "an intent is not allowed",
}


class DiscordError(Exception):
    pass


class Discord(Channel):
    name = "discord"
    limit = 1900  # Discord takes 2000

    def __init__(self, settings: Any, token: str, app: Any, *, transport: Any = None) -> None:
        super().__init__(settings, token, app)
        self.base = (settings.api_url or API).rstrip("/")
        self.client = httpx2.AsyncClient(
            timeout=httpx2.Timeout(30, connect=10),
            transport=transport,
            headers={"Authorization": f"Bot {token}", "User-Agent": "DiscordBot (gary, 0.1)"},
            **tls_options(self.base),
        )
        self.me: str = ""
        self.seq: int | None = None
        self.session: str | None = None
        self.resume_url: str | None = None
        self.ws: WebSocket | None = None

    async def rest(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self.client.request(method, self.base + path, **kwargs)
        if response.status_code >= 400:
            raise DiscordError(
                f"{method} {path}: HTTP {response.status_code} {response.text[:200]}"
            )
        return response.json() if response.content else None

    async def _gateway(self) -> str:
        if self.settings.gateway_url:
            return str(self.settings.gateway_url)
        data = await self.rest("GET", "/gateway/bot")
        return str(data["url"])

    async def run(self) -> None:
        url = self.resume_url if self.session and self.resume_url else await self._gateway()
        sep = "&" if "?" in url else "?"
        self.ws = await WebSocket.connect(f"{url}{sep}v=10&encoding=json")
        heart: asyncio.Task[None] | None = None
        try:
            hello = json.loads(await self.ws.recv())
            interval = hello["d"]["heartbeat_interval"] / 1000
            heart = asyncio.create_task(self._heartbeat(interval))
            if self.session and self.seq is not None:
                await self._send(
                    6, {"token": self.token, "session_id": self.session, "seq": self.seq}
                )
            else:
                await self._identify()
            while True:
                event = json.loads(await self.ws.recv())
                if event.get("s") is not None:
                    self.seq = event["s"]
                op = event.get("op")
                if op == 0:
                    await self._dispatch(event.get("t"), event.get("d") or {})
                elif op == 1:
                    await self._send(1, self.seq)
                elif op == 7:  # reconnect and resume
                    return
                elif op == 9:  # invalid session: resumable or not
                    if not event.get("d"):
                        self.session = self.seq = None
                    await asyncio.sleep(random.uniform(1, 3))
                    return
        except WebSocketClosed as exc:
            self.status.connected = False
            if exc.code in FATAL:
                self.session = self.seq = None
                raise DiscordError(FATAL[exc.code]) from exc
            if exc.code in (4007, 4009):  # bad sequence, timed out: start over
                self.session = self.seq = None
            raise
        finally:
            if heart is not None:
                heart.cancel()
            with contextlib.suppress(Exception):
                await self.ws.close(4000)

    async def _identify(self) -> None:
        await self._send(
            2,
            {
                "token": self.token,
                "intents": INTENTS,
                "properties": {"os": "linux", "browser": "gary", "device": "gary"},
            },
        )

    async def _send(self, op: int, data: Any) -> None:
        if self.ws is not None:
            await self.ws.send(json.dumps({"op": op, "d": data}))

    async def _heartbeat(self, interval: float) -> None:
        await asyncio.sleep(interval * random.random())
        while True:
            await self._send(1, self.seq)
            await asyncio.sleep(interval)

    async def _dispatch(self, kind: str | None, data: dict[str, Any]) -> None:
        if kind in ("READY", "RESUMED"):
            if kind == "READY":
                user = data.get("user") or {}
                self.me = str(user.get("id", ""))
                self.status.bot = str(user.get("username") or "bot")
                self.session = data.get("session_id")
                self.resume_url = data.get("resume_gateway_url")
            self.status.connected = True
            self.status.last_error = None
        elif kind == "MESSAGE_CREATE":
            await self._message(data)
        elif kind == "INTERACTION_CREATE":
            await self._interaction(data)

    async def _message(self, data: dict[str, Any]) -> None:
        author = data.get("author") or {}
        if author.get("bot") or str(author.get("id")) == self.me:
            return
        user = str(author.get("id", ""))
        if not self.allowed(user):
            return
        text = str(data.get("content") or "")
        in_server = bool(data.get("guild_id"))
        if in_server:
            mentioned = any(str(m.get("id")) == self.me for m in data.get("mentions") or [])
            if not mentioned:
                return
            text = re.sub(rf"<@!?{re.escape(self.me)}>", "", text).strip()
        files = []
        for item in data.get("attachments") or []:
            if int(item.get("size") or 0) > MAX_FILE:
                continue
            response = await self.client.get(item["url"])
            if response.status_code < 400:
                files.append(
                    (
                        str(item.get("filename") or "file"),
                        response.content,
                        str(item.get("content_type") or "application/octet-stream"),
                    )
                )
        await self.handle(Incoming(str(data["channel_id"]), user, text, files))

    async def _interaction(self, data: dict[str, Any]) -> None:
        if data.get("type") != 3:  # only button presses
            return
        member = data.get("member") or {}
        user = str((member.get("user") or data.get("user") or {}).get("id", ""))
        custom = str((data.get("data") or {}).get("custom_id") or "")
        verdict, _, key = custom.partition(":")
        said = self.answer(key, user, verdict == "a") if verdict in ("a", "d") else "?"
        path = f"/interactions/{data['id']}/{data['token']}/callback"
        if not self.allowed(user):
            await self.rest("POST", path, json={"type": 4, "data": {"content": said, "flags": 64}})
            return
        message = data.get("message") or {}
        await self.rest(
            "POST",
            path,
            json={
                "type": 7,
                "data": {"content": f"{message.get('content', '')}\n\n{said}", "components": []},
            },
        )

    async def send(self, chat: str, text: str) -> None:
        await self.rest("POST", f"/channels/{chat}/messages", json={"content": text})

    async def ask(self, chat: str, text: str, key: str) -> Any:
        buttons = {
            "type": 1,
            "components": [
                {"type": 2, "style": 3, "label": "Approve", "custom_id": f"a:{key}"},
                {"type": 2, "style": 4, "label": "Deny", "custom_id": f"d:{key}"},
            ],
        }
        body = {"content": text, "components": [buttons]}
        return await self.rest("POST", f"/channels/{chat}/messages", json=body)

    async def typing(self, chat: str) -> None:
        await self.rest("POST", f"/channels/{chat}/typing")

    async def send_test(self) -> str:
        if not self.settings.allow:
            raise DiscordError("the allow-list is empty, so there is nobody to send to")
        user = str(self.settings.allow[0])
        dm = await self.rest("POST", "/users/@me/channels", json={"recipient_id": user})
        await self.send(str(dm["id"]), "Gary is connected. This is a test message.")
        return user

    async def stop(self) -> None:
        await super().stop()
        if self.ws is not None:
            with contextlib.suppress(Exception):
                await self.ws.close()
        await self.client.aclose()
