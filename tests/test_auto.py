"""Auto (docs/design/auto.md) through the daemon and the terminal, with the fake model: the mode
where it is picked (a chat, a new chat, the default, an agent), the fast model answering and
deciding, the hand-over before anything and in the middle of a turn, the owner's overrule both
ways and "ask the smart model instead", which model answered and the usage split, a spoken turn,
a subagent, the prompt cache and thinking with two models, older apps and older config files,
and a session after a restart. Some cases run on the agent loop directly (a fallback, a long
chat, an attachment, compaction and the progress watch inside a turn)."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import httpx2
import pytest

from gary.agent import auto as auto_rules
from gary.agent.events import AutoRoute, ContextCompacted, HandedOver, TurnDone, from_wire
from gary.agent.progress import ProgressWatch
from gary.cli import chat
from gary.cli.main import main
from gary.config import AutoConfig, CompressionConfig, ConfigError, parse_config
from gary.providers import registry
from gary.providers.base import Completed, ProviderError, TextDelta, Usage
from gary.strings import t
from tests import test_serve as serve
from tests.conftest import FakeProvider, FakeRegistry, make_agent, text_turn, tool_turn
from tests.test_compaction_in_turn import (
    SUMMARIZER_SYSTEM,
    LongTurn,
    assert_valid_for_every_provider,
    compactions,
    reader,
)
from tests.test_serve import Daemon, events, run_turn

AUTO_TOML = """
[auto]
fast = "fake/fast-1"

[agents.merlin]
name = "Merlin"
auto = true
"""

daemon = serve.daemon
api = serve.api


@pytest.fixture
def provider(home, monkeypatch) -> FakeProvider:
    home.mkdir(parents=True)
    (home / "config.toml").write_text(serve.CONFIG + AUTO_TOML, encoding="utf-8")
    fake = FakeProvider()
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: fake)
    return fake


def hand_over(reason: str = "needs careful reasoning", call_id: str = "h1") -> list[Any]:
    return tool_turn((call_id, "hand_over", {"reason": reason}))


def thinking_turn(signature: str, text: str) -> list[Any]:
    content = [
        {"type": "thinking", "thinking": f"thought by {signature}", "signature": signature},
        {"type": "text", "text": text},
    ]
    return [TextDelta(text), Completed(content, "end_turn", Usage(9, 9), "x")]


def tool_names(request: dict[str, Any]) -> list[str]:
    return [tool["name"] for tool in request["tools"]]


def signatures(request: dict[str, Any]) -> set[str]:
    return {
        b["signature"]
        for m in request["messages"]
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "thinking"
    }


def auto_session(api: httpx2.Client, **body: Any) -> str:
    made = api.post("/v1/sessions", json={"model": "auto", **body})
    assert made.status_code == 201, made.text
    assert made.json()["auto"] is True
    return made.json()["id"]


def kinds(seen: list[dict]) -> list[str]:
    return [e["type"] for e in seen]


def stored(api: httpx2.Client, session: str) -> list[dict]:
    return api.get(f"/v1/sessions/{session}?messages=1").json()["messages"]


# where it is picked ----------------------------------------------------------------------------


def test_auto_is_off_until_picked_and_a_fixed_chat_is_untouched(api, provider, tmp_path):
    config = api.get("/v1/config").json()["auto"]
    assert {k: config[k] for k in ("smart", "smart_effort", "fast_effort", "default")} == {
        "smart": "",
        "smart_effort": "",
        "fast_effort": "",
        "default": False,
    }
    assert config["resolved"] == {
        "fast": "fake/fast-1",
        "fast_effort": "low",
        "smart": "fake/fake-1",
        "smart_effort": "",
        "default": False,
    }
    assert api.get("/v1/models").json()["auto"]["fast"] == "fake/fast-1"
    provider.turns = [text_turn("A."), text_turn("B.")]
    first = api.post("/v1/sessions", json={}).json()
    assert first["auto"] is False and first["model"] == "fake/fake-1"
    seen = run_turn(api, first["id"], "hei", cwd=str(tmp_path))
    assert "auto" not in kinds(seen)
    patched = api.patch("/v1/config", json={"auto": {"fast": "fake/other-1", "fast_effort": "max"}})
    assert patched.status_code == 200
    second = api.post("/v1/sessions", json={}).json()["id"]
    run_turn(api, second, "hei", cwd=str(tmp_path))
    before, after = provider.requests
    assert before == after  # model, effort, system, tools and messages, byte for byte
    assert "hand_over" not in tool_names(before)


def test_auto_is_picked_for_a_chat_a_new_chat_an_agent_and_as_the_default(api, provider):
    made = api.post("/v1/sessions", json={"model": "auto"}).json()
    assert made["auto"] is True and made["model"] == "fake/fake-1"  # the smart model
    # picking a model takes it out of Auto, picking auto puts it back
    fixed = api.post(f"/v1/sessions/{made['id']}/model", json={"model": "fake/fast-1"}).json()
    assert fixed["auto"] is False and fixed["model"] == "fake/fast-1"
    again = api.post(f"/v1/sessions/{made['id']}/model", json={"model": "auto"}).json()
    assert again["auto"] is True and again["model"] == "fake/fake-1"
    # an agent whose new chats start in Auto
    assert api.post("/v1/sessions", json={"agent": "merlin"}).json()["auto"] is True
    agents = {a["id"]: a for a in api.get("/v1/agents").json()["agents"]}
    assert agents["merlin"]["auto"] is True and agents["gary"]["auto"] is False
    listed = {a["id"]: a for a in api.get("/v1/config").json()["agents"]}
    assert listed["merlin"]["auto"] is True and listed["gary"]["auto"] is None
    # the default for new chats: a chat with no model is in Auto, one with a model is not
    assert api.post("/v1/sessions", json={}).json()["auto"] is False
    assert api.patch("/v1/config", json={"auto": {"default": True}}).status_code == 200
    assert api.post("/v1/sessions", json={}).json()["auto"] is True
    assert api.post("/v1/sessions", json={"model": "fake/fake-1"}).json()["auto"] is False
    # the smart model is a setting; empty is the default model
    assert api.patch("/v1/config", json={"auto": {"smart": "fake/big-1"}}).status_code == 200
    assert api.post("/v1/sessions", json={}).json()["model"] == "fake/big-1"
    assert api.patch("/v1/config", json={"auto": {"smart": None}}).status_code == 200
    assert api.post("/v1/sessions", json={}).json()["model"] == "fake/fake-1"


def test_auto_without_a_fast_model_says_how_to_get_one(api, provider):
    # the fake provider has no model named like a small one, so automatic finds none
    assert api.patch("/v1/config", json={"auto": {"fast": None}}).status_code == 200
    refused = api.post("/v1/sessions", json={"model": "auto"})
    assert refused.status_code == 400 and "Settings > Auto" in refused.json()["error"]
    assert api.get("/v1/models").json()["auto"]["fast"] == ""
    # with Auto the default, a new chat falls back to the default model instead of failing
    assert api.patch("/v1/config", json={"auto": {"default": True}}).status_code == 200
    plain = api.post("/v1/sessions", json={}).json()
    assert plain["auto"] is False and plain["model"] == "fake/fake-1"


# the fast model answers and decides ----------------------------------------------------------


def test_the_fast_model_answers_what_it_can_itself(api, provider, tmp_path):
    session = auto_session(api)
    provider.turns = [text_turn("Hei!")]
    seen = run_turn(api, session, "hei", cwd=str(tmp_path))
    assert kinds(seen)[:2] == ["auto", "step_started"]
    route = {k: v for k, v in seen[0].items() if k != "replay"}
    assert route == {
        "type": "auto",
        "route": "fast",
        "reason": "auto",
        "fast": "fake/fast-1",
        "smart": "fake/fake-1",
    }
    assert seen[1]["model"] == "fake/fast-1"
    (request,) = provider.requests
    assert (request["model"], request["effort"]) == ("fast-1", "low")
    names = tool_names(request)
    assert names[-1] == "hand_over" and "write_file" in names and "terminal" in names
    assert stored(api, session)[-1]["meta"]["model"] == "fake/fast-1"
    usage = api.get(f"/v1/sessions/{session}").json()["auto_usage"]
    assert usage["routes"] == {"fast": 1, "handed": 0, "smart": 0}
    assert usage["fast"]["requests"] == 1 and usage["smart"]["requests"] == 0


def test_the_fast_model_is_not_held_to_reading(api, provider, tmp_path):
    target = tmp_path / "note.txt"
    victim = tmp_path / "old"
    victim.mkdir()
    provider.turns = [
        tool_turn(("w1", "write_file", {"path": str(target), "content": "hello"})),
        tool_turn(("t1", "terminal", {"command": "rm -rf old"})),
        text_turn("Done."),
    ]
    session = auto_session(api)
    asked = []
    body = {"text": "skriv og rydd", "cwd": str(tmp_path)}
    with api.stream("POST", f"/v1/sessions/{session}/turns", json=body) as response:
        for event in events(response):
            if event["type"] == "approval_needed":
                asked.append(event["summary"])  # the approval rules of any turn
                api.post(f"/v1/sessions/{session}/approvals/{event['id']}", json={"approved": True})
    assert target.read_text() == "hello" and not victim.exists()
    assert asked == ["rm -rf old"]
    assert {r["model"] for r in provider.requests} == {"fast-1"}


# the hand-over --------------------------------------------------------------------------------


def test_a_hand_over_before_anything_gives_the_smart_model_the_conversation(
    api, provider, tmp_path
):
    # the same conversation in a chat fixed on the smart model, for comparison
    fixed = api.post("/v1/sessions", json={}).json()["id"]
    assert api.post(f"/v1/sessions/{fixed}/effort", json={"effort": "high"}).status_code == 200
    provider.turns = [text_turn("Hei."), text_turn("Bevist.")]
    run_turn(api, fixed, "hei", cwd=str(tmp_path))
    run_turn(api, fixed, "bevis at roten av 2 er irrasjonal", cwd=str(tmp_path))
    plain = provider.requests[-1]

    session = auto_session(api)
    assert api.post(f"/v1/sessions/{session}/effort", json={"effort": "high"}).status_code == 200
    provider.requests.clear()
    provider.turns = [text_turn("Hei."), hand_over("a proof"), text_turn("Bevist.")]
    run_turn(api, session, "hei", cwd=str(tmp_path))
    seen = run_turn(api, session, "bevis at roten av 2 er irrasjonal", cwd=str(tmp_path))
    fast_first, fast_second, smart = provider.requests
    assert (fast_second["model"], fast_second["effort"]) == ("fast-1", "low")
    assert (smart["model"], smart["effort"]) == ("fake-1", "high")
    # the smart model's request is the one a chat on it would send, word for word: the
    # conversation (the fast model's answer included), every tool, no hand_over
    assert smart["messages"] == plain["messages"]
    assert smart["tools"] == plain["tools"] and smart["system"] == plain["system"]
    assert "hand_over" not in tool_names(smart)
    # what the person sees: where it started, the hand-over, then the smart model's steps
    assert kinds(seen) == [
        "auto",
        "step_started",
        "step_usage",
        "tool_started",
        "tool_finished",
        "handed_over",
        "step_started",
        "text_delta",
        "step_usage",
        "turn_done",
        "stream_end",
    ]
    handed = next(e for e in seen if e["type"] == "handed_over")
    handed = {k: v for k, v in handed.items() if k != "replay"}
    assert handed == {
        "type": "handed_over",
        "fast": "fake/fast-1",
        "smart": "fake/fake-1",
        "reason": "a proof",
    }
    assert [e["model"] for e in seen if e["type"] == "step_started"] == [
        "fake/fast-1",
        "fake/fake-1",
    ]
    # the answer is the smart model's, word for word, and marked with it; nothing retells it
    assert "".join(e["text"] for e in seen if e["type"] == "text_delta") == "Bevist."
    messages = stored(api, session)
    assert messages[-1]["meta"]["model"] == "fake/fake-1"
    assert messages[-1]["content"] == [{"type": "text", "text": "Bevist."}]
    # an older app draws the hand-over as a tool row with its reason
    call = messages[-3]["content"][0]
    assert call["name"] == "hand_over" and call["summary"] == "a proof"
    usage = api.get("/v1/usage").json()["auto"]["week"]
    assert usage["routes"] == {"fast": 1, "handed": 1, "smart": 0}
    assert usage["handover_cost"]["requests"] == 1 and usage["smart"]["requests"] == 1


def test_a_hand_over_in_the_middle_keeps_what_the_fast_model_did(api, provider, tmp_path):
    (tmp_path / "notes.txt").write_text("tre punkter\n")
    late = tmp_path / "late.txt"
    provider.turns = [
        tool_turn(("r1", "read_file", {"path": str(tmp_path / "notes.txt")})),
        tool_turn(
            ("h1", "hand_over", {"reason": "harder than it looked"}),
            ("w1", "write_file", {"path": str(late), "content": "x"}),
        ),
        text_turn("Her er planen."),
    ]
    session = auto_session(api)
    seen = run_turn(api, session, "lag en plan ut fra notatene", cwd=str(tmp_path))
    assert not late.exists()  # the other call of the hand-over's step was not run
    finished = {e["id"]: e for e in seen if e["type"] == "tool_finished"}
    assert finished["w1"]["is_error"] is True and finished["r1"]["is_error"] is False
    assert finished["w1"]["preview"] == t("auto.not_run")
    smart = provider.requests[-1]
    assert smart["model"] == "fake-1"
    sent = smart["messages"]
    # the conversation goes on after the fast model's last tool round: its read and the result
    assert sent[-2]["content"][0]["name"] == "read_file"
    assert "tre punkter" in json.dumps(sent[-1], ensure_ascii=False)
    assert not [b for m in sent for b in m["content"] if b.get("name") == "hand_over"]
    assert_valid_for_every_provider(sent)
    assert stored(api, session)[-1]["meta"]["model"] == "fake/fake-1"


def test_the_prompt_cache_prefix_and_thinking_with_two_models(api, provider, tmp_path):
    session = auto_session(api)
    provider.turns = [
        thinking_turn("fast-a", "Hei."),
        hand_over(),
        thinking_turn("smart-a", "Bevist."),
        thinking_turn("fast-b", "Takk selv."),
        thinking_turn("smart-b", "Mer."),
    ]
    run_turn(api, session, "hei", cwd=str(tmp_path))
    run_turn(api, session, "bevis det", cwd=str(tmp_path))
    run_turn(api, session, "takk", cwd=str(tmp_path))
    run_turn(api, session, "mer", auto="smart", cwd=str(tmp_path))
    fast1, fast2, smart1, fast3, smart2 = provider.requests
    assert [r["model"] for r in provider.requests] == [
        "fast-1",
        "fast-1",
        "fake-1",
        "fast-1",
        "fake-1",
    ]
    # thinking blocks only ever reach the model that wrote them
    for request in (fast1, fast2, fast3):
        assert signatures(request) <= {"fast-a", "fast-b"}
    for request in (smart1, smart2):
        assert signatures(request) <= {"smart-a", "smart-b"}
    assert signatures(fast3) == {"fast-a"} and signatures(smart2) == {"smart-a"}
    # each model's request starts with its last one, unchanged, and keeps its tool list: a switch
    # costs one cache write of what the other model wrote meanwhile, nothing more. The fast
    # model's note to decide first is on every message that opened a turn, the same each time.
    note = {"type": "text", "text": t("auto.decide")}
    for before, after in ((fast1, fast2), (fast2, fast3), (smart1, smart2)):
        assert after["messages"][: len(before["messages"])] == before["messages"]
        assert after["tools"] == before["tools"] and after["system"] == before["system"]
    opening = [
        m
        for m in fast3["messages"]
        if m["role"] == "user" and not any(b.get("type") == "tool_result" for b in m["content"])
    ]
    assert len(opening) == 3 and all(m["content"][-1] == note for m in opening)
    for request in (smart1, smart2):
        assert t("auto.decide") not in json.dumps(request)
    assert t("auto.decide") not in json.dumps(stored(api, session))
    # the originals stay stored
    assert "fast-a" in json.dumps(stored(api, session))


# the owner overrules it ----------------------------------------------------------------------


def test_the_owner_overrules_it_both_ways_for_one_message(api, provider, tmp_path):
    session = auto_session(api)
    # this one to the smart model: the fast model is never asked
    provider.turns = [text_turn("Smart.")]
    seen = run_turn(api, session, "tenk grundig", auto="smart", cwd=str(tmp_path))
    assert seen[0]["route"] == "smart" and seen[0]["reason"] == "owner"
    assert [r["model"] for r in provider.requests] == ["fake-1"]
    assert stored(api, session)[-2]["meta"]["route"] == "smart"
    # this one stays fast: a hand_over is answered, and the fast model answers
    provider.requests.clear()
    provider.turns = [hand_over(), text_turn("Fort.")]
    seen = run_turn(api, session, "svar kjapt", auto="fast", cwd=str(tmp_path))
    assert "handed_over" not in kinds(seen)
    assert [r["model"] for r in provider.requests] == ["fast-1", "fast-1"]
    answer = provider.requests[1]["messages"][-1]["content"][0]
    assert answer["content"] == t("auto.answer_yourself")
    assert "hand_over" in tool_names(provider.requests[0])  # the same tools: its cache holds
    # nothing to decide in this one: its own message has no note (the earlier one keeps its)
    stay = provider.requests[0]["messages"]
    assert stay[-1]["content"][-1]["text"] != t("auto.decide")
    assert stay[0]["content"][-1]["text"] == t("auto.decide")
    assert stored(api, session)[-1]["meta"]["model"] == "fake/fast-1"
    # the same by slash command, also typed in an older app's composer
    provider.requests.clear()
    provider.turns = [text_turn("Smart igjen."), text_turn("Fort igjen.")]
    seen = run_turn(api, session, "/smart hvorfor er himmelen blå?", cwd=str(tmp_path))
    assert seen[0]["route"] == "smart" and provider.requests[0]["model"] == "fake-1"
    last_user = stored(api, session)[-2]
    assert last_user["content"][0]["text"] == "hvorfor er himmelen blå?"
    run_turn(api, session, "/fast hei", cwd=str(tmp_path))
    assert provider.requests[1]["model"] == "fast-1"
    assert stored(api, session)[-2]["meta"]["route"] == "fast"
    alone = run_turn(api, session, "/fast", cwd=str(tmp_path))
    assert alone[-2]["message"] == t("auto.fast_alone")
    # only in a chat in Auto
    fixed = api.post("/v1/sessions", json={}).json()["id"]
    refused = api.post(f"/v1/sessions/{fixed}/turns", json={"text": "hei", "auto": "smart"})
    assert refused.status_code == 400 and "Auto" in refused.json()["error"]
    wrong = api.post(f"/v1/sessions/{session}/turns", json={"text": "hei", "auto": "slow"})
    assert wrong.status_code == 400
    slashed = run_turn(api, fixed, "/smart hei", cwd=str(tmp_path))
    assert slashed[-2]["message"] == t("auto.not_auto", word="smart")


def test_ask_the_smart_model_instead_after_a_fast_answer(api, provider, tmp_path):
    session = auto_session(api)
    provider.turns = [text_turn("Kanskje 12."), text_turn("Det er 14, fordi ...")]
    run_turn(api, session, "hvor mange?", cwd=str(tmp_path))
    seen = run_turn(api, session, "", auto="again", cwd=str(tmp_path))
    assert seen[0]["route"] == "smart" and seen[0]["reason"] == "again"
    smart = provider.requests[-1]
    assert smart["model"] == "fake-1"
    sent = json.dumps(smart["messages"], ensure_ascii=False)
    # the smart model gets the conversation: the question, the fast answer, and the ask
    assert "hvor mange?" in sent and "Kanskje 12." in sent and t("auto.again_prompt") in sent
    asked = stored(api, session)[-2]
    assert asked["meta"]["label"] == t("auto.again_label")  # what an older app shows
    assert asked["meta"]["again"] is True and asked["meta"]["route"] == "smart"
    # "/smart" alone is the same
    provider.turns = [text_turn("Fortsatt 14.")]
    seen = run_turn(api, session, "/smart", cwd=str(tmp_path))
    assert seen[0]["reason"] == "again"
    # nothing to ask about in an empty chat
    empty = auto_session(api)
    nothing = run_turn(api, empty, "", auto="again", cwd=str(tmp_path))
    assert nothing[-2]["message"] == t("auto.nothing_again")


# a spoken turn and a subagent in an Auto chat ---------------------------------------------------


def test_a_spoken_turn_in_an_auto_chat_follows_voices_rules(api, provider, tmp_path):
    assert api.patch("/v1/config", json={"voice": {"model": "fake/voice-1"}}).status_code == 200
    target = tmp_path / "note.txt"
    session = auto_session(api)
    provider.turns = [
        tool_turn(("w1", "write_file", {"path": str(target), "content": "x"})),
        text_turn("Jeg kan bare lese nå."),
    ]
    seen = run_turn(api, session, "skriv en fil", voice=True, cwd=str(tmp_path))
    assert "auto" not in kinds(seen) and not target.exists()
    assert {r["model"] for r in provider.requests} == {"voice-1"}
    assert "hand_over" not in tool_names(provider.requests[0])
    assert api.get(f"/v1/sessions/{session}").json()["auto_usage"]["turns"] == 0


def test_a_subagent_of_the_fast_model_runs_on_the_smart_model(api, provider, tmp_path):
    session = auto_session(api)
    provider.turns = [
        tool_turn(("d1", "delegate", {"tasks": [{"name": "sjekk", "goal": "tell filene"}]})),
        text_turn("Tre filer."),
        text_turn("Hjelperen fant tre filer."),
    ]
    seen = run_turn(api, session, "be en hjelper telle filene", cwd=str(tmp_path))
    started = next(e for e in seen if e["type"] == "subagent_started")
    assert started["model"] == "fake/fake-1"
    child = provider.requests[1]
    assert child["model"] == "fake-1" and "hand_over" not in tool_names(child)
    children = api.get(f"/v1/sessions/{session}").json()["children"]
    child_session = api.get(f"/v1/sessions/{children[0]['id']}").json()
    assert child_session["auto"] is False


# older apps, older config files, a restart -----------------------------------------------------


def test_an_older_app_and_the_terminal_read_an_auto_chat(api, provider, tmp_path):
    """What an older app does: it names a model when it makes a chat (so not Auto), changes the
    model (out of Auto), and reads a chat's history and events, where the new events are types it
    does not know."""
    assert api.patch("/v1/config", json={"auto": {"default": True}}).status_code == 200
    made = api.post("/v1/sessions", json={"model": "fake/fake-1", "cwd": str(tmp_path)}).json()
    assert made["auto"] is False
    session = auto_session(api)
    provider.turns = [hand_over("hard"), text_turn("Svar.")]
    seen = run_turn(api, session, "vanskelig", cwd=str(tmp_path))
    # the terminal, as a client of the daemon, turns the new events back into its own
    auto_event = from_wire(seen[0])
    assert isinstance(auto_event, AutoRoute) and auto_event.smart == "fake/fake-1"
    handed = from_wire(next(e for e in seen if e["type"] == "handed_over"))
    assert isinstance(handed, HandedOver) and handed.reason == "hard"
    # an old app's top bar: the session's model is the smart model, the answer names its model
    described = api.get(f"/v1/sessions/{session}?messages=1").json()
    assert described["model"] == "fake/fake-1"
    assert described["messages"][-1]["meta"]["model"] == "fake/fake-1"
    assert described["models_used"] == ["fake/fast-1", "fake/fake-1"]


def test_older_config_files_and_bad_auto_settings(tmp_path, api, provider, home):
    plain = parse_config(tmp_path, 'model = "fake/fake-1"\n')
    assert plain.auto == AutoConfig() and plain.agent("gary").auto is False
    for text, said in (
        ('[auto]\nfast = "haiku"\n', "[auto] fast must be written provider/model"),
        ('[auto]\nsmart_effort = "huge"\n', "[auto] smart_effort must be one of"),
        ("[auto]\ndefault = 1\n", "[auto] default must be true or false"),
        ('[auto]\nslow = "x/y"\n', "[auto] has unknown keys: slow"),
        ('[agents.x]\nauto = "yes"\n', "[agents.x] auto must be true or false"),
    ):
        with pytest.raises(ConfigError, match=said.replace("[", r"\[").replace("]", r"\]")):
            parse_config(tmp_path, text)
    # Settings writes [auto] and keeps the file's comments
    path = home / "config.toml"
    path.write_text("# mine\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    changed = api.patch(
        "/v1/config",
        json={"auto": {"smart": "fake/big-1", "smart_effort": "high", "fast_effort": "medium"}},
    )
    assert changed.status_code == 200
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# mine\n") and 'smart = "fake/big-1"' in text
    for body in (
        {"auto": {"fast": "haiku"}},
        {"auto": {"smart_effort": "huge"}},
        {"auto": {"default": "yes"}},
        {"auto": {"slow": 1}},
    ):
        assert api.patch("/v1/config", json=body).status_code == 400
    assert api.patch("/v1/config", json={"auto": {"fast_effort": None}}).status_code == 200
    assert api.get("/v1/config").json()["auto"]["resolved"]["fast_effort"] == "low"


def test_an_auto_chat_after_a_restart(provider, home, tmp_path):
    first = Daemon().start()
    token = (home / serve.TOKEN_FILE).read_text(encoding="ascii").strip()

    def client(port: int) -> httpx2.Client:
        return httpx2.Client(
            base_url=f"http://127.0.0.1:{port}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )

    try:
        with client(first.port) as one:
            session = auto_session(one)
            provider.turns = [text_turn("Hei.")]
            run_turn(one, session, "hei", cwd=str(tmp_path))
    finally:
        first.close()
    second = Daemon().start()
    try:
        with client(second.port) as two:
            assert two.get(f"/v1/sessions/{session}").json()["auto"] is True
            provider.turns = [hand_over(), text_turn("Bevist.")]
            seen = run_turn(two, session, "bevis det", cwd=str(tmp_path))
            assert "handed_over" in kinds(seen)
            assert [r["model"] for r in provider.requests[-2:]] == ["fast-1", "fake-1"]
    finally:
        second.close()


# the terminal -----------------------------------------------------------------------------------


def test_the_terminal_picks_auto_overrules_it_and_says_who_answered(
    api, daemon, provider, capsys, monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    provider.turns = [
        text_turn("Hei fra den raske."),
        hand_over("a proof"),
        text_turn("Bevist av den smarte."),
        text_turn("Svar fra den smarte igjen."),
        hand_over(),
        text_turn("Fort likevel."),
    ]
    typed = iter(["/model auto", "hei", "bevis det", "/smart", "/fast kjapt", "/usage", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)

    assert main([]) == 0

    out = capsys.readouterr().out
    assert t("cli.auto_set", fast="fast-1", smart="fake-1") in out
    assert "Hei fra den raske." in out
    assert "by fast-1 · /smart asks fake-1 instead" in out
    assert t("cli.auto_handed", model="fake-1", reason="a proof") in out
    assert "by fake-1" in out and "Bevist av den smarte." in out
    assert t("cli.auto_smart", model="fake-1", why=t("cli.auto_why_again")) in out
    assert "Fort likevel." in out
    assert "Auto this week: 4 messages, 2 answered by the fast model, 1 handed over" in out
    session = api.get("/v1/sessions").json()["sessions"][0]
    assert session["auto"] is True
    assert [r["model"] for r in provider.requests] == [
        "fast-1",
        "fast-1",
        "fake-1",
        "fake-1",
        "fast-1",
        "fast-1",
    ]


def test_gary_m_auto_one_shot(api, daemon, provider, capsys, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    provider.turns = [text_turn("Hei.")]
    assert main(["-m", "auto", "-p", "hei"]) == 0
    assert provider.requests[0]["model"] == "fast-1"
    assert api.get("/v1/sessions").json()["sessions"][0]["auto"] is True


# on the agent loop: a fallback, a long chat, an attachment, compaction -------------------------


def auto_config(config, **changes):
    return dataclasses.replace(config, auto=AutoConfig(fast="fake/fast-1"), **changes)


async def run(agent, session_id: str, text: str, **kwargs) -> list[Any]:
    return [e async for e in agent.run_turn(session_id, text, speaker="owner", **kwargs)]


async def test_a_fast_model_that_keeps_failing_hands_over_as_a_fallback(config, store, monkeypatch):
    from gary.agent import loop

    async def no_wait(seconds: float) -> None:
        return None

    monkeypatch.setattr(loop, "_wait", no_wait)
    busy = ProviderError("overloaded", status=529)
    provider = FakeProvider([[busy]] * 4 + [text_turn("Smart svar.")])
    agent = make_agent(auto_config(config), store, provider)
    session = store.create_session(model="fake/fake-1", auto=True)
    seen = await run(agent, session.id, "hei")
    assert isinstance(seen[-1], TurnDone)
    assert [r["model"] for r in provider.requests] == ["fast-1"] * 4 + ["fake-1"]
    assert "hand_over" not in tool_names(provider.requests[-1])
    usage = store.auto_since(0)
    assert usage["routes"]["handed"] == 1 and usage["reasons"] == {"error": 1}


async def test_a_chat_too_long_for_the_fast_model_starts_on_the_smart_one(config, store):
    provider = FakeProvider([text_turn("Smart.")])
    settings = auto_config(config, compression=CompressionConfig(context_window=10_000))
    agent = make_agent(settings, store, provider)
    session = store.create_session(model="fake/fake-1", auto=True)
    store.record_usage(
        session_id=session.id, model="fake/fake-1", input_tokens=9_500, output_tokens=0
    )
    seen = await run(agent, session.id, "hei")
    assert isinstance(seen[0], AutoRoute) and (seen[0].route, seen[0].reason) == ("smart", "long")
    assert provider.requests[0]["model"] == "fake-1"


async def test_a_picture_the_fast_model_cannot_read_goes_to_the_smart_one(config, store):
    class Registry(FakeRegistry):
        def media_support(self, spec: str) -> tuple[bool, bool]:
            return (spec != "fake/fast-1", True)

    provider = FakeProvider([text_turn("Et bilde av en katt.")])
    agent = make_agent(auto_config(config), store, provider)
    agent.providers = Registry(provider)  # type: ignore[assignment]
    session = store.create_session(model="fake/fake-1", auto=True)
    upload = agent.uploads.save("katt.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64, "image/png")
    blocks = [a.block() for a in agent.uploads.claim(session.id, [upload.id])]
    seen = await run(agent, session.id, "hva er dette?", attachments=blocks)
    assert (seen[0].route, seen[0].reason) == ("smart", "media")
    assert provider.requests[0]["model"] == "fake-1"


class HandOverThenLong(LongTurn):
    """The fast model reads one file and hands over; the smart model then does a long job in
    the same turn (LongTurn: a task list, then one file a request), with compaction inside it."""

    def __init__(self, rounds: int) -> None:
        super().__init__(rounds)
        self.fast: list[dict] = []

    async def stream(self, **request):
        if request["model"] == "fast-1":
            self.fast.append(request)
            done = json.dumps(request["messages"][-1])
            if "f1" not in done:
                call = {"type": "tool_use", "id": "f1", "name": "terminal"}
                call["input"] = {"command": "cat fil900.py"}
                yield Completed([call], "tool_use", Usage(100, 10), "fast-1")
            else:
                call = {"type": "tool_use", "id": "h1", "name": "hand_over"}
                call["input"] = {"reason": "a long job"}
                yield Completed([call], "tool_use", Usage(100, 10), "fast-1")
            return
        async for item in super().stream(**request):
            yield item


async def test_compaction_and_the_progress_watch_inside_a_handed_over_turn(
    config, store, monkeypatch
):
    forgotten: list[int] = []
    original = ProgressWatch.forget

    def forget(self):
        forgotten.append(self.rounds)
        original(self)

    monkeypatch.setattr(ProgressWatch, "forget", forget)
    from gary.tools.todo import TODO

    settings = auto_config(config, compression=CompressionConfig(context_window=40_000))
    model = HandOverThenLong(60)
    agent = make_agent(settings, store, model, [reader(6_000), TODO])  # type: ignore[arg-type]
    session = store.create_session(model="fake/fake-1", auto=True)
    seen = await run(agent, session.id, "Gå gjennom alle filene.")
    assert isinstance(seen[-1], TurnDone)
    assert len(model.fast) == 2 and model.calls == 60
    done = compactions(store, session.id)
    assert len(done) >= 2 and all(summarized for _, summarized, _ in done)
    assert len([e for e in seen if isinstance(e, ContextCompacted)]) == len(done)
    # once at the hand-over, then at every compaction
    assert len(forgotten) == len(done) + 1
    smart = [r for r in model.requests if r["system"] != SUMMARIZER_SYSTEM]
    for request in smart:
        assert "hand_over" not in json.dumps(request["messages"])
        assert "hand_over" not in tool_names(request)
        assert_valid_for_every_provider(request["messages"])
    # the smart model's first request has the fast model's read, its result and nothing after
    first = smart[0]["messages"]
    assert first[-2]["content"][0]["id"] == "f1" and "fil 900" in json.dumps(first[-1])
    assert store.auto_since(0)["routes"]["handed"] == 1


def test_the_rules_on_their_own():
    starts = dict(
        pick="",
        review=False,
        tokens=0,
        fast_window=200_000,
        images=False,
        fast_reads_images=True,
        pdfs=False,
        fast_reads_pdfs=True,
    )
    assert auto_rules.turn_starts(**starts) == ("fast", "auto")
    assert auto_rules.turn_starts(**{**starts, "review": True}) == ("smart", "review")
    assert auto_rules.turn_starts(**{**starts, "pick": "fast", "tokens": 10**9}) == (
        "fast",
        "owner",
    )
    assert auto_rules.turn_starts(**{**starts, "pdfs": True, "fast_reads_pdfs": False}) == (
        "smart",
        "media",
    )
    assert auto_rules.slash("/smart  hvorfor?") == ("smart", "hvorfor?")
    assert auto_rules.slash("/smarter ting") is None
    assert auto_rules.slash("/fast") == ("fast", "")
    assert auto_rules.slash("hei /smart") is None


async def test_a_smart_model_that_calls_hand_over_anyway_is_told_to_answer(config, store):
    provider = FakeProvider([hand_over(), text_turn("Svar.")])
    agent = make_agent(auto_config(config), store, provider)
    session = store.create_session(model="fake/fake-1", auto=True)
    seen = await run(agent, session.id, "hei", route="smart")
    assert isinstance(seen[-1], TurnDone)
    assert not [e for e in seen if isinstance(e, HandedOver)]
    answer = provider.requests[1]["messages"][-1]["content"][0]
    assert answer["content"] == t("auto.smart_already") and answer["is_error"] is True


def test_an_agents_auto_is_set_through_settings_and_null_follows_the_default(api, provider):
    """The apps' agent form picks Auto for an agent (API 34): `auto` in PATCH agents."""
    patched = api.patch("/v1/config", json={"agents": {"seneca": {"name": "Seneca", "auto": True}}})
    assert patched.status_code == 200, patched.text
    listed = {a["id"]: a for a in patched.json()["agents"]}
    assert listed["seneca"]["auto"] is True
    assert api.post("/v1/sessions", json={"agent": "seneca"}).json()["auto"] is True
    # false is its own answer, whatever the default says
    assert api.patch("/v1/config", json={"auto": {"default": True}}).status_code == 200
    off = api.patch("/v1/config", json={"agents": {"seneca": {"auto": False}}}).json()
    assert {a["id"]: a for a in off["agents"]}["seneca"]["auto"] is False
    assert api.post("/v1/sessions", json={"agent": "seneca"}).json()["auto"] is False
    # null goes back to following [auto] default
    follows = api.patch("/v1/config", json={"agents": {"seneca": {"auto": None}}}).json()
    assert {a["id"]: a for a in follows["agents"]}["seneca"]["auto"] is None
    assert api.post("/v1/sessions", json={"agent": "seneca"}).json()["auto"] is True
    # Gary himself: his chats follow the default unless his own `auto` says otherwise
    gary = api.patch("/v1/config", json={"agents": {"gary": {"auto": False}}})
    assert gary.status_code == 200, gary.text
    assert api.post("/v1/sessions", json={}).json()["auto"] is False
    bad = api.patch("/v1/config", json={"agents": {"seneca": {"auto": "yes"}}})
    assert bad.status_code == 400 and "auto" in bad.json()["error"]
