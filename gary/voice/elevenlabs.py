"""ElevenLabs as Gary's voice provider.

Endpoints (https://elevenlabs.io/docs/api-reference, read 2026-12-09):

    GET  /v2/voices?page_size=100[&next_page_token=]    the voices of the account (and defaults);
                                       `category` "premade" marks a stock voice
                                       and `verified_languages` [{language, model_id, ...}]
    GET  /v1/models                    a list of {model_id, name, can_do_text_to_speech,
                                        languages: [{language_id, name}], description,
                                        maximum_text_length_per_request, ...}
    GET  /v1/user/subscription         {character_count, character_limit,
                                        next_character_count_reset_unix?, tier, ...}
    POST /v1/speech-to-text            multipart: model_id, file, language_code?, keyterms (one
                                        field per term) -> {text, language_code (ISO 639-3,
                                        "nor"), language_probability, ...}
    POST /v1/text-to-speech/{voice}/stream?output_format=mp3_44100_128   {text, model_id,
                                        language_code? (ISO 639-1, "no")} -> the audio as it
                                        is made

`language_code` in text to speech enforces the language (read 2026-12-11: "If the model does
not support the provided language code, it will be ignored. This parameter is not supported for
multilingual_v2 models."), so it is not sent to the models in NO_LANGUAGE_CODE.

Key terms (`keyterms`, read 2026-12-14): a list of strings, at most 1000, each at most 50
characters and 5 words, none of `< > { } [ ]` or a backslash; with Scribe v2 and v3 (not v1);
20 % more per clip, and over 100 terms a clip is billed as at least 20 seconds (gary/voice/terms.py
sends at most 100). The page does not say how a list goes in a multipart form: it goes as one
`keyterms` field per term, as the realtime route takes them in its query and as such forms are
read.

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
from gary.voice import SpeechModel, Transcript, Usage, Voice, VoiceError, short_language

BASE_URL = "https://api.elevenlabs.io"
OUTPUT_FORMAT = "mp3_44100_128"
VOICE_PAGES = 3  # of 100 voices
CONNECT = 6.0
# a clip is short; a recording may be 25 MB over a slow link
TIMEOUTS = {
    "voices": httpx2.Timeout(10.0),
    "models": httpx2.Timeout(10.0),
    "usage": httpx2.Timeout(10.0),
    "transcribe": httpx2.Timeout(60.0, connect=CONNECT),
    "speak": httpx2.Timeout(30.0, connect=CONNECT),  # per read: a silence this long is a failure
}
ERROR_BODY_BYTES = 8192
HTTP = ("https://", "http://")
# Models that take no language_code (multilingual v2 says so; the English-only ones have one)
NO_LANGUAGE_CODE = frozenset(
    {
        "eleven_multilingual_v2",
        "eleven_multilingual_v1",
        "eleven_monolingual_v1",
        "eleven_flash_v2",
        "eleven_turbo_v2",
    }
)
# Speech to text models that can be chosen, the default first (scribe_v1 is retired and takes no
# key terms)
STT_MODELS = ("scribe_v2", "scribe_v3")
NO_KEYTERMS = frozenset({"scribe_v1", "scribe_v1_experimental"})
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


# A language heard is believed only from a few words on. The provider's own probability tells
# little (measured: "Hallo?" heard as Italian at 0.77, a whole Norwegian sentence as Norwegian
# at 0.62), so it only rules out the plainly unsure.
SURE_WORDS = 3
SURE_PROBABILITY = 0.5


def _sure(text: str, probability: Any) -> bool:
    if len(text.split()) < SURE_WORDS:
        return False
    return not isinstance(probability, (int, float)) or probability >= SURE_PROBABILITY


class ElevenLabs:
    name = "elevenlabs"
    label = "ElevenLabs"
    key_name = "ELEVENLABS_API_KEY"
    stt_models = STT_MODELS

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

    async def models(self) -> list[SpeechModel]:
        try:
            async with self._client("models") as client:
                body = await self._json(await client.get("/v1/models"))
        except httpx2.HTTPError as exc:
            raise VoiceError(502, t("voice.unreachable", provider=self.label)) from exc
        if not isinstance(body, list):
            raise VoiceError(502, t("voice.bad_answer", provider=self.label))
        return [m for m in map(_model, body) if m is not None]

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
        self,
        audio: bytes,
        media_type: str,
        *,
        model: str,
        language: str,
        key_terms: list[str] | tuple[str, ...] = (),
    ) -> Transcript:
        name = f"audio.{EXTENSIONS.get(media_type, 'bin')}"
        data: dict[str, Any] = {"model_id": model, "tag_audio_events": "false", "diarize": "false"}
        if language:
            data["language_code"] = language
        if key_terms and model not in NO_KEYTERMS:
            data["keyterms"] = list(key_terms)  # one field per term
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
        text = body["text"].strip()
        spoken = body.get("language_code")
        heard = short_language(spoken or "") if isinstance(spoken, str) else ""
        if not language and not _sure(text, body.get("language_probability")):
            # A word or two ("Hallo?") is guessed, often wrongly (Italian, German): no language
            # is better than a wrong one, which the answer and the voice would then follow.
            heard = ""
        return Transcript(text, heard)

    async def speak(
        self, text: str, *, voice: str, model: str, language: str = ""
    ) -> AsyncIterator[bytes]:
        sent = 0
        asked: dict[str, Any] = {"text": text, "model_id": model}
        if language and model not in NO_LANGUAGE_CODE:
            asked["language_code"] = language
        try:
            async with (
                self._client("speak") as client,
                client.stream(
                    "POST",
                    f"/v1/text-to-speech/{voice}/stream",
                    params={"output_format": OUTPUT_FORMAT},
                    json=asked,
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


def _model(item: Any) -> SpeechModel | None:
    """A text-to-speech model from GET /v1/models; None for one that does not speak."""
    if not isinstance(item, dict) or not isinstance(item.get("model_id"), str):
        return None
    if item.get("can_do_text_to_speech") is False or item.get("requires_alpha_access") is True:
        return None
    codes: list[str] = []
    for entry in item.get("languages") or []:
        code = (
            short_language(str(entry.get("language_id") or "")) if isinstance(entry, dict) else ""
        )
        if code and code not in codes:
            codes.append(code)
    most = item.get("maximum_text_length_per_request")
    description = item.get("description")
    return SpeechModel(
        id=item["model_id"][:64],
        name=str(item.get("name") or item["model_id"])[:80],
        languages=tuple(codes),
        description=" ".join(description.split())[:300] if isinstance(description, str) else "",
        most_chars=most if _count(most) else 0,
    )


def _voice(item: Any) -> Voice | None:
    if not isinstance(item, dict) or not isinstance(item.get("voice_id"), str):
        return None
    labels = item.get("labels")
    preview = item.get("preview_url")
    category = item.get("category")
    verified: list[tuple[str, str]] = []
    for entry in item.get("verified_languages") or []:
        if not isinstance(entry, dict):
            continue
        code = short_language(str(entry.get("language") or entry.get("locale") or ""))
        model = entry.get("model_id")
        if code:
            verified.append((code, model[:64] if isinstance(model, str) else ""))
    return Voice(
        id=item["voice_id"],
        name=str(item.get("name") or item["voice_id"])[:80],
        labels={str(k)[:40]: str(v)[:80] for k, v in labels.items()}
        if isinstance(labels, dict)
        else {},
        preview_url=preview if isinstance(preview, str) and preview.startswith(HTTP) else "",
        category=category[:40] if isinstance(category, str) else "",
        verified=tuple(verified),
    )
