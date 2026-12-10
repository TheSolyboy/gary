"""A fake GitHub and a fake theme website, for the tests of the themes API and for trying it by
hand against a real ``gary serve``:

    GARY_HOME=/tmp/x GARY_THEMES_GITHUB_API=http://127.0.0.1:7528/api \\
    GARY_THEMES_GITHUB_RAW=http://127.0.0.1:7528/raw gary serve   # [themes] market = the site
    python -m tests.fake_themes --github 7528 --site 7529 [--examples <folder>]

With ``--examples`` the fakes carry those themes (the app's end-to-end tests use the website's
``examples/``), and ``POST /_fake`` on the site changes what they answer (see ``control``).
Each fake is a small HTTP server in its own thread. ``requests`` records what came in.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from gary.server.http import HttpServer, Request, Response
from gary.themes.schema import FILE_NAME as FILE

Handler = Callable[[Request], Response | Awaitable[Response]]


class Fake:
    """An HTTP server on ``port`` that answers with ``handler`` and remembers the requests."""

    def __init__(self, port: int, handler: Handler | None = None) -> None:
        self.port = port
        self.handler: Handler = handler or self.answer
        self.requests: list[Request] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop: asyncio.Event | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def answer(self, request: Request) -> Response:
        return Response(404, {"error": "nothing here"})

    async def _handle(self, request: Request) -> Response:
        self.requests.append(request)
        result = self.handler(request)
        return await result if isinstance(result, Awaitable) else result

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        server = HttpServer(self._handle)
        await server.start("127.0.0.1", self.port)
        self._ready.set()
        await self._stop.wait()
        await server.aclose()

    def start(self) -> Fake:
        self._thread.start()
        assert self._ready.wait(10), f"the fake on {self.port} did not start"
        return self

    def stop(self) -> None:
        if self._thread.is_alive() and self._loop is not None and self._stop is not None:
            self._loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(10)

    def seen(self, prefix: str) -> list[Request]:
        return [r for r in self.requests if r.path.startswith(prefix)]


class FakeGitHub(Fake):
    """``/api/repos/{owner}/{repo}/commits/HEAD`` and ``/raw/{owner}/{repo}/{sha}/{path}``.

    ``heads`` maps ``owner/repo`` to its head sha, ``files`` maps ``(owner/repo, sha, path)`` to
    the bytes of the file. ``redirect`` answers every request with a 302 to ``redirect``;
    ``status`` forces a status; ``head_body`` replaces the commit answer.
    """

    def __init__(self, port: int) -> None:
        super().__init__(port)
        self.heads: dict[str, str] = {}
        self.files: dict[tuple[str, str, str], bytes] = {}
        self.redirect: str | None = None
        self.status: int | None = None
        self.head_body: bytes | None = None

    def put(self, repo: str, sha: str, path: str, theme: Any, *, head: bool = True) -> None:
        raw = theme if isinstance(theme, bytes) else json.dumps(theme).encode()
        self.files[(repo.lower(), sha, path)] = raw
        if head:
            self.heads[repo.lower()] = sha

    def answer(self, request: Request) -> Response:
        if self.redirect:
            return Response(302, headers={"location": self.redirect})
        if self.status:
            return Response(self.status, {"message": "forced"})
        parts = request.path.strip("/").split("/")
        if parts[0] == "api" and parts[1] == "repos" and parts[4:] == ["commits", "HEAD"]:
            head = self.heads.get(f"{parts[2]}/{parts[3]}".lower())
            if head is None:
                return Response(404, {"message": "Not Found"})
            body = self.head_body if self.head_body is not None else head.encode()
            return Response(200, body=body, headers={"content-type": "text/plain"})
        if parts[0] == "raw" and len(parts) >= 5:
            repo, sha, path = f"{parts[1]}/{parts[2]}".lower(), parts[3], "/".join(parts[4:])
            found = self.files.get((repo, sha, path))
            if found is None:
                return Response(404, body=b"404: Not Found")
            return Response(200, body=found, headers={"content-type": "text/plain"})
        return Response(404, {"message": "Not Found"})


class FakeSite(Fake):
    """The website: ``GET /api/themes`` answers ``listing`` (a list of theme entries) and
    ``POST /api/themes/installed`` records the ids in ``installed``."""

    def __init__(self, port: int) -> None:
        super().__init__(port)
        self.listing: list[Any] = []
        self.total: int | None = None
        self.status: int | None = None
        self.body: bytes | None = None
        self.redirect: str | None = None
        self.installed: list[str] = []

    def answer(self, request: Request) -> Response:
        if request.path == "/api/themes/installed" and request.method == "POST":
            self.installed.append(request.json().get("id"))
            return Response(200, {"ok": True})
        if request.path != "/api/themes" or request.method != "GET":
            return Response(404, {"error": "nothing here"})
        if self.redirect:
            return Response(302, headers={"location": self.redirect})
        if self.status:
            return Response(self.status, {"error": "forced"})
        if self.body is not None:
            return Response(200, body=self.body, headers={"content-type": "application/json"})
        total = self.total if self.total is not None else len(self.listing)
        return Response(200, {"themes": self.listing, "total": total})


def _sha(raw: bytes) -> str:
    return hashlib.sha1(raw).hexdigest()


def stock(hub: FakeGitHub, web: FakeSite, examples: Path) -> None:
    """Every ``<examples>/<name>/gary-theme.json`` as the repo ``gary-themes/<name>`` on the fake
    GitHub, with the stylesheet and pictures next to it, and listed on the fake site the way the
    website lists it (newest first)."""
    for n, folder in enumerate(sorted(p for p in examples.iterdir() if (p / FILE).is_file())):
        raw = (folder / FILE).read_bytes()
        theme = json.loads(raw)
        parts = sorted(p for p in folder.iterdir() if p.is_file())
        sha = _sha(b"".join(p.name.encode() + p.read_bytes() for p in parts))
        repo = f"gary-themes/{folder.name}"
        for part in parts:
            hub.put(repo, sha, part.name, part.read_bytes(), head=part.name == FILE)
        web.listing.insert(0, _entry(repo, sha, theme, installs=(n * 37) % 120, day=n + 1))


def _entry(repo: str, sha: str, theme: dict, installs: int, day: int) -> dict:
    when = f"2026-11-{day:02d}T12:00:00Z"
    return {
        "id": repo,
        "repo": repo,
        "path": "",
        "sha": sha,
        "url": f"https://github.com/{repo}",
        "name": theme.get("name"),
        "author": theme.get("author"),
        "description": theme.get("description", ""),
        "version": theme.get("version", "1.0"),
        "theme": theme,
        "installs": installs,
        "created_at": when,
        "updated_at": when,
    }


def control(hub: FakeGitHub, web: FakeSite, request: Request) -> Response:
    """``POST /_fake`` on the site, for the app's end-to-end tests:

    ``{"status": 503}`` the site fails (null: it answers again); ``{"bump": "owner/repo"}`` a new
    commit of that theme with the next version; ``{"broken": "owner/repo"}`` a theme the site
    lists but whose file on GitHub does not pass the checks; ``{"add": {"owner/repo": theme}}``
    lists those themes as they are (a website that did not check them); ``{"remove": [repo]}``
    takes such entries off the list again.
    """
    ask = request.json()
    if "status" in ask:
        web.status = ask["status"]
    if ask.get("bump"):
        entry = next(e for e in web.listing if e["id"] == ask["bump"])
        version = f"{float(entry['theme'].get('version', '1.0')) + 1:.1f}"
        theme = {**entry["theme"], "version": version}
        raw = json.dumps(theme).encode()
        old = entry["sha"]
        entry.update(sha=_sha(raw), theme=theme, version=theme["version"])
        hub.put(entry["repo"], entry["sha"], FILE, raw)
        for (repo, sha, path), body in list(hub.files.items()):  # the stylesheet and pictures stay
            if (repo, sha) == (entry["repo"].lower(), old) and path != FILE:
                hub.files[(repo, entry["sha"], path)] = body
    for repo, theme in (ask.get("add") or {}).items():
        raw = json.dumps(theme).encode()
        hub.put(repo, _sha(raw), FILE, raw)
        web.listing.insert(0, _entry(repo, _sha(raw), theme, installs=1, day=27))
    if ask.get("remove"):
        web.listing[:] = [e for e in web.listing if e["id"] not in ask["remove"]]
    if ask.get("broken"):
        repo = ask["broken"]
        colors = {"bg": "#101010", "accent": "#f2902b", "text": "#eeeeee"}
        listed = {"gary_theme": 1, "name": "Low Ink", "author": "someone", "colors": colors}
        file = {**listed, "colors": {**listed["colors"], "text": "#151515"}}
        raw = json.dumps(file).encode()
        hub.put(repo, _sha(raw), FILE, raw)
        web.listing.insert(0, _entry(repo, _sha(raw), listed, installs=0, day=28))
    return Response(200, {"ok": True})


def searched(web: FakeSite, request: Request) -> Response:
    """The list as the website answers a search: words in the name, author or description,
    newest first or the most installed first."""
    if request.path != "/api/themes" or request.method != "GET" or web.status or web.body:
        return web.answer(request)
    q = request.query.get("q", "").lower()
    found = [
        e
        for e in web.listing
        if not q or q in f"{e['name']} {e['author']} {e['description']}".lower()
    ]
    if request.query.get("sort") == "top":
        found = sorted(found, key=lambda e: -e["installs"])
    return Response(200, {"themes": found, "total": len(found)})


def main(github: int, site: int, examples: Path | None = None) -> None:
    hub, web = FakeGitHub(github), FakeSite(site)
    web.handler = lambda r: control(hub, web, r) if r.path == "/_fake" else searched(web, r)
    hub.start()
    web.start()
    if examples:
        stock(hub, web, examples)
    print(f"fake GitHub on {hub.url}/api and {hub.url}/raw, fake site on {web.url}", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--github", type=int, default=7528)
    parser.add_argument("--site", type=int, default=7529)
    parser.add_argument("--examples", type=Path, help="a folder of <name>/gary-theme.json to list")
    args = parser.parse_args()
    main(args.github, args.site, args.examples)
