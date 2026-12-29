"""Voice: the config, the four /v1/voice routes against a fake ElevenLabs (port 7529), audio that
streams as it is made, and a spoken turn that reaches the model without reaching the history."""

from __future__ import annotations

import asyncio
import re
import time

import httpx2
import pytest

from gary.cli.backend import LocalBackend, RemoteBackend
from gary.config import ConfigError, VoiceConfig, load_config, parse_config
from gary.configedit import ChangeError, ConfigEditor
from gary.server.info import TOKEN_FILE
from gary.strings import t
from gary.voice import MAX_AUDIO_BYTES, service
from tests import test_serve as serve
from tests.conftest import text_turn, tool_turn
from tests.fake_elevenlabs import KEY, FakeElevenLabs

provider = serve.provider  # the real daemon's fake model, shared with test_serve
PORT = 7529
NOTE = t("voice.turn_note")
UNSURE = t("voice.language_unsure")


# config ----------------------------------------------------------------------------------------


def test_voice_config_defaults_are_off_with_the_current_models(tmp_path):
    voice = parse_config(tmp_path, "").voice
    assert voice == VoiceConfig(
        enabled=False,
        provider="elevenlabs",
        voice="",
        tts_model="eleven_flash_v2_5",
        stt_model="scribe_v2",
        language="",
    )
    custom = parse_config(
        tmp_path,
        '[voice]\nenabled = true\nvoice = "abc123"\ntts_model = "eleven_v4_turbo"\n'
        'stt_model = "scribe_v2"\nlanguage = "NO"\n',
    ).voice
    assert (custom.enabled, custom.voice, custom.tts_model, custom.language) == (
        True,
        "abc123",
        "eleven_v4_turbo",
        "no",
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[voice]\nenabled = 1\n", "enabled must be true or false"),
        ('[voice]\nprovider = "google"\n', "provider must be one of elevenlabs"),
        ('[voice]\nvoice = "a/b"\n', "voice must be a voice id"),
        ('[voice]\nvoice = "../x"\n', "voice must be a voice id"),
        ("[voice]\nvoice = 5\n", "voice must be a voice id"),
        ('[voice]\ntts_model = ""\n', "tts_model must be a model id"),
        ('[voice]\ntts_model = "a b"\n', "tts_model must be a model id"),
        ("[voice]\nstt_model = 5\n", "stt_model must be a model id"),
        ('[voice]\nlanguage = "norsk"\n', "language must be a short code"),
        ('[voice]\nlanguage = "n1"\n', "language must be a short code"),
        ('[voice]\nkey = "secret"\n', "unknown keys: key"),
        ("voice = true\n", r"\[voice\] must be a table"),
    ],
)
def test_voice_config_errors(tmp_path, text, message):
    with pytest.raises(ConfigError, match=message):
        parse_config(tmp_path, text)


def test_the_editor_writes_voice_settings_and_the_key_is_a_secret(tmp_path):
    (tmp_path / "config.toml").write_text("# mine\n[voice]\nenabled = false  # off\n")
    editor = ConfigEditor(tmp_path)
    config, restart = editor.change(
        {"voice": {"enabled": True, "voice": "abc", "language": "", "stt_model": "scribe_v3"}}
    )
    assert config.voice.enabled and config.voice.voice == "abc" and restart == []
    text = (tmp_path / "config.toml").read_text()
    assert "# mine" in text and "# off" in text
    for bad in (
        {"voice": {}},
        {"voice": {"provider": "x"}},
        {"voice": {"enabled": "yes"}},
        {"voice": {"voice": "a/b"}},
        {"voice": {"voice": 5}},
        {"voice": {"language": "english"}},
        {"voice": 3},
    ):
        with pytest.raises(ChangeError):
            editor.change(bad)
    assert (tmp_path / "config.toml").read_text() == text
    assert "ELEVENLABS_API_KEY" in editor.secrets()
    editor.set_secret("ELEVENLABS_API_KEY", "k-1")
    try:
        assert editor.secrets()["ELEVENLABS_API_KEY"] is True
        assert "k-1" not in str(editor.secrets())
    finally:
        editor.set_secret("ELEVENLABS_API_KEY", None)
    assert editor.secrets()["ELEVENLABS_API_KEY"] is False


# the routes ------------------------------------------------------------------------------------


@pytest.fixture
def eleven(monkeypatch):
    fake = FakeElevenLabs(PORT).start()
    monkeypatch.setenv("GARY_VOICE_ELEVENLABS_URL", fake.url)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "placeholder")  # so the test restores "unset"
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    yield fake
    fake.stop()


@pytest.fixture
def daemon(provider, home, eleven):
    running = serve.Daemon().start()
    yield running
    running.close()


@pytest.fixture
def api(daemon, home):
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    with httpx2.Client(
        base_url=f"http://127.0.0.1:{daemon.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    ) as client:
        yield client


def switch_on(api, *, key: str | None = KEY, **settings):
    """Turn voice on the way Settings does: PATCH the settings, PUT the key."""
    answer = api.patch("/v1/config", json={"voice": {"enabled": True, **settings}})
    assert answer.status_code == 200, answer.text
    if key:
        put = api.put("/v1/config/secrets/ELEVENLABS_API_KEY", json={"value": key})
        assert put.status_code == 200, put.text


def audio(api, text="Hei der", **body):
    return api.post("/v1/voice/speak", json={"text": text, **body})


def test_the_api_level_and_the_login(api):
    assert api.get("/v1/health").json()["api"] >= 25
    with httpx2.Client(base_url=str(api.base_url)) as bare:
        for method, path in (
            ("GET", "/v1/voice"),
            ("GET", "/v1/voice/voices"),
            ("POST", "/v1/voice/transcribe"),
            ("POST", "/v1/voice/speak"),
        ):
            assert bare.request(method, path).status_code == 401


def test_voice_is_off_until_it_is_turned_on_and_has_a_key(api, eleven):
    off = api.get("/v1/voice").json()
    assert off == {
        "enabled": False,
        "ready": False,
        "provider": "elevenlabs",
        "voice": "",
        "tts_model": "eleven_flash_v2_5",
        "stt_model": "scribe_v2",
        "language": "",
        "model": "",
        "effort": "",
        "read_only": True,
        "trace": True,
        # API 31: his key terms, kept recordings, the models speech to text can be
        "key_terms": [],
        "keep_clips": False,
        "stt_models": ["scribe_v2", "scribe_v3"],
        # the fake provider has no small model, so a spoken turn there runs on the chat's
        "fast": {},
        # this home's names, sent after his key terms
        "auto_terms": ["Gary", "Grok", "Claude", "subagent"],
    }
    config = api.get("/v1/config").json()
    assert config["voice"] == off and config["secrets"]["ELEVENLABS_API_KEY"] is False

    for method, path, kw in (
        ("GET", "/v1/voice/voices", {}),
        (
            "POST",
            "/v1/voice/transcribe",
            {"content": b"x", "headers": {"content-type": "audio/wav"}},
        ),
        ("POST", "/v1/voice/speak", {"json": {"text": "hi"}}),
    ):
        answer = api.request(method, path, **kw)
        assert answer.status_code == 409 and answer.json() == {"error": t("voice.off")}

    api.patch("/v1/config", json={"voice": {"enabled": True}})
    on = api.get("/v1/voice").json()
    assert on["enabled"] is True and on["ready"] is False
    for method, path, kw in (
        ("GET", "/v1/voice/voices", {}),
        ("POST", "/v1/voice/speak", {"json": {"text": "hi"}}),
    ):
        answer = api.request(method, path, **kw)
        assert answer.status_code == 409
        assert "API key" in answer.json()["error"] and "Settings > Voice" in answer.json()["error"]
    assert eleven.requests == []  # nothing was asked of the provider

    api.put("/v1/config/secrets/ELEVENLABS_API_KEY", json={"value": KEY})
    after = api.get("/v1/config").json()
    assert after["voice"]["ready"] is True and after["secrets"]["ELEVENLABS_API_KEY"] is True
    assert KEY not in api.get("/v1/config").text and KEY not in api.get("/v1/voice").text
    api.delete("/v1/config/secrets/ELEVENLABS_API_KEY")
    assert api.get("/v1/voice").json()["ready"] is False


def test_settings_are_patched_and_checked(api):
    answer = api.patch(
        "/v1/config",
        json={"voice": {"voice": "abc", "tts_model": "eleven_v4_turbo", "language": "no"}},
    )
    assert answer.status_code == 200
    assert answer.json()["voice"]["voice"] == "abc" and answer.json()["voice"]["language"] == "no"
    for bad in ({"voice": "a/b"}, {"language": "norwegian"}, {"enabled": "yes"}, {"key": "x"}):
        assert api.patch("/v1/config", json={"voice": bad}).status_code == 400
    assert api.get("/v1/voice").json()["voice"] == "abc"


def test_the_voices_come_in_pages_with_the_key_and_are_kept_ten_minutes(api, eleven, monkeypatch):
    switch_on(api)
    eleven.page_size = 2
    body = api.get("/v1/voice/voices").json()
    assert body["voices"] == [
        {
            "id": "voice00",
            "name": "Voice 0",
            "labels": {"accent": "american"},
            "preview_url": "https://cdn.example/voice0.mp3",
            "category": "premade",
        },
        {"id": "voice01", "name": "Voice 1", "category": "premade"},
        {"id": "voice02", "name": "Voice 2", "category": "premade"},
    ]
    assert body["default"] == "voice00"
    asked = eleven.requests
    assert [r.query.get("next_page_token") for r in asked] == [None, "2"]
    assert all(r.headers["xi-api-key"] == KEY for r in asked)
    assert asked[0].query["page_size"] == "100"

    assert api.get("/v1/voice/voices").json() == body
    assert len(eleven.requests) == 2  # kept

    api.put("/v1/config/secrets/ELEVENLABS_API_KEY", json={"value": KEY})  # same key: still kept
    api.get("/v1/voice/voices")
    assert len(eleven.requests) == 2
    eleven.key = "another-key"
    api.put("/v1/config/secrets/ELEVENLABS_API_KEY", json={"value": "another-key"})
    assert api.get("/v1/voice/voices").status_code == 200  # a new key asks again
    assert len(eleven.requests) == 4

    monkeypatch.setattr(service, "VOICES_TTL", 0.0)
    api.get("/v1/voice/voices")
    assert len(eleven.requests) == 6


def test_a_voice_list_the_provider_cannot_give_is_a_plain_error(api, eleven):
    switch_on(api)
    eleven.key = "not-the-key"
    refused = api.get("/v1/voice/voices")
    assert refused.status_code == 409
    assert refused.json() == {"error": t("voice.key_rejected", provider="ElevenLabs")}
    eleven.key = KEY

    eleven.failing("voices", 429, {"type": "rate_limit_error", "code": "rate_limit_exceeded"})
    assert api.get("/v1/voice/voices").status_code == 429
    eleven.failing("voices", 500, {"type": "internal_error", "message": "boom"})
    broken = api.get("/v1/voice/voices")
    assert broken.status_code == 502 and "error 500: boom" in broken.json()["error"]
    eleven.status["voices"] = (200, {"nope": []})
    assert "does not understand" in api.get("/v1/voice/voices").json()["error"]
    eleven.status["voices"] = (200, [1])
    assert api.get("/v1/voice/voices").status_code == 502
    eleven.stop()
    gone = api.get("/v1/voice/voices")
    assert gone.status_code == 502 and "Could not reach ElevenLabs" in gone.json()["error"]


def test_transcribe_sends_the_audio_as_it_is_and_answers_text_language_and_time(api, eleven):
    switch_on(api)
    clip = b"\x1aE\xdf\xa3" + b"\x00" * 5000
    answer = api.post(
        "/v1/voice/transcribe", content=clip, headers={"content-type": "audio/webm;codecs=opus"}
    )
    assert answer.status_code == 200, answer.text
    body = answer.json()
    # one word is too little to believe the language it was guessed to be in
    assert body["text"] == "hei" and body["language"] == "" and body["ms"] >= 0
    assert set(body) == {"text", "language", "ms"}
    (upload,) = eleven.uploads
    assert upload["model_id"] == "scribe_v2" and "language_code" not in upload
    assert upload["file"] == {
        "filename": "audio.webm",
        "content_type": "audio/webm",
        "size": len(clip),
    }
    assert eleven.requests[0].headers["xi-api-key"] == KEY

    api.post(
        "/v1/voice/transcribe?language=NO", content=clip, headers={"content-type": "audio/ogg"}
    )
    assert eleven.uploads[1]["language_code"] == "no" and eleven.uploads[1]["file"]["filename"] == (
        "audio.ogg"
    )
    api.patch("/v1/config", json={"voice": {"language": "sv", "stt_model": "scribe_v3"}})
    for kind, name in (
        ("audio/mp4", "audio.mp4"),
        ("audio/mpeg", "audio.mp3"),
        ("audio/wav", "audio.wav"),
    ):
        api.post("/v1/voice/transcribe", content=clip, headers={"content-type": kind})
        assert eleven.uploads[-1]["file"]["filename"] == name
        assert eleven.uploads[-1]["language_code"] == "sv"  # the setting, when none is asked
        assert eleven.uploads[-1]["model_id"] == "scribe_v3"
    api.post(
        "/v1/voice/transcribe?language=en", content=clip, headers={"content-type": "audio/wav"}
    )
    assert eleven.uploads[-1]["language_code"] == "en"  # a request's own language wins


def test_a_language_is_believed_from_a_few_words_on_and_only_when_the_provider_is_sure(api, eleven):
    switch_on(api)
    clip = b"\x1aE\xdf\xa3" + b"\x00" * 5000

    def heard(text: str, probability: float, code: str = "nor", asked: str = "") -> str:
        eleven.transcript = {
            "language_code": code,
            "language_probability": probability,
            "text": text,
        }
        path = "/v1/voice/transcribe" + (f"?language={asked}" if asked else "")
        answer = api.post(path, content=clip, headers={"content-type": "audio/webm"})
        assert answer.status_code == 200, answer.text
        return answer.json()["language"]

    # ElevenLabs says "nor" (ISO 639-3); the apps get the short code text to speech takes
    assert heard("hva er klokka nå", 0.98) == "no"
    assert heard("Hallo?", 0.77, code="ita") == ""  # measured: a first "Hallo?" heard as Italian
    assert heard("Ja takk.", 0.99) == ""
    assert heard("hva er klokka nå", 0.62) == "no"  # what a real Norwegian sentence scores
    assert heard("hva er klokka nå", 0.3) == ""
    assert heard("Hallo?", 0.4, asked="no") == "no"  # a language he set is not second-guessed


def test_transcribe_refuses_what_it_cannot_read_before_it_asks_the_provider(
    api, eleven, monkeypatch
):
    switch_on(api)
    wav = {"content-type": "audio/wav"}
    for kind in ("text/plain", "application/json", "video/mp4", "audio/flac", "image/png", ""):
        answer = api.post("/v1/voice/transcribe", content=b"x" * 10, headers={"content-type": kind})
        assert answer.status_code == 415 and answer.json() == {"error": t("voice.bad_type")}
    assert api.post("/v1/voice/transcribe", content=b"", headers=wav).status_code == 400
    for language in ("norwegian", "n1", "../x", "n o"):
        bad = api.post(f"/v1/voice/transcribe?language={language}", content=b"x", headers=wav)
        assert bad.status_code == 400 and "short code" in bad.json()["error"]
    assert eleven.requests == []

    monkeypatch.setattr(service, "MAX_AUDIO_BYTES", 1000)
    assert api.post("/v1/voice/transcribe", content=b"x" * 1000, headers=wav).status_code == 200
    big = api.post("/v1/voice/transcribe", content=b"x" * 1001, headers=wav)
    assert big.status_code == 413 and "larger than" in big.json()["error"]
    assert len(eleven.uploads) == 1


def test_a_recording_over_25_mb_is_refused_with_a_message(api, eleven):
    switch_on(api)
    assert MAX_AUDIO_BYTES == 25 * 1024 * 1024
    answer = api.post(
        "/v1/voice/transcribe",
        content=b"\x00" * (MAX_AUDIO_BYTES + 1),
        headers={"content-type": "audio/webm"},
    )
    assert answer.status_code == 413 and "25 MB" in answer.json()["error"]
    assert eleven.requests == []


def test_transcribe_errors_from_the_provider_are_said_in_plain_words(api, eleven):
    switch_on(api)
    wav = {"content-type": "audio/wav"}
    cases = [
        (401, {"type": "authentication_error", "code": "invalid_api_key"}, 409, "API key"),
        (402, {"type": "payment_required", "code": "insufficient_credits"}, 409, "no credits"),
        (429, {"type": "rate_limit_error", "code": "rate_limit_exceeded"}, 429, "limiting"),
        (
            400,
            {"type": "validation_error", "code": "invalid_audio_format", "message": "bad"},
            502,
            "bad",
        ),
        (
            422,
            [{"loc": ["body", "file"], "msg": "field required", "type": "missing"}],
            502,
            "field required",
        ),
        (500, "plain text", 502, "error 500"),
    ]
    for status, detail, expected, words in cases:
        eleven.failing("stt", status, detail)
        answer = api.post("/v1/voice/transcribe", content=b"x" * 20, headers=wav)
        assert answer.status_code == expected, (status, answer.text)
        assert words in answer.json()["error"], (status, answer.json())
        assert KEY not in answer.text
    eleven.status["stt"] = (200, {"words": []})
    assert (
        "does not understand"
        in api.post("/v1/voice/transcribe", content=b"x", headers=wav).json()["error"]
    )
    eleven.stop()
    assert api.post("/v1/voice/transcribe", content=b"x", headers=wav).status_code == 502


def test_speak_streams_the_audio_with_the_voice_the_model_and_the_key(api, eleven):
    switch_on(api, voice="abc123", tts_model="eleven_v4_turbo")
    answer = audio(api, "  Hei   der,\nverden  ")
    assert answer.status_code == 200 and answer.headers["content-type"] == "audio/mpeg"
    assert answer.headers["cache-control"] == "no-cache, no-store, no-transform"
    assert answer.headers["x-accel-buffering"] == "no"
    assert answer.content == b"".join(eleven.chunks)
    (asked,) = eleven.requests
    assert asked.path == "/v1/text-to-speech/abc123/stream"
    assert asked.query == {"output_format": "mp3_44100_128"}
    assert asked.json() == {"text": "Hei der, verden", "model_id": "eleven_v4_turbo"}
    assert asked.headers["xi-api-key"] == KEY

    audio(api, "Hei", voice="other-voice_9")
    assert eleven.requests[-1].path == "/v1/text-to-speech/other-voice_9/stream"


def test_speak_without_a_voice_uses_the_first_voice_of_the_account(api, eleven):
    switch_on(api)
    assert audio(api).status_code == 200
    assert [r.path for r in eleven.requests] == [
        "/v2/voices",
        "/v1/text-to-speech/voice00/stream",
    ]
    audio(api)
    assert len(eleven.requests) == 3  # the voice list is kept
    eleven.voices.clear()
    api.put("/v1/config/secrets/ELEVENLABS_API_KEY", json={"value": KEY})
    eleven.key = "k2"
    api.put("/v1/config/secrets/ELEVENLABS_API_KEY", json={"value": "k2"})
    empty = audio(api)
    assert empty.status_code == 409 and "no voices" in empty.json()["error"]


def test_with_no_voice_chosen_a_stock_voice_speaks_not_the_account_own(api, eleven):
    # the owner's account lists a voice he cloned for another project first
    eleven.voices[0]["category"] = "cloned"
    eleven.voices[1]["category"] = "professional"
    switch_on(api)
    listed = api.get("/v1/voice/voices").json()
    assert listed["default"] == "voice02"
    assert [v["category"] for v in listed["voices"]] == ["cloned", "professional", "premade"]
    assert audio(api).status_code == 200
    assert eleven.requests[-1].path == "/v1/text-to-speech/voice02/stream"
    # an account with no stock voice at all: its first voice, as before
    eleven.voices[2]["category"] = "generated"
    eleven.key = "k3"
    api.put("/v1/config/secrets/ELEVENLABS_API_KEY", json={"value": "k3"})
    assert api.get("/v1/voice/voices").json()["default"] == "voice00"


def test_usage_says_the_characters_used_and_the_limit_of_the_period(api, eleven):
    assert api.get("/v1/voice/usage").status_code == 409  # off
    switch_on(api)
    used = api.get("/v1/voice/usage")
    assert used.status_code == 200, used.text
    assert used.json() == {
        "used": 12_345,
        "limit": 30_000,
        "left": 17_655,
        "resets_at": 1_767_225_600,
        "tier": "starter",
        "unit": "characters",
    }
    asked = eleven.requests[-1]
    assert asked.path == "/v1/user/subscription" and asked.headers["xi-api-key"] == KEY
    # over the limit (usage-based billing) never goes below zero; no reset date is null
    eleven.subscription.update(character_count=31_000, next_character_count_reset_unix=None)
    over = api.get("/v1/voice/usage").json()
    assert over["left"] == 0 and over["resets_at"] is None
    for broken in ({"character_count": "many", "character_limit": 1}, {"tier": "x"}, []):
        eleven.subscription = broken  # type: ignore[assignment]
        bad = api.get("/v1/voice/usage")
        assert bad.status_code == 502 and "does not understand" in bad.json()["error"]
    eleven.failing("usage", 401, {"code": "invalid_api_key", "message": "no"})
    rejected = api.get("/v1/voice/usage")
    assert rejected.status_code == 409 and "did not accept the API key" in rejected.json()["error"]
    eleven.stop()
    assert api.get("/v1/voice/usage").status_code == 502


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({}, "1 to 3000"),
        ({"text": ""}, "1 to 3000"),
        ({"text": "  \n\t "}, "1 to 3000"),
        ({"text": 5}, "1 to 3000"),
        ({"text": ["a"]}, "1 to 3000"),
        ({"text": "x" * 3001}, "1 to 3000"),
        ({"text": "hi", "voice": "../etc"}, "not a voice id"),
        ({"text": "hi", "voice": "a/b"}, "not a voice id"),
        ({"text": "hi", "voice": "a b"}, "not a voice id"),
        ({"text": "hi", "voice": "x" * 65}, "not a voice id"),
        ({"text": "hi", "voice": 5}, "not a voice id"),
        ({"text": "hi", "voice": ["a"]}, "not a voice id"),
    ],
)
def test_speak_refuses_bad_text_or_voice_before_it_asks_the_provider(api, eleven, body, message):
    switch_on(api, voice="abc")
    answer = api.post("/v1/voice/speak", json=body)
    assert answer.status_code == 400 and message in answer.json()["error"]
    assert eleven.requests == []


def test_speak_takes_exactly_3000_characters(api, eleven):
    switch_on(api, voice="abc")
    assert audio(api, "x" * 3000).status_code == 200
    assert len(eleven.requests[0].json()["text"]) == 3000


def test_speak_errors_become_json_before_the_first_byte(api, eleven):
    switch_on(api, voice="abc")
    cases = [
        (401, {"type": "authentication_error", "code": "invalid_api_key"}, 409, "API key"),
        (402, {"type": "payment_required", "code": "insufficient_credits"}, 409, "no credits"),
        (429, {"type": "rate_limit_error", "code": "concurrent_limit_exceeded"}, 429, "limiting"),
        (
            400,
            {"type": "validation_error", "code": "text_too_long", "message": "too long"},
            502,
            "too long",
        ),
        (422, [{"loc": ["body", "text"], "msg": "bad text", "type": "x"}], 502, "bad text"),
        (503, {"type": "service_unavailable", "message": "later"}, 502, "later"),
    ]
    for status, detail, expected, words in cases:
        eleven.failing("tts", status, detail)
        answer = audio(api)
        assert answer.status_code == expected, (status, answer.text)
        assert answer.headers["content-type"] == "application/json"
        assert words in answer.json()["error"]
    eleven.status.clear()
    missing = audio(api, voice="nobody")
    assert missing.status_code == 404 and "no voice with that id" in missing.json()["error"]
    eleven.chunks = []
    silent = audio(api)
    assert silent.status_code == 502 and "no audio" in silent.json()["error"]
    eleven.chunks = [b"a" * 10]
    eleven.key = "other"
    assert audio(api).status_code == 409
    eleven.stop()
    eleven.key = KEY
    assert audio(api).status_code == 502


def test_the_first_bytes_arrive_before_the_last_are_sent(api, eleven):
    switch_on(api, voice="abc")
    eleven.chunks = [bytes([n]) * 4000 for n in range(5)]
    eleven.delay = 0.3  # the fake makes the last chunk 1.2 s after the first
    got: list[tuple[float, int]] = []
    with api.stream("POST", "/v1/voice/speak", json={"text": "Hei"}) as response:
        assert response.status_code == 200
        for chunk in response.iter_bytes():
            got.append((time.monotonic(), len(chunk)))
    assert sum(size for _, size in got) == 5 * 4000
    first_arrived = got[0][0]
    assert first_arrived < eleven.sent_at[-1] - 0.5  # before the fake had made the last chunk
    assert eleven.sent_at[-1] - eleven.sent_at[0] >= 1.1
    assert len(got) >= 3  # in pieces, not one body at the end


def test_a_stream_that_breaks_after_the_first_byte_is_not_passed_off_as_whole(api, eleven):
    switch_on(api, voice="abc")
    eleven.chunks = [b"a" * 1000, b"b" * 1000, b"c" * 1000]
    eleven.fail_after = 1
    got = b""
    with (
        pytest.raises(httpx2.HTTPError),
        api.stream("POST", "/v1/voice/speak", json={"text": "Hei"}) as response,
    ):
        for chunk in response.iter_bytes():
            got += chunk
    assert got.startswith(b"a")


def test_a_listener_who_leaves_stops_the_provider_stream(api, eleven):
    switch_on(api, voice="abc")
    eleven.chunks = [b"x" * 2000 for _ in range(40)]
    eleven.delay = 0.1
    with api.stream("POST", "/v1/voice/speak", json={"text": "Hei"}) as response:
        next(response.iter_bytes())
    time.sleep(1.5)
    made = len(eleven.sent_at)
    time.sleep(0.5)
    assert len(eleven.sent_at) == made < 40  # nobody listens, so nothing more is made
    assert api.get("/v1/health").status_code == 200


def test_gary_own_tools_cannot_use_voice(api, eleven):
    switch_on(api, voice="abc")
    marked = {"x-gary-agent": "gary"}
    assert api.get("/v1/voice", headers=marked).status_code == 200
    assert api.post("/v1/voice/speak", json={"text": "hi"}, headers=marked).status_code == 403
    assert (
        api.post(
            "/v1/voice/transcribe", content=b"x", headers={**marked, "content-type": "audio/wav"}
        ).status_code
        == 403
    )
    assert eleven.requests == []


def test_unknown_voice_routes(api):
    assert api.get("/v1/voice/nothing").status_code == 404
    assert api.post("/v1/voice").status_code == 404
    assert api.get("/v1/voice/speak").status_code == 404
    assert api.put("/v1/voice/voices").status_code == 404


# spoken turns ----------------------------------------------------------------------------------


def notes(request) -> int:
    """How many blocks of the request's messages are the voice note."""
    return sum(
        1
        for m in request["messages"]
        if isinstance(m["content"], list)
        for b in m["content"]
        if b.get("type") == "text" and b["text"] == NOTE
    )


def test_a_spoken_turn_tells_the_model_for_that_turn_only(api, provider, tmp_path):
    (tmp_path / "a.txt").write_text("hello")
    provider.turns = [
        tool_turn(("t1", "read_file", {"path": str(tmp_path / "a.txt")})),
        text_turn("Det står hallo."),
        text_turn("Greit."),
        text_turn("Nei, det var tekst."),
    ]
    session_id = serve.new_session(api)

    spoken = serve.run_turn(api, session_id, "hva står i fila", voice=True)
    assert spoken[-1]["type"] == "stream_end"
    # both requests of the turn (before and after the tool ran) carry the note, once, on the
    # message the person spoke, after what they said
    first, second = provider.requests[:2]
    assert notes(first) == notes(second) == 1
    assert first["messages"][-1]["content"][-2:] == [
        {"type": "text", "text": NOTE},
        {"type": "text", "text": UNSURE},  # no language came with the words
    ]
    assert first["messages"][-1]["content"][0] == {"type": "text", "text": "hva står i fila"}
    spoken_message = next(m for m in second["messages"] if NOTE in str(m["content"]))
    assert spoken_message["role"] == "user"
    assert second["messages"][-1]["content"][0]["type"] == "tool_result"

    # what is stored is what was said and nothing else
    stored = api.get(f"/v1/sessions/{session_id}", params={"messages": 1}).json()["messages"]
    assert NOTE not in str(stored) and "Voice turn" not in str(stored)
    assert stored[0]["content"] == [{"type": "text", "text": "hva står i fila"}]

    # the next turn, typed, has no note anywhere, and the history never had it
    serve.run_turn(api, session_id, "takk")
    third = provider.requests[2]
    assert notes(third) == 0
    assert third["messages"][0]["content"] == [{"type": "text", "text": "hva står i fila"}]

    # a second spoken turn gets it on its own message, and on the first spoken message as that
    # turn sent it (so the prompt cache is read from one spoken turn to the next); the stored
    # message only says it was spoken
    serve.run_turn(api, session_id, "og nå?", voice=True)
    fourth = provider.requests[3]
    assert notes(fourth) == 2 and fourth["messages"][-1]["content"][-2]["text"] == NOTE
    assert fourth["messages"][0] == first["messages"][0]
    stored = api.get(f"/v1/sessions/{session_id}", params={"messages": 1}).json()["messages"]
    assert [m.get("meta", {}).get("voice") for m in stored if m["role"] == "user"] == [
        True,
        None,
        None,
        True,
    ]

    # the system prompt is the one the session started with, spoken or not
    assert len({r["system"] for r in provider.requests}) == 1


def test_the_note_asks_for_short_spoken_answers_in_the_language_spoken():
    for word in ("short spoken sentences", "language the user spoke", "markdown", "emoji", "links"):
        assert word in NOTE
    assert "—" not in NOTE and "–" not in NOTE


def test_a_spoken_turn_with_a_bad_flag_is_refused(api, provider):
    session_id = serve.new_session(api)
    for bad in ("yes", 1, "true", ["x"], None):
        body = {"text": "hei", "voice": bad}
        answer = api.post(f"/v1/sessions/{session_id}/turns", json=body)
        if bad is None:  # null is the same as leaving it out
            assert answer.status_code == 400
        else:
            assert answer.status_code == 400 and "voice" in answer.json()["error"]
    assert provider.requests == []


def test_the_remote_backend_sends_the_voice_flag_to_the_daemon(daemon, provider, home):
    provider.turns = [text_turn("Hei."), text_turn("Hei igjen.")]
    token = (home / TOKEN_FILE).read_text().strip()

    async def go():
        backend = RemoteBackend(load_config(), f"http://127.0.0.1:{daemon.port}", token)
        try:
            session = await backend.create_session(None, str(home))
            _ = [e async for e in backend.run_turn(session.id, "snakk", home, voice=True)]
            _ = [e async for e in backend.run_turn(session.id, "skriv", home)]
        finally:
            await backend.aclose()

    asyncio.run(go())
    assert notes(provider.requests[0]) == 1 and notes(provider.requests[1]) == 0


def test_the_local_backend_passes_the_voice_flag_to_the_agent(provider, home):
    home.mkdir(parents=True, exist_ok=True)
    provider.turns = [text_turn("Hei."), text_turn("Hei igjen.")]

    async def go():
        backend = LocalBackend(load_config(), can_ask=False)
        try:
            session = await backend.create_session(None, str(home))
            _ = [e async for e in backend.run_turn(session.id, "snakk", home, voice=True)]
            _ = [e async for e in backend.run_turn(session.id, "skriv", home)]
            return backend.store.messages(session.id)
        finally:
            backend.close()

    stored = asyncio.run(go())
    assert notes(provider.requests[0]) == 1 and notes(provider.requests[1]) == 0
    assert NOTE not in str(stored)


def test_the_note_is_added_to_a_copy_and_leaves_the_history_alone():
    from gary.agent.loop import spoken

    history = [
        {"role": "user", "content": [{"type": "text", "text": "one"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "two"}]},
        {"role": "user", "content": [{"type": "text", "text": "three"}]},
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "t", "name": "x", "input": {}}],
        },
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "r"}]},
    ]
    before = repr(history)
    out = spoken(history)
    assert repr(history) == before
    assert out[2]["content"] == [
        {"type": "text", "text": "three"},
        {"type": "text", "text": NOTE},
        {"type": "text", "text": UNSURE},
    ]
    assert [m for i, m in enumerate(out) if i != 2] == [m for i, m in enumerate(history) if i != 2]
    assert spoken([]) == [] and spoken(history[1:2]) == history[1:2]
    assert re.search(r"Voice turn", NOTE)


# voice, third round (API 29): the language reaches the voice --------------------------------------


def test_speak_passes_the_language_and_picks_a_voice_checked_in_it(api, eleven):
    eleven.norwegian_voice()
    switch_on(api)
    # heard in Norwegian: the voice checked in it, and the language enforced
    assert audio(api, "Hei der", language="no").status_code == 200
    asked = eleven.requests[-1]
    assert asked.path == "/v1/text-to-speech/voice03/stream"
    assert asked.json() == {
        "text": "Hei der",
        "model_id": "eleven_flash_v2_5",
        "language_code": "no",
    }
    # nothing heard: the first stock voice, and no language sent
    assert audio(api, "Hello").status_code == 200
    assert eleven.requests[-1].path == "/v1/text-to-speech/voice00/stream"
    assert "language_code" not in eleven.requests[-1].json()
    # the language he set wins over the one heard
    switch_on(api, language="en")
    audio(api, "Hello", language="no")
    assert eleven.requests[-1].json()["language_code"] == "en"
    # a model that takes no language code does not get one
    switch_on(api, language="", tts_model="eleven_multilingual_v2")
    audio(api, "Hei", language="no")
    assert "language_code" not in eleven.requests[-1].json()
    # a language that is not a code
    bad = audio(api, "Hei", language="norsk!")
    assert bad.status_code == 400 and "short code" in bad.json()["error"]


def test_the_voice_list_names_languages_and_the_default_for_one(api, eleven):
    eleven.norwegian_voice()
    switch_on(api)
    body = api.get("/v1/voice/voices").json()
    assert body["default"] == "voice00"
    assert body["voices"][-1]["languages"] == ["no", "en"]
    assert api.get("/v1/voice/voices", params={"language": "no"}).json()["default"] == "voice03"
    assert api.get("/v1/voice/voices", params={"language": "nor"}).json()["default"] == "voice03"


def test_the_speech_models_of_the_account(api, eleven):
    switch_on(api)
    body = api.get("/v1/voice/models").json()
    assert body["chosen"] == "eleven_flash_v2_5"
    assert body["models"] == [
        {
            "id": "eleven_flash_v2_5",
            "name": "Eleven Flash v2.5",
            "languages": ["en", "no"],
            "description": "Ultra-fast model optimized for real-time use",
            "most_chars": 40000,
        },
        {"id": "eleven_multilingual_v2", "name": "Eleven Multilingual v2", "languages": ["en"]},
    ]
    api.get("/v1/voice/models")
    assert sum(r.path == "/v1/models" for r in eleven.requests) == 1  # kept 10 minutes
    switch_on(api, tts_model="eleven_multilingual_v2")
    assert api.get("/v1/voice/models").json()["chosen"] == "eleven_multilingual_v2"


def test_the_trace_route_keeps_events_without_words_and_can_be_off(api, home):
    sent = {
        "id": "trace-0001",
        "client": "web",
        "events": [{"t": 1, "kind": "phase", "to": "listening", "text": "hei"}],
    }
    assert api.post("/v1/voice/trace", json=sent).json() == {"kept": 1, "dropped": 0}
    kept = (home / "cache/voice-traces/trace-0001.jsonl").read_text()
    assert "listening" in kept and "hei" not in kept
    assert api.get("/v1/voice/traces").json()["traces"][0]["id"] == "trace-0001"
    assert api.post("/v1/voice/trace", json={"id": "x"}).status_code == 400
    refused = api.post("/v1/voice/trace", json=sent, headers={"x-gary-agent": "1"})
    assert refused.status_code == 403
    assert (
        api.patch("/v1/config", json={"voice": {"trace": False}}).json()["voice"]["trace"] is False
    )
    off = api.post("/v1/voice/trace", json=sent).json()
    assert off == {"kept": 0, "dropped": 0, "off": True}
    assert kept == (home / "cache/voice-traces/trace-0001.jsonl").read_text()


def test_a_spoken_turn_takes_the_language_it_was_heard_in(api, provider):
    session = api.post("/v1/sessions", json={}).json()["id"]
    provider.turns = [text_turn("Hei!")]
    with api.stream(
        "POST",
        f"/v1/sessions/{session}/turns",
        json={"text": "Hallo?", "voice": True, "language": "nor"},
    ) as r:
        assert r.status_code == 200
        list(r.iter_lines())
    assert "[The user spoke Norwegian. Answer in Norwegian.]" in str(provider.requests[-1])
    stored = api.get(f"/v1/sessions/{session}?messages=1").json()["messages"][0]
    assert stored["meta"] == {"voice": True, "language": "no"}
    bad = api.post(
        f"/v1/sessions/{session}/turns", json={"text": "x", "voice": True, "language": 5}
    )
    assert bad.status_code == 400
