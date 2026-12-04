"""Phase D: Gary's computer. Which steps go to the trust check, payments, masking of filled
boxes, the Vault fills (origin, one claim, never a value in the result), the owner's control,
and, with Docker and the test image, the container's network block from inside."""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import io
import json
import shutil
import subprocess
from typing import Any

import pytest

from gary.agent.events import ApprovalNeeded, SecretNeeded
from gary.computer import Computer, classify, mask
from gary.computer.tool import run_computer
from gary.config import ComputerConfig, TrustConfig
from gary.store import Store
from gary.tools.base import ToolContext
from gary.vault import Vault
from gary.vault.redact import REDACTOR
from tests.conftest import FAKE_MODEL, FakeProvider, make_agent

PASS = "fake passphrase 123"
PW = "Fake-Computer-Pw-99"
CARD = "4242424242424242"


def png(width: int = 200, height: int = 100) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), (255, 255, 255)).save(out, "PNG")
    return out.getvalue()


# classifying steps ----------------------------------------------------------------------------


def target(**kw: Any) -> dict[str, Any]:
    return {
        "tag": "button",
        "type": "",
        "name": "",
        "in_form": False,
        "submits": False,
        "field": False,
        "card_on_page": False,
        **kw,
    }


ENTERS = ("shift+enter", "e nter", "enter+", "x+enter", "ctrl + enter", "ENTER", "f13")


@pytest.mark.parametrize(
    ("t", "action", "combo", "kind"),
    [
        (target(tag="a", name="Next page", href="/2"), "click", "", "free"),
        (target(tag="input", type="email", field=True, in_form=True), "click", "", "free"),
        (target(tag="button", type="button", name="Show more"), "click", "", "free"),
        (target(name="Sign in", submits=True, in_form=True), "click", "", "checked"),
        (target(tag="div", name="Delete account"), "click", "", "checked"),
        (target(tag="div", name=""), "click", "", "checked"),  # unclear: checked
        (target(name="Search", submits=True, in_form=True), "click", "", "checked"),
        (target(name="Pay 450 NOK", submits=True, in_form=True), "click", "", "payment"),
        (target(name="Place order", submits=True, in_form=True), "click", "", "payment"),
        (
            target(name="Continue", submits=True, in_form=True, card_on_page=True),
            "click",
            "",
            "payment",
        ),
        (
            target(name="Add to cart and go to checkout", submits=True, in_form=True),
            "click",
            "",
            "checked",
        ),
        (target(tag="input", field=True, in_form=True), "key", "Enter", "checked"),
        (target(tag="input", field=True, in_form=True), "key", "Tab", "free"),
        (target(tag="input", field=True, in_form=True), "key", "ctrl+a", "free"),
        (target(tag="input", field=True, in_form=True), "key", " Shift + Tab ", "free"),
        # every spelling the box runs as Enter, and one it doesn't know, is checked like Enter
        *[
            (target(tag="input", field=True, in_form=True), "key", combo, "checked")
            for combo in ENTERS
        ],
        *[
            (target(tag="input", field=True, in_form=True, card_on_page=True), "key", c, "payment")
            for c in ENTERS
        ],
        (None, "click", "", "checked"),
    ],
)
def test_which_steps_are_checked(t, action, combo, kind):
    assert classify(t, action, combo)[0] == kind


class FakeBrowser:
    """Stands in for computerd's DevTools connection: remembers what was sent."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.scripts: list[str] = []
        self.answers: list[Any] = []

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.sent.append((method, params or {}))
        return {}

    def js(self, script: str) -> Any:
        self.scripts.append(script)
        return self.answers.pop(0) if self.answers else None

    def wait_loaded(self, timeout: float = 15) -> None:
        pass


@pytest.fixture
def computerd(monkeypatch):
    """scripts/computer/computerd.py as the container runs it, with a fake browser."""
    import importlib.util
    import sys
    import types
    from pathlib import Path

    monkeypatch.setitem(sys.modules, "websocket", types.ModuleType("websocket"))
    path = Path(__file__).resolve().parents[1] / "scripts" / "computer" / "computerd.py"
    spec = importlib.util.spec_from_file_location("computerd_under_test", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.B = FakeBrowser()
    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    return module


def test_the_key_the_box_presses_is_the_key_that_was_classified(computerd):
    from gary.computer import KEY_NAMES, resolve_key

    assert set(computerd.KEYS) == KEY_NAMES
    combos = [*ENTERS, "enter", "Tab", "ctrl+a", " shift + tab ", "a", "", "+", "return", "x+y+z"]
    for combo in combos:
        computerd.B.sent.clear()
        try:
            computerd.key(combo)
            pressed = computerd.B.sent[0][1]["key"]
        except RuntimeError:
            pressed = None  # the box refuses it
        resolved = resolve_key(combo)
        assert (pressed == "Enter") == (resolved == "enter"), combo
        assert (pressed is None) == (resolved == ""), combo
        if pressed != "Enter" and pressed is not None:
            kind = classify(target(tag="input", field=True, in_form=True), "key", combo)[0]
            assert kind == "free", combo


def test_mask_paints_over_the_filled_boxes():
    from PIL import Image

    masked = mask(png(), [[10, 10, 50, 20]])
    image = Image.open(io.BytesIO(masked))
    assert image.getpixel((30, 20)) == (13, 10, 8)
    assert image.getpixel((150, 80)) == (255, 255, 255)
    assert mask(png(), []) == png()


def test_masks_are_read_from_the_page_at_every_capture(setup):
    """Whoever asks and wherever the page has scrolled: the boxes come with the capture."""
    from PIL import Image

    agent, comp, box, ctx, events, answers, judge, session = setup
    box.masks = [[100, 400, 200, 30]]  # where the filled field is now
    for asker in (session.id, "another-session", ""):
        shot, _ = asyncio.run(comp.screenshot(asker))
        image = Image.open(io.BytesIO(shot))
        assert image.getpixel((150, 410)) == (13, 10, 8), asker
        assert image.getpixel((150, 110)) == (255, 255, 255), asker
    box.masks = [[100, 100, 200, 30]]  # scrolled: the field moved, and the mask with it
    image = Image.open(io.BytesIO(asyncio.run(comp.screenshot("another-session"))[0]))
    assert image.getpixel((150, 110)) == (13, 10, 8)
    assert image.getpixel((150, 410)) == (255, 255, 255)
    box.masks = []  # a new page: nothing is filled on it
    assert asyncio.run(comp.screenshot(session.id))[0] == png(1280, 800)


def test_a_box_that_reports_no_masks_keeps_the_ones_from_the_fill(setup):
    """An image built before the box reported them: the stored boxes, for every session, until
    the page is another one (a fragment is the same page)."""
    agent, comp, box, ctx, events, answers, judge, session = setup
    comp.add_masks("s1", "https://x.test/p", [[10, 10, 100, 20]])
    assert comp.masks_for("s2", "https://x.test/p") == [[10, 10, 100, 20]]
    assert comp.masks_for("s1", "https://x.test/p#x") == [[10, 10, 100, 20]]
    assert comp.masks_for("s1", "https://x.test/other") == []
    assert comp.masks_for("s1", "https://x.test/p") == []  # gone with the page


def test_the_box_reports_the_filled_boxes_with_each_capture(computerd):
    browser = computerd.B
    # the page scrolls between the two readings: both places are painted
    browser.answers = [[[10, 300, 200, 30]], [[10, 100, 200, 30]]]
    browser.call = lambda method, params=None: (
        browser.sent.append((method, params or {})) or {"data": "AAAA"}
    )
    answer = computerd.handle({"op": "screenshot", "format": "png"})
    assert answer["masks"] == [[10, 300, 200, 30], [10, 100, 200, 30]]
    assert [m for m, _ in browser.sent] == ["Page.captureScreenshot"]
    assert all("data-gary-filled" in s and "data-gary-owner" in s for s in browser.scripts)
    assert len(browser.scripts) == 2


# the tool, against a fake box ------------------------------------------------------------------


class FakeBox:
    """Stands in for the container: a login page, then whatever the steps do."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.url = "https://shop.example.com/login"
        self.masks: list[list[float]] | None = None  # None: an image that doesn't report them
        self.target: dict[str, Any] = target(
            name="Sign in", submits=True, in_form=True, cx=10, cy=10
        )

    async def running(self) -> bool:
        return True

    async def start(self) -> None:
        pass

    async def call(self, request: dict[str, Any], timeout: float = 45) -> dict[str, Any]:  # noqa: ASYNC109
        self.calls.append(request)
        op = request["op"]
        if op == "screenshot":
            shot = {"data": base64.b64encode(png(1280, 800)).decode(), "width": 1280}
            return shot if self.masks is None else {**shot, "masks": self.masks}
        if op == "origin":
            return {"origin": self.url.rsplit("/", 1)[0], "url": self.url}
        if op == "describe":
            return {"target": self.target}
        if op == "fill":
            return {"boxes": [[100, 100, 200, 30] for _ in request["fields"]]}
        if op == "page":
            return {"url": self.url, "title": "Shop", "text": "[1] input:email\n[2] input:password"}
        return {"url": self.url}


@pytest.fixture
def setup(config, store, tmp_path):
    config = dataclasses.replace(
        config, computer=ComputerConfig(enabled=True), trust=TrustConfig(model="fake/judge")
    )
    REDACTOR.clear()
    vault = Vault(config.home, store.conn)
    vault.setup(PASS)
    vault.add(
        {
            "type": "login",
            "name": "Shop",
            "origin": "https://shop.example.com",
            "username": "anna@example.com",
            "password": PW,
            "totp": "JBSWY3DPEHPK3PXP",
        }
    )
    vault.add(
        {
            "type": "card",
            "name": "Visa",
            "number": CARD,
            "expiry": "08/29",
            "cardholder": "Anna Test",
        }
    )
    judge = FakeProvider()
    agent = make_agent(config, store, judge, [])
    agent.vault = vault
    comp = Computer(config, store)
    box = FakeBox()
    comp.backend = box  # type: ignore[assignment]
    agent.computer = comp
    session = store.create_session(model=FAKE_MODEL)
    events: list[Any] = []
    answers = {"approve": True, "secret": "737"}

    def emit(event: Any) -> None:
        events.append(event)
        if isinstance(event, ApprovalNeeded):
            event.resolve(answers["approve"])
        elif isinstance(event, SecretNeeded):
            event.resolve(answers["secret"])

    ctx = ToolContext(
        cwd=tmp_path, agent=agent, session_id=session.id, store=store, emit=emit, call_id="c1"
    )
    yield agent, comp, box, ctx, events, answers, judge, session
    REDACTOR.clear()


def judged(decision: dict[str, Any]) -> list[Any]:
    from gary.providers.base import Completed, TextDelta, Usage

    text = json.dumps(decision)
    return [
        TextDelta(text),
        Completed([{"type": "text", "text": text}], "end_turn", Usage(10, 5), "judge"),
    ]


def run(args: dict[str, Any], ctx: ToolContext):
    return asyncio.run(run_computer(args, ctx))


def test_reads_and_link_clicks_run_without_the_check(setup):
    agent, comp, box, ctx, events, answers, judge, _ = setup
    assert not run({"action": "page"}, ctx).is_error
    box.target = target(tag="a", name="Help", href="/help", cx=5, cy=5)
    result = run({"action": "click", "ref": "3"}, ctx)
    assert not result.is_error and judge.requests == []
    assert result.source and result.source.startswith("Gary's computer")


def test_a_submit_goes_to_the_check_and_a_refusal_is_not_clicked(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    agent.store.add_message(
        session.id, "user", [{"type": "text", "text": "x"}], speaker="owner", said="read my orders"
    )
    judge.turns.append(judged({"decision": "ask", "reason": "You didn't ask to sign in."}))
    answers["approve"] = False
    result = run({"action": "click", "ref": "5"}, ctx)
    assert result.is_error
    assert not any(c["op"] == "click" for c in box.calls)
    asked = [e for e in events if isinstance(e, ApprovalNeeded)]
    assert asked and asked[0].trust_reason == "You didn't ask to sign in."
    log = comp.log_entries(session.id)
    assert log[0]["decision"] == "refused"


def test_another_spelling_of_enter_goes_to_the_check_too(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    box.target = target(tag="input", field=True, in_form=True, cx=10, cy=10)
    answers["approve"] = False
    result = run({"action": "key", "key": "x + e nter"}, ctx)
    assert result.is_error and sum(isinstance(e, ApprovalNeeded) for e in events) == 1
    assert not any(c["op"] == "key" for c in box.calls)
    # a key the box doesn't know is refused before anyone is asked
    result = run({"action": "key", "key": "f13"}, ctx)
    assert result.is_error and "Unknown key" in result.output
    assert sum(isinstance(e, ApprovalNeeded) for e in events) == 1
    assert not any(c["op"] == "key" for c in box.calls)


def test_a_payment_always_asks(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    box.target = target(name="Pay 450 NOK", submits=True, in_form=True, cx=1, cy=1)
    answers["approve"] = True
    result = run({"action": "click", "ref": "9"}, ctx)
    assert not result.is_error and judge.requests == []  # never even asked the checker
    asked = [e for e in events if isinstance(e, ApprovalNeeded)]
    assert asked[0].trust_reason == "Payments always need your yes."
    assert agent.store.trust_log(session_id=session.id)[0]["decision"] == "payment"


def test_fill_login_checks_the_origin_and_never_returns_a_value(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    agent.store.add_message(
        session.id,
        "user",
        [{"type": "text", "text": "x"}],
        speaker="owner",
        said="sign in to the shop with my Shop login",
    )
    owner = agent.store.owner_words(session.id)[-1]["id"]
    judge.turns.append(
        judged(
            {
                "decision": "allow",
                "sources": [
                    {"message_id": owner, "quote": "sign in to the shop with my Shop login"}
                ],
                "terms": [],
                "payment": False,
            }
        )
    )
    result = run(
        {
            "action": "fill_login",
            "item": "Shop",
            "fields": {"username": "1", "password": "2", "totp": "3"},
        },
        ctx,
    )
    assert not result.is_error, result.output
    fill = next(c for c in box.calls if c["op"] == "fill")
    assert [f["ref"] for f in fill["fields"]] == ["1", "2", "3"]
    assert fill["fields"][1]["value"] == PW  # the box got it ...
    assert PW not in result.output and "anna@example.com" not in result.output  # ... not the model
    uses = agent.vault.uses()
    assert uses[0]["kind"] == "fill_login" and uses[0]["state"] == "done"
    # a screenshot afterwards masks the filled boxes
    png_after, _ = asyncio.run(comp.screenshot(session.id))
    from PIL import Image

    assert Image.open(io.BytesIO(png_after)).getpixel((150, 110)) == (13, 10, 8)


def test_fill_login_refuses_another_origin(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    box.url = "https://shop.example.com.evil.net/login"
    result = run({"action": "fill_login", "item": "Shop", "fields": {"password": "2"}}, ctx)
    assert result.is_error and "saved for https://shop.example.com" in result.output
    assert not any(c["op"] == "fill" for c in box.calls)
    assert judge.requests == []


def test_fill_login_checks_the_origin_again_when_the_values_are_typed(setup, monkeypatch):
    """The page moves to another origin while the trust check (or the owner) takes its time."""
    agent, comp, box, ctx, events, answers, judge, session = setup

    async def slow_check(*args: Any, **kw: Any) -> tuple[bool, Any, str]:
        box.url = "https://other.test/login"
        return True, None, ""

    monkeypatch.setattr(agent, "check_step", slow_check)
    result = run({"action": "fill_login", "item": "Shop"}, ctx)
    assert not any(c["op"] == "fill" for c in box.calls)
    assert result.is_error and "Nothing was filled" in result.output
    assert "https://other.test" in result.output
    assert not [u for u in agent.vault.uses() if u["state"] == "done"]


def test_fill_card_checks_the_origin_again_when_the_values_are_typed(setup, monkeypatch):
    agent, comp, box, ctx, events, answers, judge, session = setup
    box.url = "https://shop.example.com/checkout"

    async def slow_check(*args: Any, **kw: Any) -> tuple[bool, Any, str]:
        box.url = "https://other.test/checkout"
        return True, None, ""

    monkeypatch.setattr(agent, "check_step", slow_check)
    result = run({"action": "fill_card", "item": "Visa", "fields": {"number": "1"}}, ctx)
    assert not any(c["op"] == "fill" for c in box.calls)
    assert result.is_error and "Nothing was filled" in result.output


def test_a_fill_the_box_stopped_because_the_page_moved_is_not_reported_as_filled(
    setup, monkeypatch
):
    """The box compares the origin in the same script that types; the tool believes it."""
    agent, comp, box, ctx, events, answers, judge, session = setup

    async def allow(*args: Any, **kw: Any) -> tuple[bool, Any, str]:
        return True, None, ""

    monkeypatch.setattr(agent, "check_step", allow)
    real = box.call

    async def call(request: dict[str, Any], timeout: float = 45) -> dict[str, Any]:  # noqa: ASYNC109
        if request["op"] == "fill":
            box.calls.append(request)
            return {"error": "the page changed", "origin": "https://other.test", "boxes": []}
        return await real(request, timeout)

    monkeypatch.setattr(box, "call", call)
    result = run({"action": "fill_login", "item": "Shop"}, ctx)
    fill = next(c for c in box.calls if c["op"] == "fill")
    assert fill["origin"] == "https://shop.example.com"  # what the box must still be on
    assert result.is_error and "Filled" not in result.output
    assert agent.vault.uses()[0]["state"] == "failed"


def test_the_box_types_nothing_into_a_page_of_another_origin(computerd):
    browser = computerd.B
    fields = [{"field": "password", "value": PW}, {"field": "totp", "value": "123456"}]
    # the first field is typed on the right page; the page has moved before the second
    browser.answers = [
        {"box": [1, 2, 3, 4], "origin": "https://shop.example.com"},
        {"moved": "https://other.test"},
    ]
    answer = computerd.handle(
        {"op": "fill", "origin": "https://shop.example.com", "fields": fields}
    )
    assert answer["error"] and answer["origin"] == "https://other.test"
    assert answer["boxes"] == [[1, 2, 3, 4]]
    # the comparison is part of the script that sets the value, and comes before it
    script = browser.scripts[0]
    assert json.dumps("https://shop.example.com") in script
    assert computerd.FILL.index("location.origin !== want") < computerd.FILL.index("el.focus()")
    browser.answers = [{"box": [1, 2, 3, 4], "origin": "https://shop.example.com"}]
    fine = computerd.handle(
        {"op": "fill", "origin": "https://shop.example.com", "fields": fields[:1]}
    )
    assert fine == {"boxes": [[1, 2, 3, 4]], "origin": "https://shop.example.com"}


def test_fill_card_takes_the_security_code_from_the_owner_once(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    box.url = "https://shop.example.com/checkout"
    agent.store.add_message(
        session.id,
        "user",
        [{"type": "text", "text": "x"}],
        speaker="owner",
        said="buy the paddle with my Visa card",
    )
    owner = agent.store.owner_words(session.id)[-1]["id"]
    judge.turns.append(
        judged(
            {
                "decision": "allow",
                "sources": [{"message_id": owner, "quote": "buy the paddle with my Visa card"}],
                "payment": False,
            }
        )
    )
    result = run(
        {
            "action": "fill_card",
            "item": "Visa",
            "fields": {"number": "1", "expiry": "2", "name": "3", "cvc": "4"},
        },
        ctx,
    )
    assert not result.is_error, result.output
    asked = [e for e in events if isinstance(e, SecretNeeded)]
    assert asked and asked[0].kind == "cvc"
    fill = next(c for c in box.calls if c["op"] == "fill")
    assert {f["ref"]: f["value"] for f in fill["fields"]}["4"] == "737"
    assert CARD not in result.output and "737" not in result.output
    assert "737" not in json.dumps(agent.store.trust_log(session_id=session.id))


def test_the_owner_s_control_pauses_the_agent_and_hides_what_was_typed(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup

    async def go() -> tuple[str, str]:
        comp.take_over()
        await comp.owner_input({"kind": "click", "x": 10, "y": 10})
        await comp.owner_input({"kind": "type", "text": "my own secret words"})
        box.calls.clear()
        step = asyncio.ensure_future(run_computer({"action": "page"}, ctx))
        await asyncio.sleep(0.2)
        waited = not step.done()  # the agent's step waits while the owner has control
        comp.give_back()
        result = await step
        return str(waited), result.output

    waited, output = asyncio.run(go())
    assert waited == "True"
    assert output.startswith("The owner had control from")
    assert "my own secret words" not in output


# the container, for real (Docker and the test image) ---------------------------------------

IMAGE = "gary-test-computer:dev"


def _have_image() -> bool:
    if shutil.which("docker") is None:
        return False
    done = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=20)
    return done.returncode == 0


@pytest.mark.skipif(not _have_image(), reason="needs Docker and the gary-test-computer image")
def test_the_container_cannot_reach_the_host_or_the_lan(tmp_path):
    from gary.computer.docker import DockerComputer, host_addresses

    comp = DockerComputer(tmp_path, image=IMAGE, name="gary-test-computer-pytest")
    script = (
        "import socket,sys\n"
        "for t in sys.argv[1:]:\n"
        "    h,p=t.rsplit(':',1); s=socket.socket(); s.settimeout(3)\n"
        "    try: s.connect((h,int(p))); print(t,'open')\n"
        "    except Exception as e: print(t,'blocked')\n"
        "    finally: s.close()\n"
    )
    targets = [f"{a}:22" for a in host_addresses()[:3]] + [
        "172.17.0.1:7317",
        "10.0.0.1:53",
        "100.66.0.1:22",
        "169.254.169.254:80",
        "1.1.1.1:443",
    ]

    asyncio.run(comp.start())
    try:
        done = subprocess.run(
            ["docker", "exec", "-u", "1000", comp.name, "python3", "-c", script, *targets],
            capture_output=True,
            text=True,
            timeout=90,
        )
        flush = subprocess.run(
            ["docker", "exec", "-u", "1000", comp.name, "iptables", "-F", "OUTPUT"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    finally:
        asyncio.run(comp.reset())
    assert flush.returncode != 0  # the session user can't undo the firewall
    out = done.stdout
    lines = dict(line.rsplit(" ", 1) for line in out.strip().splitlines())
    for t in targets[:-1]:
        assert lines[t] == "blocked", (t, out)
    assert lines["1.1.1.1:443"] == "open"  # the internet works


@pytest.mark.skipif(not _have_image(), reason="needs Docker and the gary-test-computer image")
def test_a_filled_card_is_masked_and_never_in_the_page_text(tmp_path):
    """Phase E: fill the fake checkout in the real box; the screenshot the model would get has the
    boxes painted over, and the text snapshot never carries the number or the code."""
    from PIL import Image

    config = dataclasses.replace(
        __import__("gary.config", fromlist=["Config"]).Config(home=tmp_path),
        computer=ComputerConfig(
            enabled=True, image=IMAGE, name="gary-test-computer-mask", testsite=True
        ),
    )
    store = Store(tmp_path / "gary.db")
    comp = Computer(config, store)

    async def go() -> tuple[bytes, list[list[float]], str, list]:
        try:
            await comp.ensure()
            await comp.call({"op": "open", "url": "http://127.0.0.1:8088/checkout"})
            filled = await comp.call(
                {
                    "op": "fill",
                    "fields": [
                        {"ref": "", "field": "number", "value": CARD},
                        {"ref": "", "field": "cvc", "value": "737"},
                    ],
                }
            )
            url = (await comp.call({"op": "origin"}))["url"]
            comp.add_masks("s1", url, filled["boxes"])
            masked, _ = await comp.screenshot("s1")
            text = (await comp.call({"op": "page"}))["text"]
            await comp.call({"op": "open", "url": "http://127.0.0.1:8088/shop"})
            after = comp.masks_for("s1", (await comp.call({"op": "origin"}))["url"])
            return masked, filled["boxes"], text, after
        finally:
            await comp.backend.reset()
            store.close()

    masked, boxes, text, after = asyncio.run(go())
    image = Image.open(io.BytesIO(masked)).convert("RGB")
    for left, top, width, height in boxes:
        assert image.getpixel((int(left + width / 2), int(top + height / 2))) == (13, 10, 8)
    assert CARD not in text and "737" not in text and "[filled from Vault]" in text
    assert after == []  # a new page: the masks are gone with the values


def test_the_image_files_are_found_in_a_checkout():
    from gary.computer.docker import image_context

    context = image_context()
    assert context is not None and (context / "Dockerfile").is_file()


async def test_a_missing_image_is_built_before_the_container_starts(tmp_path, monkeypatch):
    from gary.computer.docker import DockerComputer

    computer = DockerComputer(tmp_path, image="gary-computer-test-missing")
    calls: list[tuple[str, ...]] = []

    async def fake_docker(*args, timeout=120):  # noqa: ASYNC109
        calls.append(args)
        if args[0] == "inspect":
            return 1, ""
        if args[:2] == ("image", "inspect"):
            return 1, "no such image"
        if args[0] == "build":
            return 1, "boom"
        return 0, ""

    monkeypatch.setattr(computer, "_docker", fake_docker)
    with pytest.raises(Exception, match="Building the image gary-computer-test-missing failed"):
        await computer.start()
    built = [c for c in calls if c[0] == "build"]
    assert built and built[0][1:3] == ("-t", "gary-computer-test-missing")
    assert not any(c[0] == "run" for c in calls)
