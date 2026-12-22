"""The control process inside Gary's computer (scripts/computer/computerd.py), against a made-up
browser and a made-up clock: a page or a browser that dies, hangs or asks something ends no step
later than it should, comes back by itself, and is told in words. The same things against a real
Chromium are in test_computer.py (they need Docker and the image)."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "computer" / "computerd.py"


class Clock:
    """time, but waiting costs nothing."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    time = monotonic

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class WebSocketError(Exception):
    pass


class WebSocketTimeout(WebSocketError):
    pass


class Tab:
    def __init__(self, tab_id: str, url: str = "about:blank") -> None:
        self.id, self.url = tab_id, url
        self.state = "ok"  # ok | dead | stuck (a script without end) | asking
        self.doc = 0
        self.lines = ["Hello"]
        self.sockets: list[Socket] = []

    def tell(self, method: str, **params: Any) -> None:
        for s in self.sockets:
            s.queue.append({"method": method, "params": params})


class Chrome:
    """As much of a browser as computerd.py asks for. ``pages`` says what an address does."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.run = 1
        self.up = True
        self.back_at = 0.0
        self.tabs: list[Tab] = [Tab("T1")]
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.pages: dict[str, Callable[[Tab], str | None]] = {}
        self.on_click: Callable[[Tab], None] = lambda tab: None
        self.cookies: list[dict[str, Any]] = []
        self.count = 1

    # what happens to it

    def kill_page(self, tab: Tab | None = None) -> None:
        tab = tab or self.tabs[0]
        tab.state = "dead"
        tab.tell("Inspector.targetCrashed")

    def kill(self) -> None:
        """The whole browser dies, and ``serve`` starts another a second later."""
        for tab in self.tabs:
            for s in tab.sockets:
                s.closed = True
        self.run += 1
        self.count += 1
        self.tabs = [Tab(f"T{self.count}")]
        self.cookies = [c for c in self.cookies if not c["session"]]
        self.back_at = self.clock.now + 1

    # what computerd.py does with it

    def http(self, path: str, method: str = "GET", timeout: float = 4) -> str:
        if self.clock.now < self.back_at:
            raise ConnectionRefusedError
        if not self.up:
            self.clock.sleep(timeout)
            raise TimeoutError
        if path == "/json/version":
            return json.dumps({"webSocketDebuggerUrl": f"ws://browser/{self.run}"})
        if path == "/json/list":
            return json.dumps(
                [
                    {"id": t.id, "type": "page", "url": t.url, "webSocketDebuggerUrl": t.id}
                    for t in self.tabs
                ]
            )
        if path.startswith("/json/new"):
            self.count += 1
            self.tabs.insert(0, Tab(f"T{self.count}"))
            return json.dumps({"id": self.tabs[0].id})
        if path.startswith("/json/close/"):
            self.tabs = [t for t in self.tabs if t.id != path.rsplit("/", 1)[1]]
            return ""
        raise AssertionError(path)

    def connect(self, tab_id: str, timeout: float = 0) -> Socket:
        tab = next(t for t in self.tabs if t.id == tab_id)
        socket = Socket(self, tab)
        tab.sockets.append(socket)
        return socket


class Socket:
    def __init__(self, chrome: Chrome, tab: Tab) -> None:
        self.chrome, self.tab = chrome, tab
        self.queue: list[dict[str, Any]] = []
        self.closed = False
        self.wait = 0.0

    def settimeout(self, seconds: float) -> None:
        self.wait = seconds

    def close(self, timeout: float = 0) -> None:
        self.closed = True
        if self in self.tab.sockets:
            self.tab.sockets.remove(self)

    def recv(self) -> str:
        if self.closed:
            raise WebSocketError("closed")
        if self.queue:
            return json.dumps(self.queue.pop(0))
        self.chrome.clock.sleep(self.wait)
        raise WebSocketTimeout

    def send(self, raw: str) -> None:
        if self.closed:
            raise WebSocketError("closed")
        message = json.loads(raw)
        method, params, tab = message["method"], message["params"], self.tab
        self.chrome.sent.append((method, params))
        if method == "Runtime.terminateExecution" and tab.state == "stuck":
            tab.state = "ok"
        if method == "Page.handleJavaScriptDialog":
            tab.state = "ok"
            tab.tell("Page.javascriptDialogClosed")
        if tab.state == "dead" and method == "Inspector.enable":
            self.queue.append({"method": "Inspector.targetCrashed", "params": {}})
        if tab.state != "ok" or not self.chrome.up:
            return  # no answer, ever
        result = self.answer(method, params)
        if result is not None:
            self.queue.append({"id": message["id"], "result": result})

    def answer(self, method: str, params: dict[str, Any]) -> dict[str, Any] | None:
        tab, chrome = self.tab, self.chrome
        if method == "Page.navigate":
            act = chrome.pages.get(params["url"], lambda t: "")
            said = act(tab)
            if said is None:
                return None  # a server that never answers
            if said:
                return {"errorText": said, "loaderId": "L"}
            tab.url, tab.doc = params["url"], tab.doc + 1
            tab.tell("Page.frameNavigated", frame={"url": tab.url})
            tab.tell("Page.domContentEventFired")
            tab.tell("Page.loadEventFired")
            return {"loaderId": "L"}
        if method == "Input.dispatchMouseEvent":
            if params["type"] == "mousePressed":
                chrome.on_click(tab)
            return {} if tab.state == "ok" else None
        if method == "Page.captureScreenshot":
            return {"data": "cGljdHVyZQ=="}
        if method == "Network.getAllCookies":
            return {"cookies": [dict(c) for c in chrome.cookies]}
        if method == "Network.setCookie":
            chrome.cookies.append({"domain": "shop.example.com", "session": True, **params})
            return {"success": True}
        if method == "Target.getTargets":
            return {"targetInfos": []}
        if method == "Runtime.evaluate":
            return {"result": {"value": self.value(params["expression"])}}
        return {}

    def value(self, js: str) -> Any:
        tab = self.tab
        if "document.readyState" in js:
            return ["complete", tab.url]
        if "const walk" in js:
            text = "\n".join(tab.lines)
            return {
                "url": tab.url,
                "origin": tab.url,
                "title": "A page",
                "text": text,
                "doc": f"{tab.id}/{tab.doc}",
            }
        if "data-gary-filled" in js and "boxes" in js:
            return {"url": tab.url, "boxes": []}
        if "elementFromPoint" in js:
            return {"tag": "button", "name": "Next", "cx": 5, "cy": 5}
        if js.startswith("({url: location.href, title"):
            return {"url": tab.url, "title": "A page"}
        if js == "location.href":
            return tab.url
        return 1


@pytest.fixture
def box(monkeypatch):
    """(computerd's run(), the made-up browser, the clock)"""
    clock = Clock()
    chrome = Chrome(clock)
    fake = types.ModuleType("websocket")
    fake.WebSocketException = WebSocketError  # type: ignore[attr-defined]
    fake.WebSocketTimeoutException = WebSocketTimeout  # type: ignore[attr-defined]
    fake.create_connection = chrome.connect  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "websocket", fake)
    spec = importlib.util.spec_from_file_location("computerd_under_test", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(module, "memory_used", lambda: 0.1)
    monkeypatch.setattr(module.B, "_http", chrome.http)

    def end_browser(*args: Any, **kwargs: Any) -> None:  # pkill of a frozen one
        chrome.up = True
        chrome.kill()

    monkeypatch.setattr(module.subprocess, "run", end_browser)
    return module, chrome, clock


SHOP = "https://shop.example.com/"


def ask(box: Any, **req: Any) -> tuple[dict[str, Any], float]:
    module, chrome, clock = box
    began = clock.now
    answer = module.run(req)
    return {**answer, "notes": list(module.B.notes)}, clock.now - began


def trouble(box: Any, **req: Any) -> tuple[str, float]:
    module, chrome, clock = box
    began = clock.now
    with pytest.raises(module.Trouble) as caught:
        module.run(req)
    return " ".join([*module.B.notes, str(caught.value)]), clock.now - began


def navigations(chrome: Chrome) -> list[str]:
    return [p["url"] for m, p in chrome.sent if m == "Page.navigate"]


def test_opening_a_page_gives_its_text_and_a_click_only_what_is_new(box):
    module, chrome, clock = box
    got, spent = ask(box, op="open", url=SHOP, report=True)
    assert got["new_page"] and got["text"] == "Hello" and spent < 2
    chrome.on_click = lambda tab: tab.lines.append("Hello again")
    got, spent = ask(box, op="click", x=5, y=5, report=True)
    assert not got["new_page"] and got["text"] == "Hello again" and spent < 2


def test_a_page_that_died_is_opened_again_by_the_next_look(box):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    chrome.kill_page()
    got, spent = ask(box, op="page")
    assert got["text"] == "Hello" and got["url"] == SHOP and spent < 5
    assert "The page crashed" in got["notes"][0] and "opened again" in got["notes"][0]
    assert len(chrome.tabs) == 1  # the dead tab is gone


def test_a_page_that_dies_under_a_click_is_never_clicked_twice(box):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    clicks: list[str] = []

    def die(tab: Tab) -> None:
        clicks.append(tab.id)
        chrome.kill_page(tab)

    chrome.on_click = die
    words, spent = trouble(box, op="click", x=5, y=5, report=True)
    assert "may or may not have gone through" in words and "The page crashed" in words
    assert len(clicks) == 1 and spent < 8


def test_a_click_after_a_crash_does_nothing_and_says_so(box):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    chrome.kill_page()
    chrome.on_click = lambda tab: pytest.fail("clicked on a page nobody has read")
    words, _ = trouble(box, op="click", x=5, y=5)
    assert "The step was not done" in words


def test_a_page_that_keeps_crashing_is_left_alone(box):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    for _ in range(2):
        chrome.kill_page()
        ask(box, op="page")
    before = len(navigations(chrome))
    chrome.kill_page()
    got, _ = ask(box, op="page")
    assert len(navigations(chrome)) == before and got["url"] == "about:blank"
    assert "not opened again" in got["notes"][0] and "web_fetch" in got["notes"][0]


def test_a_page_that_dies_while_it_opens_is_tried_twice_and_then_explained(box):
    module, chrome, clock = box

    def die(tab: Tab) -> None:
        chrome.kill_page(tab)

    chrome.pages[SHOP] = die
    words, spent = trouble(box, op="open", url=SHOP)
    assert "twice while loading" in words and "more memory" in words
    assert navigations(chrome) == [SHOP, SHOP] and spent < 10
    got, _ = ask(box, op="open", url="https://other.example.com/", report=True)
    assert got["text"] == "Hello"  # the next address works


def test_a_browser_that_died_comes_back_with_its_page_and_its_sign_ins(box):
    module, chrome, clock = box
    chrome.cookies = [
        {
            "name": "sid",
            "value": "made-up-session",
            "domain": "shop.example.com",
            "path": "/",
            "secure": True,
            "session": True,
            "expires": -1,
        }
    ]
    ask(box, op="open", url=SHOP)
    chrome.kill()
    got, spent = ask(box, op="page")
    assert got["url"] == SHOP and spent < 6
    assert "The browser crashed and was started again" in got["notes"][0]
    assert "Sign-ins are kept" in got["notes"][0]
    assert [c["name"] for c in chrome.cookies] == ["sid"]
    put = next(p for m, p in chrome.sent if m == "Network.setCookie")
    # for exactly this host, as it was: with a domain it would be sent to its subdomains too
    assert "domain" not in put and put["url"] == SHOP and "expires" not in put
    assert "made-up-session" not in json.dumps(got)


def test_a_frozen_browser_is_ended_and_started_again(box):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    chrome.up = False
    got, spent = ask(box, op="page")
    assert got["url"] == SHOP and spent < 20
    assert "started again" in got["notes"][0]


def test_a_script_without_end_is_stopped_so_the_page_can_be_read(box):
    module, chrome, clock = box

    def stick(tab: Tab) -> str:
        tab.state = "stuck"
        return ""

    ask(box, op="open", url=SHOP)
    chrome.tabs[0].state = "stuck"
    got, spent = ask(box, op="page")
    assert got["text"] == "Hello" and spent < 10
    assert "was stopped" in got["notes"][0]
    chrome.tabs[0].state = "stuck"
    got, spent = ask(box, op="open", url="https://other.example.com/", report=True)
    assert got["text"] == "Hello" and spent < 5  # a stuck page isn't in the way of the next


def test_the_live_view_skips_a_busy_page_and_leaves_its_script_alone(box):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    chrome.tabs[0].state = "stuck"
    words, spent = trouble(box, op="screenshot", format="jpeg", quick=True)
    assert "busy" in words and spent < 2
    got, spent = ask(box, op="tabs")
    assert got["url"] == SHOP and spent < 1
    assert not any(m == "Runtime.terminateExecution" for m, _ in chrome.sent)


def test_a_server_that_never_answers_ends_after_12_seconds(box):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    chrome.pages["https://dead.example.com/"] = lambda tab: None
    got, spent = ask(box, op="open", url="https://dead.example.com/", report=True)
    assert got["failed"] and 11 < spent < 14
    assert "hasn't answered in 12 seconds" in got["notes"][0]
    got, spent = ask(box, op="page")
    assert got["url"] == SHOP and spent < 1  # and the tool isn't stuck after it


def test_an_address_that_does_not_load_says_why(box):
    module, chrome, clock = box
    chrome.pages[SHOP] = lambda tab: "net::ERR_NAME_NOT_RESOLVED"
    got, _ = ask(box, op="open", url=SHOP)
    assert got["failed"] and "ERR_NAME_NOT_RESOLVED" in got["notes"][0]


def asks(tab: Tab, kind: str, words: str) -> None:
    tab.state = "asking"
    tab.tell("Page.javascriptDialogOpening", type=kind, message=words)


def test_a_message_box_is_closed_and_told(box):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    asks(chrome.tabs[0], "alert", "Welcome")
    got, spent = ask(box, op="page")
    assert got["text"] == "Hello" and spent < 1
    assert got["notes"] == ['The page showed a message, now closed: "Welcome"']


@pytest.mark.parametrize(("combo", "accept"), [("Enter", True), ("Escape", False)])
def test_a_question_from_the_page_waits_for_an_answer(box, combo, accept):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    chrome.on_click = lambda tab: asks(tab, "confirm", "Remove the paddle?")
    got, spent = ask(box, op="click", x=5, y=5, report=True)
    assert got["asking"] and "Remove the paddle?" in got["notes"][0] and spent < 1
    words, spent = trouble(box, op="screenshot")
    assert "key Enter for OK or key Escape for Cancel" in words and spent < 1
    # what a key would answer is described like any other control, so it can be checked
    target = ask(box, op="describe", ref="__focus__")[0]["target"]
    assert target["tag"] == "dialog" and target["name"] == "Remove the paddle?"
    ask(box, op="key", combo=combo, report=True)
    answers = [p for m, p in chrome.sent if m == "Page.handleJavaScriptDialog"]
    assert [a["accept"] for a in answers] == [accept]


def test_a_checked_step_is_not_done_on_something_else(box):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    chrome.on_click = lambda tab: pytest.fail("clicked on something nobody checked")
    words, _ = trouble(box, op="click", x=5, y=5, expect={"tag": "button", "name": "Pay 450 NOK"})
    assert "nothing was clicked" in words


def test_background_tabs_are_closed_before_memory_runs_out(box, monkeypatch):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP)
    for n in range(3):
        ask(box, op="tab_new", url=f"https://tab{n}.example.com/")
    monkeypatch.setattr(module, "memory_used", lambda: 0.3 + 0.15 * len(chrome.tabs))
    got, _ = ask(box, op="page")
    assert got["url"] == "https://tab2.example.com/"  # the one that is shown stays
    assert [t.url for t in chrome.tabs] == [
        "https://tab2.example.com/",
        "https://tab1.example.com/",
    ]
    assert "Memory was nearly full" in got["notes"][0] and SHOP in got["notes"][0]


def test_a_wait_ends_when_the_text_is_there(box):
    module, chrome, clock = box
    ask(box, op="open", url=SHOP, report=True)
    tab = chrome.tabs[0]
    began = clock.now
    real = clock.sleep

    def sleep(seconds: float) -> None:
        real(seconds)
        if clock.now - began > 2 and len(tab.lines) == 1:
            tab.lines.append("Three trips found")

    clock.sleep = sleep  # type: ignore[method-assign]
    got, spent = ask(box, op="wait", seconds=20, text="trips FOUND")
    assert got["found"] and got["text"] == "Three trips found" and 2 < spent < 4
    got, spent = ask(box, op="wait", seconds=3, text="not there")
    assert not got["found"] and 3 <= spent < 5


def test_every_request_gets_one_answer(box, monkeypatch):
    module, chrome, clock = box
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdin", io.StringIO('nonsense\n{"op": "ping", "id": 2}\n'))
    monkeypatch.setattr(sys, "stdout", out)
    module.rpc()
    first, second = (json.loads(line) for line in out.getvalue().splitlines())
    assert not first["ok"] and second == {"id": 2, "ok": True, "notes": []}
