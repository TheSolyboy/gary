"""Telegram and Discord against fake servers that speak their protocols (the Bot API over HTTP,
Discord's REST API and its gateway over a real WebSocket): the allow-list, which session a chat
is, long answers in pieces, approvals by button, images as attachments, the test message, and
coming back after the connection drops. No real bots: those are tried with real tokens later.
"""

from __future__ import annotations

import asyncio
import base64
import json
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from gary.channels.base import NOT_ALLOWED, Sessions, chunks
from gary.channels.ws import CLOSE, PING, TEXT, accept_key, frame, read_frame
from gary.config import ConfigError, parse_config
from gary.configedit import ChangeError, ConfigEditor
from gary.server.http import HttpServer, Request, Response
from tests import test_serve as serve
from tests.conftest import JUDGE_TOML, text_turn, tool_turn

TOKEN = "123:fake-telegram-token"
DTOKEN = "fake.discord.token"
ALLOWED = "111"
STRANGER = "999"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def wait_for(check: Callable[[], Any], seconds: float = 8.0) -> Any:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timed out waiting")


# the pieces ----------------------------------------------------------------------------------


def test_long_answers_are_cut_where_they_read_well():
    text = ("word " * 300 + "\n\n") * 6
    pieces = chunks(text, 1000)
    assert all(len(p) <= 1000 for p in pieces)
    assert "".join(p.replace(" ", "").replace("\n", "") for p in pieces) == text.replace(
        " ", ""
    ).replace("\n", "")
    assert chunks("short", 4000) == ["short"]
    assert chunks("x" * 2500, 1000) == ["x" * 1000, "x" * 1000, "x" * 500]


def test_channels_in_the_config(home):
    config = parse_config(home, "")
    assert config.channels["telegram"].enabled is False and config.channels["discord"].allow == ()
    config = parse_config(home, "[channels.telegram]\nenabled = true\nallow = [111, 222]\n")
    assert config.channels["telegram"].allow == ("111", "222")
    with pytest.raises(ConfigError, match="knows"):
        parse_config(home, "[channels.slack]\n")
    with pytest.raises(ConfigError, match="user ids"):
        parse_config(home, '[channels.telegram]\nallow = ["@someone"]\n')
    with pytest.raises(ConfigError, match="not one of the agents"):
        parse_config(home, '[channels.discord]\nagent = "nobody"\n')


def test_channels_are_edited_like_the_rest(home):
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text("# mine\n", encoding="utf-8")
    editor = ConfigEditor(home)
    config, restart = editor.change(
        {"channels": {"telegram": {"enabled": True, "allow": ["111", " 222 "]}}}
    )
    assert restart == [] and config.channels["telegram"].allow == ("111", "222")
    assert "# mine" in (home / "config.toml").read_text(encoding="utf-8")
    with pytest.raises(ChangeError, match="number"):
        editor.change({"channels": {"telegram": {"allow": ["@me"]}}})


def test_which_session_a_chat_is_survives_a_restart(home):
    home.mkdir(parents=True, exist_ok=True)
    Sessions(home).set("telegram:111", "s1")
    assert Sessions(home).get("telegram:111") == "s1"
    assert (home / "channels.json").stat().st_mode & 0o777 == 0o600


# fake servers --------------------------------------------------------------------------------


class Loop:
    """An event loop in a thread, for the fake servers."""

    def __init__(self) -> None:
        self.servers: list[Any] = []
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()

    def run(self, coro: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(10)

    def call(self, fn: Callable[..., Any], *args: Any) -> None:
        self.loop.call_soon_threadsafe(fn, *args)

    def close(self) -> None:
        async def shut() -> None:
            for server in self.servers:
                if isinstance(server, HttpServer):
                    await server.aclose()
                else:
                    server.close()

        self.run(shut())
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)


class FakeTelegram:
    """The Bot API methods Gary uses, recorded."""

    def __init__(self, loop: Loop) -> None:
        self.loop = loop
        self.updates: list[dict[str, Any]] = []
        self.next_id = 1
        self.sent: list[dict[str, Any]] = []
        self.answers: list[dict[str, Any]] = []
        self.edits: list[dict[str, Any]] = []
        self.fail_polls = 0
        self.server = HttpServer(self.handle)
        self.port = loop.run(self.server.start("127.0.0.1", 0))
        loop.servers.append(self.server)
        self.url = f"http://127.0.0.1:{self.port}"

    def push(self, update: dict[str, Any]) -> None:
        def add() -> None:
            self.updates.append({"update_id": self.next_id, **update})
            self.next_id += 1

        self.loop.call(add)

    def message(self, user: str, text: str = "", **more: Any) -> None:
        self.push(
            {
                "message": {
                    "message_id": 1,
                    "from": {"id": int(user)},
                    "chat": {"id": int(user)},
                    "text": text,
                    **more,
                }
            }
        )

    def texts(self, chat: str = ALLOWED) -> list[str]:
        return [m["text"] for m in self.sent if str(m["chat_id"]) == chat]

    async def handle(self, request: Request) -> Response:
        if request.path.startswith(f"/file/bot{TOKEN}/"):
            return Response(200, body=PNG, headers={"content-type": "image/png"})
        prefix, _, method = request.path.rpartition("/")
        if prefix != f"/bot{TOKEN}":
            return Response(401, {"ok": False, "description": "Unauthorized"})
        params = request.json() if request.body else {}
        if method == "getMe":
            return Response(200, {"ok": True, "result": {"id": 1, "username": "gary_test_bot"}})
        if method == "getUpdates":
            if self.fail_polls:
                self.fail_polls -= 1
                return Response(502, {"ok": False, "description": "Bad Gateway"})
            for _ in range(10):
                pending = [u for u in self.updates if u["update_id"] >= params.get("offset", 0)]
                if pending:
                    return Response(200, {"ok": True, "result": pending})
                await asyncio.sleep(0.05)
            return Response(200, {"ok": True, "result": []})
        if method == "sendMessage":
            self.sent.append(params)
            return Response(
                200,
                {
                    "ok": True,
                    "result": {
                        "message_id": len(self.sent),
                        "chat": {"id": params["chat_id"]},
                        "text": params["text"],
                    },
                },
            )
        if method == "answerCallbackQuery":
            self.answers.append(params)
            return Response(200, {"ok": True, "result": True})
        if method == "editMessageText":
            self.edits.append(params)
            return Response(200, {"ok": True, "result": True})
        if method == "getFile":
            return Response(
                200, {"ok": True, "result": {"file_path": "photos/p.png", "file_size": len(PNG)}}
            )
        return Response(200, {"ok": True, "result": True})


@pytest.fixture
def fakes():
    loop = Loop()
    yield loop
    loop.close()


def channel_config(
    telegram_url: str = "", discord: tuple[str, str] | None = None, allow: str = ALLOWED
) -> str:
    text = 'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\nvision = true\n' + JUDGE_TOML
    if telegram_url:
        text += (
            f'[channels.telegram]\nenabled = true\nallow = [{allow}]\napi_url = "{telegram_url}"\n'
        )
    if discord:
        text += (
            f"[channels.discord]\nenabled = true\nallow = [{allow}]\n"
            f'api_url = "{discord[0]}"\ngateway_url = "{discord[1]}"\n'
        )
    return text


provider = serve.provider
api = serve.api


@pytest.fixture
def telegram(provider, home, fakes, monkeypatch):
    fake = FakeTelegram(fakes)
    (home / "config.toml").write_text(channel_config(fake.url), encoding="utf-8")
    monkeypatch.setenv("GARY_TELEGRAM_TOKEN", TOKEN)
    return fake


@pytest.fixture
def daemon(provider):
    running = serve.Daemon().start()
    yield running
    running.close()


def test_telegram_answers_allowed_users_only(telegram, provider, daemon, api):
    status = wait_for(
        lambda: (
            api.get("/v1/channels").json()["channels"][0]["connected"]
            and api.get("/v1/channels").json()
        )
    )
    assert status["channels"][0]["bot"] == "@gary_test_bot"
    assert TOKEN not in json.dumps(status)

    telegram.message(STRANGER, "hello")
    provider.turns = [text_turn("Hi there.")]
    time.sleep(0.6)
    assert telegram.sent == [] and provider.requests == []

    telegram.message(ALLOWED, "hello")
    wait_for(lambda: "Hi there." in telegram.texts())
    session_id = Sessions(daemon_home(api)).get(f"telegram:{ALLOWED}")
    assert session_id and api.get(f"/v1/sessions/{session_id}").json()["message_count"] == 2

    # a long answer arrives in pieces Telegram takes
    provider.turns = [text_turn(("A line of a long answer. " * 20 + "\n\n") * 20)]
    telegram.message(ALLOWED, "tell me everything")
    wait_for(lambda: len(telegram.texts()) >= 3)
    assert all(len(t) <= 4096 for t in telegram.texts())

    # /new starts another session
    telegram.message(ALLOWED, "/new")
    wait_for(lambda: any(t.startswith("New session") for t in telegram.texts()))
    assert Sessions(daemon_home(api)).get(f"telegram:{ALLOWED}") != session_id


def daemon_home(api: httpx2.Client):
    from pathlib import Path

    return Path(api.get("/v1/config").json()["path"]).parent


def test_telegram_approvals_come_as_buttons_only_allowed_users_can_press(
    telegram, provider, daemon, api, tmp_path
):
    wait_for(lambda: api.get("/v1/channels").json()["channels"][0]["connected"])
    target = tmp_path / "nothing-here"
    provider.turns = [
        tool_turn(("t1", "terminal", {"command": f"rm -rf {target}"})),
        text_turn("Removed it."),
    ]
    telegram.message(ALLOWED, "clean up")
    asked = wait_for(lambda: [m for m in telegram.sent if "reply_markup" in m])
    buttons = asked[0]["reply_markup"]["inline_keyboard"][0]
    approve = buttons[0]["callback_data"]
    assert approve.startswith("a:") and buttons[1]["callback_data"].startswith("d:")

    message = {"message_id": 7, "chat": {"id": int(ALLOWED)}, "text": asked[0]["text"]}
    telegram.push(
        {
            "callback_query": {
                "id": "q1",
                "from": {"id": int(STRANGER)},
                "data": approve,
                "message": message,
            }
        }
    )
    wait_for(lambda: telegram.answers)
    assert telegram.answers[0]["text"] == NOT_ALLOWED
    assert "Removed it." not in telegram.texts()

    telegram.push(
        {
            "callback_query": {
                "id": "q2",
                "from": {"id": int(ALLOWED)},
                "data": approve,
                "message": message,
            }
        }
    )
    wait_for(lambda: "Removed it." in telegram.texts())
    assert telegram.answers[1]["text"] == "Approved."
    assert telegram.edits and telegram.edits[0]["text"].endswith("Approved.")


def test_telegram_photos_go_in_as_attachments(telegram, provider, daemon, api):
    wait_for(lambda: api.get("/v1/channels").json()["channels"][0]["connected"])
    provider.turns = [text_turn("A tiny picture.")]
    telegram.message(
        ALLOWED, "", caption="what is this?", photo=[{"file_id": "f1", "file_size": 70}]
    )
    wait_for(lambda: "A tiny picture." in telegram.texts())
    sent = provider.requests[0]["messages"][-1]["content"]
    assert any(block["type"] == "image" for block in sent)
    assert any(block.get("text") == "what is this?" for block in sent)


def test_telegram_comes_back_after_errors_and_sends_a_test_message(telegram, provider, daemon, api):
    wait_for(lambda: api.get("/v1/channels").json()["channels"][0]["connected"])
    telegram.fail_polls = 1
    failed = wait_for(lambda: api.get("/v1/channels").json()["channels"][0]["last_error"])
    assert "Bad Gateway" in failed
    provider.turns = [text_turn("Back again.")]
    telegram.message(ALLOWED, "are you there?")
    wait_for(lambda: "Back again." in telegram.texts(), seconds=10)

    sent = api.post("/v1/channels/telegram/test").json()
    assert sent["sent_to"] == ALLOWED
    assert any("test" in t for t in telegram.texts())


def test_switching_a_channel_off_and_on_needs_no_restart(telegram, provider, daemon, api):
    wait_for(lambda: api.get("/v1/channels").json()["channels"][0]["connected"])
    off = api.patch("/v1/config", json={"channels": {"telegram": {"enabled": False}}}).json()
    assert off["restart"] == [] and off["channels"][0]["running"] is False
    on = api.patch("/v1/config", json={"channels": {"telegram": {"enabled": True}}}).json()
    assert on["channels"][0]["running"] is True
    wait_for(lambda: api.get("/v1/channels").json()["channels"][0]["connected"])


def test_an_empty_allow_list_answers_nobody(provider, home, fakes, monkeypatch, api_factory=None):
    fake = FakeTelegram(fakes)
    (home / "config.toml").write_text(channel_config(fake.url, allow=""), encoding="utf-8")
    monkeypatch.setenv("GARY_TELEGRAM_TOKEN", TOKEN)
    running = serve.Daemon().start()
    try:
        provider.turns = [text_turn("nobody should see this")]
        wait_for(lambda: fake.updates == [] or True)
        time.sleep(0.4)
        fake.message(ALLOWED, "hello")
        time.sleep(0.8)
        assert fake.sent == [] and provider.requests == []
    finally:
        running.close()


# Discord -------------------------------------------------------------------------------------


class FakeDiscord:
    """Discord's REST endpoints Gary uses, and a gateway that speaks WebSocket."""

    def __init__(self, loop: Loop) -> None:
        self.loop = loop
        self.posts: list[tuple[str, dict[str, Any]]] = []
        self.received: list[dict[str, Any]] = []  # what Gary sent on the gateway
        self.connections = 0
        self.writer: asyncio.StreamWriter | None = None
        self.seq = 0
        self.rest = HttpServer(self.handle)
        self.port = loop.run(self.rest.start("127.0.0.1", 0))
        self.gateway = loop.run(asyncio.start_server(self.connect, "127.0.0.1", 0))
        loop.servers += [self.rest, self.gateway]
        gport = self.gateway.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.gateway_url = f"ws://127.0.0.1:{gport}/"

    async def handle(self, request: Request) -> Response:
        if request.headers.get("authorization") != f"Bot {DTOKEN}":
            return Response(401, {"message": "401: Unauthorized"})
        body = request.json() if request.body else {}
        self.posts.append((request.path, body))
        if request.path == "/users/@me/channels":
            return Response(200, {"id": "dm-" + body["recipient_id"]})
        if request.path.endswith("/messages"):
            return Response(200, {"id": str(len(self.posts)), **body})
        return Response(204, body=b"", headers={"content-type": "application/json"})

    async def connect(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        key = [
            line.split(":", 1)[1].strip()
            for line in head.decode().split("\r\n")
            if line.lower().startswith("sec-websocket-key")
        ][0]
        writer.write(
            (
                "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n"
            ).encode()
        )
        self.connections += 1
        self.writer = writer
        await self.send_raw({"op": 10, "d": {"heartbeat_interval": 1000}})
        try:
            while True:
                _, opcode, data = await read_frame(reader)
                if opcode == CLOSE:
                    break
                if opcode == PING:
                    continue
                event = json.loads(data)
                self.received.append(event)
                if event["op"] == 1:
                    await self.send_raw({"op": 11})
                elif event["op"] == 2:
                    await self.dispatch(
                        "READY",
                        {
                            "user": {"id": "42", "username": "garybot"},
                            "session_id": "sess-1",
                            "resume_gateway_url": self.gateway_url,
                        },
                    )
                elif event["op"] == 6:
                    await self.dispatch("RESUMED", {})
        except Exception:
            pass

    async def send_raw(self, event: dict[str, Any]) -> None:
        assert self.writer is not None
        self.writer.write(frame(TEXT, json.dumps(event).encode(), masked=False))
        await self.writer.drain()

    async def dispatch(self, kind: str, data: dict[str, Any]) -> None:
        self.seq += 1
        await self.send_raw({"op": 0, "t": kind, "s": self.seq, "d": data})

    def push(self, kind: str, data: dict[str, Any]) -> None:
        self.loop.run(self.dispatch(kind, data))

    def drop(self) -> None:
        async def close() -> None:
            assert self.writer is not None
            self.writer.write(frame(CLOSE, (4000).to_bytes(2, "big"), masked=False))
            await self.writer.drain()
            self.writer.close()

        self.loop.run(close())

    def contents(self, channel: str) -> list[str]:
        return [
            body.get("content", "")
            for path, body in self.posts
            if path == f"/channels/{channel}/messages"
        ]


@pytest.fixture
def discord(provider, home, fakes, monkeypatch):
    fake = FakeDiscord(fakes)
    (home / "config.toml").write_text(
        channel_config(discord=(fake.url, fake.gateway_url)), encoding="utf-8"
    )
    monkeypatch.setenv("GARY_DISCORD_TOKEN", DTOKEN)
    return fake


def dm(user: str, text: str, channel: str = "500", **more: Any) -> dict[str, Any]:
    return {"id": "m1", "channel_id": channel, "author": {"id": user}, "content": text, **more}


def test_discord_over_the_gateway_answers_dms_and_mentions(discord, provider, daemon, api):
    status = wait_for(
        lambda: (
            api.get("/v1/channels").json()["channels"][1]["connected"]
            and api.get("/v1/channels").json()
        )
    )
    assert status["channels"][1]["bot"] == "garybot"
    identify = [e for e in discord.received if e["op"] == 2][0]
    assert identify["d"]["token"] == DTOKEN and identify["d"]["intents"] & (1 << 15)
    assert DTOKEN not in json.dumps(status)

    discord.push("MESSAGE_CREATE", dm(STRANGER, "hello"))
    provider.turns = [text_turn("Hi there."), text_turn("In the server.")]
    time.sleep(0.5)
    assert discord.contents("500") == []

    discord.push("MESSAGE_CREATE", dm(ALLOWED, "hello"))
    wait_for(lambda: "Hi there." in discord.contents("500"))

    # in a server channel: only when mentioned, and the mention is not part of the message
    discord.push("MESSAGE_CREATE", dm(ALLOWED, "not for the bot", channel="600", guild_id="9"))
    time.sleep(0.4)
    assert discord.contents("600") == []
    discord.push(
        "MESSAGE_CREATE",
        dm(ALLOWED, "<@42> are you there?", channel="600", guild_id="9", mentions=[{"id": "42"}]),
    )
    wait_for(lambda: "In the server." in discord.contents("600"))
    assert provider.requests[-1]["messages"][-1]["content"][0]["text"] == "are you there?"

    # long answers in pieces of at most 2000
    provider.turns = [text_turn("Words, words, words. " * 400)]
    discord.push("MESSAGE_CREATE", dm(ALLOWED, "talk"))
    wait_for(lambda: len(discord.contents("500")) >= 4)
    assert all(len(c) <= 2000 for c in discord.contents("500"))


def test_discord_approvals_and_resuming_after_a_drop(discord, provider, daemon, api, tmp_path):
    wait_for(lambda: api.get("/v1/channels").json()["channels"][1]["connected"])
    target = tmp_path / "nothing-here"
    provider.turns = [
        tool_turn(("t1", "terminal", {"command": f"rm -rf {target}"})),
        text_turn("Removed it."),
    ]
    discord.push("MESSAGE_CREATE", dm(ALLOWED, "clean up"))
    asked = wait_for(lambda: [b for p, b in discord.posts if b.get("components")])
    custom = asked[0]["components"][0]["components"][0]["custom_id"]
    press = {
        "id": "i1",
        "token": "itok",
        "type": 3,
        "data": {"custom_id": custom},
        "message": {"content": asked[0]["content"]},
    }
    discord.push("INTERACTION_CREATE", {**press, "member": {"user": {"id": STRANGER}}})
    refused = wait_for(
        lambda: [b for p, b in discord.posts if p == "/interactions/i1/itok/callback"]
    )
    assert refused[0]["type"] == 4 and refused[0]["data"]["flags"] == 64
    discord.push("INTERACTION_CREATE", {**press, "id": "i2", "member": {"user": {"id": ALLOWED}}})
    wait_for(lambda: "Removed it." in discord.contents("500"))
    updated = [b for p, b in discord.posts if p == "/interactions/i2/itok/callback"][0]
    assert updated["type"] == 7 and updated["data"]["content"].endswith("Approved.")

    # the gateway drops: Gary resumes the same session and goes on answering
    discord.drop()
    wait_for(lambda: discord.connections == 2, seconds=10)
    resume = wait_for(lambda: [e for e in discord.received if e["op"] == 6])
    assert resume[0]["d"]["session_id"] == "sess-1" and resume[0]["d"]["seq"] >= 1
    provider.turns = [text_turn("Still here.")]
    wait_for(lambda: api.get("/v1/channels").json()["channels"][1]["connected"])
    discord.push("MESSAGE_CREATE", dm(ALLOWED, "still there?"))
    wait_for(lambda: "Still here." in discord.contents("500"))

    sent = api.post("/v1/channels/discord/test").json()
    assert sent["sent_to"] == ALLOWED
    assert any("test" in c for c in discord.contents(f"dm-{ALLOWED}"))
