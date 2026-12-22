"""Phase D: Gary's computer. Which steps go to the trust check, payments, masking of filled
boxes, the Vault fills (origin, one claim, never a value in the result), the owner's control,
and, with Docker and the test image, the container's network block from inside."""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import io
import json
import os
import shutil
import subprocess
import time
from typing import Any

import pytest

from gary.agent.events import ApprovalNeeded, SecretNeeded
from gary.computer import Computer, ComputerError, classify, mask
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
        (None, "click", "", "checked"),
        # in a frame (another site's box, often): a link or a field, or it is checked
        (target(tag="button", type="button", name="Reject", framed=True), "click", "", "checked"),
        (target(tag="input", type="text", field=True, framed=True), "click", "", "free"),
        (target(name="Pay", submits=True, framed=True), "click", "", "payment"),
    ],
)
def test_which_steps_are_checked(t, action, combo, kind):
    assert classify(t, action, combo)[0] == kind


def test_mask_paints_over_the_filled_boxes():
    from PIL import Image

    masked = mask(png(), [[10, 10, 50, 20]])
    image = Image.open(io.BytesIO(masked))
    assert image.getpixel((30, 20)) == (13, 10, 8)
    assert image.getpixel((150, 80)) == (255, 255, 255)
    assert mask(png(), []) == png()


# the tool, against a fake box ------------------------------------------------------------------


class FakeBox:
    """Stands in for the container: a login page, then whatever the steps do."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.url = "https://shop.example.com/login"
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
            return {
                "data": base64.b64encode(png(1280, 800)).decode(),
                "width": 1280,
                "url": self.url,
            }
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
    # the log's own clock and ids are numbers too: for some hours of some days they hold "737"
    logged = [
        {k: v for k, v in entry.items() if k not in ("id", "ts", "ms", "session_id")}
        for entry in agent.store.trust_log(session_id=session.id)
    ]
    assert "737" not in json.dumps(logged)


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


def test_typing_straight_in_hides_the_whole_run_not_just_its_pieces(setup):
    """Typed straight into the view, text comes a few letters at a time; what is hidden from the
    model is the run as a whole, with a Backspace taken into account."""
    agent, comp, box, ctx, events, answers, judge, session = setup

    async def go() -> None:
        comp.take_over()
        await comp.owner_input({"kind": "click", "x": 10, "y": 10})
        for piece in ("my ", "own ", "secrett"):
            await comp.owner_input({"kind": "type", "text": piece})
        await comp.owner_input({"kind": "key", "combo": "backspace"})
        comp.give_back()

    asyncio.run(go())
    assert comp.scrub("note: my own secret here") == "note: [typed by the owner] here"
    assert [c["text"] for c in box.calls if c["op"] == "type"] == ["my ", "own ", "secrett"]


def test_the_tab_strip_goes_to_the_box_and_only_with_control(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    tabs = [{"id": "A", "url": "https://a.example", "title": "A", "active": True}]

    async def fake(request: dict[str, Any], timeout: float = 45) -> dict[str, Any]:  # noqa: ASYNC109
        box.calls.append(request)
        return {"tabs": tabs, "url": "https://a.example"}

    box.call = fake  # type: ignore[method-assign]

    async def go() -> None:
        with pytest.raises(ComputerError, match="Take over first"):
            await comp.owner_input({"kind": "tab", "action": "new"})
        comp.take_over()
        await comp.owner_input({"kind": "tab", "action": "new", "url": "https://a.example"})
        await comp.owner_input({"kind": "tab", "action": "switch", "tab": "A"})
        await comp.owner_input({"kind": "tab", "action": "close", "tab": "A"})
        with pytest.raises(ComputerError):
            await comp.owner_input({"kind": "tab", "action": "explode"})

    asyncio.run(go())
    assert [c["op"] for c in box.calls] == ["tab_new", "tab_switch", "tab_close"]
    assert box.calls[1]["tab"] == "A" and comp.tabs == tabs


async def test_a_container_from_an_older_image_is_replaced(tmp_path, monkeypatch):
    """A Gary with a newer computerd.py rebuilds the image and starts the box again from it."""
    from gary.computer import docker as dk

    computer = dk.DockerComputer(tmp_path, image="gary-computer-test-old")
    rev = dk.image_revision()
    assert rev
    calls: list[tuple[str, ...]] = []

    async def fake_docker(*args, timeout=120):  # noqa: ASYNC109
        calls.append(args)
        if args[0] == "inspect":
            return 0, "true"  # running
        if args[:2] in (("container", "inspect"), ("image", "inspect")):
            return 0, "old"
        return 0, ""

    async def fake_call(request, timeout=45):  # noqa: ASYNC109
        return {"ok": True}

    monkeypatch.setattr(computer, "_docker", fake_docker)
    monkeypatch.setattr(computer, "call", fake_call)
    await computer.start()
    built = [c for c in calls if c[0] == "build"]
    assert built and f"{dk.REV_LABEL}={rev}" in built[0]
    assert any(c[0] == "rm" for c in calls)
    run_args = next(c for c in calls if c[0] == "run")
    assert f"{dk.REV_LABEL}={rev}" in run_args


# what the model is told ------------------------------------------------------------------------


def answering(box: FakeBox, **answers: Any) -> None:
    """The box answers these ops with this (or raises it), once each when it is a list."""
    real = box.call

    async def call(request: dict[str, Any], timeout: float = 45) -> dict[str, Any]:  # noqa: ASYNC109
        got = answers.get(request["op"])
        if isinstance(got, list):
            got = got.pop(0) if got else None
        if got is None:
            return await real(request, timeout)
        box.calls.append(request)
        if isinstance(got, Exception):
            raise got
        return dict(got)

    box.call = call  # type: ignore[method-assign]


def test_a_step_says_what_is_new_so_no_other_look_is_needed(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    box.target = target(tag="a", name="Trips", href="/trips", cx=5, cy=5)
    page = {"url": box.url, "title": "Trips", "new_page": True, "text": '[1] a "Bergen"'}
    answering(box, open=page, click=[{**page, "new_page": False, "text": "Three trips"}])
    opened = run({"action": "open", "url": box.url}, ctx).output
    assert "Page: Trips" in opened and '[1] a "Bergen"' in opened
    assert "New on the page:\nThree trips" in run({"action": "click", "ref": "1"}, ctx).output
    answering(box, click={**page, "new_page": False, "text": ""})
    assert "Nothing new on the page." in run({"action": "click", "ref": "1"}, ctx).output
    answering(box, open={**page, "text": "a line of text\n" * 1000})
    long = run({"action": "open", "url": box.url}, ctx).output
    assert len(long) < 4500 and "more characters: page gives the whole text" in long


def test_notes_from_the_box_reach_the_model_also_with_an_error(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    answering(
        box,
        page=[
            {"url": box.url, "text": "Hi", "notes": ["The page crashed. It was opened again."]},
            ComputerError("The page is busy.", ["A message was closed."]),
        ],
    )
    first, second = run({"action": "page"}, ctx), run({"action": "page"}, ctx)
    assert first.output.startswith("The page crashed. It was opened again.\nURL:")
    assert second.is_error and second.output == "A message was closed.\nThe page is busy."
    assert second.source  # a page's own words can be in it: outside content
    assert "crashed" not in run({"action": "page"}, ctx).output  # told once


def test_a_ref_that_is_gone_or_covered_is_not_clicked(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    box.target = {"missing": True}
    gone = run({"action": "click", "ref": "7"}, ctx)
    box.target = target(tag="iframe", name="Cookies", covers="Search", cx=10.4, cy=20)
    covered = run({"action": "click", "ref": "8"}, ctx)
    assert gone.is_error and "[7] isn't on the page now" in gone.output
    assert covered.is_error and "'Search' is under something else: iframe Cookies" in covered.output
    assert "x=10, y=20" in covered.output
    assert not any(c["op"] == "click" for c in box.calls) and judge.requests == []


def test_saying_ok_to_a_question_from_the_page_is_checked_and_cancel_is_free():
    question = {"tag": "dialog", "type": "confirm", "name": "Remove it?", "submits": True}
    assert classify(question, "key", "Enter")[0] == "checked"
    assert classify(question, "key", "Escape")[0] == "free"
    assert classify({**question, "name": "Pay 450 NOK?"}, "key", "Enter")[0] == "payment"
    assert classify({**question, "card_on_page": True}, "key", "Enter")[0] == "payment"


def test_a_checked_click_only_goes_to_what_was_checked(setup):
    agent, comp, box, ctx, events, answers, judge, session = setup
    box.target = target(name="Pay 450 NOK", submits=True, in_form=True, cx=1, cy=1)
    run({"action": "click", "ref": "9"}, ctx)
    box.target = target(tag="a", name="Next", href="/2", cx=1, cy=1)
    run({"action": "triple_click", "ref": "9"}, ctx)
    checked, free = (c for c in box.calls if c["op"] == "click")
    assert checked["expect"]["name"] == "Pay 450 NOK" and checked["ref"] == "9"
    assert "expect" not in free and free["count"] == 3


def test_a_box_that_stopped_is_started_again_and_only_a_look_is_repeated(setup):
    from gary.computer import ComputerStopped

    agent, comp, box, ctx, events, answers, judge, session = setup
    box.target = target(tag="a", name="Next", href="/2", cx=1, cy=1)
    run({"action": "page"}, ctx)
    fresh = [True]

    async def start() -> bool:
        return fresh.pop() if fresh else False

    box.start = start  # type: ignore[method-assign]
    fresh.clear()
    answering(box, page=[ComputerStopped("Gary's computer stopped.")])

    async def look() -> Any:
        task = asyncio.ensure_future(run_computer({"action": "page"}, ctx))
        await asyncio.sleep(0)
        return await task

    result = asyncio.run(look())
    assert not result.is_error and "[1] input:email" in result.output
    # started from nothing: the page this session was on is opened again, and that is told
    fresh.append(True)
    result = run({"action": "page"}, ctx)
    assert {"op": "open", "url": box.url} in box.calls
    assert f"{box.url} was opened again" in result.output
    box.calls.clear()
    answering(box, click=[ComputerStopped("Gary's computer stopped.")])
    result = run({"action": "click", "ref": "1"}, ctx)
    assert result.is_error and "may or may not have gone through" in result.output
    assert len([c for c in box.calls if c["op"] == "click"]) == 1


@pytest.mark.parametrize(
    ("url", "opened"),
    [
        ("example.com/a?b=1", "https://example.com/a?b=1"),
        ("http://example.com", "http://example.com"),
        ("about:blank", None),
        ("file:///etc/passwd", None),
        ("javascript:alert(1)", None),
        ("", None),
    ],
)
def test_which_addresses_open(setup, url, opened):
    agent, comp, box, ctx, events, answers, judge, session = setup
    result = run({"action": "open", "url": url}, ctx)
    assert [c["url"] for c in box.calls if c["op"] == "open"] == ([opened] if opened else [])
    assert result.is_error is (opened is None)


def test_a_filled_field_is_masked_where_it_is_now(setup):
    """The page scrolled after the fill: the box says where the field is in this picture."""
    from PIL import Image

    agent, comp, box, ctx, events, answers, judge, session = setup
    shot = {"data": base64.b64encode(png(1280, 800)).decode(), "url": box.url}
    answering(box, screenshot={**shot, "private": [[300, 400, 200, 30]]})
    picture, _ = asyncio.run(comp.screenshot(session.id))
    assert Image.open(io.BytesIO(picture)).getpixel((350, 415)) == (13, 10, 8)


# the connection to the box, with a made-up computerd.py ------------------------------------------

FAKE_RPC = """
import json, sys, time
for line in sys.stdin:
    req = json.loads(line)
    if req["op"] == "die":
        sys.exit(1)
    time.sleep(req.get("takes", 0))
    print(json.dumps({"id": req["id"], "ok": True, "op": req["op"], "notes": []}), flush=True)
"""


@pytest.fixture
def pipe(tmp_path, monkeypatch):
    import sys

    from gary.computer import docker as dk

    computer = dk.DockerComputer(tmp_path)
    asked: list[tuple[str, ...]] = []

    async def fake_rpc():
        if not computer._connected():
            computer._proc = await asyncio.create_subprocess_exec(
                sys.executable, "-c", FAKE_RPC,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            )  # fmt: skip
        return computer._proc

    async def fake_docker(*args, timeout=120):  # noqa: ASYNC109
        asked.append(args)
        return 0, "true" if args[0] == "inspect" else dk.image_revision()

    monkeypatch.setattr(computer, "_rpc", fake_rpc)
    monkeypatch.setattr(computer, "_docker", fake_docker)
    return computer, asked


async def test_the_answer_to_a_stopped_step_is_not_taken_for_the_next_one(pipe):
    computer, _ = pipe
    step = asyncio.ensure_future(computer.call({"op": "page", "takes": 0.4}))
    await asyncio.sleep(0.2)
    step.cancel()  # the owner pressed Stop
    with pytest.raises(asyncio.CancelledError):
        await step
    assert (await computer.call({"op": "screenshot"}))["op"] == "screenshot"
    await computer._close_rpc()


async def test_a_box_that_hangs_or_ends_is_an_error_in_time_and_the_next_call_works(pipe):
    from gary.computer import ComputerStopped

    computer, _ = pipe
    with pytest.raises(ComputerError, match="didn't answer within 0 seconds"):
        await computer.call({"op": "page", "takes": 5}, timeout=0.3)
    assert (await computer.call({"op": "page"}))["ok"]
    with pytest.raises(ComputerStopped):
        await computer.call({"op": "die"})
    assert (await computer.call({"op": "page"}))["ok"]
    await computer._close_rpc()


async def test_docker_is_asked_once_not_before_every_step(pipe):
    computer, asked = pipe
    assert await computer.start() is False
    first = len(asked)
    assert first == 2  # is it running, and is it from this image
    for _ in range(3):
        await computer.start()
        assert await computer.running()
    assert len(asked) == first
    await computer._close_rpc()  # it stopped: asked again
    await computer.start()
    assert len(asked) > first
    await computer._close_rpc()


def test_the_memory_limit(tmp_path, monkeypatch):
    from gary.computer import docker as dk

    assert dk.DockerComputer(tmp_path, memory_mb=3000).memory() == 3000

    def machine(mb: int) -> None:
        values = {"SC_PAGE_SIZE": 4096, "SC_PHYS_PAGES": mb * 256}
        monkeypatch.setattr(dk.os, "sysconf", lambda name: values[name])

    computer = dk.DockerComputer(tmp_path)
    limits = []
    for mb in (16000, 3000, 1000):
        machine(mb)
        limits.append(computer.memory())
    assert limits == [2048, 1500, 1024]


# the container, for real (Docker and the test image) ---------------------------------------
# docker build -t gary-test-computer:dev scripts/computer   (or another tag, in the environment)

IMAGE = os.environ.get("GARY_TEST_COMPUTER_IMAGE", "gary-test-computer:dev")
BOX = IMAGE.split(":")[0]  # the containers' names begin like the image's


def _have_image() -> bool:
    if shutil.which("docker") is None:
        return False
    done = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=20)
    return done.returncode == 0


@pytest.mark.skipif(not _have_image(), reason="needs Docker and the gary-test-computer image")
def test_the_container_cannot_reach_the_host_or_the_lan(tmp_path):
    from gary.computer.docker import DockerComputer, host_addresses

    comp = DockerComputer(tmp_path, image=IMAGE, name=f"{BOX}-pytest")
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

    def inside(*command: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["docker", "exec", "-u", "1000", comp.name, *command],
            capture_output=True,
            text=True,
            timeout=90,
        )

    async def go() -> tuple[Any, Any]:
        try:
            await comp.start()
            done = await asyncio.to_thread(inside, "python3", "-c", script, *targets)
            return done, await asyncio.to_thread(inside, "iptables", "-F", "OUTPUT")
        finally:
            await comp.reset()

    done, flush = asyncio.run(go())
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
        computer=ComputerConfig(enabled=True, image=IMAGE, name=f"{BOX}-mask", testsite=True),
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


@pytest.mark.skipif(not _have_image(), reason="needs Docker and the gary-test-computer image")
def test_a_real_page_and_a_real_browser_that_die_come_back(tmp_path):
    from gary.computer.docker import DockerComputer

    comp = DockerComputer(tmp_path, image=IMAGE, name=f"{BOX}-crash", testsite=True)
    site = "http://127.0.0.1:8088"

    def in_the_box(command: str) -> None:
        subprocess.run(["docker", "exec", "-u", "1000", comp.name, "sh", "-c", command], timeout=20)

    async def timed(**request: Any) -> dict[str, Any]:
        began = time.monotonic()
        try:
            got = await comp.call(request)
        except ComputerError as exc:
            got = {"error": str(exc)}
        return {**got, "spent": time.monotonic() - began}

    async def go() -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        try:
            await comp.start()
            await comp.call({"op": "open", "url": f"{site}/shop"})
            in_the_box("pkill -KILL -f type=renderer")
            out["page died"] = await timed(op="page")
            in_the_box("pkill -KILL -o -x chromium")
            out["browser died"] = await timed(op="page")
            out["never answers"] = await timed(op="open", url=f"{site}/bad/never")
            out["busy"] = await timed(op="open", url=f"{site}/bad/busy?s=100", report=True)
            out["message"] = await timed(op="open", url=f"{site}/bad/alert", report=True)
            await comp.call({"op": "open", "url": f"{site}/bad/confirm", "report": True})
            out["asks"] = await timed(op="click", ref="1", report=True)
            out["answered"] = await timed(op="key", combo="Escape", report=True)
            out["frames"] = await timed(op="open", url=f"{site}/bad/framed", report=True)
            reject = [x for x in out["frames"]["text"].splitlines() if "Reject" in x]
            for n, line in enumerate(reject):  # one frame of this site, one of another
                ref = line[1:].split("]")[0]
                out[f"frame {n}"] = await timed(op="click", ref=ref, report=True)
            out["frame fill"] = await comp.call(
                {"op": "fill", "fields": [{"ref": "f1.1", "field": "number", "value": "1"}]}
            )
            await comp.call({"op": "open", "url": f"{site}/bad/long"})
            text = (await comp.call({"op": "page"}))["text"]
            last = text.rsplit("[", 1)[1].split("]")[0]  # a button far below the window
            out["below"] = await timed(op="click", ref=last, report=True)
            return out
        finally:
            await comp.reset()

    out = asyncio.run(go())
    for name in ("page died", "browser died"):
        assert "Fjord shop" in out[name]["text"] and out[name]["spent"] < 8, out[name]
        assert "crashed" in out[name]["notes"][0]
    assert out["never answers"]["failed"] and out["never answers"]["spent"] < 15
    assert "The words above the script" in out["busy"]["text"] and out["busy"]["spent"] < 15
    assert "Welcome to Fjord" in out["message"]["notes"][0]
    assert out["asks"]["asking"] and out["asks"]["spent"] < 2
    assert "kept 1" in out["answered"]["text"]
    assert out["below"]["text"] == "pressed 1"
    assert "private words" not in out["frames"]["text"] and out["frames"]["spent"] < 3
    assert out["frame 0"]["text"] == "rejected" and out["frame 1"]["text"] == "rejected"
    assert "frame can't be filled" in out["frame fill"]["error"]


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
