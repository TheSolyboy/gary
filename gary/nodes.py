"""PCs that let Gary run commands and reach files on them (docs/design/pc.md).

A PC is a *node*: the desktop app on it opens a stream **to** Gary (``GET /v1/nodes/{id}/calls``),
Gary sends tool calls down it, and the app posts the results back. Nothing here decides what may
run on the PC. The rules live on the PC, the app there checks every call against them and asks the
person at the PC, and Gary only passes on what it answers. What this module keeps:

- pairing: the PC shows a code, the owner types it into Gary, and from then on the PC signs in
  with a key of its own (never the daemon's token);
- which PCs are online, and which one a call goes to;
- calls in flight. A call is never kept for later: the PC takes it within ``TAKE_SECONDS`` or it
  is dropped, and the PC asks once more (``running``) right before it runs, so a command that was
  approved after the chat had moved on does not run.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import unicodedata
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from gary.strings import t

NODES_FILE = "nodes.json"
NAMES_FILE = "node-names.json"
PAIR_SECONDS = 10 * 60
PAIR_TRIES = 5
PAIRINGS_MAX = 3
NODES_MAX = 20
TAKE_SECONDS = 10.0
# the PC gives up on its own question after ten minutes; a minute more for the answer to arrive
ASK_SECONDS = 11 * 60.0
# on top of a command's own time limit, for the result to arrive
RESULT_SECONDS = 30.0
# a short drop (Wi-Fi, a restart) does not take the tools out of the model's list, which would
# also throw away its prompt cache
OFFLINE_GRACE = 60.0
ORIGINS_KEPT = 500
SYSTEMS = ("windows", "macos", "linux")
# what the app called a PC before it knew the computer's name
USUAL_NAMES = {"windows": "Windows PC", "macos": "Mac", "linux": "Linux PC"}
OWN_NAME_MAX = 32
FORMER_KEPT = 20
SHELLS = {"windows": "cmd.exe", "macos": "sh", "linux": "sh"}
_HASH = re.compile(r"[0-9a-f]{64}")
_CODE = re.compile(r"\d{6}")

ASKING = "asking"
RUNNING = "running"
DONE = "done"


class NodeError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def code_hash(key_hash: str, code: str) -> str:
    """What the PC sends instead of the code it shows."""
    return sha(f"{key_hash}:{code}")


def _keep(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
    os.replace(temp, path)


@dataclass
class Node:
    id: str
    name: str
    os: str
    key_hash: str
    paired_at: float = 0.0
    default: bool = False


class NodeStore:
    """The paired PCs, in ``nodes.json`` in Gary's home (mode 600). A PC's key itself is only on
    that PC; here is its hash."""

    def __init__(self, home: Path) -> None:
        self.path = home / NODES_FILE

    def all(self) -> list[Node]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        nodes = []
        for entry in raw if isinstance(raw, list) else []:
            with contextlib.suppress(TypeError):
                nodes.append(Node(**entry))
        return nodes

    def get(self, node_id: str) -> Node | None:
        return next((n for n in self.all() if n.id == node_id), None)

    def write(self, nodes: list[Node]) -> None:
        _keep(self.path, [asdict(n) for n in nodes])


@dataclass
class Naming:
    """How a PC got its name."""

    own: str = ""  # the computer's name the last time it was taken from it
    chosen: bool = False  # typed by the owner when he paired it, so it stays
    former: list[str] = field(default_factory=list)


class Names:
    """In a file of its own, ``node-names.json``: a Gary from before it (an update that is taken
    back) would drop the PCs from ``nodes.json`` if they had fields it does not know."""

    def __init__(self, home: Path) -> None:
        self.path = home / NAMES_FILE

    def all(self) -> dict[str, Naming]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        found = {}
        for node_id, entry in raw.items() if isinstance(raw, dict) else ():
            if isinstance(entry, dict):
                former = entry.get("former")
                found[node_id] = Naming(
                    str(entry.get("own") or ""),
                    entry.get("chosen") is True,
                    [str(name) for name in former] if isinstance(former, list) else [],
                )
        return found

    def write(self, names: dict[str, Naming]) -> None:
        _keep(self.path, {node_id: asdict(naming) for node_id, naming in names.items()})


@dataclass
class Pairing:
    node: Node
    code: str  # code_hash
    until: float
    own: str = ""  # the computer's name
    chosen: bool = False
    tries: int = 0
    confirmed: asyncio.Event = field(default_factory=asyncio.Event)
    gone: bool = False


@dataclass
class Call:
    """One tool call at a PC, from being sent to its result."""

    id: str
    states: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)
    taken: bool = False


class Link:
    """A PC's open stream."""

    def __init__(self, node: Node) -> None:
        self.node = node
        self.out: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self.calls: dict[str, Call] = {}

    def send(self, event: dict[str, Any]) -> None:
        self.out.put_nowait(event)

    def close(self) -> None:
        self.out.put_nowait(None)
        for call in self.calls.values():
            call.states.put_nowait({"state": "offline"})


def _name(raw: Any) -> str:
    # one line, printable, and nothing that could pass for the end of a tool description
    text = "".join(c for c in str(raw or "") if c.isprintable() and c not in '<>[]{}"`')
    return " ".join(text.split())[:40]


def own_name(raw: Any) -> str:
    """A computer's name, as the PC says it: letters, digits and little else, and short. Unlike a
    typed name nobody has looked at it, and it stands in what the model reads."""
    text = unicodedata.normalize("NFKC", str(raw or "")[:200])
    text = "".join(
        c if c.isalnum() or c in "-_.'\u2019" else " " if c.isspace() else "" for c in text
    )
    text = " ".join(text.split())[:OWN_NAME_MAX].strip()
    return text if any(c.isalnum() for c in text) and text.casefold() != "localhost" else ""


def _numbered(name: str, plain: str) -> bool:
    """``name`` is ``plain``, or ``plain`` with the number that kept two PCs apart."""
    return re.fullmatch(re.escape(plain) + r"( \d+)?", name, re.IGNORECASE) is not None


class Nodes:
    def __init__(self, home: Path) -> None:
        self.store = NodeStore(home)
        self.names = Names(home)
        self.links: dict[str, Link] = {}
        self.pairings: dict[str, Pairing] = {}
        # told when the PCs the model should know about changed (the runtime sets the tools)
        self.on_change: Callable[[], None] | None = None
        self.shown: tuple[tuple[str, str, str], ...] = ()
        self._later: set[asyncio.Task[Any]] = set()
        # the PC each chat was last written from, newest last
        self._origins: dict[str, str] = {}

    # pairing -----------------------------------------------------------------------------------

    def _sweep(self) -> None:
        now = time.time()
        for node_id, pairing in list(self.pairings.items()):
            if pairing.until < now or pairing.gone:
                self._drop_pairing(node_id)

    def _drop_pairing(self, node_id: str) -> None:
        pairing = self.pairings.pop(node_id, None)
        if pairing is not None:
            pairing.gone = True
            pairing.confirmed.set()

    def begin(self, body: Any) -> dict[str, Any]:
        """A PC asks to be paired: it waits until the owner types the code it shows."""
        if not isinstance(body, dict):
            raise NodeError(400, "send {name, os, key_hash, code_hash}")
        self._sweep()
        system = str(body.get("os") or "")
        key, code = str(body.get("key_hash") or ""), str(body.get("code_hash") or "")
        if system not in SYSTEMS:
            raise NodeError(400, f"os must be one of {', '.join(SYSTEMS)}")
        if not _HASH.fullmatch(key) or not _HASH.fullmatch(code):
            raise NodeError(400, "key_hash and code_hash must be SHA-256 in hex")
        if len(self.pairings) >= PAIRINGS_MAX:
            raise NodeError(429, t("pc.pairings_full"))
        if len(self.store.all()) >= NODES_MAX:
            raise NodeError(409, t("pc.nodes_full"))
        own, name = own_name(body.get("own_name")), _name(body.get("name"))
        chosen = bool(own and name and own_name(name) != own)
        node = Node(secrets.token_hex(8), (name if chosen else own or name) or "PC", system, key)
        self.pairings[node.id] = Pairing(node, code, time.time() + PAIR_SECONDS, own, chosen)
        return {"id": node.id, "expires_in": PAIR_SECONDS}

    def confirm(self, node_id: str, code: str) -> Node:
        self._sweep()
        pairing = self.pairings.get(node_id)
        if pairing is None:
            raise NodeError(404, t("pc.no_pairing"))
        code = re.sub(r"[\s-]", "", code)
        pairing.tries += 1
        right = _CODE.fullmatch(code) is not None and hmac.compare_digest(
            code_hash(pairing.node.key_hash, code), pairing.code
        )
        if not right:
            if pairing.tries >= PAIR_TRIES:
                self._drop_pairing(node_id)
                raise NodeError(403, t("pc.code_spent"))
            raise NodeError(403, t("pc.code_wrong"))
        node = pairing.node
        node.paired_at = time.time()
        nodes = self.store.all()
        node.name = self._free(node.name, node.id)
        self.store.write([*nodes, node])
        if pairing.own:
            names = self.names.all()
            names[node.id] = Naming(pairing.own, pairing.chosen)
            self.names.write(names)
        del self.pairings[node_id]
        pairing.confirmed.set()
        return node

    def _free(self, name: str, node_id: str) -> str:
        """The name, with a number when another PC has it or had it: a chat or a job that says a
        PC's former name must never reach another one."""
        taken = {n.name.casefold() for n in self.store.all() if n.id != node_id}
        for other, naming in self.names.all().items():
            if other != node_id:
                taken.update(former.casefold() for former in naming.former)
        free, number = name, 2
        while free.casefold() in taken:
            free = f"{name} {number}"
            number += 1
        return free

    def _take_name(self, node: Node, own: str) -> None:
        """A PC that comes online says what the computer is called, and gets that name unless the
        owner typed another. Only the name changes."""
        own = own_name(own)
        names = self.names.all()
        naming = names.get(node.id)
        if not own or (naming is not None and (naming.chosen or naming.own == own)):
            return
        same = _numbered(node.name, own) or own_name(node.name) == own
        usual = any(_numbered(node.name, n) for n in (USUAL_NAMES.get(node.os, "PC"), "PC"))
        if naming is None and not same and not usual:
            return  # typed, in an app that did not say so
        naming = naming or Naming()
        naming.own = own
        if not same:
            old, node.name = node.name, self._free(own, node.id)
            former = [n for n in naming.former if n.casefold() != node.name.casefold()]
            naming.former = [*former, old][-FORMER_KEPT:]
            self.store.write([node if n.id == node.id else n for n in self.store.all()])
        names[node.id] = naming
        self.names.write(names)

    def _named(self, machine: str) -> Node | None:
        """The PC that has this name or id, else the one that had the name."""
        wanted = machine.strip().casefold()
        nodes = self.store.all()
        for node in nodes:
            if wanted in (node.name.casefold(), node.id):
                return node
        for node_id, naming in self.names.all().items():
            if wanted in (former.casefold() for former in naming.former):
                return next((n for n in nodes if n.id == node_id), None)
        return None

    def name_of(self, machine: str) -> str:
        """What the PC the model named is called now."""
        node = self._named(machine)
        return node.name if node is not None else machine

    def remove(self, node_id: str) -> bool:
        self._drop_pairing(node_id)
        nodes = self.store.all()
        kept = [n for n in nodes if n.id != node_id]
        if len(kept) == len(nodes):
            return False
        self.store.write(kept)
        names = self.names.all()
        if names.pop(node_id, None) is not None:
            self.names.write(names)
        link = self.links.pop(node_id, None)
        if link is not None:
            link.send({"type": "removed"})
            link.close()
        self.refresh()
        return True

    def make_default(self, node_id: str, on: bool) -> bool:
        nodes = self.store.all()
        if not any(n.id == node_id for n in nodes):
            return False
        for node in nodes:
            node.default = on if node.id == node_id else (node.default and not on)
        self.store.write(nodes)
        for node in nodes:
            if node.id in self.links:
                self.links[node.id].node.default = node.default
        return True

    def state(self) -> dict[str, Any]:
        self._sweep()
        now = time.time()
        return {
            "nodes": [
                {
                    "id": n.id,
                    "name": n.name,
                    "os": n.os,
                    "online": n.id in self.links,
                    "default": n.default,
                    "paired_at": n.paired_at,
                }
                for n in self.store.all()
            ],
            "pairing": [
                {
                    "id": p.node.id,
                    "name": p.node.name,
                    "os": p.node.os,
                    "expires_in": max(0, int(p.until - now)),
                }
                for p in self.pairings.values()
            ],
        }

    # the PC's side of the API --------------------------------------------------------------------

    def signed_in(self, node_id: str, key: str) -> Node | None:
        """The PC (paired or being paired) whose key this is."""
        self._sweep()
        pairing = self.pairings.get(node_id)
        node = pairing.node if pairing is not None else self.store.get(node_id)
        if node is None or not hmac.compare_digest(sha(key), node.key_hash):
            return None
        return node

    async def stream(
        self, node_id: str, own: str = ""
    ) -> AsyncIterator[tuple[int, str, dict[str, Any]]]:
        """The PC's stream. While it is being paired it only says ``waiting``; then ``hello``,
        and a ``call``, ``answer`` or ``cancel`` when there is one. ``own``: the computer's name,
        from an app that sends it."""
        number = 0
        pairing = self.pairings.get(node_id)
        if pairing is not None:
            yield number, "waiting", {"type": "waiting"}
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    pairing.confirmed.wait(), max(0.0, pairing.until - time.time())
                )
        node = self.store.get(node_id)
        if node is None:
            yield number + 1, "removed", {"type": "removed"}
            return
        self._take_name(node, own)
        old = self.links.get(node_id)
        link = Link(node)
        self.links[node_id] = link
        if old is not None:  # the app came back before its old connection was noticed as gone
            old.close()
        self.refresh()
        try:
            yield 1, "hello", {"type": "hello", "name": node.name}
            number = 1
            while (event := await link.out.get()) is not None:
                number += 1
                yield number, str(event["type"]), event
        finally:
            if self.links.get(node_id) is link:
                del self.links[node_id]
                link.close()
                self._soon(self._gone(node_id))

    def report(self, node_id: str, call_id: str, body: Any) -> None:
        """What the PC says about a call: ``taken``, ``asking`` {why, remote}, ``running``, or
        ``done`` {output, is_error}. Refused (409) when nobody waits for that call any more; the
        PC then drops it."""
        link = self.links.get(node_id)
        call = link.calls.get(call_id) if link is not None else None
        if call is None:
            raise NodeError(409, t("pc.call_over"))
        if not isinstance(body, dict) or body.get("state") not in ("taken", ASKING, RUNNING, DONE):
            raise NodeError(400, "state must be taken, asking, running or done")
        call.states.put_nowait(body)

    # calls ---------------------------------------------------------------------------------------

    async def call(
        self,
        link: Link,
        call_id: str,
        tool: str,
        args: dict[str, Any],
        *,
        chat: str = "",
        ask: bool = True,
        seconds: float = 0.0,
        on_state: Callable[[dict[str, Any], Callable[[bool], None]], None],
    ) -> tuple[str, bool]:
        """Run one call at the PC and return (output, is it an error). ``ask``: a person can
        answer now; without one the PC refuses what it would have asked about. ``on_state``
        gets what the PC says on the way, and a function that sends it an answer given in Gary
        (which the PC takes only when its own rules say so)."""
        # an id of its own: a model may repeat a call id, and a late answer must not fit another
        own = f"{call_id[:40]}-{secrets.token_hex(4)}"
        call = Call(own)
        link.calls[own] = call
        link.send(
            {"type": "call", "id": own, "tool": tool, "args": args, "chat": chat[:120], "ask": ask}
        )
        wait = TAKE_SECONDS
        finished = False
        try:
            while True:
                try:
                    said = await asyncio.wait_for(call.states.get(), wait)
                except TimeoutError:
                    if not call.taken:
                        return t("pc.no_answer", name=link.node.name), True
                    return t("pc.lost", name=link.node.name), True
                state = said.get("state")
                if state == "offline":
                    finished = True
                    key = "pc.went_offline" if call.taken else "pc.offline"
                    return t(key, name=link.node.name), True
                call.taken = True
                if state == DONE:
                    finished = True
                    return str(said.get("output") or ""), bool(said.get("is_error"))
                wait = ASK_SECONDS if state == ASKING else seconds + RESULT_SECONDS
                on_state(
                    said,
                    lambda yes: link.send({"type": "answer", "id": own, "approved": yes}),
                )
        finally:
            link.calls.pop(own, None)
            if not finished:
                link.send({"type": "cancel", "id": own})

    # which PC ------------------------------------------------------------------------------------

    def written_from(self, session_id: str, node_id: str | None) -> None:
        """The owner wrote in a chat, from the app on this PC (None: from somewhere else)."""
        self._origins.pop(session_id, None)
        if node_id:
            self._origins[session_id] = node_id
            while len(self._origins) > ORIGINS_KEPT:
                self._origins.pop(next(iter(self._origins)))

    def pick(self, machine: str, sessions: list[str]) -> Link | str:
        """The PC a call goes to, or why there is none: the one named, else the one the chat (or
        the chat of a subagent) was written from, else the default one, else the only one."""
        online = list(self.links.values())
        names = ", ".join(sorted(link.node.name for link in online)) or "none"
        if machine:
            node = self._named(machine)
            if node is not None and node.id in self.links:
                return self.links[node.id]
            return t("pc.not_online", name=node.name if node else machine, names=names)
        if not online:
            return t("pc.none_online")
        for session_id in sessions:
            node_id = self._origins.get(session_id)
            if node_id in self.links:
                return self.links[node_id]
        for link in online:
            if link.node.default:
                return link
        if len(online) == 1:
            return online[0]
        return t("pc.which", names=names)

    # the tools the model has ---------------------------------------------------------------------

    def refresh(self) -> None:
        """Tell the runtime when the PCs that are online changed."""
        now = tuple(sorted((n.node.id, n.node.name, n.node.os) for n in self.links.values()))
        if now != self.shown:
            self.shown = now
            if self.on_change is not None:
                self.on_change()

    async def _gone(self, node_id: str) -> None:
        await asyncio.sleep(OFFLINE_GRACE)
        if node_id not in self.links:
            self.refresh()

    def _soon(self, work: Any) -> None:
        try:
            task = asyncio.get_running_loop().create_task(work)
        except RuntimeError:
            work.close()
            return
        self._later.add(task)
        task.add_done_callback(self._later.discard)

    def close(self) -> None:
        for link in list(self.links.values()):
            link.close()
        for task in list(self._later):
            task.cancel()
