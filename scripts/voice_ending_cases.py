"""Write the end-of-speech detector's shared cases: ``tests/voice_ending_cases.json`` (read by
pytest and Vitest) and ``apps/ios/GaryTests/VoiceEndCases.swift`` (the same JSON, for the Swift
tests). Each case is a room and a voice as levels, one per 20 ms frame, with the events the
detector gives (from gary/voice/ending.py) and what must hold for it: when he stopped talking,
and how soon after that the message must have ended.

The cases come from the phone's trace of voice round four (docs/PROMPT-themes-voice.md): a faint
sound, a sentence that starts while the one before is being sent, a room that gets louder and
stays so, a pause mid-sentence, music under speech, a steady noise that starts mid-sentence, the
phone's gain rising after he stops.

    .venv/bin/python scripts/voice_ending_cases.py          # write both files
    .venv/bin/python scripts/voice_ending_cases.py --check  # fail when they are out of date
"""

from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gary.voice.ending import ENDING, EndOfSpeech  # noqa: E402

FRAME = 20
JSON_PATH = ROOT / "tests" / "voice_ending_cases.json"
SWIFT_PATH = ROOT / "apps" / "ios" / "GaryTests" / "VoiceEndCases.swift"
ROOM = -62.0  # the trace's floor


def _add(a: float, b: float) -> float:
    """Two sounds together (their powers add)."""
    return 10 * math.log10(10 ** (a / 10) + 10 ** (b / 10))


def mix(*tracks: list[float]) -> list[float]:
    n = max(len(t) for t in tracks)
    out = []
    for i in range(n):
        level = -100.0
        for track in tracks:
            if i < len(track):
                level = _add(level, track[i])
        out.append(level)
    return out


def quiet(ms: float) -> list[float]:
    return [-100.0] * round(ms / FRAME)


def speech(ms: float, rnd: random.Random, loud: float = -20.0) -> list[float]:
    """Syllables (120 to 260 ms, each a little louder or softer) with short gaps and now and then
    a longer one, ending on a syllable."""
    out: list[float] = []
    while True:
        frames = max(1, round(rnd.uniform(120, 260) / FRAME))
        peak = loud + rnd.uniform(-5, 3)
        for i in range(frames):
            env = math.sin(math.pi * (i + 0.5) / frames) ** 0.7
            out.append(peak + 20 * math.log10(max(env, 1e-3)))
        if len(out) * FRAME >= ms:
            return out
        gap = rnd.uniform(150, 300) if rnd.random() < 0.25 else rnd.uniform(30, 80)
        out += quiet(max(FRAME, gap))


def noise(ms: float, level: float, rnd: random.Random, jitter: float = 1.0) -> list[float]:
    return [level + rnd.gauss(0, jitter) for _ in range(round(ms / FRAME))]


def music(ms: float, level: float, rnd: random.Random) -> list[float]:
    """A beat every half second over a steady bed."""
    return [
        level + 7 * math.exp(-((i * FRAME) % 500) / 90) + rnd.gauss(0, 2.5)
        for i in range(round(ms / FRAME))
    ]


def ramp(ms: float, start: float, end: float, rnd: random.Random) -> list[float]:
    n = round(ms / FRAME)
    return [start + (end - start) * i / max(1, n - 1) + rnd.gauss(0, 1) for i in range(n)]


def at(ms: float, track: list[float]) -> list[float]:
    """``track`` starting ``ms`` in."""
    return quiet(ms) + track


def cases() -> list[dict]:
    out = []

    def case(name: str, what: str, frames: list[float], stops: list[float], most: float) -> None:
        """``stops``: when he stopped talking, once per message he said (ms); ``most``: how long
        after each stop its message must have ended, at most."""
        out.append(
            {
                "name": name,
                "what": what,
                "stops": [round(s) for s in stops],
                "most_after": most,
                "frames": [round(f, 1) for f in frames],
            }
        )

    rnd = random.Random(17)
    faint = noise(400, -44.5, rnd, 2)
    case(
        "faint sound",
        "the trace at 12116: a faint sound 16 dB over the room is a message of its own",
        mix(noise(4000, ROOM, rnd), at(1200, faint)),
        [1600],
        1200,
    )
    rnd = random.Random(18)
    words = speech(3000, rnd, -16)
    case(
        "sentence while sending",
        "the trace at 14497: his sentence starts while the faint sound before it is still being"
        " sent, and is a message too",
        mix(noise(9000, ROOM, rnd), at(1200, noise(400, -44.5, rnd, 2)), at(2700, words)),
        [1600, 2700 + len(words) * FRAME],
        1200,
    )
    rnd = random.Random(19)
    words = speech(3000, rnd)
    stop = 1000 + len(words) * FRAME
    case(
        "room louder after",
        "the room 30 dB louder than when the microphone opened, from his last word on, for good",
        mix(noise(stop, ROOM, rnd) + noise(7000, ROOM + 30, rnd), at(1000, words)),
        [stop],
        2200,
    )
    rnd = random.Random(20)
    words = speech(4000, rnd)
    case(
        "steady noise mid-sentence",
        "a fan 22 dB over the room starts in the middle of a sentence and stays",
        mix(noise(2500, ROOM, rnd) + noise(8000, ROOM + 22, rnd), at(1000, words)),
        [1000 + len(words) * FRAME],
        1200,
    )
    rnd = random.Random(21)
    words = speech(3000, rnd)
    stop = 1000 + len(words) * FRAME
    case(
        "gain rising after",
        "the phone's gain rises after he stops: the room 25 dB louder over two seconds",
        mix(
            noise(stop, ROOM, rnd) + ramp(2000, ROOM, ROOM + 25, rnd) + noise(5000, ROOM + 25, rnd),
            at(1000, words),
        ),
        [stop],
        1200,
    )
    rnd = random.Random(22)
    first, second = speech(1500, rnd), speech(1200, rnd)
    case(
        "pause mid-sentence",
        "a 700 ms pause between two sentences does not end the message",
        mix(noise(7000, ROOM, rnd), at(1000, first + quiet(700) + second)),
        [1000 + (len(first) + len(second)) * FRAME + 700],
        1200,
    )
    rnd = random.Random(23)
    words = speech(3000, rnd, -16)
    case(
        "music under speech",
        "music with a beat 20 dB under his voice, before, during and after he talks",
        mix(noise(9000, ROOM, rnd), at(1000, music(8000, -42, rnd)), at(2000, words)),
        [2000 + len(words) * FRAME],
        1300,
    )
    rnd = random.Random(24)
    words = speech(3500, rnd, -14)
    case(
        "loud room throughout",
        "he talks in a room 30 dB louder than when the microphone opened",
        mix(noise(800, ROOM, rnd) + noise(8000, ROOM + 30, rnd), at(2500, words)),
        [2500 + len(words) * FRAME],
        1200,
    )
    rnd = random.Random(25)
    words = speech(3000, rnd, -14)
    stop = 800 + len(words) * FRAME
    case(
        "never stopped hearing",
        "the trace at 34719: loud speech, then the room stays 14 dB over the floor the microphone"
        " learnt, with a hum; it ended only when he gave up",
        mix(noise(stop, ROOM, rnd) + noise(6000, -48, rnd, 2), at(800, words)),
        [stop],
        1200,
    )
    for c in out:
        detector = EndOfSpeech()
        events = []
        for i, level in enumerate(c["frames"]):
            event = detector.feed(level, FRAME)
            if event:
                events.append([event, (i + 1) * FRAME])
        c["events"] = events
        ends = [when for kind, when in events if kind == "end"]
        if len(ends) != len(c["stops"]):
            raise SystemExit(f"{c['name']}: {events} for stops {c['stops']}")
        for stop, end in zip(c["stops"], ends, strict=True):
            if not stop <= end <= stop + c["most_after"]:
                raise SystemExit(f"{c['name']}: ended at {end}, he stopped at {stop}")
    return out


def render() -> tuple[str, str]:
    body = {
        "frame_ms": FRAME,
        "ending": {k: v for k, v in vars(ENDING).items()},
        "cases": cases(),
    }
    text = json.dumps(body, separators=(",", ":"), ensure_ascii=False) + "\n"
    swift = (
        "// Written by scripts/voice_ending_cases.py from tests/voice_ending_cases.json:\n"
        "// do not edit.\n"
        "// The end-of-speech detector's shared cases (the desktop's, the phone's and the replay\n"
        "// script's detectors must give the same events for each).\n\n"
        f'let voiceEndCasesJSON = #"""\n{text}"""#\n'
    )
    return text, swift


def main() -> None:
    text, swift = render()
    if "--check" in sys.argv:
        stale = [
            p
            for p, want in ((JSON_PATH, text), (SWIFT_PATH, swift))
            if not p.exists() or p.read_text(encoding="utf-8") != want
        ]
        if stale:
            raise SystemExit("out of date: " + ", ".join(str(p) for p in stale))
        return
    JSON_PATH.write_text(text, encoding="utf-8")
    SWIFT_PATH.write_text(swift, encoding="utf-8")
    print(f"{len(json.loads(text)['cases'])} cases -> {JSON_PATH.name}, {SWIFT_PATH.name}")


if __name__ == "__main__":
    main()
