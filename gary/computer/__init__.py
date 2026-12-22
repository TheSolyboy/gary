"""Gary's computer: a browser in a hardened container that the agent drives with the
``computer`` tool and the owner can watch and take over. See docs/design/security.md §6.

Security, in the order a step meets it:
- Reads are free: screenshot, page, open, scroll, move, wait, typing into a field.
- A click, Enter or drag is described first (what element it lands on, the form it would send);
  one that submits, sends, buys, deletes or can't be told apart goes to the trust check. One that
  looks like paying always asks.
- Logins and cards are filled by the server from the Vault, after the trust check and an exact
  origin check, in one step the model doesn't watch. A card's security code comes from the owner
  through the secret input card and is never stored. Filled boxes are masked in every
  screenshot until the page changes; the text snapshot says "[filled from Vault]".
- While the owner has control, the agent's next step waits, and it is told only when.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import re
import time
from pathlib import Path
from typing import Any

from gary.computer.docker import (
    BLOCKED_RANGES,
    ComputerError,
    ComputerStopped,
    DockerComputer,
    docker_available,
)

READS = ("screenshot", "page", "open", "scroll", "move", "wait")
ACTING = ("click", "double_click", "triple_click", "key", "drag")
ACTIONS = (*READS, "type", *ACTING, "fill_login", "fill_card")

# words on a control that commit to something
COMMIT = re.compile(
    r"\b(send|submit|post|publish|delete|remove|confirm|sign ?up|register|subscribe|buy|order|"
    r"pay|purchase|checkout|book|reserve|transfer|save|apply|accept|agree|unsubscribe|cancel "
    r"(?:my )?(?:order|subscription|account))\b",
    re.IGNORECASE,
)
PAYMENT = re.compile(
    r"\b(pay|payment|purchase|buy now|place (?:your )?order|complete (?:the )?order|"
    r"confirm (?:the )?order|subscribe)\b",
    re.IGNORECASE,
)
THUMB = (320, 200)
OWNER = "\x00owner"  # the masks of what the owner typed (not one session's)


def classify(target: dict[str, Any] | None, action: str, combo: str = "") -> tuple[str, str]:
    """What a step does, from the element it lands on: ("free" | "checked" | "payment", why).

    Free: links, form fields, labels, options, and buttons that don't submit and say nothing
    that commits. Checked: a submit, Enter in a form field, anything committing, anything that
    can't be told apart. Payment: a committing step on a page or control about paying."""
    if action == "key" and combo.strip().lower() not in ("enter", "return", "ctrl+enter"):
        return "free", "a key that doesn't send"
    if target is None:
        return "checked", "nothing identifiable under the pointer"
    name = str(target.get("name") or "")
    committing = bool(COMMIT.search(name))
    submits = bool(target.get("submits")) or (action == "key" and bool(target.get("in_form")))
    # paying: a control that says so, or one that sends a form on a page with card fields
    paying = bool(PAYMENT.search(name)) and (committing or submits)
    paying = paying or (submits and bool(target.get("card_on_page")))
    if paying:
        return "payment", f"'{name or target.get('tag')}' looks like a payment"
    if submits or committing:
        return "checked", f"'{name or target.get('tag')}' sends or commits something"
    if action == "drag":
        return "checked", "a drag can move or drop something"
    tag = str(target.get("tag") or "")
    if target.get("field") or tag in ("a", "label", "option", "select", "summary"):
        return "free", "a link or a field"
    if target.get("framed"):  # often another site's box: cookies, a payment, a sign-up
        return "checked", f"'{name or tag}' is in a frame on the page"
    if tag in ("button", "input") or target.get("role") == "button":
        return "free", "a button that doesn't send a form"
    return "checked", f"an unclear control ({tag})"


def mask(png: bytes, boxes: list[list[float]]) -> bytes:
    """The screenshot with each box painted over (the fields the Vault filled)."""
    if not boxes:
        return png
    from PIL import Image, ImageDraw

    image = Image.open(io.BytesIO(png)).convert("RGB")
    draw = ImageDraw.Draw(image)
    for left, top, width, height in boxes:
        draw.rectangle([left - 2, top - 2, left + width + 2, top + height + 2], fill=(13, 10, 8))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def to_jpeg(png: bytes, size: tuple[int, int] | None = None, quality: int = 70) -> bytes:
    from PIL import Image

    image = Image.open(io.BytesIO(png)).convert("RGB")
    if size:
        image.thumbnail(size)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return out.getvalue()


class Computer:
    """One Gary's computer: the backend, the owner's control, masks, the action log."""

    def __init__(self, config: Any, store: Any) -> None:
        settings = config.computer
        self.config = config
        self.store = store
        self.settings = settings
        self.backend = DockerComputer(
            config.home,
            image=settings.image,
            name=settings.name,
            width=settings.width,
            height=settings.height,
            testsite=settings.testsite,
            memory_mb=settings.memory_mb,
        )
        self.log_dir = Path(config.home) / "computer" / "log"
        self._returned = asyncio.Event()
        self._returned.set()
        self.owner_since: float | None = None
        self.last_owner_span: tuple[float, float] | None = None
        self._masks: dict[str, tuple[str, list[list[float]]]] = {}  # session -> (url, boxes)
        self._typed: dict[str, str] = {"username": "", "password": ""}
        self._focus: dict[str, Any] | None = None
        self._last_used = time.time()
        self._idle_task: asyncio.Task[None] | None = None
        self.url = ""
        # what the owner typed while in control, kept only for "Save login to Vault"
        self.pending_offer: dict[str, Any] | None = None
        self.owner_texts: set[str] = set()
        self._run = ""  # what the owner has typed into the focused box so far, as one text
        self.tabs: list[dict[str, Any]] = []
        # what happened in the box (a crash, a message box) that the model hasn't been told yet
        self.notes: list[str] = []
        self._session = ""  # the session whose steps led to the page shown

    def reconfigure(self, config: Any) -> None:
        """Take changed [computer] settings into use without a restart. Turning it off stops a
        running box; a new size or image applies from the next start."""
        settings = config.computer
        was_on = self.enabled
        self.config, self.settings = config, settings
        backend = self.backend
        backend.image = settings.image
        backend.width, backend.height = settings.width, settings.height
        backend.memory_mb = settings.memory_mb
        if was_on and not settings.enabled:
            with contextlib.suppress(RuntimeError):  # no loop running: nothing is running
                asyncio.get_running_loop().create_task(self._stop_quietly())

    async def _stop_quietly(self) -> None:
        with contextlib.suppress(Exception):
            await self.backend.stop()

    # state ----------------------------------------------------------------------------------

    @property
    def enabled(self) -> bool:
        return bool(self.settings.enabled)

    @property
    def owner_control(self) -> bool:
        return not self._returned.is_set()

    async def state(self) -> dict[str, Any]:
        running = False
        with contextlib.suppress(ComputerError, OSError):
            running = await self.backend.running()
        return {
            "enabled": self.enabled,
            "docker": docker_available(),
            "running": running,
            "owner_control": self.owner_control,
            "url": self.url,
            "size": [self.settings.width, self.settings.height],
            "idle_minutes": self.settings.idle_minutes,
            "blocked_ranges": list(BLOCKED_RANGES),
            "container": self.backend.name,
            "image": self.backend.image,
        }

    async def ensure(self, session_id: str = "", reopen: bool = False) -> None:
        """Have the box running. With ``reopen``, one that had stopped (idle, or killed) shows
        this session's last page again, so the step that comes next has something to work on."""
        self._last_used = time.time()
        fresh = await self.backend.start()
        if fresh:
            url, same = self.url, session_id == self._session
            self.url = ""
            if reopen and same and url.startswith(("http://", "https://")):
                await self.call({"op": "open", "url": url})
                self.notes.append(
                    f"Gary's computer had stopped and was started again; {url} was opened again. "
                    "Saved sign-ins are kept, anything typed into the page is gone, and old [ref] "
                    "numbers don't count any more."
                )
        self._session = session_id or self._session
        if self._idle_task is None or self._idle_task.done():
            self._idle_task = asyncio.get_running_loop().create_task(self._idle())

    async def _idle(self) -> None:
        while True:
            await asyncio.sleep(30)
            idle = time.time() - self._last_used
            if idle > self.settings.idle_minutes * 60 and not self.owner_control:
                with contextlib.suppress(Exception):
                    await self.backend.stop()
                return

    async def call(self, request: dict[str, Any], timeout: float = 30) -> dict[str, Any]:  # noqa: ASYNC109
        self._last_used = time.time()
        try:
            answer = await self.backend.call(request, timeout)
        except ComputerError as exc:
            self._keep_notes(exc.notes)
            raise
        self._keep_notes(answer.pop("notes", None) or [])
        if answer.get("url"):
            self.url = str(answer["url"])
        return answer

    def _keep_notes(self, notes: list[str]) -> None:
        # the live view's requests bring some too: they wait here for the model's next step
        self.notes += [n for n in notes if n not in self.notes]
        del self.notes[:-6]

    def take_notes(self) -> str:
        notes, self.notes = self.notes, []
        return "".join(f"{n}\n" for n in notes)

    # the owner's control --------------------------------------------------------------------

    def take_over(self) -> None:
        if self.owner_control:
            return
        self._returned.clear()
        self.owner_since = time.time()
        self._typed = {"username": "", "password": ""}

    def give_back(self) -> dict[str, Any]:
        """Back to Gary. Returns the login the owner typed, if any (for "Save login to
        Vault"); it never goes to the model."""
        if not self.owner_control:
            return {}
        start = self.owner_since or time.time()
        self.last_owner_span = (start, time.time())
        self.owner_since = None
        self._returned.set()
        offer = dict(self._typed)
        offer["origin"] = re.sub(r"(https?://[^/]+).*", r"\1", self.url)
        return offer if offer.get("password") else {}

    async def wait_for_owner(self) -> str:
        """Before an agent step: wait while the owner has control, and say for how long."""
        if self.owner_control:
            await self._returned.wait()
        if self.last_owner_span:
            start, end = self.last_owner_span
            self.last_owner_span = None
            when = time.strftime("%H:%M:%S", time.localtime(start))
            until = time.strftime("%H:%M:%S", time.localtime(end))
            return f"The owner had control from {when} to {until}. Look at the page again.\n"
        return ""

    async def owner_input(self, event: dict[str, Any]) -> None:
        if not self.owner_control:
            raise ComputerError("Take over first.")
        kind = event.get("kind")
        if kind == "click":
            x, y = float(event.get("x", 0)), float(event.get("y", 0))
            got = await self.call({"op": "describe", "x": x, "y": y})
            self._focus = got.get("target")
            self._run = ""
            await self.call({"op": "click", "x": x, "y": y, "button": event.get("button", "left")})
        elif kind == "type":
            text = str(event.get("text") or "")
            focus = self._focus or {}
            # the box the owner types into is the owner's: hidden from the model's snapshot,
            # masked in its screenshots, and its text removed from what tools return. Typed
            # straight in, it comes a few letters at a time: the run so far is what is hidden.
            marked = (await self.call({"op": "mark_focus"})).get("mark")
            if marked:
                self.add_masks(OWNER, str(marked.get("url") or self.url), [marked["box"]])
            if text:
                self._run += text
                self.owner_texts.add(self._run)
            if focus.get("password"):
                self._typed["password"] += text
            elif focus.get("field") and focus.get("type") in ("email", "text", ""):
                self._typed["username"] += text
            await self.call({"op": "type", "text": text})
        elif kind == "key":
            combo = str(event.get("combo") or "")
            last = combo.lower().replace(" ", "").split("+")[-1]
            if last == "backspace" and "+" not in combo:
                self._run = self._run[:-1]
                if self._run:
                    self.owner_texts.add(self._run)
                focus = self._focus or {}
                which = "password" if focus.get("password") else "username"
                self._typed[which] = self._typed[which][:-1]
            elif last not in ("shift", "arrowleft", "arrowright", "home", "end"):
                self._run = ""
            await self.call({"op": "key", "combo": combo})
        elif kind == "scroll":
            scroll: dict[str, Any] = {"op": "scroll", "dy": float(event.get("dy", 400))}
            # where the wheel or finger was, so the part of the page under it scrolls
            for k in ("x", "y", "dx"):
                if isinstance(event.get(k), (int, float)):
                    scroll[k] = float(event[k])
            await self.call(scroll)
        elif kind == "open":
            self._run = ""
            await self.call({"op": "open", "url": str(event.get("url") or "")})
        elif kind == "history":
            go = str(event.get("go") or "")
            if go not in ("back", "forward", "reload"):
                raise ComputerError("unknown history step")
            self._run = ""
            await self.call({"op": "history", "go": go})
        elif kind == "tab":
            # the tab strip: show, open or close a tab
            what = str(event.get("action") or "")
            self._run = ""
            if what == "new":
                got = await self.call({"op": "tab_new", "url": str(event.get("url") or "")})
            elif what in ("switch", "close"):
                got = await self.call({"op": f"tab_{what}", "tab": str(event.get("tab") or "")})
            else:
                raise ComputerError("unknown tab action")
            self.tabs = list(got.get("tabs") or [])
        else:
            raise ComputerError("unknown input")

    # masks ----------------------------------------------------------------------------------

    def add_masks(self, session_id: str, url: str, boxes: list[list[float]]) -> None:
        old = self._masks.get(session_id)
        kept = old[1] if old and old[0] == url else []
        self._masks[session_id] = (url, kept + boxes)

    def masks_for(self, session_id: str, url: str) -> list[list[float]]:
        boxes: list[list[float]] = []
        for key in (session_id, OWNER):
            found = self._masks.get(key)
            if not found or found[0] != url:
                self._masks.pop(key, None)  # the page changed: the filled boxes are gone
                continue
            boxes += found[1]
        return boxes

    def scrub(self, text: str) -> str:
        """Anything the owner typed while in control, out of a tool result."""
        for typed in sorted(self.owner_texts, key=len, reverse=True):
            if len(typed) >= 3:
                text = text.replace(typed, "[typed by the owner]")
        return text

    async def screenshot(self, session_id: str = "", fmt: str = "png") -> tuple[bytes, str]:
        shot = await self.call({"op": "screenshot", "format": fmt, "quality": 70})
        url = str(shot.get("url") or "")
        boxes = self.masks_for(session_id, url) + list(shot.get("private") or [])
        return mask(base64.b64decode(shot["data"]), boxes), url

    async def picture(self, session_id: str = "") -> bytes | None:
        """A masked picture for the action log; a page too busy for one doesn't stop the step."""
        try:
            return (await self.screenshot(session_id, "jpeg"))[0]
        except ComputerStopped:
            raise
        except ComputerError:
            return None

    # the action log --------------------------------------------------------------------------

    def log(
        self,
        session_id: str,
        action: dict[str, Any],
        decision: str,
        before: bytes | None,
        after: bytes | None,
    ) -> int:
        cur = self.store.conn.execute(
            "INSERT INTO computer_log (ts, session_id, action, decision, url)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                time.time(),
                session_id or None,
                json.dumps(action, ensure_ascii=False)[:2000],
                decision,
                self.url,
            ),
        )
        entry = int(cur.lastrowid or 0)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        for which, png in (("before", before), ("after", after)):
            if png:
                with contextlib.suppress(Exception):
                    (self.log_dir / f"{entry}-{which}.jpg").write_bytes(to_jpeg(png, THUMB, 60))
        return entry

    def log_entries(self, session_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        where, params = "", []
        if session_id:
            where, params = "WHERE session_id = ?", [session_id]
        rows = self.store.conn.execute(
            f"SELECT * FROM computer_log {where} ORDER BY id DESC LIMIT ?", (*params, limit)
        ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["action"] = json.loads(item["action"] or "{}")
            item["before"] = (self.log_dir / f"{item['id']}-before.jpg").exists()
            item["after"] = (self.log_dir / f"{item['id']}-after.jpg").exists()
            out.append(item)
        return out


__all__ = [
    "ACTIONS",
    "Computer",
    "ComputerError",
    "ComputerStopped",
    "classify",
    "docker_available",
    "mask",
]
