"""Inside Gary's computer: keeps Chromium running, and answers Gary's daemon.

    computerd.py serve   the container's main process (started by entrypoint.sh as `gary`)
    computerd.py rpc     one JSON request per line on stdin, one answer per line on stdout;
                         Gary runs it with `docker exec -i -u 1000`

Chromium runs headless and listens for the DevTools protocol on the container's own loopback
only. Standard library plus python3-websocket. Never prints a value it was asked to fill.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter

import websocket  # python3-websocket

CDP = "http://127.0.0.1:9222"
STOPPING = "/tmp/gary-stopping"  # the box is being stopped: the browser isn't started again
WIDTH = int(os.environ.get("GARY_COMPUTER_WIDTH", "1280"))
HEIGHT = int(os.environ.get("GARY_COMPUTER_HEIGHT", "800"))


def user_agent() -> str:
    """Chrome's own user agent, without the "HeadlessChrome" that sites like x.com answer 403."""
    try:
        out = subprocess.run(["chromium", "--version"], capture_output=True, text=True, timeout=20)
        major = out.stdout.split()[1].split(".")[0]
    except (OSError, IndexError, subprocess.SubprocessError):
        major = "140"
    return (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major}.0.0.0 Safari/537.36"
    )


def chromium() -> subprocess.Popen:
    return subprocess.Popen(
        [
            "chromium",
            "--headless=new",
            "--no-sandbox",  # the container is the sandbox: no user namespaces in here
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--password-store=basic",
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=9222",
            "--user-data-dir=/home/gary/profile",
            f"--window-size={WIDTH},{HEIGHT}",
            "--lang=en-GB",
            f"--user-agent={user_agent()}",
            "--disable-blink-features=AutomationControlled",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def serve() -> None:
    if os.environ.get("GARY_COMPUTER_TESTSITE") == "1":
        subprocess.Popen(
            ["/usr/bin/python3", "-I", "/opt/gary/testsite/testsite.py"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    while not os.path.exists(STOPPING):  # keep the browser up; a crash is restarted
        # a lock left by a container that stopped (the profile volume outlives it) would make
        # Chromium refuse the profile
        for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            try:
                os.unlink(f"/home/gary/profile/{name}")
            except OSError:
                pass
        began = time.monotonic()
        chromium().wait()
        # at once after a crash; slower when it doesn't get up at all
        time.sleep(0.1 if time.monotonic() - began > 10 else 1)


# the DevTools protocol ------------------------------------------------------------------------


# Passkeys can't work here: they live on the owner's phone or laptop, and this browser has no
# Bluetooth or screen lock to reach them. Without this a sign-in that asks for one (Google does)
# waits forever on "Verifying it's you". So the page is told at once that there is no passkey
# here, and offers its other ways (password, a code, a prompt on the phone).
NO_PASSKEYS = r"""
(() => {
  const c = navigator.credentials;
  if (!c || c.__garyNoPasskeys) return;
  const no = () => Promise.reject(new DOMException("No passkeys on this computer.", "NotAllowedError"));
  const get = c.get.bind(c), create = c.create.bind(c);
  c.get = (o) => (o && o.publicKey ? no() : get(o));
  c.create = (o) => (o && o.publicKey ? no() : create(o));
  try { Object.defineProperty(c, "__garyNoPasskeys", { value: true }); } catch (e) {}
  const P = window.PublicKeyCredential;
  if (P) {
    P.isUserVerifyingPlatformAuthenticatorAvailable = () => Promise.resolve(false);
    P.isConditionalMediationAvailable = () => Promise.resolve(false);
  }
})()
"""


class Busy(Exception):
    """The page didn't answer in the time this step has: a script keeps it, or its server does."""


class Crashed(Exception):
    """The page's process died, most often because the box ran out of memory."""


class Gone(Exception):
    """The connection closed: the tab closed itself, or the whole browser died."""


class Asking(Exception):
    """The page waits for an answer to its own dialog; nothing else on it works until then."""


class Trouble(Exception):
    """Something to tell the model in these words."""


# what a page fetches because of a step; pictures, films and streams are not waited for
WAITED_FOR = {"Document", "Script", "Stylesheet", "XHR", "Fetch"}
CGROUP = "/sys/fs/cgroup"


def memory_used() -> float:
    """How full the box's memory is, 0 to 1 (0 when it can't be read)."""
    try:
        with open(f"{CGROUP}/memory.max") as f:
            limit = int(f.read())
        with open(f"{CGROUP}/memory.current") as f:
            used = int(f.read())
        with open(f"{CGROUP}/memory.stat") as f:
            stat = dict(line.split() for line in f)
        return (used - int(stat.get("inactive_file", 0))) / limit
    except (OSError, ValueError, ZeroDivisionError):
        return 0.0


def unseen(lines: list[str], seen: Counter) -> list[str]:
    """The lines that weren't there before, in order; a second one like an old one is new."""
    left, out = Counter(seen), []
    for line in lines:
        if left[line] > 0:
            left[line] -= 1
        else:
            out.append(line)
    return out


class Browser:
    """One DevTools connection, to the tab that is shown. A tab a page opens (a link with
    target=_blank, a sign-in popup) is followed; a tab that closes falls back to another.

    Every wait ends at ``deadline``, which ``begin`` sets for each request. A page that died, a
    browser that died and a page that asks something each have their own exception, raised by the
    event that says so, so no step waits for an answer that can't come."""

    def __init__(self) -> None:
        self.ws = None
        self.next_id = 0
        self.target = ""  # the id of the tab that is shown
        self.known: set[str] = set()  # tabs seen so far; one not in here is new
        self.order: list[str] = []  # the tabs in the order they opened, for the strip
        self.shown_at: dict[str, float] = {}  # when each tab was last shown
        self.deadline = time.monotonic() + 30
        self.notes: list[str] = []  # what happened that the model should know
        self.url = ""  # the last web address shown: loaded again after a crash
        self.browser = ""  # which run of Chromium this is
        self.cookies: list = []  # the cookies as they were, for a browser that dies
        self.crashes: list[tuple[float, str]] = []
        self.dialog: dict | None = None  # a confirm or prompt that waits for an answer
        self.prompt_text = ""
        self.card = False  # the last described page has card fields
        self.loading = False
        self.ready = True  # the page's own text is there (DOMContentLoaded)
        self.requests: dict[str, float] = {}
        self.outer: dict[str, str] = {}  # frames from another site: frame -> DevTools session
        self.frame_ids: list[str] = []  # frames given to the model; [f2.7] is in the second
        self.seen: Counter[str] = Counter()  # the lines of the page the model has been given
        self.seen_doc = ""

    def begin(self, seconds: float) -> None:
        self.deadline = time.monotonic() + seconds
        self.notes = []

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    # the browser itself ---------------------------------------------------------------------

    def _http(self, path: str, method: str = "GET", timeout: float = 4):
        req = urllib.request.Request(f"{CDP}{path}", method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()

    def _targets(self) -> list:
        return json.loads(self._http("/json/list"))

    def pages(self) -> list:
        return [t for t in self._targets() if t.get("type") == "page"]

    def _up(self) -> list:
        """The browser's pages, when it answers. One that is starting is waited for; one that is
        frozen is ended, and ``serve`` starts another."""
        end = time.monotonic() + 15
        ended = False
        while True:
            try:
                run = json.loads(self._http("/json/version"))["webSocketDebuggerUrl"]
                pages = self.pages()
            except (OSError, ValueError, KeyError) as exc:
                frozen = isinstance(exc, TimeoutError) or isinstance(
                    getattr(exc, "reason", None), TimeoutError
                )
                if frozen and not ended:
                    ended = True
                    subprocess.run(["pkill", "-KILL", "-x", "chromium"], capture_output=True)
                if time.monotonic() > end:
                    raise Trouble(
                        "The browser doesn't start. Try once more; if it says this again, tell "
                        "the owner that Gary's computer needs a restart (Computer > Stop)."
                    ) from None
                time.sleep(0.1)
                continue
            if self.browser and run != self.browser:
                self.browser = run
                self.target, self.known = "", set()
                raise Gone("another browser")
            self.browser = run
            return pages

    def connect(self, target: str = "") -> None:
        self._drop()
        pages = self._up()
        if not pages:
            pages = [self._new("about:blank")]
        if not self.known:
            self.known = {t["id"] for t in pages}
        chosen = next((t for t in pages if t["id"] == (target or self.target)), pages[0])
        try:
            self.ws = websocket.create_connection(chosen["webSocketDebuggerUrl"], timeout=4)
        except (websocket.WebSocketException, OSError) as exc:
            raise Gone(str(exc)) from exc
        self.target = chosen["id"]
        self._at(chosen.get("url", ""))  # known before it is asked: it may be dead
        self.known.add(chosen["id"])
        self.shown_at[chosen["id"]] = time.monotonic()
        # sent together: a page that is busy answers them when it can, and only the last is
        # waited for. (Runtime.enable is not here: evaluating doesn't need it, and it makes the
        # browser keep and send everything the page logs.)
        self._send("Inspector.enable")
        self._send("Page.enable")
        self._send(
            "Target.setAutoAttach",
            {
                "autoAttach": True,
                "waitForDebuggerOnStart": False,
                "flatten": True,
                "filter": [{"type": "iframe"}],
            },
        )
        self._send("Page.addScriptToEvaluateOnNewDocument", {"source": NO_PASSKEYS})
        self._send("Runtime.evaluate", {"expression": NO_PASSKEYS})
        self._send(
            "Emulation.setDeviceMetricsOverride",
            {"width": WIDTH, "height": HEIGHT, "deviceScaleFactor": 1, "mobile": False},
        )
        self._send("Page.bringToFront")
        state = self._call(
            "Runtime.evaluate",
            {
                "expression": "[document.readyState, location.href]",
                "returnByValue": True,
            },
            limit=5,
        )
        ready, url = (state.get("result") or {}).get("value") or ["complete", ""]
        self.loading, self.ready = ready != "complete", ready != "loading"
        self._at(url)

    def _drop(self) -> None:
        ws, self.ws = self.ws, None
        self.dialog, self.requests, self.outer = None, {}, {}
        self.loading, self.ready = False, True
        if ws is not None:
            try:
                ws.close(timeout=0)
            except Exception:
                pass

    def _new(self, url: str) -> dict:
        return json.loads(self._http(f"/json/new?{urllib.parse.quote(url, safe=':/?&=#%')}", "PUT"))

    def _close(self, target: str) -> None:
        try:
            self._http(f"/json/close/{target}")
        except OSError:
            pass
        self.known.discard(target)
        self.shown_at.pop(target, None)

    def _at(self, url: str) -> None:
        if url.startswith(("http://", "https://")):
            self.url = url

    # the connection -------------------------------------------------------------------------

    def _send(self, method: str, params: dict | None = None, session: str = "") -> int:
        self.next_id += 1
        message = {"id": self.next_id, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        try:
            self.ws.send(json.dumps(message))
        except (websocket.WebSocketException, OSError, AttributeError) as exc:
            self._drop()
            raise Gone(str(exc)) from exc
        return self.next_id

    def _read(self, timeout: float) -> dict | None:
        """The next message, or None when there is none in time. Events are taken note of."""
        try:
            self.ws.settimeout(max(timeout, 0.001))
            raw = self.ws.recv()
        except websocket.WebSocketTimeoutException:
            return None
        except BlockingIOError:
            return None
        except (websocket.WebSocketException, OSError, AttributeError) as exc:
            self._drop()
            raise Gone(str(exc)) from exc
        if not raw:
            self._drop()
            raise Gone("closed")
        message = json.loads(raw)
        if "method" in message and "sessionId" not in message:  # a frame's own events aside
            self._event(message["method"], message.get("params") or {})
        return message

    def _event(self, method: str, p: dict) -> None:
        if method == "Inspector.targetCrashed":
            self._drop()
            raise Crashed
        if method == "Page.javascriptDialogOpening":
            kind, words = p.get("type"), str(p.get("message") or "")[:300]
            if kind in ("alert", "beforeunload"):  # only OK to say, or the step already said it
                self._send("Page.handleJavaScriptDialog", {"accept": True})
                if kind == "alert":
                    self.note(f'The page showed a message, now closed: "{words}"')
            else:
                self.dialog, self.prompt_text = {"type": kind, "message": words}, ""
        elif method == "Page.javascriptDialogClosed":
            self.dialog = None
        elif method == "Target.attachedToTarget":
            self.outer[p["targetInfo"]["targetId"]] = p["sessionId"]
        elif method == "Target.detachedFromTarget":
            self.outer = {f: s for f, s in self.outer.items() if s != p.get("sessionId")}
        elif method == "Page.frameStartedLoading" and p.get("frameId") == self.target:
            self.loading, self.ready = True, False
        elif method == "Page.frameNavigated" and not p["frame"].get("parentId"):
            self._at(p["frame"].get("url", ""))
        elif method == "Page.navigatedWithinDocument" and p.get("frameId") == self.target:
            self._at(p.get("url", ""))
        elif method == "Page.domContentEventFired":
            self.ready = True
        elif method == "Page.loadEventFired" or (
            method == "Page.frameStoppedLoading" and p.get("frameId") == self.target
        ):
            self.loading, self.ready = False, True
        elif method == "Network.requestWillBeSent":
            # (a frame of another site reports the end of its own document elsewhere)
            framed = p.get("type") == "Document" and p.get("frameId") != self.target
            if p.get("type") in WAITED_FOR and not framed:
                self.requests[p["requestId"]] = time.monotonic()
        elif method in ("Network.loadingFinished", "Network.loadingFailed"):
            self.requests.pop(p.get("requestId", ""), None)

    def _call(
        self, method: str, params: dict | None = None, limit: float = 0, session: str = ""
    ) -> dict:
        wanted = self._send(method, params, session)
        end = min(self.deadline, time.monotonic() + limit) if limit else self.deadline
        while True:
            if self.dialog and method != "Page.handleJavaScriptDialog":
                raise Asking
            left = end - time.monotonic()
            if left <= 0:
                raise Busy(method)
            message = self._read(left)
            if message and message.get("id") == wanted:
                if "error" in message:
                    raise RuntimeError(message["error"].get("message", "DevTools error"))
                return message.get("result", {})

    def call(self, method: str, params: dict | None = None, limit: float = 0) -> dict:
        """One DevTools command. It is never sent twice: a click that was sent may have worked."""
        if self.ws is None:
            self.connect()
        return self._call(method, params, limit)

    def catch_up(self) -> None:
        """Read what happened since the last step: a crash, a dialog, a page that moved on."""
        if self.ws is None:
            self.connect()
        while self._read(0) is not None:
            pass
        self.free_memory()

    # after something died -------------------------------------------------------------------

    def fresh_tab(self) -> None:
        """A new tab in the place of one that is dead or stuck."""
        old = self.target
        tab = self._new("about:blank")
        self.known.add(tab["id"])
        self.connect(tab["id"])
        if old and old != tab["id"]:
            self._close(old)

    def bring_back(self, why: Exception) -> bool:
        """After a crash: a working tab with the same page, loaded again with a plain GET (so
        nothing that was sent is sent again). A page that keeps crashing is left alone. False
        when only a tab closed and nothing was lost."""
        self.deadline = time.monotonic() + 12
        url, now = self.url, time.monotonic()
        died = False
        for _ in range(3):
            try:
                if isinstance(why, Gone):
                    self.connect()  # says so when it is another browser
                    if not died:  # only the tab closed: another one is shown now
                        self.note(f"The tab closed itself. The tab shown now is {self.url}.")
                        return False
                else:
                    self.free_memory()
                    self.fresh_tab()
                break
            except Gone as exc:
                died = died or str(exc) == "another browser"
                why = exc
        else:
            raise Trouble("The browser keeps closing. Try again in a few seconds.")
        what = "The browser crashed and was started again" if died else "The page crashed"
        if died:
            self._put_cookies_back()
        self.crashes = [c for c in self.crashes if now - c[0] < 180] + [(now, url)]
        again = sum(1 for c in self.crashes if c[1] == url)
        kept = "Sign-ins are kept; anything typed into the page is gone."
        if not url:
            self.note(f"{what}. {kept} Open a page to go on.")
        elif again > 2:
            self.note(
                f"{what}, {again} times in a few minutes on {url}, so it was not opened again. "
                "It probably needs more memory than Gary's computer has. Use web_fetch "
                "for its text, or another site."
            )
        else:
            self.go(url)
            self.settle(6)
            self.note(
                f"{what} (most often a page that uses too much memory). {url} was opened again. "
                f"{kept} Old [ref] numbers don't count any more."
            )
        return True

    def keep_cookies(self) -> None:
        """Sign-ins without an end date live only in the browser's memory, and new ones are
        written to the profile up to 30 s late. This copy, in this process only, is what a
        browser that crashed gets back."""
        try:
            self.cookies = self.call("Network.getAllCookies", limit=1).get("cookies", [])
        except (Busy, RuntimeError):
            pass

    def _put_cookies_back(self) -> None:
        def which(c: dict) -> str:
            return json.dumps([c["name"], c["domain"], c["path"], c.get("partitionKey")])

        try:
            have = {which(c) for c in self.call("Network.getAllCookies", limit=3)["cookies"]}
            for c in self.cookies:
                if which(c) in have:
                    continue
                keys = ("name", "value", "path", "secure", "httpOnly", "sameSite", "priority",
                        "sourceScheme", "sourcePort", "partitionKey")  # fmt: skip
                param = {k: c[k] for k in keys if c.get(k) is not None}
                if not c.get("session"):
                    param["expires"] = c["expires"]
                if c["domain"].startswith("."):
                    param["domain"] = c["domain"]
                else:  # one for exactly this host is set through an address, not a domain
                    scheme = "https" if c.get("secure") else "http"
                    param["url"] = f"{scheme}://{c['domain']}{c['path']}"
                try:
                    self.call("Network.setCookie", param, limit=1)
                except RuntimeError:
                    pass
        except (Busy, RuntimeError, KeyError):
            pass

    def free_memory(self) -> None:
        """When the box is nearly full, close tabs in the background, the longest unseen first,
        before the system picks a page to kill. The tab that opened the shown one stays: a
        sign-in popup needs it."""
        if memory_used() < 0.8:
            return
        try:
            infos = self.call("Target.getTargets", limit=2).get("targetInfos", [])
            opener = {t.get("openerId") for t in infos if t["targetId"] == self.target}
            rest = [t for t in self.pages() if t["id"] != self.target and t["id"] not in opener]
        except (Busy, RuntimeError, OSError, Crashed, Gone):
            return
        rest.sort(key=lambda t: self.shown_at.get(t["id"], 0))
        closed = []
        for tab in rest:
            self._close(tab["id"])
            closed.append(tab.get("url", "")[:100])
            time.sleep(0.3)
            if memory_used() < 0.65:
                break
        if closed:
            self.note(
                "Memory was nearly full, so background tabs were closed: " + ", ".join(closed)
            )

    # tabs -----------------------------------------------------------------------------------

    def follow(self) -> bool:
        """Show a tab a page has just opened, the newest one. True when the tab changed."""
        try:
            pages = self.pages()
        except OSError:
            return False
        if not self.known:
            self.known = {t["id"] for t in pages}
            return False
        fresh = [t for t in pages if t["id"] not in self.known]
        self.known = {t["id"] for t in pages} | {self.target}
        if fresh:
            self.connect(fresh[0]["id"])  # /json/list puts the newest first
            return True
        if self.target not in {t["id"] for t in pages}:
            self.connect()
            return True
        return False

    def tabs(self) -> list:
        self.follow()
        return [
            {
                "id": t["id"],
                "url": t.get("url", ""),
                "title": t.get("title", "")[:80],
                "active": t["id"] == self.target,
            }
            for t in self._ordered(self.pages())
        ]

    def strip(self) -> dict:
        """The tabs and the shown one's address, from the browser: a busy page isn't asked."""
        tabs = self.tabs()
        return {"tabs": tabs, "url": next((t["url"] for t in tabs if t["active"]), self.url)}

    def _ordered(self, pages: list) -> list:
        """Oldest first, like a tab strip. The browser lists the last used first, which would
        reorder the strip on every switch."""
        ids = {t["id"] for t in pages}
        self.order = [i for i in self.order if i in ids]
        for t in reversed(pages):  # ones not seen yet: the browser's list is newest first
            if t["id"] not in self.order:
                self.order.append(t["id"])
        rank = {i: n for n, i in enumerate(self.order)}
        return sorted(pages, key=lambda t: rank[t["id"]])

    def switch(self, target: str) -> None:
        if target not in {t["id"] for t in self.pages()}:
            raise RuntimeError("that tab is gone")
        self.connect(target)

    def new_tab(self, url: str) -> None:
        tab = self._new("about:blank")
        self.known.add(tab["id"])
        self.connect(tab["id"])
        if url and url != "about:blank":
            self.go(url)
            self.settle(8)

    def close_tab(self, target: str) -> None:
        pages = self.pages()
        if target not in {t["id"] for t in pages}:
            raise RuntimeError("that tab is gone")
        if len(pages) == 1:  # the last tab: a blank one takes its place, the browser stays
            self.known.add(self._new("about:blank")["id"])
        self._close(target)
        if target == self.target:
            self._drop()
            time.sleep(0.2)
            rest = [t for t in self.pages() if t["id"] != target]
            self.connect(rest[0]["id"] if rest else "")

    # the page -------------------------------------------------------------------------------

    def js(self, expression: str, limit: float = 0):
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
            limit,
        )
        if result.get("exceptionDetails"):
            raise RuntimeError("script failed in the page")
        return result.get("result", {}).get("value")

    def check_browser(self) -> None:
        """Whether it is the page that is busy, or the whole browser that doesn't answer."""
        try:
            self._http("/json/version", timeout=3)
        except OSError as exc:
            self._drop()
            raise Gone("no answer from the browser") from exc

    # frames ---------------------------------------------------------------------------------

    def in_frame(self, frame: str, expression: str, limit: float = 1.5):
        """Evaluate inside an embedded frame, in this page's process or in one of its own."""
        params = {"expression": expression, "returnByValue": True, "awaitPromise": True}
        session = self.outer.get(frame, "")
        if not session:
            world = self._call("Page.createIsolatedWorld", {"frameId": frame}, limit)
            params["contextId"] = world["executionContextId"]
        result = self._call("Runtime.evaluate", params, limit, session)
        if result.get("exceptionDetails"):
            raise RuntimeError("script failed in the frame")
        return result.get("result", {}).get("value")

    def frame_box(self, frame: str) -> list[float]:
        """Where a frame's content is in the window: left, top, right, bottom."""
        owner = self._call("DOM.getFrameOwner", {"frameId": frame}, 1)
        box = self._call("DOM.getBoxModel", {"backendNodeId": owner["backendNodeId"]}, 1)
        quad = box["model"]["content"]
        return [min(quad[0::2]), min(quad[1::2]), max(quad[0::2]), max(quad[1::2])]

    def frames(self) -> list[tuple[str, list[float]]]:
        """The frames one can see: in the window and with nothing on top (a cookie box, a payment
        form). One the owner typed into, or that was filled, stays out."""
        self._send("DOM.enable")
        tree = self._call("Page.getFrameTree", limit=1)["frameTree"]
        ids = [c["frame"]["id"] for c in tree.get("childFrames") or []]
        out = []
        for frame in dict.fromkeys(ids + list(self.outer)):
            try:
                left, top, right, bottom = box = self.frame_box(frame)
            except RuntimeError:  # not shown, or gone
                continue
            if right - left < 60 or bottom - top < 30:
                continue
            x = (max(left, 0) + min(right, WIDTH)) / 2
            y = (max(top, 0) + min(bottom, HEIGHT)) / 2
            if self.js(f"{OPEN_FRAME}({x}, {y})", limit=1):
                out.append((frame, box))
            if len(out) == 5:
                break
        return out

    def snapshot(self) -> dict:
        """The page's text, with the embedded frames one can see above it."""
        snap = self.look(lambda s: self.js(SNAPSHOT, s))
        try:
            parts = []
            for frame, _ in self.frames() if snap.pop("frames", 0) else []:
                inner = self.in_frame(frame, SNAPSHOT)
                if not inner["text"]:
                    continue
                if frame not in self.frame_ids:
                    self.frame_ids.append(frame)
                n = self.frame_ids.index(frame) + 1
                # refs as [f2.7]; and never what a field in there holds (a card number, say)
                text = re.sub(r"^\[(\d+)\]", rf"[f{n}.\1]", inner["text"], flags=re.M)
                text = re.sub(r' value=".*"$', "", text, flags=re.M)[:1500]
                parts.append(f"In a frame on the page ({inner['origin']}):\n{text}")
            if parts:
                snap["text"] = "\n".join([*parts, "The page itself:", snap["text"]])
        except (Busy, RuntimeError, KeyError):
            pass
        return snap

    def describe(self, x: float, y: float, ref: str = "") -> dict | None:
        """What is under a point or behind a ref, also inside a frame. In a frame it says so
        (``framed``), and its place is given as a place in the window."""
        if ref.startswith("f") and "." in ref:
            number, _, inner = ref[1:].partition(".")
            try:
                frame = self.frame_ids[int(number) - 1]
                got = self.in_frame(frame, f"{DESCRIBE}(0, 0, {json.dumps(inner)})", 3)
                left, top, *_ = self.frame_box(frame)
            except (ValueError, IndexError, RuntimeError):
                return {"missing": True}
            if not got or got.get("missing"):
                return {"missing": True}
            got["cx"], got["cy"] = got["cx"] + left, got["cy"] + top
            if not self.js(f"{OPEN_FRAME}({got['cx']}, {got['cy']})", limit=2):
                over = self.js(f"{DESCRIBE}({got['cx']}, {got['cy']}, '')", limit=2) or {}
                return {**over, "covers": got["name"] or got["tag"], "cx": got["cx"], "cy": got["cy"]}
            return {**got, "framed": True}
        got = self.js(f"{DESCRIBE}({x}, {y}, {json.dumps(ref)})", limit=6)
        if got and got.get("tag") == "iframe" and not ref:
            try:
                for frame, (left, top, right, bottom) in self.frames():
                    if left <= x < right and top <= y < bottom:
                        inner = self.in_frame(frame, f"{DESCRIBE}({x - left}, {y - top}, '')")
                        if inner:
                            return {**inner, "framed": True, "cx": x, "cy": y}
            except (Busy, RuntimeError, KeyError):
                pass
        return got

    def look(self, ask, limit: float = 5):
        """Something that only reads the page. A page that moved on meanwhile is read again. A
        script that has kept the page for all of ``limit`` is stopped, like the browser's own
        "Page unresponsive" would, so there is something to show."""
        for turn in range(3):
            try:
                return ask(limit if turn == 0 else 2.5)
            except RuntimeError:  # the page changed under the question
                if turn == 2:
                    raise
                self.settle(3)
            except Busy:
                if turn == 2 or self.left() < 1:
                    raise
                self.check_browser()
                self._send("Runtime.terminateExecution")
                self.note(
                    "A script kept the page busy without end and was stopped; parts of the page "
                    "may not work. Opening it again starts it afresh."
                )
        return None

    def go(self, url: str) -> bool:
        """Start loading an address in the shown tab. False when its server doesn't answer."""
        if self.ws is None:
            self.connect()
        if self.dialog:
            self.answer(False)
        try:
            self._call("Runtime.evaluate", {"expression": "1"}, limit=2)
        except (Busy, Crashed):  # stuck for good, perhaps: it isn't waited for
            self.fresh_tab()
        self.requests = {}
        self._send("Network.enable")
        self.loading, self.ready = True, False
        try:
            got = self._call("Page.navigate", {"url": url}, limit=min(12, max(self.left() - 2, 1)))
        except Busy:
            self._send("Page.stopLoading")
            self.loading = False
            self.note(
                f"{url} hasn't answered in 12 seconds, so loading it was stopped. The site may be "
                "down or refuse this browser. Try it once more at most, or use another source."
            )
            return False
        error = got.get("errorText")
        if error or not got.get("loaderId"):
            self.loading, self.ready = False, True
        if got.get("isDownload") or error == "net::ERR_ABORTED":
            self.note(f"{url} is a download or has nothing to show; the page didn't change.")
        elif error:
            self.note(f"{url} didn't load: {error}. Check the address, or try another site.")
        return not error

    def settle(self, limit: float, calm: float = 0.1) -> None:
        """Wait until the page has come to rest: its document is there, what it fetched has
        come, and its text has stopped changing. Never longer than ``limit``: pictures, ads and
        streams that go on are left to go on."""
        now = time.monotonic()
        end = min(now + limit, self.deadline - 1.5)
        rest_since, ready_since, checked = now, 0.0, now
        while (now := time.monotonic()) < end:
            if self.dialog:
                raise Asking
            if now - checked > 0.4:
                checked = now
                self.free_memory()
            if self.loading and self.ready:
                ready_since = ready_since or now
                if now - ready_since > 3:
                    break
            # one that takes this long is a stream or waits for something to happen
            waiting = [t for t in self.requests.values() if now - t < 1.5]
            if self.loading or waiting:
                rest_since = now
            elif now - rest_since >= calm:
                break
            self._read(min(0.05, max(end - now, 0.001)))
        if self.loading:
            self.note("Parts of the page are still loading; this is the page so far.")
        try:
            self.js(f"({CALM})({int(calm * 1000)}, {int(min(limit, 1.5) * 1000)})", limit=2)
        except (RuntimeError, Busy):
            pass
        self._send("Network.disable")
        self.requests = {}

    def answer(self, accept: bool) -> None:
        """Answer the page's confirm or prompt."""
        text, self.dialog = self.prompt_text, None
        self._send("Page.handleJavaScriptDialog", {"accept": accept, "promptText": text})

    def asked(self) -> str:
        d = self.dialog or {}
        return (
            f'The page is asking ({d.get("type")}): "{d.get("message")}". Answer it with key '
            "Enter for OK or key Escape for Cancel; nothing else on the page works until then."
        )

    def report(self) -> dict:
        """What the model hasn't been given yet: a whole new page, or the lines that are new."""
        snap = self.snapshot()
        lines = [x for x in snap["text"].split("\n") if x]
        new_page = snap["doc"] != self.seen_doc
        fresh = lines if new_page else unseen(lines, self.seen)
        self.seen, self.seen_doc = Counter(lines), snap["doc"]
        self._at(snap["url"])
        return {
            "url": snap["url"],
            "title": snap["title"],
            "new_page": new_page,
            "text": "\n".join(fresh),
        }


B = Browser()
CALM = r"""(calm, most) => new Promise((done) => {
  let timer = setTimeout(end, calm);
  const last = setTimeout(end, most);
  const watch = new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(end, calm); });
  function end() { watch.disconnect(); clearTimeout(timer); clearTimeout(last); done(1); }
  watch.observe(document, { childList: true, subtree: true, characterData: true });
})"""

# Element refs: the page snapshot marks interactive elements with data-gary-ref, so the model
# can name them and Gary can find their boxes.
SNAPSHOT = r"""
(() => {
  // a new element never gets a number another one has: one added above the old ones did before
  let n = 0;
  for (const el of document.querySelectorAll("[data-gary-ref]")) n = Math.max(n, +el.dataset.garyRef || 0);
  const lines = [];
  const visible = (el) => {
    const s = getComputedStyle(el);
    if (s.display === "none" || s.visibility === "hidden" || +s.opacity === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  // a field's name never comes from its value: that is what the owner or the Vault typed
  const field = (el) => ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName);
  const name = (el) => (el.getAttribute("aria-label") || el.getAttribute("alt") ||
    el.getAttribute("placeholder") || (field(el) ? (el.labels && el.labels[0] ? el.labels[0].innerText : "") : el.innerText) ||
    (field(el) && !["submit", "button"].includes(el.type) ? "" : el.value) || el.getAttribute("title") ||
    el.getAttribute("name") || "").trim().replace(/\s+/g, " ").slice(0, 120);
  const interactive = "a[href],button,input,select,textarea,[role=button],[role=link],[onclick],summary,label";
  const walk = (node, depth) => {
    for (const el of node.children) {
      if (!visible(el)) continue;
      if (el.matches(interactive)) {
        if (!el.dataset.garyRef) el.dataset.garyRef = String(++n);
        const tag = el.tagName.toLowerCase();
        const type = el.getAttribute("type") || "";
        const filled = el.dataset.garyFilled ? " [filled from Vault]" : el.dataset.garyOwner ? " [typed by the owner]" : "";
        let value = "";
        if ((tag === "input" || tag === "textarea") && type !== "password" && !el.dataset.garyFilled && !el.dataset.garyOwner)
          value = el.value ? ` value="${el.value.slice(0, 60)}"` : "";
        lines.push(`[${el.dataset.garyRef}] ${tag}${type ? ":" + type : ""} "${name(el)}"${value}${filled}`);
        if (tag !== "label") continue;
      }
      if (["P","H1","H2","H3","H4","LI","TD","TH","SPAN","DIV","SECTION","ARTICLE","STRONG","EM","SMALL","B"].includes(el.tagName)) {
        const own = [...el.childNodes].filter((c) => c.nodeType === 3).map((c) => c.textContent).join(" ").trim().replace(/\s+/g, " ");
        if (own) lines.push(own.slice(0, 400));
      }
      walk(el, depth + 1);
    }
  };
  if (document.body) walk(document.body, 0);
  return { url: location.href, origin: location.origin, title: document.title, text: lines.join("\n").slice(0, 200000), doc: String(performance.timeOrigin), frames: document.querySelectorAll("iframe").length };
})()
"""

# Whether the thing on top at a point is a frame nobody typed private things into.
OPEN_FRAME = r"""
((x, y) => {
  const el = document.elementFromPoint(x, y);
  return !!el && el.tagName === "IFRAME" && !el.dataset.garyOwner && !el.dataset.garyFilled;
})
"""

DESCRIBE = r"""
((x, y, ref) => {
  const control = (e) => e.closest("a[href],button,input,select,textarea,[role=button],[role=link],[onclick],summary,label,option") || e;
  let el = ref === "__focus__" ? (document.activeElement === document.body ? null : document.activeElement)
    : ref ? document.querySelector(`[data-gary-ref="${ref}"]`) : document.elementFromPoint(x, y);
  if (!el) return ref && ref !== "__focus__" ? { missing: true } : null;
  let target = control(el), covers = "";
  let r = target.getBoundingClientRect();
  if (ref && ref !== "__focus__") {
    // a click only reaches what is in the window: bring it there first
    const inside = (b) => b.top >= 0 && b.left >= 0 && b.top + b.height / 2 < innerHeight && b.left + b.width / 2 < innerWidth;
    if (!inside(r)) { target.scrollIntoView({ block: "center", inline: "center", behavior: "instant" }); r = target.getBoundingClientRect(); }
    // and it lands on whatever is on top there: that is what gets described, and checked
    x = r.left + r.width / 2; y = r.top + r.height / 2;
    const hit = document.elementFromPoint(x, y);
    const same = (h) => target.contains(h) || h.contains(target) || (h.closest("label") && h.closest("label").control === target) ||
      (target.tagName === "LABEL" && control(h) === target.control);
    if (hit && !same(hit)) {
      covers = (target.getAttribute("aria-label") || target.innerText || target.getAttribute("placeholder") || target.tagName).trim().slice(0, 80);
      target = control(hit);
    }
  } else if (!ref) {
    r = { left: x, top: y, width: 0, height: 0 };  // a point is clicked where it was given
  }
  const form = target.form || target.closest("form");
  const tag = target.tagName.toLowerCase();
  const type = (target.getAttribute("type") || (tag === "button" ? "submit" : "")).toLowerCase();
  const isField = ["input", "textarea", "select"].includes(tag) && !["submit", "button", "image"].includes(type);
  const name = (target.getAttribute("aria-label") || (isField ? (target.labels && target.labels[0] ? target.labels[0].innerText : target.getAttribute("placeholder") || target.getAttribute("name")) : (target.innerText || target.value)) || target.getAttribute("alt") || target.getAttribute("title") || "").trim().replace(/\s+/g, " ").slice(0, 120);
  const cardOnPage = !!document.querySelector('input[autocomplete^="cc-"],input[name*="card" i],input[name*="cvc" i],input[name*="cvv" i]');
  return {
    covers, tag, type, name, role: target.getAttribute("role") || "",
    href: target.getAttribute("href") || "",
    in_form: !!form,
    submits: !!form && ((tag === "button" && type === "submit") || (tag === "input" && ["submit", "image"].includes(type))),
    form_action: form ? form.action : "",
    form_method: form ? (form.method || "get").toLowerCase() : "",
    field: (tag === "input" && !["submit","button","image","checkbox","radio"].includes(type)) || tag === "textarea" || tag === "select",
    password: tag === "input" && type === "password",
    card_on_page: cardOnPage,
    box: [r.left, r.top, r.width, r.height],
    cx: r.left + r.width / 2, cy: r.top + r.height / 2,
    origin: location.origin, url: location.href,
  };
})
"""

# The field a text goes into, by its ref: brought into view, given the focus, its old text selected
# so the new one takes its place. An editor (contenteditable) keeps its text.
FOCUS = r"""
((ref) => {
  let el = document.querySelector(`[data-gary-ref="${ref}"]`);
  if (el && el.tagName === "LABEL") el = el.control;
  if (!el) return "missing";
  const text = el.tagName === "TEXTAREA" || el.isContentEditable || (el.tagName === "INPUT" &&
    !["submit", "button", "image", "checkbox", "radio", "file", "range", "color"].includes(el.type));
  if (!text) return "not a text field";
  el.scrollIntoView({ block: "center", behavior: "instant" });
  el.focus();
  if (el.select) el.select();
  return document.activeElement === el ? "" : "not a field that takes text";
})
"""

FILL = r"""
((ref, field, value) => {
  const esc = (s) => String(s).replace(/["\\]/g, "\\$&");
  // the field by its ref from the page snapshot, else by what the page says it is for
  const auto = {
    username: 'input[autocomplete~="username"],input[type=email],input[name*=user i],input[name*=email i],input[name*=login i]',
    password: 'input[type=password]',
    totp: 'input[autocomplete~="one-time-code"],input[name*=code i],input[name*=otp i],input[name*=totp i]',
    number: 'input[autocomplete~="cc-number"],input[name*=cardnumber i],input[name*=card-number i],input[name*=ccnum i]',
    expiry: 'input[autocomplete~="cc-exp"],input[name*=exp i]',
    name: 'input[autocomplete~="cc-name"],input[name*=cc-name i],input[name*=cardholder i]',
    cvc: 'input[autocomplete~="cc-csc"],input[name*=cvc i],input[name*=cvv i],input[name*=csc i]',
  };
  let el = ref ? document.querySelector(`[data-gary-ref="${esc(ref)}"]`) : null;
  if (el && el.tagName === "LABEL") el = el.control || el.querySelector("input,textarea,select");
  if (!el && auto[field]) el = document.querySelector(auto[field]);
  if (!el) return null;
  el.focus();
  const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
  el.dataset.garyFilled = "1";
  const r = el.getBoundingClientRect();
  return { box: [r.left, r.top, r.width, r.height], origin: location.origin };
})
"""

# Where the fields the Vault or the owner filled are right now, for the masks: they move when the
# page scrolls.
PRIVATE = r"""
({
  url: location.href,
  boxes: [...document.querySelectorAll("[data-gary-filled],[data-gary-owner]")].map((e) => {
    const r = e.getBoundingClientRect();
    return [r.left, r.top, r.width, r.height];
  }),
})
"""

MARK_FOCUS = r"""
(() => {
  const el = document.activeElement;
  if (!el || el === document.body) return null;
  el.dataset.garyOwner = "1";
  const r = el.getBoundingClientRect();
  return { box: [r.left, r.top, r.width, r.height], url: location.href };
})()
"""

FORM_VALUES = r"""
(() => {
  const pw = [...document.querySelectorAll('input[type=password]')].map((e) => e.value).filter(Boolean);
  const user = [...document.querySelectorAll('input[type=email],input[autocomplete=username],input[name*=user i],input[name*=email i]')].map((e) => e.value).filter(Boolean);
  return { origin: location.origin, password: pw[0] || "", username: user[0] || "" };
})()
"""

KEYS = {
    "enter": ("Enter", "\r", 13),
    "tab": ("Tab", "", 9),
    "escape": ("Escape", "", 27),
    "backspace": ("Backspace", "", 8),
    "delete": ("Delete", "", 46),
    "arrowup": ("ArrowUp", "", 38),
    "arrowdown": ("ArrowDown", "", 40),
    "arrowleft": ("ArrowLeft", "", 37),
    "arrowright": ("ArrowRight", "", 39),
    "pagedown": ("PageDown", "", 34),
    "pageup": ("PageUp", "", 33),
    "home": ("Home", "", 36),
    "end": ("End", "", 35),
    "space": (" ", " ", 32),
}
KEYS |= {
    "return": KEYS["enter"],
    "esc": KEYS["escape"],
    "del": KEYS["delete"],
    "up": KEYS["arrowup"],
    "down": KEYS["arrowdown"],
    "left": KEYS["arrowleft"],
    "right": KEYS["arrowright"],
}
MODS = {"alt": 1, "ctrl": 2, "control": 2, "meta": 4, "cmd": 4, "shift": 8}


def mouse(kind: str, x: float, y: float, button: str = "none", count: int = 0) -> None:
    B.call(
        "Input.dispatchMouseEvent",
        {"type": kind, "x": x, "y": y, "button": button, "clickCount": count},
        limit=6,
    )


def key(combo: str) -> None:
    parts = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
    mods = sum(MODS.get(p, 0) for p in parts[:-1])
    last = parts[-1] if parts else ""
    if last in KEYS:
        name, text, code = KEYS[last]
    elif len(last) == 1:
        name, text, code = last, last if not mods & 2 else "", ord(last.upper())
    else:
        raise RuntimeError(f"unknown key {combo}")
    base = {"key": name, "code": name, "windowsVirtualKeyCode": code, "modifiers": mods}
    B.call("Input.dispatchKeyEvent", {"type": "keyDown", **base, "text": text})
    B.call("Input.dispatchKeyEvent", {"type": "keyUp", **base})


# Requests that only look: they are asked again after the page or the browser came back.
LOOKS = {"screenshot", "page", "origin", "tabs", "fields_present", "form_values", "wait"}
NO_PAGE = {"ping", "close_browser", "testsite_state"}
SECONDS = {"open": 20, "tab_new": 20, "wait": 40, "close_browser": 14}  # the others: 14
MOST = 28  # no request takes longer than this with a crash in the middle, waits aside
PAGE_CHARS = 20000


def place(req: dict) -> tuple[float, float]:
    """Where a click goes. A ref is looked up again right before it, for a page that moved; and
    a step that was checked only goes to what was checked (``expect``)."""
    ref, expect = str(req.get("ref") or ""), req.get("expect")
    x, y = float(req.get("x") or 0), float(req.get("y") or 0)
    if not ref and not expect:
        return x, y
    now = B.describe(x, y, ref)
    if ref and (now or {}).get("missing"):
        raise Trouble(f"[{ref}] isn't on the page any more. Nothing was clicked. {LOOK_AGAIN}")
    if expect is not None:

        def plain(target: dict | None) -> list:
            keys = ("tag", "type", "href", "form_action", "form_method", "origin", "name")
            return ["".join(c for c in str((target or {}).get(k)) if not c.isdigit()) for k in keys]

        if plain(now) != plain(expect):
            raise Trouble(
                f"The page changed before the step ran, so nothing was clicked. {LOOK_AGAIN}"
            )
    if ref and now:
        return float(now["cx"]), float(now["cy"])
    return x, y


LOOK_AGAIN = "Read the page again."


def started() -> None:
    """Watch what a step makes the page fetch, from just before the step."""
    B.requests = {}
    B._send("Network.enable")


def after(req: dict, limit: float, calm: float = 0.12) -> dict:
    """What came of a step: the page once it has come to rest, in the tab it led to."""
    B.follow()
    B.settle(limit, calm)
    if B.follow():
        started()
        B.settle(limit, calm)
    got = B.report() if req.get("report") else {"url": B.look(lambda s: B.js("location.href", s))}
    B.keep_cookies()
    return got


def open_page(url: str) -> bool:
    """False when there is nothing new to show; a note says why."""
    for turn in range(2):
        try:
            if not B.go(url):
                return False
            B.settle(10)
            return True
        except Crashed:
            B.deadline = time.monotonic() + 12
            B.fresh_tab()
            B.free_memory()
            if turn:
                B.url = ""
                raise Trouble(
                    f"{url} crashed the browser's tab twice while loading, most likely because it "
                    "needs more memory than Gary's computer has. The tab is empty now. Use "
                    "web_fetch for its text, or another page."
                ) from None
    return False


def waited(seconds: float, text: str) -> dict:
    """Wait until ``text`` is on the page, or without one until something new is there and has
    stopped changing (a clock that counts isn't new), or the time is up."""

    def kinds(lines) -> list:
        return ["".join(c for c in x if not c.isdigit()) for x in lines if x]

    began = time.monotonic()
    end = began + seconds
    before, last = Counter(kinds(B.seen.elements())), None
    while True:
        snap = B.snapshot()
        lines = snap["text"].split("\n")
        if text:
            if text.lower() in snap["text"].lower():
                break
        elif snap["doc"] != B.seen_doc or unseen(kinds(lines), before):
            if lines == last:
                break
            last = lines
        left = end - time.monotonic()
        if left <= 0:
            break
        pause = time.monotonic() + min(left, 0.4)
        while (rest := pause - time.monotonic()) > 0:
            B._read(rest)
    if B.follow():
        B.settle(5)
    found = {"found": text.lower() in snap["text"].lower()} if text else {}
    return {**B.report(), **found, "waited": round(time.monotonic() - began, 1)}


def handle(req: dict) -> dict:
    op = req.get("op")
    if op == "ping":
        return {"ok": True}
    if op == "screenshot":
        fmt = req.get("format", "png")
        # optimizeForSpeed: a larger PNG in a third of the time; it never leaves the machine
        params = {"format": fmt, "optimizeForSpeed": True}
        if fmt == "jpeg":
            params["quality"] = int(req.get("quality", 60))
        if req.get("quick"):  # a frame of the live view: the next one comes anyway
            data = B.call("Page.captureScreenshot", params, limit=1.5)["data"]
            url, private = B.url, []
        else:
            hidden = B.look(lambda s: B.js(PRIVATE, s))
            data = B.look(lambda s: B.call("Page.captureScreenshot", params, s))["data"]
            now = B.look(lambda s: B.js(PRIVATE, s))
            url, private = now["url"], hidden["boxes"] + now["boxes"]
        return {"data": data, "width": WIDTH, "height": HEIGHT, "url": url, "private": private}
    if op == "open":
        shown = open_page(req["url"])
        if not shown:
            return {"url": B.url, "title": "", "failed": True}
        if req.get("report"):
            got = B.report()
        else:
            got = B.look(lambda s: B.js("({url: location.href, title: document.title})", s))
        B.keep_cookies()
        return got
    if op == "page":
        got = B.snapshot()
        text = got["text"]
        B.seen, B.seen_doc = Counter(text.split("\n")), got.pop("doc")
        if len(text) > PAGE_CHARS:
            got["text"] = text[:PAGE_CHARS] + "\n[the page's text goes on; it was cut here]"
        return got
    if op == "wait":
        return waited(float(req.get("seconds", 1)), str(req.get("text") or ""))
    if op == "describe":
        if B.dialog:
            return {
                "target": {
                    "tag": "dialog",
                    "type": B.dialog["type"],
                    "name": B.dialog["message"],
                    "submits": True,
                    "card_on_page": B.card,
                }
            }
        target = B.describe(
            float(req.get("x", 0)), float(req.get("y", 0)), str(req.get("ref") or "")
        )
        B.card = bool((target or {}).get("card_on_page"))
        return {"target": target}
    if op == "click":
        x, y = place(req)
        button = req.get("button", "left")
        count = int(req.get("count", 1))
        started()
        mouse("mouseMoved", x, y)
        req["sent"] = True
        for n in range(1, count + 1):
            mouse("mousePressed", x, y, button, n)
            mouse("mouseReleased", x, y, button, n)
        return after(req, 8)
    if op == "move":
        mouse("mouseMoved", float(req["x"]), float(req["y"]))
        return {}
    if op == "drag":
        x1, y1, x2, y2 = (float(req[k]) for k in ("x", "y", "x2", "y2"))
        place({"x": x1, "y": y1, "expect": req.get("expect")})
        started()
        mouse("mouseMoved", x1, y1)
        req["sent"] = True
        mouse("mousePressed", x1, y1, "left", 1)
        for i in range(1, 11):
            mouse("mouseMoved", x1 + (x2 - x1) * i / 10, y1 + (y2 - y1) * i / 10, "left")
        mouse("mouseReleased", x2, y2, "left", 1)
        return after(req, 5) if req.get("report") else {}
    if op == "scroll":
        B.call(
            "Input.dispatchMouseEvent",
            {
                "type": "mouseWheel",
                "x": float(req.get("x", WIDTH / 2)),
                "y": float(req.get("y", HEIGHT / 2)),
                "deltaX": float(req.get("dx", 0)),
                "deltaY": float(req.get("dy", 400)),
            },
            limit=5,
        )
        if not req.get("report"):
            time.sleep(0.2)
            return {}
        started()
        B.settle(3, 0.15)
        at = B.js(
            "[Math.round(scrollY), innerHeight, document.documentElement.scrollHeight]", limit=3
        )
        return {**B.report(), "at": at}
    if op == "type":
        text = str(req["text"])
        if B.dialog:
            B.prompt_text += text
            raise Asking
        ref = str(req.get("ref") or "")
        if ref.startswith("f"):  # in a frame only a real click gives a field the focus
            there = B.describe(0, 0, ref) or {}
            if there.get("missing"):
                raise Trouble(f"[{ref}] isn't on the page any more. {LOOK_AGAIN}")
            if there.get("covers") or not there.get("field"):
                raise Trouble(f"[{ref}] isn't a field one can type in now. Nothing was typed.")
            for kind in ("mousePressed", "mouseReleased"):
                mouse(kind, there["cx"], there["cy"], "left", 1)
            number, _, inner = ref[1:].partition(".")
            B.in_frame(B.frame_ids[int(number) - 1], f"{FOCUS}({json.dumps(inner)})")
        elif ref:
            wrong = B.js(f"{FOCUS}({json.dumps(ref)})", limit=6)
            if wrong == "missing":
                raise Trouble(f"[{req['ref']}] isn't on the page any more. {LOOK_AGAIN}")
            if wrong:
                raise Trouble(f"[{req['ref']}] is {wrong}. Nothing was typed.")
        if req.get("report"):
            started()
        req["sent"] = True
        B.call("Input.insertText", {"text": text}, limit=6)
        return after(req, 1.5) if req.get("report") else {}
    if op == "key":
        combo = str(req["combo"])
        last = combo.lower().replace(" ", "").split("+")[-1]
        if B.dialog:
            if last not in ("enter", "return", "escape", "esc"):
                raise Trouble(B.asked())
            expect = req.get("expect")
            if expect and expect.get("name") != B.dialog["message"]:
                raise Trouble(f"The page is asking something else now. {B.asked()}")
            started()
            B.answer(last in ("enter", "return"))
            return after(req, 8)
        if (req.get("expect") or {}).get("tag") == "dialog":
            raise Trouble(f"The page's question is gone. {LOOK_AGAIN}")
        sends = last in ("enter", "return", "space")
        if sends or req.get("report"):
            started()
        req["sent"] = True
        key(combo)
        if sends:  # may submit or open something; other keys edit text and need no wait
            return after(req, 8)
        if req.get("report"):
            return after(req, 1.5, 0.05)
        return {"url": B.look(lambda s: B.js("location.href", s))}
    if op == "history":
        # back, forward or reload, like the browser's own buttons
        go = str(req.get("go") or "")
        if go == "reload":
            B.call("Page.reload")
        else:
            h = B.call("Page.getNavigationHistory")
            at = h["currentIndex"] + (-1 if go == "back" else 1)
            if 0 <= at < len(h["entries"]):
                B.call("Page.navigateToHistoryEntry", {"entryId": h["entries"][at]["id"]})
        time.sleep(0.3)
        B.settle(8)
        return {"url": B.look(lambda s: B.js("location.href", s))}
    if op == "close_browser":
        # a clean exit, so the cookie store is written out and sign-ins survive the stop
        with open(STOPPING, "w"):
            pass
        url = json.loads(B._http("/json/version"))["webSocketDebuggerUrl"]
        ws = websocket.create_connection(url, timeout=10)
        ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
        end = time.time() + 8
        while time.time() < end:
            if subprocess.run(["pgrep", "-x", "chromium"], capture_output=True).returncode != 0:
                return {"closed": True}
            time.sleep(0.2)
        return {"closed": False}
    if op == "tabs":
        return B.strip()
    if op == "tab_switch":
        B.switch(str(req["tab"]))
        return B.strip()
    if op == "tab_new":
        B.new_tab(str(req.get("url") or "about:blank"))
        return B.strip()
    if op == "tab_close":
        B.close_tab(str(req["tab"]))
        return B.strip()
    if op == "fill":
        boxes = []
        for field in req.get("fields", []):
            if str(field.get("ref") or "").startswith("f"):
                # the item is saved for the page's site, and a frame may be another's
                return {"error": "fields in a frame can't be filled from the Vault", "boxes": boxes}
            got = B.js(
                f"{FILL}({json.dumps(str(field.get('ref') or ''))}, "
                f"{json.dumps(str(field.get('field') or ''))}, {json.dumps(str(field['value']))})"
            )
            if got is None:
                if field.get("optional"):
                    continue
                name = field.get("field") or field.get("ref")
                return {"error": f"no {name} field on the page", "boxes": boxes}
            boxes.append(got["box"])
        return {"boxes": boxes}
    if op == "origin":
        return {"origin": B.js("location.origin"), "url": B.js("location.href")}
    if op == "fields_present":
        return {
            "present": B.js(
                "(() => { const q = (s) => !!document.querySelector(s); return {"
                "cvc: q('input[autocomplete~=\"cc-csc\"],input[name*=cvc i],input[name*=cvv i]'),"
                "totp: q('input[autocomplete~=\"one-time-code\"],input[name*=code i]'),"
                "password: q('input[type=password]') }; })()"
            )
        }
    if op == "mark_focus":
        return {"mark": B.js(MARK_FOCUS)}
    if op == "form_values":
        return B.js(FORM_VALUES)
    if op == "testsite_state":
        out = {}
        for name in ("orders", "contacts", "logins"):
            try:
                with open(f"/tmp/testsite-{name}.jsonl", encoding="utf-8") as f:
                    out[name] = [json.loads(line) for line in f if line.strip()]
            except OSError:
                out[name] = []
        return out
    raise RuntimeError(f"unknown op {op}")


def run(req: dict) -> dict:
    """One request, with whatever goes wrong on the way put right or put into words. A step that
    does something is never done twice: after a crash the model hears how far it got."""
    op = str(req.get("op"))
    seconds = SECONDS.get(op, 14)
    if op == "wait":
        seconds = float(req.get("seconds", 1)) + 14
    B.begin(seconds)
    if op in NO_PAGE:
        return handle(req)
    last = time.monotonic() + max(MOST, seconds)
    ready = False
    while True:
        try:
            if not ready:
                try:
                    B.catch_up()
                except Busy:
                    pass  # each request has its own way with a busy page
                ready = True
            return handle(req)
        except Asking:
            if op in LOOKS or op == "type":
                raise Trouble(B.asked()) from None
            B.note(B.asked())
            return {"url": B.url, "asking": True}
        except Busy:
            if req.get("sent"):
                B.note(
                    "The step was sent, but the page is busy and hasn't shown what came of it. "
                    "Read the page; don't repeat the step before you know."
                )
                return {"url": B.url}
            raise Trouble(
                "The page is busy and doesn't answer. Open it again, or use another page."
            ) from None
        except (Crashed, Gone, OSError) as exc:  # OSError: the browser's own port is silent
            lost = why = exc if isinstance(exc, Crashed) else Gone(str(exc))
            while why is not None:
                if time.monotonic() > last:
                    raise Trouble(
                        "The browser keeps crashing. Wait a few seconds and open another page."
                    ) from None
                try:
                    lost = B.bring_back(why)
                    why = None
                except Crashed as again:
                    why = again
                except (Gone, OSError) as again:
                    why = Gone(str(again))
                except (Busy, Asking):
                    why = None
            B.deadline = max(B.deadline, time.monotonic() + 8)
            if op == "open" or op in LOOKS:
                continue
            if op == "tab_switch":  # the tab that was chosen, alive again
                return B.strip()
            if req.get("sent"):
                if not lost:  # the step closed its own tab, like a finished sign-in popup
                    return after(req, 5)
                raise Trouble(
                    "This happened during the step: it may or may not have gone through. Read "
                    "the page and find out before you try it again."
                ) from None
            raise Trouble(f"The step was not done. {LOOK_AGAIN}") from None


def rpc() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = None
        try:
            req = json.loads(line)
            answer = {"id": req.get("id"), "ok": True, **run(req), "notes": B.notes}
        except Exception as exc:  # one answer per request, always
            words = str(exc) if isinstance(exc, Trouble) else f"{type(exc).__name__}: {exc}"
            answer = {
                "id": req.get("id") if isinstance(req, dict) else None,
                "ok": False,
                "error": words,
                "notes": B.notes,
            }
        sys.stdout.write(json.dumps(answer) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "rpc"
    if mode == "serve":
        serve()
    else:
        rpc()
