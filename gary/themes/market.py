"""Where themes come from: GitHub (the theme itself) and the website (the list).

The daemon never trusts the website's copy of a theme. A theme is installed from GitHub at a
pinned commit and checked again with schema.validate, and every theme in the website's list is
checked again before the apps see it. Requests are built only from parts that ids.py has matched
against a short list of characters, never follow a redirect, take 6 seconds at most, and read at
most the size a theme may have (plus one byte, to tell that it was too long). The marketplace's
address comes from the config only.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any
from urllib.parse import urlsplit

import httpx2

from gary import __version__
from gary.net import tls_options
from gary.strings import t
from gary.themes import schema
from gary.themes.ids import SHA, ThemeId, ThemeIdError, parse_id
from gary.themes.store import ThemeInvalid, check, parse_theme_text

GITHUB_API = "https://api.github.com"
GITHUB_RAW = "https://raw.githubusercontent.com"
TIMEOUT = 6.0
LIST_TTL = 300.0  # seconds a marketplace answer is kept
LIST_KEPT = 32  # answers kept, by query
LIST_LIMIT = 100  # themes asked for in one list
LIST_MAX_BYTES = 2 * 1024 * 1024
PACKAGE_SECONDS = 60.0  # all of a theme's files together
SORTS = ("new", "top")
USER_AGENT = f"gary-agent/{__version__} (themes)"


class MarketError(Exception):
    """A request that did not work. ``status`` is what the daemon answers with."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def github_api() -> str:
    return (os.environ.get("GARY_THEMES_GITHUB_API") or GITHUB_API).rstrip("/")


def github_raw() -> str:
    return (os.environ.get("GARY_THEMES_GITHUB_RAW") or GITHUB_RAW).rstrip("/")


async def _get(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
    limit: int,
    kind: str,
) -> bytes:
    """The body of a 200 answer, at most ``limit`` bytes. ``kind`` is github or market and
    picks the words of the errors."""
    wrong = {
        "github": ("themes.github_error", "themes.github_unreachable", "themes.github_redirect"),
        "market": ("themes.market_error", "themes.market_unreachable", "themes.market_error"),
    }[kind]
    sent = {"user-agent": USER_AGENT, **(headers or {})}
    try:
        async with (
            httpx2.AsyncClient(
                timeout=TIMEOUT, follow_redirects=False, **tls_options(url)
            ) as client,
            client.stream("GET", url, headers=sent, params=params) as response,
        ):
            status = response.status_code
            if status != 200:
                raise _answer_error(kind, status, wrong)
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    raise MarketError(
                        502 if kind == "market" else 422,
                        t("themes.market_big")
                        if kind == "market"
                        else t("themes.too_big", kb=schema.MAX_BYTES // 1024),
                    )
            return bytes(body)
    except MarketError:
        raise
    except (httpx2.HTTPError, OSError, ValueError) as exc:
        raise MarketError(502, t(wrong[1])) from exc


def _answer_error(kind: str, status: int, wrong: tuple[str, str, str]) -> MarketError:
    if 300 <= status < 400:
        return MarketError(502, t(wrong[2], status=status))
    if kind == "github" and status in (404, 422):
        return MarketError(404, t("themes.github_missing"))
    if kind == "github" and status in (403, 429):
        return MarketError(502, t("themes.github_limit"))
    return MarketError(502, t(wrong[0], status=status))


# GitHub -------------------------------------------------------------------------------------


async def head_commit(tid: ThemeId) -> str:
    """The sha of the repo's default branch head, as GitHub says it."""
    url = f"{github_api()}/repos/{tid.owner}/{tid.repo}/commits/HEAD"
    body = await _get(
        url,
        headers={"accept": "application/vnd.github.sha"},
        limit=256,
        kind="github",
    )
    sha = body.decode("ascii", "replace").strip().lower()
    if not SHA.fullmatch(sha):
        raise MarketError(502, t("themes.github_sha"))
    return sha


async def fetch_theme(tid: ThemeId, sha: str) -> Any:
    """`gary-theme.json` of the repo (and folder) at ``sha``, parsed but not yet checked."""
    folder = f"{tid.folder}/" if tid.folder else ""
    url = f"{github_raw()}/{tid.owner}/{tid.repo}/{sha}/{folder}{schema.FILE_NAME}"
    body = await _get(url, limit=schema.MAX_BYTES, kind="github")
    try:
        return parse_theme_text(body)
    except ValueError as exc:
        raise MarketError(422, str(exc)) from exc


async def fetch_package(tid: ThemeId, sha: str) -> tuple[Any, dict[str, bytes]]:
    """`gary-theme.json` and every file it lists (the stylesheet, the pictures), all at ``sha``.
    The JSON is checked before any other file is asked for, and each file is read only up to
    its cap. Returns (the JSON as published, {name: bytes}); ThemeInvalid when the JSON fails
    or a file is missing or too big. The files are not checked here, store.save_market does."""
    data = await fetch_theme(tid, sha)
    theme, errors = schema.validate(data)
    if theme is None:
        raise ThemeInvalid(errors)
    folder = f"{tid.folder}/" if tid.folder else ""
    files: dict[str, bytes] = {}
    total = 0
    try:
        async with asyncio.timeout(PACKAGE_SECONDS):
            for name in schema.package_files(theme):
                is_css = name == theme["css"]
                cap = schema.CSS_MAX_BYTES if is_css else schema.ASSET_MAX_BYTES
                url = f"{github_raw()}/{tid.owner}/{tid.repo}/{sha}/{folder}{name}"
                try:
                    files[name] = await _get(url, limit=cap, kind="github")
                except MarketError as exc:
                    if exc.status == 404:
                        raise ThemeInvalid(
                            [f"{name}: the theme lists it, but the repository has no such file"]
                        ) from exc
                    if exc.status == 422:
                        raise ThemeInvalid(
                            [
                                f"{name}: larger than {cap // 1024} KB"
                                if is_css
                                else f"{name}: larger than {cap // (1024 * 1024)} MB"
                            ]
                        ) from exc
                    raise
                if not is_css:
                    total += len(files[name])
                    if total > schema.ASSETS_MAX_TOTAL:
                        raise ThemeInvalid(
                            [f"assets: over {schema.ASSETS_MAX_TOTAL // (1024 * 1024)} MB in all"]
                        )
    except TimeoutError as exc:
        raise MarketError(502, t("themes.github_slow")) from exc
    return data, files


# the website --------------------------------------------------------------------------------


def _text(value: Any, most: int) -> str:
    return value[:most] if isinstance(value, str) else ""


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def clean_listing(item: Any) -> dict[str, Any] | None:
    """One theme of the website's list, rebuilt from what Gary checks itself, or None.

    The id has to be a marketplace id, the sha a commit id, and the theme has to pass
    schema.validate (what the website sends may be the file as published or the full theme with
    its defaults filled in: `scheme` is the one key only the second has). Name, author,
    description and version come from the validated theme, not from the website's fields.
    """
    if not isinstance(item, dict):
        return None
    try:
        tid = parse_id(item.get("id"))
    except ThemeIdError:
        return None
    sha = item.get("sha")
    theme = item.get("theme")
    if tid.kind != "market" or not isinstance(sha, str) or not SHA.fullmatch(sha):
        return None
    if not isinstance(theme, dict):
        return None
    try:
        full = check({k: v for k, v in theme.items() if k != "scheme"})
    except ThemeInvalid:
        return None
    url = item.get("url")
    if not (isinstance(url, str) and url.startswith("https://github.com/") and len(url) < 400):
        url = f"https://github.com/{tid.owner}/{tid.repo}"
    return {
        "id": tid.id,
        "repo": tid.full_repo,
        "path": tid.folder.lower(),
        "sha": sha,
        "url": url,
        "name": full["name"],
        "author": full["author"],
        "description": full["description"],
        "version": full["version"],
        "theme": full,
        "has_css": bool(full.get("css")),
        "installs": _count(item.get("installs")),
        "created_at": _text(item.get("created_at"), 40),
        "updated_at": _text(item.get("updated_at"), 40),
    }


def market_url(market: str) -> str:
    parts = urlsplit(market)
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


class Market:
    """The website's theme list, kept in memory for 5 minutes per query."""

    def __init__(self) -> None:
        # (market, q, sort) -> (when it was asked, {"themes": [...], "total": n})
        self._cache: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}

    def forget(self) -> None:
        self._cache.clear()

    async def themes(
        self, market: str, q: str, sort: str
    ) -> tuple[dict[str, Any], bool, MarketError | None]:
        """(the list, whether it is older than it should be, the error that made it so).
        Raises MarketError when the website does not answer and nothing is kept."""
        key = (market, q, sort)
        kept = self._cache.get(key)
        now = time.monotonic()
        if kept is not None and now - kept[0] < LIST_TTL:
            return kept[1], False, None
        try:
            body = await _get(
                f"{market_url(market)}/api/themes",
                headers={"accept": "application/json"},
                params={"q": q, "sort": sort, "limit": str(LIST_LIMIT), "offset": "0"},
                limit=LIST_MAX_BYTES,
                kind="market",
            )
            data = self._parse(body)
        except MarketError as exc:
            if kept is not None:
                return kept[1], True, exc
            raise
        self._cache.pop(key, None)
        self._cache[key] = (now, data)
        while len(self._cache) > LIST_KEPT:
            del self._cache[next(iter(self._cache))]
        return data, False, None

    @staticmethod
    def _parse(body: bytes) -> dict[str, Any]:
        try:
            data = json.loads(body)
        except (ValueError, RecursionError) as exc:
            raise MarketError(502, t("themes.market_bad")) from exc
        if not isinstance(data, dict) or not isinstance(data.get("themes"), list):
            raise MarketError(502, t("themes.market_bad"))
        themes = [c for c in map(clean_listing, data["themes"][:LIST_LIMIT]) if c is not None]
        total = _count(data.get("total"))
        return {"themes": themes, "total": max(total, len(themes))}


async def tell_installed(market: str, theme_id: str) -> None:
    """Tell the website a theme was installed (a count for its list). Best effort."""
    url = f"{market_url(market)}/api/themes/installed"
    try:
        async with httpx2.AsyncClient(
            timeout=4.0, follow_redirects=False, **tls_options(url)
        ) as client:
            await client.post(url, json={"id": theme_id}, headers={"user-agent": USER_AGENT})
    except (httpx2.HTTPError, OSError, ValueError):
        pass
