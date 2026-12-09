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

    def wire(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "name": self.name}
        if self.labels:
            out["labels"] = self.labels
        if self.preview_url:
            out["preview_url"] = self.preview_url
        if self.category:
            out["category"] = self.category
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

    def key(self) -> str:
        """The key, or "" when none is set."""

    async def voices(self) -> list[Voice]: ...

    async def usage(self) -> Usage:
        """The characters used in this billing period and the period's limit."""
        ...

    async def transcribe(
        self, audio: bytes, media_type: str, *, model: str, language: str
    ) -> Transcript: ...

    def speak(self, text: str, *, voice: str, model: str) -> AsyncIterator[bytes]:
        """The audio (mp3) as it is made. An async generator: a failure the provider answers
        with comes from the first `__anext__`, before any audio."""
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
