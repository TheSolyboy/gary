"""One sign-in to Grok at a time, started from an app and followed by asking how it goes."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import Any

from gary import grok_plan
from gary.config import Config
from gary.providers import grok_cli


class GrokLogin:
    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stop: threading.Event | None = None
        self._state = "idle"
        self._url = self._code = self._error = ""

    def state(self, config: Config) -> dict[str, Any]:
        entry = grok_plan.provider(config)
        return {
            "installed": grok_cli.find(entry) is not None,
            "install": grok_cli.INSTALL,
            "signed_in": grok_cli.signed_in(),
            "enabled": entry is not None,
            "login": {
                "state": self._state,
                "url": self._url or None,
                "code": self._code or None,
                "error": self._error or None,
            },
        }

    def start(self, config: Config, done: Callable[[], None]) -> None:
        """Begin, unless one is under way: then its link and code are still good."""
        if self._task is not None and not self._task.done():
            return
        self._stop = threading.Event()
        self._state, self._url, self._code, self._error = "starting", "", "", ""
        self._task = asyncio.create_task(self._run(config, self._stop, done))

    async def _run(self, config: Config, stop: threading.Event, done: Callable[[], None]) -> None:
        def show(url: str, code: str) -> None:
            self._url, self._code, self._state = url, code, "waiting"

        try:
            await asyncio.to_thread(
                grok_cli.device_login, show, config=grok_plan.provider(config), stop=stop
            )
            done()
            self._state = "idle"
        except asyncio.CancelledError:
            stop.set()
            raise
        except Exception as exc:  # the app shows it; nothing the CLI printed is in it
            self._state, self._error = ("idle", "") if stop.is_set() else ("failed", str(exc))
        finally:
            self._url = self._code = ""

    def cancel(self) -> None:
        if self._stop is not None:
            self._stop.set()

    async def sign_out(self) -> None:
        self.cancel()
        await asyncio.to_thread(grok_cli.forget)
        grok_plan.reset()
