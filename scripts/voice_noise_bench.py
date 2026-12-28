"""How well voice mode hears in a car: Norwegian speech mixed with fan, engine and road noise at
fixed levels, through the detector that goes by the level alone and the one that knows speech.

    python scripts/voice_noise_bench.py <folder> [--clips <out>] [--fixture] [--json]

``<folder>`` is where the sources are (they are not in the repo; nobody's own recordings are used):

    fleurs_test.tar.gz, fleurs_test.tsv    google/fleurs nb_no, test (CC BY 4.0), people reading
    no_NO-talesyntese-medium.onnx[.json]   rhasspy/piper-voices (CC0 data), says the sentences below
    TCAR/ch01.wav                          DEMAND (CC BY-SA 3.0), inside a car on the road

    https://huggingface.co/datasets/google/fleurs/resolve/main/data/nb_no/
    https://huggingface.co/rhasspy/piper-voices/tree/main/no/no_NO/talesyntese/medium
    https://zenodo.org/records/1227121

The fan and the idling engine are made here from a fixed seed. Speech is as loud as the car's
microphone gave it on a real drive (-43 dB while talking); the noise is set against it over 100 to
7000 Hz. Each sound: 3 s of the room, the sentence, 8 s of the room.

Prints for each noise and level how often a message was found, ended by itself, and was cut in the
middle, and how long after the last word it ended. ``--clips`` writes the sentences with their
noise as WAV, with ``clips.json`` (what is said in each), for a speech to text comparison. "Sent
in half" is a message that went before he had said the rest: what he says while his first words are
turned into text goes with them, and half a sentence now waits a moment more.
``--fixture`` writes what the tests carry: tests/voice_speech_cases.json and its Swift copy.
Needs numpy, scipy, soundfile and piper-tts.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sys
import tarfile
import wave
from pathlib import Path

import numpy as np
import soundfile
from scipy import signal

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from voice_sense import CHUNK, RATE, SpeechSense, load  # noqa: E402

from gary.voice.ending import EndOfSpeech, db_of  # noqa: E402

SPOKEN = -43.0  # dB while talking, as the car's microphone gave it
ROOM = -60.0  # dB of the parked car with the fan off
BEFORE, AFTER = 3.0, 8.0  # seconds of the room around a sentence
PEOPLE = 12  # sentences from FLEURS
SENTENCES = [
    "Gary, kan du sjekke om Hageboka er oppe akkurat nå?",
    "Hva er CPU-loaden på serveren?",
    "Kan du lage en subagent som finner den billigste knappen i nærheten?",
    "Sjekk om det siste bygget av Truckline ligger i TestFlight.",
    "Hvor mange brukere har StatBoard i dag?",
    "Bruker du Grok eller Claude nå?",
    "Nå har jeg deg på CarPlay, og jeg skal bare teste hvordan det funker.",
    "Er lyset på rommet mitt på?",
    "Legg det inn som en oppgave i Todoist.",
    "Start en ny deploy i Coolify og si fra når den er ferdig.",
]
# said with a pause to think in the middle, this many seconds long
THOUGHTS = [
    ("Så for eksempel, kan du bare sjekke", 1.3, "CPU-loaden på serveren akkurat nå?"),
    ("Jeg lurer på om vi skal", 1.6, "vente med å slippe den nye versjonen."),
    ("Kan du finne en butikk som", 0.9, "har åpent etter klokka åtte?"),
    ("Si til Quiff at", 1.5, "jeg er hjemme om en halvtime."),
    ("Jeg tenkte at vi kunne", 2.4, "se på Truckline i kveld."),
    ("Kan du legge inn", 2.2, "at jeg må ringe tannlegen på mandag?"),
]
LEVELS = [15, 10, 5, 0]  # dB the voice is over the noise
HEARING = 0.8  # seconds speech to text took on a real drive (median of 0.7 to 1.2)
GRACE = 1.0  # VoicePause.graceMs: what half a sentence waits after its words are back


def band(x: np.ndarray, low: float = 100, high: float = 7000) -> np.ndarray:
    return signal.sosfilt(signal.butter(2, [low, high], "band", fs=RATE, output="sos"), x)


def level(x: np.ndarray) -> float:
    return 20 * math.log10(math.sqrt(float(np.mean(x**2))) + 1e-9)


def spoken_level(x: np.ndarray) -> float:
    """dB of the parts where something is said."""
    frames = x[: len(x) // 320 * 320].reshape(-1, 320)
    power = np.mean(frames**2, axis=1)
    return 10 * math.log10(float(np.mean(power[power > power.max() / 1000])))


def trim(x: np.ndarray) -> np.ndarray:
    """From the first to the last of what is said."""
    frames = x[: len(x) // 160 * 160].reshape(-1, 160)
    loud = np.nonzero(np.mean(frames**2, axis=1) > np.max(np.mean(frames**2, axis=1)) / 2000)[0]
    return x[loud[0] * 160 : (loud[-1] + 1) * 160]


def scaled(x: np.ndarray, now: float, want: float) -> np.ndarray:
    return x * 10 ** ((want - now) / 20)


def people(folder: Path) -> list[tuple[str, np.ndarray]]:
    """The first short sentence of each of the first FLEURS lines, 3 to 8 seconds long."""
    rows = [
        line.split("\t")
        for line in (folder / "fleurs_test.tsv").read_text(encoding="utf-8").splitlines()
    ]
    picked: dict[str, str] = {}
    seen: set[str] = set()
    for row in rows:
        seconds = int(row[5]) / RATE
        if 4 <= seconds <= 9 and row[0] not in seen and not any(c.isdigit() for c in row[2]):
            seen.add(row[0])
            picked[row[1]] = row[2]
        if len(picked) == PEOPLE:
            break
    out = {}
    with tarfile.open(folder / "fleurs_test.tar.gz") as tar:
        for entry in tar:
            name = entry.name.rsplit("/", 1)[-1]
            if name in picked:
                sound, _ = soundfile.read(io.BytesIO(tar.extractfile(entry).read()))
                out[name] = trim(band(sound))
    return [(picked[name], out[name]) for name in picked]


class Voice:
    def __init__(self, folder: Path) -> None:
        from piper import PiperVoice

        self.piper = PiperVoice.load(folder / "no_NO-talesyntese-medium.onnx")

    def say(self, text: str) -> np.ndarray:
        from piper import SynthesisConfig

        raw = io.BytesIO()
        # no chance in it: the same sound every time
        with wave.open(raw, "wb") as w:
            self.piper.synthesize_wav(
                text, w, syn_config=SynthesisConfig(noise_scale=0.0, noise_w_scale=0.0)
            )
        raw.seek(0)
        sound, rate = soundfile.read(raw)
        return trim(signal.resample_poly(sound, RATE, rate))


def fan(n: int, rnd: np.random.Generator) -> np.ndarray:
    """Air from the vents: a broad hiss falling with the pitch, gusts, and the blades' hum."""
    freq = np.fft.rfftfreq(n, 1 / RATE)
    shape = 1 / np.maximum(freq, 60) ** 0.6
    air = np.fft.irfft(np.fft.rfft(rnd.standard_normal(n)) * shape, n)
    slow = signal.sosfilt(signal.butter(2, 3, fs=RATE, output="sos"), rnd.standard_normal(n))
    air = air / air.std() * (1 + 0.35 * slow / slow.std()).clip(0.3)
    rumble = signal.sosfilt(
        signal.butter(2, [60, 180], "band", fs=RATE, output="sos"), rnd.standard_normal(n)
    )
    t = np.arange(n) / RATE
    return air + 0.9 * rumble / rumble.std() + 0.25 * np.sin(2 * np.pi * 172 * t)


def engine(n: int, rnd: np.random.Generator) -> np.ndarray:
    """An engine that pulls and lets go: the firing and its overtones, over some air."""
    t = np.arange(n) / RATE
    turns = 48 + 14 * np.sin(2 * np.pi * 0.11 * t) + 3 * np.sin(2 * np.pi * 0.7 * t)
    phase = 2 * np.pi * np.cumsum(turns) / RATE
    sound = sum(np.sin(k * phase + k) / k**0.8 for k in range(1, 16))
    beat = 1 + 0.4 * np.sin(phase / 2)
    return sound * beat + 0.5 * fan(n, rnd)


def noises(folder: Path, n: int, rnd: np.random.Generator) -> dict[str, np.ndarray]:
    road, _ = soundfile.read(folder / "TCAR" / "ch01.wav")
    at = int(rnd.integers(0, len(road) - n))
    return {"fan": fan(n, rnd), "engine": engine(n, rnd), "road": road[at : at + n]}


def by_level(sound: np.ndarray) -> list[tuple[str, float]]:
    """The detector as the app ran it: the newest 21 ms, looked at every 30 ms."""
    detector, out = EndOfSpeech(), []
    window, step = 341, 480
    for at in range(window, len(sound), step):
        event = detector.feed(db_of(math.sqrt(float(np.mean(sound[at - window : at] ** 2)))), 30)
        if event:
            out.append((event, at / RATE))
    return out


def by_speech(sound: np.ndarray, probs: list[float]) -> list[tuple[str, float]]:
    detector, out = EndOfSpeech(), []
    for i, prob in enumerate(probs):
        part = sound[i * CHUNK : (i + 1) * CHUNK]
        event = detector.feed(db_of(math.sqrt(float(np.mean(part**2)))), 32, prob)
        if event:
            out.append((event, (i + 1) * CHUNK / RATE))
    return out


def judge(events: list[tuple[str, float]], start: float, stop: float) -> dict[str, float | bool]:
    """What the events mean for a sentence said from ``start`` to ``stop`` (seconds)."""
    ends = [at for kind, at in events if kind in ("end", "drop")]
    starts = [at for kind, at in events if kind == "start"]
    before = [at for at in ends if start < at <= stop]
    after = [at for at in ends if at > stop]
    hearing = False  # a message was open as he stopped
    for kind, at in events:
        if at > stop:
            break
        hearing = kind == "start"
    ended = hearing and bool(after)
    return {
        "heard": any(start - 0.2 <= at <= stop for at in starts) or hearing,
        "ended": ended,
        "after": after[0] - stop if ended else math.nan,
        "cuts": len(before),
        "ends": before,
        "starts": starts,
        "false_starts": sum(1 for at in starts if at < start - 0.2 or at > stop + 0.2),
    }


def in_half(got: dict, grace: float) -> bool:
    """A message went while he was thinking: he spoke again only after its words were back."""
    for end in got["ends"]:
        again = min((at for at in got["starts"] if at > end), default=math.inf)
        if again > end + HEARING + grace:
            return True
    return False


def sounds(folder: Path) -> list[dict]:
    """Every sentence with every noise at every level."""
    voice = Voice(folder)
    said = [("people", text, sound, 0.0) for text, sound in people(folder)]
    said += [("gary", text, voice.say(text), 0.0) for text in SENTENCES]
    for first, pause, second in THOUGHTS:
        quiet = np.zeros(int(pause * RATE))
        sound = np.concatenate([voice.say(first), quiet, voice.say(second)])
        said.append(("pause", f"{first} {second}", sound, pause))
    out = []
    for i, (kind, text, speech, pause) in enumerate(said):
        rnd = np.random.default_rng(1000 + i)
        speech = scaled(speech, spoken_level(speech), SPOKEN)
        whole = np.concatenate([np.zeros(int(BEFORE * RATE)), speech, np.zeros(int(AFTER * RATE))])
        room = band(rnd.standard_normal(len(whole)))
        room = scaled(room, level(room), ROOM)
        row = {
            "n": i, "kind": kind, "text": text, "pause": pause,
            "start": BEFORE, "stop": BEFORE + len(speech) / RATE, "rises": False,
        }  # fmt: skip
        out.append({**row, "noise": "none", "over": None, "sound": whole + room})
        for name, noise in noises(folder, len(whole), rnd).items():
            noise = signal.sosfilt(signal.butter(2, 70, "high", fs=RATE, output="sos"), noise)
            loud = level(band(noise)[RATE // 2 :])
            for over in LEVELS:
                mixed = whole + room + scaled(noise, loud, SPOKEN - over)
                out.append({**row, "noise": name, "over": over, "sound": mixed})
                if kind != "pause" and over in (10, 5):
                    # he turns the fan up, or drives off, while he talks
                    half = int((BEFORE + len(speech) / RATE / 2) * RATE)
                    comes = np.clip((np.arange(len(whole)) - half) / RATE, 0, 1)
                    mixed = whole + room + scaled(noise, loud, SPOKEN - over) * comes
                    out.append({**row, "noise": name, "over": over, "rises": True, "sound": mixed})
    return out


def measure(made: list[dict]) -> list[dict]:
    sense = SpeechSense(load())
    rows = []
    for one in made:
        sense.reset()
        sound = one["sound"]
        probs = sense.all(sound)
        row = {k: v for k, v in one.items() if k != "sound"}
        row["level"] = judge(by_level(sound), one["start"], one["stop"])
        row["speech"] = judge(by_speech(sound, probs), one["start"], one["stop"])
        rows.append(row)
    return rows


def line(name: str, rows: list[dict], which: str) -> str:
    halves = sum(in_half(r[which], GRACE if which == "speech" else 0) for r in rows)
    got = [r[which] for r in rows]
    after = sorted(g["after"] for g in got if g["ended"])
    middle = f"{after[len(after) // 2]:.2f} s" if after else "-"
    worst = f"{after[-1]:.2f} s" if after else "-"
    return (
        f"{name:<14}{which:<8}{sum(g['heard'] for g in got):>3}/{len(got):<3} heard "
        f"{sum(g['ended'] for g in got):>3}/{len(got):<3} ended  median {middle:>7}"
        f" worst {worst:>7}"
        f"  cut {sum(1 for g in got if g['cuts']):>3}  sent in half {halves:>3}"
        f"  false starts {sum(g['false_starts'] for g in got):>3}"
    )


def report(rows: list[dict]) -> str:
    out = []
    for title, kinds in (("sentences", ("people", "gary")), ("a pause to think", ("pause",))):
        out.append(f"\n{title}")
        mine = [r for r in rows if r["kind"] in kinds and not r["rises"]]
        for noise in ("none", "fan", "engine", "road"):
            for over in [None] if noise == "none" else LEVELS:
                part = [r for r in mine if r["noise"] == noise and r["over"] == over]
                name = noise if over is None else f"{noise} {over} dB"
                out += [line(name, part, "level"), line(name, part, "speech")]
        noisy = [r for r in mine if r["noise"] != "none"]
        out += [line("all noise", noisy, "level"), line("all noise", noisy, "speech")]
    out.append("\nthe noise comes while he talks")
    for noise in ("fan", "engine", "road"):
        for over in (10, 5):
            part = [r for r in rows if r["rises"] and r["noise"] == noise and r["over"] == over]
            out += [line(f"{noise} {over} dB", part, w) for w in ("level", "speech")]
    part = [r for r in rows if r["rises"]]
    out += [line("all", part, w) for w in ("level", "speech")]
    return "\n".join(out)


def write_fixture(made: list[dict]) -> None:
    """What the tests carry: levels and probabilities of a few sounds with the events they must
    give, and two sounds (the made voice and the made noise only) with their probabilities."""
    sense = SpeechSense(load())

    def find(text: str, noise: str, over: int | None, rises: bool = False) -> dict:
        return next(
            m for m in made
            if m["text"].startswith(text)
            and (m["noise"], m["over"], m["rises"]) == (noise, over, rises)
        )  # fmt: skip

    lamp, person = "Er lyset", made[0]["text"]
    picks = [
        ("fan nearly as loud as he is", find(lamp, "fan", 5)),
        ("fan as loud as he is", find("Hva er CPU", "fan", 0)),
        ("engine", find("Bruker du", "engine", 5)),
        ("road", find(person, "road", 5)),
        ("road as loud as he is", find(person, "road", 0)),
        ("he drives off while he talks", find("Legg det inn", "road", 5, True)),
        ("he turns the fan up while he talks", find("Hvor mange", "fan", 5, True)),
        ("a pause to think", find("Kan du finne en butikk", "fan", 10)),
        ("quiet", find(lamp, "none", None)),
    ]
    cases = []
    for name, one in picks:
        sense.reset()
        sound = one["sound"][: int((one["stop"] + 3) * RATE)]
        probs = [round(p, 3) for p in sense.all(sound)]
        levels = [
            round(db_of(math.sqrt(float(np.mean(sound[i * CHUNK : (i + 1) * CHUNK] ** 2)))), 1)
            for i in range(len(probs))
        ]
        detector, events = EndOfSpeech(), []
        for i, (db, prob) in enumerate(zip(levels, probs, strict=True)):
            if event := detector.feed(db, 32, prob):
                events.append([event, (i + 1) * 32])
        if [e for e, _ in events] != ["start", "end"]:
            raise SystemExit(f"{name}: {events}")
        cases.append(
            {
                "name": name, "start": round(one["start"] * 1000),
                "stop": round(one["stop"] * 1000),
                "levels": levels, "speech": probs, "events": events,
            }
        )  # fmt: skip
    text = json.dumps({"frame_ms": 32, "cases": cases}, separators=(",", ":")) + "\n"
    (ROOT / "tests" / "voice_speech_cases.json").write_text(text, encoding="utf-8")
    tests = ROOT / "apps" / "ios" / "GaryTests"
    (tests / "VoiceSpeechCases.swift").write_text(
        "// Written by scripts/voice_noise_bench.py from tests/voice_speech_cases.json:\n"
        "// do not edit.\n\n"
        f'let voiceSpeechCasesJSON = #"""\n{text}"""#\n',
        encoding="utf-8",
    )
    sounds = {}
    for name, one in (("fan", find(lamp, "fan", 5)), ("engine", find(lamp, "engine", 5))):
        a, b = int((one["start"] - 1.5) * RATE), int((one["stop"] + 2.5) * RATE)
        # as loud as 16 bits keep well: the model must not care
        pcm = np.round(one["sound"][a:b] * 32768).astype(np.int16)
        soundfile.write(tests / "Sounds" / f"{name}.wav", pcm, RATE, "PCM_16")
        sense.reset()
        sounds[name] = {
            "stop": round(1500 + (one["stop"] - one["start"]) * 1000),
            "speech": [round(p, 4) for p in sense.all(pcm / 32768)],
        }
    (tests / "Sounds" / "sounds.json").write_text(json.dumps(sounds) + "\n", encoding="utf-8")


def write_clips(made: list[dict], folder: Path) -> None:
    """Each sentence as the app would send it: 0.6 s before it to 1.1 s after."""
    folder.mkdir(parents=True, exist_ok=True)
    listed = []
    for one in made:
        if one["rises"]:
            continue
        name = f"{one['n']:02}-{one['noise']}-{one['over'] or 0}.wav"
        a, b = int((one["start"] - 0.6) * RATE), int((one["stop"] + 1.1) * RATE)
        soundfile.write(folder / name, one["sound"][a:b], RATE, "PCM_16")
        listed.append({k: v for k, v in one.items() if k != "sound"} | {"file": name})
    (folder / "clips.json").write_text(json.dumps(listed, ensure_ascii=False, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--clips", type=Path)
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    made = sounds(args.folder)
    if args.fixture:
        write_fixture(made)
    if args.clips:
        write_clips(made, args.clips)
    rows = measure(made)
    print(json.dumps(rows, ensure_ascii=False) if args.json else report(rows))


if __name__ == "__main__":
    main()
