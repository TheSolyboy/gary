"""Import logins from a password manager's CSV export: Chrome, 1Password and Bitwarden.

Logins only (website, username, password) plus authenticator keys where the export has them
(1Password's ``otpauth`` column, Bitwarden's ``login_totp``). Archived/trashed items, notes,
cards, passkeys and items without a website or password are skipped. The export is plain text:
the screen reminds the owner to delete it.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from gary.vault.origin import OriginError, normalise


@dataclass
class Imported:
    name: str
    origin: str
    username: str
    password: str
    totp: str = ""
    note: str = ""


@dataclass
class ImportResult:
    logins: list[Imported]
    skipped: int
    format: str


def _sniff(header: list[str]) -> str:
    names = {h.strip().lower() for h in header}
    if {"login_uri", "login_username", "login_password"} <= names:
        return "bitwarden"
    if {"url", "username", "password"} <= names and ("otpauth" in names or "title" in names):
        return "1password"
    if {"name", "url", "username", "password"} <= names:
        return "chrome"
    raise ValueError(
        "This doesn't look like a Chrome, 1Password or Bitwarden export (no website, "
        "username and password columns)."
    )


def parse(text: str, wanted: str | None = None) -> ImportResult:
    text = text.lstrip("﻿")
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        raise ValueError("The file is empty.") from None
    kind = _sniff(header)
    if wanted and wanted != kind:
        raise ValueError(f"This looks like a {kind} export, not {wanted}.")
    columns = {h.strip().lower(): i for i, h in enumerate(header)}

    def get(row: list[str], *names: str) -> str:
        for name in names:
            index = columns.get(name)
            if index is not None and index < len(row):
                return row[index].strip()
        return ""

    logins: list[Imported] = []
    skipped = 0
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue
        if kind == "bitwarden":
            if get(row, "type") not in ("", "login"):
                skipped += 1
                continue
            url = get(row, "login_uri").split(",")[0]
            name = get(row, "name")
            username = get(row, "login_username")
            password = get(row, "login_password")
            totp = get(row, "login_totp")
            note = get(row, "notes")
        elif kind == "1password":
            if get(row, "archived").lower() in ("true", "1", "yes"):
                skipped += 1
                continue
            url = get(row, "url")
            name = get(row, "title", "name")
            username = get(row, "username")
            password = get(row, "password")
            totp = get(row, "otpauth", "one-time password")
            note = get(row, "notes")
        else:
            url = get(row, "url")
            name = get(row, "name")
            username = get(row, "username")
            password = get(row, "password")
            totp = ""
            note = get(row, "note")
        if not url or not password:
            skipped += 1
            continue
        try:
            origin = normalise(url)
        except OriginError:
            skipped += 1
            continue
        logins.append(
            Imported(
                name=name or origin.split("://", 1)[1],
                origin=origin,
                username=username,
                password=password,
                totp=totp,
                note=note,
            )
        )
    return ImportResult(logins, skipped, kind)
