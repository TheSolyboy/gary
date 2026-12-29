"""Subscriptions stand first in the model pickers, and nothing but the pickers changes."""

from __future__ import annotations

from types import SimpleNamespace

import httpx2
import pytest

from gary import orchestration
from gary.agent.voice import model_and_effort
from gary.config import load_config
from gary.providers.catalog import in_picker_order, model_groups
from tests import test_serve as serve

daemon = serve.daemon
provider = serve.provider
api = serve.api

HOME = """
model = "anthropic/claude-opus-5-5"
fallback = ["lokal/llama3.3", "claude/claude-sonnet-5-5"]
[providers.anthropic]
api_key_env = "PICKER_KEY"
[providers.lokal]
type = "openai"
base_url = "http://127.0.0.1:9/v1"
models = ["llama3.3"]
[providers.claude]
type = "anthropic"
subscription = true
extra_models = ["claude-mythos-5-2"]
[providers.other]
type = "openai"
base_url = "http://127.0.0.1:9/v1"
api_key_env = "PICKER_KEY"
models = ["b", "a"]
[providers.second]
type = "anthropic"
subscription = true
"""


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("PICKER_KEY", "test-key")
    (tmp_path / "config.toml").write_text(HOME)
    return load_config(tmp_path)


def test_subscriptions_first_and_the_rest_as_in_the_config(config):
    groups = model_groups(config)
    shown = in_picker_order(groups)
    names = [g.provider for g in shown]
    assert [n for n in names if n in ("claude", "second")] == names[:2] == ["claude", "second"]
    kept = [g.provider for g in groups if g.access != "subscription"]
    assert names[2:] == kept and kept.index("anthropic") < kept.index("lokal") < kept.index("other")
    # the models inside a provider stay where they were
    assert {g.provider: g.models for g in shown} == {g.provider: g.models for g in groups}
    assert next(g for g in shown if g.provider == "other").models == ("b", "a")


def test_what_chooses_a_model_does_not_go_by_the_picker(config):
    assert config.model == "anthropic/claude-opus-5-5"
    assert config.fallback == ("lokal/llama3.3", "claude/claude-sonnet-5-5")
    # Automatic keeps to the chat's own provider, also when a subscription has the same model
    session = SimpleNamespace(model="anthropic/claude-opus-5-5", effort=None)
    assert model_and_effort(config, session) == ("anthropic/claude-haiku-5-5", "low")
    session.model = "claude/claude-opus-5-5"
    assert model_and_effort(config, session) == ("claude/claude-haiku-5-5", "low")
    # a model the orchestrator names alone: the provider of the default model first, as before
    assert orchestration.find_model(config, "claude-opus-5-5") == "anthropic/claude-opus-5-5"


def test_the_apps_get_the_picker_order(api: httpx2.Client, monkeypatch):
    from gary.providers import catalog

    groups = [
        catalog.ModelGroup("anthropic", catalog.KEY, ("m",)),
        catalog.ModelGroup("lokal", catalog.NO_KEY, ("m",)),
        catalog.ModelGroup("claude", catalog.SUBSCRIPTION, ("m",)),
    ]
    before = api.get("/v1/config").json()["model"]
    monkeypatch.setattr(catalog, "model_groups", lambda *args: groups)
    answer = api.get("/v1/models").json()
    assert [p["name"] for p in answer["providers"]] == ["claude", "anthropic", "lokal"]
    assert api.get("/v1/config").json()["model"] == before
