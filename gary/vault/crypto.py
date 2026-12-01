"""The Vault's keys: a random vault key that encrypts every item, wrapped by a key derived from
the owner's passphrase.

- KDF: scrypt from the standard library, parameters stored with the vault (measured on the
  build server so a derive takes about half a second, see docs/design/security.md §9).
- Cipher: AES-256-GCM (``cryptography``), a random 96-bit nonce per encryption, and associated
  data that binds a ciphertext to its item id and type, so a value copied to another row does
  not open.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass
from typing import Any

KEY_BYTES = 32
NONCE_BYTES = 12
SALT_BYTES = 16

# scrypt cost: n=2^17, r=8, p=1 takes 128 MB and roughly 0.3-0.6 s on a home server.
SCRYPT_N = 1 << 17
SCRYPT_R = 8
SCRYPT_P = 1

WRAP_AAD = b"gary-vault|v1|key"
CHECK_AAD = b"gary-vault|v1|check"


class VaultCryptoError(Exception):
    """A wrong passphrase, a wrong key, or data that was changed."""


def _aesgcm(key: bytes) -> Any:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    return AESGCM(key)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


@dataclass(frozen=True)
class Kdf:
    salt: bytes
    n: int = SCRYPT_N
    r: int = SCRYPT_R
    p: int = SCRYPT_P

    def derive(self, passphrase: str) -> bytes:
        return hashlib.scrypt(
            passphrase.encode("utf-8"),
            salt=self.salt,
            n=self.n,
            r=self.r,
            p=self.p,
            maxmem=256 * 1024 * 1024,
            dklen=KEY_BYTES,
        )

    def json(self) -> dict[str, Any]:
        return {"name": "scrypt", "salt": b64(self.salt), "n": self.n, "r": self.r, "p": self.p}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Kdf:
        if data.get("name") != "scrypt":
            raise VaultCryptoError("unknown key derivation")
        return cls(unb64(data["salt"]), int(data["n"]), int(data["r"]), int(data["p"]))

    @classmethod
    def new(cls) -> Kdf:
        return cls(secrets.token_bytes(SALT_BYTES))


def new_key() -> bytes:
    return secrets.token_bytes(KEY_BYTES)


def seal(key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    return nonce + _aesgcm(key).encrypt(nonce, plaintext, aad)


def open_sealed(key: bytes, sealed: bytes, aad: bytes) -> bytes:
    from cryptography.exceptions import InvalidTag

    if len(sealed) < NONCE_BYTES + 16:
        raise VaultCryptoError("the data is too short")
    try:
        return _aesgcm(key).decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], aad)
    except InvalidTag as exc:
        raise VaultCryptoError("wrong key, or the data was changed") from exc


def wrap_key(vault_key: bytes, passphrase: str, kdf: Kdf) -> bytes:
    return seal(kdf.derive(passphrase), vault_key, WRAP_AAD)


def unwrap_key(wrapped: bytes, passphrase: str, kdf: Kdf) -> bytes:
    key = open_sealed(kdf.derive(passphrase), wrapped, WRAP_AAD)
    if len(key) != KEY_BYTES:
        raise VaultCryptoError("the vault key has the wrong size")
    return key


def item_aad(item_id: str, kind: str) -> bytes:
    return f"gary-vault|v1|{item_id}|{kind}".encode()


def check_value(vault_key: bytes) -> str:
    """A value stored with the vault so a key read from the auto-unlock file can be checked
    before anything is written with it (fail closed on a wrong key)."""
    return hmac.new(vault_key, CHECK_AAD, hashlib.sha256).hexdigest()
