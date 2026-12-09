"""A fake ElevenLabs, for the tests of the voice API and for trying it by hand:

    GARY_VOICE_ELEVENLABS_URL=http://127.0.0.1:7529 gary serve
    python -m tests.fake_elevenlabs --port 7529

It answers the three endpoints Gary uses (`GET /v2/voices`, `POST /v1/speech-to-text`,
`POST /v1/text-to-speech/{voice}/stream`), checks the `xi-api-key` header, and remembers every
request. ``chunks`` and ``delay`` shape the audio it streams; ``status`` and ``detail`` make it
fail the way ElevenLabs does (a JSON ``detail``).
"""

from __future__ import annotations

import argparse
import asyncio
import threading
import time
from collections.abc import AsyncIterator
from email.parser import BytesParser
from typing import Any

from gary.server.http import ByteStream, Request, Response
from tests.fake_themes import Fake

KEY = "test-key-not-a-secret"


class FakeElevenLabs(Fake):
    def __init__(self, port: int) -> None:
        super().__init__(port)
        self.key = KEY
        self.voices: list[dict[str, Any]] = [
            {
                "voice_id": f"voice{n:02d}",
                "name": f"Voice {n}",
                "labels": {"accent": "american"} if n == 0 else {},
                "preview_url": f"https://cdn.example/voice{n}.mp3" if n == 0 else None,
                "category": "premade",
            }
            for n in range(3)
        ]
        self.page_size = 100
        self.transcript = {"language_code": "nor", "language_probability": 0.98, "text": " hei "}
        self.status: dict[str, tuple[int, Any]] = {}  # "voices" | "stt" | "tts" -> (status, body)
        self.chunks = [b"ID3" + b"\x00" * 1000, b"a" * 1000, b"b" * 1000]
        self.delay = 0.0  # seconds between chunks
        self.fail_after: int | None = None  # chunks sent before the stream breaks
        self.sent_at: list[float] = []  # when each chunk was handed to the daemon
        self.uploads: list[dict[str, Any]] = []  # what the speech to text endpoint received

    def failing(self, what: str, status: int, detail: Any) -> None:
        self.status[what] = (status, {"detail": detail})

    def answer(self, request: Request) -> Response | ByteStream:
        if request.headers.get("xi-api-key") != self.key:
            return Response(
                401, {"detail": {"type": "authentication_error", "code": "invalid_api_key"}}
            )
        if request.path == "/v2/voices" and request.method == "GET":
            return self._voices(request)
        if request.path == "/v1/speech-to-text" and request.method == "POST":
            return self._stt(request)
        parts = request.path.strip("/").split("/")
        if parts[:2] == ["v1", "text-to-speech"] and parts[3:] == ["stream"]:
            return self._tts(request, parts[2])
        return Response(404, {"detail": "nothing here"})

    def _voices(self, request: Request) -> Response:
        if "voices" in self.status:
            return Response(*self.status["voices"])
        start = int(request.query.get("next_page_token") or 0)
        size = min(int(request.query.get("page_size", 10)), self.page_size)
        page = self.voices[start : start + size]
        more = start + size < len(self.voices)
        return Response(
            200,
            {
                "voices": page,
                "has_more": more,
                "total_count": len(self.voices),
                "next_page_token": str(start + size) if more else None,
            },
        )

    def _stt(self, request: Request) -> Response:
        if "stt" in self.status:
            return Response(*self.status["stt"])
        raw = b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n"
        message = BytesParser().parsebytes(raw + request.body)
        fields: dict[str, Any] = {}
        for part in message.get_payload():
            name = part.get_param("name", header="content-disposition")
            if part.get_filename():
                fields["file"] = {
                    "filename": part.get_filename(),
                    "content_type": part.get_content_type(),
                    "size": len(part.get_payload(decode=True)),
                }
            else:
                fields[name] = part.get_payload(decode=True).decode()
        self.uploads.append(fields)
        return Response(200, {**self.transcript, "words": []})

    def _tts(self, request: Request, voice: str) -> Response | ByteStream:
        if "tts" in self.status:
            return Response(*self.status["tts"])
        if voice == "nobody":
            return Response(
                404, {"detail": {"type": "not_found", "code": "voice_not_found", "message": "x"}}
            )
        return ByteStream(self._audio(), "audio/mpeg")

    async def _audio(self) -> AsyncIterator[bytes]:
        for number, chunk in enumerate(self.chunks):
            if self.fail_after is not None and number >= self.fail_after:
                raise RuntimeError("the fake broke the stream")
            if number and self.delay:
                await asyncio.sleep(self.delay)
            self.sent_at.append(time.monotonic())
            yield chunk


def main(port: int) -> None:
    fake = FakeElevenLabs(port).start()
    print(f"fake ElevenLabs on {fake.url}, key {KEY}", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=7529)
    main(parser.parse_args().port)
