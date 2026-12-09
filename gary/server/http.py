"""A minimal asyncio HTTP/1.1 server built on h11.

Gary's API needs three things: JSON requests, JSON responses and server-sent event streams.
h11 does the protocol work (parsing, keep-alive, chunked encoding), and this module is the
plumbing around it, so no web framework has to be loaded into the daemon.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import h11

MAX_BODY_BYTES = 8 * 1024 * 1024
# File uploads (POST /v1/uploads) may be larger; gary.attachments checks each kind's own limit.
UPLOAD_PATH = "/v1/uploads"
MAX_UPLOAD_BYTES = 96 * 1024 * 1024  # a video (attachments.MAX_VIDEO_BYTES) and its headers
# Recorded speech (POST /v1/voice/transcribe): the route allows 25 MB; the extra is its own answer.
VOICE_PATH = "/v1/voice/transcribe"
MAX_VOICE_BYTES = 26 * 1024 * 1024
KEEPALIVE_SECONDS = 15.0


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    query: dict[str, str]
    headers: dict[str, str]
    body: bytes
    client: str = ""  # the peer's address, for rate limits

    def json(self) -> dict[str, Any]:
        if not self.body:
            return {}
        try:
            data = json.loads(self.body)
        except json.JSONDecodeError as exc:
            raise HttpError(400, f"the body is not valid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise HttpError(400, "the body must be a JSON object")
        return data


@dataclass(frozen=True)
class Response:
    """JSON ``data``, or raw ``body`` bytes whose content type is in ``headers``."""

    status: int = 200
    data: Any = None
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes | None = None
    # a part of a file sent in chunks, never read whole into memory: (path, start, length)
    file: tuple[Path, int, int] | None = None


@dataclass(frozen=True)
class EventStream:
    """A server-sent event stream. ``events`` yields (id, type, data) until the stream is over."""

    events: AsyncIterator[tuple[int, str, dict[str, Any]]]


@dataclass(frozen=True)
class ByteStream:
    """A body sent as it is made, in chunks, with no length (spoken audio from a provider).
    ``chunks`` yields bytes; it is closed when the client goes away. Nothing in between may
    keep or buffer it, as with an event stream. A failure after the first chunk cuts the
    connection, so the client sees an incomplete body rather than a finished one."""

    chunks: AsyncIterator[bytes]
    content_type: str = "application/octet-stream"
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)


FILE_CHUNK = 1024 * 1024


async def _send_file(send: Any, path: Path, start: int, length: int) -> None:
    """``length`` bytes of ``path`` from ``start``, a chunk at a time."""

    def read(handle: Any) -> bytes:
        return handle.read(min(FILE_CHUNK, left))

    with path.open("rb") as handle:
        handle.seek(start)
        left = length
        while left > 0:
            chunk = await asyncio.to_thread(read, handle)
            if not chunk:
                break
            left -= len(chunk)
            await send(h11.Data(data=chunk))


def _body_limit(head: h11.Request | None) -> int:
    """The most a request may carry: uploads and recordings have their own, larger, limits."""
    target = head.target if head is not None else b""
    if target.startswith(UPLOAD_PATH.encode()):
        return MAX_UPLOAD_BYTES
    if target.startswith(VOICE_PATH.encode()):
        return MAX_VOICE_BYTES
    return MAX_BODY_BYTES


class HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


Handler = Callable[[Request], Awaitable[Response | EventStream | ByteStream]]

CORS_METHODS = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
CORS_HEADERS = "authorization, content-type, x-gary-filename, if-none-match"


def cors_headers(origins: frozenset[str], request: Request) -> dict[str, str]:
    """The CORS headers for a request from one of ``origins``, or none for anyone else.

    Browsers (and the webview in the desktop app) send ``Origin`` on cross-origin requests and
    refuse to hand the answer to the page unless it names that origin. Auth is still the bearer
    token: CORS only decides which pages may read what the token unlocks.
    """
    origin = request.headers.get("origin", "")
    if origin not in origins:
        return {}
    # the page may read the graph's ETag, to send it back as If-None-Match
    headers = {
        "access-control-allow-origin": origin,
        "vary": "Origin",
        "access-control-expose-headers": "etag",
    }
    if request.method == "OPTIONS":
        headers["access-control-allow-methods"] = CORS_METHODS
        headers["access-control-allow-headers"] = CORS_HEADERS
        headers["access-control-max-age"] = "600"
        if request.headers.get("access-control-request-private-network") == "true":
            headers["access-control-allow-private-network"] = "true"
    return headers


class HttpServer:
    def __init__(self, handler: Handler, *, cors_origins: Iterable[str] = ()) -> None:
        self._handler = handler
        self._cors_origins = frozenset(cors_origins)
        self._server: asyncio.Server | None = None
        self._connections: set[asyncio.Task[None]] = set()

    async def start(self, host: str, port: int) -> int:
        self._server = await asyncio.start_server(self._accept, host, port)
        return self._server.sockets[0].getsockname()[1]

    async def aclose(self) -> None:
        if self._server is not None:
            self._server.close()
        for task in list(self._connections):
            task.cancel()
        for task in list(self._connections):
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        if self._server is not None:
            with contextlib.suppress(Exception):
                await self._server.wait_closed()
            self._server = None

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._connections.add(task)
        try:
            await self._serve(reader, writer)
        except (ConnectionError, asyncio.IncompleteReadError, h11.ProtocolError):
            pass
        finally:
            self._connections.discard(task)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        connection = h11.Connection(h11.SERVER)

        async def send(event: Any) -> None:
            data = connection.send(event)
            if data:
                writer.write(data)
                await writer.drain()

        peer = writer.get_extra_info("peername")
        client = str(peer[0]) if isinstance(peer, tuple) and peer else ""
        while True:
            request = await self._read_request(connection, reader, send, client)
            if request is None:
                return
            cors = cors_headers(self._cors_origins, request)
            preflight = request.method == "OPTIONS" and "access-control-request-method" in (
                request.headers
            )
            try:
                if preflight:  # answered here, before the handler asks for a token
                    result: Response | EventStream | ByteStream = Response(204 if cors else 403)
                else:
                    result = await self._handler(request)
            except HttpError as exc:
                result = Response(exc.status, {"error": str(exc)})
            except Exception as exc:  # one broken request must not take the daemon down
                result = Response(500, {"error": f"{type(exc).__name__}: {exc}"})

            if isinstance(result, EventStream):
                await self._send_stream(result, send, cors)
            elif isinstance(result, ByteStream):
                await self._send_bytes(result, send, cors, request.method != "HEAD")
            elif result.status in (204, 304):
                headers = [*cors.items(), *result.headers.items()]
                await send(h11.Response(status_code=result.status, headers=headers))
                await send(h11.EndOfMessage())
            elif result.file is not None:
                path, start, length = result.file
                headers = [
                    ("content-length", str(length)),
                    *cors.items(),
                    *result.headers.items(),
                ]
                await send(h11.Response(status_code=result.status, headers=headers))
                if request.method != "HEAD":
                    await _send_file(send, path, start, length)
                await send(h11.EndOfMessage())
            else:
                if result.body is not None:
                    body = result.body
                    kind: list[tuple[str, str]] = []
                else:
                    body = b"" if result.data is None else json.dumps(result.data).encode()
                    kind = [("content-type", "application/json")]
                headers = [
                    *kind,
                    ("content-length", str(len(body))),
                    *cors.items(),
                    *result.headers.items(),
                ]
                await send(h11.Response(status_code=result.status, headers=headers))
                if request.method != "HEAD":  # a HEAD answer has the headers only
                    await send(h11.Data(data=body))
                await send(h11.EndOfMessage())

            if connection.our_state is h11.MUST_CLOSE or connection.their_state is h11.MUST_CLOSE:
                return
            try:
                connection.start_next_cycle()
            except h11.ProtocolError:
                return

    @staticmethod
    async def _read_request(
        connection: h11.Connection, reader: asyncio.StreamReader, send: Any, client: str = ""
    ) -> Request | None:
        head: h11.Request | None = None
        body = bytearray()
        while True:
            try:
                event = connection.next_event()
            except h11.RemoteProtocolError:
                with contextlib.suppress(Exception):
                    await send(h11.Response(status_code=400, headers=[("content-length", "0")]))
                    await send(h11.EndOfMessage())
                return None
            if event is h11.NEED_DATA:
                connection.receive_data(await reader.read(65536))
            elif isinstance(event, h11.Request):
                head = event
            elif isinstance(event, h11.Data):
                body += event.data
                if len(body) > _body_limit(head):
                    await send(h11.Response(status_code=413, headers=[("content-length", "0")]))
                    await send(h11.EndOfMessage())
                    return None
            elif isinstance(event, h11.EndOfMessage):
                break
            else:  # ConnectionClosed, or PAUSED while the peer is gone
                return None
        if head is None:
            return None
        target = urlsplit(head.target.decode("ascii", "replace"))
        return Request(
            method=head.method.decode("ascii").upper(),
            path=unquote(target.path),
            query={key: values[-1] for key, values in parse_qs(target.query).items()},
            headers={
                name.decode("latin-1").lower(): value.decode("latin-1")
                for name, value in head.headers
            },
            body=bytes(body),
            client=client,
        )

    @staticmethod
    async def _send_bytes(
        stream: ByteStream, send: Any, extra: dict[str, str] | None, with_body: bool
    ) -> None:
        iterator = stream.chunks.__aiter__()
        try:
            await send(
                h11.Response(
                    status_code=stream.status,
                    headers=[
                        ("content-type", stream.content_type),
                        ("cache-control", "no-cache, no-store, no-transform"),
                        ("x-accel-buffering", "no"),
                        *(extra or {}).items(),
                        *stream.headers.items(),
                    ],
                )
            )
            if with_body:
                try:
                    async for chunk in iterator:
                        if chunk:
                            await send(h11.Data(data=chunk))
                except (ConnectionError, asyncio.CancelledError):
                    raise
                except Exception as exc:
                    # no end of message: the client must not take a cut-off clip for a whole one
                    raise ConnectionAbortedError(str(exc)) from exc
            await send(h11.EndOfMessage())
        finally:
            with contextlib.suppress(Exception):
                await stream.chunks.aclose()  # type: ignore[attr-defined]

    @staticmethod
    async def _send_stream(
        stream: EventStream, send: Any, extra: dict[str, str] | None = None
    ) -> None:
        await send(
            h11.Response(
                status_code=200,
                headers=[
                    ("content-type", "text/event-stream"),
                    # Nothing between here and the browser may keep, buffer or compress the
                    # stream (a proxy such as a Cloudflare tunnel would hold events back until
                    # its buffer fills): no-transform rules out compression, X-Accel-Buffering
                    # buffering in nginx-like proxies.
                    ("cache-control", "no-cache, no-store, no-transform"),
                    ("x-accel-buffering", "no"),
                    *(extra or {}).items(),
                ],
            )
        )
        iterator = stream.events.__aiter__()
        pending: asyncio.Task[Any] | None = None
        try:
            while True:
                if pending is None:
                    pending = asyncio.ensure_future(iterator.__anext__())
                done, _ = await asyncio.wait({pending}, timeout=KEEPALIVE_SECONDS)
                if not done:
                    # Nothing to say for a while: a comment keeps proxies from closing the
                    # stream, and writing is how we notice that the client has gone.
                    await send(h11.Data(data=b": keep-alive\n\n"))
                    continue
                try:
                    event_id, kind, data = pending.result()
                except StopAsyncIteration:
                    break
                finally:
                    pending = None
                chunk = f"id: {event_id}\nevent: {kind}\ndata: {json.dumps(data)}\n\n"
                await send(h11.Data(data=chunk.encode()))
            await send(h11.EndOfMessage())
        finally:
            if pending is not None:
                pending.cancel()
                with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration, Exception):
                    await pending
            with contextlib.suppress(Exception):
                await stream.events.aclose()  # type: ignore[attr-defined]
