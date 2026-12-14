"""Replay kept voice clips: where end of speech starts and ends a message in each, and what each
speech to text model hears in it. The tool for "it heard me wrong" and "it never stopped".

    .venv/bin/python scripts/voice_replay.py ~/.gary/cache/voice-clips
    ELEVENLABS_API_KEY=... .venv/bin/python scripts/voice_replay.py <folder> \\
        --models scribe_v2,scribe_v3 --home ~/.gary [--language no] [--json]

The folder is what ``[voice] keep_clips`` keeps (gary/voice/clips.py): ``<name>.<audio>`` and
``<name>.json`` (what it was heard as, the model, the language, the trace id). Audio files with no
``.json`` next to them are replayed too.

End of speech: the clip's sound in 30 ms frames (as the apps read the microphone), through
gary/voice/ending.py, the Python port of the apps' detector (checked against them with the shared
cases in tests/voice_ending_cases.json). A kept clip starts ``lead_ms`` before its message was
noticed, so its first moments are the room the detector learns. WAV is read here; other formats
(m4a from the phone, webm) need ffmpeg.

Speech to text: only with ``--models`` and a key (the environment's ``ELEVENLABS_API_KEY``; this
script never reads a key file). Each clip goes to each model the way gary serve sends it, with the
key terms of ``--home``'s config (his own, then the home's names) or of ``--key-terms``.
``GARY_VOICE_ELEVENLABS_URL`` points it at another host (tests). It costs ElevenLabs credits.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import shutil
import subprocess
import sys
import wave
from array import array
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gary.voice import media_base  # noqa: E402
from gary.voice.clips import EXTENSIONS  # noqa: E402
from gary.voice.ending import ENDING, EndOfSpeech, db_of  # noqa: E402

FRAME_MS = 30
RATE = 16_000
TYPES = {ext: kind for kind, ext in EXTENSIONS.items()} | {"mp4": "audio/mp4"}


def samples(path: Path) -> list[float]:
    """The clip as mono samples (-1..1) at 16 kHz."""
    if path.suffix == ".wav":
        try:
            return _wav(path)
        except (wave.Error, EOFError, ValueError):
            pass  # not plain PCM: ffmpeg may read it
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit(f"{path.name}: reading {path.suffix} needs ffmpeg")
    raw = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
        capture_output=True,
        check=True,
    ).stdout
    pcm = array("h")
    pcm.frombytes(raw[: len(raw) // 2 * 2])
    return [v / 32768 for v in pcm]


def _wav(path: Path) -> list[float]:
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2:
            raise ValueError("16-bit only")
        channels, rate = w.getnchannels(), w.getframerate()
        pcm = array("h")
        pcm.frombytes(w.readframes(w.getnframes()))
    mono = [sum(pcm[i : i + channels]) / channels / 32768 for i in range(0, len(pcm), channels)]
    if rate == RATE:
        return mono
    step = rate / RATE
    return [mono[int(i * step)] for i in range(int(len(mono) / step))]


def levels(sound: list[float]) -> list[float]:
    """dB of each 30 ms frame."""
    size = RATE * FRAME_MS // 1000
    out = []
    for at in range(0, len(sound) - size + 1, size):
        frame = sound[at : at + size]
        out.append(db_of(math.sqrt(sum(v * v for v in frame) / size)))
    return out


def detect(frames: list[float]) -> dict[str, Any]:
    """Where end of speech starts and ends messages in the frames, and how the room looked."""
    detector = EndOfSpeech()
    events = []
    floors = []
    for i, level in enumerate(frames):
        event = detector.feed(level, FRAME_MS)
        floors.append(detector.floor)
        if event:
            events.append({"event": event, "ms": (i + 1) * FRAME_MS, "db": round(level, 1)})
    hearing = detector.speaking
    return {
        "events": events,
        "still_hearing": hearing,
        "length_ms": len(frames) * FRAME_MS,
        "loudest_db": round(max(frames), 1) if frames else None,
        "floor_db": [round(min(floors), 1), round(max(floors), 1)] if floors else None,
    }


async def hear(
    audio: bytes, kind: str, models: list[str], language: str, terms: list[str]
) -> dict[str, str]:
    """What each model hears in the clip, through the provider gary serve uses."""
    from gary.voice import VoiceError
    from gary.voice.elevenlabs import ElevenLabs

    provider = ElevenLabs()
    out = {}
    for model in models:
        try:
            heard = await provider.transcribe(
                audio, media_base(kind), model=model, language=language, key_terms=terms
            )
            out[model] = heard.text
        except VoiceError as exc:
            out[model] = f"(failed: {exc})"
    return out


def key_terms(home: str | None, given: str | None) -> list[str]:
    if given is not None:
        return [t.strip() for t in given.split(",") if t.strip()]
    if not home:
        return []
    from gary.config import load_config
    from gary.voice import terms

    return terms.sent(load_config(Path(home).expanduser()))


def clips(folder: Path) -> list[tuple[Path, dict[str, Any]]]:
    found = []
    for audio in sorted(folder.iterdir()):
        if audio.suffix == ".json" or audio.suffix.lstrip(".") not in TYPES:
            continue
        meta_file = audio.with_suffix(".json")
        meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else {}
        found.append((audio, meta))
    return found


def replay(args: argparse.Namespace) -> list[dict[str, Any]]:
    folder = Path(args.folder).expanduser()
    if not folder.is_dir():
        raise SystemExit(f"no folder {folder}")
    models = [m.strip() for m in (args.models or "").split(",") if m.strip()]
    terms = key_terms(args.home, args.key_terms)
    rows = []
    for audio, meta in clips(folder):
        row: dict[str, Any] = {
            "clip": audio.name,
            "kept_as": meta.get("heard"),
            "kept_model": meta.get("model"),
            "language": meta.get("language") or meta.get("language_asked") or "",
            "trace": meta.get("trace", ""),
            **detect(levels(samples(audio))),
        }
        if models:
            language = (
                args.language if args.language is not None else meta.get("language_asked", "")
            )
            kind = TYPES.get(audio.suffix.lstrip("."), "application/octet-stream")
            row["heard"] = asyncio.run(hear(audio.read_bytes(), kind, models, language, terms))
        rows.append(row)
    return rows


def show(rows: list[dict[str, Any]], terms: list[str]) -> str:
    lines = [
        f"end of speech: gary/voice/ending.py, {FRAME_MS} ms frames, end after"
        f" {ENDING.end_ms:.0f} ms of quiet; key terms: {', '.join(terms) or 'none'}"
    ]
    for row in rows:
        marks = (
            ", ".join(f"{e['event']} {e['ms'] / 1000:.2f} s" for e in row["events"]) or "nothing"
        )
        tail = "  STILL HEARING at the end of the clip" if row["still_hearing"] else ""
        lines.append(
            f"\n{row['clip']}  ({row['length_ms'] / 1000:.1f} s, trace {row['trace'] or '-'})"
        )
        lines.append(f"  detector: {marks}{tail}")
        lines.append(f"  floor {row['floor_db']} dB, loudest {row['loudest_db']} dB")
        if row["kept_as"] is not None:
            lines.append(f"  heard then ({row['kept_model']}): {row['kept_as']!r}")
        for model, text in (row.get("heard") or {}).items():
            lines.append(f"  {model}: {text!r}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder", help="a folder of kept clips (cache/voice-clips in a Gary home)")
    parser.add_argument("--models", help="speech to text models to ask, comma separated")
    parser.add_argument("--home", help="a Gary home whose config gives the key terms")
    parser.add_argument("--key-terms", help="key terms, comma separated (instead of --home's)")
    parser.add_argument("--language", help="a short code to ask for (default: the clip's own)")
    parser.add_argument("--json", action="store_true", help="the result as JSON")
    args = parser.parse_args(argv)
    rows = replay(args)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        print(show(rows, key_terms(args.home, args.key_terms)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
