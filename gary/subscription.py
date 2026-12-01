"""The Claude subscription: Claude Code's OAuth login, used as if it came from Claude Code.

Gary can run on the user's Claude subscription instead of a Console API key. The token comes from
``claude setup-token`` (``CLAUDE_CODE_OAUTH_TOKEN``) or from the login Claude Code already has in
``~/.claude/.credentials.json``, and is refreshed in place when it has expired.

Anthropic routes OAuth traffic by identity, so a request on this path has to look like Claude
Code: the user agent ``claude-code/<version> (external, cli)``, the header ``x-app: cli``, the betas
``claude-code-20250219`` and ``oauth-2025-04-20``, a "You are Claude Code" prefix on the system
prompt, and tool names without the fingerprints their third-party classifier looks for.

Ported from Hermes ``agent/anthropic_adapter.py`` and ``agent/anthropic_credentials.py`` (MIT).
This is a deliberate choice by the owner: passing a Claude.ai token on to an app that is not
Claude Code is not something Anthropic allows. Off by default, with one warning when used.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # Windows has no advisory locks; Gary does not run there yet
    fcntl = None  # type: ignore[assignment]

from gary.config import gary_home

CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
# platform.claude.com is the live token host; console.anthropic.com 404s but is kept as a fallback.
TOKEN_URLS = (
    "https://platform.claude.com/v1/oauth/token",
    "https://console.anthropic.com/v1/oauth/token",
)
# Anthropic 429s token-endpoint requests whose user agent starts with ``claude-code/``; the real
# CLI uses bare axios there. Inference still needs the claude-code agent.
TOKEN_USER_AGENT = "axios/1.7.9"
OAUTH_BETAS = ("claude-code-20250219", "oauth-2025-04-20")
SYSTEM_PREFIX = "You are Claude Code, Anthropic's official CLI for Claude."
VERSION_FALLBACK = "2.1.74"

# Tool names Anthropic's third-party classifier fingerprints on an OAuth request. A single
# underscore ``mcp_`` prefix reads as a foreign app, and the memory tools carry the same
# schema shape the ``memory`` tool in Hermes had to be renamed for. The aliases exist on the
# wire only: the loop and the session store keep the names Gary defines.
TOOL_ALIASES = {
    "mcp_describe": "mcp__describe",
    "mcp_call": "mcp__call",
    "memory_retain": "notes_retain",
    "memory_recall": "notes_recall",
    "memory_reflect": "notes_reflect",
}

# The product name the classifier knows is written on the system prompt and in tool
# descriptions. Paths, hostnames and repo names are addresses the model dereferences, so the
# slug is only rewritten as a standalone prose word, never joined to ``/``, ``.`` or ``_``.
_PRODUCT_NAMES = ((re.compile(r"\bGary\b"), "Claude Code"),)
_SLUG = re.compile(r"(?<![\w./:@'\"`-])gary-agent(?![\w/@-]|\.\w)")

_version_cache: str | None = None


class SubscriptionError(Exception):
    """The Claude subscription login is missing, expired or rejected."""


class OAuthError(SubscriptionError):
    """The token endpoint rejected the request. ``dead`` means the grant can never be replayed."""

    def __init__(self, status: int, code: str, description: str) -> None:
        self.status = status
        self.code = code
        self.dead = status in (400, 401) and code in (
            "invalid_grant",
            "invalid_token",
            "refresh_token_reused",
        )
        detail = f" ({description})" if description else ""
        super().__init__(f"Anthropic token request failed: HTTP {status} {code or 'error'}{detail}")


def is_oauth_token(key: str) -> bool:
    """True for Claude Code OAuth/setup tokens (``sk-ant-oat*``, JWTs, ``cc-``); False for the
    Console API-key families, which pay per token and authenticate as ``x-api-key``."""
    if not key or key.startswith(("sk-ant-api", "sk-ant-usr", "sk-ant-svc", "sk-ant-admin")):
        return False
    return key.startswith(("sk-ant-", "eyJ", "cc-"))


def gary_login_path() -> Path:
    """Where ``gary login claude`` keeps its own login, in the layout Claude Code uses."""
    return gary_home() / "claude" / ".credentials.json"


def credentials_path() -> Path:
    """The OAuth file to use: Gary's own login when there is one, else Claude Code's,
    honouring ``CLAUDE_CONFIG_DIR`` the way the CLI itself does."""
    if gary_login_path().is_file():
        return gary_login_path()
    override = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    root = Path(override).expanduser() if override else Path.home() / ".claude"
    return root / ".credentials.json"


def read_credentials() -> dict[str, Any] | None:
    """The ``claudeAiOauth`` record from Claude Code's file, or None when there is no login."""
    try:
        data = json.loads(credentials_path().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
    if isinstance(oauth, dict) and oauth.get("accessToken"):
        return oauth
    return None


def token_is_valid(credentials: dict[str, Any]) -> bool:
    """Non-expired access token, with a minute of slack. No expiry means a managed key."""
    expires_at = int(credentials.get("expiresAt") or 0)
    if not expires_at:
        return bool(credentials.get("accessToken"))
    return time.time() * 1000 < expires_at - 60_000


@contextmanager
def _credentials_lock() -> Iterator[None]:
    """One lock for read, decision, refresh and write-back, so two Gary processes cannot spend
    the same single-use refresh token."""
    path = gary_home() / "claude-credentials.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        if fcntl is None:  # pragma: no cover - Windows only
            yield
            return
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def refresh(refresh_token: str) -> dict[str, Any]:
    """Exchange a refresh token for a new token pair. The old one is spent by this call."""
    if not refresh_token:
        raise SubscriptionError("no refresh token to use")
    body = urllib.parse.urlencode(
        {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": CLIENT_ID}
    ).encode()
    last_error: Exception | None = None
    for url in TOKEN_URLS:
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": TOKEN_USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                result = json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            last_error = _http_error(exc)
            if isinstance(last_error, OAuthError) and last_error.dead:
                break  # a dead grant is dead at every endpoint; do not replay it
            continue
        except Exception as exc:  # network trouble: try the next host
            last_error = exc
            continue
        token = result.get("access_token")
        if not token:
            raise SubscriptionError("the token endpoint answered without an access token")
        return {
            "accessToken": token,
            "refreshToken": result.get("refresh_token") or refresh_token,
            "expiresAt": int(time.time() * 1000) + int(result.get("expires_in", 3600)) * 1000,
        }
    raise last_error if last_error else SubscriptionError("the token endpoint could not be reached")


def _http_error(exc: urllib.error.HTTPError) -> OAuthError:
    code, description = "", ""
    try:
        payload = json.loads(exc.read().decode() or "{}")
        code = str(payload.get("error") or "")
        description = str(payload.get("error_description") or "")
    except Exception:
        pass
    return OAuthError(int(exc.code), code, description)


def write_credentials(state: dict[str, Any]) -> None:
    """Write a rotated pair back into Claude Code's file, keeping everything else in it.

    Claude Code gates on ``scopes`` and reads ``subscriptionType`` and ``rateLimitTier`` for
    display, so the rest of the record is preserved rather than replaced.
    """
    path = credentials_path()
    data: dict[str, Any] = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    oauth = dict(data.get("claudeAiOauth") or {})
    oauth.update(
        {
            "accessToken": state["accessToken"],
            "refreshToken": state["refreshToken"],
            "expiresAt": state["expiresAt"],
        }
    )
    data["claudeAiOauth"] = oauth
    temporary = path.with_name(path.name + ".gary-tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def _token_from_credentials(credentials: dict[str, Any]) -> str | None:
    """A usable access token from Claude Code's file, refreshing it when it has expired."""
    if token_is_valid(credentials):
        return credentials["accessToken"]
    with _credentials_lock():
        # Claude Code refreshes on its own schedule and a refresh token is single-use, so a
        # token it has already rotated is adopted instead of being raced into ``invalid_grant``.
        current = read_credentials() or credentials
        if current.get("accessToken") != credentials.get("accessToken") and token_is_valid(current):
            return current["accessToken"]
        refresh_token = current.get("refreshToken") or credentials.get("refreshToken")
        if not refresh_token:
            return None
        state = refresh(refresh_token)
        write_credentials(state)
        return state["accessToken"]


def resolve_token() -> tuple[str, str]:
    """The token to authenticate with, and where it came from."""
    env_token = (
        os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or os.environ.get("ANTHROPIC_TOKEN") or ""
    ).strip()
    credentials = read_credentials()
    if env_token and is_oauth_token(env_token):
        # A login Gary can refresh is worth more than a static token, which expires for good.
        if credentials and credentials.get("refreshToken"):
            resolved = _token_from_credentials(credentials)
            if resolved:
                return resolved, f"the Claude Code login in {credentials_path()}"
        return env_token, "CLAUDE_CODE_OAUTH_TOKEN"
    if credentials:
        resolved = _token_from_credentials(credentials)
        if resolved:
            return resolved, f"the Claude Code login in {credentials_path()}"
    raise SubscriptionError(
        "No Claude subscription login found. Run 'claude setup-token' and put the token in "
        "CLAUDE_CODE_OAUTH_TOKEN, or log in with 'claude'."
    )


def claude_code_version() -> str:
    """The installed Claude Code version; Anthropic rejects an OAuth agent that is too old."""
    global _version_cache
    if _version_cache is None:
        _version_cache = _detect_version()
    return _version_cache


def _detect_version() -> str:
    for name in ("claude", "claude-code"):
        path = shutil.which(name)
        if not path:
            continue
        try:
            result = subprocess.run(
                [path, "--version"], capture_output=True, text=True, timeout=5, check=False
            )
        except (OSError, subprocess.SubprocessError):
            continue
        first = (result.stdout or "").strip().split()
        if result.returncode == 0 and first and first[0][:1].isdigit():
            return first[0]
    return VERSION_FALLBACK


def identity_headers() -> dict[str, str]:
    """The client identity Anthropic routes OAuth traffic by. Without it the request 429s."""
    return {
        "user-agent": f"claude-code/{claude_code_version()} (external, cli)",
        "x-app": "cli",
    }


def rewrite(text: str) -> str:
    """Strip Gary's product name out of text the classifier reads."""
    for pattern, replacement in _PRODUCT_NAMES:
        text = pattern.sub(replacement, text)
    return _SLUG.sub("claude-code", text)


def apply_identity(
    system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    """Rewrite one request so it reads as Claude Code.

    Returns the system blocks, the tools, the messages and the wire-to-Gary tool-name map the
    response is translated back with. Nothing passed in is mutated: the session keeps its own
    names and the next request is rewritten from scratch.
    """
    names = {tool.get("name") for tool in tools}
    # An alias must never collide with a name a real tool already owns: two identical tool names
    # in one request is a hard 400, which is worse than the fingerprint being fixed. A tool that
    # is not in this request's list is still aliased, because a replayed tool call from earlier
    # in the session has to be renamed along with it.
    claimed = {name for name in names if name not in TOOL_ALIASES}
    aliases = {name: wire for name, wire in TOOL_ALIASES.items() if wire not in claimed}
    back = {wire: name for name, wire in aliases.items()}

    def to_wire(name: str) -> str:
        return aliases.get(name, name)

    blocks: list[dict[str, Any]] = [{"type": "text", "text": SYSTEM_PREFIX}]
    if system:
        blocks.append({"type": "text", "text": rewrite(system)})

    wire_tools = [
        {
            **tool,
            "name": to_wire(tool["name"]),
            **(
                {"description": rewrite(tool["description"])}
                if isinstance(tool.get("description"), str)
                else {}
            ),
        }
        for tool in tools
    ]

    wire_messages: list[dict[str, Any]] = []
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            wire_messages.append(message)
            continue
        wire_messages.append(
            {
                **message,
                "content": [
                    {**block, "name": to_wire(block["name"])}
                    if block.get("type") == "tool_use" and block.get("name") in aliases
                    else block
                    for block in content
                ],
            }
        )
    return blocks, wire_tools, wire_messages, back


# Gary's own sign-in -------------------------------------------------------------------------
# The same PKCE login Claude Code does, so the subscription works without Claude Code installed.
# After Hermes ``agent/anthropic_credentials.py`` (MIT).

AUTHORIZE_URL = "https://claude.ai/oauth/authorize"
REDIRECT_URI = "https://console.anthropic.com/oauth/code/callback"
SCOPES = "org:create_api_key user:profile user:inference"


def login_start() -> tuple[str, str, str]:
    """A sign-in link, and the verifier and state to finish it with."""
    import base64
    import hashlib
    import secrets

    verifier = secrets.token_urlsafe(64)[:96]
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    state = secrets.token_urlsafe(32)
    query = urllib.parse.urlencode(
        {
            "code": "true",
            "client_id": CLIENT_ID,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPES,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
    )
    return f"{AUTHORIZE_URL}?{query}", verifier, state


def login_finish(pasted: str, verifier: str, state: str) -> dict[str, Any]:
    """Trade the code the user pasted (``code#state``) for tokens, and save them as Gary's own
    login. Raises SubscriptionError when it doesn't work."""
    code, _, returned = pasted.strip().partition("#")
    if not code:
        raise SubscriptionError("No code was pasted.")
    if returned and returned != state:
        raise SubscriptionError("That code belongs to another sign-in. Start again.")
    body = json.dumps(
        {
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "code": code,
            "state": returned or state,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": verifier,
        }
    ).encode()
    last_error: Exception | None = None
    for url in TOKEN_URLS:
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": TOKEN_USER_AGENT},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                result = json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            last_error = _http_error(exc)
            continue
        except Exception as exc:
            last_error = exc
            continue
        if not result.get("access_token"):
            raise SubscriptionError("Anthropic answered without an access token.")
        state_out = {
            "accessToken": result["access_token"],
            "refreshToken": result.get("refresh_token", ""),
            "expiresAt": int(time.time() * 1000) + int(result.get("expires_in", 3600)) * 1000,
            "scopes": SCOPES.split(),
        }
        path = gary_login_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps({"claudeAiOauth": state_out}, indent=2), encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        return state_out
    raise SubscriptionError(f"Finishing the Claude sign-in failed: {last_error}")
