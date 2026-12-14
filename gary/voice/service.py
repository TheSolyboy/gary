"""What the /v1/voice routes do, apart from the HTTP: the settings, the checks, the voice list's
short memory, and the audio's way through."""

from __future__ import annotations

import hashlib
import time
from collections.abc import AsyncIterator
from typing import Any

from gary.config import VoiceConfig
from gary.server.http import Request
from gary.strings import t
from gary.voice import (
    AUDIO_TYPES,
    LANGUAGE,
    MAX_AUDIO_BYTES,
    MAX_SPEAK_CHARS,
    VOICE_ID,
    Provider,
    SpeechModel,
    Usage,
    Voice,
    VoiceError,
    media_base,
    short_language,
)
from gary.voice import provider as make_provider
from gary.voice.clips import Clips
from gary.voice.trace import ID as TRACE_ID

VOICES_TTL = 600.0  # seconds the voice list is kept


def state(config: VoiceConfig) -> dict[str, Any]:
    """The settings the apps read, and whether voice can be used now (on, and a key is set)."""
    key = make_provider(config.provider).key()
    return {
        "enabled": config.enabled,
        "ready": config.enabled and bool(key),
        "provider": config.provider,
        "voice": config.voice,
        "tts_model": config.tts_model,
        "stt_model": config.stt_model,
        "language": config.language,
        "model": config.model,
        "effort": config.effort,
        "read_only": config.read_only,
        "trace": config.trace,
        "key_terms": list(config.key_terms),
        "keep_clips": config.keep_clips,
        "stt_models": list(make_provider(config.provider).stt_models),
    }


def ready(config: VoiceConfig) -> Provider:
    """The provider, when voice is on and has its key. VoiceError 409 (in plain words) else."""
    provider = make_provider(config.provider)
    if not config.enabled:
        raise VoiceError(409, t("voice.off"))
    if not provider.key():
        raise VoiceError(409, t("voice.no_key", provider=provider.label))
    return provider


class VoiceVoices:
    """The provider's voices and speech models, each asked for at most once in 10 minutes (and
    again when the key changes). One entry each: there is one key at a time."""

    def __init__(self) -> None:
        self._kept: tuple[tuple[str, str], float, list[Voice]] | None = None
        self._models: tuple[tuple[str, str], float, list[SpeechModel]] | None = None

    @staticmethod
    def _who(provider: Provider) -> tuple[str, str]:
        return (provider.name, hashlib.sha256(provider.key().encode()).hexdigest()[:16])

    async def _all(self, provider: Provider) -> list[Voice]:
        who = self._who(provider)
        now = time.monotonic()
        if self._kept is not None and self._kept[0] == who and now - self._kept[1] < VOICES_TTL:
            return self._kept[2]
        found = await provider.voices()
        self._kept = (who, now, found)
        return found

    async def list(self, provider: Provider, language: str = "", model: str = "") -> dict[str, Any]:
        """{voices, default}: the account's voices and the one that speaks when none is chosen
        (for ``language`` when one is given)."""
        found = await self._all(provider)
        return {
            "voices": [voice.wire() for voice in found],
            "default": default_voice(found, provider, language, model) if found else "",
        }

    async def default_id(self, provider: Provider, language: str = "", model: str = "") -> str:
        """The voice used when none is chosen (see ``default_voice``)."""
        return default_voice(await self._all(provider), provider, language, model)

    async def models(self, provider: Provider) -> list[SpeechModel]:
        who = self._who(provider)
        now = time.monotonic()
        kept = self._models
        if kept is not None and kept[0] == who and now - kept[1] < VOICES_TTL:
            return kept[2]
        found = await provider.models()
        self._models = (who, now, found)
        return found


def default_voice(
    found: list[Voice], provider: Provider, language: str = "", model: str = ""
) -> str:
    """The voice that speaks when none is chosen. For a language: the first voice the provider
    has checked in that language with this speech model, then in it with any model, then one
    labelled with it. Otherwise (and when none is): the account's first stock ("premade") voice,
    else its first voice. A voice the owner cloned is never picked by itself: an account's own
    voice (a clone made for something else) should not speak for Gary unless he picks it."""
    if not found:
        raise VoiceError(409, t("voice.no_voices", provider=provider.label))
    own = [voice for voice in found if voice.category != "cloned"]
    if language:
        for fits in (
            lambda v: (language, model) in v.verified,
            lambda v: any(code == language for code, _ in v.verified),
            lambda v: short_language(v.labels.get("language", "")) == language,
        ):
            matching = [voice for voice in own if fits(voice)]
            if matching:
                stock = [voice for voice in matching if voice.category == "premade"]
                return (stock or matching)[0].id
    stock = [voice for voice in found if voice.category == "premade"]
    return (stock or found)[0].id


async def models(provider: Provider, config: VoiceConfig, voices: VoiceVoices) -> dict[str, Any]:
    """{models, chosen}: the account's text-to-speech models and the one in use."""
    found = await voices.models(provider)
    return {"models": [model.wire() for model in found], "chosen": config.tts_model}


async def usage(provider: Provider) -> dict[str, Any]:
    spent: Usage = await provider.usage()
    return spent.wire()


def _language(value: Any) -> str:
    if not isinstance(value, str) or not LANGUAGE.fullmatch(value.strip()):
        raise VoiceError(400, t("voice.bad_language"))
    return value.strip().lower()


async def transcribe(
    provider: Provider, config: VoiceConfig, request: Request, key_terms: list[str]
) -> dict[str, Any]:
    """The recording as text: {text, language, ms}, with ``key_terms`` (gary/voice/terms.py)."""
    media = media_base(request.headers.get("content-type", ""))
    if media not in AUDIO_TYPES:
        raise VoiceError(415, t("voice.bad_type"))
    if len(request.body) > MAX_AUDIO_BYTES:
        raise VoiceError(413, t("voice.too_big", mb=MAX_AUDIO_BYTES // (1024 * 1024)))
    if not request.body:
        raise VoiceError(400, t("voice.empty_audio"))
    asked = request.query.get("language")
    language = _language(asked) if asked else config.language
    started = time.monotonic()
    heard = await provider.transcribe(
        request.body, media, model=config.stt_model, language=language, key_terms=key_terms
    )
    return {
        "text": heard.text,
        "language": short_language(heard.language),
        "ms": int((time.monotonic() - started) * 1000),
    }


def keep_clip(clips: Clips, config: VoiceConfig, request: Request, heard: dict[str, Any]) -> None:
    """Keep the clip just heard and what it was heard as ([voice] keep_clips)."""
    trace = request.query.get("trace", "")
    asked = request.query.get("language", "")
    clips.keep(
        request.body,
        media_base(request.headers.get("content-type", "")),
        {
            "heard": heard["text"],
            "language": heard["language"],
            "language_asked": asked or config.language,
            "model": config.stt_model,
            "provider": config.provider,
            "ms": heard["ms"],
            "trace": trace if TRACE_ID.fullmatch(trace) else "",
        },
    )


async def speak(
    provider: Provider, config: VoiceConfig, voices: VoiceVoices, body: dict[str, Any]
) -> AsyncIterator[bytes]:
    """The audio of ``body["text"]``, with its first chunk already in hand: a failure the
    provider answers with is raised here, before the daemon sends a byte."""
    text = body.get("text")
    text = " ".join(text.split()) if isinstance(text, str) else ""
    if not 1 <= len(text) <= MAX_SPEAK_CHARS:
        raise VoiceError(400, t("voice.bad_text", most=MAX_SPEAK_CHARS))
    voice = body.get("voice") or config.voice
    if not isinstance(voice, str) or (voice and not VOICE_ID.fullmatch(voice)):
        raise VoiceError(400, t("voice.bad_voice"))
    # the language he set, else the one his words were heard in (the app passes it on)
    heard = body.get("language") or ""
    language = config.language or (_language(heard) if heard else "")
    language = short_language(language)
    model = config.tts_model
    voice = voice or await voices.default_id(provider, language, model)
    stream = provider.speak(text, voice=voice, model=model, language=language)
    try:
        first = await stream.__anext__()
    except BaseException:
        await stream.aclose()  # type: ignore[attr-defined]
        raise
    return _after(first, stream)


async def _after(first: bytes, rest: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    try:
        yield first
        async for chunk in rest:
            yield chunk
    finally:
        await rest.aclose()  # type: ignore[attr-defined]
