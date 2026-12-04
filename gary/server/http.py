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
KEEPALIVE_SECONDS = 15.0
# A client that has not shown the token (or the web UI's cookie) gets a small body, and not long
# to send it: the sign-in is the only such request that has one.
MAX_UNPROVEN_BODY_BYTES = 64 * 1024
UNPROVEN_BODY_SECONDS = 30.0
HEAD_SECONDS = 30.0  # from a request's first byte to the end of its headers
BODY_IDLE_SECONDS = 60.0  # the longest silence in the middle of a body
LINGER_SECONDS = 2.0
# Open connections at once. When it is full, a connection that is only waiting makes room for a
# new one; a request being answered or an event stream never does.
MAX_CONNECTIONS = 512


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


class HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


Handler = Callable[[Request], Awaitable[Response | EventStream]]
# Asked with a request's headers, before its body is read: None when the sender has shown who
# it is, or the answer it gets if it sends more than a stranger may.
Refuse = Callable[[Request], Response | None]


@dataclass(eq=False)
class _Peer:
    """One open connection, for the cap on how many there may be."""

    waiting: bool = True  # for a request's headers: nothing is lost when it is closed
    started: bool = False  # some of those headers have come
    proven: bool = False  # has sent a request with the token or the cookie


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
    def __init__(
        self,
        handler: Handler,
        *,
        cors_origins: Iterable[str] = (),
        refuse: Refuse | None = None,
        max_connections: int = MAX_CONNECTIONS,
    ) -> None:
        self._handler = handler
        self._cors_origins = frozenset(cors_origins)
        self._refuse = refuse
        self._max_connections = max_connections
        self._server: asyncio.Server | None = None
        self._connections: dict[asyncio.Task[None], _Peer] = {}  # oldest first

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
        if len(self._connections) >= self._max_connections and not self._make_room():
            writer.close()
            return
        peer = self._connections[task] = _Peer()
        try:
            await self._serve(reader, writer, peer)
        except (ConnectionError, asyncio.IncompleteReadError, h11.ProtocolError):
            pass
        finally:
            self._connections.pop(task, None)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    def _make_room(self) -> bool:
        """Close one connection that is only waiting: the oldest that never showed a token,
        else the oldest idle one (its client opens a new one when it has something to say)."""
        waiting = [(task, peer) for task, peer in self._connections.items() if peer.waiting]
        strangers = [task for task, peer in waiting if not peer.proven]
        idle = [task for task, peer in waiting if not peer.started]
        if not strangers and not idle:
            return False
        task = (strangers or idle)[0]
        del self._connections[task]
        task.cancel()
        return True

    async def _serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, peer: _Peer
    ) -> None:
        connection = h11.Connection(h11.SERVER)

        async def send(event: Any) -> None:
            data = connection.send(event)
            if data:
                writer.write(data)
                await writer.drain()

        name = writer.get_extra_info("peername")
        client = str(name[0]) if isinstance(name, tuple) and name else ""
        while True:
            request = await self._read_request(connection, reader, send, client, peer)
            if request is None:
                return
            cors = cors_headers(self._cors_origins, request)
            preflight = request.method == "OPTIONS" and "access-control-request-method" in (
                request.headers
            )
            try:
                if preflight:  # answered here, before the handler asks for a token
                    result: Response | EventStream = Response(204 if cors else 403)
                else:
                    result = await self._handler(request)
            except HttpError as exc:
                result = Response(exc.status, {"error": str(exc)})
            except Exception as exc:  # one broken request must not take the daemon down
                result = Response(500, {"error": f"{type(exc).__name__}: {exc}"})

            if isinstance(result, EventStream):
                await self._send_stream(result, send, cors)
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

    async def _read_request(
        self,
        connection: h11.Connection,
        reader: asyncio.StreamReader,
        send: Any,
        client: str,
        peer: _Peer,
    ) -> Request | None:
        clock = asyncio.get_running_loop().time
        head: h11.Request | None = None
        body = bytearray()
        limit = MAX_BODY_BYTES
        refusal: Response | None = None
        deadline: float | None = None  # for the headers, then for a stranger's whole body
        peer.waiting, peer.started = True, False

        async def turn_away(answer: Response) -> None:
            """Answer without reading (the rest of) the body, and end the connection."""
            data = b"" if answer.data is None else json.dumps(answer.data).encode()
            headers = [
                ("content-type", "application/json"),
                ("content-length", str(len(data))),
                ("connection", "close"),
                *(cors_headers(self._cors_origins, early).items() if early else ()),
                *answer.headers.items(),
            ]
            with contextlib.suppress(Exception):
                await send(h11.Response(status_code=answer.status, headers=headers))
                await send(h11.Data(data=data))
                await send(h11.EndOfMessage())
                # a peer still sending must get to read the answer before the close
                await asyncio.wait_for(_discard(reader), LINGER_SECONDS)

        early: Request | None = None
        while True:
            try:
                event = connection.next_event()
            except h11.RemoteProtocolError:
                with contextlib.suppress(Exception):
                    await send(h11.Response(status_code=400, headers=[("content-length", "0")]))
                    await send(h11.EndOfMessage())
                return None
            if event is h11.NEED_DATA:
                # No limit while a kept-alive connection is quiet between requests; once a
                # request has begun, its headers and then its body must keep coming.
                wait: float | None = None
                if head is not None:
                    wait = BODY_IDLE_SECONDS
                if deadline is not None:
                    wait = max(0.0, min(deadline - clock(), wait or deadline))
                try:
                    data = await asyncio.wait_for(reader.read(65536), wait)
                except TimeoutError:
                    if head is not None:
                        await turn_away(Response(408, {"error": "the request took too long"}))
                    return None
                if data and not peer.started:
                    peer.started = True
                    deadline = clock() + HEAD_SECONDS
                connection.receive_data(data)
            elif isinstance(event, h11.Request):
                head = event
                peer.waiting = False
                early = _request(head, b"", client)
                refusal = self._refuse(early) if self._refuse is not None else None
                if refusal is None:
                    peer.proven = True
                    upload = head.target.startswith(UPLOAD_PATH.encode())
                    limit = MAX_UPLOAD_BYTES if upload else MAX_BODY_BYTES
                    deadline = None
                else:
                    limit = MAX_UNPROVEN_BODY_BYTES
                    deadline = clock() + UNPROVEN_BODY_SECONDS
                if _declared_length(early) > limit:
                    await turn_away(refusal or Response(413, {"error": "the body is too large"}))
                    return None
            elif isinstance(event, h11.Data):
                body += event.data
                if len(body) > limit:
                    await turn_away(refusal or Response(413, {"error": "the body is too large"}))
                    return None
            elif isinstance(event, h11.EndOfMessage):
                break
            else:  # ConnectionClosed, or PAUSED while the peer is gone
                return None
        if head is None:
            return None
        return _request(head, bytes(body), client)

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


def _request(head: h11.Request, body: bytes, client: str) -> Request:
    target = urlsplit(head.target.decode("ascii", "replace"))
    return Request(
        method=head.method.decode("ascii").upper(),
        path=unquote(target.path),
        query={key: values[-1] for key, values in parse_qs(target.query).items()},
        headers={
            name.decode("latin-1").lower(): value.decode("latin-1") for name, value in head.headers
        },
        body=body,
        client=client,
    )


def _declared_length(request: Request) -> int:
    try:
        return int(request.headers.get("content-length", "0"))
    except ValueError:
        return 0


async def _discard(reader: asyncio.StreamReader) -> None:
    while await reader.read(65536):
        pass
