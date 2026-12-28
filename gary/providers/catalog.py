"""Which models each provider offers: asked from the provider itself and remembered for a day.

The model picker in the chat, and later the apps, list what a provider says it has. Asking
takes a network call, so the answer is kept in ``~/.gary/models.json`` and only asked for again
when it is a day old. A provider that cannot be asked keeps working: the picker then shows the
models from its ``models`` list in ``config.toml``, the built-in Claude models, and the models
that have been used.

A Grok subscription is asked through xAI's CLI, and ChatGPT through its own catalog.
Providers that run on the Claude subscription are never asked. They get the list of an
Anthropic provider with an API key when there is one, and the built-in list otherwise.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gary.config import Config, ProviderConfig
from gary.net import tls_options

SUBSCRIPTION, KEY, NO_KEY, MISSING = "subscription", "key", "none", "missing"

# Offered for providers of type "anthropic" when nothing better is known.
ANTHROPIC_MODELS = (
    "claude-fable-5-2",
    "claude-opus-5-6",
    "claude-sonnet-5-6",
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "claude-haiku-5-5",
)

CACHE_FILE = "models.json"
FRESH_SECONDS = 6 * 3600  # how long an answer is good for: new models show up the same day
RETRY_SECONDS = 3600  # how long to leave a provider alone after it failed to answer
TIMEOUT_SECONDS = 8.0


class CatalogError(Exception):
    """A provider could not be asked for its models."""


@dataclass(frozen=True)
class ModelGroup:
    provider: str
    access: str  # SUBSCRIPTION, KEY, NO_KEY or MISSING
    models: tuple[str, ...]


def access(config: Config, provider: str) -> str:
    """How a provider is paid for: the subscription, an API key, or nothing at all."""
    entry = config.providers.get(provider)
    if entry is None:
        return MISSING
    if entry.type == "codex":
        from gary.providers import codex_auth

        return SUBSCRIPTION if codex_auth.read() else MISSING
    if entry.type == "grok":
        from gary.providers import grok_cli

        return SUBSCRIPTION if grok_cli.signed_in() else MISSING
    if entry.options.get("subscription"):
        return SUBSCRIPTION
    if entry.resolve_api_key():
        return KEY
    return MISSING if entry.api_key_env else NO_KEY


def fetch_models(provider: ProviderConfig, *, transport: Any = None) -> list[str]:
    """Ask one provider which models it has. Blocks, so call it from a thread."""
    try:
        if provider.type == "anthropic":
            return _anthropic_models(provider, transport)
        if provider.type == "openai":
            return _openai_models(provider, transport)
        if provider.type == "codex":
            from gary.providers import codex_auth

            models = codex_auth.list_models()
            if not models:
                raise CatalogError(f"{provider.name}: the ChatGPT catalog was empty")
            return models
        if provider.type == "grok":
            from gary.providers import grok_cli

            models = grok_cli.list_models(provider)
            if not models:
                raise CatalogError(f"{provider.name}: xAI listed no models")
            return models
    except CatalogError:
        raise
    except Exception as exc:  # the SDK's and the HTTP client's errors, and bad JSON
        raise CatalogError(f"{provider.name}: {type(exc).__name__}: {exc}") from exc
    raise CatalogError(f"{provider.name}: providers of type '{provider.type}' cannot be asked")


def _anthropic_models(provider: ProviderConfig, transport: Any) -> list[str]:
    import anthropic  # heavy, so only when an Anthropic provider is asked

    kwargs: dict[str, Any] = {"timeout": TIMEOUT_SECONDS, "max_retries": 0}
    api_key = provider.resolve_api_key()
    if api_key:
        kwargs["api_key"] = api_key
    if provider.base_url:
        kwargs["base_url"] = provider.base_url
    if transport is not None:
        import httpx2

        kwargs["http_client"] = httpx2.Client(transport=transport)
    with anthropic.Anthropic(**kwargs) as client:
        # Iterating the page fetches the following pages too.
        return [model.id for model in client.models.list(lifecycle=["active"], limit=1000)]


def _openai_models(provider: ProviderConfig, transport: Any) -> list[str]:
    import httpx2

    headers = {}
    api_key = provider.resolve_api_key()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    url = (provider.base_url or "").rstrip("/") + "/models"
    with httpx2.Client(
        headers=headers, timeout=TIMEOUT_SECONDS, transport=transport, **tls_options(url)
    ) as client:
        response = client.get(url)
    if response.status_code >= 400:
        raise CatalogError(f"{provider.name}: HTTP {response.status_code} from {url}")
    entries = response.json().get("data")
    if not isinstance(entries, list):
        raise CatalogError(f"{provider.name}: no list of models in the answer from {url}")
    return [str(entry["id"]) for entry in entries if isinstance(entry, dict) and entry.get("id")]


class Catalog:
    """The models the providers have said they offer, kept on disk between runs."""

    def __init__(
        self,
        config: Config,
        *,
        fetch: Callable[[ProviderConfig], list[str]] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.config = config
        self.path: Path = config.home / CACHE_FILE
        self._fetch = fetch or (lambda provider: fetch_models(provider))
        self._clock = clock

    def _read(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        providers = data.get("providers") if isinstance(data, dict) else None
        return providers if isinstance(providers, dict) else {}

    def _write(self, entries: dict[str, dict[str, Any]]) -> None:
        with contextlib.suppress(OSError):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(f".{os.getpid()}.tmp")
            temporary.write_text(
                json.dumps({"version": 1, "providers": entries}, indent=1), encoding="utf-8"
            )
            os.replace(temporary, self.path)

    def _askable(self) -> list[ProviderConfig]:
        """The providers worth asking: set up, not on the subscription, and without a list of
        their own in config.toml, which would be used instead of the answer anyway."""
        return [
            entry
            for name, entry in self.config.providers.items()
            if not entry.models
            and (
                access(self.config, name) in (KEY, NO_KEY)
                or (entry.type in ("codex", "grok") and access(self.config, name) == SUBSCRIPTION)
            )
        ]

    def _valid(self, provider: ProviderConfig, entry: dict[str, Any] | None) -> bool:
        """An answer counts only for the address it came from."""
        return bool(entry) and entry.get("base_url") == provider.base_url

    def known(self) -> dict[str, list[str]]:
        """What the cache holds, however old. Costs one small file read."""
        entries = self._read()
        return {
            provider.name: list(entries[provider.name]["models"])
            for provider in self._askable()
            if self._valid(provider, entries.get(provider.name))
            and entries[provider.name].get("models")
        }

    def stale(self) -> list[ProviderConfig]:
        """The providers to ask now: never asked, asked long ago, or failed a while back."""
        entries, now = self._read(), self._clock()
        due = []
        for provider in self._askable():
            entry = entries.get(provider.name)
            if not self._valid(provider, entry):
                due.append(provider)
                continue
            asked, wait = entry.get("fetched_at", 0), FRESH_SECONDS
            if entry.get("failed_at", 0) > asked:
                asked, wait = entry["failed_at"], RETRY_SECONDS
            if now - asked >= wait:
                due.append(provider)
        return due

    def refresh(self) -> dict[str, list[str]]:
        """Ask the providers that are due, remember the answers, and return all that is known.

        Blocks while it asks. A provider that does not answer keeps the list it had.
        """
        due = self.stale()
        if not due:
            return self.known()
        answers: dict[str, dict[str, Any]] = {}
        for provider in due:
            try:
                models = self._fetch(provider)
            except CatalogError as exc:
                answers[provider.name] = {"failed_at": self._clock(), "error": str(exc)}
            else:
                answers[provider.name] = {"fetched_at": self._clock(), "models": models}
        entries = self._read()  # read again: another process may have written meanwhile
        for provider in due:
            old = entries.get(provider.name)
            kept = old if self._valid(provider, old) else {}
            kept.pop("error", None)
            entries[provider.name] = {
                **kept,
                **answers[provider.name],
                "base_url": provider.base_url,
            }
        self._write(entries)
        return self.known()


def model_groups(
    config: Config, also: Iterable[str] = (), fetched: dict[str, list[str]] | None = None
) -> list[ModelGroup]:
    """The providers that are set up, each with the models the picker offers for it.

    A provider's models are, in this order: the ``models`` list in its config, what the
    provider itself answered (``fetched``), or the built-in list for Anthropic. A provider on
    the subscription borrows the answer of an Anthropic provider with an API key. Models in
    ``also`` (the default, the one in use, ones used lately) are added to their provider, so
    anything that has worked before can be picked again.
    """
    fetched = fetched or {}
    extra: dict[str, list[str]] = {}
    for spec in also:
        provider, _, model = spec.partition("/")
        if model:
            extra.setdefault(provider, []).append(model)
    claude = next(
        (
            fetched[name]
            for name, entry in config.providers.items()
            if entry.type == "anthropic" and fetched.get(name)
        ),
        None,
    )

    groups = []
    for name, entry in config.providers.items():
        how = access(config, name)
        if how == MISSING and name not in extra:
            continue  # no key for it, and never used: not set up
        models = list(entry.models or fetched.get(name) or ())
        if not models and entry.type == "anthropic":
            # Only Anthropic's own API is known to have these: a subscription borrows the
            # answer, a proxy at another address gets the built-in names.
            borrowed = claude if how == SUBSCRIPTION and not entry.base_url else None
            models = list(borrowed or ANTHROPIC_MODELS)
        # extra_models come first and stay whatever the provider answers: models only this
        # account may use (Claude Mythos with the Cyber Verification Program), which the shared
        # list never names.
        models = list(entry.options.get("extra_models", ())) + models
        models += [model for model in extra.get(name, []) if model not in models]
        if models:
            groups.append(ModelGroup(name, how, tuple(dict.fromkeys(models))))
    return groups


def in_picker_order(groups: Iterable[ModelGroup]) -> list[ModelGroup]:
    """The groups as a picker shows them: subscriptions first, since the same model on an API key
    costs money for each answer; otherwise in the order of the config. Only for showing: what
    chooses a model (Automatic, a model named alone, the fallbacks) goes by ``model_groups``."""
    return sorted(groups, key=lambda group: group.access != SUBSCRIPTION)
