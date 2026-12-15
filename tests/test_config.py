from __future__ import annotations

import os

import pytest

from gary.agent.approval import ApprovalPolicy
from gary.config import DEFAULT_MODEL, ConfigError, gary_home, load_config
from gary.providers.registry import ProviderRegistry, parse_model


def write(home, text: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(text, encoding="utf-8")


def test_defaults_without_a_config_file(home):
    config = load_config()
    assert gary_home() == home
    assert config.model == DEFAULT_MODEL
    assert config.db_path == home / "gary.db"
    assert set(config.providers) == {"anthropic", "openai", "openrouter"}
    assert config.providers["openrouter"].base_url == "https://openrouter.ai/api/v1"
    assert config.approval_mode == "ask" and config.approval_defaults


def test_config_file_overrides_and_adds_providers(home, monkeypatch):
    write(
        home,
        """
model = "lokal/qwen3"
effort = "medium"

[providers.lokal]
type = "openai"
base_url = "http://localhost:11434/v1"
max_tokens_field = "max_tokens"

[providers.anthropic]
api_key_env = "MIN_NOKKEL"
fallbacks = false

[approval]
mode = "ask"
[[approval.rules]]
pattern = 'systemctl\\s+restart'
reason = "restarter en tjeneste"

[web]
search = "searxng"
searxng_url = "http://localhost:8888"
""",
    )
    monkeypatch.setenv("MIN_NOKKEL", "sk-test")
    config = load_config()

    assert config.model == "lokal/qwen3" and config.effort == "medium"
    lokal = config.provider("lokal")
    assert lokal.type == "openai" and lokal.options == {"max_tokens_field": "max_tokens"}
    assert lokal.resolve_api_key() is None
    anthropic = config.provider("anthropic")
    assert anthropic.resolve_api_key() == "sk-test" and anthropic.options == {"fallbacks": False}
    assert config.web["search"] == "searxng"

    policy = ApprovalPolicy.from_config(config)
    assert policy.check("terminal", "sudo systemctl restart nginx") == "restarter en tjeneste"
    assert policy.check("terminal", "rm -rf x") is not None  # defaults still apply


def test_env_file_is_loaded_but_never_overrides(home, monkeypatch):
    home.mkdir(parents=True)
    (home / ".env").write_text(
        '# keys\nexport OPENAI_API_KEY="fra-fil"\nOPENROUTER_API_KEY=fra-fil\nugyldig linje\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", "fra-miljo")
    config = load_config()
    try:
        assert config.provider("openai").resolve_api_key() == "fra-fil"
        assert config.provider("openrouter").resolve_api_key() == "fra-miljo"
    finally:
        os.environ.pop("OPENAI_API_KEY", None)


@pytest.mark.parametrize(
    "text",
    [
        "model = [",
        '[providers.x]\nbase_url = "http://x"',
        '[providers.x]\ntype = "openai"',
        '[approval]\nmode = "kanskje"',
        "[[approval.rules]]\nreason = 'mangler pattern'",
        'effort = "huge"',
        '[memory]\nview_graphics = "kitty"',
    ],
)
def test_bad_config_is_rejected_with_a_clear_error(home, text):
    write(home, text)
    with pytest.raises(ConfigError):
        load_config()


def test_the_memory_view_draws_a_picture_when_it_can_unless_told_otherwise(home):
    assert load_config().memory.view_graphics == "auto"
    write(home, '[memory]\nview_graphics = "text"')
    assert load_config().memory.view_graphics == "text"


def test_bad_approval_pattern_is_rejected(home):
    write(home, "[[approval.rules]]\npattern = '('")
    with pytest.raises(ConfigError):
        ApprovalPolicy.from_config(load_config())


def test_model_spec_splits_at_the_first_slash(home):
    assert parse_model("anthropic/claude-opus-5-5") == ("anthropic", "claude-opus-5-5")
    assert parse_model("openrouter/anthropic/claude-opus-5-5") == (
        "openrouter",
        "anthropic/claude-opus-5-5",
    )
    for bad in ("claude", "/x", "x/"):
        with pytest.raises(ConfigError):
            parse_model(bad)


def test_registry_reuses_instances_and_rejects_unknown_providers(home):
    registry = ProviderRegistry(load_config())
    first, model = registry.resolve("openrouter/meta/llama")
    second, _ = registry.resolve("openrouter/other")
    assert first is second and model == "meta/llama" and first.name == "openrouter"
    with pytest.raises(ConfigError):
        registry.resolve("ukjent/modell")


def test_a_changed_provider_is_built_anew_and_the_rest_kept(home):
    registry = ProviderRegistry(load_config())
    openrouter, _ = registry.resolve("openrouter/meta/llama")
    anthropic, _ = registry.resolve("anthropic/claude-haiku-5-5")
    write(home, '[providers.anthropic]\ntype = "anthropic"\nsubscription = true\n')
    dropped = registry.reconfigure(load_config())
    assert dropped == [anthropic]
    assert registry.resolve("openrouter/x")[0] is openrouter
    rebuilt, _ = registry.resolve("anthropic/claude-haiku-5-5")
    assert rebuilt is not anthropic and rebuilt._subscription is True


def test_compression_settings_have_the_defaults_from_the_plan(home):
    settings = load_config().compression
    assert settings.enabled and settings.threshold == 0.5 and settings.target_ratio == 0.2
    assert (settings.protect_first_n, settings.protect_last_n, settings.max_attempts) == (3, 20, 3)
    assert settings.model is None and settings.context_window is None


def test_compression_settings_from_config(home):
    write(
        home,
        """
[compression]
threshold = 0.4
protect_last_n = 10
model = "anthropic/claude-haiku-5-5"
context_window = 200000
""",
    )
    settings = load_config().compression
    assert settings.threshold == 0.4 and settings.protect_last_n == 10
    assert settings.model == "anthropic/claude-haiku-5-5" and settings.context_window == 200000
    assert settings.protect_first_n == 3  # untouched values keep their defaults


@pytest.mark.parametrize(
    "text",
    [
        "[compression]\nthreshold = 1.5",
        "[compression]\ntarget_ratio = 0",
        "[compression]\nprotect_last_n = 0",
        "[compression]\nmax_attempts = 0",
        "[compression]\ntreshold = 0.5",
    ],
)
def test_bad_compression_settings_are_rejected(home, text):
    write(home, text)
    with pytest.raises(ConfigError):
        load_config()


def test_a_new_provider_type_is_one_registry_line(home, monkeypatch, tmp_path):
    """What a provider written outside this repo's two built-in ones has to do to be usable."""
    from gary.providers import registry

    module = tmp_path / "extra_provider.py"
    module.write_text(
        "class Extra:\n"
        "    def __init__(self, config):\n"
        "        self.name = config.name\n"
        "        self.options = config.options\n"
        "    async def aclose(self):\n"
        "        pass\n"
        "def create(config):\n"
        "    return Extra(config)\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setitem(registry.PROVIDER_TYPES, "extra", "extra_provider:create")
    write(home, '[providers.min]\ntype = "extra"\nsetting = "on"\n')

    provider, model = ProviderRegistry(load_config()).resolve("min/modell-1")
    assert (provider.name, provider.options, model) == ("min", {"setting": "on"}, "modell-1")

    monkeypatch.setitem(registry.PROVIDER_TYPES, "broken", "finnes_ikke_modul:create")
    write(home, '[providers.x]\ntype = "broken"\n[providers.y]\ntype = "ukjent"\n')
    reg = ProviderRegistry(load_config())
    with pytest.raises(ConfigError, match="could not be loaded"):
        reg.resolve("x/m")
    with pytest.raises(ConfigError, match="unknown type 'ukjent'"):
        reg.resolve("y/m")


def test_tls_setup_is_skipped_only_for_plain_http():
    from gary.net import tls_options

    assert tls_options("http://127.0.0.1:7317") == {"verify": False}
    assert tls_options("HTTP://localhost/mcp") == {"verify": False}
    assert tls_options("https://api.example.com/v1") == {}
    assert tls_options(None) == {} and tls_options("") == {}


def test_the_reasoning_switches_of_a_provider_must_be_true_or_false(home):
    write(
        home,
        '[providers.lokal]\ntype = "openai"\nbase_url = "http://localhost:8080/v1"\n'
        "reasoning_effort = true\nreasoning_content = false\n",
    )
    assert load_config().provider("lokal").options == {
        "reasoning_effort": True,
        "reasoning_content": False,
    }
    write(
        home,
        '[providers.lokal]\ntype = "openai"\nbase_url = "http://localhost:8080/v1"\n'
        'reasoning_effort = "high"\n',
    )
    with pytest.raises(ConfigError, match="reasoning_effort must be true or false"):
        load_config()
