"""Quiff for the README: one transparent, looping GIF per state, cut from the sprite sheet.

Every state is drawn in the same box (the size's ``box`` in quiff-sprites.json), so the body
stands in the same place in all of them and they line up side by side. ``done`` and ``error``
play once in the app; here they are followed by a few idle frames so the loop reads.

    uv run python scripts/readme_quiffs.py            # writes docs/readme/quiff/*.gif
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SHEET = ROOT / "assets/mascot/quiff-sprites.png"
DATA = ROOT / "assets/mascot/quiff-sprites.json"
OUT = ROOT / "docs/readme/quiff"
SCALE = 8
# one sequence per GIF: (state, how many times its frames play)
SEQUENCES = {
    "idle": [("idle", 2)],
    "thinking": [("thinking", 2)],
    "writing": [("writing", 2)],
    "working": [("working", 2)],
    "command": [("command", 2)],
    "reading": [("reading", 2)],
    "memory": [("memory", 2)],
    "waiting": [("waiting", 2)],
    "done": [("done", 1), ("idle", 2)],
    "error": [("error", 1), ("idle", 2)],
    "sleeping": [("sleeping", 2)],
    "jump": [("idle", 1), ("crouch", 1), ("air", 1), ("land", 1), ("idle", 2)],
}


def frames_of(sheet: Image.Image, size: dict, state: str) -> list[tuple[Image.Image, int]]:
    left, top, width, height = size["box"]
    anim = size["states"][state]
    w, h = anim["size"]
    ax, ay = anim["anchor"]
    out = []
    for x, y in anim["frames"]:
        frame = sheet.crop((x, y, x + w, y + h))
        canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        canvas.paste(frame, (-left - ax, -top - ay), frame)
        out.append((canvas, anim["ms"]))
    return out


def crop_box(frames: list[Image.Image]) -> tuple[int, int, int, int]:
    """The smallest box that holds every frame of every GIF, so they all share one size."""
    boxes = [f.getbbox() for f in frames if f.getbbox()]
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def save(frames: list[tuple[Image.Image, int]], box: tuple[int, int, int, int], path: Path) -> None:
    images, durations = [], []
    for frame, ms in frames:
        big = frame.crop(box).resize(
            ((box[2] - box[0]) * SCALE, (box[3] - box[1]) * SCALE), Image.NEAREST
        )
        # index 0 is transparent; the sprite's few colours get the rest
        colours: dict[tuple[int, int, int], int] = {}
        pixels = []
        raw = big.tobytes()
        for i in range(0, len(raw), 4):
            r, g, b, a = raw[i : i + 4]
            if a < 128:
                pixels.append(0)
            else:
                pixels.append(colours.setdefault((r, g, b), len(colours) + 1))
        p = Image.new("P", big.size)
        p.putdata(pixels)
        flat = [0, 0, 0]
        for colour in colours:
            flat += list(colour)
        p.putpalette(flat + [0, 0, 0] * (256 - len(colours) - 1))
        images.append(p)
        durations.append(ms)
    images[0].save(
        path,
        save_all=True,
        append_images=images[1:],
        duration=durations,
        loop=0,
        transparency=0,
        disposal=2,
        optimize=False,
    )


def main() -> None:
    sheet = Image.open(SHEET).convert("RGBA")
    data = json.loads(DATA.read_text(encoding="utf-8"))
    size = data["full"]
    OUT.mkdir(parents=True, exist_ok=True)
    sequences = {
        name: [
            f for state, times in parts for _ in range(times) for f in frames_of(sheet, size, state)
        ]
        for name, parts in SEQUENCES.items()
    }
    box = crop_box([f for frames in sequences.values() for f, _ in frames])
    for name, frames in sequences.items():
        save(frames, box, OUT / f"{name}.gif")
        print("wrote", OUT / f"{name}.gif")
    # one still, cropped tight, for the banner and the logo
    still, _ = frames_of(sheet, size, "idle")[0]
    still = still.crop(still.getbbox())
    still.resize((still.width * 16, still.height * 16), Image.NEAREST).save(OUT / "quiff.png")
    print("wrote", OUT / "quiff.png")


if __name__ == "__main__":
    main()
