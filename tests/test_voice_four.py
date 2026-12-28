"""Voice, fourth round (docs/config.md, Voice): hearing him on a real phone.

Speech to text is scribe_v2 by default and gets key terms with every clip (his own, then this
home's names); kept recordings (off by default, the newest 20, gone when switched off); the
trace's new lines. The end-of-speech detector is tests/test_voice_ending.py.
"""

from __future__ import annotations

import json

import pytest

from gary.config import ConfigError, parse_config
from gary.configedit import ChangeError, ConfigEditor
from gary.server.app import API_LEVEL
from gary.voice import clips as voice_clips
from gary.voice import terms
from gary.voice.ending import ENDING
from tests.test_voice import api, daemon, eleven, provider, switch_on  # noqa: F401

CLIP = b"RIFF" + b"\x00" * 400


def hear(api, *, query: str = "", kind: str = "audio/wav"):  # noqa: F811
    answer = api.post(f"/v1/voice/transcribe{query}", content=CLIP, headers={"content-type": kind})
    assert answer.status_code == 200, answer.text
    return answer.json()


# the defaults ----------------------------------------------------------------------------------


def test_speech_to_text_is_scribe_v2_by_default_and_the_api_says_round_four(tmp_path):
    voice = parse_config(tmp_path, "").voice
    assert voice.stt_model == "scribe_v2"
    assert voice.key_terms == () and voice.keep_clips is False
    assert API_LEVEL >= 31


def test_key_terms_in_the_config_are_checked(tmp_path):
    ok = parse_config(tmp_path, '[voice]\nkey_terms = ["Haugesund", "  Karmøy  bru "]\n').voice
    assert ok.key_terms == ("Haugesund", "Karmøy bru")
    for text, message in (
        ('[voice]\nkey_terms = "Haugesund"\n', "key_terms must be a list"),
        ('[voice]\nkey_terms = ["a {b}"]\n', "cannot have"),
        ('[voice]\nkey_terms = ["one two three four five six"]\n', "at most 5 words"),
        (f'[voice]\nkey_terms = ["{"x" * 51}"]\n', "at most 50 characters"),
        ('[voice]\nkey_terms = [""]\n', "a word or a few"),
        ("[voice]\nkey_terms = [" + ", ".join(f'"w{i}"' for i in range(101)) + "]\n", "most 100"),
        ('[voice]\nkeep_clips = "yes"\n', "keep_clips must be true or false"),
    ):
        with pytest.raises(ConfigError, match=message):
            parse_config(tmp_path, text)


def test_the_names_this_home_has_go_after_his_own(tmp_path):
    config = parse_config(
        tmp_path,
        '[voice]\nkey_terms = ["Haugesund", "gary"]\n'
        '[agents.gary]\nname = "Gary"\n[agents.pip]\nname = "Pip"\n'
        '[mcp_servers.hyper-brain]\nurl = "http://127.0.0.1:9/mcp"\n'
        '[mcp_servers.off]\nurl = "http://127.0.0.1:9/mcp"\nenabled = false\n',
    )
    # and the words any Gary is told: "Grok" was heard as "rock"
    assert terms.OWN == ("Grok", "Claude", "subagent")
    assert terms.automatic(config) == ["Gary", "Pip", "hyper brain", *terms.OWN]
    # his own first, each name once (whatever its case)
    assert terms.sent(config) == ["Haugesund", "gary", "Pip", "hyper brain", *terms.OWN]
    # never more than the provider bills without a minimum
    many = parse_config(
        tmp_path, "[voice]\nkey_terms = [" + ", ".join(f'"w{i}"' for i in range(100)) + "]\n"
    )
    assert len(terms.sent(many)) == terms.MOST == 100
    assert terms.sent(parse_config(tmp_path, "")) == ["Gary", *terms.OWN]


def test_the_editor_writes_key_terms_and_the_clips_switch(tmp_path):
    editor = ConfigEditor(tmp_path)
    asked = {"key_terms": [" Haugesund ", "Karmøy"], "keep_clips": True}
    config, _ = editor.change({"voice": asked})
    assert config.voice.key_terms == ("Haugesund", "Karmøy") and config.voice.keep_clips
    for bad, message in (
        ({"key_terms": "Haugesund"}, "list of words"),
        ({"key_terms": ["a<b"]}, "cannot have"),
        ({"key_terms": [5]}, "a word or a few"),
        ({"keep_clips": "on"}, "keep_clips"),
    ):
        with pytest.raises(ChangeError, match=message):
            editor.change({"voice": bad})


# the routes ------------------------------------------------------------------------------------


def test_every_clip_goes_with_the_key_terms_on_scribe_v2(api, eleven):  # noqa: F811
    switch_on(api, key_terms=["Haugesund", "Karmøy"])
    state = api.get("/v1/voice").json()
    assert state["stt_model"] == "scribe_v2"
    assert state["stt_models"] == ["scribe_v2", "scribe_v3"]
    assert state["key_terms"] == ["Haugesund", "Karmøy"]
    assert state["auto_terms"] == ["Gary", *terms.OWN]
    assert state["keep_clips"] is False
    hear(api)
    (upload,) = eleven.uploads
    assert upload["model_id"] == "scribe_v2"
    # one form field per term: his own, then this home's names
    assert upload["keyterms"] == ["Haugesund", "Karmøy", "Gary", *terms.OWN]
    # the model stays a choice; the retired one takes no key terms
    api.patch("/v1/config", json={"voice": {"stt_model": "scribe_v3"}})
    hear(api)
    assert eleven.uploads[-1]["model_id"] == "scribe_v3"
    assert eleven.uploads[-1]["keyterms"] == ["Haugesund", "Karmøy", "Gary", *terms.OWN]
    api.patch("/v1/config", json={"voice": {"stt_model": "scribe_v1"}})
    hear(api)
    assert "keyterms" not in eleven.uploads[-1]
    refused = api.patch("/v1/config", json={"voice": {"key_terms": ["[x]"]}})
    assert refused.status_code == 400 and "cannot have" in refused.text


def test_nothing_is_kept_while_the_switch_is_off(api, eleven, home):  # noqa: F811
    switch_on(api)
    hear(api, query="?trace=trace-0001")
    assert not (home / voice_clips.FOLDER).exists()
    assert api.get("/v1/voice/clips").json() == {"clips": [], "on": False}


def test_kept_clips_are_the_audio_and_what_it_was_heard_as(api, eleven, home):  # noqa: F811
    switch_on(api, keep_clips=True, language="no")
    eleven.transcripts = ["Vekk meg halv sju i morgen."]
    heard = hear(api, query="?trace=trace-0001&language=no")
    folder = home / voice_clips.FOLDER
    (meta_file,) = folder.glob("*.json")
    (audio_file,) = folder.glob("*.wav")
    assert audio_file.read_bytes() == CLIP
    meta = json.loads(meta_file.read_text())
    assert meta["heard"] == heard["text"] == "Vekk meg halv sju i morgen."
    assert meta["model"] == "scribe_v2" and meta["language_asked"] == "no"
    assert meta["trace"] == "trace-0001" and meta["type"] == "audio/wav"
    assert meta["audio"] == audio_file.name and meta["bytes"] == len(CLIP)
    # a trace id that is not one is not kept
    hear(api, query="?trace=../../x")
    newest = api.get("/v1/voice/clips").json()["clips"][0]
    assert json.loads((folder / f"{newest['name']}.json").read_text())["trace"] == ""


def test_only_the_newest_twenty_are_kept_and_all_go_when_it_is_switched_off(
    api,  # noqa: F811
    eleven,  # noqa: F811
    home,
):
    switch_on(api, keep_clips=True)
    for _ in range(voice_clips.MOST + 3):
        hear(api)
    folder = home / voice_clips.FOLDER
    assert len(list(folder.glob("*.json"))) == len(list(folder.glob("*.wav"))) == 20
    listed = api.get("/v1/voice/clips").json()
    assert listed["on"] is True and len(listed["clips"]) == 20
    assert listed["clips"][0]["name"] > listed["clips"][-1]["name"]  # newest first
    off = api.patch("/v1/config", json={"voice": {"keep_clips": False}})
    assert off.status_code == 200 and off.json()["voice"]["keep_clips"] is False
    assert not folder.exists()


def test_the_clips_store_on_its_own(tmp_path):
    store = voice_clips.Clips(tmp_path)
    names = [store.keep(b"a", "audio/mp4", {"heard": str(i)}) for i in range(22)]
    assert len(set(names)) == 22
    kept = {p.stem for p in store.folder.glob("*.m4a")}
    assert kept == set(names[-20:])
    assert store.clear() == 20 and not store.folder.exists() and store.clear() == 0


def test_the_trace_keeps_the_detector_settings_and_the_level_lines(api, home):  # noqa: F811
    settings = {k: v for k, v in list(vars(ENDING).items())[:10]}
    more = {k: v for k, v in list(vars(ENDING).items())[10:]}
    events = [
        {"t": 1, "kind": "ending", **settings},
        {"t": 2, "kind": "ending_more", **more},
        {"t": 900, "kind": "level", "db": -14.2, "floor": -61.9, "voice": -14.2, "speaking": True,
         "speech_ms": 870, "quiet_ms": 0, "phase": "hearing"},
        {"t": 901, "kind": "send_now", "speech_ms": 870, "quiet_ms": 0},
    ]  # fmt: skip
    sent = {"id": "trace-0002", "client": "ios", "events": events}
    answer = api.post("/v1/voice/trace", json=sent)
    assert answer.json() == {"kept": 4, "dropped": 0}
    lines = (home / "cache/voice-traces/trace-0002.jsonl").read_text().splitlines()[1:]
    kept = [json.loads(line) for line in lines]
    assert kept[0]["end_ms"] == 1100 and kept[1]["lead_ms"] == ENDING.lead_ms
    assert kept[2]["floor"] == -61.9 and kept[2]["phase"] == "hearing"
