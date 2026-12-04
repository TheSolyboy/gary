"""The web UI served by ``gary serve``: static files, the cookie login, CSRF, the rate limit and
``[serve] web = false``. Real daemon, real sockets."""

from __future__ import annotations

import contextlib
import gzip
import json
import socket
import stat
import sys
from collections.abc import Iterator

import httpx2
import pytest

from gary.config import ConfigError, load_config
from gary.server import web
from gary.server.info import TOKEN_FILE
from tests import test_serve as base
from tests.conftest import text_turn, tool_turn

provider = base.provider

INDEX = b'<!doctype html><html><head><script type="module" src="/assets/app-1a2b.js"></script>'
APP_JS = b"console.log('gary');\n" * 200  # big enough to be compressed


@pytest.fixture
def site(tmp_path, monkeypatch):
    root = tmp_path / "static"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_bytes(INDEX)
    (root / "assets" / "app-1a2b.js").write_bytes(APP_JS)
    (root / "assets" / "font-9f.woff2").write_bytes(b"wOF2" + b"\0" * 64)
    (root / "favicon.svg").write_bytes(b"<svg/>")
    (root / ".hidden").write_bytes(b"hidden")
    (tmp_path / "secret.txt").write_bytes(b"top secret")
    if sys.platform != "win32":
        (root / "assets" / "out.txt").symlink_to(tmp_path / "secret.txt")
    monkeypatch.setattr(web, "WEB_ROOT", root)
    return root


@pytest.fixture
def daemon(provider, site):
    running = base.Daemon().start()
    yield running
    running.close()


@pytest.fixture
def url(daemon):
    return f"http://127.0.0.1:{daemon.port}"


@pytest.fixture
def token(daemon, home):
    return (home / TOKEN_FILE).read_text(encoding="ascii").strip()


def raw_get(port: int, target: str) -> tuple[int, bytes]:
    """A GET with the target exactly as given: clients would tidy up the dots first."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as conn:
        conn.sendall(f"GET {target} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
        data = b""
        while chunk := conn.recv(65536):
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    return int(head.split()[1]), body


def login(url: str, token: str, **headers: str) -> httpx2.Response:
    return httpx2.post(f"{url}/v1/web/login", json={"token": token}, headers=headers)


@contextlib.contextmanager
def signed_in(url: str, token: str) -> Iterator[tuple[httpx2.Client, str]]:
    with httpx2.Client(base_url=url, timeout=20) as client:
        answer = client.post("/v1/web/login", json={"token": token})
        assert answer.status_code == 200
        yield client, answer.json()["csrf"]


# static files ----------------------------------------------------------------------------------


def test_the_page_and_its_assets_have_the_right_types_and_caching(url):
    page = httpx2.get(f"{url}/")
    assert page.status_code == 200 and page.content == INDEX
    assert page.headers["content-type"] == "text/html; charset=utf-8"
    assert page.headers["cache-control"] == "no-cache"
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-content-type-options"] == "nosniff"

    script = httpx2.get(f"{url}/assets/app-1a2b.js", headers={"Accept-Encoding": "identity"})
    assert script.status_code == 200 and script.content == APP_JS
    assert script.headers["content-type"] == "text/javascript; charset=utf-8"
    assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert "content-encoding" not in script.headers

    font = httpx2.get(f"{url}/assets/font-9f.woff2")
    assert font.headers["content-type"] == "font/woff2"
    assert httpx2.get(f"{url}/favicon.svg").headers["content-type"] == "image/svg+xml"


def test_text_assets_are_gzipped_when_the_browser_takes_it(url, daemon):
    with socket.create_connection(("127.0.0.1", daemon.port), timeout=10) as conn:
        conn.sendall(
            b"GET /assets/app-1a2b.js HTTP/1.1\r\nHost: x\r\nAccept-Encoding: gzip, br\r\n"
            b"Connection: close\r\n\r\n"
        )
        data = b""
        while chunk := conn.recv(65536):
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    assert b"content-encoding: gzip" in head.lower()
    assert b"vary: accept-encoding" in head.lower()
    assert len(body) < len(APP_JS) / 4
    assert gzip.decompress(body) == APP_JS


def test_etag_and_head(url):
    first = httpx2.get(f"{url}/")
    again = httpx2.get(f"{url}/", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and again.content == b""
    head = httpx2.head(f"{url}/assets/app-1a2b.js", headers={"Accept-Encoding": "identity"})
    assert head.status_code == 200 and head.content == b""
    assert head.headers["content-length"] == str(len(APP_JS))


def test_client_routes_get_the_page_and_missing_files_stay_missing(url):
    for route in ("/memory", "/sessions/abc123", "/jobs/"):
        answer = httpx2.get(url + route)
        assert answer.status_code == 200 and answer.content == INDEX, route
        assert answer.headers["cache-control"] == "no-cache"
    assert httpx2.get(f"{url}/assets/gone-1234.js").status_code == 404
    assert httpx2.get(f"{url}/missing.png").status_code == 404
    assert httpx2.post(f"{url}/").status_code == 404


def test_no_way_out_of_the_folder(daemon):
    for target in (
        "/../secret.txt",
        "/assets/../../secret.txt",
        "/%2e%2e/secret.txt",
        "/assets/..%2f..%2fsecret.txt",
        "/assets/%2e%2e%5c..%5csecret.txt",
        "/.hidden",
        "/assets/out.txt",
        "/C:/secret.txt",
    ):
        status, body = raw_get(daemon.port, target)
        assert b"top secret" not in body and b"hidden" not in body, target
        assert status in (400, 404), (target, status)


def test_the_packaged_web_ui_is_built_and_has_the_chat_but_no_updater():
    index = web.WEB_ROOT / "index.html"
    assert index.is_file(), "run npm run build:web in apps/desktop"
    html = index.read_text(encoding="utf-8")
    assert "/assets/" in html
    scripts = list((web.WEB_ROOT / "assets").glob("*.js"))
    assert scripts
    code = "\n".join(path.read_text(encoding="utf-8") for path in scripts)
    # the web UI is the desktop app in a browser, chat included
    for chat in ("New chat", "Shift+Enter for a new line", "Drop to attach", "Approve this"):
        assert chat in code, chat
    # but it is updated with gary serve, and never holds the token
    for app_only in ("Check for updates", "Update now", "Show pairing code"):
        assert app_only not in code, app_only


# login ------------------------------------------------------------------------------------------


def test_a_wrong_token_is_refused_and_the_right_one_gives_a_cookie(url, token):
    wrong = login(url, "nope")
    assert wrong.status_code == 401
    assert "serve.token" in wrong.json()["error"]
    assert "set-cookie" not in wrong.headers

    right = login(url, token)
    assert right.status_code == 200
    cookie = right.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/" in cookie
    assert "Secure" not in cookie
    assert token not in cookie and token not in right.text
    assert right.json()["csrf"] and right.json()["expires"] > 0

    behind_https = login(url, token, **{"X-Forwarded-Proto": "https"})
    assert "Secure" in behind_https.headers["set-cookie"]


def test_the_cookie_unlocks_the_api_and_logout_ends_it(url, token):
    with signed_in(url, token) as (client, csrf):
        assert client.get("/v1/status").status_code == 200
        assert client.get("/v1/web/session").json() == {
            "signed_in": True,
            "csrf": csrf,
            "expires": client.get("/v1/web/session").json()["expires"],
        }
        out = client.post("/v1/web/logout")
        assert out.status_code == 200 and "Max-Age=0" in out.headers["set-cookie"]
        assert client.get("/v1/status").status_code == 401
        assert client.get("/v1/web/session").json() == {"signed_in": False}


def test_a_stolen_cookie_value_dies_with_logout(url, token):
    with signed_in(url, token) as (client, _):
        stolen = dict(client.cookies)
        client.post("/v1/web/logout")
    replay = httpx2.get(f"{url}/v1/status", cookies=stolen)
    assert replay.status_code == 401


def test_cookie_requests_that_change_things_need_the_csrf_value_and_our_origin(url, token):
    host = url.removeprefix("http://")
    with signed_in(url, token) as (client, csrf):
        assert client.post("/v1/sessions", json={}).status_code == 403
        assert (
            client.post("/v1/sessions", json={}, headers={"X-Gary-CSRF": "wrong"}).status_code
            == 403
        )
        evil = {"X-Gary-CSRF": csrf, "Origin": "https://evil.example"}
        assert client.post("/v1/sessions", json={}, headers=evil).status_code == 403
        ours = {"X-Gary-CSRF": csrf, "Origin": f"http://{host}"}
        assert client.post("/v1/sessions", json={}, headers=ours).status_code == 201
        assert (
            client.post("/v1/sessions", json={}, headers={"X-Gary-CSRF": csrf}).status_code == 201
        )
        # reading needs no CSRF value
        assert client.get("/v1/jobs").status_code == 200


# chat on the cookie --------------------------------------------------------------------------


def test_a_whole_chat_works_on_the_cookie(url, token, provider, tmp_path):
    """What the chat screen does, signed in with the cookie: a session with an effort, the model
    and effort routes, an upload, a turn streamed with an approval denied and a question
    answered, the turn followed again, and Stop."""
    keep = tmp_path / "keep"
    keep.mkdir()
    provider.turns = [
        tool_turn(("t1", "terminal", {"command": "rm -rf keep"})),
        tool_turn(("q1", "clarify", {"question": "Which colour?", "choices": ["red", "blue"]})),
        text_turn("Left it, and blue it is."),
    ]
    with signed_in(url, token) as (client, csrf):
        writes = {"X-Gary-CSRF": csrf, "Origin": url}
        made = client.post("/v1/sessions", json={"effort": "low"}, headers=writes)
        assert made.status_code == 201
        session = made.json()["id"]
        effort = client.post(
            f"/v1/sessions/{session}/effort", json={"effort": "high"}, headers=writes
        )
        assert effort.status_code == 200 and effort.json()["effort"] == "high"
        model = client.post(
            f"/v1/sessions/{session}/model", json={"model": "fake/fake-1"}, headers=writes
        )
        assert model.status_code == 200
        note = client.post(
            "/v1/uploads",
            content=b"a note from the browser",
            headers={**writes, "Content-Type": "text/plain", "X-Gary-Filename": "note.txt"},
        )
        assert note.status_code == 201, note.text

        seen: list[str] = []
        body = {"text": "tidy up", "cwd": str(tmp_path), "attachments": [note.json()["id"]]}
        with client.stream("POST", f"/v1/sessions/{session}/turns", json=body, headers=writes) as r:
            assert r.status_code == 200
            assert r.headers["content-type"] == "text/event-stream"
            # nothing on the way (a Cloudflare tunnel) may buffer or compress the stream
            assert {"no-cache", "no-store", "no-transform"} <= {
                part.strip() for part in r.headers["cache-control"].split(",")
            }
            assert r.headers["x-accel-buffering"] == "no"
            assert "content-encoding" not in r.headers
            for event in base.events(r):
                seen.append(event["type"])
                if event["type"] == "approval_needed":
                    answer = client.post(
                        f"/v1/sessions/{session}/approvals/{event['id']}",
                        json={"approved": False},
                        headers=writes,
                    )
                    assert answer.status_code == 200
                if event["type"] == "clarify_needed":
                    answer = client.post(
                        f"/v1/sessions/{session}/questions/{event['id']}",
                        json={"answer": "blue"},
                        headers=writes,
                    )
                    assert answer.status_code == 200
        assert keep.is_dir()  # the denied command did not run
        assert "approval_needed" in seen and "clarify_needed" in seen
        assert seen[-2:] == ["turn_done", "stream_end"]
        assert provider.requests[2]["messages"][-1]["content"][0]["content"] == (
            "The user answered: blue"
        )
        sent = provider.requests[0]["messages"][-1]["content"]
        assert any("a note from the browser" in str(block) for block in sent)

        # a reload attaches to the finished turn again, and watches the session, with GET only
        with client.stream("GET", f"/v1/sessions/{session}/events") as again:
            assert again.status_code == 200
            assert [e["type"] for e in base.events(again)][-1] == "stream_end"
        detail = client.get(f"/v1/sessions/{session}", params={"messages": 1}).json()
        assert detail["message_count"] >= 2 and detail["effort"] == "high"

        # Stop: the interrupt route answers on the cookie too
        stop = client.post(f"/v1/sessions/{session}/interrupt", headers=writes)
        assert stop.status_code == 200 and stop.json() == {"interrupted": False}


CHAT_WRITES = [
    ("/v1/sessions", {}),
    ("/v1/sessions/{id}/turns", {"text": "hello"}),
    ("/v1/sessions/{id}/interrupt", {}),
    ("/v1/sessions/{id}/approvals/t1", {"approved": True}),
    ("/v1/sessions/{id}/questions/q1", {"answer": "blue"}),
    ("/v1/sessions/{id}/model", {"model": "fake/fake-1"}),
    ("/v1/sessions/{id}/effort", {"effort": "high"}),
    ("/v1/sessions/{id}/compact", {}),
    ("/v1/uploads", {}),
]


def test_chat_writes_without_the_csrf_value_or_from_another_page_are_refused(url, token, provider):
    provider.turns = [text_turn("never sent")]
    bearer = {"Authorization": f"Bearer {token}"}
    session = httpx2.post(f"{url}/v1/sessions", json={}, headers=bearer).json()["id"]
    with signed_in(url, token) as (client, csrf):
        for path, body in CHAT_WRITES:
            target = path.format(id=session)
            for headers in (
                {},
                {"X-Gary-CSRF": "wrong", "Origin": url},
                {"X-Gary-CSRF": csrf, "Origin": "https://evil.example"},
                {"X-Gary-CSRF": csrf, "Origin": "null"},
            ):
                answer = client.post(target, json=body, headers=headers)
                assert answer.status_code == 403, (target, headers, answer.status_code)
    # nothing got through: no turn ran, the session is as it was
    assert provider.requests == []
    detail = httpx2.get(f"{url}/v1/sessions/{session}", headers=bearer).json()
    assert detail["message_count"] == 0 and detail["effort"] is None


def test_a_signed_out_or_expired_cookie_cannot_start_a_turn(daemon, url, token, provider, home):
    provider.turns = [text_turn("never sent"), text_turn("never sent")]
    bearer = {"Authorization": f"Bearer {token}"}
    session = httpx2.post(f"{url}/v1/sessions", json={}, headers=bearer).json()["id"]
    turn = f"/v1/sessions/{session}/turns"

    with signed_in(url, token) as (client, csrf):
        kept = dict(client.cookies)
        assert client.post("/v1/web/logout").status_code == 200
    replay = httpx2.post(
        f"{url}{turn}", json={"text": "hi"}, cookies=kept, headers={"X-Gary-CSRF": csrf}
    )
    assert replay.status_code == 401

    # a cookie past its end: the server forgets it (sessions are read from disk at start, so
    # end this one there and start the daemon again)
    with signed_in(url, token) as (client, csrf):
        kept = dict(client.cookies)
    daemon.close()
    saved = json.loads((home / web.SESSIONS_FILE).read_text(encoding="utf-8"))
    for entry in saved["sessions"].values():
        entry["expires"] = 1.0
    (home / web.SESSIONS_FILE).write_text(json.dumps(saved), encoding="utf-8")
    again = base.Daemon().start()
    try:
        later = f"http://127.0.0.1:{again.port}"
        expired = httpx2.post(
            f"{later}{turn}", json={"text": "hi"}, cookies=kept, headers={"X-Gary-CSRF": csrf}
        )
        assert expired.status_code == 401
        assert httpx2.get(f"{later}/v1/web/session", cookies=kept).json() == {"signed_in": False}
    finally:
        again.close()
    assert provider.requests == []


def test_bearer_tokens_work_as_before_and_a_wrong_one_is_not_saved_by_a_cookie(url, token):
    bearer = {"Authorization": f"Bearer {token}"}
    assert httpx2.post(f"{url}/v1/sessions", json={}, headers=bearer).status_code == 201
    with signed_in(url, token) as (client, _):
        wrong = client.get("/v1/status", headers={"Authorization": "Bearer wrong"})
        assert wrong.status_code == 401


def test_wrong_tokens_are_rate_limited(url, token):
    for _ in range(web.LOGIN_TRIES_PER_CLIENT):
        assert login(url, "wrong").status_code == 401
    limited = login(url, "wrong again")
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) > 0
    assert "Try again in" in limited.json()["error"]


def test_the_right_token_signs_in_whatever_others_got_wrong(url, token, tmp_path):
    """Audit lead v32: wrong tokens, from this address or from many, never close the door on
    the owner."""
    from gary.server.http import Request

    auth = web.WebAuth(tmp_path, "token-one")
    for index in range(200):
        auth.limiter.failed(f"c{index}")
    body = json.dumps({"token": "token-one"}).encode()
    assert auth.login(Request("POST", "/v1/web/login", {}, {}, body, "9.9.9.9")).status == 200
    for _ in range(web.LOGIN_TRIES_PER_CLIENT + 1):
        auth.limiter.failed("9.9.9.9")
    assert auth.login(Request("POST", "/v1/web/login", {}, {}, body, "9.9.9.9")).status == 200

    # what a page on another site can send from the owner's own address: no JSON, no token
    for _ in range(web.LOGIN_TRIES_PER_CLIENT):
        empty = httpx2.post(f"{url}/v1/web/login", headers={"Content-Type": "text/plain"})
        assert empty.status_code == 401
    assert login(url, "wrong").status_code == 429
    assert login(url, token).status_code == 200
    assert login(url, "wrong").status_code == 401  # a sign-in clears this client's count


def test_the_limiter_window_slides():
    now = [1000.0]
    limiter = web.LoginLimiter(clock=lambda: now[0])
    for _ in range(web.LOGIN_TRIES_PER_CLIENT):
        assert limiter.wait("a") == 0
        limiter.failed("a")
    assert limiter.wait("a") == 60
    assert limiter.wait("b") == 0  # another client is not held up by a
    now[0] += 59.5
    assert limiter.wait("a") == 1
    now[0] += 1
    assert limiter.wait("a") == 0
    for index in range(web.LOGIN_CLIENTS_KEPT * 2):
        limiter.failed(f"c{index}")
    assert limiter.wait("fresh") == 0  # many clients at once hold nobody else up
    assert len(limiter.clients) <= web.LOGIN_CLIENTS_KEPT  # and are not kept for ever


def test_sessions_survive_a_restart_and_end_with_the_token(tmp_path):
    first = web.WebAuth(tmp_path, "token-one")
    from gary.server.http import Request

    def request(cookie: str = "", body: bytes = b"") -> Request:
        headers = {"cookie": cookie} if cookie else {}
        return Request("POST", "/v1/web/login", {}, headers, body, "1.2.3.4")

    answer = first.login(request(body=json.dumps({"token": "token-one"}).encode()))
    cookie = answer.headers["set-cookie"].split(";")[0]
    assert first.session(request(cookie)) is not None
    if sys.platform != "win32":
        assert stat.S_IMODE((tmp_path / web.SESSIONS_FILE).stat().st_mode) == 0o600
    assert cookie.split("=", 1)[1] not in (tmp_path / web.SESSIONS_FILE).read_text()

    again = web.WebAuth(tmp_path, "token-one")
    assert again.session(request(cookie)) is not None
    rotated = web.WebAuth(tmp_path, "token-two")
    assert rotated.session(request(cookie)) is None

    later = web.WebAuth(tmp_path, "token-one", clock=lambda: 4e9)
    assert later.session(request(cookie)) is None


# switched off ----------------------------------------------------------------------------------


def test_web_false_serves_nothing_and_ignores_cookies(home, provider, site):
    (home / "config.toml").write_text(base.CONFIG + "[serve]\nweb = false\n", encoding="utf-8")
    running = base.Daemon().start()
    try:
        url = f"http://127.0.0.1:{running.port}"
        token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
        assert httpx2.get(f"{url}/").status_code == 404
        assert httpx2.get(f"{url}/memory").status_code == 404
        assert login(url, token).status_code == 404
        auth = web.WebAuth(home, token)
        forged = {"Cookie": f"{auth.cookie_name}=anything"}
        assert httpx2.get(f"{url}/v1/status", headers=forged).status_code == 401
        bearer = {"Authorization": f"Bearer {token}"}
        status = httpx2.get(f"{url}/v1/status", headers=bearer).json()
        assert status["web"] is False
    finally:
        running.close()


def test_web_must_be_a_boolean(home):
    home.mkdir(parents=True)
    (home / "config.toml").write_text('[serve]\nweb = "yes"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="web"):
        load_config()
    (home / "config.toml").write_text("[serve]\nweb = false\n", encoding="utf-8")
    assert load_config().serve_web is False
