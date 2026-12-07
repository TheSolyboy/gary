"""Inside Gary's computer: keeps Chromium running, and answers Gary's daemon.

    computerd.py serve   the container's main process (started by entrypoint.sh as `gary`)
    computerd.py rpc     one JSON request per line on stdin, one answer per line on stdout;
                         Gary runs it with `docker exec -i -u 1000`

Chromium runs headless and listens for the DevTools protocol on the container's own loopback
only. Standard library plus python3-websocket. Never prints a value it was asked to fill.
"""

import base64
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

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
        proc = chromium()
        proc.wait()
        time.sleep(1)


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


class Browser:
    """One DevTools connection, to the tab that is shown. A tab a page opens (a link with
    target=_blank, a sign-in popup) is followed; a tab that closes falls back to another."""

    def __init__(self) -> None:
        self.ws = None
        self.next_id = 0
        self.target = ""  # the id of the tab that is shown
        self.known: set[str] = set()  # tabs seen so far; one not in here is new
        self.order: list[str] = []  # the tabs in the order they opened, for the strip

    def _targets(self) -> list:
        with urllib.request.urlopen(f"{CDP}/json/list", timeout=5) as r:
            return json.load(r)

    def pages(self) -> list:
        return [t for t in self._targets() if t.get("type") == "page"]

    def connect(self, target: str = "") -> None:
        for _ in range(100):
            try:
                pages = self.pages()
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("the browser did not start")
        if not pages:
            pages = [self._new("about:blank")]
        if not self.known:
            self.known = {t["id"] for t in pages}
        chosen = next((t for t in pages if t["id"] == (target or self.target)), pages[0])
        if self.ws is not None:
            try:
                self.ws.close()
            except Exception:
                pass
        self.ws = websocket.create_connection(chosen["webSocketDebuggerUrl"], timeout=30)
        self.target = chosen["id"]
        self.known.add(chosen["id"])
        self._call("Page.enable")
        self._call("Runtime.enable")
        self._call("Page.addScriptToEvaluateOnNewDocument", {"source": NO_PASSKEYS})
        self._call("Runtime.evaluate", {"expression": NO_PASSKEYS})
        self._call(
            "Emulation.setDeviceMetricsOverride",
            {"width": WIDTH, "height": HEIGHT, "deviceScaleFactor": 1, "mobile": False},
        )
        try:
            self._call("Page.bringToFront")
        except RuntimeError:
            pass

    def _new(self, url: str) -> dict:
        req = urllib.request.Request(
            f"{CDP}/json/new?{urllib.parse.quote(url, safe=':/?&=#%')}", method="PUT"
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.load(r)

    def _call(self, method: str, params: dict | None = None) -> dict:
        self.next_id += 1
        wanted = self.next_id
        self.ws.send(json.dumps({"id": wanted, "method": method, "params": params or {}}))
        while True:
            message = json.loads(self.ws.recv())
            if message.get("id") == wanted:
                if "error" in message:
                    raise RuntimeError(message["error"].get("message", "DevTools error"))
                return message.get("result", {})

    def call(self, method: str, params: dict | None = None) -> dict:
        if self.ws is None:
            self.connect()
        try:
            return self._call(method, params)
        except (websocket.WebSocketException, OSError):
            # the tab went away (a popup that closed itself): show another and try once more
            self.ws = None
            self.connect()
            return self._call(method, params)

    # tabs -----------------------------------------------------------------------------------

    def follow(self) -> None:
        """Show a tab a page has just opened, the newest one."""
        try:
            pages = self.pages()
        except OSError:
            return
        if not self.known:
            self.known = {t["id"] for t in pages}
            return
        fresh = [t for t in pages if t["id"] not in self.known]
        self.known = {t["id"] for t in pages} | {self.target}
        if fresh:
            self.connect(fresh[0]["id"])  # /json/list puts the newest first
        elif self.target not in {t["id"] for t in pages}:
            self.ws = None
            self.connect()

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
        tab = self._new(url or "about:blank")
        self.known.add(tab["id"])
        self.connect(tab["id"])
        self.wait_loaded()

    def close_tab(self, target: str) -> None:
        pages = self.pages()
        if target not in {t["id"] for t in pages}:
            raise RuntimeError("that tab is gone")
        if len(pages) == 1:  # the last tab: a blank one takes its place, the browser stays
            self.known.add(self._new("about:blank")["id"])
        with urllib.request.urlopen(f"{CDP}/json/close/{target}", timeout=5):
            pass
        self.known.discard(target)
        if target == self.target:
            self.ws = None
            time.sleep(0.2)
            rest = [t for t in self.pages() if t["id"] != target]
            self.connect(rest[0]["id"] if rest else "")

    def js(self, expression: str):
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
        )
        if result.get("exceptionDetails"):
            raise RuntimeError("script failed in the page")
        return result.get("result", {}).get("value")

    def wait_loaded(self, seconds: float = 15.0) -> None:
        end = time.time() + seconds
        while time.time() < end:
            try:
                if self.js("document.readyState") == "complete":
                    return
            except RuntimeError:
                pass
            time.sleep(0.15)


B = Browser()

# Element refs: the page snapshot marks interactive elements with data-gary-ref, so the model
# can name them and Gary can find their boxes.
SNAPSHOT = r"""
(() => {
  let n = 0;
  const lines = [];
  const seen = new Set();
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
        else n = Math.max(n, +el.dataset.garyRef);
        const tag = el.tagName.toLowerCase();
        const type = el.getAttribute("type") || "";
        const filled = el.dataset.garyFilled ? " [filled from Vault]" : el.dataset.garyOwner ? " [typed by the owner]" : "";
        let value = "";
        if ((tag === "input" || tag === "textarea") && type !== "password" && !el.dataset.garyFilled && !el.dataset.garyOwner)
          value = el.value ? ` value="${el.value.slice(0, 60)}"` : "";
        lines.push(`[${el.dataset.garyRef}] ${tag}${type ? ":" + type : ""} "${name(el)}"${value}${filled}`);
        seen.add(el);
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
  return { url: location.href, origin: location.origin, title: document.title, text: lines.join("\n").slice(0, 20000) };
})()
"""

DESCRIBE = r"""
((x, y, ref) => {
  let el = ref === "__focus__" ? (document.activeElement === document.body ? null : document.activeElement)
    : ref ? document.querySelector(`[data-gary-ref="${ref}"]`) : document.elementFromPoint(x, y);
  if (!el) return null;
  const target = el.closest("a[href],button,input,select,textarea,[role=button],[role=link],[onclick],summary,label,option") || el;
  const r = target.getBoundingClientRect();
  const form = target.form || target.closest("form");
  const tag = target.tagName.toLowerCase();
  const type = (target.getAttribute("type") || (tag === "button" ? "submit" : "")).toLowerCase();
  const isField = ["input", "textarea", "select"].includes(tag) && !["submit", "button", "image"].includes(type);
  const name = (target.getAttribute("aria-label") || (isField ? (target.labels && target.labels[0] ? target.labels[0].innerText : target.getAttribute("placeholder") || target.getAttribute("name")) : (target.innerText || target.value)) || target.getAttribute("alt") || target.getAttribute("title") || "").trim().replace(/\s+/g, " ").slice(0, 120);
  const cardOnPage = !!document.querySelector('input[autocomplete^="cc-"],input[name*="card" i],input[name*="cvc" i],input[name*="cvv" i]');
  return {
    tag, type, name, role: target.getAttribute("role") || "",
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
MODS = {"alt": 1, "ctrl": 2, "control": 2, "meta": 4, "cmd": 4, "shift": 8}


def mouse(kind: str, x: float, y: float, button: str = "none", count: int = 0) -> None:
    B.call(
        "Input.dispatchMouseEvent",
        {"type": kind, "x": x, "y": y, "button": button, "clickCount": count},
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


def handle(req: dict) -> dict:
    op = req.get("op")
    if op == "ping":
        return {"ok": True}
    if op == "screenshot":
        fmt = req.get("format", "png")
        params = {"format": fmt}
        if fmt == "jpeg":
            params["quality"] = int(req.get("quality", 60))
        data = B.call("Page.captureScreenshot", params)["data"]
        return {"data": data, "width": WIDTH, "height": HEIGHT}
    if op == "open":
        B.call("Page.navigate", {"url": req["url"]})
        B.wait_loaded()
        return {"url": B.js("location.href"), "title": B.js("document.title")}
    if op == "page":
        return B.js(SNAPSHOT)
    if op == "describe":
        return {
            "target": B.js(
                f"{DESCRIBE}({float(req.get('x', 0))}, {float(req.get('y', 0))}, "
                f"{json.dumps(str(req.get('ref') or ''))})"
            )
        }
    if op == "click":
        x, y = float(req["x"]), float(req["y"])
        button = req.get("button", "left")
        count = int(req.get("count", 1))
        mouse("mouseMoved", x, y)
        for n in range(1, count + 1):
            mouse("mousePressed", x, y, button, n)
            mouse("mouseReleased", x, y, button, n)
        time.sleep(0.3)
        B.follow()
        B.wait_loaded(8)
        return {"url": B.js("location.href")}
    if op == "move":
        mouse("mouseMoved", float(req["x"]), float(req["y"]))
        return {}
    if op == "drag":
        x1, y1, x2, y2 = (float(req[k]) for k in ("x", "y", "x2", "y2"))
        mouse("mouseMoved", x1, y1)
        mouse("mousePressed", x1, y1, "left", 1)
        for i in range(1, 11):
            mouse("mouseMoved", x1 + (x2 - x1) * i / 10, y1 + (y2 - y1) * i / 10, "left")
        mouse("mouseReleased", x2, y2, "left", 1)
        return {}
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
        )
        time.sleep(0.2)
        return {}
    if op == "type":
        B.call("Input.insertText", {"text": str(req["text"])})
        return {}
    if op == "key":
        combo = str(req["combo"])
        key(combo)
        if combo.lower().replace(" ", "").split("+")[-1] in ("enter", "space"):
            # Enter may submit or open something; other keys edit text and need no wait
            time.sleep(0.3)
            B.follow()
            B.wait_loaded(8)
        return {"url": B.js("location.href")}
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
        B.wait_loaded(8)
        return {"url": B.js("location.href")}
    if op == "close_browser":
        # a clean exit, so the cookie store is written out and sign-ins survive the stop
        with open(STOPPING, "w"):
            pass
        with urllib.request.urlopen(f"{CDP}/json/version", timeout=5) as r:
            url = json.load(r)["webSocketDebuggerUrl"]
        ws = websocket.create_connection(url, timeout=10)
        ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
        end = time.time() + 8
        while time.time() < end:
            if subprocess.run(["pgrep", "-x", "chromium"], capture_output=True).returncode != 0:
                return {"closed": True}
            time.sleep(0.2)
        return {"closed": False}
    if op == "tabs":
        return {"tabs": B.tabs(), "url": B.js("location.href")}
    if op == "tab_switch":
        B.switch(str(req["tab"]))
        return {"tabs": B.tabs(), "url": B.js("location.href")}
    if op == "tab_new":
        B.new_tab(str(req.get("url") or "about:blank"))
        return {"tabs": B.tabs(), "url": B.js("location.href")}
    if op == "tab_close":
        B.close_tab(str(req["tab"]))
        return {"tabs": B.tabs(), "url": B.js("location.href")}
    if op == "fill":
        boxes = []
        for field in req.get("fields", []):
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


def rpc() -> None:
    lock = threading.Lock()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            with lock:
                answer = {"id": req.get("id"), "ok": True, **handle(req)}
        except Exception as exc:  # one answer per request, always
            B.ws = None  # reconnect next time (the page may have crashed)
            answer = {
                "id": req.get("id") if isinstance(req, dict) else None,
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
        sys.stdout.write(json.dumps(answer) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "rpc"
    if mode == "serve":
        serve()
    else:
        rpc()
