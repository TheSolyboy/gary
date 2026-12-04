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
import urllib.request

import websocket  # python3-websocket

CDP = "http://127.0.0.1:9222"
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
    while True:  # keep the browser up; a crash is restarted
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


class Browser:
    def __init__(self) -> None:
        self.ws = None
        self.next_id = 0

    def _targets(self) -> list:
        with urllib.request.urlopen(f"{CDP}/json/list", timeout=5) as r:
            return json.load(r)

    def connect(self) -> None:
        for _ in range(100):
            try:
                pages = [t for t in self._targets() if t.get("type") == "page"]
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("the browser did not start")
        if not pages:
            req = urllib.request.Request(f"{CDP}/json/new?about:blank", method="PUT")
            with urllib.request.urlopen(req, timeout=5) as r:
                pages = [json.load(r)]
        self.ws = websocket.create_connection(pages[0]["webSocketDebuggerUrl"], timeout=30)
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": WIDTH, "height": HEIGHT, "deviceScaleFactor": 1, "mobile": False},
        )

    def call(self, method: str, params: dict | None = None) -> dict:
        if self.ws is None:
            self.connect()
        self.next_id += 1
        wanted = self.next_id
        self.ws.send(json.dumps({"id": wanted, "method": method, "params": params or {}}))
        while True:
            message = json.loads(self.ws.recv())
            if message.get("id") == wanted:
                if "error" in message:
                    raise RuntimeError(message["error"].get("message", "DevTools error"))
                return message.get("result", {})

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
((ref, field, value, want) => {
  // the origin the values are meant for, compared in the same script that types them
  if (want && location.origin !== want) return { moved: location.origin };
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

# where the fields the Vault filled and the owner typed into are right now (viewport boxes)
MASKS = r"""
(() => [...document.querySelectorAll("[data-gary-filled],[data-gary-owner]")].map((el) => {
  const r = el.getBoundingClientRect();
  return [r.left, r.top, r.width, r.height];
}).filter((b) => b[2] > 0 && b[3] > 0))()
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
        # the boxes to paint over come with the capture: read just before and just after it,
        # so a page that scrolled or changed in between is covered in both places
        masks = B.js(MASKS) or []
        data = B.call("Page.captureScreenshot", params)["data"]
        masks += [box for box in B.js(MASKS) or [] if box not in masks]
        return {"data": data, "width": WIDTH, "height": HEIGHT, "masks": masks}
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
        key(str(req["combo"]))
        time.sleep(0.3)
        B.wait_loaded(8)
        return {"url": B.js("location.href")}
    if op == "fill":
        boxes = []
        want = str(req.get("origin") or "")
        origin = ""
        for field in req.get("fields", []):
            got = B.js(
                f"{FILL}({json.dumps(str(field.get('ref') or ''))}, "
                f"{json.dumps(str(field.get('field') or ''))}, {json.dumps(str(field['value']))}, "
                f"{json.dumps(want)})"
            )
            if got is None:
                if field.get("optional"):
                    continue
                name = field.get("field") or field.get("ref")
                return {"error": f"no {name} field on the page", "boxes": boxes}
            if got.get("moved"):
                return {
                    "error": f"the page changed to {got['moved']} before the field was filled",
                    "origin": got["moved"],
                    "boxes": boxes,
                }
            boxes.append(got["box"])
            origin = got.get("origin") or origin
        return {"boxes": boxes, "origin": origin}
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
