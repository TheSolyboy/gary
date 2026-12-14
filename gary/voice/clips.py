"""Kept recordings, for finding faults: with ``[voice] keep_clips = true`` (a switch in Settings >
Voice, off by default) the last ``MOST`` spoken clips are kept in the Gary home, nowhere else:
``cache/voice-clips/<stamp>.<ext>`` is the audio as it arrived and ``<stamp>.json`` what it was
heard as, with the model, the language, the key terms sent and the trace id. The oldest go first,
and all of them go when the switch goes off. ``scripts/voice_replay.py`` replays such a folder.
"""

from __future__ import annotations

import json
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FOLDER = "cache/voice-clips"
MOST = 20
EXTENSIONS = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
}


class Clips:
    def __init__(self, home: Path) -> None:
        self.folder = home / FOLDER

    def keep(self, audio: bytes, media_type: str, heard: dict[str, Any]) -> str:
        """Keep one clip and what it was heard as; answers its name. The oldest past ``MOST`` go."""
        self.folder.mkdir(parents=True, exist_ok=True)
        now = datetime.now(UTC)
        # the name sorts by time (two clips in one microsecond get the next one)
        micro = now.microsecond
        while True:
            name = f"{now:%Y%m%d-%H%M%S}-{micro:06d}"
            if not any(self.folder.glob(f"{name}.*")):
                break
            micro += 1
        ext = EXTENSIONS.get(media_type, "bin")
        (self.folder / f"{name}.{ext}").write_bytes(audio)
        meta = {
            "at": now.isoformat(timespec="milliseconds"),
            "unix": round(time.time(), 3),
            "audio": f"{name}.{ext}",
            "type": media_type,
            "bytes": len(audio),
            **heard,
        }
        (self.folder / f"{name}.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        self._prune()
        return name

    def _prune(self) -> None:
        stems = sorted({p.stem for p in self.folder.iterdir() if p.is_file()})
        for stem in stems[:-MOST] if len(stems) > MOST else []:
            for path in self.folder.glob(f"{stem}.*"):
                path.unlink(missing_ok=True)

    def list(self) -> list[dict[str, Any]]:
        """The kept clips, newest first: {name, audio, bytes, at}."""
        if not self.folder.is_dir():
            return []
        out = []
        for meta in sorted(self.folder.glob("*.json"), reverse=True):
            try:
                data = json.loads(meta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append(
                {
                    "name": meta.stem,
                    "audio": data.get("audio", ""),
                    "bytes": data.get("bytes", 0),
                    "at": data.get("at", ""),
                }
            )
        return out

    def clear(self) -> int:
        """Delete every kept clip; answers how many there were."""
        if not self.folder.exists():
            return 0
        count = len(list(self.folder.glob("*.json")))
        shutil.rmtree(self.folder, ignore_errors=True)
        return count
