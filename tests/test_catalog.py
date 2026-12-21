"""The list of models each provider offers: asking, remembering, and what the picker gets."""

from __future__ import annotations

import json

import httpx2
import pytest

from gary.config import load_config
from gary.providers import catalog
from gary.providers.catalog import Catalog, CatalogError, model_groups


def write(home, text: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(text, encoding="utf-8")


LOCAL = """
[providers.lokal]
type = "openai"
base_url = "http://localhost:11434/v1"
"""


# asking one provider ---------------------------------------------------------------------------


def test_an_openai_compatible_server_is_asked_at_its_models_address(home, monkeypatch):
    write(home, "")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"data": [{"id": "vendor/a"}, {"id": "vendor/b"}, {}]})

    provider = load_config().providers["openrouter"]
    models = catalog.fetch_models(provider, transport=httpx2.MockTransport(handler))

    assert models == ["vendor/a", "vendor/b"]
    assert str(seen[0].url) == "https://openrouter.ai/api/v1/models"
    assert seen[0].headers["authorization"] == "Bearer test-key"


def test_a_server_without_a_key_is_asked_without_one(home):
    write(home, LOCAL)
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"object": "list", "data": [{"id": "qwen3:14b"}]})

    provider = load_config().providers["lokal"]
    assert catalog.fetch_models(provider, transport=httpx2.MockTransport(handler)) == ["qwen3:14b"]
    assert "authorization" not in seen[0].headers


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(401, json={"error": "bad key"}),
        httpx2.Response(404, text="not found"),
        httpx2.Response(200, json={"models": []}),
        httpx2.Response(200, text="<html>not json</html>"),
    ],
)
def test_an_answer_that_is_no_list_of_models_is_an_error(home, response):
    write(home, LOCAL)
    provider = load_config().providers["lokal"]
    with pytest.raises(CatalogError, match="lokal"):
        catalog.fetch_models(provider, transport=httpx2.MockTransport(lambda request: response))


def test_a_server_that_cannot_be_reached_is_an_error(home):
    write(home, LOCAL)

    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    provider = load_config().providers["lokal"]
    with pytest.raises(CatalogError, match="ConnectError"):
        catalog.fetch_models(provider, transport=httpx2.MockTransport(handler))


def test_anthropic_is_asked_through_its_sdk_page_by_page(home, monkeypatch):
    write(home, "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    seen: list[httpx2.Request] = []

    def model(ident: str) -> dict[str, str]:
        return {
            "type": "model",
            "id": ident,
            "display_name": ident,
            "created_at": "2026-01-01T00:00:00Z",
        }

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        if "after_id" not in request.url.params:
            page = [model("claude-opus-5-5"), model("claude-sonnet-5-5")]
            return httpx2.Response(
                200,
                json={
                    "data": page,
                    "has_more": True,
                    "first_id": "claude-opus-5-5",
                    "last_id": "claude-sonnet-5-5",
                },
            )
        return httpx2.Response(
            200,
            json={
                "data": [model("claude-haiku-5-5")],
                "has_more": False,
                "first_id": "claude-haiku-5-5",
                "last_id": "claude-haiku-5-5",
            },
        )

    provider = load_config().providers["anthropic"]
    models = catalog.fetch_models(provider, transport=httpx2.MockTransport(handler))

    assert models == ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
    assert [request.url.path for request in seen] == ["/v1/models", "/v1/models"]
    assert seen[1].url.params["after_id"] == "claude-sonnet-5-5"
    assert "test-key" in " ".join(seen[0].headers.values())  # the key went along


def test_an_anthropic_error_is_a_catalog_error(home, monkeypatch):
    write(home, "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    denied = httpx2.Response(401, json={"type": "error", "error": {"type": "authentication_error"}})
    provider = load_config().providers["anthropic"]
    with pytest.raises(CatalogError, match="anthropic"):
        catalog.fetch_models(provider, transport=httpx2.MockTransport(lambda request: denied))


# remembering -----------------------------------------------------------------------------------


class Asked:
    """A stand-in for the network: canned answers, and a record of who was asked."""

    def __init__(self, answers: dict[str, list[str] | Exception]) -> None:
        self.answers = answers
        self.names: list[str] = []

    def __call__(self, provider) -> list[str]:
        self.names.append(provider.name)
        answer = self.answers[provider.name]
        if isinstance(answer, Exception):
            raise answer
        return answer


CONFIG = (
    LOCAL
    + """
[providers.claude]
type = "anthropic"
subscription = true

[providers.fast]
type = "openai"
base_url = "http://localhost:9000/v1"
models = ["bare-denne"]
"""
)


def test_only_providers_that_can_and_should_be_asked_are_asked(home, monkeypatch):
    write(home, CONFIG)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    asked = Asked({"anthropic": ["claude-opus-5-5"], "lokal": ["qwen3:14b"]})

    known = Catalog(load_config(), fetch=asked).refresh()

    # Not the subscription, not providers without a key, not one with its own list in config.
    assert sorted(asked.names) == ["anthropic", "lokal"]
    assert known == {"anthropic": ["claude-opus-5-5"], "lokal": ["qwen3:14b"]}
    saved = json.loads((home / "models.json").read_text(encoding="utf-8"))
    assert saved["providers"]["lokal"]["models"] == ["qwen3:14b"]
    assert saved["providers"]["lokal"]["base_url"] == "http://localhost:11434/v1"


def test_an_answer_is_good_for_six_hours(home):
    write(home, LOCAL)
    now = [1_000_000.0]
    asked = Asked({"lokal": ["a"]})
    cache = Catalog(load_config(), fetch=asked, clock=lambda: now[0])

    assert cache.known() == {} and [p.name for p in cache.stale()] == ["lokal"]
    assert cache.refresh() == {"lokal": ["a"]}

    now[0] += 5 * 3600
    asked.answers["lokal"] = ["a", "b"]
    assert cache.stale() == [] and cache.refresh() == {"lokal": ["a"]}
    assert asked.names == ["lokal"]  # not asked again, and a new process reads the same file
    assert Catalog(load_config(), fetch=asked, clock=lambda: now[0]).known() == {"lokal": ["a"]}

    now[0] += 2 * 3600
    assert cache.refresh() == {"lokal": ["a", "b"]}
    assert asked.names == ["lokal", "lokal"]


def test_a_provider_that_fails_keeps_its_list_and_is_left_alone_for_an_hour(home):
    write(home, LOCAL)
    now = [1_000_000.0]
    asked = Asked({"lokal": ["a"]})
    cache = Catalog(load_config(), fetch=asked, clock=lambda: now[0])
    cache.refresh()

    now[0] += 25 * 3600
    asked.answers["lokal"] = CatalogError("lokal: ConnectError: refused")
    assert cache.refresh() == {"lokal": ["a"]}  # the old list is still there
    saved = json.loads((home / "models.json").read_text(encoding="utf-8"))
    assert "refused" in saved["providers"]["lokal"]["error"]

    now[0] += 600
    assert cache.stale() == []  # not hammered on every start
    now[0] += 3600
    asked.answers["lokal"] = ["a", "c"]
    assert cache.refresh() == {"lokal": ["a", "c"]}
    assert (
        "error" not in json.loads((home / "models.json").read_text("utf-8"))["providers"]["lokal"]
    )
    assert asked.names == ["lokal", "lokal", "lokal"]


def test_a_provider_that_never_answered_has_no_list(home):
    write(home, LOCAL)
    asked = Asked({"lokal": CatalogError("nede")})
    cache = Catalog(load_config(), fetch=asked)
    assert cache.refresh() == {} and cache.known() == {}


def test_an_answer_counts_only_for_the_address_it_came_from(home):
    write(home, LOCAL)
    asked = Asked({"lokal": ["a"]})
    Catalog(load_config(), fetch=asked).refresh()

    write(home, LOCAL.replace("11434", "8080"))
    moved = Catalog(load_config(), fetch=asked)
    assert moved.known() == {} and [p.name for p in moved.stale()] == ["lokal"]


def test_a_broken_cache_file_is_ignored(home):
    write(home, LOCAL)
    (home / "models.json").write_text("{ikke json", encoding="utf-8")
    cache = Catalog(load_config(), fetch=Asked({"lokal": ["a"]}))
    assert cache.known() == {}
    assert cache.refresh() == {"lokal": ["a"]}


# what the picker gets --------------------------------------------------------------------------


def test_the_providers_answer_is_what_the_picker_lists(home, monkeypatch):
    write(home, CONFIG)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    config = load_config()
    fetched = {"anthropic": ["claude-opus-5-5", "claude-next-6"], "lokal": ["qwen3:14b"]}

    groups = {g.provider: g for g in model_groups(config, ["lokal/llama3.3"], fetched)}

    assert groups["anthropic"].models == ("claude-opus-5-5", "claude-next-6")
    # The subscription is not asked: it shows what Anthropic answered for the API key.
    assert groups["claude"].models == ("claude-opus-5-5", "claude-next-6")
    assert groups["claude"].access == catalog.SUBSCRIPTION
    assert groups["lokal"].models == ("qwen3:14b", "llama3.3")  # plus what has been used
    assert groups["fast"].models == ("bare-denne",)  # a list in config wins over everything


def test_extra_models_come_first_and_keep_the_list(home, monkeypatch):
    extra = '[providers.claude]\nextra_models = ["claude-mythos-5-2"]\n'
    config = CONFIG.replace("[providers.claude]\n", extra)
    assert config != CONFIG
    write(home, config)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    fetched = {"anthropic": ["claude-opus-5-5"]}

    groups = {g.provider: g for g in model_groups(load_config(), [], fetched)}

    assert groups["claude"].models == ("claude-mythos-5-2", "claude-opus-5-5")
    assert groups["anthropic"].models == ("claude-opus-5-5",)


def test_without_an_answer_the_picker_falls_back(home, monkeypatch):
    write(home, CONFIG)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    groups = {g.provider: g for g in model_groups(load_config(), ["lokal/qwen3:14b"], {})}

    assert groups["anthropic"].models == catalog.ANTHROPIC_MODELS
    assert groups["claude"].models == catalog.ANTHROPIC_MODELS
    assert groups["lokal"].models == ("qwen3:14b",)
