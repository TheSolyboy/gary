"""ElevenLabs as Gary's voice provider.

Endpoints (https://elevenlabs.io/docs/api-reference, read 2026-12-09):

    GET  /v2/voices?page_size=100[&next_page_token=]    the voices of the account (and defaults);
                                       `category` "premade" marks a stock voice
    GET  /v1/user/subscription         {character_count, character_limit,
                                        next_character_count_reset_unix?, tier, ...}
    POST /v1/speech-to-text            multipart: model_id, file, language_code?  -> {text, ...}
    POST /v1/text-to-speech/{voice}/stream?output_format=mp3_44100_128   {text, model_id}
                                       -> the audio as it is made

The key goes in the `xi-api-key` header. Errors are JSON with a `detail` that is an object
(`{type, code, message}`) or, for a request ElevenLabs could not read, a list of `{msg}`.
The base url is `https://api.elevenlabs.io`; `GARY_VOICE_ELEVENLABS_URL` replaces it (tests).
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx2

from gary import __version__
from gary.net import tls_options
from gary.strings import t
from gary.voice import Transcript, Usage, Voice, VoiceError

BASE_URL = "https://api.elevenlabs.io"
OUTPUT_FORMAT = "mp3_44100_128"
VOICE_PAGES = 3  # of 100 voices
CONNECT = 6.0
# a clip is short; a recording may be 25 MB over a slow link
TIMEOUTS = {
    "voices": httpx2.Timeout(10.0),
    "usage": httpx2.Timeout(10.0),
    "transcribe": httpx2.Timeout(60.0, connect=CONNECT),
    "speak": httpx2.Timeout(30.0, connect=CONNECT),  # per read: a silence this long is a failure
}
ERROR_BODY_BYTES = 8192
HTTP = ("https://", "http://")
EXTENSIONS = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
}


def base_url() -> str:
    return (os.environ.get("GARY_VOICE_ELEVENLABS_URL") or BASE_URL).rstrip("/")


def _detail(raw: bytes) -> tuple[str, str]:
    """(code, message) from an error body. Both may be empty."""
    try:
        detail = json.loads(raw).get("detail")
    except (ValueError, AttributeError, RecursionError):
        return "", ""
    if isinstance(detail, dict):
        return str(detail.get("code") or detail.get("status") or ""), str(
            detail.get("message") or ""
        )
    if isinstance(detail, list):
        msgs = [str(d.get("msg")) for d in detail if isinstance(d, dict) and d.get("msg")]
        return "", "; ".join(msgs)
    return "", detail if isinstance(detail, str) else ""


def provider_error(status: int, raw: bytes) -> VoiceError:
    """The plain-words error for a non-200 answer."""
    name = ElevenLabs.label
    code, message = _detail(raw)
    if status in (401, 403):
        return VoiceError(409, t("voice.key_rejected", provider=name))
    if status == 402 or code in ("payment_required", "insufficient_credits", "quota_exceeded"):
        return VoiceError(409, t("voice.quota", provider=name))
    if status == 429:
        return VoiceError(429, t("voice.rate_limit", provider=name))
    if status == 404 and "voice" in code:
        return VoiceError(404, t("voice.voice_missing", provider=name))
    say = " ".join(message.split())[:200]
    return VoiceError(502, t("voice.provider_error", provider=name, status=status, message=say))


class ElevenLabs:
    name = "elevenlabs"
    label = "ElevenLabs"
    key_name = "ELEVENLABS_API_KEY"

    def key(self) -> str:
        return (os.environ.get(self.key_name) or "").strip()

    def _client(self, kind: str) -> httpx2.AsyncClient:
        url = base_url()
        return httpx2.AsyncClient(
            base_url=url,
            timeout=TIMEOUTS[kind],
            follow_redirects=False,
            headers={
                "xi-api-key": self.key(),
                "user-agent": f"gary-agent/{__version__} (voice)",
            },
            **tls_options(url),
        )

    async def _json(self, response: httpx2.Response) -> Any:
        if response.status_code != 200:
            raise provider_error(response.status_code, response.content[:ERROR_BODY_BYTES])
        try:
            return response.json()
        except ValueError as exc:
            raise VoiceError(502, t("voice.bad_answer", provider=self.label)) from exc

    async def voices(self) -> list[Voice]:
        found: list[Voice] = []
        token = ""
        try:
            async with self._client("voices") as client:
                for _ in range(VOICE_PAGES):
                    params = {"page_size": "100", **({"next_page_token": token} if token else {})}
                    body = await self._json(await client.get("/v2/voices", params=params))
                    if not isinstance(body, dict) or not isinstance(body.get("voices"), list):
                        raise VoiceError(502, t("voice.bad_answer", provider=self.label))
                    found += [v for v in map(_voice, body["voices"]) if v is not None]
                    token = body.get("next_page_token") or ""
                    if not body.get("has_more") or not isinstance(token, str) or not token:
                        break
        except httpx2.HTTPError as exc:
            raise VoiceError(502, t("voice.unreachable", provider=self.label)) from exc
        return found

    async def usage(self) -> Usage:
        try:
            async with self._client("usage") as client:
                body = await self._json(await client.get("/v1/user/subscription"))
        except httpx2.HTTPError as exc:
            raise VoiceError(502, t("voice.unreachable", provider=self.label)) from exc
        if not isinstance(body, dict):
            raise VoiceError(502, t("voice.bad_answer", provider=self.label))
        used, limit = body.get("character_count"), body.get("character_limit")
        if not _count(used) or not _count(limit):
            raise VoiceError(502, t("voice.bad_answer", provider=self.label))
        resets = body.get("next_character_count_reset_unix")
        tier = body.get("tier")
        return Usage(
            used=used,
            limit=limit,
            resets_at=resets if _count(resets) else None,
            tier=tier[:40] if isinstance(tier, str) else "",
        )

    async def transcribe(
        self, audio: bytes, media_type: str, *, model: str, language: str
    ) -> Transcript:
        name = f"audio.{EXTENSIONS.get(media_type, 'bin')}"
        data = {"model_id": model, "tag_audio_events": "false", "diarize": "false"}
        if language:
            data["language_code"] = language
        try:
            async with self._client("transcribe") as client:
                response = await client.post(
                    "/v1/speech-to-text", data=data, files={"file": (name, audio, media_type)}
                )
                body = await self._json(response)
        except httpx2.HTTPError as exc:
            raise VoiceError(502, t("voice.unreachable", provider=self.label)) from exc
        if not isinstance(body, dict) or not isinstance(body.get("text"), str):
            raise VoiceError(502, t("voice.bad_answer", provider=self.label))
        spoken = body.get("language_code")
        return Transcript(body["text"].strip(), spoken if isinstance(spoken, str) else "")

    async def speak(self, text: str, *, voice: str, model: str) -> AsyncIterator[bytes]:
        sent = 0
        try:
            async with (
                self._client("speak") as client,
                client.stream(
                    "POST",
                    f"/v1/text-to-speech/{voice}/stream",
                    params={"output_format": OUTPUT_FORMAT},
                    json={"text": text, "model_id": model},
                    headers={"accept": "audio/mpeg"},
                ) as response,
            ):
                if response.status_code != 200:
                    raw = b""
                    async for chunk in response.aiter_bytes():
                        raw += chunk
                        if len(raw) >= ERROR_BODY_BYTES:
                            break
                    raise provider_error(response.status_code, raw)
                async for chunk in response.aiter_bytes():
                    if chunk:
                        sent += len(chunk)
                        yield chunk
        except httpx2.HTTPError as exc:
            if sent:
                raise  # after the first byte there is no way to say it as JSON: the stream breaks
            raise VoiceError(502, t("voice.unreachable", provider=self.label)) from exc
        if not sent:
            raise VoiceError(502, t("voice.no_audio", provider=self.label))


def _count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _voice(item: Any) -> Voice | None:
    if not isinstance(item, dict) or not isinstance(item.get("voice_id"), str):
        return None
    labels = item.get("labels")
    preview = item.get("preview_url")
    category = item.get("category")
    return Voice(
        id=item["voice_id"],
        name=str(item.get("name") or item["voice_id"])[:80],
        labels={str(k)[:40]: str(v)[:80] for k, v in labels.items()}
        if isinstance(labels, dict)
        else {},
        preview_url=preview if isinstance(preview, str) and preview.startswith(HTTP) else "",
        category=category[:40] if isinstance(category, str) else "",
    )
