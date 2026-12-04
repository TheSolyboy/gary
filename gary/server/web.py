"""The web UI that ``gary serve`` hands out under ``/``, and the cookie login it uses.

The web UI is the desktop app's React code built without chat (``apps/desktop``, ``npm run
build:web``); the built files live in ``gary/web/static`` so a plain install ships them and no
Node is needed at runtime. It is served with the right content types, hashed assets cached for a
year and ``index.html`` revalidated on every load, an SPA fallback for client routes, and no way
out of the folder.

A browser never holds the token. The login page sends it once to ``POST /v1/web/login``, which
answers with an ``HttpOnly``, ``SameSite=Strict`` session cookie (``Secure`` behind https) and a
CSRF value the page keeps in memory. Every request that changes something with that cookie must
send the CSRF value in ``X-Gary-CSRF`` and, when the browser says where it comes from, an
``Origin`` that is the page's own. Wrong tokens are rate-limited per client; the right token
always signs in.
Sessions live in ``web-sessions.json`` in Gary's home (only hashes of the cookies), last 30 days,
and end when the token changes or on ``POST /v1/web/logout``.

    POST /v1/web/login     {token}  -> {csrf, expires} and the cookie; 401 wrong, 429 too many
    GET  /v1/web/session   -> {signed_in, csrf, expires} for the cookie; {signed_in: false}
    POST /v1/web/logout    -> ends the session and clears the cookie
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import hmac
import json
import os
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from gary.server.http import HttpError, Request, Response

WEB_ROOT = Path(__file__).resolve().parent.parent / "web" / "static"
SESSIONS_FILE = "web-sessions.json"
SESSION_SECONDS = 30 * 86400
MAX_SESSIONS = 64
CSRF_HEADER = "x-gary-csrf"

# Wrong tokens: this many per client address in one window. The right token is never held up:
# whoever sends wrong ones must not be able to lock the owner out.
LOGIN_WINDOW_SECONDS = 60.0
LOGIN_TRIES_PER_CLIENT = 5
LOGIN_CLIENTS_KEPT = 1024  # addresses whose wrong tokens are remembered, at most

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".map": "application/json",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".txt": "text/plain; charset=utf-8",
}
COMPRESS = {".html", ".js", ".mjs", ".css", ".json", ".map", ".svg", ".txt", ".webmanifest"}
GZIP_CACHE_BYTES = 4 * 1024 * 1024
IMMUTABLE = "public, max-age=31536000, immutable"

# The page loads only its own files and talks only to its own server.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


# --- static files -------------------------------------------------------------------------------


class StaticSite:
    """The built web UI in one folder, answered for GET and HEAD."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self._gzip: dict[tuple[str, int, int], bytes] = {}
        self._gzip_bytes = 0

    @property
    def built(self) -> bool:
        return (self.root / "index.html").is_file()

    def answer(self, request: Request) -> Response:
        if not self.built:
            raise HttpError(404, "the web UI is not built into this Gary")
        path, fallback = self._find(request.path)
        if path is None:
            raise HttpError(404, "not found")
        return self._file(path, request, index=fallback or path.name == "index.html")

    def _find(self, raw: str) -> tuple[Path | None, bool]:
        """The file for a URL path, or index.html for a client route; never outside the root."""
        parts = [part for part in raw.split("/") if part]
        for part in parts:
            if part in (".", "..") or part.startswith(".") or any(c in part for c in "\\:\0"):
                return None, False
        if not parts:
            return self.root / "index.html", False
        candidate = self.root.joinpath(*parts).resolve()
        if not candidate.is_relative_to(self.root):
            return None, False
        if candidate.is_file():
            return candidate, False
        # A client route (/memory, /sessions/abc) gets the page; a missing file stays missing.
        if parts[0] == "assets" or "." in parts[-1]:
            return None, False
        return self.root / "index.html", True

    def _file(self, path: Path, request: Request, *, index: bool) -> Response:
        stat = path.stat()
        suffix = path.suffix.lower()
        headers = {
            "content-type": TYPES.get(suffix, "application/octet-stream"),
            "x-content-type-options": "nosniff",
            "referrer-policy": "no-referrer",
        }
        immutable = path.parent == self.root / "assets" and not index
        headers["cache-control"] = IMMUTABLE if immutable else "no-cache"
        if suffix == ".html":
            headers["content-security-policy"] = CSP
            headers["x-frame-options"] = "DENY"

        gzipped = suffix in COMPRESS and stat.st_size > 1024 and _accepts_gzip(request)
        if suffix in COMPRESS:
            headers["vary"] = "Accept-Encoding"
        etag = f'"{stat.st_size:x}-{stat.st_mtime_ns:x}{"-gz" if gzipped else ""}"'
        headers["etag"] = etag
        if etag in _etags(request.headers.get("if-none-match", "")):
            return Response(304, headers=headers, body=b"")

        body = self._gzipped(path, stat) if gzipped else path.read_bytes()
        if gzipped:
            headers["content-encoding"] = "gzip"
        return Response(200, headers=headers, body=body)

    def _gzipped(self, path: Path, stat: os.stat_result) -> bytes:
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        cached = self._gzip.get(key)
        if cached is not None:
            return cached
        packed = gzip.compress(path.read_bytes(), compresslevel=6, mtime=0)
        if self._gzip_bytes + len(packed) > GZIP_CACHE_BYTES:
            self._gzip.clear()
            self._gzip_bytes = 0
        self._gzip[key] = packed
        self._gzip_bytes += len(packed)
        return packed


def _accepts_gzip(request: Request) -> bool:
    for item in request.headers.get("accept-encoding", "").split(","):
        name, _, params = item.strip().partition(";")
        if name.strip().lower() == "gzip":
            return params.replace(" ", "").lower() not in ("q=0", "q=0.0", "q=0.00", "q=0.000")
    return False


def _etags(header: str) -> set[str]:
    return {tag.strip().removeprefix("W/") for tag in header.split(",") if tag.strip()}


# --- login --------------------------------------------------------------------------------------


@dataclass
class WebSession:
    csrf: str
    expires: float


class LoginLimiter:
    """Counts wrong tokens per client, in a sliding window."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.clients: dict[str, deque[float]] = {}

    def _trim(self, times: deque[float], now: float) -> None:
        while times and now - times[0] >= LOGIN_WINDOW_SECONDS:
            times.popleft()

    def wait(self, client: str) -> int:
        """Seconds until this client's next wrong token is looked at again, or 0."""
        now = self.clock()
        mine = self.clients.get(client)
        if mine is None:
            return 0
        self._trim(mine, now)
        if not mine:
            del self.clients[client]
            return 0
        if len(mine) < LOGIN_TRIES_PER_CLIENT:
            return 0
        return max(1, int(LOGIN_WINDOW_SECONDS - (now - mine[0]) + 0.999))

    def failed(self, client: str) -> None:
        now = self.clock()
        mine = self.clients.setdefault(client, deque(maxlen=LOGIN_TRIES_PER_CLIENT))
        mine.append(now)
        if len(self.clients) > LOGIN_CLIENTS_KEPT:
            for name in list(self.clients):
                self._trim(self.clients[name], now)
                if not self.clients[name]:
                    del self.clients[name]
            while len(self.clients) > LOGIN_CLIENTS_KEPT:  # still too many: the oldest go
                del self.clients[next(iter(self.clients))]

    def succeeded(self, client: str) -> None:
        self.clients.pop(client, None)


class WebAuth:
    """Token-for-cookie login for the web UI, and the checks for requests that carry the cookie."""

    def __init__(
        self,
        home: Path,
        token: str,
        *,
        clock: Callable[[], float] = time.time,
        limiter: LoginLimiter | None = None,
    ) -> None:
        self.path = home / SESSIONS_FILE
        self.token = token
        self.clock = clock
        self.limiter = limiter or LoginLimiter()
        digest = hashlib.sha256(token.encode()).hexdigest()
        # The cookie's name is per daemon, so two Garys on one host (other ports) don't clash;
        # the key ties every session to this token, so a new token ends them all.
        self.cookie_name = f"gary_{digest[:10]}"
        self.key = digest[:16]
        self.sessions: dict[str, WebSession] = self._load()

    # storage ---------------------------------------------------------------------------------

    def _load(self) -> dict[str, WebSession]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or data.get("key") != self.key:
            return {}
        now = self.clock()
        sessions: dict[str, WebSession] = {}
        for digest, entry in (data.get("sessions") or {}).items():
            with contextlib.suppress(KeyError, TypeError, ValueError):
                session = WebSession(str(entry["csrf"]), float(entry["expires"]))
                if session.expires > now:
                    sessions[str(digest)] = session
        return sessions

    def _save(self) -> None:
        data = {
            "key": self.key,
            "sessions": {
                digest: {"csrf": s.csrf, "expires": s.expires}
                for digest, s in self.sessions.items()
            },
        }
        temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}")
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            os.replace(temporary, self.path)
        except OSError:
            with contextlib.suppress(OSError):
                temporary.unlink()

    # the cookie ------------------------------------------------------------------------------

    def _cookie_value(self, request: Request) -> str | None:
        for item in request.headers.get("cookie", "").split(";"):
            name, _, value = item.strip().partition("=")
            if name == self.cookie_name and value:
                return value.strip('"')
        return None

    def session(self, request: Request) -> WebSession | None:
        value = self._cookie_value(request)
        if value is None:
            return None
        digest = _digest(value)
        session = self.sessions.get(digest)
        if session is None:
            return None
        if session.expires <= self.clock():
            del self.sessions[digest]
            self._save()
            return None
        return session

    def _set_cookie(self, request: Request, value: str, max_age: int) -> str:
        parts = [
            f"{self.cookie_name}={value}",
            "Path=/",
            f"Max-Age={max_age}",
            "HttpOnly",
            "SameSite=Strict",
        ]
        if _https(request):
            parts.append("Secure")
        return "; ".join(parts)

    def allows(self, request: Request, session: WebSession) -> bool:
        """May this cookie request change something? It must carry the CSRF value and, when the
        browser names an Origin, come from this server's own page."""
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not hmac.compare_digest(sent.encode(), session.csrf.encode()):
            return False
        origin = request.headers.get("origin")
        if origin is None:
            return True
        hosts = {request.headers.get("host", ""), request.headers.get("x-forwarded-host", "")}
        return urlsplit(origin).netloc in hosts - {""}

    # routes ----------------------------------------------------------------------------------

    def handle(self, method: str, route: list[str], request: Request) -> Response:
        if route == ["login"] and method == "POST":
            return self.login(request)
        if route == ["logout"] and method == "POST":
            return self.logout(request)
        if route == ["session"] and method == "GET":
            # 200 either way: the page asks this on every load, and a 401 would be noise
            session = self.session(request)
            if session is None:
                return Response(200, {"signed_in": False}, {"cache-control": "no-store"})
            return Response(
                200,
                {"signed_in": True, "csrf": session.csrf, "expires": int(session.expires)},
                {"cache-control": "no-store"},
            )
        raise HttpError(404, "not found")

    def login(self, request: Request) -> Response:
        client = request.client or "?"
        given = request.json().get("token")
        # The token is looked at first: the right one signs in however many wrong ones came
        # before it, from this address or any other. Only wrong ones are counted and held up.
        if not isinstance(given, str) or not hmac.compare_digest(
            given.strip().encode(), self.token.encode()
        ):
            wait = self.limiter.wait(client)
            if wait:
                return Response(
                    429,
                    {
                        "error": f"Too many wrong tokens. Try again in {wait} seconds.",
                        "retry": wait,
                    },
                    {"retry-after": str(wait)},
                )
            self.limiter.failed(client)
            return Response(
                401, {"error": "That token is not right. It is in serve.token in Gary's home."}
            )
        self.limiter.succeeded(client)
        value = secrets.token_urlsafe(32)
        session = WebSession(secrets.token_urlsafe(24), self.clock() + SESSION_SECONDS)
        self.sessions[_digest(value)] = session
        if len(self.sessions) > MAX_SESSIONS:
            oldest = sorted(self.sessions.items(), key=lambda item: item[1].expires)
            for digest, _ in oldest[: len(self.sessions) - MAX_SESSIONS]:
                del self.sessions[digest]
        self._save()
        return Response(
            200,
            {"csrf": session.csrf, "expires": int(session.expires)},
            {
                "set-cookie": self._set_cookie(request, value, SESSION_SECONDS),
                "cache-control": "no-store",
            },
        )

    def logout(self, request: Request) -> Response:
        value = self._cookie_value(request)
        if value is not None and self.sessions.pop(_digest(value), None) is not None:
            self._save()
        return Response(
            200,
            {"signed_out": True},
            {"set-cookie": self._set_cookie(request, "", 0), "cache-control": "no-store"},
        )


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return forwarded == "https" or request.headers.get("origin", "").startswith("https://")
