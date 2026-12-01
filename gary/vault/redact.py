"""Vault values never reach the model or the transcript.

Before a tool result is sent to the model or stored, every vault secret value of 6 or more
characters is replaced with ``[vault:<item name>]``, also in its URL-encoded, base64 (standard
and URL-safe, with and without padding) and hex forms.

A command can also print a secret in pieces: reversed, cut, spaced out, one character per line.
After the replacement, the text is folded (case, whitespace and separators removed) and searched
for any 8-character piece of a folded secret, forwards or backwards. A hit withholds the whole
output, since a partly hidden secret is easy to put back together. Pieces made only of letters are
skipped (a word inside a password, "password", would hide ordinary output), except in a long
letters-only secret, which has no other pieces. The redactor only knows the values of
items while the Vault is unlocked, plus every value used since the daemon started (kept in this
process's memory only).
"""

from __future__ import annotations

import base64
import binascii
import re
import threading
from urllib.parse import quote, quote_plus

MIN_LENGTH = 6
PIECE = 8  # the shortest piece of a secret that withholds an output
_FOLD = re.compile(r"[\s\-_.,:;|/\\'\"`()\[\]{}<>+=*#~^]+")
WITHHELD = (
    "[Output withheld: it contained part of the Vault secret '{name}'. Gary never shows a Vault "
    "value, also not reversed, cut or spread out.]"
)


def fold(text: str) -> str:
    return _FOLD.sub("", text).lower()


def pieces(value: str) -> set[str]:
    """The 8-character pieces of a folded secret, forwards and backwards, that are unlikely to
    turn up in ordinary text."""
    out: set[str] = set()
    # a long secret of letters only (a random token) has no other pieces to find; in any other
    # secret, an all-letter piece may be a word ("password") and would hide ordinary output
    token_like = fold(value).isalpha() and len(fold(value)) >= 16
    for folded in (fold(value), fold(value)[::-1]):
        for i in range(len(folded) - PIECE + 1):
            piece = folded[i : i + PIECE]
            if token_like or not piece.isalpha():
                out.add(piece)
    return out


def forms(value: str) -> set[str]:
    """The spellings of a secret a command or a page might show."""
    raw = value.encode("utf-8")
    out = {value, quote(value, safe=""), quote_plus(value)}
    for encoded in (base64.b64encode(raw), base64.urlsafe_b64encode(raw)):
        text = encoded.decode("ascii")
        out.add(text)
        out.add(text.rstrip("="))
    out.add(binascii.hexlify(raw).decode("ascii"))
    out.add(binascii.hexlify(raw).decode("ascii").upper())
    return {f for f in out if len(f) >= MIN_LENGTH}


class Redactor:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._names: dict[str, str] = {}  # spelling -> item name
        self._pieces: dict[str, str] = {}  # folded 8-character piece -> item name
        self._pattern: re.Pattern[str] | None = None

    def add(self, name: str, value: str | None) -> None:
        if not value or len(value) < MIN_LENGTH:
            return
        with self._lock:
            for spelling in forms(value):
                self._names[spelling] = name
            for piece in pieces(value):
                self._pieces[piece] = name
            self._pattern = None

    def clear(self) -> None:
        with self._lock:
            self._names.clear()
            self._pieces.clear()
            self._pattern = None

    @property
    def empty(self) -> bool:
        return not self._names

    def redact(self, text: str) -> str:
        if not text or not self._names:
            return text
        with self._lock:
            if self._pattern is None:
                # longest first, so a value inside a longer spelling of another goes second
                spellings = sorted(self._names, key=len, reverse=True)
                self._pattern = re.compile("|".join(re.escape(s) for s in spellings))
            pattern, names, found = self._pattern, dict(self._names), dict(self._pieces)
        text = pattern.sub(lambda m: f"[vault:{names[m.group(0)]}]", text)
        if found:
            folded = fold(text)
            for i in range(len(folded) - PIECE + 1):
                name = found.get(folded[i : i + PIECE])
                if name is not None:
                    return WITHHELD.format(name=name)
        return text


# One redactor per process: the Vault fills it, the agent loop reads it.
REDACTOR = Redactor()
