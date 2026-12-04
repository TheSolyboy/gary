"""What the daemon's HTTP server gives a client that has not shown the token (audit lead v30):
a small body, a deadline, and no room taken from the clients that have."""

from __future__ import annotations

import asyncio
import socket
import threading
import time

import httpx2
import pytest

from gary.server import http
from gary.server.http import HttpServer, Request, Response
from tests import test_serve as base
from tests.test_serve_web import daemon, signed_in, site, token, url  # noqa: F401

provider = base.provider

BIG = http.MAX_UNPROVEN_BODY_BYTES + 4096 if hasattr(http, "MAX_UNPROVEN_BODY_BYTES") else 1 << 20


def answer(conn: socket.socket, seconds: float = 5.0) -> bytes:
    """What the server sends until it closes or says nothing more for ``seconds``."""
    conn.settimeout(seconds)
    data = b""
    try:
        while chunk := conn.recv(65536):
            data += chunk
    except (TimeoutError, ConnectionError):
        pass
    return data


def closed(conn: socket.socket, seconds: float) -> bool:
    conn.settimeout(seconds)
    try:
        return conn.recv(65536) == b""
    except ConnectionError:
        return True
    except TimeoutError:
        return False


def test_a_big_body_without_the_token_is_refused_before_it_is_read(daemon):  # noqa: F811
    with socket.create_connection(("127.0.0.1", daemon.port), timeout=10) as conn:
        conn.sendall(b"POST /v1/uploads HTTP/1.1\r\nHost: x\r\nContent-Length: 1048577\r\n\r\n")
        conn.sendall(b"\0" * 1024)  # the rest never comes
        got = answer(conn, 3.0)
    assert got.startswith(b"HTTP/1.1 401"), got[:80]
    assert b"missing or wrong token" in got

    with socket.create_connection(("127.0.0.1", daemon.port), timeout=10) as conn:
        conn.sendall(
            b"POST /v1/uploads HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer wrong\r\n"
            b"Transfer-Encoding: chunked\r\n\r\n"
        )
        piece = b"\0" * 32768
        with pytest.raises(OSError):  # no length was named: cut off once it is past the cap
            for _ in range(64):
                conn.sendall(b"%x\r\n%s\r\n" % (len(piece), piece))
                time.sleep(0.01)
            assert answer(conn, 3.0).startswith(b"HTTP/1.1 401")
            raise ConnectionError


def test_uploads_with_the_token_or_the_cookie_are_as_big_as_before(url, token, daemon):  # noqa: F811
    data = b"line\n" * (BIG // 5)
    name = {"X-Gary-Filename": "notes.txt", "Content-Type": "text/plain"}
    bearer = {"Authorization": f"Bearer {token}"}
    made = httpx2.post(f"{url}/v1/uploads", content=data, headers=name | bearer)
    assert made.status_code == 201 and made.json()["size"] == len(data)
    with signed_in(url, token) as (client, csrf):
        made = client.post("/v1/uploads", content=data, headers=name | {"X-Gary-CSRF": csrf})
        assert made.status_code == 201 and made.json()["size"] == len(data)
        # without the CSRF value: refused as before, now without reading the file
        assert client.post("/v1/uploads", content=data, headers=name).status_code == 403
    # the sign-in itself has a body and no token
    assert httpx2.post(f"{url}/v1/web/login", json={"token": token}).status_code == 200


def test_a_request_that_stalls_is_dropped_and_a_quiet_connection_is_not(
    daemon,  # noqa: F811
    token,  # noqa: F811
    monkeypatch,
):
    monkeypatch.setattr(http, "HEAD_SECONDS", 0.4, raising=False)
    monkeypatch.setattr(http, "BODY_IDLE_SECONDS", 0.4, raising=False)
    health = b"GET /v1/health HTTP/1.1\r\nHost: x\r\n\r\n"
    at = ("127.0.0.1", daemon.port)
    with (
        socket.create_connection(at, timeout=10) as half,
        socket.create_connection(at, timeout=10) as body,
        socket.create_connection(at, timeout=10) as quiet,
    ):
        half.sendall(b"GET /v1/health HTTP/1.1\r\nHost: x\r\n")  # the head never ends
        body.sendall(
            b"POST /v1/uploads HTTP/1.1\r\nHost: x\r\nContent-Length: 4096\r\n"
            + f"Authorization: Bearer {token}\r\n\r\n".encode()
            + b"\0" * 10
        )
        quiet.sendall(health)
        quiet.settimeout(5)
        assert quiet.recv(65536).startswith(b"HTTP/1.1 200")
        assert closed(half, 3.0)
        assert answer(body, 3.0).startswith(b"HTTP/1.1 408")
        time.sleep(0.5)  # kept alive between requests for longer than a head may take
        quiet.sendall(health)
        assert quiet.recv(65536).startswith(b"HTTP/1.1 200")


class Served:
    """A bare HttpServer in its own thread, with a handler that waits when asked to."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.port = 0
        self.release = threading.Event()
        self._ready = threading.Event()
        self._stop: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)
        self._thread.start()
        assert self._ready.wait(10)

    async def _handle(self, request: Request) -> Response:
        if request.path == "/slow":
            await asyncio.to_thread(self.release.wait, 20)
        return Response(200, {"path": request.path})

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        server = HttpServer(
            self._handle,
            refuse=lambda request: None if "x-ok" in request.headers else Response(401, {}),
            max_connections=self.limit,
        )
        self.port = await server.start("127.0.0.1", 0)
        self._ready.set()
        await self._stop.wait()
        await server.aclose()

    def close(self) -> None:
        self.release.set()
        assert self._loop is not None and self._stop is not None
        self._loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(10)


def test_open_connections_are_capped_and_idle_strangers_make_room_first():
    served = Served(limit=4)
    at = ("127.0.0.1", served.port)
    get = b"GET %s HTTP/1.1\r\nHost: x\r\nX-Ok: 1\r\n\r\n"
    opened: list[socket.socket] = []
    try:
        known = socket.create_connection(at, timeout=10)  # has shown its token, now idle
        opened.append(known)
        known.sendall(get % b"/a")
        assert known.recv(65536).startswith(b"HTTP/1.1 200")
        busy = socket.create_connection(at, timeout=10)  # in the middle of a request
        opened.append(busy)
        busy.sendall(get % b"/slow")
        strangers = [socket.create_connection(at, timeout=10) for _ in range(2)]
        opened += strangers
        strangers[1].sendall(b"GET /a HTTP/1.1\r\n")
        time.sleep(0.3)

        # full: the two that never showed a token go, oldest first
        for _ in range(2):
            more = socket.create_connection(at, timeout=10)
            opened.append(more)
            more.sendall(get % b"/b")
            assert more.recv(65536).startswith(b"HTTP/1.1 200")
        assert closed(strangers[0], 2.0) and closed(strangers[1], 2.0)

        # still full, no stranger left: an idle known connection goes, never a working one
        more = socket.create_connection(at, timeout=10)
        opened.append(more)
        more.sendall(get % b"/slow")
        time.sleep(0.3)
        assert closed(known, 2.0)
        for _ in range(2):  # the two idle ones from above make room for these
            more = socket.create_connection(at, timeout=10)
            opened.append(more)
            more.sendall(get % b"/slow")
        time.sleep(0.3)

        # four requests are being answered: the next connection is turned away
        last = socket.create_connection(at, timeout=10)
        opened.append(last)
        assert closed(last, 2.0)
        served.release.set()
        assert busy.recv(65536).startswith(b"HTTP/1.1 200")
    finally:
        for conn in opened:
            conn.close()
        served.close()
