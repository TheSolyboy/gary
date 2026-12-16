"""What Telegram and Discord share: who may talk to Gary, which session a chat is, and how a turn
runs and is answered.

A turn from a channel runs through the daemon's own TurnHub, like one from the app, so the app
can watch it live and the session is an ordinary Gary session. The answer goes back in pieces
the platform takes (text before a tool call is sent when the tool starts, the rest at the end),
an approval comes as two buttons only allowed users may press, and images sent to the bot go in
as attachments.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gary.agent import auto as auto_rules
from gary.configedit import write_atomic

HELP = (
    "This is Gary. Write to start a turn. /new starts a new session, /stop stops the turn "
    "that runs."
)
BUSY = "Still working on your last message. Send /stop to stop it."
NOT_ALLOWED = "Only the people on this bot's allow-list can answer that."


def chunks(text: str, limit: int) -> list[str]:
    """Split ``text`` into pieces of at most ``limit`` characters, at a paragraph, a line or a
    space where it can, so a long answer reads well across several messages."""
    text = text.strip()
    out: list[str] = []
    while len(text) > limit:
        cut = -1
        for sep in ("\n\n", "\n", " "):
            cut = text.rfind(sep, 0, limit)
            if cut > limit // 3:
                break
        if cut <= 0:
            cut = limit
        out.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        out.append(text)
    return out


@dataclass
class ChannelStatus:
    enabled: bool = False
    connected: bool = False
    bot: str | None = None
    last_error: str | None = None
    last_error_at: float | None = None
    started_at: float | None = None

    def failed(self, error: str) -> None:
        self.connected = False
        self.last_error = error[:300]
        self.last_error_at = time.time()


@dataclass
class Incoming:
    """One message to the bot."""

    chat: str  # where to answer: a Telegram chat id or a Discord channel id
    user: str  # who wrote it
    text: str
    files: list[tuple[str, bytes, str]] = field(default_factory=list)  # name, data, media type


class Sessions:
    """Which Gary session each chat is in: ``channels.json`` in the Gary home."""

    def __init__(self, home: Path) -> None:
        self.path = Path(home) / "channels.json"

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {str(k): str(v) for k, v in data.items()}
        except (OSError, ValueError, AttributeError):
            return {}

    def get(self, key: str) -> str | None:
        return self._read().get(key)

    def set(self, key: str, session_id: str) -> None:
        data = self._read()
        data[key] = session_id
        write_atomic(self.path, json.dumps(data, indent=1), mode=0o600)


class Channel:
    """A chat platform Gary answers on. Subclasses talk to the platform; this class decides."""

    name = "channel"
    limit = 4000  # characters per message

    def __init__(self, settings: Any, token: str, app: Any) -> None:
        self.settings = settings
        self.token = token
        self.app = app
        self.status = ChannelStatus(enabled=True)
        self.sessions = Sessions(app.runtime.config.home)
        self._task: asyncio.Task[None] | None = None
        self._turns: dict[str, asyncio.Task[None]] = {}  # chat -> the turn running there
        self._buttons: dict[str, tuple[str, str]] = {}  # button key -> (session, approval id)
        # chat -> (session, question id, choices) while the model waits for an answer there
        self._questions: dict[str, tuple[str, str, list[str]]] = {}
        self._counter = itertools.count(1)

    # what each platform implements ---------------------------------------------------------

    async def run(self) -> None:
        """Connect and receive until cancelled, reconnecting on errors."""
        raise NotImplementedError

    async def send(self, chat: str, text: str) -> None:
        raise NotImplementedError

    async def ask(self, chat: str, text: str, key: str) -> Any:
        """Send ``text`` with Approve and Deny buttons that carry ``key``."""
        raise NotImplementedError

    async def typing(self, chat: str) -> None:
        """Show that Gary is working, where the platform has a way to."""

    async def send_test(self) -> str:
        """Send a test message to the first allowed user; returns where it went."""
        raise NotImplementedError

    # lifecycle ------------------------------------------------------------------------------

    def start(self) -> None:
        self.status.started_at = time.time()
        self._task = asyncio.create_task(self._supervise())

    async def _supervise(self) -> None:
        delay = 1.0
        while True:
            try:
                await self.run()
                delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # report it and try again, more slowly each time
                self.status.failed(f"{type(exc).__name__}: {exc}")
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60.0)

    async def stop(self) -> None:
        for task in [self._task, *self._turns.values()]:
            if task is not None:
                task.cancel()
        for task in [self._task, *self._turns.values()]:
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self.status.connected = False

    # deciding -------------------------------------------------------------------------------

    def allowed(self, user: str) -> bool:
        """Only the people on the allow-list; with an empty list nobody."""
        return str(user) in {str(u) for u in self.settings.allow}

    def agent(self) -> Any:
        return self.app.runtime.config.agent(self.settings.agent)

    def _session(self, chat: str, *, new: bool = False) -> str:
        key = f"{self.name}:{chat}"
        store = self.app.store
        current = None if new else self.sessions.get(key)
        if current and store.get_session(current):
            return current
        agent = self.agent()
        profile = self.app.runtime.config.profile if agent.id == "gary" else agent.id
        # a new chat starts in Auto when the agent's new chats do (docs/design/auto.md)
        model, auto = auto_rules.new_chat(self.app.runtime.config, agent.id)
        session = store.create_session(model=model, cwd="", profile=profile, auto=auto)
        if agent.effort and agent.effort != self.app.runtime.config.effort:
            store.set_effort(session.id, agent.effort)
        self.sessions.set(key, session.id)
        return session.id

    async def handle(self, message: Incoming) -> None:
        """A message to the bot: ignored unless allowed, a command, or a turn."""
        if not self.allowed(message.user):
            return
        command = message.text.strip().split(maxsplit=1)[0].lower() if message.text.strip() else ""
        command = command.split("@")[0]
        if command in ("/start", "/help"):
            await self.send(message.chat, HELP)
            return
        if command == "/new":
            running = self._turns.get(message.chat)
            if running and not running.done():
                await self.send(message.chat, BUSY)
                return
            self._session(message.chat, new=True)
            await self.send(message.chat, f"New session with {self.agent().name}.")
            return
        if command == "/stop":
            session_id = self.sessions.get(f"{self.name}:{message.chat}")
            stopped = bool(session_id) and await self.app.hub.interrupt(session_id)
            await self.send(message.chat, "Stopped." if stopped else "Nothing is running.")
            return
        running = self._turns.get(message.chat)
        if running and not running.done() and message.chat in self._questions and message.text:
            self._answer(message.chat, message.text)
            return
        if running and not running.done():
            await self.send(message.chat, BUSY)
            return
        if not message.text.strip() and not message.files:
            return
        self._turns[message.chat] = asyncio.create_task(self._turn(message))

    async def _turn(self, message: Incoming) -> None:
        from gary.attachments import AttachmentError
        from gary.server.http import HttpError

        session_id = self._session(message.chat)
        try:
            uploads = self.app.runtime.agent.uploads
            ids = [uploads.save(name, data, kind).id for name, data, kind in message.files]
            blocks = self.app._attach(self.app.store.get_session(session_id), ids)
            turn = self.app.hub.start(
                session_id,
                message.text,
                None,
                blocks,
                speaker=f"channel:{self.name}:{message.user}",  # an allow-listed human
            )
        except (AttachmentError, HttpError) as exc:
            await self.send(message.chat, str(exc))
            return
        await self.follow(message.chat, session_id, turn)

    async def follow(self, chat: str, session_id: str, turn: Any) -> None:
        """Answer a turn's events on the platform."""
        text: list[str] = []
        typing_at = 0.0

        async def flush() -> None:
            body = "".join(text).strip()
            text.clear()
            for piece in chunks(body, self.limit):
                await self.send(chat, piece)

        async for _, kind, event in turn.stream():
            if time.monotonic() - typing_at > 4:
                typing_at = time.monotonic()
                with contextlib.suppress(Exception):
                    await self.typing(chat)
            if kind == "text_delta":
                text.append(str(event.get("text", "")))
            elif kind == "tool_started":
                await flush()
            elif kind == "approval_needed":
                await flush()
                key = str(next(self._counter))
                self._buttons[key] = (session_id, str(event["id"]))
                summary = event.get("summary") or event.get("name")
                what = event.get("name", "action")
                reason = event.get("reason", "")
                if event.get("trust_reason") and event["trust_reason"] != reason:
                    reason = f"{reason}. {event['trust_reason']}"
                await self.ask(chat, f"Approve this {what}?\n{summary}\n({reason})", key)
            elif kind == "secret_needed":
                # a chat can't take a value the model must never see: the owner continues in
                # the app or the web UI, and the request times out by itself otherwise
                await flush()
                await self.send(
                    chat, f"{event.get('prompt', '')}\n{event.get('fallback', '')}".strip()
                )
            elif kind == "clarify_needed":
                await flush()
                choices = [str(c) for c in event.get("choices") or []]
                self._questions[chat] = (session_id, str(event["id"]), choices)
                lines = [str(event.get("question", ""))]
                lines += [f"{n}. {c}" for n, c in enumerate(choices, start=1)]
                lines.append("Reply with a number or your own answer.")
                await self.send(chat, "\n".join(lines))
            elif kind == "tool_finished" and chat in self._questions:
                if self._questions[chat][1] == str(event.get("id")):
                    del self._questions[chat]  # answered somewhere else
            elif kind == "turn_error":
                await flush()
                await self.send(chat, f"Something went wrong: {event.get('message', '')}")
            elif kind == "interrupted":
                await flush()
                await self.send(chat, "Stopped.")
        await flush()
        self._questions.pop(chat, None)

    def _answer(self, chat: str, text: str) -> None:
        """The next message after a question is its answer."""
        from gary.tools.clarify import choice_answer

        session_id, question_id, choices = self._questions.pop(chat)
        turn = self.app.hub.running(session_id)
        question = turn.questions.get(question_id) if turn else None
        if question is not None:
            question.resolve(choice_answer(text, choices))

    def answer(self, key: str, user: str, approved: bool) -> str:
        """A button was pressed. Returns what the button's message should now say."""
        if not self.allowed(user):
            return NOT_ALLOWED
        found = self._buttons.pop(key, None)
        if found is None:
            return "That approval is no longer waiting."
        session_id, approval_id = found
        turn = self.app.hub.running(session_id)
        approval = turn.approvals.get(approval_id) if turn else None
        if approval is None:
            return "That approval is no longer waiting."
        approval.resolve(approved)
        return "Approved." if approved else "Denied."


Send = Callable[[str, str], Awaitable[None]]
