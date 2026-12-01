"""Authenticator codes (TOTP, RFC 6238) from an ``otpauth://`` URI or a base32 setup key.

The key never leaves the server: the Vault types the current code into a page itself.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import struct
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlparse

ALGORITHMS = {"SHA1": hashlib.sha1, "SHA256": hashlib.sha256, "SHA512": hashlib.sha512}


class TotpError(ValueError):
    pass


@dataclass(frozen=True)
class Totp:
    secret: bytes
    digits: int = 6
    period: int = 30
    algorithm: str = "SHA1"

    def code(self, at: float | None = None) -> str:
        counter = int((time.time() if at is None else at) // self.period)
        mac = hmac.new(self.secret, struct.pack(">Q", counter), ALGORITHMS[self.algorithm])
        digest = mac.digest()
        offset = digest[-1] & 0x0F
        value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
        return str(value % (10**self.digits)).zfill(self.digits)


def _base32(text: str) -> bytes:
    cleaned = "".join(text.split()).replace("-", "").upper()
    if not cleaned:
        raise TotpError("the authenticator key is empty")
    cleaned += "=" * (-len(cleaned) % 8)
    try:
        return base64.b32decode(cleaned)
    except (ValueError, base64.binascii.Error) as exc:
        raise TotpError(
            "the authenticator key isn't a valid setup key (letters A-Z and digits 2-7)"
        ) from exc


def parse(text: str) -> Totp:
    """An authenticator from what a site shows next to its QR code: an ``otpauth://totp/...``
    URI or the plain base32 setup key."""
    text = text.strip()
    if text.lower().startswith("otpauth://"):
        url = urlparse(text)
        if url.netloc.lower() != "totp":
            raise TotpError("only time-based codes (otpauth://totp) are supported")
        query = {k.lower(): v[-1] for k, v in parse_qs(url.query).items()}
        secret = _base32(unquote(query.get("secret", "")))
        algorithm = query.get("algorithm", "SHA1").upper()
        if algorithm not in ALGORITHMS:
            raise TotpError(f"unsupported algorithm {algorithm}")
        try:
            digits = int(query.get("digits", "6"))
            period = int(query.get("period", "30"))
        except ValueError as exc:
            raise TotpError("digits and period must be numbers") from exc
        if digits not in (6, 7, 8) or not 10 <= period <= 300:
            raise TotpError("unsupported digits or period")
        return Totp(secret, digits, period, algorithm)
    return Totp(_base32(text))
