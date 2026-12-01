"""Push to the iPhone app: devices, the APNs token, what each notification says, sending to a
fake APNs over HTTP/2, and gary serve sending for approvals, finished turns and jobs."""

from __future__ import annotations

import base64
import json
import stat
import time
from pathlib import Path

import httpx2
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

from gary.config import ConfigError, PushConfig, parse_config
from gary.jobs.runner import JobStore
from gary.providers import registry
from gary.push import (
    APPROVAL_CATEGORY,
    Device,
    DeviceError,
    DeviceStore,
    Pusher,
    approval_message,
    check_device,
    first_line,
    inbox_message,
    job_message,
    make_token,
    question_message,
    turn_message,
)
from gary.server.info import TOKEN_FILE
from gary.store import Store
from tests.conftest import FakeProvider, text_turn, tool_turn
from tests.fake_apns import FakeApns, FakeApnsThread
from tests.test_serve import Daemon, events

PHONE = "a1" * 32
OTHER = "b2" * 32


def new_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def pem(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def verify(token: str, key: ec.EllipticCurvePrivateKey) -> tuple[dict, dict]:
    header, claims, signature = token.split(".")
    raw = unb64(signature)
    der = utils.encode_dss_signature(
        int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")
    )
    key.public_key().verify(der, f"{header}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    return json.loads(unb64(header)), json.loads(unb64(claims))


# config, devices and words --------------------------------------------------------------------


def test_push_is_off_until_it_is_all_there(tmp_path):
    assert not parse_config(tmp_path, "").push.ready
    half = parse_config(tmp_path, '[push]\nenabled = true\nkey = "apns/k.p8"\n').push
    assert not half.ready
    full = parse_config(
        tmp_path,
        '[push]\nenabled = true\nkey = "apns/k.p8"\nkey_id = "KEY1"\nteam_id = "TEAM1"\n',
    ).push
    assert full.ready and full.topic == "com.example.gary"
    assert full.key_path(tmp_path) == tmp_path / "apns" / "k.p8"
    with pytest.raises(ConfigError, match="unknown keys: secret"):
        parse_config(tmp_path, '[push]\nsecret = "x"\n')
    with pytest.raises(ConfigError, match="enabled must be true or false"):
        parse_config(tmp_path, '[push]\nenabled = "yes"\n')


def test_devices_are_kept_private_and_updated_in_place(tmp_path):
    devices = DeviceStore(tmp_path)
    devices.save(check_device({"token": PHONE.upper(), "name": "iPhone", "environment": "sandbox"}))
    devices.save(check_device({"token": PHONE, "name": "iPhone", "watch": "s1"}))
    devices.save(check_device({"token": OTHER}))
    assert [(d.token, d.environment, d.watch) for d in devices.all()] == [
        (PHONE, "production", "s1"),
        (OTHER, "production", None),
    ]
    assert stat.S_IMODE((tmp_path / "devices.json").stat().st_mode) == 0o600
    devices.unwatch(PHONE)
    assert devices.all()[0].watch is None
    assert devices.remove(OTHER) and not devices.remove(OTHER)
    for bad in (
        {},
        {"token": "not hex"},
        {"token": PHONE, "environment": "dev"},
        {"token": PHONE, "watch": 3},
    ):
        with pytest.raises(DeviceError):
            check_device(bad)


def test_the_token_is_an_es256_jwt_apple_can_check():
    key = new_key()
    token = make_token(pem(key), "KEY1", "TEAM1", now=1_800_000_000)
    header, claims = verify(token, key)
    assert header == {"alg": "ES256", "kid": "KEY1"}
    assert claims == {"iss": "TEAM1", "iat": 1_800_000_000}


def test_each_notification_says_what_happened():
    approval = approval_message(
        "Gary",
        "s1",
        {"id": "t4", "reason": "Deletes 14 images", "summary": "docker image prune -a"},
    )
    assert approval["aps"]["alert"] == {
        "title": "Gary needs an answer",
        "body": "Deletes 14 images: docker image prune -a",
    }
    assert approval["aps"]["category"] == APPROVAL_CATEGORY
    assert (approval["kind"], approval["session"], approval["approval"]) == ("approval", "s1", "t4")

    done = turn_message(
        "Merlin",
        "s2",
        "Plan",
        [{"type": "text_delta", "text": "## All done\nThe rest."}, {"type": "stream_end"}],
    )
    assert done["aps"]["alert"] == {"title": "Merlin is done", "body": "All done"}
    failed = turn_message(
        "Gary",
        "s2",
        "Plan",
        [{"type": "turn_error", "message": "APIError: x"}, {"type": "stream_end"}],
    )
    assert failed["aps"]["alert"]["title"] == "Gary ran into a problem"
    asks = question_message("Merlin", "s3", {"id": "q1", "question": "Which colour?\nMore."})
    assert asks["aps"]["alert"] == {"title": "Merlin asks", "body": "Which colour?"}
    assert (asks["kind"], asks["session"]) == ("question", "s3")
    assert "category" not in asks["aps"]
    stopped = turn_message("Gary", "s2", "Plan", [{"type": "interrupted"}])
    assert stopped["aps"]["alert"] == {"title": "Gary stopped", "body": "Plan"}

    ok = job_message("Morning brief", "ok", "\nAll backups ran.\nMore", None, "s9")
    assert ok["aps"]["alert"] == {
        "title": "Job finished: Morning brief",
        "body": "All backups ran.",
    }
    assert ok["session"] == "s9"
    bad = job_message("Certs", "error", "", "mailcow expires in 6 days", None)
    assert bad["aps"]["alert"] == {
        "title": "Job failed: Certs",
        "body": "mailcow expires in 6 days",
    }
    assert first_line("x" * 300, 20) == "x" * 19 + "…"


# sending ------------------------------------------------------------------------------------


@pytest.fixture
async def apns():
    fake = await FakeApns().start()
    yield fake
    await fake.close()


def pusher_for(tmp_path: Path, apns: FakeApns, key: ec.EllipticCurvePrivateKey) -> Pusher:
    (tmp_path / "apns").mkdir()
    (tmp_path / "apns" / "AuthKey.p8").write_bytes(pem(key))
    config = PushConfig(
        enabled=True, key="apns/AuthKey.p8", key_id="KEY1", team_id="TEAM1", url=apns.url
    )
    return Pusher(config, tmp_path)


async def test_a_notification_reaches_apns_over_http2(tmp_path, apns):
    key = new_key()
    pusher = pusher_for(tmp_path, apns, key)
    pusher.devices.save(Device(PHONE, environment="sandbox"))
    message = approval_message("Gary", "s1", {"id": "t4", "reason": "r", "summary": "s"})
    sent = await pusher.notify(message, collapse="t4")
    await pusher.aclose()
    assert [s.status for s in sent] == [200]
    [got] = apns.received
    assert got.path == f"/3/device/{PHONE}"
    assert got.headers["apns-topic"] == "com.example.gary"
    assert got.headers["apns-push-type"] == "alert"
    assert got.headers["apns-collapse-id"] == "t4"
    scheme, token = got.headers["authorization"].split(" ")
    assert scheme == "bearer" and verify(token, key)[1]["iss"] == "TEAM1"
    assert got.body == message


async def test_a_phone_that_is_gone_is_forgotten(tmp_path, apns):
    pusher = pusher_for(tmp_path, apns, new_key())
    pusher.devices.save(Device(PHONE))
    pusher.devices.save(Device(OTHER))
    apns.answers[OTHER] = (410, "Unregistered")
    sent = await pusher.notify(job_message("J", "ok", "done", None, None))
    await pusher.aclose()
    assert sorted(s.status for s in sent) == [200, 410]
    assert [d.token for d in pusher.devices.all()] == [PHONE]


async def test_nothing_is_sent_when_push_is_off(tmp_path, apns):
    pusher = Pusher(PushConfig(), tmp_path)
    pusher.devices.save(Device(PHONE))
    assert await pusher.notify(job_message("J", "ok", "done", None, None)) == []
    assert apns.received == []


async def test_a_failing_apns_never_raises(tmp_path):
    pusher = Pusher(
        PushConfig(
            enabled=True, key="missing.p8", key_id="K", team_id="T", url="http://127.0.0.1:9"
        ),
        tmp_path,
    )
    pusher.devices.save(Device(PHONE))
    assert await pusher.notify(job_message("J", "ok", "done", None, None)) == []
    assert pusher.last_error and "FileNotFoundError" in pusher.last_error


# gary serve ---------------------------------------------------------------------------------


@pytest.fixture
def fake_apns():
    running = FakeApnsThread()
    apns = running.start()
    yield apns
    running.close()


@pytest.fixture
def push_daemon(home, monkeypatch, fake_apns):
    home.mkdir(parents=True)
    (home / "apns").mkdir()
    key = new_key()
    (home / "apns" / "AuthKey.p8").write_bytes(pem(key))
    (home / "config.toml").write_text(
        'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\n'
        f'[push]\nenabled = true\nkey = "apns/AuthKey.p8"\nkey_id = "KEY1"\nteam_id = "TEAM1"\n'
        f'url = "{fake_apns.url}"\n',
        encoding="utf-8",
    )
    provider = FakeProvider()
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: provider)
    running = Daemon().start()
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    with httpx2.Client(
        base_url=f"http://127.0.0.1:{running.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    ) as client:
        yield client, provider
    running.close()


def wait_for(apns: FakeApns, kind: str, count: int = 1) -> list:
    for _ in range(200):
        found = [r for r in apns.received if r.body.get("kind") == kind]
        if len(found) >= count:
            return found
        time.sleep(0.05)
    raise AssertionError(f"no {kind} push; got {[r.body for r in apns.received]}")


def test_phones_register_and_leave(push_daemon, home):
    api, _ = push_daemon
    assert api.get("/v1/health").json()["api"] >= 10
    answer = api.post(
        "/v1/devices", json={"token": PHONE, "name": "iPhone", "environment": "sandbox"}
    )
    assert answer.status_code == 201 and answer.json() == {"ok": True, "push": True}
    assert api.post("/v1/devices", json={"token": "nope"}).status_code == 400
    assert json.loads((home / "devices.json").read_text())[0]["name"] == "iPhone"
    assert api.delete(f"/v1/devices/{PHONE}").json() == {"removed": True}
    assert api.delete(f"/v1/devices/{PHONE}").json() == {"removed": False}


def test_an_approval_goes_to_the_phone_with_its_buttons(push_daemon, fake_apns, tmp_path):
    api, provider = push_daemon
    api.post("/v1/devices", json={"token": PHONE})
    provider.turns = [
        tool_turn(("t1", "terminal", {"command": "rm -rf junk"})),
        text_turn("Left it."),
    ]
    session = api.post("/v1/sessions", json={}).json()["id"]
    body = {"text": "clean up", "cwd": str(tmp_path)}
    with api.stream("POST", f"/v1/sessions/{session}/turns", json=body) as response:
        for event in events(response):
            if event["type"] == "approval_needed":
                [push] = wait_for(fake_apns, "approval")
                assert push.body["approval"] == event["id"] and push.body["session"] == session
                assert push.body["aps"]["category"] == "GARY_APPROVAL"
                assert push.body["aps"]["alert"]["title"] == "Gary needs an answer"
                api.post(
                    f"/v1/sessions/{session}/approvals/{event['id']}", json={"approved": False}
                )
    # nobody watched the session, so the end of the turn sent nothing more
    assert [r.body["kind"] for r in fake_apns.received] == ["approval"]


def test_a_question_goes_to_the_phone_so_the_turn_does_not_wait_unseen(push_daemon, fake_apns):
    api, provider = push_daemon
    api.post("/v1/devices", json={"token": PHONE})
    provider.turns = [
        tool_turn(("q1", "clarify", {"question": "Which colour?", "choices": ["red", "blue"]})),
        text_turn("Blue it is."),
    ]
    session = api.post("/v1/sessions", json={}).json()["id"]
    asked = []
    with api.stream("POST", f"/v1/sessions/{session}/turns", json={"text": "paint"}) as response:
        for event in events(response):
            if event["type"] == "clarify_needed":
                asked.append(event["id"])
                [push] = wait_for(fake_apns, "question")
                assert push.body["session"] == session
                assert push.body["aps"]["alert"] == {"title": "Gary asks", "body": "Which colour?"}
                api.post(f"/v1/sessions/{session}/questions/{event['id']}", json={"answer": "blue"})
    assert asked == ["q1"]
    assert [r.body["kind"] for r in fake_apns.received] == ["question"]


def test_a_turn_that_ends_while_the_app_is_away_notifies_once(push_daemon, fake_apns, home):
    api, provider = push_daemon
    provider.turns = [text_turn("All done.\nDetails.")]
    session = api.post("/v1/sessions", json={}).json()["id"]
    api.post("/v1/devices", json={"token": PHONE, "watch": session})
    api.post("/v1/devices", json={"token": OTHER})
    with api.stream("POST", f"/v1/sessions/{session}/turns", json={"text": "do it"}) as response:
        list(events(response))
    [push] = wait_for(fake_apns, "turn")
    assert push.token == PHONE
    assert push.body["aps"]["alert"] == {"title": "Gary is done", "body": "All done."}
    assert all(d["watch"] is None for d in json.loads((home / "devices.json").read_text()))


def test_a_job_delivery_goes_to_the_phone(push_daemon, fake_apns, home):
    api, provider = push_daemon
    store = Store(home / "gary.db")
    jobs = JobStore(store)
    jobs.add(name="Rapport", schedule="@daily", prompt="Lag rapport")
    jobs.add(name="Stille", schedule="@daily", prompt="x", push=False)
    jobs.add(name="Lokal", schedule="@daily", prompt="x", deliver="silent")
    store.close()
    provider.turns = [
        text_turn("Rapporten er klar.\nMer."),
        text_turn("Uten push."),
        text_turn("Lokalt."),
    ]
    api.post("/v1/devices", json={"token": PHONE})
    assert api.get("/v1/jobs").json()["push"] == {"ready": True, "devices": 1, "reason": ""}
    assert api.post("/v1/jobs/rapport/run").status_code == 202
    [push] = wait_for(fake_apns, "job")
    # titled with the job's name, the first line as the body, and the chat to open on a tap
    assert push.body["aps"]["alert"] == {"title": "Rapport", "body": "Rapporten er klar."}
    session = push.body["session"]
    chat = api.get(f"/v1/sessions/{session}").json()
    assert (chat["job"], chat["unread"]) == ("rapport", True)
    for job in ("stille", "lokal"):
        assert api.post(f"/v1/jobs/{job}/run").status_code == 202
        for _ in range(200):
            runs = api.get(f"/v1/jobs/{job}/runs").json()["runs"]
            if runs and runs[0]["status"] != "running":
                break
            time.sleep(0.05)
    time.sleep(0.3)
    # push = false delivered to the Inbox without a push; a silent job delivered nothing
    assert len([r for r in fake_apns.received if r.body.get("kind") == "job"]) == 1
    assert api.get("/v1/jobs/stille/runs").json()["runs"][0]["delivered"] is True
    assert api.get("/v1/jobs/lokal/runs").json()["runs"][0]["delivered"] is False


def test_inbox_messages():
    ok = inbox_message("Morning brief", "ok", "\nAll backups ran.\nMore", None, "s9")
    assert ok["aps"]["alert"] == {"title": "Morning brief", "body": "All backups ran."}
    assert ok["session"] == "s9" and ok["kind"] == "job"
    bad = inbox_message("Certs", "error", "", "mailcow expires in 6 days", "s1")
    assert bad["aps"]["alert"]["body"] == "Failed: mailcow expires in 6 days"


def test_a_gary_without_push_says_so(home, monkeypatch):
    home.mkdir(parents=True)
    (home / "config.toml").write_text(
        'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\n', encoding="utf-8"
    )
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: FakeProvider())
    running = Daemon().start()
    try:
        token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
        answer = httpx2.post(
            f"http://127.0.0.1:{running.port}/v1/devices",
            json={"token": PHONE},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert answer.json() == {"ok": True, "push": False}
    finally:
        running.close()
