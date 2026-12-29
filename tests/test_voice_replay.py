"""scripts/voice_replay.py: kept clips replayed through the end-of-speech detector and through
speech to text (the fake ElevenLabs here)."""

from __future__ import annotations

import json
import math
import random
import sys
import wave
from array import array
from pathlib import Path

import pytest

from gary.voice.terms import OWN
from tests.fake_elevenlabs import KEY, FakeElevenLabs
from tests.test_ios_fake_daemon import free_port

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import voice_replay  # noqa: E402

RATE = 16_000


def clip(path: Path, parts: list[tuple[str, float, float]]) -> None:
    """A 16 kHz WAV of ("room" | "talk", seconds, level) parts: a hiss, or syllables of a tone."""
    rnd = random.Random(3)
    out = array("h")
    for kind, seconds, level in parts:
        for i in range(int(seconds * RATE)):
            t = i / RATE
            if kind == "talk":
                on = (t % 0.24) < 0.18  # syllables with short dips
                value = level * math.sin(2 * math.pi * 140 * t) * (1 if on else 0.1)
            else:
                value = level * (rnd.random() - 0.5) * 2
            out.append(int(max(-1, min(1, value)) * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(out.tobytes())


@pytest.fixture
def folder(tmp_path):
    kept = tmp_path / "voice-clips"
    kept.mkdir()
    # the trace's last message: he talks, and the room stays 20 dB louder after him
    clip(
        kept / "20261214-210000-000001.wav",
        [("room", 0.6, 0.001), ("talk", 2.0, 0.3), ("room", 3.0, 0.01)],
    )
    meta = {"heard": "Hva er været i Haugesund?", "model": "scribe_v3", "language_asked": "no",
            "trace": "trace-0001"}  # fmt: skip
    (kept / "20261214-210000-000001.json").write_text(json.dumps(meta), encoding="utf-8")
    # a clip with nothing said in it, and no record next to it
    clip(kept / "20261214-210001-000001.wav", [("room", 2.0, 0.001)])
    return kept


def test_the_detector_says_where_each_message_starts_and_ends(folder, capsys):
    assert voice_replay.main([str(folder), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    talk, quiet = rows
    assert talk["clip"].endswith("000001.wav") and talk["trace"] == "trace-0001"
    assert talk["kept_as"] == "Hva er været i Haugesund?" and talk["kept_model"] == "scribe_v3"
    kinds = [e["event"] for e in talk["events"]]
    assert kinds == ["start", "end"] and not talk["still_hearing"]
    start, end = (e["ms"] for e in talk["events"])
    assert 600 <= start <= 900
    # he stopped at 2.6 s: the message ends about a second later, though the room stayed louder
    assert 2600 + 1000 <= end <= 2600 + 2300
    assert quiet["events"] == [] and quiet["kept_as"] is None
    assert "heard" not in talk  # no models asked, no credits spent


def test_each_model_hears_each_clip_with_the_key_terms(folder, capsys, monkeypatch, tmp_path):
    fake = FakeElevenLabs(free_port()).start()
    try:
        monkeypatch.setenv("GARY_VOICE_ELEVENLABS_URL", fake.url)
        monkeypatch.setenv("ELEVENLABS_API_KEY", KEY)
        fake.transcripts = ["Hva er været i Haugesund nå?", "Kva er vêret?", "", ""]
        home = tmp_path / "home"
        home.mkdir()
        (home / "config.toml").write_text('[voice]\nkey_terms = ["Haugesund"]\n', encoding="utf-8")
        argv = [str(folder), "--models", "scribe_v2,scribe_v3", "--home", str(home)]
        assert voice_replay.main(argv) == 0
        out = capsys.readouterr().out
        assert "key terms: Haugesund, Gary" in out
        assert "scribe_v2: 'Hva er været i Haugesund nå?'" in out
        assert "scribe_v3: 'Kva er vêret?'" in out
        assert "heard then (scribe_v3): 'Hva er været i Haugesund?'" in out
        assert [u["model_id"] for u in fake.uploads] == ["scribe_v2", "scribe_v3"] * 2
        assert all(u["keyterms"] == ["Haugesund", "Gary", *OWN] for u in fake.uploads)
        # the clip's own language is asked for; the other clip has none
        assert fake.uploads[0]["language_code"] == "no" and "language_code" not in fake.uploads[2]
    finally:
        fake.stop()


def test_a_folder_that_is_not_there_says_so(tmp_path):
    with pytest.raises(SystemExit, match="no folder"):
        voice_replay.main([str(tmp_path / "nothing")])
