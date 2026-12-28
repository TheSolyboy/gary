"""Builds the running agent from the config: store, providers, tools, MCP servers.

The CLI uses this today, and scheduled jobs and ``gary serve`` use the same thing, so all of
them get one identical agent.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import logging
from collections.abc import Callable
from dataclasses import replace
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING, Any

from gary.agent.approval import DENY, ApprovalPolicy
from gary.agent.compacting import CompactionTracker
from gary.agent.loop import Agent
from gary.config import DEFAULT_AGENT, AgentConfig, Config
from gary.learning.store import LIVE, LearningStore
from gary.learning.tool import LEARN, LEARN_TOOL
from gary.nodes import Nodes
from gary.processes import ProcessRegistry
from gary.providers.registry import ProviderRegistry
from gary.skills import SkillSet
from gary.skills.manage import SkillWriter
from gary.store import Store
from gary.tools import builtin_registry
from gary.tools.artifact import ARTIFACT
from gary.tools.base import ToolRegistry
from gary.tools.pc import PC_TOOLS, pc_tools
from gary.tools.sessions import SESSIONS
from gary.tools.suggest import SUGGEST

if TYPE_CHECKING:
    import httpx2

    from gary.memory.manager import MemoryManager
    from gary.memory.provider import MemoryProvider

log = logging.getLogger(__name__)

# The orchestrator's tools (docs/design/orchestrator.md): only what orchestrating needs. No
# terminal, files, browser, computer, web, MCP or delegate: it does no work itself, not even
# reading. It starts sessions with the sessions tool and talks to the agents there.
ORCHESTRATOR_TOOLS = (
    "jobs",
    "todo",
    "memory_recall",
    "clarify",
    "suggest",
    "send_file",
)


class Runtime:
    def __init__(
        self,
        config: Config,
        *,
        can_ask: bool,
        mcp_transports: Any = None,
        memory_transport: httpx2.AsyncBaseTransport | None = None,
        memory_factory: Callable[[str], MemoryProvider] | None = None,
    ) -> None:
        """``can_ask`` says whether someone is there to approve dangerous actions. When nobody
        is, they are refused instead of waiting for an answer that will not come."""
        self.config = config
        self._memory_transport = memory_transport
        self._memory_factory = memory_factory
        self.store = Store(config.db_path)
        # The Vault (gary/vault): locked until the owner unlocks it, unless it opens itself
        # from its key file (auto-unlock), which fails closed on a wrong key.
        from gary.vault import Vault

        self.vault = Vault(config.home, self.store.conn)
        self.vault.auto_unlock()
        # Gary's computer: built always (the API reports its state), started on first use
        from gary.computer import Computer

        self.computer = Computer(config, self.store)
        self.providers = ProviderRegistry(config)
        self._closing: set[asyncio.Task[None]] = set()  # providers a config change replaced
        self.policy = ApprovalPolicy.from_config(config)
        self.can_ask = can_ask
        if not can_ask and self.policy.mode != "allow":
            self.policy.mode = DENY
        self.tools = builtin_registry()
        self.skills = SkillSet(config.home / "skills")
        self.skills.has_tool = lambda name: self.tools.get(name) is not None
        for tool in self.skills.gary_tools():
            self.tools.register(tool)
        # The model's own skills go into this home's skills folder, and nowhere else. Every
        # change goes to the learning log.
        self.skill_writer = SkillWriter(self.skills)
        self.skill_writer.on_change = self._log_skill
        self.tools.register(self.skill_writer.tool())
        if config.learning.live:
            self.tools.register(LEARN)
        if config.computer.enabled:
            from gary.computer.tool import COMPUTER

            self.tools.register(COMPUTER)
        # [artifacts] enabled: the artifact tool, and with it the built-in artifacts skill
        if config.artifacts.enabled:
            self.tools.register(ARTIFACT)
        # [suggestions] enabled: the suggest tool (next steps as buttons)
        if config.suggestions.enabled:
            self.tools.register(SUGGEST)
        # [orchestrator] enabled: shown everywhere
        self.store.hide_orchestrator = not config.orchestrator.enabled
        # The owner's PCs (gary/nodes.py): their tools come and go with them
        self.nodes = Nodes(config.home)
        self.nodes.on_change = self._pcs_changed
        # Background processes started from any of this Gary's sessions.
        self.processes = ProcessRegistry()
        self.can_ask = can_ask
        self.mcp = None
        if any(server.enabled for server in config.mcp_servers.values()):
            from gary.mcp.manager import McpManager

            self.mcp = McpManager(
                config.mcp_servers, http_transports=mcp_transports, state_dir=config.home
            )
            for tool in self.mcp.gary_tools():
                self.tools.register(tool)
        self.memory: MemoryManager | None = None
        # The recall gate (gary/memory/gate.py): one for every bank, so a Settings change
        # reaches them all at once.
        from gary.memory.gate import RecallGate

        self.gate = RecallGate(config.memory.gate)
        if config.memory.enabled:
            from gary.memory.service import MemoryService

            if memory_factory is not None or MemoryService(config).installed:
                self.memory = self._make_memory(config)
                for tool in self.memory.gary_tools():
                    self.tools.register(tool)
        self.agent = Agent(
            config=config,
            store=self.store,
            providers=self.providers,
            tools=self.tools,
            policy=self.policy,
            memory=self.memory,
        )
        # For work nobody is watching, such as scheduled jobs: the same agent, except that
        # whatever needs approval is refused.
        unattended_mode = self.policy.mode if self.policy.mode == "allow" else DENY
        self.unattended = Agent(
            config=config,
            store=self.store,
            providers=self.providers,
            tools=self.tools,
            policy=ApprovalPolicy(unattended_mode, self.policy.rules),
            memory=self.memory,
        )
        # The named agents ([agents.<id>]), each an Agent of its own; Gary is self.agent.
        self.agents: dict[str, Agent] = {DEFAULT_AGENT: self.agent}
        self._banks: dict[str, MemoryManager] = {}  # agents with a bank of their own
        # In the daemon: where a subagent's own events go, so its session can be followed live.
        self.on_child: Any = None
        # In the daemon: starts a job now through its scheduler (see set_job_starter).
        self.start_job: Any = None
        self.job_telling: Any = None  # (see set_job_telling)
        # In the daemon: told when a save to memory ends, (session id, what it made)
        self.on_memory_saved: Any = None
        # In the daemon: told when the titles model named a session, (session id, title)
        self.on_title: Any = None
        # The compactions running now, whichever agent started them (the apps show them).
        self.compactions = CompactionTracker()
        self._build_agents()

    def _build_agents(self) -> None:
        """One Agent per configured agent, with its default model and effort, its prompt, and
        its own memory bank when it has one."""
        config = self.config
        shared = [tool for tool in self.tools.tools() if not tool.name.startswith("memory_")]
        agents: dict[str, Agent] = {DEFAULT_AGENT: self.agent}
        # the same agents for work nobody watches (a job naming that agent): approvals refused
        unattended: dict[str, Agent] = {DEFAULT_AGENT: self.unattended}
        nobody = ApprovalPolicy(
            self.policy.mode if self.policy.mode == "allow" else DENY, self.policy.rules
        )
        # Gary may have a bank of his own too ([agents.gary] bank, which Settings can set): then
        # his memory tools, recall and saving use it, for chats and jobs alike.
        gary_bank = config.agent(DEFAULT_AGENT).bank
        memory, tools = self.memory, self.tools
        if self.memory is not None and gary_bank != config.memory.bank:
            memory = self._bank(str(gary_bank))
            tools = ToolRegistry([*shared, *memory.gary_tools()])
        tools = self._own_tools(config.agent(DEFAULT_AGENT), tools)
        for gary in (self.agent, self.unattended):
            gary.memory, gary.tools = memory, tools
            gary.auto_memory = config.agent(DEFAULT_AGENT).auto_memory
        for agent_id in config.agents:
            if agent_id == DEFAULT_AGENT:
                continue
            agent = config.agent(agent_id)
            memory, tools = self.memory, self.tools
            if self.memory is not None and agent.bank != config.memory.bank:
                memory = self._bank(str(agent.bank))
                tools = ToolRegistry([*shared, *memory.gary_tools()])
            tools = self._own_tools(agent, tools)
            own = replace(config, model=str(agent.model), effort=agent.effort)
            if agent.max_steps:
                own = replace(own, max_steps=agent.max_steps)
            built = Agent(
                config=own,
                store=self.store,
                providers=self.providers,
                tools=tools,
                policy=self.policy,
                prompt_sections=list(self.agent.prompt_sections),
                memory=memory,
                agent_id=agent_id,
            )
            built.auto_memory = agent.auto_memory
            agents[agent_id] = built
            unattended[agent_id] = Agent(
                config=own,
                store=self.store,
                providers=self.providers,
                tools=tools,
                policy=nobody,
                prompt_sections=list(self.agent.prompt_sections),
                memory=memory,
                agent_id=agent_id,
            )
            unattended[agent_id].auto_memory = agent.auto_memory
        self.agents = agents
        self.unattended_agents = unattended
        self.orchestrator_agent = self._orchestrator_agent()
        self._wire()

    def _pcs_changed(self) -> None:
        """Another set of PCs is online: every agent gets the tools for those, from its next
        turn on. A turn that runs keeps the list it began with."""
        for name in PC_TOOLS:
            self.tools.unregister(name)
        for tool in pc_tools(self.nodes):
            self.tools.register(tool)
        self._build_agents()
        if self.agent.prompt_sections:  # started
            self._set_prompt_sections()

    def _orchestrator_agent(self) -> Agent:
        """Gary in the orchestrator: his model, memory and approvals, but only the tools that
        orchestrating needs, from those he has, and the sessions tool."""
        gary = self.agent
        keep = [tool for tool in gary.tools.tools() if tool.name in ORCHESTRATOR_TOOLS]
        built = Agent(
            config=gary.config,
            store=self.store,
            providers=self.providers,
            tools=ToolRegistry([*keep, SESSIONS]),
            policy=self.policy,
            prompt_sections=list(gary.prompt_sections),
            memory=gary.memory,
        )
        built.auto_memory = gary.auto_memory
        built.limited = True
        return built

    def agent_of(self, session: Any) -> Agent:
        """The agent that runs a session's turns: the orchestrators' own for an orchestrator,
        else the one its profile names; in a session an orchestrator made, that one without the
        memory the orchestrator has itself."""
        if session is not None and self.store.is_orchestrator(session.id):
            return self.orchestrator_agent
        agent = self.agent_for(session.profile if session is not None else None)
        if session is None or self.store.member(session.id) is None:
            return agent
        return self._without_memory(agent)

    def _without_memory(self, agent: Agent) -> Agent:
        """An agent for a session an orchestrator made: the orchestrator has the memory, and tells
        it what it needs. No recall, no saving and no memory tools. An agent with a memory bank of
        its own keeps it: the orchestrator does not know what is in that one."""
        if agent.memory is None or agent.memory is not self.orchestrator_agent.memory:
            return agent
        about = agent.memory.prompt_section()
        built = copy.copy(agent)  # it shares everything else, what runs now included
        built.memory = None
        built.auto_memory = False
        built.tools = ToolRegistry(
            [tool for tool in agent.tools.tools() if not tool.name.startswith("memory_")]
        )
        built.prompt_sections = [part for part in agent.prompt_sections if part != about]
        return built

    def _own_tools(self, agent: AgentConfig, tools: ToolRegistry) -> ToolRegistry:
        """The tools one agent gets: all of them, or only those its ``tools`` list names, plus
        its own local tools (gary/tools/local.py). Unchanged when it sets neither."""
        if agent.tools is None and not agent.local_tools:
            return tools
        from gary.tools import local

        keep = [
            tool
            for tool in tools.tools()
            if agent.tools is None or any(fnmatchcase(tool.name, n) for n in agent.tools)
        ]
        taken = {tool.name for tool in keep}
        for spec in agent.local_tools:
            if spec.name in taken or tools.get(spec.name) is not None:
                log.warning(
                    "agent %s: local tool %s has a taken name; left out", agent.id, spec.name
                )
                continue
            keep.append(local.build(spec, self.config))
            taken.add(spec.name)
        return ToolRegistry(keep)

    def _wire(self) -> None:
        """What every agent shares: the processes, who can answer, the subagent sink."""
        nobody = getattr(self, "unattended_agents", {DEFAULT_AGENT: self.unattended})
        main = getattr(self, "orchestrator_agent", None)
        every = [self.agent, self.unattended, *self.agents.values(), *nobody.values()]
        every += [main] if main is not None else []
        alone = {id(a) for a in nobody.values()} | {id(self.unattended)}
        for agent in {id(a): a for a in every}.values():
            agent.processes = self.processes
            agent.vault = self.vault
            agent.skills = self.skills
            agent.computer = self.computer
            agent.interactive = self.can_ask and id(agent) not in alone
            agent.on_child = self.on_child
            agent.delegations = getattr(self, "delegations", None)
            agent.start_job = getattr(self, "start_job", None)
            agent.job_telling = getattr(self, "job_telling", None)
            agent.on_title = self._title_named
            agent.compressor.tracker = self.compactions
        if main is not None:
            main.orchestration = getattr(self, "orchestration", None)

    def set_orchestration(self, crew: Any) -> None:
        """The daemon starts the orchestrator's sessions (gary/orchestration.py)."""
        self.orchestration = crew
        self._wire()

    def _log_skill(self, ctx: Any, change: dict[str, str], before: str | None, after: str) -> None:
        """A skill created or changed, live or by a dream: one learning log entry."""
        agent = getattr(ctx, "agent", None)
        actions = {"create": "skill_created", "patch": "skill_patched"}
        LearningStore(self.store.conn).log(
            self.config.agent(getattr(agent, "agent_id", None)).id,
            getattr(agent, "learning_source", LIVE),
            actions.get(change["action"], "skill_file"),
            change["name"]
            if change["file"] == "SKILL.md"
            else f"{change['name']}/{change['file']}",  # noqa: E501
            None if before is None else {**change, "content": before},
            {**change, "content": after},
            session_id=getattr(ctx, "session_id", None) or None,
            dream_id=getattr(agent, "dream_id", None),
            note=getattr(agent, "learning_note", ""),
        )

    def set_delegations(self, delegations: Any) -> None:
        """The daemon runs a chat's subagents in the background (gary/agent/delegations.py)."""
        self.delegations = delegations
        self._wire()

    def set_child_sink(self, sink: Any) -> None:
        self.on_child = sink
        self._wire()

    def set_job_telling(self, telling: Any) -> None:
        """The daemon's word on whether a chat's turn was started by a job's result: such a turn
        can't run a job that delivers to the same chat (the jobs tool)."""
        self.job_telling = telling
        self._wire()

    def set_job_starter(self, start: Any) -> None:
        """The daemon's scheduler: ``start(job)`` runs a job now, False while it runs already.
        The jobs tool's ``run`` uses it; without one (no daemon), ``run`` says so."""
        self.start_job = start
        self._wire()

    def _make_memory(self, config: Config) -> MemoryManager:
        """One provider per bank. Its manager owns it until this runtime closes."""
        from gary.memory.manager import MemoryManager

        factory = self._memory_factory
        manager = MemoryManager(
            config,
            transport=self._memory_transport,
            gate=self.gate,
            provider=factory(config.memory.bank) if factory is not None else None,
        )
        manager.on_saved = self._memory_saved
        return manager

    def _bank(self, bank: str) -> MemoryManager:
        if bank not in self._banks:
            settings = replace(self.config.memory, bank=bank)
            self._banks[bank] = self._make_memory(replace(self.config, memory=settings))
        return self._banks[bank]

    def _title_named(self, session_id: str, title: str) -> None:
        listener = getattr(self, "on_title", None)
        if listener is not None:
            listener(session_id, title)

    def _memory_saved(self, session_id: str, event: dict[str, Any]) -> None:
        listener = getattr(self, "on_memory_saved", None)
        if listener is not None:
            listener(session_id, event)

    def agent_for(self, profile: str | None) -> Agent:
        """The agent a session belongs to (its profile); Gary for old and removed ones."""
        return self.agents.get(self.config.agent(profile).id, self.agent)

    def unattended_for(self, agent_id: str | None) -> Agent:
        """That agent for work nobody is watching (a scheduled job): whatever needs approval
        is refused. Gary's unattended agent for an unknown or removed agent."""
        return self.unattended_agents.get(self.config.agent(agent_id).id, self.unattended)

    def reconfigure(self, config: Config) -> None:
        """Take a changed config into use where that works without a restart: the default
        model and effort, and the approval mode. MCP servers and memory are built at start and
        need a restart (the settings API says so)."""
        self.config = config
        # [memory.gate] applies to the next message, in every bank
        self.gate.settings = config.memory.gate
        # [learning] live switches the learn tool on and off for new requests
        if config.learning.live and self.tools.get(LEARN_TOOL) is None:
            self.tools.register(LEARN)
        elif not config.learning.live and self.tools.get(LEARN_TOOL) is not None:
            self.tools.unregister(LEARN_TOOL)
        # [computer] enabled switches the computer tool on and off for new requests
        from gary.computer.tool import COMPUTER

        self.computer.reconfigure(config)
        if config.computer.enabled and self.tools.get(COMPUTER.name) is None:
            self.tools.register(COMPUTER)
        elif not config.computer.enabled and self.tools.get(COMPUTER.name) is not None:
            self.tools.unregister(COMPUTER.name)
        # [artifacts] enabled likewise for the artifact tool (and so its skill)
        if config.artifacts.enabled and self.tools.get(ARTIFACT.name) is None:
            self.tools.register(ARTIFACT)
        elif not config.artifacts.enabled and self.tools.get(ARTIFACT.name) is not None:
            self.tools.unregister(ARTIFACT.name)
        # [suggestions] enabled likewise for the suggest tool
        if config.suggestions.enabled and self.tools.get(SUGGEST.name) is None:
            self.tools.register(SUGGEST)
        elif not config.suggestions.enabled and self.tools.get(SUGGEST.name) is not None:
            self.tools.unregister(SUGGEST.name)
        # [orchestrator] enabled likewise for whether it is in the lists
        self.store.hide_orchestrator = not config.orchestrator.enabled
        for provider in self.providers.reconfigure(config):  # rebuilt on first use
            with contextlib.suppress(RuntimeError):  # no loop running: nothing to close on
                task = asyncio.get_running_loop().create_task(provider.aclose())
                self._closing.add(task)
                task.add_done_callback(self._closing.discard)
        for agent in (self.agent, self.unattended):
            agent.config = config
            agent.compressor.config = config
            # [compression] applies to the next message (the threshold is set from the apps)
            agent.compressor.settings = config.compression
        # The config's mode, also back from deny (Settings switched to deny, then to ask again);
        # where nobody can approve, asking is refused, as at the start.
        mode = config.approval_mode
        self.policy.mode = DENY if not self.can_ask and mode == "ask" else mode
        self.unattended.policy.mode = "allow" if config.approval_mode == "allow" else DENY
        self._build_agents()
        if self.agent.prompt_sections:  # started: the tool list may have changed
            self._set_prompt_sections()

    async def start(self) -> None:
        """Connect to what needs connecting, then fix the indexes that new sessions will carry."""
        # a Vault use that was running when Gary stopped is never run again
        self.vault.interrupted_at_start()
        if self.memory is not None:
            self.memory.start()
        if self.mcp is not None:
            await self.mcp.start()
        self._set_prompt_sections()

    def _set_prompt_sections(self) -> None:
        """Skills, memory and MCP servers, listed in every agent's system prompt. Built again
        when a switch adds or removes a tool, so a built-in skill follows its tool."""
        sections: list[str] = [self.skills.prompt_section()]
        if self.memory is not None:
            sections.append(self.memory.prompt_section())
        if self.mcp is not None:
            sections.append(self.mcp.prompt_section())
        self.agent.prompt_sections = [section for section in sections if section]
        self.unattended.prompt_sections = list(self.agent.prompt_sections)
        for agent in [*self.agents.values(), *self.unattended_agents.values()]:
            agent.prompt_sections = list(self.agent.prompt_sections)
        # an agent without skill_view (or the MCP tools) isn't told about skills (or servers)
        self.orchestrator_agent.prompt_sections = list(self.agent.prompt_sections)
        for agent in [self.agent, self.unattended, *self.agents.values(), self.orchestrator_agent]:
            self._fit_sections(agent)
        for agent in self.unattended_agents.values():
            self._fit_sections(agent)

    def _fit_sections(self, agent: Agent) -> None:
        if agent.tools is self.tools:
            return
        if self.memory is not None and agent.memory is not None and agent.memory is not self.memory:
            # Another bank may offer different memory tools.
            default = self.memory.prompt_section()
            agent.prompt_sections = [
                agent.memory.prompt_section() if s == default else s for s in agent.prompt_sections
            ]
        skills = self.skills.prompt_section()
        servers = self.mcp.prompt_section() if self.mcp is not None else ""
        drop = set()
        if agent.tools.get("skill_view") is None and skills:
            drop.add(skills)
        if agent.tools.get("mcp_call") is None and servers:
            drop.add(servers)
        if drop:
            agent.prompt_sections = [s for s in agent.prompt_sections if s not in drop]

    async def aclose(self) -> None:
        self.nodes.close()
        await self.processes.aclose()
        if self.memory is not None:
            await self.memory.aclose()
        for manager in self._banks.values():
            await manager.aclose()
        if self.mcp is not None:
            await self.mcp.aclose()
        await self.providers.aclose()
        await self.gate.aclose()

    def close(self) -> None:
        self.store.close()
