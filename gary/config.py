"""Runtime configuration.

Everything personal lives in ``~/.gary/`` (override with ``GARY_HOME``), never in the repo:

- ``config.toml``: model, providers, approval rules, web search backend
- ``.env``: API keys, loaded into the environment at startup
- ``gary.db``: sessions, usage and (later) jobs
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from gary.themes.ids import ThemeIdError
from gary.themes.ids import parse_id as parse_theme_id
from gary.voice import LANGUAGE as VOICE_LANGUAGE
from gary.voice import MODEL_ID, VOICE_ID
from gary.voice import PROVIDERS as VOICE_PROVIDERS
from gary.voice.terms import MOST as KEY_TERMS_MOST
from gary.voice.terms import problem as key_term_problem

DEFAULT_MODEL = "anthropic/claude-opus-5-5"
DEFAULT_PROFILE = "default"
DEFAULT_SERVE_PORT = 7317
# Web origins that may call `gary serve` from a browser engine: the desktop app (Tauri serves it
# from tauri://localhost on macOS and Linux and from http(s)://tauri.localhost on Windows) and its
# Vite dev server. More can be added with [serve] cors_origins.
DEFAULT_CORS_ORIGINS = (
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "http://localhost:1420",
    "http://127.0.0.1:1420",
)
DEFAULT_MEMORY_PORT = 7318

# Providers that work without any config beyond an API key in the environment.
BUILTIN_PROVIDERS: dict[str, dict[str, Any]] = {
    "anthropic": {"type": "anthropic", "api_key_env": "ANTHROPIC_API_KEY"},
    "openai": {
        "type": "openai",
        "base_url": "https://api.openai.com/v1",
        "api_key_env": "OPENAI_API_KEY",
    },
    "openrouter": {
        "type": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "api_key_env": "OPENROUTER_API_KEY",
    },
}


# Reasoning effort levels, as the Anthropic API names them. Other providers ignore effort.
EFFORTS = ("low", "medium", "high", "xhigh", "max")

# The agent every Gary has: the one the top-level model and effort belong to. Sessions made
# before there were agents carry the profile "default", which is this agent too.
DEFAULT_AGENT = "gary"
GARY_COLOUR = "#f2902b"
AGENT_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")


class ConfigError(Exception):
    """The config file is missing something or has a value we cannot use."""


def gary_home() -> Path:
    override = os.environ.get("GARY_HOME")
    return Path(override).expanduser() if override else Path.home() / ".gary"


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    type: str
    base_url: str | None = None
    api_key: str | None = None
    api_key_env: str | None = None
    options: dict[str, Any] = field(default_factory=dict)
    models: tuple[str, ...] = ()  # what the model picker offers; empty means the built-in list

    def resolve_api_key(self) -> str | None:
        if self.api_key:
            return self.api_key
        if self.api_key_env:
            return os.environ.get(self.api_key_env) or None
        return None


@dataclass(frozen=True)
class RuleConfig:
    pattern: str
    reason: str
    tools: tuple[str, ...] = ("terminal",)


@dataclass(frozen=True)
class McpServerConfig:
    """One MCP server: reached over HTTP (``url``) or started as a child process (``command``)."""

    name: str
    url: str | None = None
    command: str | None = None
    args: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    enabled: bool = True
    timeout: float = 120.0  # seconds for one request, including a tool call


GATE_PROVIDERS = ("jev", "laya", "custom")
# Where each gate provider answers, and the model it is asked for, when the config names none.
GATE_URLS = {
    "jev": "https://api.typesafe.ai/v1/systemone",
    "laya": "http://127.0.0.1:8311/v1/systemone",
    "custom": "",
}
GATE_MODELS = {"jev": "jev-latest", "laya": "multilingual", "custom": "jev-latest"}
GATE_KEY_ENV = re.compile(r"[A-Z][A-Z0-9_]{0,62}_(KEY|TOKEN)")


@dataclass(frozen=True)
class GateConfig:
    """``[memory.gate]``: before a later message's automatic recall, a small classifier (Jev by
    default) scores whether the message needs memory at all; below ``threshold`` the search is
    skipped. Any failure searches as before (gary/memory/gate.py)."""

    enabled: bool = False
    provider: str = "jev"  # jev, laya or custom (same wire format)
    url: str = ""  # empty: the provider's own (GATE_URLS)
    api_key_env: str = "JEV_API_KEY"  # the secret lives in .env; Laya runs without one
    model: str = ""  # empty: the provider's own (GATE_MODELS)
    threshold: float = 0.3  # scores below this skip the search
    first_message: bool = False  # gate a session's first message too (it almost always needs it)
    timeout_ms: int = 1000

    @property
    def endpoint(self) -> str:
        return self.url or GATE_URLS.get(self.provider, "")

    @property
    def model_name(self) -> str:
        return self.model or GATE_MODELS.get(self.provider, "jev-latest")


@dataclass(frozen=True)
class MemoryConfig:
    """Long-term memory. Hindsight runs as its own process, which Gary installs, starts and
    lets stop itself when idle. See "Memory" in docs/config.md."""

    enabled: bool = True  # has no effect until Hindsight is installed with `gary memory install`
    bank: str = "gary"
    port: int = DEFAULT_MEMORY_PORT
    idle_timeout: int = 900  # seconds without requests before Hindsight exits
    # The longest a turn waits for memories before going on. A recall takes 2-4 s on a home
    # server's CPU (the reranker), so less than that answers most turns without memory.
    recall_timeout_ms: int = 4000
    # The first message of a session waits this long instead: there is no earlier search to fall
    # back on, and a big bank (20k+ memories) takes 10-15 s on this CPU.
    first_recall_timeout_ms: int = 30000
    recall_budget: str = "mid"  # low, mid or high
    auto_retain: bool = True  # save every finished turn, the way Hermes does
    recall_max_tokens: int = 2000
    llm_provider: str = "claude-code"
    llm_model: str = "claude-haiku-5-5"
    database_url: str = "pg0://gary"  # Hindsight's own embedded Postgres, in its own instance
    package: str = ""  # empty: the engine Gary ships with (memory/); else a pip requirement
    url: str | None = None  # use a Hindsight that already runs instead of Gary's own
    api_key_env: str | None = None  # server-side bearer token for an external engine
    command: tuple[str, ...] = ()  # replaces the installed executable; for development
    env: dict[str, str] = field(default_factory=dict)  # extra environment for Hindsight
    view_graphics: str = "auto"  # /memory-view as a sixel picture: auto, sixel or text
    gate: GateConfig = field(default_factory=GateConfig)  # [memory.gate]: skip needless recalls


@dataclass(frozen=True)
class UIConfig:
    """How the terminal looks."""

    mascot: bool = True  # Quiff in the header and over the status line while a turn runs


@dataclass(frozen=True)
class AppearanceConfig:
    """How the apps look: the id of the active theme (gary/themes, docs/themes.md). `gary` is
    the built-in; the daemon falls back to it when the chosen one is gone or no longer valid."""

    theme: str = "gary"


DEFAULT_MARKET = "https://gary-agent.space"


@dataclass(frozen=True)
class VoiceConfig:
    """Talking with Gary (gary/voice): a provider's speech to text and text to speech around
    Gary's own turns. The key is the provider's secret in `.env`, never here."""

    enabled: bool = False
    provider: str = "elevenlabs"
    voice: str = ""  # a voice id; empty: the provider's first default voice
    tts_model: str = "eleven_flash_v2_5"
    # Speech to text. scribe_v2: on the owner's own recordings (Norwegian, a dialect, a phone's far
    # microphone) it got the words right where scribe_v3 did not (docs/config.md, Voice).
    stt_model: str = "scribe_v2"
    language: str = ""  # empty: the provider detects it
    # Words speech to text is told to expect (names, places), sent with every clip after his own:
    # Gary, the agents' and the MCP servers' names are always added (gary/voice/terms.py).
    key_terms: tuple[str, ...] = ()
    # A spoken turn's own model (provider/model) and effort. Model empty: a fast model of the
    # chat's provider by itself; "chat": the chat's own. Effort empty: low with the fast model,
    # else the chat's (gary/agent/voice.py).
    model: str = ""
    effort: str = ""
    # "Voice may only read": a spoken turn's own tool calls may not change anything; harder
    # jobs go to a subagent on the chat's model (gary/agent/voice.py).
    read_only: bool = True
    # Voice mode in the apps sends its trace (phases, timings, levels, errors; no audio and no
    # words), kept under cache/voice-traces/ (gary/voice/trace.py).
    trace: bool = True
    # Keep his last spoken clips in cache/voice-clips/ (the audio and what it was heard as), for
    # finding faults; off by default, and all deleted when it goes off (gary/voice/clips.py).
    keep_clips: bool = False


@dataclass(frozen=True)
class ThemesConfig:
    """The theme marketplace's website. Empty turns the marketplace off (installed themes and
    files still work)."""

    market: str = DEFAULT_MARKET


@dataclass(frozen=True)
class DelegateConfig:
    """Subagents started with the delegate tool."""

    max_children: int = 3  # at the same time; more tasks wait for a free place
    max_steps: int = 100  # model requests per child
    timeout: int = 600  # seconds of work per child (waiting for an approval does not count)


@dataclass(frozen=True)
class TrustConfig:
    """The trust check (docs/design/security.md): before an action with side effects, a model
    with no tools checks the owner's own words for permission. Payments always ask; that is not
    a setting."""

    enabled: bool = True
    model: str = ""  # empty: the session's own model
    timeout: float = 15.0  # seconds; no answer in time means: ask


@dataclass(frozen=True)
class SecurityConfig:
    """The terminal sandbox (Landlock): commands Gary runs can't read Gary's secrets or rewrite
    its config. ``protect`` adds paths (e.g. ~/.ssh) the commands may not read either."""

    sandbox: bool = True
    protect: tuple[str, ...] = ()
    vault: bool = True  # the Vault (logins, cards, secrets the model never sees)


@dataclass(frozen=True)
class ComputerConfig:
    """Gary's computer (docs/design/security.md §6): a browser in a Docker container. Off until
    the owner turns it on; it needs Docker and the image (scripts/computer)."""

    enabled: bool = False
    idle_minutes: int = 10
    width: int = 1280
    height: int = 800
    memory_mb: int = 0  # the container's memory limit; 0: 2048, or half of a smaller machine
    image: str = "gary-computer"
    name: str = ""  # the container's name; empty: gary-computer-<hash of the home>
    testsite: bool = False  # serve the fake test site inside the box (tests only)


@dataclass(frozen=True)
class ArtifactsConfig:
    """Artifacts (gary/artifacts.py): the artifact tool and its built-in skill. Off removes the
    tool; the artifacts already made stay, on the Artifacts page."""

    enabled: bool = True


@dataclass(frozen=True)
class ReviewConfig:
    """Review after build (gary/agent/review.py): when a top-level turn changed code in a git
    repo, a separate reviewer with a fresh context checks the diff, and Gary fixes what it
    finds. Off by default: it costs extra model calls on every turn that changes code."""

    enabled: bool = False
    max_rounds: int = 2  # reviews per turn, at most (a fix round follows all but the last)
    model: str = ""  # provider/model; empty: the session's own model


@dataclass(frozen=True)
class ProgressConfig:
    """Noticing a turn that goes in circles (gary/agent/progress.py). Each tool call that brings
    nothing the turn had not already seen adds one, each one that brings something new takes one
    off. At ``nudge_after`` the model is told and the score starts again from there; at
    ``stop_after`` (so ``stop_after - nudge_after`` calls after the note) the turn ends with what
    it found so far. Waiting on a process is never counted."""

    enabled: bool = True
    nudge_after: int = 3
    stop_after: int = 8  # 0: tell the model, never end the turn


@dataclass(frozen=True)
class TitlesConfig:
    """Session titles (gary/agent/titles.py): a small model names a new chat from its first
    message, in the background. Empty: the first line of the message stays the title."""

    model: str = ""  # provider/model; empty: off


@dataclass(frozen=True)
class SuggestionsConfig:
    """Next steps as buttons: the ``suggest`` tool and its line in the system prompt. Off
    removes both."""

    enabled: bool = True


@dataclass(frozen=True)
class LearningConfig:
    """Learning (docs/design/learning.md): the learn tool, the rules in the prompt, and the
    nightly dream. Nothing about it is ever announced; it all goes to the learning log."""

    live: bool = True  # the learn tool: a correction becomes a lesson at once
    dream: bool = True  # the nightly pass over the day's sessions
    dream_at: str = "03:30"  # HH:MM on the owner's clock (the top-level timezone)
    dream_model: str | None = None  # provider/model; unset means the agent's own model
    dream_requests: int = 30  # model requests per dream, at most
    dream_tokens: int = 300_000  # input plus output tokens per dream, at most
    max_rules: int = 12  # lessons in a new session's prompt, at most
    max_chars: int = 2000  # characters of lessons in the prompt, at most


DREAM_AT = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")


# How low and how high the apps may set ``compression.threshold`` (the share of the window at
# which a session is compacted). Below a fifth the system prompt, the tool list and the protected
# messages leave too little room for the summary to bring the session under the mark, so it would
# be compacted again and again. Above nine tenths a single tool round (a result is up to 30,000
# characters, several can come in one round) can fill what is left of the window before the
# next check. The config file may hold any value from 0 to 1; only the apps are held to these.
THRESHOLD_MIN = 0.2
THRESHOLD_MAX = 0.9


@dataclass(frozen=True)
class CompressionConfig:
    """When and how long sessions are compacted (docs/config.md, "Compaction of long sessions")."""

    enabled: bool = True
    threshold: float = 0.5  # compact when the context passes this share of the model's window
    protect_first_n: int = 3  # messages at the start that are never touched
    protect_last_n: int = 20  # messages at the end that are never touched
    target_ratio: float = 0.2  # share of the window to aim for after summarizing
    max_attempts: int = 3  # tries at a summary before settling for pruning alone
    model: str | None = None  # provider/model for summaries; the session's own model if unset
    context_window: int | None = None  # tokens; overrides the built-in table
    # Filled from [providers.*] when the config is loaded, not set in [compression]:
    # a provider's own ``context_window``, which providers go through OpenRouter (whose model
    # list states each model's window), and Gary's home for the cached list.
    provider_windows: dict[str, int] = field(default_factory=dict)
    openrouter_providers: frozenset[str] = frozenset()
    grok_providers: frozenset[str] = frozenset()  # their models' windows come from xAI's CLI
    home: Path | None = None


CHANNELS = ("telegram", "discord")
# Where each channel's bot token lives (in .env, set from Settings > Channels).
CHANNEL_TOKENS = {"telegram": "GARY_TELEGRAM_TOKEN", "discord": "GARY_DISCORD_TOKEN"}


@dataclass(frozen=True)
class ChannelConfig:
    """``[channels.telegram]`` or ``[channels.discord]``: off by default. Only user ids on
    ``allow`` are answered; with an empty list nobody is."""

    name: str
    enabled: bool = False
    allow: tuple[str, ...] = ()
    agent: str = "gary"
    api_url: str | None = None  # another Bot API or REST base (a self-hosted one, or tests)
    gateway_url: str | None = None  # Discord only: the gateway, instead of asking for it


@dataclass(frozen=True)
class AgentConfig:
    """One named agent in this Gary: ``[agents.<id>]``. Unset model, effort and bank fall back
    to the top-level model and effort and ``[memory] bank``."""

    id: str
    name: str
    colour: str = GARY_COLOUR
    model: str | None = None
    effort: str | None = None
    prompt: str | None = None  # a file in the Gary home with the agent's own instructions
    bank: str | None = None
    # Models to answer with, in order, when the agent's own model keeps failing (overloaded,
    # rate limited, down). None means the top-level ``fallback``.
    fallback: tuple[str, ...] | None = None
    # The only tools this agent may use (names, ``memory_*`` style patterns allowed). None means
    # every tool this Gary has. Its own ``local_tools`` are always there.
    tools: tuple[str, ...] | None = None
    # Tool calls per turn; None means the top-level ``max_steps``.
    max_steps: int | None = None
    # Tools only this agent has: ``[agents.<id>.local_tools.<name>]`` (gary/tools/local.py).
    local_tools: tuple[LocalTool, ...] = ()
    # False: no automatic recall before a turn and no save after it; the memory tools stay
    # (Hermes' memory_mode "tools"). The phone agent pip: a recall costs seconds it can't spend
    # on a spoken answer, and its morning photo checks must not become memories.
    auto_memory: bool = True


# A local tool may only reach this machine (the loopback interface).
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
LOCAL_TOOL_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


@dataclass(frozen=True)
class LocalTool:
    """One of an agent's own tools: an HTTP endpoint on this machine (``url``, loopback only) or
    a script in the scripts folder (``script``, run in the sandbox with the call's input as JSON
    in ``GARY_TOOL_ARGS``). The model sees ``description`` and ``parameters``; the answer (the
    response body, or the script's stdout) is the tool's result."""

    name: str
    description: str
    parameters: dict[str, Any]
    url: str = ""
    method: str = "POST"
    script: str = ""
    token_file: str = ""  # http only: sent as "Authorization: Bearer <the file's text>"
    timeout: float = 15.0
    read_only: bool = False

    @property
    def kind(self) -> str:
        return "http" if self.url else "script"


@dataclass(frozen=True)
class PushConfig:
    """``[push]``: notifications to the iPhone app through APNs (gary/push.py). Off unless it is
    turned on and the key, its id and the team id are all there."""

    enabled: bool = False
    key: str = ""  # path to the .p8 file from Apple; ~ and relative paths are from Gary's home
    key_id: str = ""
    team_id: str = ""
    topic: str = "com.example.gary"  # the app's bundle id
    url: str | None = None  # instead of Apple's servers, for tests

    def key_path(self, home: Path) -> Path:
        path = Path(os.path.expanduser(self.key))
        return path if path.is_absolute() else home / path

    @property
    def ready(self) -> bool:
        return bool(self.enabled and self.key and self.key_id and self.team_id and self.topic)


# How small the orchestrator's idle threshold may be: below it the system prompt and the tool list
# are most of the context, and compacting gives nothing back.
ORCHESTRATOR_MIN = 20_000


@dataclass(frozen=True)
class OrchestratorConfig:
    """``[orchestrator]``: Gary's one standing chat (docs/design/orchestrator.md)."""

    enabled: bool = True  # False hides it: no list, no Home, no push; nothing is deleted
    compact_at: int = 200_000  # tokens in use at which it is compacted while idle; 0: never
    idle_minutes: int = 10  # how long nobody has used it before that


@dataclass(frozen=True)
class Config:
    home: Path
    model: str = DEFAULT_MODEL
    max_tokens: int = 64000
    effort: str | None = None  # one of EFFORTS, or None for the model's own default
    # The owner's time zone (IANA, like "America/New_York"): the nightly dream and jobs without
    # their own zone keep this wall clock. "" is the machine's, which on a cloud server is
    # usually UTC.
    timezone: str = ""
    # Models that answer, in order, when the model keeps failing after its retries.
    fallback: tuple[str, ...] = ()
    max_steps: int = 200
    profile: str = DEFAULT_PROFILE
    providers: dict[str, ProviderConfig] = field(default_factory=dict)
    approval_mode: str = "ask"
    approval_defaults: bool = True
    approval_rules: tuple[RuleConfig, ...] = ()
    web: dict[str, Any] = field(default_factory=dict)
    compression: CompressionConfig = field(default_factory=CompressionConfig)
    mcp_servers: dict[str, McpServerConfig] = field(default_factory=dict)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    serve_host: str = "127.0.0.1"
    serve_port: int = DEFAULT_SERVE_PORT
    serve_cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    serve_web: bool = True  # the web UI under / and its cookie login
    ui: UIConfig = field(default_factory=UIConfig)
    delegate: DelegateConfig = field(default_factory=DelegateConfig)
    learning: LearningConfig = field(default_factory=LearningConfig)
    trust: TrustConfig = field(default_factory=TrustConfig)
    security: SecurityConfig = field(default_factory=SecurityConfig)
    computer: ComputerConfig = field(default_factory=ComputerConfig)
    artifacts: ArtifactsConfig = field(default_factory=ArtifactsConfig)
    review: ReviewConfig = field(default_factory=ReviewConfig)
    progress: ProgressConfig = field(default_factory=ProgressConfig)
    titles: TitlesConfig = field(default_factory=TitlesConfig)
    suggestions: SuggestionsConfig = field(default_factory=SuggestionsConfig)
    orchestrator: OrchestratorConfig = field(default_factory=OrchestratorConfig)
    appearance: AppearanceConfig = field(default_factory=AppearanceConfig)
    themes: ThemesConfig = field(default_factory=ThemesConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    agents: dict[str, AgentConfig] = field(default_factory=dict)
    channels: dict[str, ChannelConfig] = field(default_factory=dict)
    push: PushConfig = field(default_factory=PushConfig)

    @property
    def db_path(self) -> Path:
        return self.home / "gary.db"

    def agent(self, ref: str | None) -> AgentConfig:
        """The agent a session's profile names, with its model, effort and bank filled in.
        "default" (sessions made before agents) and agents that were removed are Gary."""
        agents = self.agents or {DEFAULT_AGENT: AgentConfig(DEFAULT_AGENT, "Gary")}
        found = agents.get(ref or DEFAULT_AGENT) or agents[DEFAULT_AGENT]
        return AgentConfig(
            id=found.id,
            name=found.name,
            colour=found.colour,
            model=found.model or self.model,
            effort=found.effort or self.effort,
            prompt=found.prompt,
            bank=found.bank or self.memory.bank,
            fallback=found.fallback if found.fallback is not None else self.fallback,
            tools=found.tools,
            max_steps=found.max_steps,
            local_tools=found.local_tools,
            auto_memory=found.auto_memory,
        )

    def provider(self, name: str) -> ProviderConfig:
        try:
            return self.providers[name]
        except KeyError:
            known = ", ".join(sorted(self.providers))
            raise ConfigError(f"unknown provider '{name}' (known: {known})") from None


def load_env_file(path: Path) -> None:
    """Load ``KEY=VALUE`` lines into the environment without overriding what is already set."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _providers(raw: dict[str, Any]) -> dict[str, ProviderConfig]:
    merged: dict[str, dict[str, Any]] = {k: dict(v) for k, v in BUILTIN_PROVIDERS.items()}
    for name, entry in raw.items():
        if not isinstance(entry, dict):
            raise ConfigError(f"[providers.{name}] must be a table")
        merged.setdefault(name, {}).update(entry)

    out: dict[str, ProviderConfig] = {}
    for name, entry in merged.items():
        kind = entry.pop("type", None)
        if not kind:
            raise ConfigError(f"[providers.{name}] needs a type ('anthropic' or 'openai')")
        base_url = entry.pop("base_url", None)
        if kind == "openai" and not base_url:
            raise ConfigError(f"[providers.{name}] needs a base_url")
        models = entry.pop("models", [])
        if not isinstance(models, list) or not all(isinstance(m, str) and m for m in models):
            raise ConfigError(f"[providers.{name}] models must be a list of model names")
        extra = entry.get("extra_models", [])
        if not isinstance(extra, list) or not all(isinstance(m, str) and m for m in extra):
            raise ConfigError(f"[providers.{name}] extra_models must be a list of model names")
        for switch in ("reasoning_effort", "reasoning_content"):
            if switch in entry and not isinstance(entry[switch], bool):
                raise ConfigError(f"[providers.{name}] {switch} must be true or false")
        out[name] = ProviderConfig(
            name=name,
            type=kind,
            base_url=base_url,
            api_key=entry.pop("api_key", None),
            api_key_env=entry.pop("api_key_env", None),
            options=entry,
            models=tuple(models),
        )
    return out


_ENV_REF = re.compile("[$][{]([A-Za-z_][A-Za-z0-9_]*)[}]")


def expand_env(value: str, where: str) -> str:
    """Replace ``${NAME}`` with the environment variable, so secrets can stay in ``.env``."""

    def lookup(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in os.environ:
            raise ConfigError(f"{where} refers to ${{{name}}}, which is not set")
        return os.environ[name]

    return _ENV_REF.sub(lookup, value)


def _cors_origins(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise ConfigError('[serve] cors_origins must be a list of origins, like ["https://x.y"]')
    extra = [item.strip().rstrip("/") for item in raw if item.strip()]
    return tuple(dict.fromkeys([*DEFAULT_CORS_ORIGINS, *extra]))


def _ui(raw: Any) -> UIConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[ui] must be a table")
    unknown = set(raw) - {"mascot"}
    if unknown:
        raise ConfigError(f"[ui] has unknown keys: {', '.join(sorted(unknown))}")
    mascot = raw.get("mascot", True)
    if not isinstance(mascot, bool):
        raise ConfigError("[ui] mascot must be true or false")
    return UIConfig(mascot=mascot)


def _delegate(raw: Any) -> DelegateConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[delegate] must be a table")
    unknown = set(raw) - set(DelegateConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[delegate] has unknown keys: {', '.join(sorted(unknown))}")
    values: dict[str, int] = {}
    for key, low, high in (("max_children", 1, 8), ("max_steps", 1, 500), ("timeout", 10, 7200)):
        if key in raw:
            value = raw[key]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ConfigError(f"[delegate] {key} must be a whole number from {low} to {high}")
            values[key] = value
    return DelegateConfig(**values)


def _trust(raw: Any) -> TrustConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[trust] must be a table")
    unknown = set(raw) - set(TrustConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[trust] has unknown keys: {', '.join(sorted(unknown))}")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError("[trust] enabled must be true or false")
    model = raw.get("model", "")
    if not isinstance(model, str):
        raise ConfigError("[trust] model must be a model name such as claude/claude-haiku-5-5")
    timeout = raw.get("timeout", 15.0)
    if isinstance(timeout, bool) or not isinstance(timeout, int | float) or not 2 <= timeout <= 120:
        raise ConfigError("[trust] timeout must be a number of seconds from 2 to 120")
    return TrustConfig(enabled=enabled, model=model.strip(), timeout=float(timeout))


def _security(raw: Any) -> SecurityConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[security] must be a table")
    unknown = set(raw) - set(SecurityConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[security] has unknown keys: {', '.join(sorted(unknown))}")
    sandbox = raw.get("sandbox", True)
    if not isinstance(sandbox, bool):
        raise ConfigError("[security] sandbox must be true or false")
    protect = raw.get("protect", [])
    if not isinstance(protect, list) or not all(isinstance(p, str) and p for p in protect):
        raise ConfigError("[security] protect must be a list of paths")
    vault = raw.get("vault", True)
    if not isinstance(vault, bool):
        raise ConfigError("[security] vault must be true or false")
    return SecurityConfig(sandbox=sandbox, protect=tuple(protect), vault=vault)


def _computer(raw: Any) -> ComputerConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[computer] must be a table")
    unknown = set(raw) - set(ComputerConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[computer] has unknown keys: {', '.join(sorted(unknown))}")
    values: dict[str, Any] = {}
    for key in ("enabled", "testsite"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise ConfigError(f"[computer] {key} must be true or false")
            values[key] = raw[key]
    for key, low, high in (("idle_minutes", 1, 1440), ("width", 640, 2560), ("height", 400, 1600)):
        if key in raw:
            value = raw[key]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ConfigError(f"[computer] {key} must be a whole number from {low} to {high}")
            values[key] = value
    if "memory_mb" in raw:
        value = raw["memory_mb"]
        whole = isinstance(value, int) and not isinstance(value, bool)
        if not whole or (value != 0 and not 512 <= value <= 65536):
            raise ConfigError("[computer] memory_mb must be 0 (automatic) or from 512 to 65536")
        values["memory_mb"] = value
    for key in ("image", "name"):
        if key in raw:
            if not isinstance(raw[key], str):
                raise ConfigError(f"[computer] {key} must be text")
            values[key] = raw[key].strip()
    return ComputerConfig(**values)


def _artifacts(raw: Any) -> ArtifactsConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[artifacts] must be a table")
    unknown = set(raw) - set(ArtifactsConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[artifacts] has unknown keys: {', '.join(sorted(unknown))}")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError("[artifacts] enabled must be true or false")
    return ArtifactsConfig(enabled=enabled)


def _review(raw: Any) -> ReviewConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[review] must be a table")
    unknown = set(raw) - set(ReviewConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[review] has unknown keys: {', '.join(sorted(unknown))}")
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("[review] enabled must be true or false")
    rounds = raw.get("max_rounds", 2)
    if isinstance(rounds, bool) or not isinstance(rounds, int) or not 1 <= rounds <= 5:
        raise ConfigError("[review] max_rounds must be a whole number from 1 to 5")
    model = raw.get("model", "")
    if not isinstance(model, str) or (model.strip() and "/" not in model):
        raise ConfigError("[review] model must be written provider/model, or empty")
    return ReviewConfig(enabled=enabled, max_rounds=rounds, model=model.strip())


def _progress(raw: Any) -> ProgressConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[progress] must be a table")
    unknown = set(raw) - set(ProgressConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[progress] has unknown keys: {', '.join(sorted(unknown))}")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError("[progress] enabled must be true or false")
    nudge = raw.get("nudge_after", ProgressConfig.nudge_after)
    if isinstance(nudge, bool) or not isinstance(nudge, int) or not 1 <= nudge <= 100:
        raise ConfigError("[progress] nudge_after must be a whole number from 1 to 100")
    stop = raw.get("stop_after", ProgressConfig.stop_after)
    if isinstance(stop, bool) or not isinstance(stop, int) or not 0 <= stop <= 500:
        raise ConfigError("[progress] stop_after must be a whole number from 0 to 500")
    if stop and stop <= nudge:
        raise ConfigError("[progress] stop_after must be larger than nudge_after, or 0")
    return ProgressConfig(enabled=enabled, nudge_after=nudge, stop_after=stop)


def _titles(raw: Any) -> TitlesConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[titles] must be a table")
    unknown = set(raw) - set(TitlesConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[titles] has unknown keys: {', '.join(sorted(unknown))}")
    model = raw.get("model", "")
    if not isinstance(model, str) or (model.strip() and "/" not in model):
        raise ConfigError("[titles] model must be written provider/model, or empty")
    return TitlesConfig(model=model.strip())


def _orchestrator(raw: Any) -> OrchestratorConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[orchestrator] must be a table")
    unknown = set(raw) - set(OrchestratorConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[orchestrator] has unknown keys: {', '.join(sorted(unknown))}")
    made = OrchestratorConfig(**raw)
    if not isinstance(made.enabled, bool):
        raise ConfigError("[orchestrator] enabled must be true or false")
    for key in ("compact_at", "idle_minutes"):
        value = getattr(made, key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"[orchestrator] {key} must be a whole number")
    if made.compact_at != 0 and made.compact_at < ORCHESTRATOR_MIN:
        raise ConfigError(
            f"[orchestrator] compact_at must be at least {ORCHESTRATOR_MIN} tokens, or 0 for never"
        )
    if not 1 <= made.idle_minutes <= 1440:
        raise ConfigError("[orchestrator] idle_minutes must be from 1 to 1440")
    return made


def _suggestions(raw: Any) -> SuggestionsConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[suggestions] must be a table")
    unknown = set(raw) - set(SuggestionsConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[suggestions] has unknown keys: {', '.join(sorted(unknown))}")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError("[suggestions] enabled must be true or false")
    return SuggestionsConfig(enabled=enabled)


def _appearance(raw: Any) -> AppearanceConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[appearance] must be a table")
    unknown = set(raw) - set(AppearanceConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[appearance] has unknown keys: {', '.join(sorted(unknown))}")
    try:
        return AppearanceConfig(theme=parse_theme_id(raw.get("theme", "gary")).id)
    except ThemeIdError as exc:
        raise ConfigError(
            "[appearance] theme must be gary, file/<name>, owner/repo or owner/repo/folder"
        ) from exc


def _themes(raw: Any) -> ThemesConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[themes] must be a table")
    unknown = set(raw) - set(ThemesConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[themes] has unknown keys: {', '.join(sorted(unknown))}")
    market = raw.get("market", DEFAULT_MARKET)
    if not isinstance(market, str):
        raise ConfigError('[themes] market must be an address like "https://gary-agent.space"')
    market = market.strip().rstrip("/")
    if market:
        parts = urlsplit(market)
        try:
            parts.port  # noqa: B018  (a bad port raises here)
            ok = parts.hostname is not None
        except ValueError:
            ok = False
        ok = ok and re.fullmatch(r"[A-Za-z0-9._-]+|[0-9A-Fa-f:.]+", parts.hostname or "")
        ok = ok and not any(ord(ch) <= 32 or ord(ch) == 127 for ch in market)
        if parts.scheme not in ("http", "https") or not ok or parts.username or parts.password:
            raise ConfigError('[themes] market must be an http(s) address, or "" for none')
        if parts.query or parts.fragment:
            raise ConfigError("[themes] market is an address without ? or #")
    return ThemesConfig(market=market)


def _voice(raw: Any) -> VoiceConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[voice] must be a table")
    unknown = set(raw) - set(VoiceConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[voice] has unknown keys: {', '.join(sorted(unknown))}")
    defaults = VoiceConfig()
    enabled = raw.get("enabled", defaults.enabled)
    if not isinstance(enabled, bool):
        raise ConfigError("[voice] enabled must be true or false")
    provider = raw.get("provider", defaults.provider)
    if provider not in VOICE_PROVIDERS:
        raise ConfigError(f"[voice] provider must be one of {', '.join(VOICE_PROVIDERS)}")
    values: dict[str, str] = {}
    for key, pattern, what in (
        ("voice", VOICE_ID, "a voice id (letters, digits, - and _), or empty"),
        ("tts_model", MODEL_ID, "a model id"),
        ("stt_model", MODEL_ID, "a model id"),
        ("language", VOICE_LANGUAGE, "a short code such as en or no, or empty"),
    ):
        value = raw.get(key, getattr(defaults, key))
        if not isinstance(value, str) or not (
            pattern.fullmatch(value.strip())
            or (value.strip() == "" and key in ("voice", "language"))
        ):
            raise ConfigError(f"[voice] {key} must be {what}")
        values[key] = value.strip().lower() if key == "language" else value.strip()
    model = raw.get("model", defaults.model)
    if not isinstance(model, str) or (
        model.strip() and model.strip() != "chat" and "/" not in model.strip()
    ):
        raise ConfigError('[voice] model must be written provider/model, "chat" or empty')
    effort = raw.get("effort", defaults.effort)
    if not isinstance(effort, str) or (effort.strip() and effort.strip() not in EFFORTS):
        raise ConfigError(f"[voice] effort must be one of {', '.join(EFFORTS)}, or empty")
    read_only = raw.get("read_only", defaults.read_only)
    if not isinstance(read_only, bool):
        raise ConfigError("[voice] read_only must be true or false")
    trace = raw.get("trace", defaults.trace)
    if not isinstance(trace, bool):
        raise ConfigError("[voice] trace must be true or false")
    keep_clips = raw.get("keep_clips", defaults.keep_clips)
    if not isinstance(keep_clips, bool):
        raise ConfigError("[voice] keep_clips must be true or false")
    terms = raw.get("key_terms", list(defaults.key_terms))
    if not isinstance(terms, list):
        raise ConfigError("[voice] key_terms must be a list of words")
    if len(terms) > KEY_TERMS_MOST:
        raise ConfigError(f"[voice] key_terms has at most {KEY_TERMS_MOST} terms")
    for term in terms:
        why = key_term_problem(term)
        if why:
            raise ConfigError(f"[voice] key_terms: {why}")
    return VoiceConfig(
        enabled=enabled,
        provider=provider,
        model=model.strip(),
        effort=effort.strip(),
        read_only=read_only,
        trace=trace,
        keep_clips=keep_clips,
        key_terms=tuple(" ".join(t.split()) for t in terms),
        **values,
    )


def _timezone(value: Any) -> str:
    if not isinstance(value, str):
        raise ConfigError("timezone must be a time zone name, like Europe/Oslo")
    if value:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError(f"unknown time zone '{value}' (write it like Europe/Oslo)") from exc
    return value


def _learning(raw: Any) -> LearningConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[learning] must be a table")
    unknown = set(raw) - set(LearningConfig.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[learning] has unknown keys: {', '.join(sorted(unknown))}")
    values: dict[str, Any] = {}
    for key in ("live", "dream"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise ConfigError(f"[learning] {key} must be true or false")
            values[key] = raw[key]
    if "dream_at" in raw:
        if not isinstance(raw["dream_at"], str) or not DREAM_AT.fullmatch(raw["dream_at"]):
            raise ConfigError("[learning] dream_at must be a time written HH:MM, like 03:30")
        values["dream_at"] = raw["dream_at"]
    if "dream_model" in raw:
        model = raw["dream_model"]
        if model in ("", None):
            values["dream_model"] = None
        elif not isinstance(model, str) or "/" not in model:
            raise ConfigError("[learning] dream_model must be written provider/model")
        else:
            values["dream_model"] = model
    for key, low, high in (
        ("dream_requests", 1, 200),
        ("dream_tokens", 10_000, 5_000_000),
        ("max_rules", 0, 50),
        ("max_chars", 0, 20_000),
    ):
        if key in raw:
            value = raw[key]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ConfigError(f"[learning] {key} must be a whole number from {low} to {high}")
            values[key] = value
    return LearningConfig(**values)


def _serve_web(raw: Any) -> bool:
    if not isinstance(raw, bool):
        raise ConfigError("[serve] web must be true or false")
    return raw


def _mcp_servers(raw: dict[str, Any]) -> dict[str, McpServerConfig]:
    servers: dict[str, McpServerConfig] = {}
    for name, entry in raw.items():
        where = f"[mcp_servers.{name}]"
        if not isinstance(entry, dict):
            raise ConfigError(f"{where} must be a table")
        if not re.fullmatch("[A-Za-z0-9_-]+", name):
            raise ConfigError(f"{where}: use only letters, digits, - and _ in the name")
        enabled = bool(entry.get("enabled", True))
        url, command = entry.get("url"), entry.get("command")
        if bool(url) == bool(command):
            raise ConfigError(f"{where} needs either url or command")
        if not enabled:
            servers[name] = McpServerConfig(name=name, url=url, command=command, enabled=False)
            continue
        servers[name] = McpServerConfig(
            name=name,
            url=expand_env(url, where) if url else None,
            command=command,
            args=tuple(expand_env(str(a), where) for a in entry.get("args", [])),
            env={k: expand_env(str(v), where) for k, v in entry.get("env", {}).items()},
            headers={k: expand_env(str(v), where) for k, v in entry.get("headers", {}).items()},
            enabled=True,
            timeout=float(entry.get("timeout", 120.0)),
        )
    return servers


def _memory(raw: dict[str, Any]) -> MemoryConfig:
    defaults = MemoryConfig()
    unknown = set(raw) - set(defaults.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[memory] has unknown keys: {', '.join(sorted(unknown))}")
    values: dict[str, Any] = dict(raw)
    if "command" in values:
        values["command"] = tuple(str(part) for part in values["command"])
    if "env" in values:
        values["env"] = {k: expand_env(str(v), "[memory.env]") for k, v in values["env"].items()}
    if "gate" in values:
        if not isinstance(values["gate"], dict):
            raise ConfigError("[memory.gate] must be a table")
        values["gate"] = _gate(values["gate"])
    config = MemoryConfig(**values)
    key_env = config.api_key_env
    if key_env is not None and (
        not isinstance(key_env, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key_env)
    ):
        raise ConfigError("memory.api_key_env must be an environment variable name")
    if key_env and key_env.upper() == config.gate.api_key_env.upper():
        raise ConfigError("External memory and the recall gate must use separate credentials.")
    if config.recall_budget not in ("low", "mid", "high"):
        raise ConfigError("memory.recall_budget must be low, mid or high")
    if (
        config.recall_timeout_ms < 0
        or config.idle_timeout < 0
        or config.first_recall_timeout_ms < 0
    ):
        raise ConfigError(
            "memory.recall_timeout_ms, first_recall_timeout_ms and idle_timeout"
            " must not be negative"
        )
    if not re.fullmatch("[A-Za-z0-9_-]+", config.bank):
        raise ConfigError("memory.bank may only hold letters, digits, - and _")
    if config.view_graphics not in ("auto", "sixel", "text"):
        raise ConfigError("memory.view_graphics must be auto, sixel or text")
    return config


def _gate(raw: dict[str, Any]) -> GateConfig:
    defaults = GateConfig()
    unknown = set(raw) - set(defaults.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"[memory.gate] has unknown keys: {', '.join(sorted(unknown))}")
    for key in ("enabled", "first_message"):
        if key in raw and not isinstance(raw[key], bool):
            raise ConfigError(f"memory.gate.{key} must be true or false")
    for key in ("provider", "url", "api_key_env", "model"):
        if key in raw and not isinstance(raw[key], str):
            raise ConfigError(f"memory.gate.{key} must be text")
    threshold = raw.get("threshold", defaults.threshold)
    if isinstance(threshold, bool) or not isinstance(threshold, int | float):
        raise ConfigError("memory.gate.threshold must be a number between 0 and 1")
    timeout = raw.get("timeout_ms", defaults.timeout_ms)
    if isinstance(timeout, bool) or not isinstance(timeout, int):
        raise ConfigError("memory.gate.timeout_ms must be a whole number of milliseconds")
    config = GateConfig(**{**raw, "threshold": float(threshold), "timeout_ms": timeout})
    if config.provider not in GATE_PROVIDERS:
        raise ConfigError(f"memory.gate.provider must be one of {', '.join(GATE_PROVIDERS)}")
    if not 0 <= config.threshold <= 1:
        raise ConfigError("memory.gate.threshold must be a number between 0 and 1")
    if not 50 <= config.timeout_ms <= 10_000:
        raise ConfigError("memory.gate.timeout_ms must be between 50 and 10000")
    if config.url and not re.match(r"https?://", config.url):
        raise ConfigError("memory.gate.url must start with http:// or https://")
    if config.provider == "custom" and config.enabled and not config.url:
        raise ConfigError("memory.gate.url is needed for a custom gate provider")
    if not GATE_KEY_ENV.fullmatch(config.api_key_env):
        raise ConfigError(
            "memory.gate.api_key_env must be an environment variable name ending in _KEY or"
            " _TOKEN, like JEV_API_KEY"
        )
    return config


_COMPRESSION_INTERNAL = {"provider_windows", "openrouter_providers", "grok_providers", "home"}


def _with_windows(
    compression: CompressionConfig, providers: dict[str, ProviderConfig], home: Path
) -> CompressionConfig:
    """Give the compaction settings what the providers know about context windows."""
    from gary.providers.windows import is_openrouter

    windows: dict[str, int] = {}
    for name, entry in providers.items():
        value = entry.options.get("context_window")
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ConfigError(f"[providers.{name}] context_window must be a number of tokens")
        windows[name] = value
    return replace(
        compression,
        provider_windows=windows,
        openrouter_providers=frozenset(
            name for name, entry in providers.items() if is_openrouter(entry.base_url)
        ),
        grok_providers=frozenset(n for n, entry in providers.items() if entry.type == "grok"),
        home=home,
    )


def _compression(raw: dict[str, Any]) -> CompressionConfig:
    defaults = CompressionConfig()
    unknown = set(raw) - (set(defaults.__dataclass_fields__) - _COMPRESSION_INTERNAL)
    if unknown:
        raise ConfigError(f"[compression] has unknown keys: {', '.join(sorted(unknown))}")
    config = CompressionConfig(
        enabled=bool(raw.get("enabled", defaults.enabled)),
        threshold=float(raw.get("threshold", defaults.threshold)),
        protect_first_n=int(raw.get("protect_first_n", defaults.protect_first_n)),
        protect_last_n=int(raw.get("protect_last_n", defaults.protect_last_n)),
        target_ratio=float(raw.get("target_ratio", defaults.target_ratio)),
        max_attempts=int(raw.get("max_attempts", defaults.max_attempts)),
        model=raw.get("model"),
        context_window=int(raw["context_window"]) if raw.get("context_window") else None,
    )
    if not 0 < config.threshold <= 1 or not 0 < config.target_ratio < 1:
        raise ConfigError("compression.threshold and target_ratio must be between 0 and 1")
    if config.protect_first_n < 0 or config.protect_last_n < 1 or config.max_attempts < 1:
        raise ConfigError(
            "compression.protect_first_n must be 0 or more, protect_last_n and max_attempts "
            "1 or more"
        )
    return config


def _agents(raw: Any) -> dict[str, AgentConfig]:
    """``[agents.<id>]`` tables, and Gary, who is always there (and may be given a name,
    colour, prompt or bank of his own under ``[agents.gary]``)."""
    if not isinstance(raw, dict):
        raise ConfigError("[agents] must be a table of agents, like [agents.merlin]")
    allowed = {
        "name",
        "colour",
        "model",
        "effort",
        "prompt",
        "bank",
        "fallback",
        "tools",
        "max_steps",
        "local_tools",
        "auto_memory",
    }
    out: dict[str, AgentConfig] = {}
    for agent_id, entry in raw.items():
        where = f"[agents.{agent_id}]"
        if not AGENT_ID.fullmatch(agent_id):
            raise ConfigError(f"{where}: an agent id is lowercase letters, digits, - and _")
        if not isinstance(entry, dict):
            raise ConfigError(f"{where} must be a table")
        unknown = set(entry) - allowed
        if unknown:
            raise ConfigError(f"{where} has unknown keys: {', '.join(sorted(unknown))}")
        name = str(entry.get("name") or agent_id.capitalize()).strip()
        if not name or len(name) > 40:
            raise ConfigError(f"{where} name must be 1 to 40 characters")
        colour = str(entry.get("colour", GARY_COLOUR))
        if not HEX_COLOUR.fullmatch(colour):
            raise ConfigError(f'{where} colour must be a hex colour like "#8f78f0"')
        model = entry.get("model")
        if model is not None and (not isinstance(model, str) or "/" not in model):
            raise ConfigError(f"{where} model must be written provider/model")
        prompt = entry.get("prompt")
        if prompt is not None:
            inside = isinstance(prompt, str) and not Path(prompt).is_absolute()
            if not inside or ".." in Path(prompt).parts:
                raise ConfigError(f"{where} prompt must be a file inside the Gary home")
        bank = entry.get("bank")
        if bank is not None and not re.fullmatch("[A-Za-z0-9_-]+", str(bank)):
            raise ConfigError(f"{where} bank may only hold letters, digits, - and _")
        out[agent_id] = AgentConfig(
            id=agent_id,
            name=name,
            colour=colour.lower(),
            model=model,
            effort=_effort(entry.get("effort")),
            prompt=prompt,
            bank=str(bank) if bank is not None else None,
            fallback=_fallback(entry["fallback"], where) if "fallback" in entry else None,
            tools=_tool_names(entry["tools"], where) if "tools" in entry else None,
            max_steps=_max_steps(entry.get("max_steps"), where),
            local_tools=_local_tools(entry.get("local_tools", {}), where),
            auto_memory=_flag(entry.get("auto_memory", True), f"{where} auto_memory"),
        )
    gary = out.pop(DEFAULT_AGENT, None) or AgentConfig(DEFAULT_AGENT, "Gary")
    return {DEFAULT_AGENT: gary, **out}


def _flag(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{where} must be true or false")
    return value


def _tool_names(value: Any, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ConfigError(f'{where} tools must be a list of tool names, like ["web_search"]')
    return tuple(dict.fromkeys(v.strip() for v in value))


def _max_steps(value: Any, where: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 500:
        raise ConfigError(f"{where} max_steps must be a whole number from 1 to 500")
    return value


def _local_tools(raw: Any, where: str) -> tuple[LocalTool, ...]:
    """``[agents.<id>.local_tools.<name>]``: an HTTP endpoint on this machine or a script."""
    import json
    from urllib.parse import urlsplit

    if not isinstance(raw, dict):
        raise ConfigError(f"{where} local_tools must be a table of tools")
    keys = {
        "description",
        "parameters",
        "url",
        "method",
        "script",
        "token_file",
        "timeout",
        "read_only",
    }
    out: list[LocalTool] = []
    for name, entry in raw.items():
        at = f"{where} local tool '{name}'"
        if not LOCAL_TOOL_NAME.fullmatch(name):
            raise ConfigError(f"{at}: a name is lowercase letters, digits and _")
        if not isinstance(entry, dict):
            raise ConfigError(f"{at} must be a table")
        unknown = set(entry) - keys
        if unknown:
            raise ConfigError(f"{at} has unknown keys: {', '.join(sorted(unknown))}")
        url, script = str(entry.get("url") or ""), str(entry.get("script") or "")
        if bool(url) == bool(script):
            raise ConfigError(f"{at} needs either url or script")
        if url:
            parts = urlsplit(url)
            if parts.scheme != "http" or (parts.hostname or "") not in LOOPBACK_HOSTS:
                raise ConfigError(f"{at}: url must be http:// on this machine (127.0.0.1)")
            if "{" in parts.netloc:
                raise ConfigError(f"{at}: only the path may hold {{placeholders}}")
        if script and (Path(script).is_absolute() or ".." in Path(script).parts):
            raise ConfigError(f"{at}: script must be a file in the scripts folder")
        method = str(entry.get("method") or ("POST" if url else "")).upper()
        if url and method not in HTTP_METHODS:
            raise ConfigError(f"{at}: method must be one of {', '.join(HTTP_METHODS)}")
        params = entry.get("parameters", {"type": "object", "properties": {}})
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except ValueError as exc:
                raise ConfigError(f"{at}: parameters is not JSON ({exc})") from None
        if not isinstance(params, dict) or params.get("type", "object") != "object":
            raise ConfigError(f'{at}: parameters must be a JSON schema with type "object"')
        description = str(entry.get("description") or "").strip()
        if not description:
            raise ConfigError(f"{at} needs a description")
        timeout = entry.get("timeout", 15)
        if isinstance(timeout, bool) or not isinstance(timeout, int | float) or timeout <= 0:
            raise ConfigError(f"{at}: timeout is seconds, more than 0")
        out.append(
            LocalTool(
                name=name,
                description=description,
                parameters={"type": "object", **_plain(params)},
                url=url,
                method=method if url else "",
                script=script,
                token_file=str(entry.get("token_file") or ""),
                timeout=float(timeout),
                read_only=bool(entry.get("read_only", False)),
            )
        )
    return tuple(out)


def _plain(value: Any) -> Any:
    """tomlkit/tomllib tables as plain dicts and lists (a tool schema goes to the API as JSON)."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _channels(raw: Any, agents: dict[str, AgentConfig]) -> dict[str, ChannelConfig]:
    if not isinstance(raw, dict):
        raise ConfigError("[channels] must be a table, like [channels.telegram]")
    out: dict[str, ChannelConfig] = {}
    for name, entry in raw.items():
        where = f"[channels.{name}]"
        if name not in CHANNELS:
            raise ConfigError(f"{where}: Gary knows {', '.join(CHANNELS)}")
        if not isinstance(entry, dict):
            raise ConfigError(f"{where} must be a table")
        unknown = set(entry) - {"enabled", "allow", "agent", "api_url", "gateway_url"}
        if unknown:
            raise ConfigError(f"{where} has unknown keys: {', '.join(sorted(unknown))}")
        enabled = entry.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ConfigError(f"{where} enabled must be true or false")
        allow = entry.get("allow", [])
        if not isinstance(allow, list) or not all(
            isinstance(u, (int, str)) and str(u).strip().isdigit() for u in allow
        ):
            raise ConfigError(f"{where} allow must be a list of user ids (numbers)")
        agent = str(entry.get("agent") or DEFAULT_AGENT)
        if agent not in agents:
            raise ConfigError(f"{where} agent '{agent}' is not one of the agents")
        out[name] = ChannelConfig(
            name=name,
            enabled=enabled,
            allow=tuple(str(u).strip() for u in allow),
            agent=agent,
            api_url=entry.get("api_url"),
            gateway_url=entry.get("gateway_url"),
        )
    for name in CHANNELS:
        out.setdefault(name, ChannelConfig(name))
    return out


def _fallback(value: object, where: str = "fallback") -> tuple[str, ...]:
    """A list of ``provider/model`` strings, each once."""
    if not isinstance(value, list) or not all(
        isinstance(item, str) and "/" in item and item.partition("/")[2] for item in value
    ):
        raise ConfigError(f'{where} must be a list of models like ["claude/claude-sonnet-5-5"]')
    return tuple(dict.fromkeys(item.strip() for item in value))


def _push(raw: Any) -> PushConfig:
    if not isinstance(raw, dict):
        raise ConfigError("[push] must be a table")
    unknown = set(raw) - {"enabled", "key", "key_id", "team_id", "topic", "url"}
    if unknown:
        raise ConfigError(f"[push] has unknown keys: {', '.join(sorted(unknown))}")
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("[push] enabled must be true or false")
    for name in ("key", "key_id", "team_id", "topic", "url"):
        if name in raw and not isinstance(raw[name], str):
            raise ConfigError(f"[push] {name} must be text")
    return PushConfig(
        enabled=enabled,
        key=raw.get("key", ""),
        key_id=raw.get("key_id", "").strip(),
        team_id=raw.get("team_id", "").strip(),
        topic=raw.get("topic", "com.example.gary").strip(),
        url=raw.get("url") or None,
    )


def _effort(value: object) -> str | None:
    if value is None:
        return None
    if value not in EFFORTS:
        raise ConfigError(f"effort must be one of {', '.join(EFFORTS)}, got {value!r}")
    return str(value)


def load_config(home: Path | None = None) -> Config:
    home = home or gary_home()
    load_env_file(home / ".env")

    path = home / "config.toml"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    return parse_config(home, text, where=str(path))


def parse_config(home: Path, text: str, *, where: str = "config.toml") -> Config:
    """The config from the text of a ``config.toml``. ``load_config`` reads the file with this,
    and the settings API checks a change with it before writing anything."""
    try:
        data: dict[str, Any] = tomllib.loads(text) if text else {}
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{where}: {exc}") from exc

    approval = data.get("approval", {})
    mode = approval.get("mode", "ask")
    if mode not in ("ask", "deny", "allow"):
        raise ConfigError("approval.mode must be 'ask', 'deny' or 'allow'")
    rules = []
    for entry in approval.get("rules", []):
        if "pattern" not in entry:
            raise ConfigError("every [[approval.rules]] entry needs a pattern")
        rules.append(
            RuleConfig(
                pattern=entry["pattern"],
                reason=entry.get("reason", "rule from config"),
                tools=tuple(entry.get("tools", ["terminal"])),
            )
        )

    agents = _agents(data.get("agents", {}))
    providers = _providers(data.get("providers", {}))
    return Config(
        home=home,
        model=data.get("model", DEFAULT_MODEL),
        max_tokens=int(data.get("max_tokens", 64000)),
        effort=_effort(data.get("effort")),
        fallback=_fallback(data.get("fallback", [])),
        max_steps=int(data.get("max_steps", 200)),
        profile=data.get("profile", DEFAULT_PROFILE),
        providers=providers,
        approval_mode=mode,
        approval_defaults=bool(approval.get("defaults", True)),
        approval_rules=tuple(rules),
        web=dict(data.get("web", {})),
        compression=_with_windows(_compression(data.get("compression", {})), providers, home),
        mcp_servers=_mcp_servers(data.get("mcp_servers", {})),
        memory=_memory(data.get("memory", {})),
        serve_host=str(data.get("serve", {}).get("host", "127.0.0.1")),
        serve_port=int(data.get("serve", {}).get("port", DEFAULT_SERVE_PORT)),
        serve_cors_origins=_cors_origins(data.get("serve", {}).get("cors_origins", [])),
        serve_web=_serve_web(data.get("serve", {}).get("web", True)),
        ui=_ui(data.get("ui", {})),
        delegate=_delegate(data.get("delegate", {})),
        learning=_learning(data.get("learning", {})),
        timezone=_timezone(data.get("timezone", "")),
        trust=_trust(data.get("trust", {})),
        security=_security(data.get("security", {})),
        computer=_computer(data.get("computer", {})),
        artifacts=_artifacts(data.get("artifacts", {})),
        review=_review(data.get("review", {})),
        progress=_progress(data.get("progress", {})),
        titles=_titles(data.get("titles", {})),
        suggestions=_suggestions(data.get("suggestions", {})),
        orchestrator=_orchestrator(data.get("orchestrator", {})),
        appearance=_appearance(data.get("appearance", {})),
        themes=_themes(data.get("themes", {})),
        voice=_voice(data.get("voice", {})),
        agents=agents,
        channels=_channels(data.get("channels", {}), agents),
        push=_push(data.get("push", {})),
    )
