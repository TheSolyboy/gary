"""The Vault: logins, cards and secrets, encrypted, used by the server and never shown to the
model. See docs/design/security.md §5.

Files in ``$GARY_HOME/vault/`` (mode 0700): ``vault.json`` (the KDF, the wrapped vault key, the
unlock mode, failed attempts) and, in auto-unlock mode only, ``key`` (the raw vault key, 0600).
Items live in the database (``vault_items``), each secret sealed with AES-256-GCM under the
vault key and bound to its id and type. Every use is a row in ``vault_use``.

What leaves this module: metadata for lists and the model (name, type, origin, the first two
characters of the username, a card's brand, last four digits and expiry), and secret values only
to the server's own fill and terminal paths and to a passphrase-checked reveal.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import sqlite3
import stat
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gary.vault import crypto
from gary.vault.origin import OriginError, normalise
from gary.vault.redact import REDACTOR
from gary.vault.totp import TotpError
from gary.vault.totp import parse as parse_totp

LOGIN, CARD, SECRET = "login", "card", "secret"
TYPES = (LOGIN, CARD, SECRET)
TERMINAL_RULES = ("ask", "always", "never")  # ask each session (default), always, never

ABSENT, LOCKED, UNLOCKED = "absent", "locked", "unlocked"
PASSPHRASE, AUTO = "passphrase", "auto"

MAX_ATTEMPTS = 5  # wrong passphrases within WINDOW before a lockout
WINDOW = 15 * 60
LOCKOUT = 15 * 60
MIN_PASSPHRASE = 8


class VaultError(Exception):
    """Something the owner can act on, in one line."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Item:
    id: str
    type: str
    name: str
    origin: str = ""
    hint: str = ""  # the first two characters of the username
    meta: dict[str, Any] = field(default_factory=dict)
    created_at: float = 0.0
    updated_at: float = 0.0
    last_used_at: float | None = None
    last_used_session: str | None = None

    def public(self) -> dict[str, Any]:
        """For the app's lists: never a secret."""
        data = {
            "id": self.id,
            "type": self.type,
            "name": self.name,
            "origin": self.origin,
            "hint": self.hint,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_used_at": self.last_used_at,
            "last_used_session": self.last_used_session,
        }
        meta = dict(self.meta)
        data.update(
            {
                "username": meta.get("username", "") if self.type == LOGIN else "",
                "has_totp": bool(meta.get("has_totp")),
                "cardholder": meta.get("cardholder", ""),
                "brand": meta.get("brand", ""),
                "last4": meta.get("last4", ""),
                "expiry": meta.get("expiry", ""),
                "terminal": meta.get("terminal", "ask"),
                "note": meta.get("note", ""),
            }
        )
        return data

    def for_model(self) -> dict[str, Any]:
        """What the agent may know: name, type, website, a hint. Nothing that signs in."""
        out: dict[str, Any] = {"name": self.name, "type": self.type}
        if self.type == LOGIN:
            out.update(
                origin=self.origin,
                username_starts=self.hint,
                authenticator=bool(self.meta.get("has_totp")),
            )
        elif self.type == CARD:
            out.update(
                brand=self.meta.get("brand", ""),
                last4=self.meta.get("last4", ""),
                expiry=self.meta.get("expiry", ""),
            )
        else:
            out.update(terminal=self.meta.get("terminal", "ask"))
        return out


def card_brand(number: str) -> str:
    if number.startswith("4"):
        return "Visa"
    if number[:2] in {"51", "52", "53", "54", "55"} or "2221" <= number[:4] <= "2720":
        return "Mastercard"
    if number[:2] in {"34", "37"}:
        return "Amex"
    return "Card"


def luhn_ok(number: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _expiry(text: str) -> str:
    raw = text.strip().replace(" ", "")
    for sep in ("/", "-", "."):
        if sep in raw:
            month, year = raw.split(sep, 1)
            break
    else:
        if len(raw) in (4, 6) and raw.isdigit():
            month, year = raw[:2], raw[2:]
        else:
            raise VaultError("The expiry is written MM/YY, like 08/29.")
    if not (month.isdigit() and year.isdigit() and 1 <= int(month) <= 12):
        raise VaultError("The expiry is written MM/YY, like 08/29.")
    year = year[-2:]
    return f"{int(month):02d}/{year}"


class Vault:
    """One Gary home's Vault. Thread-safe enough for the daemon (one lock around state)."""

    def __init__(self, home: Path, conn: sqlite3.Connection) -> None:
        self.home = Path(home)
        self.conn = conn
        self.folder = self.home / "vault"
        self._key: bytes | None = None
        self._lock = threading.RLock()
        self._granted: dict[str, set[str]] = {}  # session -> item ids allowed in its terminal
        self._used: dict[str, str] = {}  # secrets used since start (redacted even when locked)

    # files ----------------------------------------------------------------------------------

    @property
    def header_path(self) -> Path:
        return self.folder / "vault.json"

    @property
    def key_path(self) -> Path:
        return self.folder / "key"

    def _header(self) -> dict[str, Any] | None:
        try:
            return json.loads(self.header_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _write_header(self, header: dict[str, Any]) -> None:
        from gary.configedit import write_atomic

        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.folder, 0o700)
        write_atomic(self.header_path, json.dumps(header, indent=1), mode=0o600)

    # state ----------------------------------------------------------------------------------

    @property
    def state(self) -> str:
        if self._header() is None:
            return ABSENT
        return UNLOCKED if self._key is not None else LOCKED

    @property
    def unlock_mode(self) -> str:
        header = self._header() or {}
        return str(header.get("unlock", PASSPHRASE))

    def status(self) -> dict[str, Any]:
        header = self._header() or {}
        locked_until = float(header.get("locked_until") or 0)
        count = self.conn.execute("SELECT COUNT(*) FROM vault_items").fetchone()[0]
        return {
            "state": self.state,
            "unlock": self.unlock_mode if header else None,
            "items": int(count),
            "locked_out_until": locked_until if locked_until > time.time() else None,
        }

    def setup(self, passphrase: str, unlock: str = PASSPHRASE) -> None:
        with self._lock:
            if self._header() is not None:
                raise VaultError("The Vault is already set up.", 409)
            self._check_passphrase(passphrase)
            if unlock not in (PASSPHRASE, AUTO):
                raise VaultError("The unlock mode is passphrase or auto.")
            kdf = crypto.Kdf.new()
            key = crypto.new_key()
            header = {
                "version": 1,
                "kdf": kdf.json(),
                "wrapped": crypto.b64(crypto.wrap_key(key, passphrase, kdf)),
                "check": crypto.check_value(key),
                "unlock": unlock,
                "created_at": time.time(),
                "attempts": [],
                "locked_until": 0,
            }
            self._write_header(header)
            if unlock == AUTO:
                self._write_key(key)
            self._key = key
            self._fill_redactor()

    @staticmethod
    def _check_passphrase(passphrase: str) -> None:
        if not isinstance(passphrase, str) or len(passphrase) < MIN_PASSPHRASE:
            raise VaultError(f"The passphrase needs at least {MIN_PASSPHRASE} characters.")

    def _write_key(self, key: bytes) -> None:
        from gary.configedit import write_atomic

        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_atomic(self.key_path, crypto.b64(key), mode=0o600)

    def auto_unlock(self) -> bool:
        """At start in auto-unlock mode: read the key file, check it against the vault, use it.
        A wrong or missing key leaves the Vault locked and changes nothing (fail closed)."""
        with self._lock:
            header = self._header()
            if header is None or header.get("unlock") != AUTO or self._key is not None:
                return False
            try:
                mode = stat.S_IMODE(self.key_path.stat().st_mode)
                if mode & 0o077:
                    return False  # readable by others: don't trust it
                key = crypto.unb64(self.key_path.read_text(encoding="ascii").strip())
            except (OSError, ValueError):
                return False
            if crypto.check_value(key) != header.get("check"):
                return False
            self._key = key
            self._fill_redactor()
            return True

    def verify(self, passphrase: str) -> bytes:
        """The vault key, if the passphrase is right. Counts wrong attempts and locks out."""
        with self._lock:
            header = self._header()
            if header is None:
                raise VaultError("The Vault isn't set up yet.", 404)
            now = time.time()
            if float(header.get("locked_until") or 0) > now:
                wait = int(float(header["locked_until"]) - now) // 60 + 1
                raise VaultError(f"Too many wrong passphrases. Try again in {wait} min.", 429)
            try:
                key = crypto.unwrap_key(
                    crypto.unb64(header["wrapped"]),
                    passphrase or "",
                    crypto.Kdf.from_json(header["kdf"]),
                )
            except crypto.VaultCryptoError:
                attempts = [a for a in header.get("attempts", []) if now - float(a) < WINDOW]
                attempts.append(now)
                header["attempts"] = attempts
                if len(attempts) >= MAX_ATTEMPTS:
                    header["locked_until"] = now + LOCKOUT
                    header["attempts"] = []
                self._write_header(header)
                raise VaultError("That passphrase isn't right.", 403) from None
            if header.get("attempts"):
                header["attempts"] = []
                self._write_header(header)
            return key

    def unlock(self, passphrase: str) -> None:
        key = self.verify(passphrase)
        with self._lock:
            self._key = key
            self._fill_redactor()

    def lock(self) -> None:
        with self._lock:
            self._key = None
            self._granted.clear()
            REDACTOR.clear()
            for name, value in self._used.items():  # still redacted: a command may echo it
                REDACTOR.add(name.split("\x00", 1)[0], value)

    def change_passphrase(self, old: str, new: str) -> None:
        self._check_passphrase(new)
        key = self.verify(old)
        with self._lock:
            header = self._header() or {}
            kdf = crypto.Kdf.new()
            header["kdf"] = kdf.json()
            header["wrapped"] = crypto.b64(crypto.wrap_key(key, new, kdf))
            self._write_header(header)

    def set_unlock_mode(self, mode: str, passphrase: str) -> None:
        if mode not in (PASSPHRASE, AUTO):
            raise VaultError("The unlock mode is passphrase or auto.")
        key = self.verify(passphrase)
        with self._lock:
            header = self._header() or {}
            header["unlock"] = mode
            self._write_header(header)
            if mode == AUTO:
                self._write_key(key)
            else:
                with contextlib.suppress(FileNotFoundError):
                    self.key_path.unlink()

    def _need_key(self) -> bytes:
        if self._key is None:
            if self._header() is None:
                raise VaultError("The Vault isn't set up yet.", 404)
            raise VaultError("The Vault is locked.", 423)
        return self._key

    # items ----------------------------------------------------------------------------------

    def _row_item(self, row: sqlite3.Row) -> Item:
        return Item(
            id=row["id"],
            type=row["type"],
            name=row["name"],
            origin=row["origin"] or "",
            hint=row["hint"] or "",
            meta=json.loads(row["meta"] or "{}"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_used_at=row["last_used_at"],
            last_used_session=row["last_used_session"],
        )

    def items(self) -> list[Item]:
        rows = self.conn.execute("SELECT * FROM vault_items ORDER BY lower(name)").fetchall()
        return [self._row_item(r) for r in rows]

    def get(self, item_id: str) -> Item:
        row = self.conn.execute("SELECT * FROM vault_items WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise VaultError("No such item in the Vault.", 404)
        return self._row_item(row)

    def find(self, name: str) -> Item:
        """An item by its name (what the agent uses), exact first, then case-insensitive."""
        rows = self.conn.execute("SELECT * FROM vault_items").fetchall()
        items = [self._row_item(r) for r in rows]
        for item in items:
            if item.name == name:
                return item
        folded = [i for i in items if i.name.casefold() == str(name).casefold()]
        if len(folded) == 1:
            return folded[0]
        raise VaultError(f"No Vault item is called '{name}'.", 404)

    def _secret(self, item: Item, key: bytes | None = None) -> dict[str, Any]:
        key = key or self._need_key()
        row = self.conn.execute(
            "SELECT secret FROM vault_items WHERE id = ?", (item.id,)
        ).fetchone()
        try:
            raw = crypto.open_sealed(key, bytes(row["secret"]), crypto.item_aad(item.id, item.type))
        except crypto.VaultCryptoError as exc:
            raise VaultError("This item can't be opened with the Vault's key.", 409) from exc
        return json.loads(raw.decode("utf-8"))

    def _seal(self, item_id: str, kind: str, secret: dict[str, Any]) -> bytes:
        key = self._need_key()
        data = json.dumps(secret, ensure_ascii=False).encode("utf-8")
        return crypto.seal(key, data, crypto.item_aad(item_id, kind))

    def add(self, fields: dict[str, Any]) -> Item:
        kind = fields.get("type")
        if kind not in TYPES:
            raise VaultError("The type is login, card or secret.")
        item_id = secrets.token_hex(8)
        meta, secret, origin, hint = self._parse(kind, fields, None, None)
        name = str(fields.get("name") or "").strip()
        if not name:
            name = origin.split("://", 1)[-1] if origin else kind
        now = time.time()
        with self._lock:
            sealed = self._seal(item_id, kind, secret)
            self.conn.execute(
                "INSERT INTO vault_items (id, type, name, origin, hint, meta, secret, created_at,"
                " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (item_id, kind, name[:200], origin, hint, json.dumps(meta), sealed, now, now),
            )
            self._remember(name, secret)
        return self.get(item_id)

    def update(self, item_id: str, fields: dict[str, Any]) -> Item:
        item = self.get(item_id)
        with self._lock:
            current = self._secret(item)
            meta, secret, origin, hint = self._parse(item.type, fields, item, current)
            name = str(fields.get("name", item.name) or item.name).strip()[:200]
            sealed = self._seal(item.id, item.type, secret)
            self.conn.execute(
                "UPDATE vault_items SET name = ?, origin = ?, hint = ?, meta = ?, secret = ?,"
                " updated_at = ? WHERE id = ?",
                (name, origin, hint, json.dumps(meta), sealed, time.time(), item.id),
            )
            self._remember(name, secret)
        return self.get(item_id)

    def delete(self, item_id: str) -> None:
        self.get(item_id)
        self.conn.execute("DELETE FROM vault_items WHERE id = ?", (item_id,))

    def _parse(
        self,
        kind: str,
        fields: dict[str, Any],
        item: Item | None,
        current: dict[str, Any] | None,
    ) -> tuple[dict[str, Any], dict[str, Any], str, str]:
        """Check one item's fields. Returns (meta, secret, origin, hint). On an update, fields
        left out keep their value."""
        meta = dict(item.meta) if item else {}
        secret = dict(current or {})
        origin = item.origin if item else ""
        note = fields.get("note")
        if note is not None:
            meta["note"] = str(note)[:2000]
        if kind == LOGIN:
            if "origin" in fields or item is None:
                try:
                    origin = normalise(str(fields.get("origin") or ""))
                except OriginError as exc:
                    raise VaultError(str(exc)) from exc
            if "username" in fields or item is None:
                meta["username"] = str(fields.get("username") or "").strip()[:300]
            if "password" in fields and fields["password"] not in (None, ""):
                secret["password"] = str(fields["password"])
            if not secret.get("password"):
                raise VaultError("A login needs a password.")
            if "totp" in fields:
                raw = str(fields.get("totp") or "").strip()
                if raw:
                    try:
                        parse_totp(raw)
                    except TotpError as exc:
                        raise VaultError(str(exc)) from exc
                    secret["totp"] = raw
                else:
                    secret.pop("totp", None)
            meta["has_totp"] = bool(secret.get("totp"))
            hint = str(meta.get("username", ""))[:2]
        elif kind == CARD:
            if "cvc" in fields or "cvv" in fields or "security_code" in fields:
                raise VaultError("Gary never stores a card's security code.")
            if "number" in fields and fields["number"] not in (None, ""):
                number = "".join(ch for ch in str(fields["number"]) if ch.isdigit())
                if not 12 <= len(number) <= 19 or not luhn_ok(number):
                    raise VaultError("That card number isn't valid.")
                secret["number"] = number
                meta["last4"] = number[-4:]
                meta["brand"] = card_brand(number)
            if not secret.get("number"):
                raise VaultError("A card needs its number.")
            if "expiry" in fields or item is None:
                meta["expiry"] = _expiry(str(fields.get("expiry") or ""))
            if "cardholder" in fields or item is None:
                meta["cardholder"] = str(fields.get("cardholder") or "").strip()[:200]
            hint = ""
        else:
            if "value" in fields and fields["value"] not in (None, ""):
                secret["value"] = str(fields["value"])
            if not secret.get("value"):
                raise VaultError("A secret needs its value.")
            if "terminal" in fields or item is None:
                rule = str(fields.get("terminal") or "ask")
                if rule not in TERMINAL_RULES:
                    raise VaultError("The terminal rule is ask, always or never.")
                meta["terminal"] = rule
            hint = ""
            origin = ""
        return meta, secret, origin, hint

    # use ------------------------------------------------------------------------------------

    def _remember(self, name: str, secret: dict[str, Any]) -> None:
        for field_name in ("password", "number", "value", "totp"):
            value = secret.get(field_name)
            if value:
                REDACTOR.add(name, str(value))

    def _fill_redactor(self) -> None:
        for item in self.items():
            try:
                self._remember(item.name, self._secret(item))
            except VaultError:
                continue

    def claim(self, item: Item, kind: str, session_id: str | None, detail: str = "") -> int:
        """Start one use: a row that is never run twice (claimed -> done | interrupted)."""
        cur = self.conn.execute(
            "INSERT INTO vault_use (item_id, item_name, ts, session_id, kind, state, detail)"
            " VALUES (?, ?, ?, ?, ?, 'claimed', ?)",
            (item.id, item.name, time.time(), session_id, kind, detail[:300]),
        )
        self.conn.execute(
            "UPDATE vault_items SET last_used_at = ?, last_used_session = ? WHERE id = ?",
            (time.time(), session_id, item.id),
        )
        return int(cur.lastrowid or 0)

    def finish(self, use_id: int, state: str) -> None:
        self.conn.execute("UPDATE vault_use SET state = ? WHERE id = ?", (state, use_id))

    def interrupted_at_start(self) -> int:
        """At daemon start: a use still claimed was cut off; it is never repeated."""
        cur = self.conn.execute(
            "UPDATE vault_use SET state = 'interrupted' WHERE state = 'claimed'"
        )
        return cur.rowcount

    def uses(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM vault_use ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def secret_value(self, item: Item, field_name: str) -> str:
        """A value for the server's own use (a fill, a command's environment)."""
        secret = self._secret(item)
        value = secret.get(field_name)
        if not value:
            raise VaultError(f"'{item.name}' has no {field_name}.", 404)
        self._used[f"{item.name}\x00{field_name}"] = str(value)
        return str(value)

    def totp_code(self, item: Item) -> str:
        raw = self._secret(item).get("totp")
        if not raw:
            raise VaultError(f"'{item.name}' has no authenticator key.", 404)
        return parse_totp(str(raw)).code()

    def reveal(self, item_id: str, passphrase: str, session: str | None = None) -> dict[str, Any]:
        """The secret fields of one item, for the owner's own screen. Always needs the
        passphrase, also while unlocked (a Gary token alone never shows a secret)."""
        key = self.verify(passphrase)  # also while locked: the passphrase opens the key
        item = self.get(item_id)
        secret = self._secret(item, key)
        self.conn.execute(
            "INSERT INTO vault_use (item_id, item_name, ts, session_id, kind, state, detail)"
            " VALUES (?, ?, ?, NULL, 'reveal', 'done', '')",
            (item.id, item.name, time.time()),
        )
        out = {k: v for k, v in secret.items() if k != "totp"}
        if secret.get("totp"):
            out["totp"] = secret["totp"]
            with contextlib.suppress(TotpError):
                out["code"] = parse_totp(str(secret["totp"])).code()
        return out

    # terminal -------------------------------------------------------------------------------

    def terminal_rule(self, item: Item) -> str:
        return str(item.meta.get("terminal", "ask")) if item.type == SECRET else "ask"

    def granted(self, session_id: str, item: Item) -> bool:
        return item.id in self._granted.get(session_id, set())

    def grant(self, session_id: str, item: Item) -> None:
        self._granted.setdefault(session_id, set()).add(item.id)

    @staticmethod
    def env_name(name: str) -> str:
        cleaned = "".join(ch if ch.isalnum() else "_" for ch in name.upper()).strip("_")
        return f"GARY_SECRET_{cleaned or 'ITEM'}"

    # import and export ----------------------------------------------------------------------

    def import_csv(self, text: str, kind: str | None = None) -> dict[str, int]:
        from gary.vault.csvimport import parse

        try:
            parsed = parse(text, kind)
        except ValueError as exc:
            raise VaultError(str(exc)) from exc
        self._need_key()
        existing = {
            (i.origin, str(i.meta.get("username", ""))): i for i in self.items() if i.type == LOGIN
        }
        added = updated = 0
        for login in parsed.logins:
            found = existing.get((login.origin, login.username))
            fields: dict[str, Any] = {"password": login.password}
            if found is not None:
                if login.totp and not found.meta.get("has_totp"):
                    fields["totp"] = login.totp
                try:
                    self.update(found.id, fields)
                    updated += 1
                except VaultError:
                    continue
                continue
            try:
                self.add(
                    {
                        "type": LOGIN,
                        "name": login.name,
                        "origin": login.origin,
                        "username": login.username,
                        "password": login.password,
                        "totp": login.totp,
                        "note": login.note,
                    }
                )
                added += 1
            except VaultError:
                parsed.skipped += 1
        return {"added": added, "updated": updated, "skipped": parsed.skipped}

    def export(self, passphrase: str) -> dict[str, Any]:
        """Every item, encrypted under a key derived from the passphrase (new salt), so the
        file is safe to keep and only opens with that passphrase."""
        self.verify(passphrase)
        items = []
        for item in self.items():
            items.append({"item": item.public(), "secret": self._secret(item)})
        kdf = crypto.Kdf.new()
        key = kdf.derive(passphrase)
        sealed = crypto.seal(key, json.dumps(items).encode("utf-8"), b"gary-vault|v1|export")
        return {
            "format": "gary-vault-export",
            "version": 1,
            "kdf": kdf.json(),
            "data": crypto.b64(sealed),
            "items": len(items),
            "at": time.time(),
        }
