"""Where the chat gets its agent from: this process, or a running ``gary serve``.

The chat code talks to a backend and does not care which one it has. ``LocalBackend`` builds the
whole agent here. ``RemoteBackend`` is a thin HTTP client for a daemon that already has it, so
starting ``gary`` costs almost nothing when the daemon is up.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from gary.agent.compression import CompactionResult
from gary.agent.events import (
    ApprovalNeeded,
    ClarifyNeeded,
    Event,
    ProcessNote,
    TurnError,
    from_wire,
)
from gary.config import DEFAULT_AGENT, EFFORTS, Config, ConfigError
from gary.net import tls_options
from gary.providers.registry import parse_model
from gary.store import Session, UsageTotals
from gary.strings import t

PROBE_SECONDS = 1.0
BUSY = "a turn is already running in this session"


def check_effort(effort: str | None) -> None:
    if effort is not None and effort not in EFFORTS:
        raise ConfigError(f"effort must be one of {', '.join(EFFORTS)}, got {effort!r}")


class LocalBackend:
    remote = False

    def __init__(self, config: Config, *, can_ask: bool) -> None:
        from gary.runtime import Runtime

        self.config = config
        self.runtime = Runtime(config, can_ask=can_ask)
        self.store = self.runtime.store
        # another agent's own memory bank, when the session in view is one of theirs
        self.memory_bank: str | None = None
        self._bank_browsers: dict[str, Any] = {}
        self._browser: Any = None

    async def start(self) -> dict[str, str]:
        """Connect what needs connecting. Returns the MCP servers that failed, with the reason."""
        await self.runtime.start()
        return dict(self.runtime.mcp.errors) if self.runtime.mcp else {}

    async def create_session(
        self, model: str | None, cwd: str, agent: str | None = None
    ) -> Session:
        agent_id = agent or DEFAULT_AGENT
        if agent_id not in self.config.agents:
            known = ", ".join(self.config.agents)
            raise ConfigError(t("cli.no_agent", agent=agent_id, known=known))
        chosen = self.config.agent(agent_id)
        session = self.store.create_session(
            model=model or str(chosen.model),
            cwd=cwd,
            profile=self.config.profile if agent_id == DEFAULT_AGENT else agent_id,
        )
        if chosen.effort and chosen.effort != self.config.effort:
            self.store.set_effort(session.id, chosen.effort)
            session = self.store.get_session(session.id) or session
        return session

    async def find_session(self, ref: str | None) -> Session | None:
        return self.store.latest_session() if ref is None else self.store.find_session(ref)

    async def list_sessions(self, limit: int) -> list[Session]:
        return self.store.list_sessions(limit)

    async def made_sessions(self) -> dict[str, str]:
        """Those in the last list that an orchestrator made, with its name: none are in it."""
        return {}

    async def orchestrators(self) -> list[dict[str, Any]]:
        from gary.cli.main import stored_orchestrators

        return stored_orchestrators(self.store) if self.config.orchestrator.enabled else []

    async def create_orchestrator(self, name: str) -> Session:
        from gary.cli.main import new_orchestrator

        row = new_orchestrator(self.config, self.store, {"name": name})
        session = self.store.get_session(row.id)
        assert session is not None
        return session

    async def message_count(self, session_id: str) -> int:
        return self.store.message_count(session_id)

    async def discard_if_empty(self, session_id: str) -> bool:
        return self.store.discard_if_empty(session_id)

    async def delete_session(self, session_id: str) -> list[str]:
        """Delete a session, its subagents and its files. Returns the ids that were deleted."""
        for sid in self.store.family(session_id):
            await self.runtime.processes.kill_session(sid)
        deleted = self.store.delete_session(session_id)
        for sid in deleted:
            self.runtime.agent.uploads.remove_session(sid)
        for _ in self.store.wipe():
            await asyncio.sleep(0)
        return deleted

    async def fork(self, session_id: str, back: int = 0) -> Session | None:
        """Fork the chat from its last answer, or ``back`` answers before it
        (docs/design/fork.md). None when there is no such answer."""
        from gary import forks

        session = self.store.get_session(session_id)
        if session is None:
            return None
        messages = self.store.messages(session_id)
        index = forks.answer_back(messages, back)
        if index is None:
            return None
        try:
            return forks.fork(self.store, self.runtime.agent.uploads, session, index)
        except forks.ForkError as exc:
            raise ConfigError(str(exc)) from exc

    async def set_pinned(self, session_id: str, pinned: bool) -> Session:
        self.store.set_pinned(session_id, pinned)
        session = self.store.get_session(session_id)
        assert session is not None
        return session

    async def plan_usage(self) -> dict[str, Any] | None:
        from gary import plan_usage

        if not plan_usage.uses_subscription(self.config):
            return None
        usage = await asyncio.to_thread(plan_usage.fetch)
        return usage.to_json() if usage else None

    async def plans(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """The Claude plan's windows and the Grok plan's, each None when there is none."""
        from gary import grok_plan

        grok = await asyncio.to_thread(grok_plan.fetch, self.config)
        return await self.plan_usage(), grok.to_json() if grok else None

    async def context_tokens(self, session_id: str) -> int | None:
        """How full the session's context was at the last count, or None when not known."""
        return self.store.context_tokens(session_id)

    def fetch_models(self) -> dict[str, list[str]]:
        """What the providers say they offer, asking those whose answer is old. Blocks while
        it asks, and uses nothing of the event loop, so it is meant for a thread."""
        from gary.providers.catalog import Catalog

        return Catalog(self.config).refresh()

    async def set_model(self, session_id: str, model: str) -> Session:
        parse_model(model)
        self.runtime.providers.resolve(model)
        self.store.set_model(session_id, model)
        session = self.store.get_session(session_id)
        assert session is not None
        return session

    async def set_effort(self, session_id: str, effort: str | None) -> Session:
        check_effort(effort)
        self.store.set_effort(session_id, effort)
        session = self.store.get_session(session_id)
        assert session is not None
        return session

    async def usage(self, session_id: str) -> tuple[UsageTotals, UsageTotals, float]:
        from gary.store import week_start

        return (
            self.store.usage_for_session(session_id),
            self.store.usage_this_week(),
            week_start().timestamp(),
        )

    def run_turn(
        self,
        session_id: str,
        text: str,
        cwd: Path,
        *,
        speaker: str | None = "owner",
        attachments: list[str] | None = None,
        preface: list[str] | None = None,
        step: dict[str, str] | None = None,
        voice: bool = False,
    ) -> AsyncIterator[Event]:
        """``attachments``: ids from ``upload``, sent with this message. ``preface``: texts put
        before it (skills the caller loads; never the speaker's words). ``step``: a next step
        the owner picked (``{label, prompt, action}``): its prompt is sent, its label shown.
        ``voice``: the message was spoken and the answer will be read aloud."""
        session = self.store.get_session(session_id)
        agent = self.runtime.agent_of(session)
        blocks = self._claim(session_id, attachments) if attachments else None
        before = [{"type": "text", "text": p} for p in preface or []] or None
        label = None
        if step is not None:
            from gary.agent.gate import expand

            text = expand(str(step.get("prompt") or ""), str(step.get("action") or ""))
            label = str(step.get("label") or "") or None
        return agent.run_turn(
            session_id,
            text,
            cwd=cwd,
            speaker=speaker,
            attachments=blocks,
            preface=before,
            label=label,
            voice=voice,
        )

    async def upload(self, name: str, data: bytes, media_type: str | None = None) -> str:
        """Keep a file for the next message (as ``POST /v1/uploads`` does). Returns its id."""
        from gary.attachments import AttachmentError

        try:
            return self.runtime.agent.uploads.save(name, data, media_type).id
        except AttachmentError as exc:
            raise ConfigError(str(exc)) from exc

    def _claim(self, session_id: str, ids: list[str]) -> list[dict[str, Any]]:
        from gary.attachments import AttachmentError

        try:
            return [a.block() for a in self.runtime.agent.uploads.claim(session_id, ids)]
        except AttachmentError as exc:
            raise ConfigError(str(exc)) from exc

    async def approve(self, session_id: str, request: ApprovalNeeded, approved: bool) -> None:
        request.resolve(approved)

    async def answer(self, session_id: str, request: ClarifyNeeded, answer: str | None) -> None:
        request.resolve(answer)

    async def give_secret(self, session_id: str, request: Any, value: str | None) -> None:
        request.resolve(value)

    async def computer_call(self, action: str = "") -> dict[str, Any]:
        comp = self.runtime.computer
        if action in ("stop", "reset") and comp.enabled:
            await (comp.backend.stop() if action == "stop" else comp.backend.reset())
        return await comp.state()

    async def vault_call(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """The Vault without a daemon: the same answers as /v1/vault, metadata only."""
        from gary.vault import VaultError

        vault = self.runtime.vault
        try:
            if method == "GET" and path == "":
                return vault.status()
            if method == "GET" and path == "items":
                return {"items": [i.public() for i in vault.items()]}
            if method == "POST" and path == "lock":
                vault.lock()
                return vault.status()
            if method == "POST" and path == "unlock":
                vault.unlock(str((body or {}).get("passphrase") or ""))
                return vault.status()
        except VaultError as exc:
            raise ConfigError(str(exc)) from exc
        raise ConfigError(f"unknown vault call {method} {path}")

    async def compact(self, session_id: str) -> CompactionResult | None:
        # the session's own agent, as a compaction inside one of its turns
        session = self.store.get_session(session_id)
        agent = self.runtime.agent_of(session)
        return await agent.compact(session_id)

    async def artifacts(self, session_id: str | None = None) -> list[dict[str, Any]]:
        """The artifacts (of one session), newest first: the same fields as /v1/artifacts."""
        from gary.artifacts import ArtifactStore

        store = ArtifactStore(self.store.conn)
        found = store.list(session=session_id or "")
        texts = store.excerpts(found)
        return [{**a.public(), "excerpt": texts[a.id]} for a in found]

    async def trust(self, session_id: str) -> dict[str, Any]:
        """/trust: the check's settings, the sandbox, and this session's last decisions."""
        from gary import sandbox

        config = self.runtime.config
        return {
            "trust": {
                "enabled": config.trust.enabled,
                "model": config.trust.model,
                "approval_mode": config.approval_mode,
            },
            "security": {
                "sandbox": config.security.sandbox,
                "sandbox_available": sandbox.available(),
            },
            "entries": self.store.trust_log(session_id=session_id, limit=10),
        }

    # the recall gate ----------------------------------------------------------------------------

    async def gate_state(self, limit: int = 20) -> dict[str, Any]:
        """The recall gate's settings and its last decisions."""
        gate = self.runtime.config.memory.gate
        return {
            "gate": {
                "enabled": gate.enabled,
                "provider": gate.provider,
                "threshold": gate.threshold,
                "first_message": gate.first_message,
            },
            "decisions": self.store.gate_log(limit=limit),
        }

    async def gate_test(self, message: str, previous: str = "") -> dict[str, Any]:
        """Ask the gate about a message now, with the settings as they are (on or off)."""
        found = await self.runtime.gate.score(
            message, previous, settings=self.runtime.config.memory.gate
        )
        return found.wire()

    # background processes -------------------------------------------------------------------

    async def processes(self, session_id: str) -> list[dict[str, Any]]:
        return [p.info() for p in self.runtime.processes.of_session(session_id)]

    async def kill_process(self, session_id: str, process_id: str) -> dict[str, Any] | None:
        process = self.runtime.processes.get(process_id, session_id)
        if process is None:
            return None
        await self.runtime.processes.kill(process)
        return process.info()

    def watch(self, session_id: str) -> AsyncIterator[dict[str, Any]]:
        """Notes of background processes that ended (here nobody runs turns behind the chat's
        back: the chat runs the notify turn itself, see ``notify_turn``)."""
        return self._watch(session_id)

    async def _watch(self, session_id: str) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        registry = self.runtime.processes

        def noticed(notice: Any) -> None:
            if notice.session_id == session_id:
                queue.put_nowait({"type": "note", "process_id": notice.process_id})

        previous = registry.on_notice
        registry.on_notice = noticed
        try:
            if registry.pending.get(session_id):
                queue.put_nowait({"type": "note"})
            while True:
                yield await queue.get()
        finally:
            registry.on_notice = previous

    def has_notes(self, session_id: str) -> bool:
        return bool(self.runtime.processes.pending.get(session_id))

    async def notify_turn(self, session_id: str, cwd: Path) -> AsyncIterator[Event]:
        """A turn that tells the model which background processes ended, if any did."""
        from gary.processes import notify_text

        notices = self.runtime.processes.take_notes(session_id)
        if not notices:
            return
        for n in notices:
            yield ProcessNote(n.process_id, n.command, n.exit_code, n.tail)
        async for event in self.run_turn(session_id, notify_text(notices), cwd, speaker=None):
            yield event

    # memory, for /memory-view and the status line. Only reads; see gary/memory/browse.py.

    @property
    def browser(self) -> Any:
        from gary.memory.browse import MemoryBrowser

        bank = self.memory_bank
        if bank and bank != self.config.memory.bank and self.runtime.memory is not None:
            if bank not in self._bank_browsers:
                settings = replace(self.config.memory, bank=bank)
                self._bank_browsers[bank] = MemoryBrowser(
                    replace(self.config, memory=settings), client=self.runtime._bank(bank).client
                )
            return self._bank_browsers[bank]
        if self._browser is None:
            memory = self.runtime.memory
            self._browser = MemoryBrowser(
                self.config, client=memory.client if memory is not None else None
            )
        return self._browser

    async def memory_state(self, session_id: str) -> dict[str, Any]:
        if self.runtime.memory is None:
            return {"enabled": False}  # and nothing about memory is imported
        from gary.memory.browse import session_state

        session = self.store.get_session(session_id)
        agent = self.runtime.agent_of(session)
        memory = agent.memory or self.runtime.memory
        return await session_state(memory, self.browser, session_id)

    async def memory_stats(self) -> dict[str, Any]:
        return await self.browser.stats()

    async def memory_list(
        self,
        *,
        session_id: str | None = None,
        kind: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        return await self.browser.memories(
            session_id=session_id, kind=kind, query=query, limit=limit, offset=offset
        )

    async def memory_entities(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return await self.browser.entities(limit=limit, offset=offset)

    async def memory_graph(
        self,
        *,
        session_id: str | None = None,
        kind: str | None = None,
        query: str | None = None,
        limit: int = 200,
        links: bool = True,
    ) -> dict[str, Any]:
        return await self.browser.graph(
            session_id=session_id, kind=kind, query=query, limit=limit, links=links
        )

    async def aclose(self) -> None:
        if self._browser is not None:
            await self._browser.aclose()
        await self.runtime.aclose()

    def close(self) -> None:
        self.runtime.close()


class RemoteBackend:
    remote = True

    def __init__(self, config: Config, base_url: str, token: str, transport: Any = None) -> None:
        import httpx2

        self.config = config
        self.base_url = base_url
        self.memory_bank: str | None = None  # another agent's own bank, see LocalBackend
        self._httpx = httpx2
        self._made: dict[str, str] = {}
        self._client = httpx2.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx2.Timeout(30.0, read=None),
            **tls_options(base_url),
            transport=transport,
        )

    async def _json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = await self._client.request(method, path, **kwargs)
        except self._httpx.HTTPError as exc:
            raise ConfigError(f"gary serve: {type(exc).__name__}: {exc}") from exc
        data = response.json() if response.content else {}
        if response.status_code >= 400:
            raise ConfigError(str(data.get("error") or f"gary serve: HTTP {response.status_code}"))
        return data

    async def start(self) -> dict[str, str]:
        status = await self._json("GET", "/v1/status")
        return dict(status.get("mcp", {}).get("errors", {}))

    @staticmethod
    def _session(data: dict[str, Any]) -> Session:
        return Session(
            id=data["id"],
            profile=data["profile"],
            title=data["title"],
            model=data["model"],
            cwd=data["cwd"],
            created_at=data["created_at"],
            updated_at=data["updated_at"],
            effort=data.get("effort"),
            todos=data.get("todos"),
            context_files=data.get("context_files"),
            pinned_at=data.get("pinned_at"),
        )

    async def create_session(
        self, model: str | None, cwd: str, agent: str | None = None
    ) -> Session:
        body = {
            "cwd": cwd,
            **({"model": model} if model else {}),
            **({"agent": agent} if agent else {}),
        }
        return self._session(await self._json("POST", "/v1/sessions", json=body))

    async def find_session(self, ref: str | None) -> Session | None:
        from urllib.parse import quote

        try:
            path = quote(ref, safe="") if ref else "latest"
            return self._session(await self._json("GET", f"/v1/sessions/{path}"))
        except ConfigError:
            pass
        wanted = " ".join((ref or "").split()).casefold()
        for one in await self.orchestrators() if wanted else []:  # one goes by its name too
            if one["name"].casefold() == wanted:
                return self._session(await self._json("GET", f"/v1/sessions/{one['id']}"))
        return None

    async def list_sessions(self, limit: int) -> list[Session]:
        data = await self._json("GET", "/v1/sessions", params={"limit": limit})
        # a daemon below API 40 has the orchestrator's sessions among the chats
        self._made = {
            s["id"]: (s.get("orchestrator_ref") or {}).get("name") or "Gary"
            for s in data["sessions"]
            if s.get("made_by") == "orchestrator"
        }
        return [self._session(item) for item in data["sessions"]]

    async def made_sessions(self) -> dict[str, str]:
        """The sessions in the last list that an orchestrator made, with its name."""
        return self._made

    async def orchestrators(self) -> list[dict[str, Any]]:
        try:
            return list((await self._json("GET", "/v1/orchestrators"))["orchestrators"])
        except ConfigError:
            return []  # a daemon below API 40

    async def create_orchestrator(self, name: str) -> Session:
        made = await self._json("POST", "/v1/orchestrators", json={"name": name})
        return self._session(await self._json("GET", f"/v1/sessions/{made['id']}"))

    async def message_count(self, session_id: str) -> int:
        return int((await self._json("GET", f"/v1/sessions/{session_id}"))["message_count"])

    async def discard_if_empty(self, session_id: str) -> bool:
        data = await self._json("POST", f"/v1/sessions/{session_id}/discard")
        return bool(data.get("discarded"))

    async def delete_session(self, session_id: str) -> list[str]:
        data = await self._json("DELETE", f"/v1/sessions/{session_id}")
        return list(data.get("deleted") or [])

    async def fork(self, session_id: str, back: int = 0) -> Session | None:
        """As LocalBackend.fork, through POST /v1/sessions/{id}/fork (API 34)."""
        from gary import forks

        health = await self._json("GET", "/v1/health")
        if int(health.get("api") or 0) < 34:
            raise ConfigError(t("cli.fork_old"))
        data = await self._json("GET", f"/v1/sessions/{session_id}", params={"messages": 1})
        index = forks.answer_back(list(data.get("messages") or []), back)
        if index is None:
            return None
        made = await self._json("POST", f"/v1/sessions/{session_id}/fork", json={"message": index})
        return self._session(made)

    async def set_pinned(self, session_id: str, pinned: bool) -> Session:
        return self._session(
            await self._json("POST", f"/v1/sessions/{session_id}/pin", json={"pinned": pinned})
        )

    async def plan_usage(self) -> dict[str, Any] | None:
        return (await self._json("GET", "/v1/usage", params={"days": 1})).get("plan")

    async def plans(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        usage = await self._json("GET", "/v1/usage", params={"days": 1})
        return usage.get("plan"), usage.get("grok_plan")  # an older daemon has no grok_plan

    async def context_tokens(self, session_id: str) -> int | None:
        data = await self._json("GET", f"/v1/sessions/{session_id}")
        return data.get("context_tokens")  # an older daemon does not send it

    def fetch_models(self) -> dict[str, list[str]]:
        """The same list, asked from the daemon, which does the asking and the remembering.
        A plain blocking request of its own, so it can run in a thread."""
        try:
            response = self._httpx.get(
                f"{self.base_url}/v1/models",
                headers={"Authorization": self._client.headers["Authorization"]},
                timeout=30.0,
                **tls_options(self.base_url),
            )
            providers = response.json().get("providers", []) if response.status_code == 200 else []
        except (self._httpx.HTTPError, ValueError):
            return {}
        return {entry["name"]: list(entry["models"]) for entry in providers}

    async def set_model(self, session_id: str, model: str) -> Session:
        return self._session(
            await self._json("POST", f"/v1/sessions/{session_id}/model", json={"model": model})
        )

    async def set_effort(self, session_id: str, effort: str | None) -> Session:
        check_effort(effort)
        return self._session(
            await self._json("POST", f"/v1/sessions/{session_id}/effort", json={"effort": effort})
        )

    async def usage(self, session_id: str) -> tuple[UsageTotals, UsageTotals, float]:
        session = await self._json("GET", f"/v1/sessions/{session_id}")
        week = await self._json("GET", "/v1/usage")

        def totals(data: dict[str, Any]) -> UsageTotals:
            return UsageTotals(
                data["input_tokens"],
                data["output_tokens"],
                data["cache_read_tokens"],
                data["cache_write_tokens"],
                data["requests"],
            )

        return totals(session["usage"]), totals(week["week"]), float(week["week_start"])

    async def upload(self, name: str, data: bytes, media_type: str | None = None) -> str:
        """``POST /v1/uploads``: the file waits in the daemon for the next message. Its id."""
        from urllib.parse import quote

        headers = {
            "x-gary-filename": quote(name),
            "content-type": media_type or "application/octet-stream",
        }
        return str((await self._json("POST", "/v1/uploads", content=data, headers=headers))["id"])

    async def run_turn(
        self,
        session_id: str,
        text: str,
        cwd: Path,
        *,
        attachments: list[str] | None = None,
        preface: list[str] | None = None,
        step: dict[str, str] | None = None,
        voice: bool = False,
    ) -> AsyncIterator[Event]:
        """Send a message and stream the turn. When the daemon is busy with a turn of its own
        in this session (a background process ended and Gary looks at it), that turn is shown
        first and the message is sent when it is over. ``step``: a next step the owner picked;
        the daemon expands its action."""
        for _ in range(3):
            busy = False
            async for event in self._post_turn(
                session_id, text, cwd, attachments, preface, step, voice
            ):
                if isinstance(event, TurnError) and event.message.startswith(BUSY):
                    busy = True
                    break
                yield event
            if not busy:
                return
            async for event in self.attach_turn(session_id):
                yield event
        yield TurnError(BUSY)

    async def attach_turn(self, session_id: str) -> AsyncIterator[Event]:
        """The turn that runs in the session now, from its start, to its end."""
        async for event in self._stream("GET", f"/v1/sessions/{session_id}/events", None):
            yield event

    async def _post_turn(
        self,
        session_id: str,
        text: str,
        cwd: Path,
        attachments: list[str] | None = None,
        preface: list[str] | None = None,
        step: dict[str, str] | None = None,
        voice: bool = False,
    ) -> AsyncIterator[Event]:
        body: dict[str, Any] = {"text": text, "cwd": str(cwd)}
        if step is not None:
            body["text"] = str(step.get("prompt") or "")
            body["label"] = str(step.get("label") or "")
            if step.get("action"):
                body["action"] = str(step["action"])
        if attachments:
            body["attachments"] = list(attachments)
        if preface:
            body["preface"] = list(preface)
        if voice:
            body["voice"] = True
        async for event in self._stream("POST", f"/v1/sessions/{session_id}/turns", body):
            yield event

    async def _stream(
        self, method: str, path: str, body: dict[str, Any] | None
    ) -> AsyncIterator[Event]:
        session_id = path.split("/")[3]
        finished = False
        try:
            async with self._client.stream(method, path, json=body) as response:
                if response.status_code >= 400:
                    raw = (await response.aread()).decode("utf-8", "replace")
                    with contextlib.suppress(json.JSONDecodeError):
                        raw = json.loads(raw).get("error", raw)
                    finished = True
                    if response.status_code == 404 and method == "GET":
                        return  # nothing runs there any more
                    yield TurnError(str(raw))
                    return
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = json.loads(line[5:])
                    if data.get("type") in ("stream_end", "interrupted"):
                        finished = True
                        # the terminal showed it to its end: no app marks it as unread
                        with contextlib.suppress(Exception):
                            await self._client.post(f"/v1/sessions/{session_id}/seen", timeout=5.0)
                        return
                    event = from_wire(data)
                    if event is not None:
                        yield event
            finished = True
        except self._httpx.HTTPError as exc:
            finished = True
            yield TurnError(f"gary serve: {type(exc).__name__}: {exc}")
        finally:
            if not finished:
                # Ctrl+C here must stop the turn in the daemon too; it would otherwise go on.
                with contextlib.suppress(Exception):
                    await self._client.post(f"/v1/sessions/{session_id}/interrupt", timeout=5.0)

    async def trust(self, session_id: str) -> dict[str, Any]:
        try:
            config = await self._json("GET", "/v1/config")
            log = await self._json("GET", f"/v1/trust/log?session={session_id}&limit=10")
        except ConfigError:
            return {}  # an older daemon
        return {
            "trust": config.get("trust") or {},
            "security": config.get("security") or {},
            "entries": log.get("entries", []),
        }

    # the recall gate ----------------------------------------------------------------------------

    async def gate_state(self, limit: int = 20) -> dict[str, Any]:
        return await self._json("GET", f"/v1/memory/gate?limit={limit}")

    async def gate_test(self, message: str, previous: str = "") -> dict[str, Any]:
        return await self._json(
            "POST", "/v1/memory/gate/test", json={"message": message, "previous": previous}
        )

    # background processes -------------------------------------------------------------------

    async def processes(self, session_id: str) -> list[dict[str, Any]]:
        try:
            data = await self._json("GET", f"/v1/sessions/{session_id}/processes")
        except ConfigError:
            return []  # an older daemon
        return list(data.get("processes", []))

    async def kill_process(self, session_id: str, process_id: str) -> dict[str, Any] | None:
        try:
            return await self._json(
                "POST", f"/v1/sessions/{session_id}/processes/{process_id}/kill"
            )
        except ConfigError:
            return None

    async def watch(self, session_id: str) -> AsyncIterator[dict[str, Any]]:
        """The session's own events from the daemon: turns that start without this client
        (a background process ended, another app sent a message) and process changes."""
        async with self._client.stream("GET", f"/v1/sessions/{session_id}/watch") as response:
            if response.status_code >= 400:
                return
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    yield json.loads(line[5:])

    def has_notes(self, session_id: str) -> bool:
        return False  # the daemon runs them itself

    async def notify_turn(self, session_id: str, cwd: Path) -> AsyncIterator[Event]:
        """The daemon's own turn in this session (it started it when a process ended)."""
        async for event in self.attach_turn(session_id):
            yield event

    async def approve(self, session_id: str, request: ApprovalNeeded, approved: bool) -> None:
        await self._json(
            "POST", f"/v1/sessions/{session_id}/approvals/{request.id}", json={"approved": approved}
        )

    async def answer(self, session_id: str, request: ClarifyNeeded, answer: str | None) -> None:
        with contextlib.suppress(ConfigError):  # answered elsewhere first
            await self._json(
                "POST", f"/v1/sessions/{session_id}/questions/{request.id}", json={"answer": answer}
            )

    async def computer_call(self, action: str = "") -> dict[str, Any]:
        if action in ("stop", "reset"):
            return await self._json("POST", f"/v1/computer/{action}")
        return await self._json("GET", "/v1/computer")

    async def vault_call(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        suffix = f"/{path}" if path else ""
        return await self._json(method, f"/v1/vault{suffix}", json=body)

    async def give_secret(self, session_id: str, request: Any, value: str | None) -> None:
        body = {"value": value} if value else {"cancel": True}
        with contextlib.suppress(ConfigError):  # answered elsewhere first
            await self._json("POST", f"/v1/sessions/{session_id}/secret/{request.id}", json=body)

    async def artifacts(self, session_id: str | None = None) -> list[dict[str, Any]]:
        params = {"session": session_id} if session_id else {}
        return list((await self._json("GET", "/v1/artifacts", params=params))["artifacts"])

    async def compact(self, session_id: str) -> CompactionResult | None:
        data = await self._json("POST", f"/v1/sessions/{session_id}/compact")
        return CompactionResult(**data["result"]) if data.get("result") else None

    # memory: the daemon reads the bank and says why when it cannot -----------------------------

    async def _memory(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        from gary.memory.browse import FAILED, MemoryUnavailable

        params = dict(params or {})
        if self.memory_bank and self.memory_bank != self.config.memory.bank:
            params["bank"] = self.memory_bank
        try:
            response = await self._client.get(path, params=params)
        except self._httpx.HTTPError as exc:
            raise MemoryUnavailable(FAILED, f"gary serve: {type(exc).__name__}: {exc}") from exc
        data = response.json() if response.content else {}
        if response.status_code == 503 and data.get("reason"):
            raise MemoryUnavailable(str(data["reason"]), str(data.get("error") or ""))
        if response.status_code >= 400:
            message = str(data.get("error") or f"gary serve: HTTP {response.status_code}")
            raise MemoryUnavailable(FAILED, message)
        return data

    async def memory_state(self, session_id: str) -> dict[str, Any]:
        try:
            return await self._memory(f"/v1/sessions/{session_id}/memory")
        except Exception:  # an older daemon, or none: the status line just shows nothing
            return {"enabled": False}

    async def memory_stats(self) -> dict[str, Any]:
        return await self._memory("/v1/memory/stats")

    async def memory_list(
        self,
        *,
        session_id: str | None = None,
        kind: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if session_id:
            params["session"] = session_id
        if kind:
            params["type"] = kind
        if query:
            params["q"] = query
        return await self._memory("/v1/memory/memories", params)

    async def memory_entities(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return await self._memory("/v1/memory/entities", {"limit": limit, "offset": offset})

    async def memory_graph(
        self,
        *,
        session_id: str | None = None,
        kind: str | None = None,
        query: str | None = None,
        limit: int = 200,
        links: bool = True,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if session_id:
            params["session"] = session_id
        if kind:
            params["type"] = kind
        if query:
            params["q"] = query
        if not links:
            params["links"] = "0"
        return await self._memory("/v1/memory/graph", params)

    async def aclose(self) -> None:
        await self._client.aclose()

    def close(self) -> None:
        pass


def find_daemon(config: Config) -> tuple[str, str] | None:
    """The base URL and token of a running ``gary serve`` on this machine, if there is one.

    Costs nothing when no daemon has left its address file. When there is a file, the daemon
    gets a second to answer; a stale file from a crash is ignored.
    """
    from gary.server.info import read_info, read_token

    info = read_info(config.home)
    token = read_token(config.home) if info else None
    if info is None or token is None:
        return None
    import httpx2

    host = "127.0.0.1" if info.get("host") in ("0.0.0.0", "::", "") else info.get("host")
    base_url = f"http://{host}:{info['port']}"
    try:
        response = httpx2.get(
            f"{base_url}/v1/status",
            headers={"Authorization": f"Bearer {token}"},
            timeout=PROBE_SECONDS,
            **tls_options(base_url),
        )
    except httpx2.HTTPError:
        return None
    return (base_url, token) if response.status_code == 200 else None


def connect(config: Config, *, can_ask: bool) -> LocalBackend | RemoteBackend:
    found = find_daemon(config)
    if found is not None:
        return RemoteBackend(config, *found)
    return LocalBackend(config, can_ask=can_ask)
