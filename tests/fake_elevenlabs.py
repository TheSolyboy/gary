"""A fake ElevenLabs, for the tests of the voice API and for trying it by hand:

    GARY_VOICE_ELEVENLABS_URL=http://127.0.0.1:7529 gary serve
    python -m tests.fake_elevenlabs --port 7529

It answers the endpoints Gary uses (`GET /v2/voices`, `GET /v1/models`, `POST /v1/speech-to-text`,
`POST /v1/text-to-speech/{voice}/stream`, `GET /v1/user/subscription`), checks the `xi-api-key`
header, and remembers every request. ``chunks`` and ``delay`` shape the audio it streams;
``status`` and ``detail`` make it fail the way ElevenLabs does (a JSON ``detail``).
``--audio`` streams real mp3 (made with ffmpeg) and takes ``POST /_fake`` (see ``SpeakingFake``).
"""

from __future__ import annotations

import argparse
import asyncio
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import AsyncIterator
from email.parser import BytesParser
from typing import Any

from gary.server.http import ByteStream, Request, Response
from tests.fake_themes import Fake

KEY = "test-key-not-a-secret"
MP3_BYTES_PER_SECOND = 16_000  # 128 kbit/s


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
        # GET /v1/models: a list (its documented shape), one model that does not speak
        self.models: list[dict[str, Any]] = [
            {
                "model_id": "eleven_flash_v2_5",
                "name": "Eleven Flash v2.5",
                "can_do_text_to_speech": True,
                "description": "Ultra-fast model optimized for real-time use",
                "maximum_text_length_per_request": 40000,
                "languages": [
                    {"language_id": "en", "name": "English"},
                    {"language_id": "no", "name": "Norwegian"},
                ],
            },
            {
                "model_id": "eleven_multilingual_v2",
                "name": "Eleven Multilingual v2",
                "can_do_text_to_speech": True,
                "languages": [{"language_id": "en", "name": "English"}],
            },
            {"model_id": "eleven_english_sts_v2", "name": "STS", "can_do_text_to_speech": False},
        ]
        self.page_size = 100

        self.transcript = {"language_code": "nor", "language_probability": 0.98, "text": " hei "}
        # what the next clips are heard as, in order (then ``transcript``), and how long each
        # takes (a slow speech to text: he talks on meanwhile)
        self.transcripts: list[str] = []
        self.stt_wait = 0.0
        # "voices" | "stt" | "tts" | "usage" -> (status, body)
        self.status: dict[str, tuple[int, Any]] = {}
        self.chunks = [b"ID3" + b"\x00" * 1000, b"a" * 1000, b"b" * 1000]
        self.delay = 0.0  # seconds between chunks
        self.first_wait = 0.0  # seconds before the first chunk (a provider slow to start)
        self.fail_after: int | None = None  # chunks sent before the stream breaks
        self.sent_at: list[float] = []  # when each chunk was handed to the daemon
        self.uploads: list[dict[str, Any]] = []  # what the speech to text endpoint received
        self.subscription: dict[str, Any] = {
            "tier": "starter",
            "character_count": 12_345,
            "character_limit": 30_000,
            "next_character_count_reset_unix": 1_767_225_600,
            "status": "active",
        }

    def norwegian_voice(self) -> None:
        """Add a voice ElevenLabs has checked in Norwegian (as GET /v2/voices documents it)."""
        self.voices.append(
            {
                "voice_id": "voice03",
                "name": "Voice 3",
                "labels": {},
                "category": "premade",
                "verified_languages": [
                    {"language": "no", "model_id": "eleven_flash_v2_5", "accent": "standard"},
                    {"language": "en", "model_id": "eleven_multilingual_v2"},
                ],
            }
        )

    def failing(self, what: str, status: int, detail: Any) -> None:
        self.status[what] = (status, {"detail": detail})

    def answer(self, request: Request) -> Response | ByteStream:
        if request.headers.get("xi-api-key") != self.key:
            return Response(
                401, {"detail": {"type": "authentication_error", "code": "invalid_api_key"}}
            )
        if request.path == "/v2/voices" and request.method == "GET":
            return self._voices(request)
        if request.path == "/v1/models" and request.method == "GET":
            if "models" in self.status:
                return Response(*self.status["models"])
            return Response(200, self.models)
        if request.path == "/v1/user/subscription" and request.method == "GET":
            if "usage" in self.status:
                return Response(*self.status["usage"])
            return Response(200, self.subscription)
        if request.path == "/v1/speech-to-text" and request.method == "POST":
            return self._stt_after(request)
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

    async def _stt_after(self, request: Request) -> Response:
        if self.stt_wait:
            await asyncio.sleep(self.stt_wait)
        return self._stt(request)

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
            elif name == "keyterms":
                # one field per term
                fields.setdefault("keyterms", []).append(part.get_payload(decode=True).decode())
            else:
                fields[name] = part.get_payload(decode=True).decode()
        fields["at"] = time.time()
        self.uploads.append(fields)
        heard = dict(self.transcript)
        if self.transcripts:
            heard["text"] = self.transcripts.pop(0)
        return Response(200, {**heard, "words": []})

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
            if not number and self.first_wait:
                await asyncio.sleep(self.first_wait)
            self.sent_at.append(time.monotonic())
            yield chunk


# --- by hand and for the apps' end-to-end tests ------------------------------------------------

# Something like a voice for the browser to play: a low tone with overtones whose loudness comes
# and goes in syllables, with pauses between words, so a visualizer fed from it has something
# to follow
VOICE_LIKE = (
    "(sin(2*PI*170*t)+0.6*sin(2*PI*340*t)+0.35*sin(2*PI*680*t+sin(2*PI*0.7*t))"
    "+0.2*sin(2*PI*1360*t)+0.12*sin(2*PI*2720*t))*0.22"
    "*pow(abs(sin(2*PI*2.6*t)),0.6)*(0.55+0.45*sin(2*PI*0.31*t))"
    "*gt(sin(2*PI*0.45*t)+0.5*sin(2*PI*1.3*t),-0.45)"
)


def make_mp3(seconds: float = 30.0) -> bytes:
    """A voice-like mp3 made with ffmpeg (needed only for this mode)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg is needed to make the fake's audio")
    with tempfile.TemporaryDirectory() as folder:
        out = f"{folder}/voice.mp3"
        subprocess.run(
            [ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
             f"aevalsrc=exprs='{VOICE_LIKE}':s=44100:d={seconds}", "-ac", "1", "-b:a", "128k",
             "-write_xing", "0", "-id3v2_version", "0", out],
            check=True,
        )  # fmt: skip
        with open(out, "rb") as fh:
            return fh.read()


def cut_at_frame(mp3: bytes, size: int) -> bytes:
    """The start of ``mp3`` up to the last whole frame that fits in ``size`` bytes. A clip cut in
    the middle of a frame cannot be followed by another in a browser's buffer (a decode error)."""
    first, second, third = mp3[0], mp3[1], mp3[2] & 0xFD  # the padding bit differs per frame
    at = min(size, len(mp3)) - 4
    while at > 0:
        if mp3[at] == first and mp3[at + 1] == second and (mp3[at + 2] & 0xFD) == third:
            return mp3[:at]
        at -= 1
    return mp3[:size]


class SpeakingFake(FakeElevenLabs):
    """The fake with real audio: each clip is as long as the text would take to say (about 60 ms
    a character), streamed in small chunks ``delay`` apart, and ``POST /_fake`` steers it."""

    def __init__(self, port: int, mp3: bytes) -> None:
        super().__init__(port)
        self.mp3 = mp3
        self.delay = 0.04
        self.spoken: list[dict[str, Any]] = []  # each speak request: text, when, voice

    def _tts(self, request: Request, voice: str) -> Response | ByteStream:
        if "tts" not in self.status and voice != "nobody":
            asked = request.json()
            text = str(asked.get("text", ""))
            self.spoken.append(
                {
                    "text": text,
                    "voice": voice,
                    "at": time.time(),
                    "language": asked.get("language_code", ""),
                }
            )
            seconds = min(12.0, max(0.8, len(text) * 0.06))
            clip = cut_at_frame(self.mp3, int(seconds * MP3_BYTES_PER_SECOND))
            self.chunks = [clip[i : i + 4096] for i in range(0, len(clip), 4096)]
        return super()._tts(request, voice)

    def control(self, request: Request) -> Response:
        """``GET /_fake``: what was asked (``spoken``, ``uploads``). ``POST /_fake`` with any of
        ``{"transcript": "words" (or "" for nothing understood), "transcripts": [what the next
        clips are heard as, in order], "stt_wait": seconds each clip takes, "language": "en",
        "fail": {"stt"|"tts"|"voices"|"usage": [status, detail] or null}, "delay": seconds,
        "first_wait": seconds before a clip's first byte,
        "fail_after": chunks or null, "usage": {...subscription fields}, "reset": true}``."""
        if request.method == "GET":
            return Response(200, {"spoken": self.spoken, "uploads": self.uploads})
        body = request.json()
        if body.get("reset"):
            self.spoken.clear()
            self.uploads.clear()
            self.status.clear()
            self.fail_after = None
            self.transcripts = []
            self.stt_wait = 0.0
        if "transcript" in body:
            self.transcript["text"] = str(body["transcript"])
        if "language" in body:
            self.transcript["language_code"] = str(body["language"])
        if isinstance(body.get("transcripts"), list):
            self.transcripts = [str(text) for text in body["transcripts"]]
        if "stt_wait" in body:
            self.stt_wait = float(body["stt_wait"])
        for what, failure in (body.get("fail") or {}).items():
            if failure is None:
                self.status.pop(what, None)
            else:
                self.failing(what, int(failure[0]), failure[1])
        if "delay" in body:
            self.delay = float(body["delay"])
        if "first_wait" in body:
            self.first_wait = float(body["first_wait"])
        if "fail_after" in body:
            self.fail_after = body["fail_after"]
        if isinstance(body.get("usage"), dict):
            self.subscription.update(body["usage"])
        return Response(200, {"ok": True})


def main(port: int, audio: bool = False) -> None:
    if audio:
        fake: FakeElevenLabs = SpeakingFake(port, make_mp3())
        steer = fake.control  # type: ignore[attr-defined]
        fake.handler = lambda r: steer(r) if r.path == "/_fake" else fake.answer(r)
    else:
        fake = FakeElevenLabs(port)
    fake.start()
    print(f"fake ElevenLabs on {fake.url}, key {KEY}", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=7529)
    parser.add_argument("--audio", action="store_true", help="real mp3 audio and POST /_fake")
    args = parser.parse_args()
    main(args.port, args.audio)
