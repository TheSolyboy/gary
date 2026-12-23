"""`gary setup`: the first-run wizard, and `gary login` / `gary logout` for the subscriptions.

The wizard picks how the model is paid for (a subscription, an API key, a coding plan or a local
model), connects it (signs in, or takes a key and checks it), picks the default model, and
offers the memory engine and a background service. It writes ``config.toml`` and ``.env`` in
the Gary home and can be run again at any time to add a provider or change the model.

All questions go through ``Asker``, so the tests drive the whole wizard with scripted answers.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import tomlkit

from gary.config import ConfigError, ProviderConfig, gary_home, load_env_file, parse_config
from gary.configedit import _env_key, _quote, write_atomic
from gary.providers import presets as P
from gary.strings import t

T = TypeVar("T")
BACK = "__back__"
TYPE_IT = "__type__"


class Cancelled(Exception):
    """The person left the wizard (Ctrl+C, Ctrl+D)."""


# asking --------------------------------------------------------------------------------------


class Asker:
    """The wizard's questions, asked in the terminal with prompt_toolkit."""

    def __init__(self) -> None:
        from prompt_toolkit.styles import Style

        self.style = Style.from_dict(
            {
                "selected-option": "#ffb35c bold",
                "number": "#6d655f",
                "frame.border": "#6d655f",
                "": "",
            }
        )

    def say(self, text: str = "") -> None:
        print(text, flush=True)

    def choose(
        self, question: str, options: Sequence[tuple[T, str]], default: T | None = None
    ) -> T:
        from prompt_toolkit.shortcuts import choice

        try:
            return choice(
                message=question, options=list(options), default=default, style=self.style
            )
        except (KeyboardInterrupt, EOFError) as exc:
            raise Cancelled from exc

    def text(self, question: str, default: str = "", secret: bool = False) -> str:
        from prompt_toolkit import prompt

        try:
            return prompt(f"{question} ", default=default, is_password=secret).strip()
        except (KeyboardInterrupt, EOFError) as exc:
            raise Cancelled from exc

    def confirm(self, question: str, default: bool = True) -> bool:
        options = [(True, t("setup.yes")), (False, t("setup.no"))]
        return self.choose(question, options if default else options[::-1], default=default)

    def wait(self, text: str, work: Callable[[], T]) -> T:
        self.say(text)
        return work()


# writing the config --------------------------------------------------------------------------


@dataclass
class Choice:
    """One provider the person connected, and what goes into the config for it."""

    preset: P.Preset
    name: str  # [providers.<name>]
    table: dict[str, Any]
    secret: tuple[str, str] | None = None  # (env name, value) for .env
    models: tuple[str, ...] = ()


class Home:
    """The Gary home the wizard writes: config.toml (comments kept) and .env (mode 600)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.config_path = path / "config.toml"
        self.env_path = path / ".env"

    def exists(self) -> bool:
        return self.config_path.is_file()

    def doc(self) -> Any:
        text = self.config_path.read_text(encoding="utf-8") if self.exists() else ""
        return tomlkit.parse(text)

    def providers(self) -> dict[str, dict[str, Any]]:
        return {k: dict(v) for k, v in self.doc().get("providers", {}).items()}

    def model(self) -> str:
        return str(self.doc().get("model", ""))

    def save(self, doc: Any) -> None:
        text = tomlkit.dumps(doc)
        parse_config(self.path, text, where="the new config")  # never write a broken config
        self.path.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(self.path, 0o700)
        write_atomic(self.config_path, text)

    def set_secret(self, name: str, value: str) -> None:
        lines = (
            self.env_path.read_text(encoding="utf-8").splitlines()
            if self.env_path.is_file()
            else []
        )
        kept = [line for line in lines if _env_key(line) != name]
        kept.append(f"{name}={_quote(value.strip())}")
        self.path.mkdir(parents=True, exist_ok=True)
        write_atomic(self.env_path, "\n".join(kept) + "\n", mode=0o600)
        os.environ[name] = value.strip()


def provider_config(choice: Choice) -> ProviderConfig:
    table = dict(choice.table)
    return ProviderConfig(
        name=choice.name,
        type=table.pop("type"),
        base_url=table.pop("base_url", None),
        api_key_env=table.pop("api_key_env", None),
        options=table,
    )


# the wizard ----------------------------------------------------------------------------------


class Wizard:
    def __init__(
        self,
        ask: Asker,
        home: Home,
        *,
        fetch: Callable[[ProviderConfig], list[str]] | None = None,
        open_url: Callable[[str], Any] | None = None,
        services: Services | None = None,
        memory: MemorySetup | None = None,
        chatgpt_login: Callable[[Callable[[str, str], None]], Any] | None = None,
        grok_login: Callable[[Callable[[str, str], None]], Any] | None = None,
        claude: ClaudeLogin | None = None,
        zones: Zones | None = None,
    ) -> None:
        self.ask = ask
        self.home = home
        self.fetch = fetch or _fetch_models
        self.open_url = open_url or _open_browser
        self.services = services or Services()
        self.memory = memory or MemorySetup()
        self.chatgpt_login = chatgpt_login or _chatgpt_login
        self.grok_login = grok_login or _grok_login
        self.claude = claude or ClaudeLogin()
        self.zones = zones or Zones()

    # the whole thing -------------------------------------------------------------------------

    def run(self) -> int:
        ask = self.ask
        ask.say(banner())
        if self.home.exists() and self.home.providers():
            return self.again()
        ask.say(t("setup.welcome"))
        ask.say()
        chosen = self.connect_loop()
        if not chosen:
            ask.say(t("setup.nothing"))
            return 1
        model = self.pick_model(chosen)
        self.write(chosen, model)
        ask.say(t("setup.saved", path=self.home.config_path))
        self.pick_title_model(chosen, model)
        self.pick_timezone()
        self.offer_memory(chosen, model)
        self.offer_service()
        ask.say()
        ask.say(t("setup.done", model=model))
        return 0

    def again(self) -> int:
        ask = self.ask
        ask.say(t("setup.already", model=self.home.model() or "-"))
        while True:
            what = ask.choose(
                t("setup.again_question"),
                [
                    ("add", t("setup.again_add")),
                    ("model", t("setup.again_model")),
                    ("memory", t("setup.again_memory")),
                    ("service", t("setup.again_service")),
                    ("timezone", t("setup.again_timezone")),
                    ("titles", t("setup.again_titles")),
                    ("done", t("setup.again_done")),
                ],
            )
            if what == "done":
                return 0
            if what == "add":
                chosen = self.connect_loop(more=False)
                if chosen:
                    model = self.pick_model(chosen)
                    self.write(chosen, model)
                    ask.say(t("setup.saved", path=self.home.config_path))
            elif what == "model":
                chosen = self.known_choices()
                if chosen:
                    model = self.pick_model(chosen)
                    self.write([], model)
                    ask.say(t("setup.saved", path=self.home.config_path))
            elif what == "memory":
                chosen = self.known_choices()
                self.offer_memory(chosen, self.home.model())
            elif what == "service":
                self.offer_service()
            elif what == "timezone":
                self.pick_timezone()
            elif what == "titles":
                chosen = self.known_choices()
                if chosen:
                    self.pick_title_model(chosen, self.home.model())

    def known_choices(self) -> list[Choice]:
        """The providers already in the config, as choices (for picking a model again)."""
        load_env_file(self.home.env_path)
        out = []
        for name, table in self.home.providers().items():
            preset = P.BY_ID.get(name) or P.Preset(
                name, name, "", P.KEY, str(table.get("type", "openai"))
            )
            out.append(Choice(preset, name, table))
        return out

    # providers -------------------------------------------------------------------------------

    def connect_loop(self, more: bool = True) -> list[Choice]:
        chosen: list[Choice] = []
        while True:
            choice = self.connect_one()
            if choice is not None:
                chosen = [c for c in chosen if c.name != choice.name] + [choice]
            if not chosen:
                if not self.ask.confirm(t("setup.try_again"), default=True):
                    return []
                continue
            if not more or not self.ask.confirm(t("setup.add_another"), default=False):
                return chosen

    def connect_one(self) -> Choice | None:
        ask = self.ask
        kind = ask.choose(
            t("setup.pay_question"),
            [
                (P.SUBSCRIPTION, t("setup.pay_subscription")),
                (P.KEY, t("setup.pay_key", count=len(P.by_kind(P.KEY)))),
                (P.PLAN, t("setup.pay_plan")),
                (P.LOCAL, t("setup.pay_local")),
            ],
        )
        options: list[tuple[str, str]] = [
            (preset.id, f"{preset.label}  ·  {preset.blurb}") for preset in P.by_kind(kind)
        ]
        options.append((BACK, t("setup.back")))
        picked = ask.choose(t("setup.provider_question"), options)
        if picked == BACK:
            return None
        preset = P.BY_ID[picked]
        if preset.id == "chatgpt":
            return self.connect_chatgpt(preset)
        if preset.id == "claude":
            return self.connect_claude(preset)
        if preset.id == "grok":
            return self.connect_grok(preset)
        if preset.kind == P.LOCAL:
            return self.connect_local(preset)
        return self.connect_key(preset)

    def _table(self, preset: P.Preset, **more: Any) -> dict[str, Any]:
        table: dict[str, Any] = {"type": preset.type}
        if preset.base_url:
            table["base_url"] = preset.base_url
        if preset.api_key_env:
            table["api_key_env"] = preset.api_key_env
        table.update(preset.options)
        table.update(more)
        return table

    def connect_key(self, preset: P.Preset) -> Choice | None:
        ask = self.ask
        if preset.signup:
            ask.say(t("setup.key_where", provider=preset.label, url=preset.signup))
        existing = os.environ.get(preset.api_key_env, "")
        while True:
            if existing:
                ask.say(t("setup.key_found", name=preset.api_key_env))
                key = existing
                existing = ""
            else:
                key = ask.text(t("setup.key_prompt", provider=preset.label), secret=True)
            if not key:
                return None
            choice = Choice(
                preset, preset.id, self._table(preset), secret=(preset.api_key_env, key)
            )
            models = self.check(choice, env={preset.api_key_env: key})
            if models is not None:
                choice.models = tuple(models)
                return choice
            what = ask.choose(
                t("setup.key_failed_question"),
                [
                    ("again", t("setup.key_again")),
                    ("keep", t("setup.key_keep")),
                    (BACK, t("setup.back")),
                ],
            )
            if what == "keep":
                return choice
            if what == BACK:
                return None

    def connect_local(self, preset: P.Preset) -> Choice | None:
        ask = self.ask
        url = ask.text(t("setup.local_url"), default=preset.base_url or "http://localhost:8000/v1")
        if not url:
            return None
        name = preset.id
        choice = Choice(preset, name, self._table(preset, base_url=url.rstrip("/")))
        models = self.check(choice, env={})
        if models is None:
            ask.say(t("setup.local_failed", url=url))
            if not ask.confirm(t("setup.local_keep"), default=False):
                return None
            models = []
        choice.models = tuple(models)
        return choice

    def connect_chatgpt(self, preset: P.Preset) -> Choice | None:
        ask = self.ask
        from gary.providers import codex_auth

        if codex_auth.read() and ask.confirm(t("setup.chatgpt_reuse"), default=True):
            pass
        else:
            ask.say(t("setup.chatgpt_intro"))

            def show(url: str, code: str) -> None:
                ask.say(t("setup.chatgpt_code", url=url, code=code))
                self.open_url(url)

            try:
                self.chatgpt_login(show)
            except codex_auth.CodexAuthError as exc:
                ask.say(t("setup.login_failed", error=exc))
                return None
            token = codex_auth.access_token()
            ask.say(t("setup.chatgpt_ok", plan=codex_auth.plan(token) or "ChatGPT"))
        choice = Choice(preset, preset.id, self._table(preset))
        choice.models = tuple(self.check(choice, env={}) or ())
        return choice

    def connect_claude(self, preset: P.Preset) -> Choice | None:
        ask = self.ask
        ask.say(t("setup.claude_warning"))
        if not ask.confirm(t("setup.claude_go_on"), default=False):
            return None
        options = []
        if self.claude.has_claude_code():
            options.append(("claude-code", t("setup.claude_use_code")))
        options += [
            ("browser", t("setup.claude_browser")),
            ("token", t("setup.claude_token")),
            (BACK, t("setup.back")),
        ]
        how = ask.choose(t("setup.claude_how"), options)
        if how == BACK:
            return None
        if how == "browser":
            if not self.claude.browser(ask, self.open_url):
                return None
        elif how == "token":
            token = ask.text(t("setup.claude_token_prompt"), secret=True)
            if not token:
                return None
            self.home.set_secret("CLAUDE_CODE_OAUTH_TOKEN", token)
        choice = Choice(preset, preset.id, self._table(preset))
        choice.models = tuple(_anthropic_names())
        return choice

    def connect_grok(self, preset: P.Preset) -> Choice | None:
        ask = self.ask
        from gary.providers import grok_cli

        if grok_cli.find() is None:
            ask.say(t("grok.not_installed", command=grok_cli.INSTALL))
            return None
        if not (grok_cli.signed_in() and ask.confirm(t("setup.grok_reuse"), default=True)):
            ask.say(t("setup.grok_intro"))

            def show(url: str, code: str) -> None:
                ask.say(t("setup.grok_code", url=url, code=code))
                self.open_url(url)

            try:
                self.grok_login(show)
            except grok_cli.GrokError as exc:
                ask.say(t("setup.login_failed", error=exc))
                return None
            ask.say(t("setup.grok_ok"))
        choice = Choice(preset, preset.id, self._table(preset))
        choice.models = tuple(self.check(choice, env={}) or ())
        return choice

    def check(self, choice: Choice, env: dict[str, str]) -> list[str] | None:
        """Ask the provider for its models: a list when it answered, None when it didn't."""
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            models = self.ask.wait(
                t("setup.checking", provider=choice.preset.label),
                lambda: self.fetch(provider_config(choice)),
            )
        except Exception as exc:
            if any(f"HTTP {code}" in str(exc) for code in (401, 403)):
                self.ask.say(t("setup.key_rejected", provider=choice.preset.label))
            else:
                self.ask.say(
                    t("setup.check_failed", provider=choice.preset.label, error=_short(exc))
                )
            return None
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        usable = P.chat_models(choice.preset, models)
        self.ask.say(t("setup.check_ok", provider=choice.preset.label, count=len(usable)))
        return usable

    # the model -------------------------------------------------------------------------------

    def pick_model(self, chosen: list[Choice]) -> str:
        ask = self.ask
        choice = chosen[0]
        if len(chosen) > 1:
            name = ask.choose(
                t("setup.default_provider"), [(c.name, c.preset.label) for c in chosen]
            )
            choice = next(c for c in chosen if c.name == name)
        models = list(choice.models) or list(choice.preset.models)
        if choice.preset.type == "anthropic" and not models:
            models = _anthropic_names()
        if models:
            shown = models[:12]
            options = [(m, m) for m in shown] + [(TYPE_IT, t("setup.model_type"))]
            picked = ask.choose(t("setup.model_question", provider=choice.preset.label), options)
            if picked != TYPE_IT:
                return f"{choice.name}/{picked}"
        while True:
            typed = ask.text(t("setup.model_prompt"))
            if typed:
                return f"{choice.name}/{typed}"

    def write(self, chosen: list[Choice], model: str) -> None:
        doc = self.home.doc()
        if not self.home.exists():
            doc.add(tomlkit.comment(t("setup.config_comment")))
        if chosen:
            providers = doc.get("providers")
            if providers is None:
                providers = tomlkit.table(is_super_table=True)
                doc["providers"] = providers
            for choice in chosen:
                table = tomlkit.table()
                for key, value in choice.table.items():
                    table[key] = value
                providers[choice.name] = table
                if choice.secret:
                    self.home.set_secret(*choice.secret)
        doc["model"] = model
        self.home.save(doc)

    # session titles ---------------------------------------------------------------------------

    def pick_title_model(self, chosen: list[Choice], model: str) -> None:
        """Which model names new chats ([titles] model): a cheap one of the connected
        providers first, or off (the first line of the message stays the title)."""
        ask = self.ask
        ask.say()
        ask.say(t("setup.titles_intro"))
        options: list[tuple[str, str]] = [(m, m) for m in title_models(chosen, model)]
        options.append(("", t("setup.titles_off")))
        picked = ask.choose(t("setup.titles_question"), options, default=options[0][0])
        doc = self.home.doc()
        if picked:
            titles = doc.get("titles")
            if titles is None:
                titles = tomlkit.table()
                doc["titles"] = titles
            titles["model"] = picked
        elif "titles" in doc:
            doc["titles"].pop("model", None)
            if not doc["titles"]:
                doc.pop("titles")
        self.home.save(doc)
        ask.say(t("setup.titles_saved", model=picked) if picked else t("setup.titles_saved_off"))

    # the owner's time zone ----------------------------------------------------------------

    def pick_timezone(self) -> None:
        """Ask once which wall clock Gary keeps: the nightly dream and jobs follow it. The
        machine's own zone is the default, but a cloud server is usually on UTC."""
        ask = self.ask
        here = self.zones.machine()
        guess = self.zones.guess()
        ask.say()
        ask.say(t("setup.tz_intro", zone=here or "UTC"))
        options = []
        if guess and guess != here:
            options.append((guess, t("setup.tz_guess", zone=guess)))
        options.append((here or "", t("setup.tz_machine", zone=here or "UTC")))
        options.append((TYPE_IT, t("setup.tz_other")))
        picked = ask.choose(t("setup.tz_question"), options)
        while picked == TYPE_IT:
            typed = ask.text(t("setup.tz_prompt"))
            if not typed:
                picked = here or ""
            elif self.zones.valid(typed):
                picked = typed
            else:
                ask.say(t("setup.tz_unknown", zone=typed))
        doc = self.home.doc()
        if picked and picked != here:
            doc["timezone"] = picked
        else:
            doc.pop("timezone", None)
        self.home.save(doc)
        ask.say(t("setup.tz_saved", zone=picked or here or "UTC"))

    # memory and the service ------------------------------------------------------------------

    def offer_memory(self, chosen: list[Choice], model: str) -> None:
        ask = self.ask
        ask.say()
        ask.say(t("setup.memory_intro"))
        if not ask.confirm(t("setup.memory_question"), default=True):
            ask.say(t("setup.memory_later"))
            self._memory_table(enabled=False)
            return
        name, _, model_id = model.partition("/")
        choice = next((c for c in chosen if c.name == name), None)
        preset = choice.preset if choice else P.BY_ID.get(name)
        settings = memory_llm(preset, name, model_id, self.home)
        if settings is None:
            ask.say(t("setup.memory_no_llm"))
        self._memory_table(enabled=True, llm=settings)
        try:
            self.memory.install(self.home.path, ask.say)
        except Exception as exc:
            ask.say(t("setup.memory_failed", error=_short(exc)))
            return
        ask.say(t("setup.memory_ok"))

    def _memory_table(self, *, enabled: bool, llm: dict[str, Any] | None = None) -> None:
        doc = self.home.doc()
        memory = doc.get("memory")
        if memory is None:
            memory = tomlkit.table()
            doc["memory"] = memory
        memory["enabled"] = enabled
        if llm:
            memory["llm_provider"] = llm["provider"]
            memory["llm_model"] = llm["model"]
            env = llm.get("env") or {}
            if env:
                table = tomlkit.table()
                for key, value in env.items():
                    table[key] = value
                memory["env"] = table
            if llm.get("api_key"):
                self.home.set_secret("GARY_MEMORY_LLM_API_KEY", llm["api_key"])
        self.home.save(doc)

    def offer_service(self) -> None:
        ask = self.ask
        ask.say()
        ask.say(t("setup.service_intro"))
        how = self.services.kind()
        if how is None:
            ask.say(t("setup.service_manual"))
            return
        if not ask.confirm(t("setup.service_question"), default=True):
            ask.say(t("setup.service_later"))
            return
        try:
            where = self.services.install(self.home.path)
        except Exception as exc:
            ask.say(t("setup.service_failed", error=_short(exc)))
            ask.say(t("setup.service_manual"))
            return
        ask.say(t("setup.service_ok", where=where))
        ask.say(t("setup.web", url="http://127.0.0.1:7317/", token=self.home.path / "serve.token"))


# the parts that touch the outside world -------------------------------------------------------


def memory_llm(preset: P.Preset | None, name: str, model: str, home: Home) -> dict[str, Any] | None:
    """What the memory engine should use to read and write memories: the chosen provider."""
    if preset is None:
        return None
    if preset.id == "chatgpt":
        return {
            "provider": "openai-codex",
            "model": model,
            "env": {"CODEX_HOME": str(home.path / "codex")},
        }
    if preset.id == "claude":
        if shutil.which("claude"):
            return {"provider": "claude-code", "model": "claude-haiku-5-5"}
        return None
    if preset.id == "grok":
        return None  # the engine has no way in that is Grok's own CLI
    key = os.environ.get(preset.api_key_env, "") if preset.api_key_env else ""
    if preset.type == "anthropic":
        return {"provider": "anthropic", "model": "claude-haiku-5-5", "api_key": key}
    table = home.providers().get(name, {})
    url = str(table.get("base_url") or preset.base_url)
    return {
        "provider": "openai" if preset.memory in ("", "openai") else preset.memory,
        "model": model,
        "env": {"GARY_MEMORY_LLM_BASE_URL": url},
        "api_key": key or "none",
    }


class Zones:
    """Time zones: the machine's, a guess at the owner's from the shell, and checking a name."""

    def machine(self) -> str:
        """The machine's IANA zone name, or "" when it can't be told (then it is UTC)."""
        name = os.environ.get("TZ", "").lstrip(":")
        if name and self.valid(name):
            return name
        try:
            target = os.path.realpath("/etc/localtime")
        except OSError:
            target = ""
        if "zoneinfo/" in target:
            name = target.split("zoneinfo/", 1)[1]
            if self.valid(name):
                return "" if name in ("UTC", "Etc/UTC", "Universal", "Zulu") else name
        timezone_file = Path("/etc/timezone")
        if timezone_file.is_file():
            name = timezone_file.read_text(encoding="utf-8").strip()
            if self.valid(name) and name not in ("UTC", "Etc/UTC"):
                return name
        return ""

    def guess(self) -> str:
        """Where the owner probably is when they are on a server over SSH: the zone their own
        terminal passed along, if any (some SSH setups forward TZ). "" when unknown."""
        name = os.environ.get("GARY_TZ", "").strip()
        return name if name and self.valid(name) else ""

    def valid(self, name: str) -> bool:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(name)
            return "/" in name or name == "UTC"
        except (ZoneInfoNotFoundError, ValueError):
            return False


class MemorySetup:
    def install(self, home: Path, say: Callable[[str], None]) -> None:
        from gary.config import load_config
        from gary.memory.service import MemoryService

        config = load_config(home)
        say(t("setup.memory_installing"))
        MemoryService(config).install(echo=say)


class ClaudeLogin:
    def has_claude_code(self) -> bool:
        from gary import subscription

        path = Path.home() / ".claude" / ".credentials.json"
        return path.is_file() and not subscription.gary_login_path().is_file()

    def browser(self, ask: Asker, open_url: Callable[[str], Any]) -> bool:
        from gary import subscription

        url, verifier, state = subscription.login_start()
        ask.say(t("setup.claude_open", url=url))
        open_url(url)
        pasted = ask.text(t("setup.claude_paste"))
        if not pasted:
            return False
        try:
            subscription.login_finish(pasted, verifier, state)
        except subscription.SubscriptionError as exc:
            ask.say(t("setup.login_failed", error=exc))
            return False
        ask.say(t("setup.claude_ok"))
        return True


class Services:
    """Running ``gary serve`` in the background: a systemd user service on Linux, a launchd
    agent on macOS."""

    def kind(self) -> str | None:
        if sys.platform.startswith("linux") and shutil.which("systemctl"):
            probe = subprocess.run(
                ["systemctl", "--user", "show-environment"], capture_output=True, check=False
            )
            return "systemd" if probe.returncode == 0 else None
        if sys.platform == "darwin":
            return "launchd"
        return None

    def gary(self) -> str:
        return shutil.which("gary") or f"{sys.executable} -m gary"

    def install(self, home: Path) -> str:
        if self.kind() == "systemd":
            return self._systemd(home)
        return self._launchd(home)

    def _systemd(self, home: Path) -> str:
        unit = Path.home() / ".config/systemd/user/gary.service"
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text(
            "[Unit]\n"
            "Description=Gary, a personal AI agent\n"
            "After=network-online.target\n\n"
            "[Service]\n"
            f"Environment=GARY_HOME={home}\n"
            f"Environment=PATH={os.environ.get('PATH', '/usr/bin:/bin')}\n"
            f"ExecStart={self.gary()} serve\n"
            "Restart=on-failure\n"
            "RestartSec=5\n\n"
            "[Install]\n"
            "WantedBy=default.target\n",
            encoding="utf-8",
        )
        for step in (["daemon-reload"], ["enable", "--now", "gary.service"]):
            subprocess.run(["systemctl", "--user", *step], check=True, capture_output=True)
        if shutil.which("loginctl"):  # keep it running after logging out (servers)
            subprocess.run(
                ["loginctl", "enable-linger", os.environ.get("USER", "")],
                check=False,
                capture_output=True,
            )
        return str(unit)

    def _launchd(self, home: Path) -> str:
        plist = Path.home() / "Library/LaunchAgents/agent.gary.serve.plist"
        plist.parent.mkdir(parents=True, exist_ok=True)
        args = "".join(f"<string>{part}</string>" for part in [*self.gary().split(), "serve"])
        log = home / "serve.log"
        plist.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0"><dict>\n'
            "<key>Label</key><string>agent.gary.serve</string>\n"
            f"<key>ProgramArguments</key><array>{args}</array>\n"
            "<key>EnvironmentVariables</key><dict>"
            f"<key>GARY_HOME</key><string>{home}</string>"
            f"<key>PATH</key><string>{os.environ.get('PATH', '/usr/bin:/bin')}</string></dict>\n"
            "<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>\n"
            f"<key>StandardOutPath</key><string>{log}</string>"
            f"<key>StandardErrorPath</key><string>{log}</string>\n"
            "</dict></plist>\n",
            encoding="utf-8",
        )
        subprocess.run(["launchctl", "unload", str(plist)], check=False, capture_output=True)
        subprocess.run(["launchctl", "load", "-w", str(plist)], check=True, capture_output=True)
        return str(plist)


def _fetch_models(provider: ProviderConfig) -> list[str]:
    from gary.providers.catalog import fetch_models

    return fetch_models(provider)


# words in a model's name that mark a small, cheap one: good enough to name a chat
CHEAP = ("haiku", "mini", "flash", "nano", "lite", "small")
TITLE_CHOICES = 12


def title_models(chosen: list[Choice], model: str) -> list[str]:
    """The models offered for session titles, as provider/model: the cheap ones first, then
    the default model, then the rest of the connected providers' models."""
    every: list[str] = []
    for choice in chosen:
        models = list(choice.models) or list(choice.preset.models)
        if choice.preset.type == "anthropic" and not models:
            models = _anthropic_names()
        every += [f"{choice.name}/{m}" for m in models]
    cheap = [m for m in every if any(word in m.rpartition("/")[2].lower() for word in CHEAP)]
    first = [*cheap, *([model] if model else []), *every]
    return list(dict.fromkeys(first))[:TITLE_CHOICES]


def _anthropic_names() -> list[str]:
    from gary.providers.catalog import ANTHROPIC_MODELS

    return list(ANTHROPIC_MODELS)


def _chatgpt_login(show: Callable[[str, str], None]) -> Any:
    from gary.providers import codex_auth

    return codex_auth.device_login(show)


def _grok_login(show: Callable[[str, str], None]) -> None:
    from gary.providers import grok_cli

    grok_cli.device_login(show)


def _open_browser(url: str) -> None:
    """Open the link when there is a screen to open it on; on a server the link is printed."""
    if sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        return
    with contextlib.suppress(Exception):
        webbrowser.open(url)


def _short(exc: BaseException) -> str:
    text = str(exc).strip() or type(exc).__name__
    return text.splitlines()[0][:300]


def banner() -> str:
    """Quiff and a hello, in colour when the terminal has it."""
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return t("setup.title")
    from gary.cli import quiff
    from gary.cli.theme import Row, color_depth

    depth = color_depth(os.environ)
    rows = [Row(60) for _ in range(quiff.lines(quiff.FULL, ("idle",)))]
    quiff.put(rows, 2, quiff.FULL, "idle", 0, ("idle",))
    width = quiff.columns(quiff.FULL, ("idle",)) + 5
    middle = len(rows) // 2
    rows[middle - 1].put(width, "Gary", "o2 b")
    rows[middle].put(width, t("setup.tagline"), "m")
    return "\n" + "\n".join(row.ansi(depth).rstrip() for row in rows) + "\n"


# commands ------------------------------------------------------------------------------------


def setup_command(argv: list[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        print(t("setup.help"))
        return 0
    if not sys.stdin.isatty():
        print(t("setup.need_terminal"), file=sys.stderr)
        return 2
    home = Home(gary_home())
    load_env_file(home.env_path)
    try:
        return Wizard(Asker(), home).run()
    except (Cancelled, KeyboardInterrupt):
        print("\n" + t("setup.cancelled"))
        return 130
    except ConfigError as exc:
        print(t("error.config", error=exc), file=sys.stderr)
        return 2


def login_command(argv: list[str]) -> int:
    which = argv[0] if argv else ""
    if which not in ("chatgpt", "claude", "grok"):
        print(t("setup.login_usage"), file=sys.stderr)
        return 2
    ask = Asker()
    try:
        if which == "chatgpt":
            from gary.providers import codex_auth

            def show(url: str, code: str) -> None:
                ask.say(t("setup.chatgpt_code", url=url, code=code))
                _open_browser(url)

            try:
                codex_auth.device_login(show)
            except codex_auth.CodexAuthError as exc:
                ask.say(t("setup.login_failed", error=exc))
                return 1
            ask.say(
                t("setup.chatgpt_ok", plan=codex_auth.plan(codex_auth.access_token()) or "ChatGPT")
            )
            return 0
        if which == "grok":
            return _login_grok(ask)
        return 0 if ClaudeLogin().browser(ask, _open_browser) else 1
    except (Cancelled, KeyboardInterrupt):
        print("\n" + t("setup.cancelled_login"))
        return 130


def _login_grok(ask: Asker) -> int:
    """Sign in, and put the provider in the config so that its models can be picked."""
    from gary.configedit import ChangeError, ConfigEditor
    from gary.providers import grok_cli

    def show(url: str, code: str) -> None:
        ask.say(t("setup.grok_code", url=url, code=code))
        _open_browser(url)

    try:
        _grok_login(show)
        ConfigEditor(gary_home()).change({"grok_subscription": True})
    except (grok_cli.GrokError, ChangeError) as exc:
        ask.say(t("setup.login_failed", error=exc))
        return 1
    ask.say(t("setup.grok_ok"))
    return 0


def logout_command(argv: list[str]) -> int:
    which = argv[0] if argv else ""
    if which == "grok":
        from gary.providers import grok_cli

        print(t("setup.logged_out" if grok_cli.forget() else "setup.not_logged_in", what="Grok"))
        return 0
    if which == "chatgpt":
        from gary.providers import codex_auth

        print(
            t("setup.logged_out" if codex_auth.forget() else "setup.not_logged_in", what="ChatGPT")
        )
        return 0
    if which == "claude":
        from gary import subscription

        path = subscription.gary_login_path()
        existed = path.is_file()
        path.unlink(missing_ok=True)
        print(t("setup.logged_out" if existed else "setup.not_logged_in", what="Claude"))
        return 0
    print(t("setup.logout_usage"), file=sys.stderr)
    return 2


def needs_setup(home: Path) -> bool:
    """True when nothing is set up yet: no config file and no key for the default provider."""
    if (home / "config.toml").is_file():
        return False
    load_env_file(home / ".env")
    keys = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY")
    return not any(os.environ.get(key) for key in keys)
