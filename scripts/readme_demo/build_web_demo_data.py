"""Turns the recorded demo answers (e2e/record-web-demo.mjs) and a few recorded turns (.sse files
from POST /v1/sessions/{id}/turns against the demo daemon) into the one file the browser-only
demo loads: apps/desktop/public-demo/demo-data.json.

Usage: python3 build_web_demo_data.py fixtures.json turns_dir out.json
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from check_private import BLOCKED, digest, tokens  # noqa: E402

HOME = "/tmp/gary-demo/home"
ALEX = "/home/alex"
# built-in skills report the path of the checkout the daemon ran from: the demo has its own
BUILTIN = re.compile(r'(?<=["\s])/[^"\\\s]*?/gary/skills/builtin\b')
INSTALL = "/opt/gary"


def neutral(text: str) -> str:
    """The recording with every path of the recording machine swapped for a made-up one."""
    return BUILTIN.sub(f"{INSTALL}/gary/skills/builtin", text.replace(HOME, ALEX))


fixtures_path, turns_dir, out_path = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
recorded = json.loads(Path(fixtures_path).read_text(encoding="utf-8"))
fixtures = recorded["fixtures"]

# the full-shape graph is only asked for by old clients; the compact one is what the app loads
fixtures.pop("GET /v1/memory/graph?limit=all", None)

# artifacts made while recording turns are not part of the demo's history
turn_artifacts = set()
listing = json.loads(fixtures["GET /v1/artifacts"]["text"])
keep = []
for art in listing["artifacts"]:
    if art["session_id"] and art["session_id"].startswith(("20261201", "20261130")):
        keep.append(art)
    else:
        turn_artifacts.add(art["id"])
listing["artifacts"] = keep
listing["total"] = len(keep)
fixtures["GET /v1/artifacts"]["text"] = json.dumps(listing)

# the clean-up chat was left at an approval nobody gave: in the demo it was given
for key, entry in fixtures.items():
    if not key.startswith("GET /v1/sessions/") or "messages=1" not in key or "text" not in entry:
        continue
    session = json.loads(entry["text"])
    messages = session.get("messages") or []
    for i, message in enumerate(messages):
        for block in message.get("content") or []:
            if block.get("type") == "tool_result" and "Interrupted by the user" in str(
                block.get("content")
            ):
                block["content"] = (
                    "Deleted Images: 37\nDeleted build cache objects: 212\n"
                    "Total reclaimed space: 41.2GB"
                )
                block.pop("is_error", None)
                if i == len(messages) - 1:
                    messages.append(
                        {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "text",
                                    "text": "Done. 41.2 GB freed, the disk is at 58 % now.",
                                }
                            ],
                        }
                    )
    entry["text"] = json.dumps(session)

# the raw html of every artifact, as a file next to the data: the app's sandboxed frame loads it
# by address (the page's own answers can't reach a frame)
raw_dir = Path(out_path).parent / "raw"
raw_dir.mkdir(parents=True, exist_ok=True)
raws = {}
for key in list(fixtures):
    if "/raw?" in key:
        art_id = key.split("/v1/artifacts/")[1].split("/")[0]
        if art_id in turn_artifacts:
            fixtures.pop(key)
            continue
        (raw_dir / f"{art_id}.html").write_text(neutral(fixtures.pop(key)["text"]))
        raws[art_id] = f"raw/{art_id}.html"

turns = {}
for sse in sorted(turns_dir.glob("*.sse")):
    events = []
    for block in sse.read_text().split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                event = json.loads(line[6:])
                if event.get("type") in ("stream_end",):
                    continue
                events.append(event)
    turns[sse.stem] = events

text = json.dumps(
    {
        "recorded_at": recorded["recorded_at"],
        "fixtures": fixtures,
        "raws": raws,
        "turns": turns,
        "turn_artifacts": sorted(turn_artifacts),
    },
    separators=(",", ":"),
)
text = neutral(text)
if any(digest(token) in BLOCKED for token in tokens(text)):
    sys.exit("the demo data still names something private (scripts/check_private.py): not written")
Path(out_path).parent.mkdir(parents=True, exist_ok=True)
Path(out_path).write_text(text)
print(f"{out_path}: {len(text) / 1e6:.1f} MB, {len(fixtures)} answers, {len(turns)} turns")
