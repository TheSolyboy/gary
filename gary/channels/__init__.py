"""Talking to Gary from Telegram and Discord, inside ``gary serve``.

Each channel is off by default and runs when ``[channels.<name>] enabled = true`` and its bot
token is in ``.env`` (GARY_TELEGRAM_TOKEN, GARY_DISCORD_TOKEN). The manager starts and stops
them when the settings or the tokens change, without a restart.
"""

from __future__ import annotations

import os
from typing import Any

from gary.channels.base import Channel, ChannelStatus
from gary.config import CHANNEL_TOKENS, CHANNELS, Config

# Fake transports for the tests: name -> httpx transport.
TRANSPORTS: dict[str, Any] = {}


def _make(name: str, settings: Any, token: str, app: Any) -> Channel:
    if name == "telegram":
        from gary.channels.telegram import Telegram

        return Telegram(settings, token, app, transport=TRANSPORTS.get(name))
    from gary.channels.discord import Discord

    return Discord(settings, token, app, transport=TRANSPORTS.get(name))


class ChannelManager:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.running: dict[str, Channel] = {}
        self._keys: dict[str, tuple[Any, str]] = {}  # what each running channel was started with

    def _wanted(self, config: Config) -> dict[str, tuple[Any, str]]:
        out = {}
        for name in CHANNELS:
            settings = config.channels.get(name)
            token = os.environ.get(CHANNEL_TOKENS[name], "").strip()
            if settings is not None and settings.enabled and token:
                out[name] = (settings, token)
        return out

    async def apply(self, config: Config) -> None:
        """Start, stop or restart channels so they match the config and the tokens."""
        wanted = self._wanted(config)
        for name in list(self.running):
            if self._keys.get(name) != wanted.get(name):
                await self.running.pop(name).stop()
                self._keys.pop(name, None)
        for name, (settings, token) in wanted.items():
            if name not in self.running:
                channel = _make(name, settings, token, self.app)
                self.running[name] = channel
                self._keys[name] = (settings, token)
                channel.start()

    async def aclose(self) -> None:
        for channel in list(self.running.values()):
            await channel.stop()
        self.running.clear()
        self._keys.clear()

    def status(self, config: Config) -> list[dict[str, Any]]:
        out = []
        for name in CHANNELS:
            settings = config.channels[name]
            channel = self.running.get(name)
            status = channel.status if channel else ChannelStatus(enabled=settings.enabled)
            out.append(
                {
                    "name": name,
                    "enabled": settings.enabled,
                    "allow": list(settings.allow),
                    "agent": settings.agent,
                    "token": bool(os.environ.get(CHANNEL_TOKENS[name], "").strip()),
                    "running": channel is not None,
                    "connected": status.connected,
                    "bot": status.bot,
                    "last_error": status.last_error,
                    "last_error_at": status.last_error_at,
                }
            )
        return out

    async def test(self, config: Config, name: str) -> str:
        """Send a test message; works with the channel switched off too, given a token."""
        channel = self.running.get(name)
        if channel is not None:
            return await channel.send_test()
        token = os.environ.get(CHANNEL_TOKENS[name], "").strip()
        if not token:
            raise ValueError("there is no bot token yet")
        probe = _make(name, config.channels[name], token, self.app)
        try:
            return await probe.send_test()
        finally:
            await probe.stop()
