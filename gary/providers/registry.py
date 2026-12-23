"""Resolve ``provider/model`` strings to provider instances.

A model is always written ``<provider>/<model>``, split at the first slash, so
``openrouter/anthropic/claude-opus-5-5`` is the OpenRouter provider with model
``anthropic/claude-opus-5-5``. Instances are created on first use and reused.

Adding a kind of provider
-------------------------
A provider type is a module with a factory that takes a ``ProviderConfig`` and returns something
that satisfies ``gary.providers.base.Provider``. Register it with one line in ``PROVIDER_TYPES``,
written ``"module.path:factory"`` so the module is only imported when the type is used:

    PROVIDER_TYPES["my-type"] = "gary.providers.my_module:create"

``[providers.<name>] type = "my-type"`` in the config then selects it. Everything in that table
besides ``type``, ``base_url``, ``api_key`` and ``api_key_env`` reaches the factory as
``config.options``. A type can also be registered at runtime with ``register_provider_type``.
"""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module

from gary.config import Config, ConfigError, ProviderConfig
from gary.providers.base import Provider

ProviderFactory = Callable[[ProviderConfig], Provider]

PROVIDER_TYPES: dict[str, str | ProviderFactory] = {
    "anthropic": "gary.providers.anthropic:AnthropicProvider",
    "openai": "gary.providers.openai_compat:OpenAICompatProvider",
    "codex": "gary.providers.codex:CodexProvider",
    "grok": "gary.providers.grok:GrokProvider",
}


def register_provider_type(name: str, factory: str | ProviderFactory) -> None:
    """Add a provider type: a factory, or ``"module.path:factory"`` to import it on first use."""
    PROVIDER_TYPES[name] = factory


def _factory(type_name: str, where: str) -> ProviderFactory:
    entry = PROVIDER_TYPES.get(type_name)
    if entry is None:
        known = ", ".join(sorted(PROVIDER_TYPES))
        raise ConfigError(f"{where} has unknown type '{type_name}' (known: {known})")
    if not isinstance(entry, str):
        return entry
    module_name, _, attribute = entry.partition(":")
    try:
        return getattr(import_module(module_name), attribute)
    except (ImportError, AttributeError) as exc:
        raise ConfigError(
            f"{where}: provider type '{type_name}' could not be loaded: {exc}"
        ) from exc


def parse_model(spec: str) -> tuple[str, str]:
    provider, sep, model = spec.partition("/")
    if not sep or not provider or not model:
        raise ConfigError(f"model must be written provider/model, got '{spec}'")
    return provider, model


_FILE_HOSTS = ("api.openai.com", "openrouter.ai")


def media_support(config: ProviderConfig) -> tuple[bool, bool]:
    """Whether a provider takes images and PDFs in a message: (images, pdfs).

    Anthropic takes both, and so do OpenAI and OpenRouter. A local OpenAI-compatible server is
    assumed to take neither, since most local models cannot see; ``vision = true`` and
    ``pdf = true`` under its ``[providers.<name>]`` say otherwise (and false turns them off).
    """
    if config.type in ("anthropic", "codex"):
        images, pdfs = True, True
    elif config.type == "grok":
        images, pdfs = True, False  # the CLI takes pictures, and has no way in for a PDF
    elif config.type == "openai":
        hosted = any(host in (config.base_url or "") for host in _FILE_HOSTS)
        images, pdfs = hosted, hosted
    else:
        images, pdfs = False, False
    options = config.options or {}
    if "vision" in options:
        images = bool(options["vision"])
    if "pdf" in options:
        pdfs = bool(options["pdf"])
    return images, pdfs


class ProviderRegistry:
    def __init__(self, config: Config) -> None:
        self._config = config
        self._instances: dict[str, Provider] = {}

    def resolve(self, spec: str) -> tuple[Provider, str]:
        name, model = parse_model(spec)
        if name not in self._instances:
            provider_config = self._config.provider(name)
            factory = _factory(provider_config.type, f"[providers.{name}]")
            self._instances[name] = factory(provider_config)
        return self._instances[name], model

    def reconfigure(self, config: Config) -> list[Provider]:
        """Take a changed config. Providers whose settings changed are dropped, so the next turn
        builds them anew; the dropped ones are returned for the caller to close."""
        old, self._config = self._config, config
        dropped = []
        for name in list(self._instances):
            if old.providers.get(name) != config.providers.get(name):
                dropped.append(self._instances.pop(name))
        return dropped

    async def retire(self, type_name: str) -> None:
        """Close the providers of one type: their login is gone. The next turn builds anew."""
        for name, provider in list(self._instances.items()):
            entry = self._config.providers.get(name)
            if entry is not None and entry.type == type_name:
                del self._instances[name]
                await provider.aclose()

    def media_support(self, spec: str) -> tuple[bool, bool]:
        """(images, pdfs) for the provider of ``provider/model``."""
        name, _ = parse_model(spec)
        return media_support(self._config.provider(name))

    async def aclose(self) -> None:
        for provider in self._instances.values():
            await provider.aclose()
        self._instances.clear()
