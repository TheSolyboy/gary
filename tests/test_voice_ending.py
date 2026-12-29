"""The end-of-speech detector's Python port (gary/voice/ending.py) against the cases the desktop
and the phone share (tests/voice_ending_cases.json), and the fault of voice round four it fixes.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from gary.voice.ending import ENDING, EndOfSpeech

ROOT = Path(__file__).resolve().parent.parent


def test_the_python_detector_gives_the_shared_cases_events():
    shared = json.loads((ROOT / "tests" / "voice_ending_cases.json").read_text())
    assert shared["ending"] == vars(ENDING)
    assert len(shared["cases"]) >= 9
    for case in shared["cases"]:
        detector = EndOfSpeech()
        events = []
        for i, level in enumerate(case["frames"]):
            event = detector.feed(level, shared["frame_ms"])
            if event:
                events.append([event, (i + 1) * shared["frame_ms"]])
        assert events == case["events"], case["name"]
        ends = [at for kind, at in events if kind == "end"]
        assert len(ends) == len(case["stops"]), case["name"]
        for stop, end in zip(case["stops"], ends, strict=True):
            assert stop <= end <= stop + case["most_after"], case["name"]


def test_the_shared_cases_and_their_swift_copy_are_up_to_date():
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "voice_ending_cases.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_room_that_gets_louder_after_him_ends_the_message_the_old_rule_did_not():
    """The trace at 34719, reproduced against the old rule (the floor only followed quiet frames):
    it never ended. The new one ends it about a second after his last word."""
    rule = {"room_ms": 1e9, "steady_ms": 1e9, "voice_range_db": 200, "burst_ms": 0}
    old = EndOfSpeech(type(ENDING)(floor_max_db=-28, **rule))
    new = EndOfSpeech()
    words = [-14.0 if i % 12 < 9 else -30.0 for i in range(99)] + [-14.0]  # syllables
    frames = [-62.0] * 40 + words + [-48.0] * 150
    found = {}
    for name, detector in (("old", old), ("new", new)):
        found[name] = [
            (event, (i + 1) * 20)
            for i, level in enumerate(frames)
            if (event := detector.feed(level, 20))
        ]
    assert found["old"] == [("start", 920)]
    assert found["new"] == [("start", 920), ("end", 2800 + 1100)]


def _events(case, frame_ms, told):
    detector, events = EndOfSpeech(), []
    for i, (level, speech) in enumerate(zip(case["levels"], case["speech"], strict=True)):
        event = detector.feed(level, frame_ms, speech if told else None)
        if event:
            events.append([event, (i + 1) * frame_ms])
    return events


def test_told_what_is_speech_every_noise_of_a_car_gives_one_message_that_ends_soon():
    """Fan, engine and road as loud as he is or nearly (scripts/voice_noise_bench.py writes them):
    one message, over within 1.7 s of his last word. By the level alone, as it was, most are never
    heard or never end."""
    shared = json.loads((ROOT / "tests" / "voice_speech_cases.json").read_text())
    assert len(shared["cases"]) >= 9
    missed = 0
    for case in shared["cases"]:
        events = _events(case, shared["frame_ms"], told=True)
        assert events == case["events"], case["name"]
        assert [kind for kind, _ in events] == ["start", "end"], case["name"]
        assert 0 < events[1][1] - case["stop"] < 1700, case["name"]
        before = _events(case, shared["frame_ms"], told=False)
        missed += not (
            [kind for kind, _ in before] == ["start", "end"]
            and 0 < before[1][1] - case["stop"] < 1700
        )
    assert missed >= 5


def test_the_swift_copy_of_the_speech_cases_is_the_same():
    text = (ROOT / "tests" / "voice_speech_cases.json").read_text()
    swift = (ROOT / "apps" / "ios" / "GaryTests" / "VoiceSpeechCases.swift").read_text()
    assert f'#"""\n{text}"""#' in swift


def test_a_microphone_that_opens_with_silence_starts_nothing_when_told():
    """The trace in the car: the microphone gave digital silence at first, so the floor fell to
    its lowest and the room itself was taken for a message."""
    frames = [-100.0] * 15 + [-50.0, -47.0] * 60
    assert _starts(frames, None)
    assert not _starts(frames, 0.05)


def _starts(frames, speech):
    detector = EndOfSpeech()
    return any(detector.feed(db, 30, speech) == "start" for db in frames)
