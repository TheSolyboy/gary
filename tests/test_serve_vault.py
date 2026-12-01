"""The Vault through gary serve: no route ever answers with a value except a reveal that
checked the passphrase; a terminal secret goes into one command's environment and never comes
back in a result, an event or the database; a locked Vault asks for its passphrase through the
secret input card. Made-up values only."""

from __future__ import annotations

import base64
from pathlib import Path

from tests import test_serve as base
from tests.conftest import text_turn, tool_turn
from tests.test_serve import events, new_session

provider = base.provider
daemon = base.daemon
api = base.api

PASS = "fake passphrase for tests"
PASSWORD = "Fake-Login-Pw-7731"
CARD = "4242424242424242"
API_KEY = "sk-fake-test-9b8c7d6e5f"
TOTP = "JBSWY3DPEHPK3PXP"
VALUES = (PASSWORD, CARD, API_KEY, TOTP)


def _setup(api) -> dict[str, str]:
    assert api.get("/v1/vault").json()["state"] == "absent"
    assert api.post("/v1/vault/setup", json={"passphrase": "short"}).status_code == 400
    state = api.post("/v1/vault/setup", json={"passphrase": PASS}).json()
    assert state["state"] == "unlocked" and state["unlock"] == "passphrase"
    ids = {}
    for body in (
        {
            "type": "login",
            "name": "Shop",
            "origin": "https://shop.example.com/a",
            "username": "anna@example.com",
            "password": PASSWORD,
            "totp": TOTP,
        },
        {
            "type": "card",
            "name": "Visa",
            "number": CARD,
            "expiry": "08/29",
            "cardholder": "Anna Test",
        },
        {"type": "secret", "name": "API", "value": API_KEY},
    ):
        made = api.post("/v1/vault/items", json=body)
        assert made.status_code == 201, made.text
        ids[body["name"]] = made.json()["id"]
    return ids


def _leaks(text: str) -> list[str]:
    found = [v for v in VALUES if v in text]
    found += [v for v in VALUES if base64.b64encode(v.encode()).decode() in text]
    return found


def test_no_route_leaks_a_value_and_reveal_needs_the_passphrase(api, home):
    ids = _setup(api)
    routes = [
        "/v1/vault",
        "/v1/vault/items",
        "/v1/vault/uses",
        *(f"/v1/vault/items/{i}" for i in ids.values()),
        "/v1/config",
        "/v1/status",
        "/v1/trust",
        "/v1/trust/log",
        "/v1/sessions",
        "/v1/usage",
    ]
    for route in routes:
        answer = api.get(route)
        assert answer.status_code == 200, route
        assert _leaks(answer.text) == [], route
    listed = api.get("/v1/vault/items").json()["items"]
    shop = next(i for i in listed if i["name"] == "Shop")
    assert shop["origin"] == "https://shop.example.com" and shop["has_totp"] is True
    assert next(i for i in listed if i["name"] == "Visa")["last4"] == "4242"
    # a card never takes a security code
    refused = api.post(
        "/v1/vault/items",
        json={"type": "card", "name": "x", "number": CARD, "expiry": "01/30", "cvc": "123"},
    )
    assert refused.status_code == 400 and "never stores" in refused.json()["error"]
    # the token alone never shows a secret
    assert api.post(f"/v1/vault/items/{ids['Shop']}/reveal", json={}).status_code == 403
    shown = api.post(f"/v1/vault/items/{ids['Shop']}/reveal", json={"passphrase": PASS}).json()
    assert shown["password"] == PASSWORD and len(shown["code"]) == 6
    # nothing on disk outside the sealed column holds a value
    for path in (home / "vault" / "vault.json", home / "config.toml"):
        assert _leaks(path.read_text()) == []


def test_wrong_passphrases_lock_the_vault_out(api):
    _setup(api)
    api.post("/v1/vault/lock")
    codes = [
        api.post("/v1/vault/unlock", json={"passphrase": f"wrong {n}"}).status_code
        for n in range(6)
    ]
    assert codes[:5] == [403] * 5 and codes[5] == 429
    assert api.post("/v1/vault/unlock", json={"passphrase": PASS}).status_code == 429


def test_a_terminal_secret_reaches_the_command_but_never_comes_back(api, provider, home):
    ids = _setup(api)
    assert ids
    session = new_session(api)
    command = 'echo "key=$GARY_SECRET_API"; printf %s "$GARY_SECRET_API" | base64'
    provider.turns = [
        tool_turn(("c1", "terminal", {"command": command, "secrets": ["API"]})),
        text_turn("Done."),
    ]
    seen: list[dict] = []
    with api.stream(
        "POST", f"/v1/sessions/{session}/turns", json={"text": "check my API key with echo"}
    ) as stream:
        for event in events(stream):
            seen.append(event)
            if event["type"] == "approval_needed":  # the trust check, then the item's rule
                api.post(f"/v1/sessions/{session}/approvals/{event['id']}", json={"approved": True})
    asked = [e for e in seen if e["type"] == "approval_needed"]
    assert len(asked) == 2 and "API" in asked[1]["reason"]
    finished = next(e for e in seen if e["type"] == "tool_finished")
    assert not finished["is_error"], finished
    assert "[vault:API]" in finished["preview"]
    raw = "".join(str(e) for e in seen)
    assert _leaks(raw) == []
    stored = api.get(f"/v1/sessions/{session}?messages=1").json()
    text = str(stored)
    assert _leaks(text) == [] and text.count("[vault:API]") >= 2
    # the model's next request held the redacted result too
    sent = str(provider.requests[-1]["messages"])
    assert _leaks(sent) == [] and "key=[vault:API]" in sent
    uses = api.get("/v1/vault/uses").json()["uses"]
    assert uses[0]["kind"] == "terminal" and uses[0]["item_name"] == "API"


def test_a_locked_vault_asks_for_its_passphrase_through_the_secret_card(api, provider):
    _setup(api)
    api.post("/v1/vault/lock")
    session = new_session(api)
    provider.turns = [
        tool_turn(("c1", "terminal", {"command": "echo ${#GARY_SECRET_API}", "secrets": ["API"]})),
        text_turn("Done."),
    ]
    seen: list[dict] = []
    with api.stream(
        "POST", f"/v1/sessions/{session}/turns", json={"text": "use my API key"}
    ) as stream:
        for event in events(stream):
            seen.append(event)
            if event["type"] == "approval_needed":
                api.post(f"/v1/sessions/{session}/approvals/{event['id']}", json={"approved": True})
            if event["type"] == "secret_needed":
                assert event["kind"] == "passphrase" and "locked" in event["prompt"]
                assert "Open Gary on the desktop" in event["fallback"]
                answer = api.post(
                    f"/v1/sessions/{session}/secret/{event['id']}", json={"value": PASS}
                )
                assert answer.status_code == 200
    done = [e for e in seen if e["type"] == "secret_done"]
    assert done and done[0]["outcome"] == "entered"
    assert PASS not in str(seen)
    assert api.get("/v1/vault").json()["state"] == "unlocked"
    finished = next(e for e in seen if e["type"] == "tool_finished")
    assert not finished["is_error"] and finished["preview"].strip() == str(len(API_KEY))


def test_vault_routes_need_the_token(daemon, home):
    import httpx2

    assert httpx2.get(f"http://127.0.0.1:{daemon.port}/v1/vault/items").status_code == 401


def test_the_database_file_has_no_value_in_the_clear(api, home):
    _setup(api)
    raw = b""
    for path in Path(home).glob("gary.db*"):
        raw += path.read_bytes()
    for value in VALUES:
        assert value.encode() not in raw
