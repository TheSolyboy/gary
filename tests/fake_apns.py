"""A fake APNs for the push tests: HTTP/2 without TLS on localhost (the client speaks HTTP/2 to
it straight away), recording every notification and answering 200, or what a token is told to
get (410 Unregistered, 400 BadDeviceToken).
"""

from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass, field
from typing import Any

import h2.config
import h2.connection
import h2.events


@dataclass
class Received:
    path: str
    headers: dict[str, str]
    body: dict[str, Any]

    @property
    def token(self) -> str:
        return self.path.rsplit("/", 1)[-1]


@dataclass
class FakeApns:
    received: list[Received] = field(default_factory=list)
    # token -> (status, reason) for a token that should not get 200
    answers: dict[str, tuple[int, str]] = field(default_factory=dict)
    port: int = 0
    _server: asyncio.base_events.Server | None = None

    async def start(self) -> FakeApns:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        conn = h2.connection.H2Connection(
            config=h2.config.H2Configuration(client_side=False, header_encoding="utf-8")
        )
        conn.initiate_connection()
        writer.write(conn.data_to_send())
        streams: dict[int, dict[str, Any]] = {}
        try:
            while True:
                data = await reader.read(65535)
                if not data:
                    break
                for event in conn.receive_data(data):
                    if isinstance(event, h2.events.RequestReceived):
                        streams[event.stream_id] = {"headers": dict(event.headers), "body": b""}
                    elif isinstance(event, h2.events.DataReceived):
                        streams[event.stream_id]["body"] += event.data
                        conn.acknowledge_received_data(
                            event.flow_controlled_length, event.stream_id
                        )
                    elif isinstance(event, h2.events.StreamEnded):
                        self._answer(conn, event.stream_id, streams.pop(event.stream_id))
                writer.write(conn.data_to_send())
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()

    def _answer(
        self, conn: h2.connection.H2Connection, stream: int, request: dict[str, Any]
    ) -> None:
        headers = request["headers"]
        path = headers.get(":path", "")
        received = Received(path, headers, json.loads(request["body"] or b"{}"))
        self.received.append(received)
        status, reason = self.answers.get(received.token, (200, ""))
        if status == 200:
            conn.send_headers(stream, [(":status", "200"), ("apns-id", "fake")], end_stream=True)
            return
        body = json.dumps({"reason": reason}).encode()
        conn.send_headers(
            stream,
            [
                (":status", str(status)),
                ("content-type", "application/json"),
                ("content-length", str(len(body))),
            ],
        )
        conn.send_data(stream, body, end_stream=True)


class FakeApnsThread:
    """The fake APNs on its own event loop, for tests where gary serve runs in another thread."""

    def __init__(self) -> None:
        self.apns = FakeApns()
        self.loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._stop: asyncio.Event | None = None
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)

    async def _main(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        await self.apns.start()
        self._ready.set()
        await self._stop.wait()
        await self.apns.close()

    def start(self) -> FakeApns:
        self._thread.start()
        assert self._ready.wait(10), "the fake APNs did not start"
        return self.apns

    def close(self) -> None:
        if self.loop is not None and self._stop is not None:
            self.loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(10)
