"""The wall a theme's stylesheet stands behind.

A stylesheet may ask for any url, and what it asks for can say what is on the screen. The
Content-Security-Policy is what stops it: with these four directives a stylesheet can load
nothing but the app's own data. check_css refuses loaders too, but only as a second line. If
one of these tests fails, a theme can send out what is on screen: do not loosen the policy,
find another way.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx2

from gary.server.web import CSP
from tests.test_serve_web import daemon, provider, site, url  # noqa: F401  (fixtures)

TAURI = Path(__file__).resolve().parents[1] / "apps/desktop/src-tauri/tauri.conf.json"

# every directive that decides what a stylesheet may fetch, and the only sources it may have
WALL = {
    "default-src": ["'self'"],  # what every directive left out falls back to
    "img-src": ["'self'", "data:", "blob:"],  # url() in a background, a mask, a cursor
    "font-src": ["'self'", "data:"],  # @font-face
    "style-src": ["'self'", "'unsafe-inline'"],  # @import
}
# a source that lets a page reach another site
OPEN = ("*", "http:", "https:", "ws:", "wss:", "ftp:")


def directives(policy: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for part in policy.split(";"):
        words = part.split()
        if words:
            assert words[0] not in found, f"{words[0]} is given twice"
            found[words[0]] = words[1:]
    return found


def holds(policy: str) -> None:
    found = directives(policy)
    for name, sources in WALL.items():
        assert found.get(name) == sources, f"{name} is {found.get(name)}, not {sources}"
    for name in ("media-src", "manifest-src", "worker-src", "object-src", "prefetch-src"):
        assert not set(found.get(name, [])) & set(OPEN), f"{name} reaches other sites"


def test_the_web_ui_policy_is_the_wall():
    holds(CSP)


def test_the_web_ui_sends_that_policy_with_its_page(url):  # noqa: F811
    page = httpx2.get(f"{url}/")
    assert page.status_code == 200
    holds(page.headers["content-security-policy"])
    assert directives(page.headers["content-security-policy"])["connect-src"] == ["'self'"]


def test_the_desktop_app_policy_is_the_wall():
    config = json.loads(TAURI.read_text(encoding="utf-8"))
    policy = config["app"]["security"]["csp"]
    holds(policy)
    # nothing else in the config makes a second, looser policy
    assert "devCsp" not in config["app"]["security"]
    assert "dangerousDisableAssetCspModification" not in config["app"]["security"]


def test_the_two_builds_share_the_wall():
    config = json.loads(TAURI.read_text(encoding="utf-8"))
    app, web = (directives(p) for p in (config["app"]["security"]["csp"], CSP))
    for name in WALL:
        assert app[name] == web[name], name


def test_the_guard_notices_a_loosened_policy():
    for loose in (
        "default-src 'self'; img-src 'self' data: blob: https:; font-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'",
        "default-src *; img-src 'self' data: blob:; font-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:; font-src 'self' data:; style-src 'self' 'unsafe-inline'",
        "default-src 'self'; img-src 'self' data: blob:; font-src 'self' data:; "
        "style-src 'self' 'unsafe-inline' https://x.y",
    ):
        try:
            holds(loose)
        except AssertionError:
            continue
        raise AssertionError(f"not noticed: {loose}")
