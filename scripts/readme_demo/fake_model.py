"""A scripted OpenAI-compatible model for the README screenshots. Keywords in the newest user
message pick a script; each script is a list of steps (tool calls) and a final answer."""

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 7528
HOME = "/tmp/gary-demo/home"
PROJECT = f"{HOME}/projects/homelab"

RUNS = """<!doctype html>
<html><head><meta charset="utf-8"><title>November runs</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0d0a08;color:#efe9e3;font:14px system-ui,sans-serif;padding:26px}
h1{font-weight:500;font-size:26px;margin:0 0 4px;letter-spacing:-.02em}p.sub{color:#9a9089;margin:0 0 20px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-bottom:16px}.s{background:#1a1410;border:1px solid rgba(255,236,220,.08);border-radius:13px;padding:13px}
.s b{display:block;white-space:nowrap;font:600 22px ui-monospace,monospace;color:#ffb35c}.s span{color:#9a9089;font-size:12px}
.card{background:#1a1410;border:1px solid rgba(255,236,220,.08);border-radius:13px;padding:16px;margin-bottom:16px}
.card h2{font-size:13px;font-weight:600;color:#9a9089;margin:0 0 12px;text-transform:uppercase;letter-spacing:.06em}
.bars{display:flex;align-items:flex-end;gap:5px;height:170px}
.col{flex:1;display:flex;flex-direction:column;align-items:center;gap:6px;height:100%;justify-content:flex-end}
.b{width:100%;background:linear-gradient(180deg,#ffb35c,#ef8a24);border-radius:4px 4px 2px 2px}.b.off{background:rgba(255,255,255,.06)}
.col i{font:10px ui-monospace,monospace;color:#6d655f;font-style:normal}
table{width:100%;border-collapse:collapse}td{padding:7px 0;border-top:1px solid rgba(255,236,220,.06)}td:last-child{text-align:right;font-family:ui-monospace,monospace;color:#ffb35c}
</style></head><body>
<h1>November runs</h1><p class="sub">Every run this month, by day</p>
<div class="stats"><div class="s"><b>142 km</b><span>distance</span></div><div class="s"><b>18</b><span>runs</span></div><div class="s"><b>5:21</b><span>avg pace /km</span></div><div class="s"><b>16 km</b><span>longest</span></div></div>
<div class="card"><h2>Kilometres per day</h2><div class="bars" id="bars"></div></div>
<div class="card"><h2>Longest runs</h2><table>
<tr><td>Sun 22 Nov, around the lake</td><td>16.0 km</td></tr>
<tr><td>Sun 15 Nov, long run</td><td>14.2 km</td></tr>
<tr><td>Sat 7 Nov, trails</td><td>12.1 km</td></tr>
</table></div>
<script>
const km=[6,0,5,0,8,0,12.1,0,7,0,6,5.7,0,5,14.2,0,8,0,7,5,0,16,0,6,8,0,7,10,6,0];
const max=Math.max(...km);const el=document.getElementById('bars');
km.forEach((k,i)=>{const c=document.createElement('div');c.className='col';const d=document.createElement('div');d.className='b'+(k?'':' off');d.style.height=(k?k/max*100:3)+'%';c.appendChild(d);const l=document.createElement('i');l.textContent=(i%5==0)?String(i+1):'';c.appendChild(l);el.appendChild(c);});
</script></body></html>
"""

SCRIPTS = {
    "weekly": {
        "steps": [],
        "answer": "**Done this week:** the backup typo fixed, 41 GB freed on the server, the onboarding notes sent to Priya.\n\n**Stalled:** the Grafana disk alert still mails instead of pushing.\n\n**Next week:** Lighthouse release on Thursday, two strength sessions for the knee, book the Sintra train.",
    },
    "sintra": {
        "steps": [
            (
                "Let me look it up.",
                "computer",
                {"action": "open", "url": "https://en.wikipedia.org/wiki/Sintra"},
            ),
            (None, "computer", {"action": "page"}),
            (None, "computer", {"action": "scroll", "dy": 700}),
        ],
        "answer": "Sintra is a day well spent. The big three:\n\n- **Pena Palace**, the bright red and yellow one on the hill. Go first thing, it gets busy by 11\n- **Quinta da Regaleira**, with the initiation well you walk down into\n- **The Moorish Castle**, walls along the ridge with the best view back to Pena\n\nThe train from Rossio takes about 40 minutes. Want me to add the 08:41 to your plan for Tuesday?",
    },
    "briefing": {
        "steps": [],
        "answer": "Good morning. Three things today:\n\n- The Lighthouse release moved to Thursday 10 December\n- Rain from 15:00, so run before lunch\n- Sintra train tickets for March go on sale next week",
    },
    "backupcheck": {
        "steps": [],
        "answer": "Last night's backup ran at 03:00 and finished in 14 minutes: 214 new files, 2.1 GB. Disks are fine, the NAS is at 71 %.",
    },
    "backup": {
        "steps": [
            ("Let me check the log first.", "terminal", {"command": "tail -n 4 logs/backup.log"}),
            (None, "read_file", {"path": "backup.sh"}),
            (
                None,
                "patch_file",
                {"path": "backup.sh", "old_text": "rsycn -a", "new_text": "rsync -a"},
            ),
            (None, "terminal", {"command": "bash -n backup.sh && ./backup.sh --dry-run"}),
        ],
        "answer": (
            "Found it: a typo. Line 9 of `backup.sh` called `rsycn` instead of `rsync`, so the job "
            "stopped before it copied anything, three nights in a row.\n\n"
            "- Fixed the typo\n"
            "- The dry run is clean: **14,212 files, 38.4 GB** would go to the NAS\n\n"
            "Tonight's 03:00 run will pick it up. Want me to run it now instead?"
        ),
    },
    "disk": {
        "steps": [
            (
                "Docker is the big one: about 41 GB of unused images, stopped containers, build cache and old volumes. Clearing it out:",
                "terminal",
                {"command": "docker system prune -af --volumes"},
            ),
        ],
        "answer": "Done. 41.2 GB freed, the disk is at 58 % now.",
    },
    "running": {
        "steps": [
            (
                "",
                "artifact",
                {"action": "create", "title": "November runs", "kind": "html", "content": RUNS},
            )
        ],
        "answer": "Here it is: 18 runs and 142 km so far. The page is in the panel beside the chat, and it keeps every version if you want changes.",
    },
    "lisbon": {
        "steps": [(None, "memory_recall", {"query": "Lisbon trip plans"})],
        "answer": (
            "Here is what we settled on:\n\n"
            "- **Dates:** Friday 12 to Wednesday 17 March, flying out early Friday\n"
            "- **Stay:** the flat in Alfama with the roof terrace, booked and paid\n"
            "- **Plans:** the tram 28 ride early before the crowds, a day trip to Sintra, and the "
            "fado place Maria recommended\n\n"
            "Still open: you wanted to book the Sintra train in February, when the tickets are cheaper. "
            "Should I make that a job?"
        ),
    },
}


def pick(text):
    low = text.lower()
    low = low.split("\n[memories from")[0]
    for key, words in (
        ("sintra", ["worth seeing in sintra"]),
        ("weekly", ["weekly review"]),
        ("briefing", ["news that matters"]),
        ("backupcheck", ["last night's backup"]),
        ("lisbon", ["lisbon"]),
        ("backup", ["nightly backup"]),
        ("disk", ["out of disk"]),
        ("running", ["page that shows"]),
    ):
        if any(w in low for w in words):
            return SCRIPTS[key]
    return None


def last_user(messages):
    for m in reversed(messages):
        if m["role"] == "user":
            c = m["content"]
            if isinstance(c, list):
                return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
            return c
    return ""


def steps_done(messages):
    idx = max(i for i, m in enumerate(messages) if m["role"] == "user")
    return sum(1 for m in messages[idx + 1 :] if m["role"] == "assistant" and m.get("tool_calls"))


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"data": [{"id": "demo"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send(self, chunk):
        self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.flush()

    def words(self, text, pause=0.03):
        for i, w in enumerate(text.split(" ")):
            self.send({"choices": [{"delta": {"content": (" " if i else "") + w}}]})
            time.sleep(pause)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msgs = req["messages"]
        usage = {"prompt_tokens": 5200, "completion_tokens": 340}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        script = pick(last_user(msgs)) if req.get("tools") else None
        if script is None:
            self.words("Sure." if req.get("tools") else "ok", 0)
            self.send({"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage})
        else:
            done = steps_done(msgs)
            if done < len(script["steps"]):
                text, name, args = script["steps"][done]
                time.sleep(0.6)
                if text:
                    self.words(text)
                call_id = f"call_{time.time_ns()}"
                self.send(
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": call_id,
                                            "type": "function",
                                            "function": {"name": name, "arguments": ""},
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                )
                raw = json.dumps(args)
                size = max(1, len(raw) // 6 + 1)
                for i in range(0, len(raw), size):
                    time.sleep(0.08)
                    self.send(
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "function": {"arguments": raw[i : i + size]},
                                            }
                                        ]
                                    }
                                }
                            ]
                        }
                    )
                self.send(
                    {"choices": [{"delta": {}, "finish_reason": "tool_calls"}], "usage": usage}
                )
            else:
                time.sleep(0.4)
                self.words(script["answer"])
                self.send({"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage})
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
