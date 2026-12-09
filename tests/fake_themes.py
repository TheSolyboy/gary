"""A fake GitHub and a fake theme website, for the tests of the themes API and for trying it by
hand against a real ``gary serve``:

    GARY_HOME=/tmp/x GARY_THEMES_GITHUB_API=http://127.0.0.1:7528/api \\
    GARY_THEMES_GITHUB_RAW=http://127.0.0.1:7528/raw gary serve   # [themes] market = the site
    python -m tests.fake_themes --github 7528 --site 7529

Each fake is a small HTTP server in its own thread. ``requests`` records what came in.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import threading
from collections.abc import Awaitable, Callable
from typing import Any

from gary.server.http import HttpServer, Request, Response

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


def main(github: int, site: int) -> None:
    hub, web = FakeGitHub(github).start(), FakeSite(site).start()
    print(f"fake GitHub on {hub.url}/api and {hub.url}/raw, fake site on {web.url}", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--github", type=int, default=7528)
    parser.add_argument("--site", type=int, default=7529)
    args = parser.parse_args()
    main(args.github, args.site)
