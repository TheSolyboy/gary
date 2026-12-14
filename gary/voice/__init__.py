"""Voice: Gary's own brain with a provider's ears and mouth.

Speech to text, a normal turn in the open chat, text to speech. Not a provider's own
conversational agent: the model, the memory, the tools and the approvals are all Gary's. A
provider is a small class (see `Provider`); today there is one, ElevenLabs. The key is a secret
on the daemon (`ELEVENLABS_API_KEY` in `.env`) and the apps never see it.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

DEFAULT_PROVIDER = "elevenlabs"
MAX_SPEAK_CHARS = 3000
MAX_AUDIO_BYTES = 25 * 1024 * 1024
# What the apps' recorders make (webm and ogg in browsers, mp4 on Apple systems) and what a file is
AUDIO_TYPES = ("audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav")

# Ids that go into a url or a request body, so only these characters
VOICE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
MODEL_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
LANGUAGE = re.compile(r"[A-Za-z]{2,3}")


class VoiceError(Exception):
    """A voice request that did not work. ``status`` is what the daemon answers with."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str


@dataclass
class Voice:
    id: str
    name: str
    labels: dict[str, str] = field(default_factory=dict)
    preview_url: str = ""
    # the provider's kind of voice: "premade" is a stock voice, "cloned" one the owner made
    category: str = ""
    # the languages the provider has checked this voice in, as (short code, speech model)
    verified: tuple[tuple[str, str], ...] = ()

    @property
    def languages(self) -> list[str]:
        """The short codes this voice is checked in (or its ``language`` label), in order."""
        found = [code for code, _ in self.verified]
        label = short_language(self.labels.get("language", ""))
        return list(dict.fromkeys([*found, *([label] if label else [])]))

    def wire(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "name": self.name}
        if self.labels:
            out["labels"] = self.labels
        if self.preview_url:
            out["preview_url"] = self.preview_url
        if self.category:
            out["category"] = self.category
        if self.languages:
            out["languages"] = self.languages
        return out


@dataclass(frozen=True)
class SpeechModel:
    """A text-to-speech model the account can use."""

    id: str
    name: str
    languages: tuple[str, ...] = ()  # short codes
    description: str = ""
    most_chars: int = 0  # the longest text one request takes; 0 when the provider does not say

    def wire(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "name": self.name, "languages": list(self.languages)}
        if self.description:
            out["description"] = self.description
        if self.most_chars:
            out["most_chars"] = self.most_chars
        return out


@dataclass(frozen=True)
class Usage:
    """What the account has spent in this period, in the provider's unit (characters)."""

    used: int
    limit: int
    resets_at: int | None  # Unix seconds, when the provider says
    tier: str

    def wire(self) -> dict[str, Any]:
        return {
            "used": self.used,
            "limit": self.limit,
            "left": max(0, self.limit - self.used),
            "resets_at": self.resets_at,
            "tier": self.tier,
            "unit": "characters",
        }


class Provider(Protocol):
    """What a voice provider does. Every call takes the key from the environment when it is
    made, so a key set from the apps works at once. Errors are `VoiceError`."""

    name: str  # the id in `[voice] provider`
    label: str  # what the person reads: "ElevenLabs"
    key_name: str  # the secret that holds the key
    stt_models: tuple[str, ...]  # the speech to text models one can choose, the default first

    def key(self) -> str:
        """The key, or "" when none is set."""

    async def voices(self) -> list[Voice]: ...

    async def models(self) -> list[SpeechModel]:
        """The text-to-speech models of the account."""
        ...

    async def usage(self) -> Usage:
        """The characters used in this billing period and the period's limit."""
        ...

    async def transcribe(
        self,
        audio: bytes,
        media_type: str,
        *,
        model: str,
        language: str,
        key_terms: list[str] | tuple[str, ...] = (),
    ) -> Transcript:
        """The recording as text. ``key_terms``: words to expect (names, places)."""
        ...

    def speak(
        self, text: str, *, voice: str, model: str, language: str = ""
    ) -> AsyncIterator[bytes]:
        """The audio (mp3) as it is made, in ``language`` (a short code) when one is given. An
        async generator: a failure the provider answers with comes from the first `__anext__`,
        before any audio."""
        ...


def provider(name: str) -> Provider:
    """The provider called ``name``."""
    if name == DEFAULT_PROVIDER:
        from gary.voice.elevenlabs import ElevenLabs

        return ElevenLabs()
    raise KeyError(name)


PROVIDERS = (DEFAULT_PROVIDER,)


def media_base(content_type: str) -> str:
    """`audio/webm;codecs=opus` -> `audio/webm`."""
    return content_type.split(";", 1)[0].strip().lower()


# ISO 639-3 (and the other spellings speech to text answers with) to the two-letter code text to
# speech takes. A code not here and longer than two letters is passed on as it is.
SHORT = {
    "eng": "en", "nor": "no", "nob": "no", "nno": "no", "nb": "no", "nn": "no", "swe": "sv",
    "dan": "da", "deu": "de", "ger": "de", "fra": "fr", "fre": "fr", "spa": "es", "ita": "it",
    "nld": "nl", "dut": "nl", "fin": "fi", "isl": "is", "ice": "is", "pol": "pl", "por": "pt",
    "jpn": "ja", "zho": "zh", "chi": "zh", "cmn": "zh", "kor": "ko", "rus": "ru", "ukr": "uk",
    "tur": "tr", "ara": "ar", "hin": "hi", "ces": "cs", "cze": "cs", "ell": "el", "gre": "el",
    "hun": "hu", "ron": "ro", "rum": "ro", "slk": "sk", "slo": "sk", "hrv": "hr", "bul": "bg",
    "vie": "vi", "ind": "id", "msa": "ms", "may": "ms", "tam": "ta", "fil": "fil", "tgl": "fil",
    "est": "et", "lav": "lv", "lit": "lt", "slv": "sl", "srp": "sr", "cat": "ca", "eus": "eu",
    "glg": "gl", "heb": "he", "fas": "fa", "per": "fa", "tha": "th", "urd": "ur", "ben": "bn",
}  # fmt: skip


def short_language(code: str) -> str:
    """A language code as text to speech takes it: `nor`, `nb` and `nb-NO` are `no`, `eng` and
    `en-US` are `en`. Empty for anything that is not a language code."""
    base = code.strip().lower().replace("_", "-").split("-", 1)[0]
    if not LANGUAGE.fullmatch(base):
        return ""
    return SHORT.get(base, base)


# What the model is told a language is called (the code alone, "no", reads as a word)
NAMES = {
    "no": "Norwegian", "en": "English", "sv": "Swedish", "da": "Danish", "de": "German",
    "fr": "French", "es": "Spanish", "it": "Italian", "nl": "Dutch", "fi": "Finnish",
    "is": "Icelandic", "pl": "Polish", "pt": "Portuguese", "ja": "Japanese", "zh": "Chinese",
    "ko": "Korean", "ru": "Russian", "uk": "Ukrainian", "tr": "Turkish", "ar": "Arabic",
    "hi": "Hindi", "cs": "Czech", "el": "Greek", "hu": "Hungarian", "ro": "Romanian",
}  # fmt: skip


def language_name(code: str) -> str:
    return NAMES.get(code, f"the language with the code {code}")
