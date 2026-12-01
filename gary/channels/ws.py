"""A small WebSocket client (RFC 6455) on asyncio streams, for the Discord gateway.

Only what a bot needs: connect over ws:// or wss://, send and receive text frames, answer pings,
close. Frames from the server are never masked; frames we send always are. Messages split over
several frames are joined. No extensions (no permessage-deflate), so the gateway is asked for
plain JSON. Written here rather than adding a WebSocket library: it is about 150 lines.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import os
import ssl
import struct
from urllib.parse import urlsplit

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TEXT, BINARY, CLOSE, PING, PONG, CONT = 0x1, 0x2, 0x8, 0x9, 0xA, 0x0
MAX_MESSAGE = 16 * 1024 * 1024


class WebSocketClosed(Exception):
    """The connection is gone. ``code`` is the close code the server sent, if any."""

    def __init__(self, code: int | None = None, reason: str = "") -> None:
        super().__init__(f"websocket closed ({code}) {reason}".strip())
        self.code = code
        self.reason = reason


def mask(data: bytes, key: bytes) -> bytes:
    return bytes(b ^ key[i % 4] for i, b in enumerate(data))


def frame(opcode: int, payload: bytes, *, masked: bool) -> bytes:
    """One final frame. Clients mask, servers do not."""
    head = bytearray([0x80 | opcode])
    bit = 0x80 if masked else 0
    length = len(payload)
    if length < 126:
        head.append(bit | length)
    elif length < 1 << 16:
        head += bytes([bit | 126]) + struct.pack("!H", length)
    else:
        head += bytes([bit | 127]) + struct.pack("!Q", length)
    if not masked:
        return bytes(head) + payload
    key = os.urandom(4)
    return bytes(head) + key + mask(payload, key)


async def read_frame(reader: asyncio.StreamReader) -> tuple[bool, int, bytes]:
    try:
        first, second = await reader.readexactly(2)
        fin, opcode = bool(first & 0x80), first & 0x0F
        masked, length = bool(second & 0x80), second & 0x7F
        if length == 126:
            (length,) = struct.unpack("!H", await reader.readexactly(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", await reader.readexactly(8))
        if length > MAX_MESSAGE:
            raise WebSocketClosed(1009, "message too big")
        key = await reader.readexactly(4) if masked else b""
        data = await reader.readexactly(length)
    except (asyncio.IncompleteReadError, ConnectionError) as exc:
        raise WebSocketClosed() from exc
    return fin, opcode, mask(data, key) if masked else data


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()


class WebSocket:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer
        self.closed = False
        self._send_lock = asyncio.Lock()

    @classmethod
    async def connect(cls, url: str, *, wait: float = 15.0) -> WebSocket:
        parts = urlsplit(url)
        secure = parts.scheme == "wss"
        if parts.scheme not in ("ws", "wss") or not parts.hostname:
            raise ValueError(f"not a websocket url: {url}")
        port = parts.port or (443 if secure else 80)
        context = ssl.create_default_context() if secure else None
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(parts.hostname, port, ssl=context), wait
        )
        key = base64.b64encode(os.urandom(16)).decode()
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        host = parts.hostname if parts.port is None else f"{parts.hostname}:{parts.port}"
        request = (
            f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\nUser-Agent: gary\r\n\r\n"
        )
        writer.write(request.encode())
        await writer.drain()
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), wait)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError) as exc:
            writer.close()
            raise WebSocketClosed(None, "no handshake") from exc
        lines = head.decode("latin-1").split("\r\n")
        status = lines[0].split(" ")
        if len(status) < 2 or status[1] != "101":
            writer.close()
            raise WebSocketClosed(None, f"the server answered {lines[0]!r}")
        headers = {}
        for line in lines[1:]:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        if headers.get("sec-websocket-accept") != accept_key(key):
            writer.close()
            raise WebSocketClosed(None, "bad Sec-WebSocket-Accept")
        return cls(reader, writer)

    async def send(self, text: str) -> None:
        if self.closed:
            raise WebSocketClosed()
        async with self._send_lock:
            self.writer.write(frame(TEXT, text.encode(), masked=True))
            await self.writer.drain()

    async def recv(self) -> str:
        """The next text message. Pings are answered on the way; a close raises."""
        parts: list[bytes] = []
        while True:
            fin, opcode, data = await read_frame(self.reader)
            if opcode == PING:
                async with self._send_lock:
                    self.writer.write(frame(PONG, data, masked=True))
                    await self.writer.drain()
                continue
            if opcode == PONG:
                continue
            if opcode == CLOSE:
                code = struct.unpack("!H", data[:2])[0] if len(data) >= 2 else None
                self.closed = True
                raise WebSocketClosed(code, data[2:].decode(errors="replace"))
            parts.append(data)
            if fin:
                return b"".join(parts).decode("utf-8", errors="replace")

    async def close(self, code: int = 1000) -> None:
        if not self.closed:
            self.closed = True
            with contextlib.suppress(ConnectionError, RuntimeError):
                self.writer.write(frame(CLOSE, struct.pack("!H", code), masked=True))
                await self.writer.drain()
        self.writer.close()
        with contextlib.suppress(ConnectionError, ssl.SSLError):
            await self.writer.wait_closed()
