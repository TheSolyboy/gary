"""Changing the config from the apps: the parts of ``config.toml`` the Settings page edits, and
secrets in ``.env``.

``config.toml`` is edited with tomlkit, which keeps comments, order and formatting, so a file
written by hand stays the file it was. Every change is checked by the same code that loads the
config (``gary.config.parse_config``) before anything is written, and written atomically (a
temporary file in the same folder, then a rename), keeping the file's mode.

Secrets (API keys, bot tokens) go to ``.env`` with mode 600. They can be set and removed through
the API but never read back: the apps only learn whether one is set.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.items import Table

from gary.config import (
    AGENT_ID,
    CHANNELS,
    DEFAULT_AGENT,
    EFFORTS,
    THRESHOLD_MAX,
    THRESHOLD_MIN,
    Config,
    ConfigError,
    parse_config,
)
from gary.providers.presets import PRESETS
from gary.themes.ids import ThemeIdError
from gary.themes.ids import parse_id as parse_theme_id
from gary.voice.terms import MOST as KEY_TERMS_MOST
from gary.voice.terms import problem as key_term_problem

# Secrets the apps may set. Others stay a matter for the file itself.
SECRET_NAMES = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "GARY_TELEGRAM_TOKEN",
    "GARY_DISCORD_TOKEN",
    "JEV_API_KEY",  # the recall gate's default provider ([memory.gate] api_key_env)
    *dict.fromkeys(p.api_key_env for p in PRESETS if p.api_key_env),  # gary setup's providers
    "GARY_MEMORY_LLM_API_KEY",
    "ELEVENLABS_API_KEY",  # voice (gary/voice)
)

# What a change needs before it takes effect. Anything not listed applies at once.
RESTART_KEYS = ("memory", "mcp_servers", "serve")


class ChangeError(ValueError):
    """A change the API cannot make. The message is for the person."""


def write_atomic(path: Path, text: str, *, mode: int | None = None) -> None:
    """Replace ``path`` with ``text`` in one step, keeping its mode (or setting ``mode``)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    keep = mode
    if keep is None and path.exists():
        keep = path.stat().st_mode & 0o777
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if keep is not None:
            os.chmod(tmp, keep)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _table(doc: Any, name: str) -> Table:
    """The table ``name`` in ``doc``, made when it is missing."""
    if name not in doc:
        doc[name] = tomlkit.table()
    table = doc[name]
    if not isinstance(table, dict):
        raise ChangeError(f"[{name}] in config.toml is not a table")
    return table  # type: ignore[return-value]


def _bool(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise ChangeError(f"{what} must be true or false")
    return value


# The provider Settings adds for the Claude subscription (what `gary init` and the docs call it).
SUBSCRIPTION_PROVIDER = "claude"
GROK_PROVIDER = "grok"  # and the one for the Grok subscription


class ConfigEditor:
    def __init__(self, home: Path, *, memory_key_env: str | None = None) -> None:
        self.home = Path(home)
        self.path = self.home / "config.toml"
        self.env_path = self.home / ".env"
        # Sections whose editing other modules add (agents, channels): name -> function that
        # applies that part of a change to the document.
        self.sections: dict[str, Callable[[Any, Any], None]] = {}
        self._pending_files: dict[Path, str] = {}
        # more secret names the apps may set, from the config itself (the recall gate's key)
        self.extra_secrets: Callable[[], tuple[str, ...]] = lambda: ()
        # Memory clients can keep their startup settings across app edits.
        self._memory_keys = {memory_key_env.upper()} if memory_key_env else set()

    # config.toml ------------------------------------------------------------------------------

    def text(self) -> str:
        return self.path.read_text(encoding="utf-8") if self.path.is_file() else ""

    def change(self, changes: dict[str, Any]) -> tuple[Config, list[str]]:
        """Apply ``changes`` to config.toml: check, then write. Returns the new config and the
        top-level keys whose change needs a restart of gary serve."""
        if not isinstance(changes, dict) or not changes:
            raise ChangeError("send at least one setting to change")
        doc = tomlkit.parse(self.text())
        self._pending_files: dict[Path, str] = {}
        restart: list[str] = []
        for key, value in changes.items():
            if key == "model":
                if not isinstance(value, str) or "/" not in value:
                    raise ChangeError("model must be written provider/model")
                doc["model"] = value
            elif key == "effort":
                if value is None:
                    doc.pop("effort", None)
                elif value in EFFORTS:
                    doc["effort"] = value
                else:
                    raise ChangeError(f"effort must be one of {', '.join(EFFORTS)}, or null")
            elif key == "timezone":
                if value in (None, ""):
                    doc.pop("timezone", None)
                elif isinstance(value, str):
                    doc["timezone"] = value  # checked when the whole config is parsed below
                else:
                    raise ChangeError("timezone must be a time zone name, like Europe/Oslo")
            elif key == "fallback":
                if not isinstance(value, list) or not all(
                    isinstance(m, str) and "/" in m and m.partition("/")[2] for m in value
                ):
                    raise ChangeError("fallback must be a list of models written provider/model")
                if value:
                    doc["fallback"] = list(dict.fromkeys(m.strip() for m in value))
                else:
                    doc.pop("fallback", None)
            elif key == "approval":
                self._approval(doc, value)
            elif key == "memory":
                self._memory(doc, value)
            elif key == "learning":
                self._learning(doc, value)
            elif key == "mcp_servers":
                self._mcp(doc, value)
            elif key == "agents":
                self._agents(doc, value)
            elif key == "channels":
                self._channels(doc, value)
            elif key == "claude_subscription":
                self._subscription(doc, value)
            elif key == "grok_subscription":
                self._grok(doc, value)
            elif key == "serve":
                self._switches(doc, "serve", value, ("web",))
            elif key == "ui":
                self._switches(doc, "ui", value, ("mascot",))
            elif key == "trust":
                self._trust(doc, value)
            elif key == "security":
                self._switches(doc, "security", value, ("sandbox", "vault"))
            elif key == "computer":
                self._computer(doc, value)
            elif key == "artifacts":
                self._switches(doc, "artifacts", value, ("enabled",))
            elif key == "review":
                self._review(doc, value)
            elif key == "titles":
                self._titles(doc, value)
            elif key == "suggestions":
                self._switches(doc, "suggestions", value, ("enabled",))
            elif key == "orchestrator":
                self._orchestrator(doc, value)
            elif key == "compression":
                self._compression(doc, value)
            elif key == "appearance":
                self._appearance(doc, value)
            elif key == "themes":
                self._themes(doc, value)
            elif key == "voice":
                self._voice(doc, value)
            elif key in self.sections:
                self.sections[key](doc, value)
            else:
                raise ChangeError(f"'{key}' cannot be changed here")
            if key in RESTART_KEYS and not (key == "memory" and set(value) <= {"gate"}):
                restart.append(key)  # the recall gate applies at once
        text = tomlkit.dumps(doc)
        try:
            config = parse_config(self.home, text, where="the changed config")
            if config.memory.gate.api_key_env.upper() in self._memory_keys:
                raise ConfigError(
                    "External memory and the recall gate must use separate credentials."
                )
        except ConfigError as exc:
            self._pending_files.clear()
            raise ChangeError(str(exc)) from exc
        # prompt files first, so the config never names a file that is not there
        for path, content in self._pending_files.items():
            write_atomic(path, content)
        self._pending_files.clear()
        write_atomic(self.path, text)
        if config.memory.api_key_env:
            self._memory_keys.add(config.memory.api_key_env.upper())
        return config, restart

    @staticmethod
    def _approval(doc: Any, value: Any) -> None:
        if not isinstance(value, dict) or set(value) - {"mode"}:
            raise ChangeError("approval takes {mode}")
        if "mode" in value:
            if value["mode"] not in ("ask", "deny", "allow"):
                raise ChangeError("approval mode must be ask, deny or allow")
            _table(doc, "approval")["mode"] = value["mode"]

    @staticmethod
    def _switches(doc: Any, name: str, value: Any, keys: tuple[str, ...]) -> None:
        """On/off keys of one table, like ``[serve] web`` or ``[ui] mascot``. Other keys of
        the table (the port, the host) are a matter for the file itself."""
        if not isinstance(value, dict) or not value:
            raise ChangeError(f"{name} takes any of {', '.join(keys)}")
        other = sorted(set(value) - set(keys))
        if other:
            raise ChangeError(f"'{name} {other[0]}' cannot be changed here, only {', '.join(keys)}")
        table = _table(doc, name)
        for key in keys:
            if key in value:
                table[key] = _bool(value[key], f"{name} {key}")

    @staticmethod
    def _computer(doc: Any, value: Any) -> None:
        allowed = {"enabled", "idle_minutes", "width", "height"}
        if not isinstance(value, dict) or not value or set(value) - allowed:
            raise ChangeError(f"computer takes any of {', '.join(sorted(allowed))}")
        table = _table(doc, "computer")
        if "enabled" in value:
            table["enabled"] = _bool(value["enabled"], "computer enabled")
        for key in ("idle_minutes", "width", "height"):
            if key in value:
                if isinstance(value[key], bool) or not isinstance(value[key], int):
                    raise ChangeError(f"computer {key} is a whole number")
                table[key] = value[key]

    @staticmethod
    def _review(doc: Any, value: Any) -> None:
        """Review after build: on or off, the most reviews per turn, the reviewer's model."""
        allowed = {"enabled", "max_rounds", "model"}
        if not isinstance(value, dict) or not value or set(value) - allowed:
            raise ChangeError(f"review takes any of {', '.join(sorted(allowed))}")
        table = _table(doc, "review")
        if "enabled" in value:
            table["enabled"] = _bool(value["enabled"], "review enabled")
        if "max_rounds" in value:
            rounds = value["max_rounds"]
            if isinstance(rounds, bool) or not isinstance(rounds, int) or not 1 <= rounds <= 5:
                raise ChangeError("review max_rounds must be a whole number from 1 to 5")
            table["max_rounds"] = rounds
        if "model" in value:
            model = value["model"]
            if model in (None, ""):
                table.pop("model", None)
            elif not isinstance(model, str) or "/" not in model:
                raise ChangeError("the review model must be written provider/model")
            else:
                table["model"] = model

    @staticmethod
    def _orchestrator(doc: Any, value: Any) -> None:
        """Shown or hidden, and when it is compacted while idle; the config loader checks the
        numbers."""
        allowed = {"enabled", "compact_at", "idle_minutes"}
        if not isinstance(value, dict) or not value or set(value) - allowed:
            raise ChangeError(f"orchestrator takes any of {', '.join(sorted(allowed))}")
        table = _table(doc, "orchestrator")
        if "enabled" in value:
            table["enabled"] = _bool(value["enabled"], "orchestrator enabled")
        for key in ("compact_at", "idle_minutes"):
            if key in value:
                if isinstance(value[key], bool) or not isinstance(value[key], int):
                    raise ChangeError(f"orchestrator {key} is a whole number")
                table[key] = value[key]

    @staticmethod
    def _compression(doc: Any, value: Any) -> None:
        """Where compaction starts, as a share of the model's window. The apps set it by
        pressing on the context meter; the rest of ``[compression]`` is for the file."""
        if not isinstance(value, dict) or set(value) != {"threshold"}:
            raise ChangeError("compression takes {threshold}")
        share = value["threshold"]
        if (
            isinstance(share, bool)
            or not isinstance(share, (int, float))
            or not THRESHOLD_MIN <= share <= THRESHOLD_MAX
        ):
            raise ChangeError(
                f"compression threshold must be a number from {THRESHOLD_MIN} to {THRESHOLD_MAX}"
            )
        _table(doc, "compression")["threshold"] = round(float(share), 4)

    @staticmethod
    def _titles(doc: Any, value: Any) -> None:
        """Session titles: the small model that names a new chat; empty turns it off."""
        if not isinstance(value, dict) or set(value) != {"model"}:
            raise ChangeError("titles takes {model}")
        model = value["model"]
        if model in (None, ""):
            if "titles" in doc:
                doc["titles"].pop("model", None)
                if not doc["titles"]:
                    doc.pop("titles")
        elif not isinstance(model, str) or "/" not in model:
            raise ChangeError("the titles model must be written provider/model")
        else:
            _table(doc, "titles")["model"] = model.strip()

    @staticmethod
    def _appearance(doc: Any, value: Any) -> None:
        """The active theme's id. Whether such a theme is installed is for PUT
        /v1/themes/active to say; the config only has to hold an id."""
        if not isinstance(value, dict) or set(value) != {"theme"}:
            raise ChangeError("appearance takes {theme}")
        try:
            _table(doc, "appearance")["theme"] = parse_theme_id(value["theme"]).id
        except ThemeIdError as exc:
            raise ChangeError(
                "theme must be gary, file/<name>, owner/repo or owner/repo/folder"
            ) from exc

    @staticmethod
    def _voice(doc: Any, value: Any) -> None:
        """Voice: on or off, the voice and the two models, the language ("" = detect), the
        spoken turn's own model ("" or null = a fast model by itself, "chat" = the chat's own)
        and effort ("" or null = automatic), whether it may only read, whether voice mode
        sends its trace, his key terms, and whether his clips are kept. The config loader
        checks every value before anything is written; the key is a secret."""
        allowed = {
            "enabled",
            "voice",
            "tts_model",
            "stt_model",
            "language",
            "model",
            "effort",
            "read_only",
            "trace",
            "keep_clips",
            "key_terms",
        }
        if not isinstance(value, dict) or not value or set(value) - allowed:
            raise ChangeError(f"voice takes any of {', '.join(sorted(allowed))}")
        table = _table(doc, "voice")
        if "enabled" in value:
            table["enabled"] = _bool(value["enabled"], "voice enabled")
        if "read_only" in value:
            table["read_only"] = _bool(value["read_only"], "voice read_only")
        if "trace" in value:
            table["trace"] = _bool(value["trace"], "voice trace")
        if "keep_clips" in value:
            table["keep_clips"] = _bool(value["keep_clips"], "voice keep_clips")
        if "key_terms" in value:
            terms = value["key_terms"]
            if not isinstance(terms, list):
                raise ChangeError("voice key_terms is a list of words")
            if len(terms) > KEY_TERMS_MOST:
                raise ChangeError(f"voice key_terms has at most {KEY_TERMS_MOST} terms")
            for term in terms:
                why = key_term_problem(term)
                if why:
                    raise ChangeError(f"{why}: {str(term)[:60]!r}")
            table["key_terms"] = [" ".join(term.split()) for term in terms]
        for key in ("model", "effort"):
            if key not in value:
                continue
            given = value[key]
            if given is None or (isinstance(given, str) and not given.strip()):
                table.pop(key, None)  # automatic
            elif not isinstance(given, str):
                raise ChangeError(f"voice {key} must be text, or null for automatic")
            elif key == "model" and given.strip() != "chat" and "/" not in given:
                raise ChangeError('the voice model must be written provider/model, or "chat"')
            elif key == "effort" and given.strip() not in EFFORTS:
                raise ChangeError(f"voice effort must be one of {', '.join(EFFORTS)}, or null")
            else:
                table[key] = given.strip()
        for key in ("voice", "tts_model", "stt_model", "language"):
            if key in value:
                if not isinstance(value[key], str):
                    raise ChangeError(f"voice {key} must be text")
                table[key] = value[key].strip()

    @staticmethod
    def _themes(doc: Any, value: Any) -> None:
        """The marketplace's address; empty turns the marketplace off. The config loader checks
        the address before anything is written."""
        if not isinstance(value, dict) or set(value) != {"market"}:
            raise ChangeError("themes takes {market}")
        market = value["market"]
        if not isinstance(market, str):
            raise ChangeError("market must be an address, or empty for none")
        _table(doc, "themes")["market"] = market.strip()

    @staticmethod
    def _trust(doc: Any, value: Any) -> None:
        allowed = {"enabled", "model", "timeout"}
        if not isinstance(value, dict) or not value or set(value) - allowed:
            raise ChangeError(f"trust takes any of {', '.join(sorted(allowed))}")
        table = _table(doc, "trust")
        if "enabled" in value:
            table["enabled"] = _bool(value["enabled"], "trust enabled")
        if "model" in value:
            model = value["model"]
            if model in (None, ""):
                table.pop("model", None)
            elif not isinstance(model, str) or "/" not in model:
                raise ChangeError("the trust check model must be written provider/model")
            else:
                table["model"] = model
        if "timeout" in value:
            timeout = value["timeout"]
            if isinstance(timeout, bool) or not isinstance(timeout, int | float):
                raise ChangeError("the trust check timeout is a number of seconds")
            table["timeout"] = timeout

    @staticmethod
    def _memory(doc: Any, value: Any) -> None:
        allowed = {"enabled", "auto_retain", "bank", "gate"}
        if not isinstance(value, dict) or set(value) - allowed:
            raise ChangeError(f"memory takes any of {', '.join(sorted(allowed))}")
        table = _table(doc, "memory")
        if "gate" in value:
            ConfigEditor._gate(table, value["gate"])
        for key in ("enabled", "auto_retain"):
            if key in value:
                table[key] = _bool(value[key], f"memory {key}")
        if "bank" in value:
            bank = value["bank"]
            if not isinstance(bank, str) or not re.fullmatch("[A-Za-z0-9_-]+", bank):
                raise ChangeError("the memory bank may only hold letters, digits, - and _")
            table["bank"] = bank

    @staticmethod
    def _gate(memory: Any, value: Any) -> None:
        """``{enabled, provider, url, model, threshold, first_message, timeout_ms,
        api_key_env}``. An empty url or model (or null) goes back to the provider's own. The
        values are checked by the config loader before anything is written."""
        allowed = {
            "enabled",
            "provider",
            "url",
            "model",
            "threshold",
            "first_message",
            "timeout_ms",
            "api_key_env",
        }
        if not isinstance(value, dict) or not value or set(value) - allowed:
            raise ChangeError(f"memory gate takes any of {', '.join(sorted(allowed))}")
        if "gate" not in memory:
            memory["gate"] = tomlkit.table()
        table = memory["gate"]
        if not isinstance(table, dict):
            raise ChangeError("[memory.gate] in config.toml is not a table")
        for key in ("enabled", "first_message"):
            if key in value:
                table[key] = _bool(value[key], f"memory gate {key}")
        for key in ("provider", "url", "model", "api_key_env"):
            if key not in value:
                continue
            if value[key] in (None, "") and key in ("url", "model"):
                table.pop(key, None)
            elif not isinstance(value[key], str):
                raise ChangeError(f"memory gate {key} must be text")
            else:
                table[key] = value[key].strip()
        if "threshold" in value:
            threshold = value["threshold"]
            if isinstance(threshold, bool) or not isinstance(threshold, int | float):
                raise ChangeError("the gate threshold is a number between 0 and 1")
            table["threshold"] = round(float(threshold), 3)
        if "timeout_ms" in value:
            timeout = value["timeout_ms"]
            if isinstance(timeout, bool) or not isinstance(timeout, int):
                raise ChangeError("the gate timeout is a whole number of milliseconds")
            table["timeout_ms"] = timeout

    @staticmethod
    def _learning(doc: Any, value: Any) -> None:
        allowed = {"live", "dream", "dream_at", "dream_model"}
        if not isinstance(value, dict) or set(value) - allowed:
            raise ChangeError(f"learning takes any of {', '.join(sorted(allowed))}")
        table = _table(doc, "learning")
        for key in ("live", "dream"):
            if key in value:
                table[key] = _bool(value[key], f"learning {key}")
        if "dream_at" in value:
            at = value["dream_at"]
            if not isinstance(at, str) or not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", at):
                raise ChangeError("the dream time is written HH:MM, like 03:30")
            table["dream_at"] = at
        if "dream_model" in value:
            model = value["dream_model"]
            if model in (None, ""):
                table.pop("dream_model", None)
            elif not isinstance(model, str) or "/" not in model:
                raise ChangeError("the dream model must be written provider/model")
            else:
                table["dream_model"] = model

    @staticmethod
    def _mcp(doc: Any, value: Any) -> None:
        if not isinstance(value, dict):
            raise ChangeError("mcp_servers takes {name: {enabled}}")
        servers = doc.get("mcp_servers")
        for name, change in value.items():
            if servers is None or name not in servers:
                raise ChangeError(f"there is no MCP server named '{name}' in config.toml")
            if not isinstance(change, dict) or set(change) != {"enabled"}:
                raise ChangeError("an MCP server takes {enabled}")
            servers[name]["enabled"] = _bool(change["enabled"], f"{name} enabled")

    def _agents(self, doc: Any, value: Any) -> None:
        """``{id: {name, colour, model, effort, bank, prompt_text} | null}``: add or change an
        agent, or remove it with null (its sessions stay, and so does its prompt file). The
        prompt is kept as a file, ``agents/<id>.md`` in the Gary home. Gary is always there:
        only his prompt and bank can be set here (his model and effort are the defaults)."""
        if not isinstance(value, dict) or not value:
            raise ChangeError("agents takes {id: {settings} or null}")
        table = _table(doc, "agents")
        allowed = {"name", "colour", "model", "effort", "bank", "prompt_text"}
        for agent_id, change in value.items():
            if not isinstance(agent_id, str) or not AGENT_ID.fullmatch(agent_id):
                raise ChangeError("an agent id is lowercase letters, digits, - and _ (up to 32)")
            if change is None:
                if agent_id == DEFAULT_AGENT:
                    raise ChangeError("Gary cannot be removed")
                table.pop(agent_id, None)
                continue
            if not isinstance(change, dict) or set(change) - allowed:
                raise ChangeError(f"an agent takes any of {', '.join(sorted(allowed))}")
            if agent_id == DEFAULT_AGENT and set(change) - {"bank", "prompt_text"}:
                raise ChangeError("Gary's model and effort are the defaults under General")
            if agent_id not in table:
                table[agent_id] = tomlkit.table()
            entry = table[agent_id]
            for key in ("name", "colour", "model", "effort", "bank"):
                if key not in change:
                    continue
                if change[key] in (None, ""):
                    entry.pop(key, None)
                elif not isinstance(change[key], str):
                    raise ChangeError(f"{key} must be text")
                else:
                    entry[key] = change[key].strip()
            if "prompt_text" in change:
                text = change["prompt_text"]
                if text is not None and not isinstance(text, str):
                    raise ChangeError("the prompt must be text")
                relative = f"agents/{agent_id}.md"
                if text and text.strip():
                    if len(text) > 50_000:
                        raise ChangeError("the prompt can be at most 50 000 characters")
                    self._pending_files[self.home / relative] = text.strip() + "\n"
                    entry["prompt"] = relative
                else:
                    entry.pop("prompt", None)
            if agent_id == DEFAULT_AGENT and not entry:
                table.pop(agent_id, None)
        if not table:
            doc.pop("agents", None)

    @staticmethod
    def _subscription(doc: Any, value: Any) -> None:
        """``true`` adds the provider ``claude`` that runs on the Claude subscription through
        Claude Code's login; ``false`` takes it away again, unless something still uses it."""
        on = _bool(value, "claude_subscription")
        providers = _table(doc, "providers")
        entry = providers.get(SUBSCRIPTION_PROVIDER)
        if on:
            if entry is None:
                entry = tomlkit.table()
                entry["type"] = "anthropic"
                providers[SUBSCRIPTION_PROVIDER] = entry
            elif entry.get("type", "anthropic") != "anthropic":
                raise ChangeError(
                    f"[providers.{SUBSCRIPTION_PROVIDER}] is already another kind of provider"
                )
            entry["subscription"] = True
            return
        if entry is None:
            return
        prefix = f"{SUBSCRIPTION_PROVIDER}/"
        users = [str(doc.get("model", ""))] + [
            str(agent.get("model", "")) for agent in doc.get("agents", {}).values()
        ]
        if any(model.startswith(prefix) for model in users):
            raise ChangeError(
                "The default model or an agent still uses the Claude subscription. "
                "Pick another model for them first."
            )
        entry.pop("subscription", None)
        if set(entry) <= {"type"}:
            providers.pop(SUBSCRIPTION_PROVIDER, None)
        if not providers:
            doc.pop("providers", None)

    @staticmethod
    def _grok(doc: Any, value: Any) -> None:
        """``true`` adds the provider ``grok``, which runs on the Grok subscription through
        xAI's CLI; ``false`` takes it away again, unless something still uses it."""
        on = _bool(value, "grok_subscription")
        providers = _table(doc, "providers")
        entry = providers.get(GROK_PROVIDER)
        if entry is not None and entry.get("type") != "grok":
            raise ChangeError(f"[providers.{GROK_PROVIDER}] is already another kind of provider")
        if on:
            if entry is None:
                entry = tomlkit.table()
                entry["type"] = "grok"
                providers[GROK_PROVIDER] = entry
            return
        users = [str(doc.get("model", ""))] + [
            str(agent.get("model", "")) for agent in doc.get("agents", {}).values()
        ]
        if entry is not None and any(m.startswith(f"{GROK_PROVIDER}/") for m in users):
            raise ChangeError(
                "The default model or an agent still uses Grok. Pick another model for them first."
            )
        providers.pop(GROK_PROVIDER, None)
        if not providers:
            doc.pop("providers", None)

    @staticmethod
    def _channels(doc: Any, value: Any) -> None:
        """``{telegram|discord: {enabled, allow, agent}}``. Tokens are secrets (see below)."""
        if not isinstance(value, dict) or not value:
            raise ChangeError("channels takes {name: {enabled, allow, agent}}")
        table = _table(doc, "channels")
        for name, change in value.items():
            if name not in CHANNELS:
                raise ChangeError(f"Gary knows the channels {', '.join(CHANNELS)}")
            if not isinstance(change, dict) or set(change) - {"enabled", "allow", "agent"}:
                raise ChangeError("a channel takes any of enabled, allow, agent")
            if name not in table:
                table[name] = tomlkit.table()
            entry = table[name]
            if "enabled" in change:
                entry["enabled"] = _bool(change["enabled"], f"{name} enabled")
            if "allow" in change:
                allow = change["allow"]
                if not isinstance(allow, list):
                    raise ChangeError("allow must be a list of user ids")
                ids = [str(u).strip() for u in allow if str(u).strip()]
                if not all(u.isdigit() for u in ids):
                    raise ChangeError("a user id is a number; Settings explains where to find it")
                entry["allow"] = [int(u) for u in ids]
            if "agent" in change:
                entry["agent"] = str(change["agent"])

    def prompt_text(self, relative: str | None) -> str:
        """An agent's prompt file, for the Settings page."""
        if not relative:
            return ""
        path = (self.home / relative).resolve()
        if not path.is_relative_to(self.home.resolve()):
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    # .env -------------------------------------------------------------------------------------

    def secrets(self) -> dict[str, bool]:
        """Which of the secrets the apps may set are set (in .env or the environment)."""
        present = self._env_names()
        return {name: name in present or bool(os.environ.get(name)) for name in self._settable()}

    def _settable(self) -> tuple[str, ...]:
        return tuple(
            name
            for name in dict.fromkeys([*SECRET_NAMES, *self.extra_secrets()])
            if name.upper() not in self._memory_keys
        )

    def set_secret(self, name: str, value: str | None) -> None:
        """Set (or with None, remove) one secret in .env, mode 600. The value is never logged
        or returned."""
        if name not in self._settable():
            raise ChangeError(f"'{name}' is not a secret the apps can set")
        if value is not None:
            value = value.strip()
            if not value or "\n" in value or "\r" in value:
                raise ChangeError("the value must be one line and not empty")
        lines: list[str] = []
        if self.env_path.exists():
            lines = self.env_path.read_text(encoding="utf-8").splitlines()
        kept = [line for line in lines if _env_key(line) != name]
        if value is not None:
            kept.append(f"{name}={_quote(value)}")
        write_atomic(self.env_path, "\n".join(kept) + ("\n" if kept else ""), mode=0o600)
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value

    def _env_names(self) -> set[str]:
        if not self.env_path.is_file():
            return set()
        names = set()
        for line in self.env_path.read_text(encoding="utf-8").splitlines():
            key = _env_key(line)
            if key:
                names.add(key)
        return names


def _env_key(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        return None
    return stripped.partition("=")[0].removeprefix("export ").strip() or None


def _quote(value: str) -> str:
    """A value as ``load_env_file`` reads it back: quoted when it has spaces or quotes."""
    if re.fullmatch(r"[A-Za-z0-9_./:@+=-]+", value):
        return value
    if '"' in value and "'" in value:
        raise ChangeError("the value cannot hold both kinds of quote")
    return f"'{value}'" if '"' in value else f'"{value}"'
