"""Telegram, through the Bot API over plain HTTP (long polling with getUpdates).

A chat with the bot is a Gary session (/new starts another). Only user ids on the allow-list are
answered. Approvals come as an inline keyboard; photos and documents go in as attachments.
``api_url`` (default https://api.telegram.org) can point at a self-hosted Bot API server, and
the tests point it at a fake one.
"""

from __future__ import annotations

from typing import Any

import httpx2

from gary.channels.base import Channel, Incoming
from gary.net import tls_options

API = "https://api.telegram.org"
POLL_SECONDS = 25
MAX_FILE = 20 * 1024 * 1024  # what the Bot API hands out


class TelegramError(Exception):
    pass


class Telegram(Channel):
    name = "telegram"
    limit = 4000  # Telegram takes 4096

    def __init__(self, settings: Any, token: str, app: Any, *, transport: Any = None) -> None:
        super().__init__(settings, token, app)
        self.base = (settings.api_url or API).rstrip("/")
        self.client = httpx2.AsyncClient(
            timeout=httpx2.Timeout(POLL_SECONDS + 15, connect=10),
            transport=transport,
            **tls_options(self.base),
        )
        self.offset = 0

    async def call(self, method: str, **params: Any) -> Any:
        response = await self.client.post(f"{self.base}/bot{self.token}/{method}", json=params)
        try:
            data = response.json()
        except ValueError as exc:
            raise TelegramError(f"{method}: HTTP {response.status_code}") from exc
        if not data.get("ok"):
            raise TelegramError(f"{method}: {data.get('description', response.status_code)}")
        return data.get("result")

    async def run(self) -> None:
        me = await self.call("getMe")
        self.status.bot = "@" + str(me.get("username") or me.get("first_name") or "bot")
        self.status.connected = True
        self.status.last_error = None
        while True:
            updates = await self.call(
                "getUpdates",
                offset=self.offset,
                timeout=POLL_SECONDS,
                allowed_updates=["message", "callback_query"],
            )
            for update in updates or []:
                self.offset = max(self.offset, int(update.get("update_id", 0)) + 1)
                try:
                    await self._update(update)
                except Exception as exc:  # one bad update must not stop the bot
                    self.status.failed(f"{type(exc).__name__}: {exc}")
                    self.status.connected = True

    async def _update(self, update: dict[str, Any]) -> None:
        if "callback_query" in update:
            query = update["callback_query"]
            data = str(query.get("data") or "")
            user = str(query.get("from", {}).get("id", ""))
            verdict, _, key = data.partition(":")
            said = self.answer(key, user, verdict == "a") if verdict in ("a", "d") else "?"
            await self.call("answerCallbackQuery", callback_query_id=query["id"], text=said)
            message = query.get("message") or {}
            if message and self.allowed(user):
                await self.call(
                    "editMessageText",
                    chat_id=message["chat"]["id"],
                    message_id=message["message_id"],
                    text=f"{message.get('text', '')}\n\n{said}",
                )
            return
        message = update.get("message")
        if not message:
            return
        user = str(message.get("from", {}).get("id", ""))
        if not self.allowed(user):
            return
        files = []
        if message.get("photo"):
            biggest = max(message["photo"], key=lambda p: p.get("file_size") or 0)
            files.append(await self._download(biggest["file_id"], None, "image/jpeg"))
        document = message.get("document")
        if document:
            files.append(
                await self._download(
                    document["file_id"],
                    document.get("file_name") or "file",
                    document.get("mime_type") or "application/octet-stream",
                )
            )
        text = message.get("text") or message.get("caption") or ""
        await self.handle(Incoming(str(message["chat"]["id"]), user, text, files))

    async def _download(self, file_id: str, name: str | None, kind: str) -> tuple[str, bytes, str]:
        info = await self.call("getFile", file_id=file_id)
        name = name or str(info["file_path"]).rsplit("/", 1)[-1]  # a photo: Telegram names it
        if int(info.get("file_size") or 0) > MAX_FILE:
            raise TelegramError(f"{name} is too big for the Bot API")
        response = await self.client.get(f"{self.base}/file/bot{self.token}/{info['file_path']}")
        response.raise_for_status()
        return name, response.content, kind

    async def send(self, chat: str, text: str) -> None:
        await self.call("sendMessage", chat_id=chat, text=text)

    async def ask(self, chat: str, text: str, key: str) -> Any:
        keyboard = {
            "inline_keyboard": [
                [
                    {"text": "Approve", "callback_data": f"a:{key}"},
                    {"text": "Deny", "callback_data": f"d:{key}"},
                ]
            ]
        }
        return await self.call("sendMessage", chat_id=chat, text=text, reply_markup=keyboard)

    async def typing(self, chat: str) -> None:
        await self.call("sendChatAction", chat_id=chat, action="typing")

    async def send_test(self) -> str:
        if not self.settings.allow:
            raise TelegramError("the allow-list is empty, so there is nobody to send to")
        me = await self.call("getMe")
        self.status.bot = "@" + str(me.get("username") or "bot")
        user = str(self.settings.allow[0])
        await self.send(user, f"Gary is connected. This is a test from {self.status.bot}.")
        return user

    async def stop(self) -> None:
        await super().stop()
        await self.client.aclose()
