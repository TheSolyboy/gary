"""A fake Telegram Bot API, run on its own for end-to-end tests of the desktop app's Channels
settings against a real ``gary serve``:

    python -m tests.fake_telegram --port 7530

Any bot token works. ``POST /_push`` with a JSON update puts it in the queue getUpdates hands
out; ``GET /_sent`` lists every sendMessage. The bot is called @gary_test_bot.
"""

from __future__ import annotations

import argparse
import asyncio
from typing import Any

from gary.server.http import HttpServer, Request, Response

updates: list[dict[str, Any]] = []
sent: list[dict[str, Any]] = []


async def handle(request: Request) -> Response:
    if request.path == "/_push":
        updates.append({"update_id": len(updates) + 1, **request.json()})
        return Response(200, {"ok": True})
    if request.path == "/_sent":
        return Response(200, {"sent": sent})
    method = request.path.rsplit("/", 1)[-1]
    params = request.json() if request.body else {}
    if method == "getMe":
        return Response(200, {"ok": True, "result": {"id": 1, "username": "gary_test_bot"}})
    if method == "getUpdates":
        for _ in range(20):
            pending = [u for u in updates if u["update_id"] >= params.get("offset", 0)]
            if pending:
                return Response(200, {"ok": True, "result": pending})
            await asyncio.sleep(0.1)
        return Response(200, {"ok": True, "result": []})
    if method == "sendMessage":
        sent.append(params)
        return Response(200, {"ok": True, "result": {"message_id": len(sent)}})
    return Response(200, {"ok": True, "result": True})


async def main(port: int) -> None:
    server = HttpServer(handle)
    bound = await server.start("127.0.0.1", port)
    print(f"fake Telegram on http://127.0.0.1:{bound}", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=0)
    asyncio.run(main(parser.parse_args().port))
