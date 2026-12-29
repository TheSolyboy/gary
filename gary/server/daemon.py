"""Running ``gary serve``: one long-lived process that holds the agent, the MCP connections and
the job scheduler, and answers on HTTP.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
from collections.abc import Callable

from gary.config import Config
from gary.runtime import Runtime
from gary.server.app import App
from gary.server.http import HttpServer
from gary.server.info import load_or_create_token, remove_info, write_info


async def serve(
    config: Config,
    *,
    host: str | None = None,
    port: int | None = None,
    stop: asyncio.Event | None = None,
    on_ready: Callable[[str, int], None] | None = None,
    runtime: Runtime | None = None,
) -> None:
    """Run until ``stop`` is set, or until SIGINT or SIGTERM when no event is given."""
    host = host or config.serve_host
    stop = stop or _stop_on_signals()
    token = load_or_create_token(config.home)
    runtime = runtime or Runtime(config, can_ask=True)
    app: App | None = None
    server: HttpServer | None = None
    scheduler: asyncio.Task[None] | None = None
    dreams: asyncio.Task[None] | None = None
    main: asyncio.Task[None] | None = None
    try:
        await runtime.start()
        app = App(runtime, token)
        server = HttpServer(app.handle, cors_origins=config.serve_cors_origins)
        bound = await server.start(host, config.serve_port if port is None else port)
        write_info(config.home, host, bound)
        scheduler = asyncio.create_task(app.scheduler.run_forever())
        # the nightly dream ([learning] dream, dream_at); it tells nobody, it writes the log
        dreams = asyncio.create_task(app.dreams.run_forever())
        # the orchestrator is compacted while nobody uses it (docs/design/orchestrator.md)
        main = asyncio.create_task(app.main.run_forever())
        if runtime.store.wipe_waits():
            app.wipe_soon()
        await app.channels.apply(config)  # Telegram and Discord, when they are switched on
        if on_ready is not None:
            on_ready(host, bound)
        await stop.wait()
    finally:
        remove_info(config.home)
        for task in (scheduler, dreams, main):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        if app is not None:
            await app.aclose()
        if server is not None:
            await server.aclose()
        await runtime.aclose()
        runtime.close()


def _stop_on_signals() -> asyncio.Event:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in ("SIGINT", "SIGTERM"):
        number = getattr(signal, name, None)
        if number is None:
            continue
        try:
            loop.add_signal_handler(number, stop.set)
        except (NotImplementedError, RuntimeError):
            # Windows has no loop signal handlers; fall back to the plain handler.
            signal.signal(number, lambda *_: loop.call_soon_threadsafe(stop.set))
    return stop
