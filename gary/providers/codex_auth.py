"""The ChatGPT login: OpenAI's device-code sign-in for Codex, and the tokens it gives.

OpenAI lets other apps use a ChatGPT plan through the Codex backend, as long as they say who
they are (see ``gary.providers.codex``). Signing in works like the Codex CLI's ``--device-auth``:
Gary asks for a code, the user enters it at auth.openai.com, and Gary trades the result for an
access token and a refresh token.

The tokens are Gary's own, in ``<GARY_HOME>/codex/auth.json`` (mode 600), in the same layout the
Codex CLI uses so the memory engine can read them with ``CODEX_HOME`` pointed there. They are
never shared with ``~/.codex``: a refresh token is single-use, and two apps refreshing one login
log each other out.

Flow and constants after Hermes Agent's ``hermes_cli/auth_codex.py`` (MIT, Nous Research).
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

from gary.config import gary_home

ISSUER = "https://auth.openai.com"
CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
TOKEN_URL = f"{ISSUER}/oauth/token"
VERIFY_URL = f"{ISSUER}/codex/device"
BASE_URL = "https://chatgpt.com/backend-api/codex"
REFRESH_SKEW = 120  # seconds before expiry a token is refreshed
LOGIN_TIMEOUT = 15 * 60


class CodexAuthError(Exception):
    """The ChatGPT login is missing, expired for good, or could not be made."""


def auth_dir() -> Path:
    return gary_home() / "codex"


def auth_path() -> Path:
    return auth_dir() / "auth.json"


def jwt_claims(token: str) -> dict[str, Any]:
    """The payload of a JWT, unchecked (only read for the expiry and the account)."""
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return {}


def account_headers(access_token: str) -> dict[str, str]:
    """The workspace headers the Codex backend wants, read from the token itself."""
    auth = jwt_claims(access_token).get("https://api.openai.com/auth") or {}
    headers: dict[str, str] = {}
    if isinstance(auth, dict):
        if auth.get("chatgpt_account_id"):
            headers["ChatGPT-Account-ID"] = str(auth["chatgpt_account_id"])
        residency = auth.get("chatgpt_data_residency") or auth.get("chatgpt_compute_residency")
        if residency:
            headers["x-openai-internal-codex-residency"] = str(residency).strip()
    return headers


def plan(access_token: str) -> str:
    """The ChatGPT plan the login is on (plus, pro, team...), or ''."""
    auth = jwt_claims(access_token).get("https://api.openai.com/auth") or {}
    return str(auth.get("chatgpt_plan_type") or "") if isinstance(auth, dict) else ""


def expiring(access_token: str, skew: int = REFRESH_SKEW) -> bool:
    exp = jwt_claims(access_token).get("exp")
    return isinstance(exp, int | float) and exp <= time.time() + skew


# the file ------------------------------------------------------------------------------------


def read() -> dict[str, Any] | None:
    try:
        data = json.loads(auth_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    tokens = data.get("tokens") if isinstance(data, dict) else None
    if isinstance(tokens, dict) and tokens.get("access_token"):
        return data
    return None


def write(tokens: dict[str, Any]) -> None:
    """Save a token set in the Codex CLI's layout, readable only by the owner."""
    folder = auth_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(folder, 0o700)
    access = str(tokens.get("access_token") or "")
    data = {
        "auth_mode": "chatgpt",
        "OPENAI_API_KEY": None,
        "tokens": {
            "id_token": tokens.get("id_token") or "",
            "access_token": access,
            "refresh_token": tokens.get("refresh_token") or "",
            "account_id": account_headers(access).get("ChatGPT-Account-ID", ""),
        },
        "last_refresh": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }
    temporary = auth_path().with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, auth_path())


def forget() -> bool:
    try:
        auth_path().unlink()
        return True
    except FileNotFoundError:
        return False


@contextmanager
def _lock() -> Iterator[None]:
    """One lock across processes for read, refresh and write: the refresh token is single-use."""
    auth_dir().mkdir(parents=True, exist_ok=True)
    with open(auth_dir() / "auth.lock", "w", encoding="utf-8") as handle:
        if fcntl is None:  # pragma: no cover - Windows
            yield
            return
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


# tokens --------------------------------------------------------------------------------------


def _post(url: str, client: httpx2.Client | None = None, **kwargs: Any) -> httpx2.Response:
    if client is not None:
        return client.post(url, **kwargs)
    with httpx2.Client(timeout=httpx2.Timeout(20.0)) as own:
        return own.post(url, **kwargs)


def refresh(refresh_token: str, *, client: httpx2.Client | None = None) -> dict[str, Any]:
    response = _post(
        TOKEN_URL,
        client,
        json={
            "client_id": CLIENT_ID,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": "openid profile email",
        },
        headers={"Content-Type": "application/json"},
    )
    if response.status_code != 200:
        detail = response.text[:300]
        if response.status_code in (400, 401) and (
            "refresh_token" in detail or "invalid_grant" in detail
        ):
            raise CodexAuthError(
                "The ChatGPT login has expired or was used by another app. "
                "Sign in again with: gary login chatgpt"
            )
        raise CodexAuthError(f"Refreshing the ChatGPT login failed ({response.status_code}).")
    tokens = response.json()
    if not tokens.get("access_token"):
        raise CodexAuthError("Refreshing the ChatGPT login gave no access token.")
    tokens.setdefault("refresh_token", refresh_token)
    return tokens


def access_token(*, client: httpx2.Client | None = None, force: bool = False) -> str:
    """A usable access token, refreshed first when it is about to expire (or ``force``)."""
    data = read()
    if data is None:
        raise CodexAuthError("Not signed in to ChatGPT. Run: gary login chatgpt")
    token = data["tokens"]["access_token"]
    if not force and not expiring(token):
        return token
    with _lock():
        current = read() or data
        newer = current["tokens"]["access_token"]
        if newer != token and not expiring(newer):
            return newer  # another process refreshed while we waited
        refresh_token = current["tokens"].get("refresh_token")
        if not refresh_token:
            raise CodexAuthError("The ChatGPT login has no refresh token. Run: gary login chatgpt")
        tokens = refresh(refresh_token, client=client)
        write(tokens)
        return tokens["access_token"]


# signing in ----------------------------------------------------------------------------------


def device_login(
    show: Callable[[str, str], None],
    *,
    client: httpx2.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
    timeout: float = LOGIN_TIMEOUT,
) -> dict[str, Any]:
    """Sign in with a device code. ``show(url, code)`` tells the user where to go; returns the
    tokens once they have signed in (and saves them)."""
    response = _post(
        f"{ISSUER}/api/accounts/deviceauth/usercode",
        client,
        json={"client_id": CLIENT_ID},
        headers={"Content-Type": "application/json"},
    )
    if response.status_code == 429:
        raise CodexAuthError("OpenAI is limiting sign-ins right now. Wait a minute and try again.")
    if response.status_code != 200:
        raise CodexAuthError(f"OpenAI did not give a sign-in code ({response.status_code}).")
    device = response.json()
    user_code, device_id = device.get("user_code"), device.get("device_auth_id")
    if not user_code or not device_id:
        raise CodexAuthError("OpenAI's sign-in answer was missing its code.")
    interval = max(3, int(device.get("interval") or 5))
    show(VERIFY_URL, user_code)

    deadline = time.monotonic() + timeout
    code: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        sleep(interval)
        poll = _post(
            f"{ISSUER}/api/accounts/deviceauth/token",
            client,
            json={"device_auth_id": device_id, "user_code": user_code},
            headers={"Content-Type": "application/json"},
        )
        if poll.status_code == 200:
            code = poll.json()
            break
        if poll.status_code not in (403, 404):  # those two mean: not signed in yet
            raise CodexAuthError(f"Waiting for the sign-in failed ({poll.status_code}).")
    if code is None:
        raise CodexAuthError("The sign-in timed out after 15 minutes.")
    if not code.get("authorization_code") or not code.get("code_verifier"):
        raise CodexAuthError("OpenAI's sign-in answer was missing its authorization code.")

    exchange = _post(
        TOKEN_URL,
        client,
        data={
            "grant_type": "authorization_code",
            "code": code["authorization_code"],
            "redirect_uri": f"{ISSUER}/deviceauth/callback",
            "client_id": CLIENT_ID,
            "code_verifier": code["code_verifier"],
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    if exchange.status_code != 200:
        raise CodexAuthError(f"Finishing the sign-in failed ({exchange.status_code}).")
    tokens = exchange.json()
    if not tokens.get("access_token"):
        raise CodexAuthError("Finishing the sign-in gave no access token.")
    write(tokens)
    return tokens


def list_models(*, client: httpx2.Client | None = None) -> list[str]:
    """The models this ChatGPT plan may use, from the Codex backend's catalog."""
    token = access_token(client=client)
    headers = {"Authorization": f"Bearer {token}", **identity_headers(), **account_headers(token)}
    # The catalog hides models newer than the client version it is told; ask as the newest.
    for version in ("99.0.0", "0.0.0"):
        url = f"{BASE_URL}/models?client_version={version}"
        response = (
            client.get(url, headers=headers)
            if client is not None
            else httpx2.get(url, headers=headers, timeout=20.0)
        )
        if response.status_code != 200:
            continue
        data = response.json()
        rows = data.get("models") or data.get("data") or []
        names = [
            str(row.get("slug") or row.get("id") or "")
            for row in rows
            if isinstance(row, dict) and row.get("visibility", "list") != "hide"
        ]
        names = [name for name in names if name]
        if names:
            return names
    return []


def identity_headers() -> dict[str, str]:
    """Who is calling: OpenAI asks apps on the Codex backend to name themselves."""
    from gary import __version__

    return {"originator": "gary-agent", "User-Agent": f"GaryAgent/{__version__}"}
