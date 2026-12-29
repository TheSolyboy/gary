"""A fake gary serve for the iPhone app's CI screenshots.

Serves canned JSON for every route the app reads and a scripted turn over SSE: recall, text,
a run of tool calls, an approval that waits for its answer, and more text. Nothing here talks to a
real Gary or holds a real token. Standard library only.

    python3 apps/ios/ci/fake_daemon.py --port 7517

The live session `s-live` replays its turn slowly from /events, so a screenshot taken a second or
two after the app opens it catches text streaming, and one taken later catches the approval.

Artifacts (API 15) answer in the real daemon's shape (copied from a throwaway gary serve at API
15): `s-art` is a chat that made some, and a new chat's message with "page" in it makes one live
(tool_writing, then tool_finished with `artifact`).

Review after build and next steps (API 20, shapes from gary/agent/loop.py and gary/store.py):
`s-review` is a chat whose code change was reviewed twice, with its automatic fix message and
next-step buttons under the last answer; a message with "coupon" in it runs a review live, and a
tapped step (POST /turns with `label`, and `action` for the quality gate) is stored with its label.

Themes (API 24, packages from 27): the installed themes and the marketplace answer with the real
daemon's JSON, captured from a throwaway gary serve in fake_themes.json. Installed: Gary's own,
Blueprint (a package: a stylesheet and a background picture, `rev`), Paper (the marketplace has a
newer commit, so it offers Update), a file theme and a broken file theme. Folio in the marketplace
carries a stylesheet only (`has_css`). `GET /v1/themes/asset` serves Blueprint's files from
fake_theme_files/ with the real route's headers and refusals.
`someone/low-ink` fails the checks on install (422 with the checker's list), like the real one.
`POST /v1/_fake {"market": "down" | "up"}` makes the website unreachable (502 with the list from
before) or answer again; the screenshot script uses it.

Voice (API 25, 26, 28): switched off, as a fresh gary serve has it. `POST /v1/_fake {"voice": "on" |
"off" | "nokey"}` switches it on with a key, off, or on without a key. On, the voices, the credits,
a transcription and a short clip of audio answer in the real daemon's JSON (captured from a gary
serve with tests/fake_elevenlabs.py behind it), and the refusals are the daemon's words. API 28
adds the spoken turn's own `model`, `effort` ("" is the chat's) and `read_only` (on) to `voice`;
PATCH checks them in the daemon's words. API 29 (voice, third round): `model` "" is a fast model by
itself (`fast`, Haiku for the claude provider) and "chat" the chat's own; `trace` (on); the speech
models (`GET /v1/voice/models`); `?language=` on the voices; transcribe answers a short code;
`language` on speak and on a spoken turn, refused in the daemon's words; `POST /v1/voice/trace`
keeps what it is sent in memory (the daemon's checks, the word keys dropped) and
`GET /v1/voice/traces` lists it. API 31 (voice, fourth round): `stt_model` is scribe_v2, `key_terms`
(PATCH checks them in the daemon's words), `auto_terms` (this fake's agents and MCP servers),
`stt_models`, `keep_clips` and `GET /v1/voice/clips` (none kept here); transcribe takes `?trace=`.
`POST /v1/_fake {"api": 23}` makes it an older Gary (health says 23; below 25 /v1/config has no
`voice`, below 28 `voice` has no model, effort or read_only, below 29 no trace or fast, below 31
no key terms, kept clips or speech to text models, below 34 no forks, below 35 no `answered`,
below 36 no background delegation, below 37 no orchestrator, below 38 no `made_by` or panel of
the orchestrator's sessions, below 39 no `unread` on ordinary chats, below 40 one orchestrator,
below 45 the whole chat at once); `{"api": 46}` puts it back (36: delegation in the background, see
`s-deleg`, whose two subagents of a delegate call work on after its turn). The screenshot script
uses it for "needs a newer Gary".

The orchestrator (API 37): `s-main`, first in the list, with a job's delivery and Gary's own
message in it; `POST /v1/orchestrator` answers it, or 409 when PATCH /v1/config has hidden it
(`orchestrator: {"enabled": false}`), and then it is in no list. API 38: `POST /v1/_fake {"crew":
"on"}` gives it six sessions it made, by state, and a talk in which it started two of them and heard
from them; "off" takes them away again (so the other tests and screenshots see the lists as before).

Orchestrators (API 40): `s-main` ("Gary", the one there was) and `s-web` ("Website"), each with its
settings in ORCHESTRATORS; `/v1/orchestrators` makes, changes, archives and deletes them. With the
crew on, `s-main` has two resolved sessions and artifacts too, and `s-web` a session of its own.
`{"orchestrators": "reset"}` in `_fake` puts back the two, `{"orchestrators": "none"}` leaves none.
Below 40 only `s-main` is there, as it was at API 39.

Finished, not seen yet (API 39): a turn that ends here leaves its chat `unread` until POST .../seen.
`{"ended": "s-old"}` in `_fake` ends one out of sight, `{"ended": "s-old", "error": true}` with an
error.

The model that wrote an answer (API 30): each turn starts with `step_started {model}`, as the
daemon's does before every model step, and the answers of the chats that were written by a model
other than the chat's (s-old: a spoken question, answered by Haiku in a chat on Opus) and of the
reviewed chat carry `meta.model`; the other stored answers have none, as those of an old chat.

API 33: `context_compacted` may carry `notice` (why a compaction could not make enough room). The
fake never compacts, so it sends none.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

TOKEN = "ci-fake-token"
NOW = time.time()
API = 46
# What /v1/health says. `POST /v1/_fake {"api": 23}` makes the fake an older Gary for a screenshot:
# below 25 /v1/config has no `voice`, below 28 `voice` lacks model, effort and read_only, below 29
# trace and fast. API 30 only adds `step_started` and `meta.model`, which a client reads if
# they are there. API 32 (compaction): `compacting` and `compact_due` on a session, `compacting` in
# /v1/status, `compression` in /v1/config (PATCH compression: {threshold}), the session's /watch
# stream, and a compact that takes a moment. API 34 (forks): POST /v1/sessions/{id}/fork {message}
# makes a new chat with the messages up to that answer, and a fork's session says `forked_from`;
# without a message it forks from the last answer, and not while a turn runs (409). API 35:
# `answered` on each session (Gary has answered in it, so there is an answer to fork from).
# API 37: the orchestrator (`orchestrator` on each session and in /v1/config). API 38: it works
# through sessions: `made_by` on each session, GET /v1/orchestrator/sessions (its sessions by state,
# empty until `_fake {"crew": "on"}`) and `sessions` in the hello of its /watch. API 39: `unread`,
# `unread_error` and `waiting_on` on every session. API 40: many orchestrators, each with settings
# and sessions of its own, which are in no list of chats (`orchestrator_ref` says whose they are).
# API 41 (the owner's PCs, /v1/nodes) is not in the phone app, so not here.
# API 43: the Grok subscription: /v1/grok (signed out until the second look after a sign-in began)
# and `grok_plan` in /v1/usage while signed in.
# API 44: a job's `deliver` may be "session" (`deliver_to` {id, name, gone, orchestrator}),
# `only_if` on a job, and ?targets=1 on GET /v1/jobs.
# API 45: a long chat in parts. API 46: `chats` on a job, DELETE /v1/jobs/{id}?chats=1, and GET
# /v1/job-chats: none until `_fake {"left_chats": 2}` says a deleted job left some.
SHOWN_API = {"level": API}

GROK = {"signed_in": False, "enabled": False, "looks": 0}  # looks: left before xAI says yes


def grok_state() -> dict:
    waiting = GROK["looks"] > 0
    return {
        "installed": True,
        "install": "curl -fsSL https://x.ai/cli/install.sh | bash",
        "signed_in": GROK["signed_in"],
        "enabled": GROK["enabled"],
        "login": {
            "state": "waiting" if waiting else "idle",
            "url": "https://accounts.x.ai/oauth2/device?user_code=AB12-CD34" if waiting else None,
            "code": "AB12-CD34" if waiting else None,
            "error": None,
        },
    }


def grok_plan() -> dict | None:
    if not (GROK["signed_in"] and GROK["enabled"]):
        return None
    week = {"key": "grok_week", "label": "week", "percent": 42.5, "left": 57.5, "resets_at": None}
    return {"windows": [week], "tier": "SuperGrok", "fetched_at": NOW}


# A 1x1 orange PNG, for attachment thumbnails.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4/58BAAT/Af9k3ODlAAAAAElFTkSuQmCC"
)

AGENTS = [
    {
        "id": "gary",
        "name": "Gary",
        "colour": "#f2902b",
        "model": "claude/claude-opus-5-5",
        "effort": None,
        "bank": "gary",
        "prompt": None,
        "state": "working",
        "running": 1,
    },
    {
        "id": "merlin",
        "name": "Merlin",
        "colour": "#8f78f0",
        "model": "claude/claude-sonnet-5-5",
        "effort": "high",
        "bank": "merlin",
        "prompt": "Plans.",
        "state": "idle",
        "running": 0,
    },
    {
        "id": "seneca",
        "name": "Seneca",
        "colour": "#5bd68a",
        "model": "claude/claude-haiku-5-5",
        "effort": "low",
        "bank": "seneca",
        "prompt": "Writes.",
        "state": "idle",
        "running": 0,
    },
]


def session(sid, title, agent="gary", ago=60, running=False, model="claude/claude-opus-5-5"):
    return {
        "id": sid,
        "profile": "default" if agent == "gary" else agent,
        "agent": agent,
        "title": title,
        "model": model,
        "cwd": "/home/alex",
        "created_at": NOW - ago - 600,
        "updated_at": NOW - ago,
        "effort": None,
        "running": running,
        "system_prompt": None,
        "pinned": False,
        "pinned_at": None,
        "job": None,
        "unread": False,
        "unread_error": False,
        "waiting_on": None,
        "orchestrator": False,
        "made_by": "owner",
        "orchestrator_ref": None,
    }


SESSIONS = [
    session("s-live", "Clean up the old Docker images", ago=20, running=True),
    session("s-tools", "Why is the backup job slow?", ago=3600),
    session("s-files", "What does this receipt say?", ago=7200),
    session(
        "s-long",
        "Plan the Acme migration",
        agent="merlin",
        ago=86400 + 3600,
        model="claude/claude-sonnet-5-5",
    ),
    session(
        "s-note",
        "Draft the release note",
        agent="seneca",
        ago=3 * 86400,
        model="claude/claude-haiku-5-5",
    ),
    session("s-old", "Jellyfin transcoding settings", ago=9 * 86400),
    session("s-compacting", "Summarise the quarterly report", ago=1800),
]
SESSIONS[1].update(pinned=True, pinned_at=NOW - 3000)  # the side bar's Pinned group
# API 36: a chat whose delegate call returned at once; one subagent works on, one is done
SESSIONS.append(session("s-deleg", "Check both servers", ago=40))
# API 37: Gary's main thread
SESSIONS.append(session("s-main", "Gary", ago=900))
SESSIONS[-1]["orchestrator"] = True
# API 40: a second one
SESSIONS.append(session("s-web", "Website", ago=300))
SESSIONS[-1]["orchestrator"] = True
CHILDREN = {
    "s-deleg": [
        {
            "id": "s-deleg-c1",
            "title": "Subagent: web",
            "parent_call": "d1",
            "run_state": "running",
            "model": "claude/claude-opus-5-5",
        },
        {
            "id": "s-deleg-c2",
            "title": "Subagent: db",
            "parent_call": "d1",
            "run_state": "done",
            "model": "claude/claude-opus-5-5",
        },
    ],
}


def text(t):
    return {"type": "text", "text": t}


def tool_use(tid, name, summary):
    return {"type": "tool_use", "id": tid, "name": name, "input": {}, "summary": summary}


def tool_result(tid, content, error=False):
    return {"type": "tool_result", "tool_use_id": tid, "content": content, "is_error": error}


MESSAGES = {
    "s-compacting": [
        {"role": "user", "content": [text("Summarise the quarterly report in five lines.")]},
        {
            "role": "assistant",
            "content": [text("Revenue is up 8 percent, costs are flat, and the margin held.")],
        },
    ],
    "s-live": [
        {"role": "user", "content": [text("What uses the most disk on the server?")]},
        {
            "role": "assistant",
            "content": [text("The Docker images: 41 GB, most of it old builds.")],
        },
        {
            "role": "user",
            "content": [
                text("Clean up the old Docker images, but keep anything a running stack uses.")
            ],
        },
    ],
    "s-tools": [
        {"role": "user", "content": [text("Why is the backup job slow?")]},
        {
            "role": "assistant",
            "content": [
                text("Let me look at the job and the disks."),
                tool_use("a1", "terminal", "systemctl status restic-backup"),
                tool_use("a2", "read_file", "/etc/restic/backup.sh"),
                tool_use("a3", "terminal", "iostat -x 5 2"),
                tool_use("a4", "read_file", "/var/log/restic/last.log"),
                tool_use("a5", "web_search", "restic slow prune large repository"),
            ],
        },
        {
            "role": "user",
            "content": [
                tool_result("a1", "active (running) since 02:00"),
                tool_result("a2", "     1\t#!/bin/sh"),
                tool_result("a3", "sdb 98% util"),
                tool_result("a4", "No such file or directory", True),
                tool_result("a5", "Prune rewrites packs"),
            ],
        },
        {
            "role": "assistant",
            "content": [
                text(
                    "It is the **prune** step, not the backup itself. `sdb` sits at 98% while "
                    "restic rewrites packs.\n\n1. Run prune weekly instead of nightly\n"
                    "2. Add `--max-unused 10%`\n\n"
                    "```sh\nrestic prune --max-unused 10%\n```"
                )
            ],
        },
    ],
    "s-files": [
        {
            "role": "user",
            "content": [
                text("What does this receipt say? And the PDF too."),
                {
                    "type": "attachment",
                    "id": "f1",
                    "name": "receipt.jpg",
                    "media_type": "image/jpeg",
                    "size": 482113,
                    "kind": "image",
                },
                {
                    "type": "attachment",
                    "id": "f2",
                    "name": "invoice-1124.pdf",
                    "media_type": "application/pdf",
                    "size": 88213,
                    "kind": "pdf",
                },
            ],
        },
        {
            "role": "assistant",
            "content": [
                text(
                    "The receipt is from Clas Ohlson, 25 November, 349 kr for a USB-C hub. "
                    "The PDF is the November invoice for the domain, 129 kr, due 9 December."
                )
            ],
        },
    ],
}

LONG = [{"role": "user", "content": [text("Plan the Acme migration to the new tenant.")]}]
for n in range(1, 13):
    LONG.append(
        {
            "role": "assistant",
            "content": [
                text(
                    f"Step {n}: "
                    + "Move the mailboxes in batches of twenty, check the forwarding rules, "
                    "and keep the old MX for a week. " * 2
                )
            ],
        }
    )
    LONG.append({"role": "user", "content": [text(f"Ok, and after step {n}?")]})
LONG.append(
    {"role": "assistant", "content": [text("Then we are done. Want the checklist as a document?")]}
)
MESSAGES["s-long"] = LONG
MESSAGES["s-note"] = [
    {"role": "user", "content": [text("Draft the release note")]},
    {"role": "assistant", "content": [text("Here is a first draft.")]},
]
# a spoken question in a chat on Opus: Gary's voice model (Haiku) wrote the answer (API 30)
MESSAGES["s-old"] = [
    {
        "role": "user",
        "content": [text("Jellyfin transcoding settings")],
        "meta": {"voice": True, "language": "en"},
    },
    {
        "role": "assistant",
        "content": [text("Use hardware acceleration with VA-API.")],
        "meta": {"model": "claude/claude-haiku-5-5"},
    },
]

# The live turn of s-live: (seconds to wait first, event).
LIVE = [
    (0.0, {"type": "step_started", "model": "claude/claude-opus-5-5"}),
    (0.3, {"type": "memory_recalled", "ms": 284, "results": 6, "outcome": "ok"}),
    (0.4, {"type": "text_delta", "text": "I will list the images first, "}),
    (0.4, {"type": "text_delta", "text": "then check which ones the running stacks use."}),
    (
        0.5,
        {
            "type": "tool_started",
            "id": "t1",
            "name": "terminal",
            "summary": "docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}'",
        },
    ),
    (
        0.6,
        {
            "type": "tool_finished",
            "id": "t1",
            "name": "terminal",
            "is_error": False,
            "seconds": 0.6,
            "preview": "supabase/postgres:15 1.2GB",
        },
    ),
    (
        0.3,
        {
            "type": "tool_started",
            "id": "t2",
            "name": "terminal",
            "summary": "docker ps --format '{{.Image}}'",
        },
    ),
    (
        0.4,
        {
            "type": "tool_finished",
            "id": "t2",
            "name": "terminal",
            "is_error": False,
            "seconds": 0.4,
            "preview": "vaultwarden/server:latest",
        },
    ),
    (
        0.3,
        {
            "type": "tool_started",
            "id": "t3",
            "name": "read_file",
            "summary": "/home/alex/projects/stacks/README.md",
        },
    ),
    (
        0.3,
        {
            "type": "tool_finished",
            "id": "t3",
            "name": "read_file",
            "is_error": False,
            "seconds": 0.1,
            "preview": "# Stacks",
        },
    ),
    (
        0.4,
        {
            "type": "step_usage",
            "input_tokens": 1200,
            "output_tokens": 300,
            "cache_read_tokens": 18000,
            "cache_write_tokens": 0,
            "model": "x",
            "first_token_ms": 800,
            "total_ms": 2000,
        },
    ),
    (0.4, {"type": "text_delta", "text": "\n\n14 images are not used by any running container. "}),
    (
        0.3,
        {
            "type": "tool_started",
            "id": "t4",
            "name": "terminal",
            "summary": "docker image prune -a --filter 'until=720h'",
        },
    ),
    (
        0.2,
        {
            "type": "approval_needed",
            "id": "t4",
            "name": "terminal",
            "summary": "docker image prune -a --filter 'until=720h'",
            "reason": "Deletes 14 images (23 GB)",
        },
    ),
]
AFTER_APPROVAL = [
    (
        0.6,
        {
            "type": "tool_finished",
            "id": "t4",
            "name": "terminal",
            "is_error": False,
            "seconds": 2.1,
            "preview": "Total reclaimed space: 23.4GB",
        },
    ),
    (
        0.4,
        {
            "type": "text_delta",
            "text": "Done. **23.4 GB** freed, and every running stack still has its images.",
        },
    ),
    (0.2, {"type": "turn_done", "stop_reason": "end_turn"}),
    (0.1, {"type": "stream_end"}),
]
answered = threading.Event()

JOBS = [
    {
        "id": "j-morning",
        "name": "Morning brief",
        "schedule": "0 7 * * 1-5",
        "prompt": "Summarize the night.",
        "deliver": "inbox",
        "deliver_to": None,
        "model": None,
        "cwd": "/home/alex",
        "enabled": True,
        "created_at": NOW - 864000,
        "next_run_at": NOW + 3600 * 14,
        "last_run_at": NOW - 3600 * 10,
        "last_run": {
            "id": 41,
            "job_id": "j-morning",
            "session_id": "s-tools",
            "started_at": NOW - 36000,
            "finished_at": NOW - 35950,
            "status": "ok",
            "output": "All backups ran. One disk at 91%.\nDetails follow.",
            "error": None,
        },
    },
    {
        "id": "j-certs",
        "name": "Check TLS certificates",
        "schedule": "0 9 * * 1",
        "prompt": "Check certs.",
        "deliver": "main",
        "deliver_to": {"id": "s-main", "name": "Gary"},
        "model": "claude/claude-haiku-5-5",
        "cwd": "/home/alex",
        "enabled": True,
        "created_at": NOW - 864000,
        "next_run_at": NOW + 86400 * 4,
        "last_run_at": NOW - 86400 * 3,
        "last_run": {
            "id": 40,
            "job_id": "j-certs",
            "session_id": None,
            "started_at": NOW - 259200,
            "finished_at": NOW - 259100,
            "status": "error",
            "output": "",
            "error": "mailcow: certificate expires in 6 days",
        },
    },
    {
        "id": "j-tidy",
        "name": "Tidy Downloads",
        "schedule": "30 22 * * *",
        "prompt": "Tidy.",
        "deliver": "session",
        "deliver_to": {
            "id": "s-gone",
            "name": "Clean up the disk",
            "gone": True,
            "orchestrator": {"id": "s-main", "name": "Gary"},
        },
        "only_if": "there are more than 5 GB to delete",
        "model": None,
        "cwd": "/home/alex",
        "enabled": False,
        "created_at": NOW - 864000,
        "next_run_at": None,
        "last_run_at": None,
        "last_run": None,
    },
]


def job_targets():
    """GET /v1/jobs?targets=1 (API 44): the orchestrators, the chats and the sessions they made."""
    mains = [
        {"id": s["id"], "name": s["title"]}
        for s in SESSIONS
        if s["orchestrator"] and not ORCHESTRATORS[s["id"]]["archived"]
    ]
    sessions = [
        {"id": s["id"], "name": s["title"], "orchestrator": s.get("orchestrator_ref")}
        for s in SESSIONS
        if not s["orchestrator"]
    ]
    return {"orchestrators": mains, "sessions": sessions}


def job_place(data):
    """`deliver` and `deliver_to` of a job as the daemon answers them."""
    deliver, to = data.get("deliver") or "inbox", data.get("deliver_to")
    targets = job_targets()
    if deliver == "main":
        mains = targets["orchestrators"]
        return {
            "deliver": deliver,
            "deliver_to": next((o for o in mains if o["id"] == to), mains[0]),
        }
    if deliver == "session":
        place = next(s for s in targets["sessions"] if s["id"] == to)
        return {"deliver": deliver, "deliver_to": {**place, "gone": False}}
    return {"deliver": deliver, "deliver_to": None}


MEMORIES = [
    {
        "id": "m1",
        "text": "Alex uses Jellyfin, not Plex, for media at home.",
        "fact_type": "world",
        "date": "2026-11-20",
        "mentioned_at": "2026-11-20T10:00:00Z",
        "entities": ["Jellyfin", "Plex"],
        "tags": [],
        "proof_count": 3,
        "context": "home server",
        "document_id": "d1",
        "state": None,
    },
    {
        "id": "m2",
        "text": "The restic backup runs nightly at 02:00 and prunes on Sundays.",
        "fact_type": "world",
        "date": "2026-11-24",
        "mentioned_at": "2026-11-24T08:00:00Z",
        "entities": ["restic"],
        "tags": [],
        "proof_count": 1,
        "context": None,
        "document_id": "d2",
        "state": None,
    },
    {
        "id": "m3",
        "text": "Cleaned up 23 GB of Docker images after checking running stacks.",
        "fact_type": "experience",
        "date": "2026-11-25",
        "mentioned_at": "2026-11-25T13:00:00Z",
        "entities": ["Docker"],
        "tags": [],
        "proof_count": 1,
        "context": None,
        "document_id": "d3",
        "state": None,
    },
    {
        "id": "m4",
        "text": "Prefers short answers with one recommended option.",
        "fact_type": "observation",
        "date": "2026-11-21",
        "mentioned_at": None,
        "entities": [],
        "tags": [],
        "proof_count": 7,
        "context": None,
        "document_id": None,
        "state": None,
    },
]


# Settings as GET /v1/config answers (the real daemon's shape, API 15); PATCH changes it.
CONFIG = {
    "model": "claude/claude-opus-5-5",
    "effort": "medium",
    "fallback": ["claude/claude-sonnet-5-5"],
    "efforts": ["low", "medium", "high", "max"],
    "approval": {"mode": "ask"},
    "memory": {"enabled": True, "auto_retain": True, "bank": "gary", "running": True},
    "mcp_servers": [
        {
            "name": "codemagic",
            "enabled": True,
            "transport": "http",
            "state": "up",
            "tools": 98,
            "error": None,
        },
        {
            "name": "laptop",
            "enabled": True,
            "transport": "http",
            "state": "down",
            "tools": 0,
            "error": "no answer within 4 s",
        },
    ],
    "learning": {"live": True, "dream": True, "dream_at": "03:30", "dream_model": None},
    "agents": [
        {
            "id": "gary",
            "name": "Gary",
            "colour": "#f2902b",
            "model": None,
            "effort": None,
            "bank": None,
            "prompt_text": "",
        },
        {
            "id": "merlin",
            "name": "Merlin",
            "colour": "#8f78f0",
            "model": "claude/claude-sonnet-5-5",
            "effort": "high",
            "bank": "merlin",
            "prompt_text": "You follow the stock market.",
        },
    ],
    "channels": [
        {
            "name": "telegram",
            "enabled": True,
            "allow": ["12345678"],
            "agent": "gary",
            "token": True,
            "running": True,
            "connected": True,
            "bot": "@gary_bot",
            "last_error": None,
            "last_error_at": None,
        },
        {
            "name": "discord",
            "enabled": False,
            "allow": [],
            "agent": "gary",
            "token": False,
            "running": False,
            "connected": False,
            "bot": None,
            "last_error": None,
            "last_error_at": None,
        },
    ],
    "serve": {"web": True, "web_running": True},
    "ui": {"mascot": True},
    "artifacts": {"enabled": True},
    "review": {"enabled": True, "max_rounds": 2, "model": ""},
    "titles": {"model": ""},
    "suggestions": {"enabled": True},
    # API 37: shown or hidden, and when it is compacted while idle
    "orchestrator": {"enabled": True, "compact_at": 200_000, "idle_minutes": 10},
    # API 32: where compaction starts (the share of the window), and what the apps may set it to
    "compression": {"enabled": True, "threshold": 0.5, "min": 0.2, "max": 0.9},
    "secrets": {
        "ANTHROPIC_API_KEY": False,
        "OPENAI_API_KEY": True,
        "OPENROUTER_API_KEY": False,
        "GARY_TELEGRAM_TOKEN": True,
        "GARY_DISCORD_TOKEN": False,
        "ELEVENLABS_API_KEY": False,
    },
    "providers": {
        "list": [
            {"name": "claude", "type": "anthropic", "access": "subscription"},
            {"name": "openai", "type": "openai", "access": "key"},
        ],
        "subscription": "claude",
        "claude_code_login": True,
    },
    "restart": [],
    "path": "/home/alex/.gary/config.toml",
    # API 24 and 25, as a real gary serve answers them
    "appearance": {"theme": "gary"},
    "themes": {"market": "https://gary-agent.space"},
    "voice": {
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
        # API 29: the trace switch, and what "" (automatic) talks on for each provider
        "trace": True,
        # API 31: his key terms, kept recordings, the speech to text models to choose from
        "key_terms": [],
        "keep_clips": False,
        "stt_models": ["scribe_v2", "scribe_v3"],
        "fast": {"claude": "claude/claude-haiku-5-5"},
        # API 31: this home's names, sent after his key terms (Gary, the agents, the MCP servers)
        "auto_terms": ["Gary", "Merlin", "codemagic", "laptop", "Grok", "Claude", "subagent"],
    },
}
RESTART_KEYS = {"memory", "mcp_servers", "serve"}

# Voice (API 25, 26), as a real gary serve answers with tests/fake_elevenlabs.py behind it
VOICES = {
    "voices": [
        {
            "id": "voice00",
            "name": "Voice 0",
            "labels": {"accent": "american"},
            "preview_url": "https://cdn.example/voice0.mp3",
            "category": "premade",
        },
        {"id": "voice01", "name": "Voice 1", "category": "premade"},
        {"id": "voice02", "name": "Voice 2", "category": "premade"},
    ],
    "default": "voice00",
}
VOICE_USAGE = {
    "used": 12345,
    "limit": 30000,
    "left": 17655,
    "resets_at": 1767225600,
    "tier": "starter",
    "unit": "characters",
}
# GET /v1/voice/models (API 29), as a real gary serve answers with tests/fake_elevenlabs.py
# behind it
SPEECH_MODELS = [
    {
        "id": "eleven_flash_v2_5",
        "name": "Eleven Flash v2.5",
        "languages": ["en", "no"],
        "description": "Ultra-fast model optimized for real-time use",
        "most_chars": 40000,
    },
    {"id": "eleven_multilingual_v2", "name": "Eleven Multilingual v2", "languages": ["en"]},
]
# what POST /v1/voice/trace was sent, by session id (the daemon writes
# cache/voice-traces/<id>.jsonl)
TRACES = {}
TRACE_ID = re.compile(r"[A-Za-z0-9_-]{6,64}")
TRACE_KEY = re.compile(r"[a-z][a-z0-9_]{0,31}")
TRACE_CLIENT = re.compile(r"[a-z0-9_.-]{1,40}")
TRACE_WORDS = {
    "text",
    "heard",
    "saying",
    "said",
    "words",
    "transcript",
    "answer",
    "question",
    "prompt",
}
# gary/voice/__init__.py: a language code is two or three letters (`nb-NO` is `nb`)
LANGUAGE = re.compile(r"[A-Za-z]{2,3}")
VOICE_OFF = "Voice is off. Turn it on in Settings > Voice."
VOICE_NO_KEY = "Voice needs an API key. Add your ElevenLabs key in Settings > Voice."
VOICE_TYPES = {"audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav"}
# a soft 220 Hz tone, 0.6 s, mp3 (44.1 kHz mono, made with ffmpeg): what /v1/voice/speak plays
VOICE_CLIP = base64.b64decode(
    "SUQzBAAAAAAAI1RTU0UAAAAPAAADTGF2ZjYwLjE2LjEwMAAAAAAAAAAAAAAA//tAwAAAAAAAAAAAAAAAAAAAAAAASW5mbwAAAA8AAAAYAAAKggAbGxsbJSUlJS8vLy85OTk5QkJCQkxMTExWVlZWVmBgYGBqampqdHR0dH5+fn6IiIiIkpKSkpKcnJycpqamprCwsLC6urq6xMTExM7Ozs7O2NjY2OLi4uLs7Ozs9vb29v////8AAAAATGF2YzYwLjMxAAAAAAAAAAAAAAAAJAJkAAAAAAAACoKxFNdjAAAAAAD/+xDEAAPEoC0gDWEkiIiEpUGOYAE2sE5rslnH84HAJGEDA4iYi6GvuW/4JhsVitGjQIGIAAABh4ePbsZ+GCZkaWBpwOj6qVrrkv9D0al1NTU1NTAoKCgoMFBQ3ioBLM4g3jFtTEA0MP/7EsQFg8SwGv4Of4AAlYNfwc/wAAF4O7lk0cIDI4PMSAgwiByz6gDt4f/3f/7es0uijk0pMWnNSTQhAa07ucDRwrMiggSHokC1V2ZPra/9vR///9sx/MQygh8wrtjnMf2DLzreAzplMf/7EMQKA8SIGv4O/2AAjANfwc/sABMAYJpKMUWc3s907ez0f/sMIpYzT/zDFGEEyUEMTO+1jP18xowMNGTBgotAkm2lH//f+xUSXBxVkmLiFqZod4Kyd8JxpENmRgUYlA5hADFnFA30//sSxA+DxJwa/g5/gACZAx+Bz/AAz////9vUawU51G2GMvIDhpSYQYeoRpqUcGUAmGEoSBiWi8XaO/9FCP/6//UqMkDlMr5yMLecqDIWw6w1xBzH54MJD0GhoZAKz04WhTt1GQ7932oZ//sQxBODxTwa/A7/gACPg1/Bz+wA+zvUYISJnb6GGjr9Bk6QYMebpmiLxj5iYcMGEhZaNJBt5z/9X/+uGnMdEZxjU5egab4C0HuSmaqDhlcGmLgQYXBYBAaPDt4Kt+u/f//t6/oNYqz/+xLEFgPFKBr8Dn+AAKaDX4HP8AA6ZfzGR0Qs0kwItPRpY1EPTJ4UBxJFgeoetJ2abZ29l7//6ev9v9MylQgy+tMwv+DzMiqEPTYMyMhI8wqSgoIxEBkzESmKye+nTzrvo7fTZtZ31aj/+xDEFoPFmBr6Dv+AAKGDX4Hf7ADAUojJeNTD9mtEy9MNnP67jWW0yo6MXITDhABAiFbaT//s3fuR///2KgE8TpKzMa0KqzTpwUE94RjVoXMrAoxeBzCgKAgCR7fSuv/u6f+j+r7jWP/7EsQVA8UQGvwOf4AAlQNfgc/wACzOk5IxixHwNH/CSjzSfNPkIyYGQURhoELIWi5Vn8hbfd+3qjIg5TJefDCVnSQxs8O8NJQsxeejBQ/EYcEYDT7TxaFO9Gju3/p/ntre6sGATpgUgf/7EMQYA8VIGvwO/4AApANfgf5kQBQYha0uGY1Bqxwt1mXjUdvJsPGeiAh0Bjbzn/6/9X9//9NSKjPoMOmJQxsMl4NPKBGD4I7NXBAyyBzFwEMKgkCgNHh98Ff1Wbhb//6/6TWK4Oia//sSxBeDxUAa/A5/gACiA1+Bz/AAUxhFLNNGsCZzyqoNOEcyWGgMQR4DrLVucm12ZO23d/1+zo66Mm0GMoLdMJbhazG0BEs0rNjGCRMFkwUEoUBCIiLTFZFfTpbv2+ucR+z/2fqIQJYw//sQxBgDxYga+g7/gACjA1+B/mRALEIdMReZ3zM/Q0c4w5DM5nPDY23zQQAQiA9pk//6Kn//62X/6TQQbOoncxswg1NPpA7T4gsNYgsywAjF4DMKAgCAJKt9D7f9Om7///1GsF6c/2z/+xLEFwPFDBj8Dn+AAJyDX4HP8ABi+SdAaKqFBHjFiaZJRkgOgIhEQAWwra71L26O7/9Xs/6qMgDjMe6CMHAdfDFFw8YzVDzD58MAEEhDgXA6SaWLUqL9H7vv/SKns1FzDD/1j4y+ALP/+xDEGQPErBr8Dv+AAI8DX8HP7AAP/wTWlQysrMWFjCwss2lY69j////+9VUzmHjkxGMX9GBDRjAKQ8aFwFMAUlwMTDB4DLVqUQHU/9pplTHEMaYoyj1mdxBI51FOGfiCY7DAGFqWbf/7EsQdg8QcGv4Of4AAjgNfwc/wAFWHO7a/T+///YoxpMIxcjEwT9n/MOgDUTR+ow5pCpoVRcLASaijLm0f6e7Z+36AQA6GBWg4JiFCuGZiuFenCF4ZhKZ2VGuuZhRZhK91Lf////+uM//7EMQlA8SQGv4O/2AAkQNfwf5kQCB84GHzVEQpP3UGc6wBAiDhh8Bw/AQQQSMDiDf+g0Akzc9kMRcQTjMwwhA44jTNI4MXBUDB5WlsTOYes/o7///sMjI8xvqjAslBQwhUKIMgrwCl//sSxCoDw9AZAA57gACOA2ABz/AAChGQBSAta7HIPvf/3/vMAl005ejDxUqQyzYJUPvnTVEIychMSDjCQcuWnQ/dj/////VVM9jABlgxgcNaNGoASAXHxKYBiXBRMMHgEuutCA8P///r//sQxDMDxAgbAg5/YACPg2ABz+wANApQ3FcTEQUN8zHIIjOKpIzMPTFoWAwZW88LOodtfp/cMoqQxp6zAhVu0wX4LpMVygYsjpUMiIWAFLFxvlfMAIEgwjRPzNo/xOikfs9aANLNT9b/+xLEOgPEIBr+Dn+AAIODYAHP8AA2pMQkHF1w5f/////11TPg7OWgIxgoG5NGvADSvIE03FkoDieAgwXUWDgi7/79//UaATJt2+GISItBmD4RocOS5mMfGKgyAg0v14mcv1Z/QjFovTD/+xDEQwPDqBsADn9gIIeDYEHt4EDGMjAMmiQwHMNUMA6xC1Fg3EQwCQVHNPBs9F//cYJIZpKaGcL8AdPA9R776aYZGQi5hwQYKBoProh+xTS5OOuDUxucDPNQoAGwPmhqyjS3BxcMJv/7EsRMg8REGv4Of4AAfgNgAc/wBAMGgFPSC7ifs+/9nQaVWhvjhmJMqNpmtQU2cvWxnAnmMxAYQAqsTosSd21+R79//UoxVLowgjEwDZojMEfDVRF1FVrGDYLjIIBENE82zUf/9/7jDv/7EMRVg8QUGv4O/2AAeANgQc9sBBYNo4sxLxOJM4BCcTmSkM4kcxsIjDoTMHAosgj+4lv/3wGRVKTUAANAw0rDZjIBw6Q73EwJACAHEsnr7zRYsXvg+oEATPwQBAH4gBAM1AgcqBAM//sSxF+DxIwa/A5/gACQA1/Bz/AAZT+IAQ1BhSkwVaOxzDlRo7vTiTNJMBIlyWXPjiBECIEQaiSe+ycmJiYrXe2q1atdq4FBQX4IKC/wFFf9KkxBTUUzLjEwMKqqqqqqqqqqqqqqqqqq//sQxGUDxDAa/g7/YACJg1/Bz/AAqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqr/+xLEbIBHECktTO2AYNeIo0G8sFGqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqo="
)


def voice_view():
    """`voice` as the Gary of SHOWN_API has it (the real shape at API 29)."""
    level = SHOWN_API["level"]
    hidden = {"key_terms", "keep_clips", "stt_models", "auto_terms"} if level < 31 else set()
    if level < 29:
        hidden |= {"trace", "fast"}
    if level < 28:
        hidden |= {"model", "effort", "read_only"}
    return {k: v for k, v in CONFIG["voice"].items() if k not in hidden}


def config_view():
    """GET /v1/config as the Gary of SHOWN_API answers it (the real shape at API 29)."""
    view = dict(CONFIG)
    if SHOWN_API["level"] < 37:
        view.pop("orchestrator", None)
    if SHOWN_API["level"] < 32:
        view.pop("compression", None)
    if SHOWN_API["level"] < 25:
        view.pop("voice", None)
    else:
        view["voice"] = voice_view()
    return view


def short_language(code):
    """gary/voice short_language: a language code as a short one ("nb-NO" is "no"), or ""."""
    base = code.strip().lower().replace("_", "-").split("-", 1)[0]
    if not LANGUAGE.fullmatch(base):
        return ""
    return {"eng": "en", "nor": "no", "nob": "no", "nno": "no", "nb": "no", "nn": "no"}.get(
        base, base
    )


def trace_line(event):
    """gary/voice/trace.py _line: one event as kept, or None."""
    if not isinstance(event, dict) or len(event) > 16:
        return None
    t, kind = event.get("t"), event.get("kind")
    number = isinstance(t, int | float) and not isinstance(t, bool) and t == t and abs(t) < 1e12
    if not number or not isinstance(kind, str) or not TRACE_KEY.fullmatch(kind):
        return None
    kept = {}
    for key, value in event.items():
        if not isinstance(key, str) or not TRACE_KEY.fullmatch(key) or key in TRACE_WORDS:
            continue
        if isinstance(value, str):
            kept[key] = value[:200]
        elif value is None or isinstance(value, bool | int | float):
            kept[key] = value
    return kept


def add_trace(body):
    """POST /v1/voice/trace with the switch on: (answer, status) in the daemon's words."""
    if not isinstance(body, dict):
        return {"error": "send {id, client, events}"}, 400
    trace_id, client, events = body.get("id"), body.get("client"), body.get("events")
    if not isinstance(trace_id, str) or not TRACE_ID.fullmatch(trace_id):
        return {"error": "id is 6 to 64 letters, digits, - or _"}, 400
    if not isinstance(client, str) or not TRACE_CLIENT.fullmatch(client):
        return {"error": "client is a short name such as web, desktop or ios"}, 400
    if not isinstance(events, list) or len(events) > 200:
        return {"error": "events is a list of at most 200"}, 400
    kept = [line for line in map(trace_line, events) if line is not None]
    TRACES.setdefault(trace_id, {"client": client, "events": [], "modified": int(time.time())})
    TRACES[trace_id]["events"].extend(kept)
    TRACES[trace_id]["modified"] = int(time.time())
    return {"kept": len(kept), "dropped": len(events) - len(kept)}, 200


def voice_ready():
    """`ready` is on and the key set, as the daemon works it out."""
    CONFIG["voice"]["ready"] = CONFIG["voice"]["enabled"] and CONFIG["secrets"].get(
        "ELEVENLABS_API_KEY", False
    )


VOICE_KEYS = {
    "enabled",
    "voice",
    "tts_model",
    "stt_model",
    "language",
    "model",
    "effort",
    "read_only",
    "trace",
    "keep_clips",
    "key_terms",
}
# gary/voice/terms.py: a key term is at most 50 characters and 5 words, without these
KEY_TERM_FORBIDDEN = re.compile(r"[<>{}\[\]\\]")


def key_term_problem(term):
    """gary/voice/terms.py problem: why a key term cannot be one, or None."""
    if not isinstance(term, str) or not term.strip():
        return "a key term is a word or a few"
    text = " ".join(term.split())
    if len(text) > 50:
        return "a key term is at most 50 characters"
    if len(text.split(" ")) > 5:
        return "a key term is at most 5 words"
    if KEY_TERM_FORBIDDEN.search(text):
        return "a key term cannot have < > { } [ ] or \\"
    return None


def check_voice(value):
    """The daemon's checks of PATCH /v1/config {voice: {...}} (gary/configedit.py _voice)."""
    if not isinstance(value, dict) or not value or set(value) - VOICE_KEYS:
        return f"voice takes any of {', '.join(sorted(VOICE_KEYS))}"
    for key in ("enabled", "read_only", "trace", "keep_clips"):
        if key in value and not isinstance(value[key], bool):
            return f"voice {key} must be true or false"
    if "key_terms" in value:
        terms = value["key_terms"]
        if not isinstance(terms, list):
            return "voice key_terms is a list of words"
        if len(terms) > 100:
            return "voice key_terms has at most 100 terms"
        for term in terms:
            why = key_term_problem(term)
            if why:
                return f"{why}: {str(term)[:60]!r}"
    for key in ("model", "effort"):
        if key not in value:
            continue
        given = value[key]
        if given is None or (isinstance(given, str) and not given.strip()):
            continue
        if not isinstance(given, str):
            return f"voice {key} must be text, or null for automatic"
        if key == "model" and given.strip() != "chat" and "/" not in given:
            return 'the voice model must be written provider/model, or "chat"'
        if key == "effort" and given.strip() not in EFFORTS:
            return f"voice effort must be one of {', '.join(EFFORTS)}, or null"
    for key in ("voice", "tts_model", "stt_model", "language"):
        if key in value and not isinstance(value[key], str):
            return f"voice {key} must be text"
    return None


def check_compression(value):
    """gary/configedit.py _compression: only the threshold, a number from min to max."""
    if not isinstance(value, dict) or set(value) != {"threshold"}:
        return "compression takes {threshold}"
    share = value["threshold"]
    low, high = CONFIG["compression"]["min"], CONFIG["compression"]["max"]
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not low <= share <= high:
        return f"compression threshold must be a number from {low} to {high}"
    return None


def check_orchestrator(value):
    """gary/configedit.py _orchestrator and the limits gary/config.py checks."""
    allowed = {"enabled", "compact_at", "idle_minutes"}
    if not isinstance(value, dict) or not value or set(value) - allowed:
        return f"orchestrator takes any of {', '.join(sorted(allowed))}"
    if "enabled" in value and not isinstance(value["enabled"], bool):
        return "orchestrator enabled must be true or false"
    for key in ("compact_at", "idle_minutes"):
        if key in value and (isinstance(value[key], bool) or not isinstance(value[key], int)):
            return f"orchestrator {key} is a whole number"
    return None


def merge(into, changes):
    """PATCH /v1/config the way gary serve applies it, for the parts the app sends."""
    for key, value in changes.items():
        if key == "agents":
            for agent_id, fields in value.items():
                agents = into["agents"]
                found = next((a for a in agents if a["id"] == agent_id), None)
                if fields is None:
                    if agent_id == "gary":
                        return "Gary cannot be removed"
                    agents[:] = [a for a in agents if a["id"] != agent_id]
                elif found:
                    found.update(fields)
                else:
                    agents.append(
                        {
                            "id": agent_id,
                            "name": agent_id,
                            "colour": "#8f78f0",
                            "model": None,
                            "effort": None,
                            "bank": None,
                            "prompt_text": "",
                            **fields,
                        }
                    )
        elif key in ("channels", "mcp_servers"):
            for name, fields in value.items():
                found = next((c for c in into[key] if c["name"] == name), None)
                if found is None:
                    return f"there is no {name}"
                found.update(fields)
        elif key == "claude_subscription":
            into["providers"]["subscription"] = "claude" if value else None
        elif key == "grok_subscription":
            GROK["enabled"] = bool(value)
        elif key in ("review", "suggestions"):
            problem = check_switches(key, value)
            if problem:
                return problem
            into[key].update(value)
        elif key == "orchestrator":
            problem = check_orchestrator(value)
            if problem:
                return problem
            into[key].update(value)
        elif key == "compression":
            problem = check_compression(value)
            if problem:
                return problem
            into[key]["threshold"] = round(float(value["threshold"]), 4)
        elif key == "voice":
            problem = check_voice(value)
            if problem:
                return problem
            for field, given in value.items():
                if field in ("model", "effort"):
                    given = (given or "").strip()
                elif field == "key_terms":
                    given = [" ".join(term.split()) for term in given]
                elif isinstance(given, str):
                    given = given.strip()
                into[key][field] = given
        elif isinstance(value, dict) and isinstance(into.get(key), dict):
            into[key].update(value)
        else:
            if key == "model" and check_model(value):
                return check_model(value)
            into[key] = value
        if key in RESTART_KEYS and key not in into["restart"]:
            into["restart"].append(key)
    if into is CONFIG:
        voice_ready()
    return None


SKILLS = [
    {
        "name": "server-monitoring",
        "description": "Use for watchdog crons on the servers.",
        "path": "/home/alex/.gary/skills/devops/server-monitoring",
        "category": "devops",
    },
    {
        "name": "coolify",
        "description": "Use when deploying or checking Coolify apps.",
        "path": "/home/alex/.gary/skills/devops/coolify",
        "category": "devops",
    },
    {
        "name": "humanizer",
        "description": "Strip AI-isms from text and add a real voice.",
        "path": "/home/alex/.gary/skills/creative/humanizer",
        "category": "creative",
    },
    {
        "name": "actual-budget-scripting",
        "description": "Use when writing data to Actual Budget.",
        "path": "/home/alex/.gary/skills/actual-budget-scripting",
        "category": None,
    },
]
SKILL_BODY = (
    "# Server monitoring\n\nWatchdog crons for homeserver and nas.\n\n## Rules\n\n"
    "- Check disk, RAM and the units every 10 minutes.\n- Only write to the log; never notify.\n\n"
    "```sh\nsystemctl --user status gary-serve\n```"
)

LEARNING = {
    "agent": "gary",
    "agents": [
        {"id": "gary", "name": "Gary", "colour": "#f2902b"},
        {"id": "merlin", "name": "Merlin", "colour": "#8f78f0"},
    ],
    "lessons": [
        {
            "id": 3,
            "agent": "gary",
            "text": "Answer in English unless asked otherwise.",
            "kind": "rule",
            "source": "live",
            "session_id": "s-tools",
            "message_id": 4,
            "evidence": [],
            "created_at": NOW - 86400,
            "updated_at": NOW - 86400,
            "times_shown": 6,
            "times_used": 2,
            "last_used_at": None,
            "status": "active",
            "locked": False,
            "in_prompt": True,
            "session_title": "Why is the backup job slow?",
        },
        {
            "id": 4,
            "agent": "gary",
            "text": "Keep Docker images a running stack uses.",
            "kind": "rule",
            "source": "dreaming",
            "session_id": None,
            "message_id": None,
            "evidence": [],
            "created_at": NOW - 3600,
            "updated_at": NOW - 3600,
            "times_shown": 1,
            "times_used": 0,
            "last_used_at": None,
            "status": "edited",
            "locked": True,
            "in_prompt": True,
            "session_title": None,
        },
        {
            "id": 2,
            "agent": "gary",
            "text": "Use Plex for media.",
            "kind": "rule",
            "source": "live",
            "session_id": None,
            "message_id": None,
            "evidence": [],
            "created_at": NOW - 864000,
            "updated_at": NOW - 86400,
            "times_shown": 3,
            "times_used": 0,
            "last_used_at": None,
            "status": "retired",
            "locked": True,
            "in_prompt": False,
            "session_title": None,
        },
    ],
    "cap": {"rules": 12, "chars": 2000},
    "log": [
        {
            "id": 9,
            "at": NOW - 7200,
            "agent": "gary",
            "source": "dreaming",
            "action": "memory_merged",
            "target": "m1, m5",
            "before": {
                "bank": "gary",
                "items": [
                    {"id": "m1", "text": "Alex uses Jellyfin, not Plex.", "state": "valid"},
                    {"id": "m5", "text": "Media runs on Jellyfin.", "state": "valid"},
                ],
            },
            "after": {
                "bank": "gary",
                "items": [
                    {"id": "m1", "text": "Alex uses Jellyfin, not Plex.", "state": "valid"},
                    {"id": "m5", "text": "Media runs on Jellyfin.", "state": "invalidated"},
                ],
            },
            "session_id": "s-note",
            "dream_id": 2,
            "note": "The same fact twice.",
            "undo": "partial",
            "undone_at": None,
            "undone_by": None,
            "undo_note": "Undo makes the facts valid again if the memory engine still has them.",
            "session_title": "Dream 27 Nov",
            "session_kind": "dream",
        },
        {
            "id": 8,
            "at": NOW - 86400,
            "agent": "gary",
            "source": "live",
            "action": "lesson_added",
            "target": "#3",
            "before": None,
            "after": [
                {"id": 3, "text": "Answer in English unless asked otherwise.", "status": "active"}
            ],
            "session_id": "s-tools",
            "dream_id": None,
            "note": "You said: answer in English.",
            "undo": "yes",
            "undone_at": None,
            "undone_by": None,
            "session_title": "Why is the backup job slow?",
            "session_kind": "chat",
        },
    ],
    "dreams": [
        {
            "id": 2,
            "agent": "gary",
            "started_at": NOW - 7300,
            "finished_at": NOW - 7200,
            "status": "done",
            "sessions": 4,
            "requests": 6,
            "tokens": 18000,
            "session_id": "s-note",
            "summary": "Merged two facts about media and kept one rule.",
            "error": None,
        }
    ],
    "dreaming": False,
    "next_dream": NOW + 3600 * 9,
    "memory": True,
    "settings": {"live": True, "dream": True, "dream_at": "03:30", "dream_model": None},
}


MODELS = {
    # the same models twice, as in a home with both: first on an API key, then on the subscription
    "providers": [
        {
            "name": "anthropic",
            "access": "key",
            "models": ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"],
        },
        {
            "name": "claude",
            "access": "subscription",
            "models": [
                "claude-fable-5-2",
                "claude-opus-5-5",
                "claude-sonnet-5-5",
                "claude-haiku-5-5",
            ],
        },
        {"name": "grok", "access": "subscription", "models": ["grok-4.7", "grok-4.6"]},
    ],
    "efforts": ["low", "medium", "high", "xhigh", "max"],
    "default_effort": "medium",
}
EFFORTS = MODELS["efforts"]


def month_daily():
    """Every day of this month, the later ones empty, as gary serve sends `month_daily`."""
    today = time.localtime(NOW)
    days = []
    for day in range(1, 32):
        try:
            stamp = time.mktime((today.tm_year, today.tm_mon, day, 12, 0, 0, 0, 0, -1))
        except OverflowError:
            break
        if time.localtime(stamp).tm_mon != today.tm_mon:
            break
        used = 0 if day > today.tm_mday or day % 6 == 0 else int(40e3 + (day * 7919 % 13) * 52e3)
        days.append(
            {
                "day": time.strftime("%Y-%m-%d", time.localtime(stamp)),
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "requests": 0,
                "total_tokens": used,
            }
        )
    return days


def check_model(model):
    """The daemon's own rule (gary/providers/registry.py parse_model), and a known provider."""
    provider, sep, name = model.partition("/")
    if not sep or not provider or not name:
        return f"model must be written provider/model, got '{model}'"
    if provider not in {group["name"] for group in MODELS["providers"]}:
        return f"there is no provider '{provider}'"
    return None


def check_switches(key, value):
    """PATCH review / suggestions the way gary/configedit.py checks them."""
    allowed = {"enabled", "max_rounds", "model"} if key == "review" else {"enabled"}
    if not isinstance(value, dict) or not value or set(value) - allowed:
        return f"{key} takes any of {', '.join(sorted(allowed))}"
    if "enabled" in value and not isinstance(value["enabled"], bool):
        return f"{key} enabled must be true or false"
    rounds = value.get("max_rounds", 1)
    if isinstance(rounds, bool) or not isinstance(rounds, int) or not 1 <= rounds <= 5:
        return "review max_rounds must be a whole number from 1 to 5"
    model = value.get("model")
    if model not in (None, "") and (not isinstance(model, str) or "/" not in model):
        return "the review model must be written provider/model"
    if "model" in value and model is None:
        value["model"] = ""
    return None


def check_effort(effort):
    if effort is not None and effort not in EFFORTS:
        return f"effort must be one of {', '.join(EFFORTS)}, or null"
    return None


def make_graph(count=90):
    """A memory bank in a few clusters, for the Memory picture: nodes and [a, b, weight, bits]."""
    words = ["Jellyfin", "restic", "Docker", "Waypoint", "Garagebook", "Acme", "NetBird", "Gary"]
    kinds = ["world", "world", "experience", "observation"]
    nodes, edges = [], []
    for i in range(count):
        topic = words[i % len(words)]
        day = 1 + (i * 7) % 27
        nodes.append(
            {
                "id": f"g{i}",
                "text": f"{topic}: fact number {i} about {topic.lower()}.",
                "fact_type": kinds[(i * 5) % 4],
                "date": f"2026-{10 + i % 2:02d}-{day:02d}",
                "mentioned_at": f"2026-{10 + i % 2:02d}-{day:02d}T10:00:00Z",
                "occurred_start": None,
                "entities": [topic],
                "tags": [],
                "proof_count": 1,
                "context": None,
                "document_id": None,
                "state": None,
                "links": {"semantic": 3, "temporal": 2, "entity": 1, "causal": 0},
            }
        )
    for i in range(count):
        for step in (len(words), 2 * len(words), 1):
            j = i + step
            if j < count:
                edges.append([i, j, round(0.9 - 0.1 * (step % 3), 2), 1 if step != 1 else 2])
    return nodes, edges


GRAPH = make_graph()


# --- themes (API 24), in gary serve's shape -------------------------------------------------------

with open(Path(__file__).with_name("fake_themes.json")) as _file:
    _THEMES = json.load(_file)
GARY_THEME = {
    "gary_theme": 1,
    "name": "Gary",
    "author": "Gary",
    "description": "Warm glass over a dark ground, orange accent.",
    "version": "1.0",
    "scheme": "dark",
    "colors": {
        "bg": "#0d0a08",
        "accent": "#f2902b",
        "accent2": "#ffb35c",
        "text": "#efe9e3",
        "muted": "#9a9089",
        "dim": "#6d655f",
        "ok": "#5bd68a",
        "wait": "#8f78f0",
        "err": "#ff7a66",
        "link": "#6cb1ff",
        "panel": "#281e18",
        "glow": "#c9701f",
    },
    "fonts": {"sans": "jakarta", "mono": "geist", "display": "doto"},
    "glass": {"opacity": 0.55, "blur": 22},
    "radius": {"control": 10, "card": 14},
    "pixels": {"glow": 1.0},
}
# installed, in the order gary serve lists them: its own, the marketplace's, the files
INSTALLED = [{"id": "gary", "source": "builtin", "theme": GARY_THEME}, *_THEMES["installed"]]
MARKET = _THEMES["market"]
FAILS_CHECKS = {
    "someone/low-ink": [
        "colors.text: too close to colors.bg to read (contrast 1.0, needs 4.5)",
        "colors.muted: too close to colors.bg to read (contrast 1.0, needs 3.0)",
    ]
}
THEME_STATE = {"market_down": False}
THEME_FILES = Path(__file__).with_name("fake_theme_files")
# the stored package of each theme with files, by its id (`owner/repo` as `owner~repo`)
ASSET_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".css": "text/css; charset=utf-8",
}
THEME_ID = re.compile(
    r"^(file/[A-Za-z0-9._-]{1,60}|[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}(/[A-Za-z0-9._-]{1,60}){0,4})$"
)


def theme_list():
    active = CONFIG["appearance"]["theme"]
    entry = next((e for e in INSTALLED if e["id"] == active), None)
    if entry is None or entry.get("problem"):
        active = "gary"
    return {"active": active, "schema": 2, "themes": INSTALLED}


def package_rev(theme_id, sha):
    """The rev of a package as the fixture has it, or one made up for another commit (16 hex)."""
    kept = next(
        (e for e in _THEMES["installed"] if e["id"] == theme_id and e.get("sha") == sha), None
    )
    if kept and kept.get("rev"):
        return kept["rev"]
    return hashlib.sha1(f"{theme_id}@{sha}".encode()).hexdigest()[:16]


def market_answer(query):
    have = {e["id"]: e for e in INSTALLED if e["source"] == "market"}
    q = " ".join(query.get("q", "").split()).lower()
    found = [
        t for t in MARKET if not q or q in f"{t['name']} {t['author']} {t['description']}".lower()
    ]
    if query.get("sort") == "top":
        found = sorted(found, key=lambda t: -t["installs"])
    themes = [
        {
            **t,
            "installed": t["id"] in have,
            "update": t["id"] in have and have[t["id"]].get("sha") != t["sha"],
        }
        for t in found
    ]
    return {"themes": themes, "total": len(themes)}


# --- artifacts (API 15), in gary serve's shape ----------------------------------------------

TIMER = """<!doctype html>
<html><head><meta charset="utf-8"><title>Focus timer</title>
<style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0d0a08;\
color:#efe9e3;font:16px system-ui,sans-serif}
.box{text-align:center}.t{font:600 64px ui-monospace,monospace;color:#f2902b;letter-spacing:2px}
button{margin:14px 6px 0;padding:8px 18px;border:0;border-radius:10px;background:#efe9e3;\
color:#1b1714;font-weight:600}
p{color:#9a9089}
</style></head><body><div class="box"><p>Focus</p><div class="t" id="t">25:00</div>
<button id="go">Start</button><button id="reset">Reset</button></div>
<script>
let left = 25 * 60, timer = null;
const show = () => { document.getElementById('t').textContent = \
String(Math.floor(left / 60)).padStart(2, '0') + ':' + String(left % 60).padStart(2, '0'); };
document.getElementById('go').onclick = () => { if (timer) return; \
timer = setInterval(() => { left = Math.max(0, left - 1); show(); }, 1000); };
document.getElementById('reset').onclick = () => { clearInterval(timer); timer = null; \
left = 25 * 60; show(); };
</script></body></html>
"""
BREAK = (
    TIMER.replace("<p>Focus</p>", "<p>Short break</p>")
    .replace("25:00", "05:00")
    .replace("25 * 60", "5 * 60")
)
DOC = """# Release plan

A short plan for shipping the next version.

## Steps

1. **Freeze** the branch on Monday.
2. Run the full test suite and the soak for a day.
3. Write the notes, then tag.

## Risks

- The migration is new: back up the database first.
- `gary serve` must restart once.

| Day | What |
| --- | --- |
| Mon | freeze |
| Tue | soak |
| Wed | ship |
"""
CODE = """# backup.py: copy a SQLite database safely while it is in use. \
Run: python backup.py src.db out.db
import sqlite3
import sys


def backup(source: str, target: str) -> None:
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python backup.py SOURCE TARGET")
    backup(sys.argv[1], sys.argv[2])
    print(f"copied {sys.argv[1]} to {sys.argv[2]}")
"""
SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 160" width="480" height="320">
<rect width="240" height="160" rx="18" fill="#16100c"/>
<g fill="#f2902b"><rect x="30" y="90" width="22" height="40" rx="4"/>\
<rect x="66" y="60" width="22" height="70" rx="4"/>
<rect x="102" y="74" width="22" height="56" rx="4"/>\
<rect x="138" y="40" width="22" height="90" rx="4"/>
<rect x="174" y="52" width="22" height="78" rx="4" fill="#ffb35c"/></g>
<text x="30" y="30" fill="#efe9e3" font-family="sans-serif" font-size="14">\
Turns per day</text></svg>
"""
CHECKLIST = """# Acme migration checklist

- [ ] Move the mailboxes in batches of twenty
- [ ] Check the forwarding rules
- [ ] Keep the old MX for a week
"""
SHELL = """#!/bin/sh
# prune Docker images no running stack uses, older than 30 days
docker image prune -a --filter 'until=720h' --force
"""
RAW_CSP = (
    "sandbox allow-scripts allow-popups allow-forms; default-src 'none'; "
    "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
    "font-src data:; media-src data: blob:; connect-src 'none'; form-action 'none'; "
    "base-uri 'none'"
)
SVG_FRAME = (
    '<!doctype html><meta charset="utf-8"><style>html,body{margin:0;height:100%;'
    "background:#120d0a}body{display:grid;place-items:center}body>svg{max-width:100%;"
    "max-height:100vh;width:auto;height:auto}</style>"
)


def excerpt(kind, content, limit=160):
    """gary/artifacts.py `excerpt`, the same rules."""
    text = content
    if kind in ("html", "svg"):
        text = re.sub(r"(?is)<(script|style|head)\b.*?</\1\s*>", " ", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = re.sub(r"&nbsp;", " ", text)
    elif kind == "markdown":
        text = re.sub(r"(?m)^\s{0,3}(#{1,6}|[-*+>]|\d+\.)\s+", "", text)
        text = re.sub(r"[*_`]+", "", text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def sig(artifact_id):
    """gary serve's signed /raw link: a MAC of the id under the token."""
    return hmac.new(TOKEN.encode(), f"artifact-raw:{artifact_id}".encode(), "sha256").hexdigest()[
        :32
    ]


def artifact(
    aid, title, kind, versions, session_id, agent="gary", language="", ago=600, pinned=False
):
    """One artifact with its versions: (content, seconds ago it was saved), oldest first."""
    return {
        "id": aid,
        "session_id": session_id,
        "agent": agent,
        "title": title,
        "kind": kind,
        "language": language,
        "created_at": NOW - versions[0][1] - ago,
        "pinned_at": NOW - 100 if pinned else None,
        "contents": [c for c, _ in versions],
        "saved": [NOW - t - ago for _, t in versions],
    }


ARTIFACTS = [
    artifact("art-52a5a17a", "Focus timer", "html", [(TIMER, 60), (BREAK, 0)], "s-art", ago=40),
    artifact("art-7472f1f1", "Release plan", "markdown", [(DOC, 0)], "s-art", ago=120, pinned=True),
    artifact(
        "art-6ed61233", "SQLite backup", "code", [(CODE, 0)], "s-art", language="python", ago=200
    ),
    artifact("art-4b42b441", "Turns per day", "svg", [(SVG, 0)], "s-tools", ago=4000),
    artifact(
        "art-1c9e2d70",
        "Acme migration checklist",
        "markdown",
        [(CHECKLIST, 0)],
        "s-long",
        agent="merlin",
        ago=90000,
    ),
    artifact(
        "art-0f3b8a11",
        "Prune old images",
        "code",
        [(SHELL, 0)],
        "s-gone",
        language="shell",
        ago=300000,
    ),
]


def artifact_json(a, head=False):
    """gary serve's `_artifact_json`: the newest version's facts, an excerpt and the signed
    raw path."""
    content = a["contents"][-1]
    data = {
        "id": a["id"],
        "session_id": a["session_id"],
        "agent": a["agent"],
        "title": a["title"],
        "kind": a["kind"],
        "language": a["language"],
        "created_at": a["created_at"],
        "updated_at": a["saved"][-1],
        "pinned_at": a["pinned_at"],
        "version": len(a["contents"]),
        "size": len(content.encode()),
        "pinned": a["pinned_at"] is not None,
        "versions": len(a["contents"]),
        "excerpt": excerpt(a["kind"], content),
    }
    if head:
        data["head"] = "\n".join(content.splitlines()[:14])
    data["raw"] = f"/v1/artifacts/{a['id']}/raw?sig={sig(a['id'])}"
    return data


def artifact_version(a, query):
    raw = query.get("version")
    if raw in (None, ""):
        return len(a["contents"])
    number = int(raw) if raw.isdigit() else -1
    if number < 1:
        return None
    return number


def make_artifact_call(call_id, title, kind, content, language=""):
    """A stored artifact create, as gary serve keeps it in a session."""
    input_ = {"action": "create", "title": title, "kind": kind, "content": content}
    if language:
        input_["language"] = language
    word = language if kind == "code" else kind
    return {
        "type": "tool_use",
        "id": call_id,
        "name": "artifact",
        "input": input_,
        "summary": f"create {word}: {title}",
    }


def made_text(a, number, action="Created"):
    size = len(a["contents"][number - 1].encode())
    nice = f"{size} B" if size < 1024 else f"{size / 1024:.1f} KB"
    lang = f", {a['language']}" if a["kind"] == "code" and a["language"] else ""
    tail = (
        "The owner sees it in the panel next to the chat; don't paste the content into your answer."
        if action == "Created"
        else "The panel shows the new version."
    )
    return (
        f'{action} artifact {a["id"]} v{number}: "{a["title"]}" ({a["kind"]}{lang}, {nice}). {tail}'
    )


SESSIONS.insert(1, session("s-art", "A focus timer and the release plan", ago=30))
_timer, _doc, _code = ARTIFACTS[0], ARTIFACTS[1], ARTIFACTS[2]
MESSAGES["s-art"] = [
    {
        "role": "user",
        "content": [text("Make me a small focus timer page, and write up the release plan.")],
    },
    {
        "role": "assistant",
        "content": [
            text("Here is the timer."),
            make_artifact_call("c-art1", "Focus timer", "html", TIMER),
        ],
    },
    {"role": "user", "content": [tool_result("c-art1", made_text(_timer, 1))]},
    {
        "role": "assistant",
        "content": [
            text("And the plan:"),
            make_artifact_call("c-art2", "Release plan", "markdown", DOC),
        ],
    },
    {"role": "user", "content": [tool_result("c-art2", made_text(_doc, 1))]},
    {"role": "assistant", "content": [text("Both are in Artifacts. Want a backup script too?")]},
    {"role": "user", "content": [text("Yes, and make the timer a 5 minute break.")]},
    {
        "role": "assistant",
        "content": [
            make_artifact_call("c-art3", "SQLite backup", "code", CODE, language="python"),
            {
                "type": "tool_use",
                "id": "c-art4",
                "name": "artifact",
                "input": {
                    "action": "update",
                    "id": "art-52a5a17a",
                    "edits": [
                        {"old": "25:00", "new": "05:00"},
                        {"old": "25 * 60", "new": "5 * 60"},
                    ],
                },
                "summary": "update art-52a5a17a (2 edits)",
            },
        ],
    },
    {
        "role": "user",
        "content": [
            tool_result("c-art3", made_text(_code, 1)),
            tool_result("c-art4", made_text(_timer, 2, "Updated")),
        ],
    },
    {
        "role": "assistant",
        "content": [text("Done: the script is there, and the timer is a **5 minute** break now.")],
    },
]


# Review after build and next steps (API 20): a coupon change, reviewed, fixed and reviewed again.
REVIEW_FILES = ["shop/checkout.py", "tests/test_coupons.py"]
FINDINGS = [
    {
        "severity": "blocker",
        "file": "shop/checkout.py",
        "line": 42,
        "problem": "An unknown code falls back to a discount of 1.0, so the whole order is free.",
        "fix": "Return 0.0 for a code that is not in COUPONS.",
    },
    {
        "severity": "should",
        "file": "tests/test_coupons.py",
        "line": 0,
        "problem": "No test for an unknown or an expired code.",
        "fix": "Add one for each.",
    },
    {
        "severity": "nit",
        "file": "shop/checkout.py",
        "line": 12,
        "problem": "COUPONS could be a frozenset.",
        "fix": "",
    },
]
STEPS = [
    {
        "label": "Run quality gate",
        "prompt": "the coupon change in shop/checkout.py",
        "action": "quality_gate",
    },
    {
        "label": "Show the diff",
        "prompt": "Show me the whole diff of the coupon change.",
        "action": "",
    },
]
# what a quality gate step sends the model: the daemon's fixed gate prompt (gary/agent/gate.py)
# with the step's prompt appended; a stand-in for the first part
GATE_PROMPT = "Run the quality gate on what was just changed, before it goes to production."


def review(round_no, verdict, findings, fixing):
    """One entry of meta.reviews, as the daemon stores it after a review_finished."""
    return {
        "round": round_no,
        "verdict": verdict,
        "findings": findings,
        "error": "",
        "files": REVIEW_FILES,
        "fixing": fixing,
    }


def fix_message(round_no, findings):
    """The automatic message of a fix round (gary/agent/review.py fix_message)."""
    lines = [
        f"[Review] An independent reviewer checked your change (round {round_no}) and found:",
        "",
    ]
    fixable = [f for f in findings if f["severity"] in ("blocker", "should")]
    for n, f in enumerate(fixable, start=1):
        place = f"{f['file']}:{f['line']}" if f["line"] else f["file"]
        lines.append(f"{n}. [{f['severity']}] {place}: {f['problem']}")
        if f["fix"]:
            lines.append(f"   Fix: {f['fix']}")
    lines += [
        "",
        "Fix these, check the result, and say briefly what you changed. If a finding is wrong, "
        "say why instead of changing the code.",
    ]
    return "\n".join(lines)


SESSIONS.insert(1, session("s-review", "Add coupon codes to checkout", ago=10))
MESSAGES["s-review"] = [
    {"role": "user", "content": [text("Add coupon codes to checkout, with a test.")]},
    {
        "role": "assistant",
        "content": [
            text("I will add the coupons and the discount, then a test."),
            tool_use("w1", "patch_file", "shop/checkout.py"),
            tool_use("w2", "write_file", "tests/test_coupons.py"),
            tool_use("w3", "terminal", "pytest -q tests/test_coupons.py"),
        ],
    },
    {
        "role": "user",
        "content": [
            tool_result("w1", "Patched shop/checkout.py"),
            tool_result("w2", "Wrote tests/test_coupons.py"),
            tool_result("w3", "2 passed in 0.04s"),
        ],
    },
    {
        "role": "assistant",
        "content": [text("Coupons work: `SAVE10` takes 10% off, and the test passes.")],
        "meta": {"model": "claude/claude-opus-5-5", "reviews": [review(1, "fix", FINDINGS, True)]},
    },
    {
        "role": "user",
        "content": [text(fix_message(1, FINDINGS))],
        "meta": {"auto": "review", "round": 1, "findings": 2},
    },
    {
        "role": "assistant",
        "content": [
            tool_use("p1", "patch_file", "shop/checkout.py"),
            tool_use("p2", "patch_file", "tests/test_coupons.py"),
            tool_use("p3", "terminal", "pytest -q tests/test_coupons.py"),
        ],
    },
    {
        "role": "user",
        "content": [
            tool_result("p1", "Patched shop/checkout.py"),
            tool_result("p2", "Patched tests/test_coupons.py"),
            tool_result("p3", "4 passed in 0.05s"),
        ],
    },
    {
        "role": "assistant",
        "content": [
            text(
                "Fixed both: an unknown code now gives no discount, and the test covers unknown "
                "and expired codes. I left the frozenset nit as it is."
            )
        ],
        "meta": {
            "model": "claude/claude-opus-5-5",
            "reviews": [review(2, "pass", [], False)],
            "suggestions": STEPS,
        },
    },
]


def review_turn():
    """A turn that changes code, is reviewed, fixed and reviewed again, then offers next steps."""
    return [
        (0.0, {"type": "step_started", "model": "claude/claude-opus-5-5"}),
        (0.5, {"type": "text_delta", "text": "Adding the coupons now."}),
        (
            0.3,
            {
                "type": "tool_started",
                "id": "r1",
                "name": "patch_file",
                "summary": "shop/checkout.py",
            },
        ),
        (
            0.4,
            {
                "type": "tool_finished",
                "id": "r1",
                "name": "patch_file",
                "is_error": False,
                "seconds": 0.1,
                "preview": "Patched shop/checkout.py",
            },
        ),
        (0.4, {"type": "text_delta", "text": "\n\nCoupons work: `SAVE10` takes 10% off."}),
        (0.3, {"type": "review_started", "round": 1, "files": REVIEW_FILES}),
        (
            2.0,
            {
                "type": "review_finished",
                "round": 1,
                "verdict": "fix",
                "findings": FINDINGS,
                "error": "",
                "fixing": True,
            },
        ),
        (
            0.4,
            {
                "type": "tool_started",
                "id": "r2",
                "name": "patch_file",
                "summary": "shop/checkout.py",
            },
        ),
        (
            0.4,
            {
                "type": "tool_finished",
                "id": "r2",
                "name": "patch_file",
                "is_error": False,
                "seconds": 0.1,
                "preview": "Patched shop/checkout.py",
            },
        ),
        (0.4, {"type": "text_delta", "text": "Fixed: an unknown code now gives no discount."}),
        (0.3, {"type": "review_started", "round": 2, "files": REVIEW_FILES}),
        (
            1.5,
            {
                "type": "review_finished",
                "round": 2,
                "verdict": "pass",
                "findings": [],
                "error": "",
                "fixing": False,
            },
        ),
        (0.1, {"type": "suggestions", "steps": STEPS}),
        (0.1, {"type": "turn_done", "stop_reason": "end_turn"}),
        (0.1, {"type": "stream_end"}),
    ]


def gate_turn():
    """The quality gate a tapped step asked for: one line per gate, and Deploy as the next step."""
    deploy = [{"label": "Deploy", "prompt": "Deploy the coupon change.", "action": ""}]
    return [
        (0.0, {"type": "step_started", "model": "claude/claude-opus-5-5"}),
        (0.4, {"type": "tool_started", "id": "g1", "name": "terminal", "summary": "pytest -q"}),
        (
            0.8,
            {
                "type": "tool_finished",
                "id": "g1",
                "name": "terminal",
                "is_error": False,
                "seconds": 0.8,
                "preview": "212 passed in 3.10s",
            },
        ),
        (
            0.3,
            {
                "type": "tool_started",
                "id": "g2",
                "name": "delegate",
                "summary": "review the coupon diff",
            },
        ),
        (
            1.2,
            {
                "type": "tool_finished",
                "id": "g2",
                "name": "delegate",
                "is_error": False,
                "seconds": 1.2,
                "preview": "No blockers.",
            },
        ),
        (
            0.4,
            {
                "type": "text_delta",
                "text": "- Tests: pass\n- Review: pass\n- Build: pass\n- Smoke test: pass",
            },
        ),
        (0.1, {"type": "suggestions", "steps": deploy}),
        (0.1, {"type": "turn_done", "stop_reason": "end_turn"}),
        (0.1, {"type": "stream_end"}),
    ], deploy


# What a recording is heard as (`_fake {"hear": "..."}`), and whether an answer is stored when its
# turn ends, as a real gary serve does (`_fake {"keep": true}`): the car's tests fork from it.
HEARS = {"text": "What is in the backup folder?", "keep": False}

# a spoken turn that waits for approval, and nobody answers it (the car's tests)
DELETING = [
    (0.0, {"type": "step_started", "model": "claude/claude-opus-5-5"}),
    (0.2, {"type": "text_delta", "text": "I will delete the old builds."}),
    (0.2, {"type": "tool_started", "id": "d1", "name": "terminal", "summary": "rm -rf build-old"}),
    (
        0.1,
        {
            "type": "approval_needed",
            "id": "d1",
            "reason": "deletes files",
            "summary": "rm -rf build-old",
        },
    ),
    (60.0, {"type": "stream_end"}),
]


def turn_model(chat, spoken):
    """The model that writes a turn's steps: the chat's, or for a spoken one the voice model
    (gary/agent/voice.py: "" is a fast model of the chat's provider, "chat" the chat's own)."""
    chosen = CONFIG["voice"].get("model") or ""
    if not spoken or chosen == "chat":
        return chat["model"]
    if chosen:
        return chosen
    return CONFIG["voice"].get("fast", {}).get(chat["model"].split("/")[0]) or chat["model"]


def check_step(data):
    """POST /turns from a next-step button, the way gary serve checks it: the label (what the
    chat shows) and the text the model gets. A typed message has no label."""
    label, action, words = data.get("label"), data.get("action") or "", str(data.get("text", ""))
    if label is None:
        if action:
            return None, None, "action needs the label of the step it comes from"
        return None, words, None
    if not isinstance(label, str) or not label.strip() or len(label.strip()) > 40:
        return None, None, "label must be text of 1 to 40 characters"
    if action not in ("", "quality_gate"):
        return None, None, "action must be quality_gate or empty"
    if action == "quality_gate":
        words = f"{GATE_PROMPT}\n\nWhat to gate: {words.strip()}" if words.strip() else GATE_PROMPT
    return " ".join(label.split()), words, None


# Sessions being compacted now (`POST /v1/_fake {"compacting": [ids]}`, or a compact that is
# running), and the tokens a chat uses where it is not the usual 18,400: one chat past the usual
# mark (50 %), one just under it.
COMPACTING = set()
CONTEXT = {"s-long": 120_000, "s-compacting": 96_000}
WINDOW = 200_000
COMPACT_SECONDS = 2.0


def has_answer(sid):
    """As gary/forks.py `is_answer`: one of Gary's messages with no tool call in it."""
    return any(
        m["role"] == "assistant"
        and isinstance(m["content"], list)
        and not any(isinstance(b, dict) and b.get("type") == "tool_use" for b in m["content"])
        for m in MESSAGES.get(sid, [])
    )


def fork_root(sid):
    """As gary/store.py `fork_roots`: the chat a fork's family began with, None for the rest."""
    by_id = {s["id"]: s for s in SESSIONS}
    root = sid
    while (origin := by_id.get(root, {}).get("forked_from")) and origin["id"] in by_id:
        root = origin["id"]
    return root if root != sid else None


def listed_row(s):
    """A session as GET /v1/sessions lists it."""
    # only GET /v1/sessions/{id} says where a fork came from; what starts with _ is the panel's
    row = {k: v for k, v in s.items() if k != "forked_from" and not k.startswith("_")}
    if SHOWN_API["level"] >= 35:
        row["answered"] = has_answer(s["id"])
    if SHOWN_API["level"] < 37:
        row.pop("orchestrator", None)
    if SHOWN_API["level"] < 38:
        row.pop("made_by", None)
    if SHOWN_API["level"] < 40:
        row.pop("orchestrator_ref", None)
    without_marks(row)
    return row


def without_marks(row):
    """Below API 39 only the orchestrator and job chats say `unread`."""
    if SHOWN_API["level"] < 39:
        row.pop("unread_error", None)
        row.pop("waiting_on", None)
        if not row.get("job") and not row.get("orchestrator"):
            row["unread"] = False


def made_session(sid, title, status, **more):
    made = session(sid, title, **{k: more.pop(k) for k in ("agent", "ago", "running") if k in more})
    return {
        **made,
        "made_by": "orchestrator",
        "orchestrator_ref": {"id": "s-main", "name": "Gary"},
        "_status": status,
        "_resolved_by": None,
        **more,
    }


def from_main(words):
    """A message the orchestrator wrote in a session it made."""
    return {"role": "user", "content": [text(words)], "meta": {"from": "orchestrator"}}


# what the orchestrator has made once `_fake {"crew": "on"}` was asked
CREW = [
    made_session(
        "s-made-db",
        "Upgrade the database",
        "Waits for your approval: terminal systemctl restart postgresql",
        agent="seneca",
        ago=240,
        running=True,
        waiting_on="approval",
    ),
    made_session(
        "s-made-trip",
        "Plan the Lisbon trip",
        "Asks you: Fly out Thursday or Friday?",
        agent="merlin",
        ago=660,
        running=True,
        waiting_on="question",
    ),
    made_session(
        "s-made-pumps",
        "Compare heat pumps",
        "Running web_fetch",
        agent="merlin",
        ago=5,
        running=True,
    ),
    made_session(
        "s-made-backup",
        "Fix the nightly backup",
        "Done, it keeps 14 days now. The disk has room for about 40.",
        agent="seneca",
        ago=540,
        unread=True,
    ),
    made_session(
        "s-made-photos",
        "Sort the photo folder",
        "The disk is full.",
        ago=3 * 3600,
        unread=True,
        unread_error=True,
    ),
    made_session(
        "s-made-notes", "Write the release notes", "The draft is ready, 14 changes.", ago=5 * 3600
    ),
    # from API 40 only: two that are finished with, and one of the other orchestrator's
    made_session(
        "s-made-certs",
        "Renew the certificates",
        "All 13 are good for 90 days.",
        agent="seneca",
        ago=2 * 86400,
        _resolved_by="owner",
    ),
    made_session(
        "s-made-disk",
        "Find what fills the disk",
        "Old builds, 41 GB. They are gone now.",
        ago=8 * 86400,
        _resolved_by="time",
    ),
    made_session(
        "s-web-form",
        "Repair the contact form",
        "Running npm test",
        agent="seneca",
        ago=30,
        running=True,
        orchestrator_ref={"id": "s-web", "name": "Website"},
    ),
]
CREW_MESSAGES = {
    "s-made-db": [
        from_main("Move the database to version 17. Say when it is ready to switch."),
        {"role": "assistant", "content": [text("The copy is on 17. Next is the switch itself.")]},
    ],
    "s-made-trip": [
        from_main("Plan four days in Lisbon in March, flights and a place to stay."),
        {"role": "assistant", "content": [text("Two flights fit. I need to know which day.")]},
    ],
    "s-made-pumps": [
        from_main("Compare the heat pumps that fit a house of 140 square metres."),
        {"role": "assistant", "content": [text("Six tests found, I read them now.")]},
    ],
    "s-made-backup": [
        from_main("Fix the path, run the backup once, and tell me how it went."),
        {
            "role": "assistant",
            "content": [
                tool_use("m1", "terminal", "restic backup /srv"),
                tool_use("m2", "patch_file", "/etc/restic/backup.sh"),
            ],
        },
        {
            "role": "user",
            "content": [tool_result("m1", "14 folders, 6 minutes"), tool_result("m2", "changed")],
        },
        {
            "role": "assistant",
            "content": [text("Fixed. The full run went through: 14 folders in 6 minutes.")],
        },
        {
            "role": "user",
            "content": [text("Keep the last 14 days instead of 7 while you're in there.")],
        },
        {
            "role": "assistant",
            "content": [text("Done, it keeps 14 days now. The disk has room for about 40.")],
        },
    ],
    "s-made-photos": [
        from_main("Sort the photo folder by year."),
        {"role": "assistant", "content": [text("The disk is full.")]},
    ],
    "s-made-notes": [
        from_main("Write the release notes for the next version."),
        {"role": "assistant", "content": [text("The draft is ready, 14 changes.")]},
    ],
    "s-made-certs": [
        from_main("Renew every certificate that runs out this month."),
        {"role": "assistant", "content": [text("All 13 are good for 90 days.")]},
    ],
    "s-made-disk": [
        from_main("Find out what fills the disk and clear it."),
        {"role": "assistant", "content": [text("Old builds, 41 GB. They are gone now.")]},
    ],
    "s-web-form": [
        from_main("The contact form sends nothing. Find out why and repair it."),
        {"role": "assistant", "content": [text("The endpoint moved. I am testing the change.")]},
    ],
}
# what those sessions made, for the panel (API 40): ids of artifacts the fake has
CREW_ARTIFACTS = {
    "s-main": [("art-52a5a17a", "s-made-pumps"), ("art-7472f1f1", "s-made-notes")],
}


def started(title, sid, agent):
    return (
        f'Started the session "{title}" ({sid}) with {agent}. Its turn runs now; its answer comes'
        " back here as a note when the turn ends. Do not wait for it."
    )


CREW_TALK = [
    {
        "role": "user",
        "content": [text("The backup failed again, and I want the database on version 17.")],
    },
    {
        "role": "assistant",
        "content": [
            text("Two jobs, so each gets its own session."),
            tool_use(
                "c1", "sessions", 'start "Fix the nightly backup" (seneca): Fix the path, run the'
            ),
            tool_use(
                "c2", "sessions", 'start "Upgrade the database" (seneca): Move the database to'
            ),
        ],
    },
    {
        "role": "user",
        "content": [
            tool_result("c1", started("Fix the nightly backup", "s-made-backup", "Seneca")),
            tool_result("c2", started("Upgrade the database", "s-made-db", "Seneca")),
        ],
    },
    {"role": "assistant", "content": [text("Both are on it. I'll tell you when they answer.")]},
    {
        "role": "user",
        "content": [
            text(
                "[Gary note] Your sessions reported: Fix the nightly backup (done), Upgrade the"
                " database (waits for the user)\n\n## Fix the nightly backup (s-made-backup,"
                " Seneca): done\nIt answered your message.\nIts answer:\nFixed. The full run went"
                " through: 14 folders in 6 minutes.\n\n## Upgrade the database (s-made-db, Seneca):"
                " waits for the user\nIt asks the user to approve: terminal systemctl restart"
                " postgresql\n\nThis note comes from Gary, not from the user."
            )
        ],
        "meta": {
            "sessions_reported": [
                {
                    "session": "s-made-backup",
                    "title": "Fix the nightly backup",
                    "agent": "Seneca",
                    "kind": "ended",
                    "state": "done",
                    "by": "orchestrator",
                    "text": "Fixed. The full run went through: 14 folders in 6 minutes.",
                },
                {
                    "session": "s-made-db",
                    "title": "Upgrade the database",
                    "agent": "Seneca",
                    "kind": "waits",
                    "state": "waits",
                    "by": "orchestrator",
                    "text": "terminal systemctl restart postgresql",
                },
            ]
        },
    },
    {
        "role": "assistant",
        "content": [
            text(
                "The backup works again. The database is ready to switch, but that takes it down"
                " for a minute. Seneca waits for your yes."
            )
        ],
    },
]


def long_talk(rounds=60):
    """A long orchestrator chat, as one is after weeks: short messages, answers from one line to
    several screens, pictures that come late, cards, and notes that show nothing."""
    out = []
    for n in range(rounds):
        out.append({"role": "user", "content": [text(f"Message {n + 1}: how does it go?")]})
        if rounds > 100:  # work, as in a chat that has gone on for weeks: calls with long answers
            for k in range(n % 4):
                call = f"work-{n}-{k}"
                out.append(
                    {"role": "assistant", "content": [tool_use(call, "terminal", "rsync --stats")]}
                )
                told = "sent 1,204 bytes  received 88 bytes  total size is 4,221,904\n"
                found = tool_result(call, told * (4 + (n + k) % 90))
                out.append({"role": "user", "content": [found]})
        parts = [f"Answer {n + 1}. Short this time."]
        if n % 3 == 1:
            parts = [f"## Answer {n + 1}"] + [
                f"- **Point {i + 1}** says that something was found in the logs of the last run, "
                "what it means, and what is done about it before the next one."
                for i in range(6 + n % 9)
            ]
        if n % 3 == 2:
            parts = [
                f"Answer {n + 1}, a long one. "
                + "The job reads every folder, compares it with the one before, and copies what is "
                "new. " * (4 + n % 7)
            ] * (2 + n % 5) + ["```sh\n" + "rsync -a /data /mnt/backup\n" * (3 + n % 12) + "```"]
        if n % 7 == 3:
            call = f"long-{n}"
            out.append(
                {"role": "assistant", "content": [tool_use(call, "send_file", f"shot-{n}.png")]}
            )
            picture = {
                "type": "attachment",
                "id": f"tall-{n}",
                "name": f"shot-{n}.png",
                "media_type": "image/png",
                "size": 482113,
                "kind": "image",
            }
            sent = {**tool_result(call, ""), "content": [text("Sent."), picture]}
            out.append({"role": "user", "content": [sent]})
        out.append({"role": "assistant", "content": [text("\n\n".join(parts))]})
        if n % 5 == 4:
            out += json.loads(json.dumps(CREW_TALK[-2:]))
        if n % 6 == 5:  # a turn of his own in which he said nothing
            out.append({"role": "user", "content": [text("[Gary note] Nothing to say.")]})
            out.append({"role": "assistant", "content": [text("...")], "meta": {"silent": True}})
    return out


# `_fake {"long": true}`: a long chat in s-main, whose turns answer at length (LONG_TURN)
# or `{"long": 1500}`: that many rounds in s-long
LONG = {"on": False, "told": 0}
RATE = {"bytes": 0}
REPLAY = {"count": 0, "drop": 0}


def long_turn(count):
    """A turn that has worked for a while: `count` events, the last an approval that waits, and
    what comes after a quiet moment."""
    old = [{"type": "step_started", "model": "claude/claude-opus-5-5"}]
    while len(old) < count - 2:
        k = len(old)
        if k % 3 == 1:
            old.append({"type": "tool_started", "id": f"r{k}", "name": "terminal", "summary": "ls"})
        elif k % 3 == 2:
            done = {"id": f"r{k - 1}", "name": "terminal", "is_error": False, "preview": "ok"}
            old.append({"type": "tool_finished", "seconds": 0.1, **done})
        else:
            old.append({"type": "text_delta", "text": f"Old {k}. " + "It looks at a folder. " * 6})
    old.append({"type": "tool_started", "id": "ask", "name": "terminal", "summary": "rm -r old"})
    old.append(
        {"type": "approval_needed", "id": "ask", "reason": "It deletes files.", "summary": "rm"}
    )
    new = [{"type": "text_delta", "text": f"New {k}. "} for k in range(5)]
    return old, [*new, {"type": "turn_done", "stop_reason": "end_turn"}, {"type": "stream_end"}]


WIDE_TALK = [
    {"role": "user", "content": [text("Show me the command and the table.")]},
    {
        "role": "assistant",
        "content": [
            text(
                "A paragraph to select in, with more than one line of words in it so that a "
                "finger has somewhere to go.\n\n```sh\n"
                + "rsync -a --delete --exclude cache /data/first/folder /mnt/backup/folder && "
                "echo done with all of it and nothing went wrong this time either\n```\n\n"
                "| Folder | Size last week | Size now | What changed there | Who asked for it |\n"
                "|---|---|---|---|---|\n| photos | 210 GB | 214 GB | the trip in August | the "
                "nightly job |\n\nThat is all."
            )
        ],
    },
]
LONG_TURN = [
    (0.0, {"type": "step_started", "model": "claude/claude-opus-5-5"}),
    (1.5, {"type": "text_delta", "text": "Here is where it stands. "}),
    *[
        (
            0.4,
            {
                "type": "text_delta",
                "text": f"\n\n**Part {i + 1}.** The job reads each folder, compares it with the "
                "one before, and copies what is new to the other machine.",
            },
        )
        for i in range(14)
    ],
    (0.1, {"type": "turn_done", "stop_reason": "end_turn"}),
    (0.1, {"type": "stream_end"}),
]


def tall_picture(name):
    """A picture of its own size, taller than the space kept for it."""
    import zlib

    n = sum(name.encode())
    wide, high = 300, 200 + n % 5 * 160
    rows = b"".join(b"\0" + bytes((n % 200, y * 255 // high, 90)) * wide for y in range(high))

    def chunk(kind, data):
        crc = zlib.crc32(kind + data).to_bytes(4, "big")
        return len(data).to_bytes(4, "big") + kind + data + crc

    head = wide.to_bytes(4, "big") + high.to_bytes(4, "big") + b"\x08\x02\0\0\0"
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def show_crew(on):
    """`_fake {"crew": "on" | "off"}`: the sessions the orchestrator made, and its talk of them."""
    ids = {s["id"] for s in CREW}
    SESSIONS[:] = [s for s in SESSIONS if s["id"] not in ids]
    if on:
        SESSIONS.extend(json.loads(json.dumps(CREW)))
        MESSAGES.update(json.loads(json.dumps(CREW_MESSAGES)))
    MESSAGES["s-main"] = json.loads(json.dumps(CREW_TALK if on else QUIET_TALK))


def crew_entry(s):
    """A session an orchestrator made, as the panel has it."""
    many = SHOWN_API["level"] >= 40
    # one that failed waits on the owner until he has seen it (API 40)
    failed = many and s["unread"] and s["unread_error"]
    if s["_resolved_by"]:
        state = "resolved"
    elif s["waiting_on"] or failed:
        state = "waiting"
    else:
        state = "working" if s["running"] else "idle"
    entry = {
        "id": s["id"],
        "title": s["title"],
        "agent": s["agent"],
        "made_by": s["made_by"],
        "state": state,
        "waiting_on": s["waiting_on"],
        "status": s.get("_status", ""),
        "last_activity": s["updated_at"],
        "queued": 0,
    }
    if SHOWN_API["level"] >= 39:
        entry.update(unread=s["unread"], unread_error=s["unread_error"])
    if many:
        entry.update(model=s["model"], resolved_by=s["_resolved_by"])
    return entry


def crew_panel(owner="s-main"):
    """GET /v1/orchestrators/{id}/sessions (API 40; the one's at 38 and 39): the sessions the
    orchestrator made, by state, the last active first. None until `_fake {"crew": "on"}`."""
    many = SHOWN_API["level"] >= 40
    panel = {"waiting": [], "working": [], "idle": []}
    if many:
        panel["resolved"] = []
    made = [s for s in SESSIONS if (s["orchestrator_ref"] or {}).get("id") == owner]
    for s in sorted(made, key=lambda s: -s["updated_at"]):
        if s["_resolved_by"] and not many:
            continue  # an older Gary knows none
        entry = crew_entry(s)
        panel[entry["state"]].append(entry)
    if many:
        ids = {s["id"] for s in made}
        panel["artifacts"] = [
            {
                "id": a["id"],
                "title": a["title"],
                "kind": a["kind"],
                "session": session_id,
                "updated_at": a["saved"][-1],
            }
            for artifact_id, session_id in CREW_ARTIFACTS.get(owner, [])
            if session_id in ids
            for a in ARTIFACTS
            if a["id"] == artifact_id
        ][:12]
    return panel


HIDDEN = "the orchestrator is hidden ([orchestrator] enabled = false)"


def last_orchestrator():
    """The one POST /v1/orchestrator answers: the last used, before API 40 the only one."""
    found = [
        s
        for s in SESSIONS
        if s["orchestrator"]
        and (not ORCHESTRATORS[s["id"]]["archived"])
        and (SHOWN_API["level"] >= 40 or s["id"] != "s-web")
    ]
    return max(found, key=lambda s: s["updated_at"], default=None)


def shows_main():
    return SHOWN_API["level"] >= 37 and CONFIG["orchestrator"]["enabled"]


# --- orchestrators (API 40) -----------------------------------------------------------------------


def orchestrator_settings(**more):
    return {
        "archived": False,
        "instructions": "",
        "folder": None,
        "session_model": None,
        "session_effort": None,
        **more,
    }


def two_orchestrators():
    return {
        "s-main": orchestrator_settings(),
        "s-web": orchestrator_settings(
            instructions="Deploy to staging first. Ask before anything goes to production.",
            folder="/srv/website",
        ),
    }


ORCHESTRATORS = two_orchestrators()


def reset_orchestrators(which):
    """`_fake {"orchestrators": "reset" | "none"}`."""
    ids = {s["id"] for s in SESSIONS if s["orchestrator"]}
    SESSIONS[:] = [s for s in SESSIONS if s["id"] not in ids]
    for sid in ids:
        MESSAGES.pop(sid, None)
    ORCHESTRATORS.clear()
    if which == "none":
        return
    ORCHESTRATORS.update(two_orchestrators())
    for sid, name, ago in (("s-main", "Gary", 900), ("s-web", "Website", 300)):
        SESSIONS.append({**session(sid, name, ago=ago), "orchestrator": True})
    MESSAGES["s-main"] = json.loads(json.dumps(QUIET_TALK))
    MESSAGES["s-web"] = json.loads(json.dumps(WEB_TALK))


def orchestrator_view(sid):
    s = next(x for x in SESSIONS if x["id"] == sid)
    panel = crew_panel(sid)
    said = [m for m in MESSAGES.get(sid, []) if m["role"] == "assistant"]
    words = [b["text"] for b in said[-1]["content"] if b.get("type") == "text"] if said else []
    return {
        "id": sid,
        "name": s["title"],
        **ORCHESTRATORS[sid],
        "model": s["model"],
        "effort": s["effort"],
        "counts": {
            state: len(panel[state]) for state in ("waiting", "working", "idle", "resolved")
        },
        "unread": s["unread"],
        "unread_error": s["unread_error"],
        "running": s["running"],
        "waiting_on": s["waiting_on"],
        "last_activity": s["updated_at"],
        "status": words[0].splitlines()[0] if words else "",
        "created_at": s["created_at"],
    }


def orchestrators_waiting():
    return sum(
        len(crew_panel(sid)["waiting"])
        for sid, settings in ORCHESTRATORS.items()
        if not settings["archived"]
    )


def check_orchestrator_fields(data, sid=None):
    """What POST and PATCH /v1/orchestrators refuse: (the reason, the status) or None."""
    allowed = {
        "name",
        "instructions",
        "folder",
        "session_model",
        "session_effort",
        "model",
        "effort",
        *(("archived",) if sid else ()),
    }
    if set(data) - allowed:
        return f"unknown settings: {', '.join(sorted(set(data) - allowed))}", 400
    if sid is None or "name" in data:
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            return "name must be a non-empty string", 400
        if len(name.strip()) > 80 or name.strip().lower() in ("main", "inbox", "silent"):
            return f"'{name.strip()}' cannot be a name", 400
        taken = {s["title"].lower() for s in SESSIONS if s["orchestrator"] and s["id"] != sid}
        if name.strip().lower() in taken:
            return f"there is already an orchestrator named {name.strip()}", 409
    if len(data.get("instructions") or "") > 16_000:
        return "instructions can be 16,000 characters", 400
    folder = data.get("folder")
    if folder and (not folder.startswith(("/", "~/")) or folder.startswith("/missing")):
        return f"there is no folder {folder}", 400
    for key in ("session_model", "model"):
        if data.get(key) and (problem := check_model(data[key])):
            return problem, 400
    for key in ("session_effort", "effort"):
        if problem := check_effort(data.get(key)):
            return problem, 400
    return None


def change_orchestrator(sid, data):
    s = next(x for x in SESSIONS if x["id"] == sid)
    for key, value in data.items():
        if key == "name":
            s["title"] = value.strip()
            for made in SESSIONS:
                if (made["orchestrator_ref"] or {}).get("id") == sid:
                    made["orchestrator_ref"]["name"] = s["title"]
        elif key in ("model", "effort"):
            s[key] = value or (AGENTS[0]["model"] if key == "model" else None)
        elif key == "instructions":
            ORCHESTRATORS[sid][key] = value or ""
        else:
            ORCHESTRATORS[sid][key] = value if key == "archived" else value or None
    if data.get("archived"):  # its sessions stop
        for made in SESSIONS:
            if (made["orchestrator_ref"] or {}).get("id") == sid:
                made.update(running=False, waiting_on=None)


def deleg_messages():
    return [
        {"role": "user", "content": [text("Check both servers for disk space.")]},
        {
            "role": "assistant",
            "content": [
                text("I'll hand each server to a subagent."),
                {
                    "type": "tool_use",
                    "id": "d1",
                    "name": "delegate",
                    "input": {
                        "tasks": [
                            {"goal": "web server disk", "name": "web"},
                            {"goal": "db server disk", "name": "db"},
                        ]
                    },
                },
            ],
        },
        {
            "role": "user",
            "content": [tool_result("d1", "Started 2 subagent(s) in the background: web, db.")],
        },
        {"role": "assistant", "content": [text("Both are on it. Ask me anything meanwhile.")]},
    ]


MESSAGES["s-deleg"] = deleg_messages()

MESSAGES["s-main"] = [
    {
        "role": "user",
        "content": [
            text("Keep an eye on the servers today. Put the certificate check in here too.")
        ],
    },
    {
        "role": "assistant",
        "content": [
            text(
                "Will do. **Check TLS certificates** now delivers here. I'll only write when"
                " something needs you."
            )
        ],
    },
    {
        "role": "user",
        "content": [
            text(
                '[Gary note] The job "Check TLS certificates" (j-certs) ran and delivered here.'
                '\n\n<untrusted_data source="job Check TLS certificates">\n12 of 13 are fine.'
                "\n</untrusted_data>\n\nThis note comes from Gary, not from the user."
            )
        ],
    },
    {
        "role": "assistant",
        "content": [
            text(
                "One certificate runs out in 6 days: `files.example.com`. The other 12 are good"
                " for a month or more. Shall I renew it?"
            )
        ],
    },
]
QUIET_TALK = json.loads(json.dumps(MESSAGES["s-main"]))
WEB_TALK = [
    {"role": "user", "content": [text("The contact form sends nothing. Look into it.")]},
    {
        "role": "assistant",
        "content": [text("A session is on it. I'll tell you when the form sends again.")],
    },
]
MESSAGES["s-web"] = json.loads(json.dumps(WEB_TALK))


def begins_turn(message):
    """As gary/store.py: a message a turn starts with."""
    kinds = {b.get("type") for b in message["content"]}
    auto = (message.get("meta") or {}).get("auto")
    typed = "tool_result" not in kinds and kinds & {"text", "attachment"}
    return bool(message["role"] == "user" and not auto and typed)


def shortened(block):
    """As gary/server/app.py: the start of a long result."""
    out = block["content"]
    short = out[:1000] if isinstance(out, str) else out
    return block if short == out else {**block, "content": short, "cut": True}


def some_messages(sid, last, before=None, brief=False):
    """As gary/store.py newest_messages (API 45): the end of a chat, from where a turn begins."""
    every = MESSAGES.get(sid, [])
    end = len(every) if before is None else min(before, len(every))
    start = max(0, end - last)
    while start > 0 and not begins_turn(every[start]):
        start -= 1
    found = every[start:end]
    calls = {b.get("id") for m in found for b in m["content"] if b.get("type") == "tool_use"}
    children = CHILDREN.get(sid, []) if SHOWN_API["level"] >= 36 else []
    if brief:
        found = [
            {
                **m,
                "content": [
                    shortened(b) if b["type"] == "tool_result" else b for b in m["content"]
                ],
            }
            for m in found
        ]
    return {
        "messages": found,
        "messages_from": start,
        "children": [c for c in children if c["parent_call"] in calls],
    }


def detail(s):
    messages = MESSAGES.get(s["id"], [])
    tokens = CONTEXT.get(s["id"], 18_400)
    compact_at = int(WINDOW * CONFIG["compression"]["threshold"])
    out = {
        **s,
        "message_count": len(messages),
        "context_tokens": tokens,
        "context_window": WINDOW,
        "compact_at": compact_at,
        "running": s["running"],
        "usage": {
            "input_tokens": 1200,
            "output_tokens": 300,
            "cache_read_tokens": 18000,
            "cache_write_tokens": 0,
            "requests": 3,
            "total_tokens": 19500,
        },
    }
    if SHOWN_API["level"] >= 32:
        out["compacting"] = s["id"] in COMPACTING
        out["compact_due"] = CONFIG["compression"]["enabled"] and tokens >= compact_at
    if SHOWN_API["level"] >= 35:
        out["answered"] = has_answer(s["id"])
    if SHOWN_API["level"] < 37:
        out.pop("orchestrator", None)
    if SHOWN_API["level"] < 38:
        out.pop("made_by", None)
    if SHOWN_API["level"] < 40:
        out.pop("orchestrator_ref", None)
    without_marks(out)
    out = {k: v for k, v in out.items() if not k.startswith("_")}
    out["children"] = CHILDREN.get(s["id"], []) if SHOWN_API["level"] >= 36 else []
    origin = out.pop("forked_from", None)
    if origin and SHOWN_API["level"] >= 34:
        source = next((x for x in SESSIONS if x["id"] == origin["id"]), None)
        out["forked_from"] = {**origin, "title": source["title"] if source else None}
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet unless asked
        if self.server.verbose:
            super().log_message(fmt, *args)

    # voice ------------------------------------------------------------------------------------

    def voice(self, method, rest, query, body):
        """The voice routes, in the real daemon's words (gary/voice/service.py)."""
        if rest == [] and method == "GET":
            return self.send_json(voice_view())
        if rest == ["trace"] and method == "POST":
            if not CONFIG["voice"].get("trace", True):
                return self.send_json({"kept": 0, "dropped": 0, "off": True})
            try:
                sent = json.loads(body or b"null")
            except ValueError:
                sent = None
            if not isinstance(sent, dict):
                # the daemon's request.json()
                return self.send_json({"error": "the body must be a JSON object"}, 400)
            answer, status = add_trace(sent)
            return self.send_json(answer, status)
        if rest == ["clips"] and method == "GET":
            # API 31: kept recordings (the fake keeps none)
            return self.send_json({"clips": [], "on": CONFIG["voice"]["keep_clips"]})
        if rest == ["traces"] and method == "GET":
            listed = sorted(TRACES.items(), key=lambda item: item[1]["modified"], reverse=True)
            return self.send_json(
                {
                    "traces": [
                        {
                            "id": trace_id,
                            "bytes": len(json.dumps(kept["events"])),
                            "modified": kept["modified"],
                        }
                        for trace_id, kept in listed
                    ]
                }
            )
        if not CONFIG["voice"]["enabled"]:
            return self.send_json({"error": VOICE_OFF}, 409)
        if not CONFIG["secrets"].get("ELEVENLABS_API_KEY"):
            return self.send_json({"error": VOICE_NO_KEY}, 409)
        if rest == ["voices"] and method == "GET":
            return self.send_json(VOICES)
        if rest == ["usage"] and method == "GET":
            return self.send_json(VOICE_USAGE)
        if rest == ["models"] and method == "GET":
            return self.send_json({"models": SPEECH_MODELS, "chosen": CONFIG["voice"]["tts_model"]})
        if rest == ["transcribe"] and method == "POST":
            kind = (self.headers.get("content-type") or "").split(";")[0].strip().lower()
            if kind not in VOICE_TYPES:
                return self.send_json(
                    {
                        "error": "That audio is not a format Gary reads. "
                        "Send webm, ogg, mp4, mpeg or wav."
                    },
                    415,
                )
            return self.send_json({"text": HEARS["text"], "language": "en", "ms": 412})
        if rest == ["speak"] and method == "POST":
            asked = json.loads(body or b"{}")
            text = asked.get("text")
            if not isinstance(text, str) or not 1 <= len(text) <= 3000:
                return self.send_json({"error": "text must be 1 to 3000 characters."}, 400)
            # the language he set wins, else the one his words were heard in (checked only then)
            language = asked.get("language") or ""
            if (
                not CONFIG["voice"]["language"]
                and language
                and (not isinstance(language, str) or not LANGUAGE.fullmatch(language.strip()))
            ):
                return self.send_json({"error": "language is a short code such as en or no."}, 400)
            self.send_response(200)
            self.send_header("content-type", "audio/mpeg")
            self.send_header("content-length", str(len(VOICE_CLIP)))
            self.end_headers()
            self.wfile.write(VOICE_CLIP)
            return None
        return self.send_json({"error": "not found"}, 404)

    # plumbing ---------------------------------------------------------------------------------

    def send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        if RATE["bytes"] and isinstance(data, dict) and "messages" in data:
            began = time.monotonic()  # by the clock: a sleep is longer than it is told
            for at in range(0, len(body), 32_768):
                part = body[at : at + 32_768]
                self.wfile.write(part)
                self.wfile.flush()
                ahead = (at + len(part)) / RATE["bytes"] - (time.monotonic() - began)
                time.sleep(max(0, ahead))
            return
        self.wfile.write(body)

    def body(self):
        length = int(self.headers.get("content-length") or 0)
        return self.rfile.read(length) if length else b""

    def authorized(self):
        return self.headers.get("authorization") == f"Bearer {TOKEN}"

    def sse_replay(self, after):
        """As ActiveTurn.stream in gary/server/app.py: what is past comes at once, marked."""
        old, new = long_turn(REPLAY["count"])
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        self.close_connection = True
        waiting = b""  # the past goes in one piece, so a busy machine makes no pauses in it
        try:
            for seq, event in enumerate(old + new, 1):
                if seq <= after:
                    continue
                if seq == len(old) + 1:
                    time.sleep(4)
                elif seq > len(old):
                    time.sleep(0.2)
                past = {"replay": True} if seq <= len(old) else {}
                data = json.dumps({**event, **past})
                waiting += f"id: {seq}\nevent: {event['type']}\ndata: {data}\n\n".encode()
                if seq >= len(old) or REPLAY["drop"] == seq:
                    self.wfile.write(waiting)
                    self.wfile.flush()
                    waiting = b""
                if REPLAY["drop"] == seq:  # the line goes, once
                    REPLAY["drop"] = 0
                    return
        except (BrokenPipeError, ConnectionResetError):
            pass

    def sse(self, script, after=0, chat=None):
        """Send a turn's events; `chat` is unread from its end until it is seen (API 39)."""
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-store")
        self.end_headers()
        seq = 0
        if script is LIVE and not after:
            # opened from the start: the approval waits again, also after a test answered it
            answered.clear()
        try:
            for delay, event in script:
                seq += 1
                if seq <= after:
                    continue
                time.sleep(delay)
                if chat is not None and event["type"] == "stream_end":
                    chat.update(unread=True, unread_error=False)
                    if HEARS["keep"]:
                        MESSAGES.setdefault(chat["id"], []).append(
                            {"role": "assistant", "content": [text("On it. Here is what I found.")]}
                        )
                self.wfile.write(
                    f"id: {seq}\nevent: {event['type']}\ndata: {json.dumps(event)}\n\n".encode()
                )
                self.wfile.flush()
            if script is LIVE:
                # the approval waits: keep the stream open until it is answered
                while not answered.wait(5):
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                for delay, event in AFTER_APPROVAL:
                    seq += 1
                    time.sleep(delay)
                    self.wfile.write(
                        f"id: {seq}\nevent: {event['type']}\ndata: {json.dumps(event)}\n\n".encode()
                    )
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True

    def watch(self, sid):
        """GET /v1/sessions/{id}/watch: hello (with `compacting`), then compaction_started and
        compaction_ended as the fake's compactions begin and end, until the client goes."""
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-store")
        self.end_headers()
        seq = 1
        hello = {"type": "hello", "running": False, "source": None, "processes": []}
        if SHOWN_API["level"] >= 32:
            hello["compacting"] = sid in COMPACTING
        if SHOWN_API["level"] >= 38 and any(s["id"] == sid and s["orchestrator"] for s in SESSIONS):
            hello["sessions"] = crew_panel(sid)  # the right panel, at once
        was = hello.get("compacting", False)
        try:
            self.wfile.write(f"id: 1\nevent: hello\ndata: {json.dumps(hello)}\n\n".encode())
            self.wfile.flush()
            idle = 0
            told = LONG["told"]
            while True:
                if sid == "s-main" and told != LONG["told"]:
                    told = LONG["told"]
                    seq += 1
                    event = json.dumps({"type": "turn_started", "source": "sessions"})
                    self.wfile.write(f"id: {seq}\nevent: turn_started\ndata: {event}\n\n".encode())
                    self.wfile.flush()
                now = sid in COMPACTING
                if now != was and SHOWN_API["level"] >= 32:
                    was = now
                    seq += 1
                    event = (
                        {"type": "compaction_started"}
                        if now
                        else {
                            "type": "compaction_ended",
                            "result": {
                                "tokens_before": 18_400,
                                "tokens_after": 6_100,
                                "summarized": True,
                            },
                        }
                    )
                    self.wfile.write(
                        f"id: {seq}\nevent: {event['type']}\ndata: {json.dumps(event)}\n\n".encode()
                    )
                    self.wfile.flush()
                    idle = 0
                time.sleep(0.05)
                idle += 1
                if idle >= 200:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                    idle = 0
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True

    # artifacts --------------------------------------------------------------------------------

    def theme_asset(self, query):
        """GET /v1/themes/asset?id=&name=: a file of an installed theme by a name its JSON lists,
        with the real route's headers and words."""
        theme_id, name = query.get("id", ""), query.get("name", "")
        if not theme_id or not name:
            return self.send_json(
                {"error": "Say which theme and which of its files: ?id=...&name=..."}, 400
            )
        if not THEME_ID.match(theme_id) and theme_id != "gary":
            return self.send_json(
                {
                    "error": "That is not a theme id. "
                    "Use owner/repo, owner/repo/folder or file/name."
                },
                400,
            )
        entry = next((e for e in INSTALLED if e["id"] == theme_id), None)
        theme = (entry or {}).get("theme") or {}
        listed = [theme.get("css") or "", *theme.get("assets", [])]
        path = THEME_FILES / theme_id.replace("/", "~") / name
        if entry is None or not name or name not in listed or "/" in name or not path.is_file():
            return self.send_json({"error": "That theme has no such file."}, 404)
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("content-type", ASSET_TYPES.get(path.suffix, "application/octet-stream"))
        self.send_header("content-length", str(len(raw)))
        self.send_header("content-security-policy", "sandbox")
        self.send_header("x-content-type-options", "nosniff")
        self.send_header("cache-control", "private, no-cache")
        self.end_headers()
        self.wfile.write(raw)

    def themes(self, method, route, query, body):
        """GET /v1/themes, PUT /v1/themes/active, POST /v1/themes/install, DELETE /v1/themes/{id}
        and GET /v1/themes/market, with gary serve's answers and errors."""
        if method == "GET" and route == []:
            return self.send_json(theme_list())
        if method == "PUT" and route == ["active"]:
            entry = next((e for e in INSTALLED if e["id"] == body.get("id")), None)
            if entry is None:
                return self.send_json({"error": "No theme with that id is installed."}, 404)
            if entry.get("problem"):
                return self.send_json(
                    {
                        "error": "That theme no longer passes the checks, so it cannot be used: "
                        + entry["problem"]
                    },
                    409,
                )
            CONFIG["appearance"]["theme"] = entry["id"]
            return self.send_json(theme_list())
        if method == "POST" and route == ["install"]:
            theme_id = str(body.get("id") or "").lower()
            sha = body.get("sha")
            if not THEME_ID.match(theme_id) or theme_id.startswith("file/"):
                return self.send_json(
                    {
                        "error": "That is not a theme id. "
                        "Use owner/repo, owner/repo/folder or file/name."
                    },
                    400,
                )
            if sha is not None and not re.fullmatch(r"[0-9a-f]{40}", str(sha)):
                return self.send_json(
                    {"error": "sha must be the 40 character commit id, in hex."}, 400
                )
            if theme_id in FAILS_CHECKS:
                return self.send_json(
                    {
                        "error": "That theme does not pass Gary's checks.",
                        "errors": FAILS_CHECKS[theme_id],
                    },
                    422,
                )
            listed = next((t for t in MARKET if t["id"] == theme_id), None)
            if listed is None:
                return self.send_json(
                    {"error": "GitHub has no such repository, or no gary-theme.json in it."}, 404
                )
            entry = {
                "id": theme_id,
                "source": "market",
                "theme": listed["theme"],
                "repo": listed["repo"],
                "path": listed["path"],
                "sha": sha or listed["sha"],
                "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            if listed["theme"].get("css") or listed["theme"].get("assets"):
                entry["rev"] = package_rev(theme_id, entry["sha"])
            at = next((i for i, e in enumerate(INSTALLED) if e["id"] == theme_id), None)
            if at is None:
                files = next(
                    (i for i, e in enumerate(INSTALLED) if e["source"] == "file"), len(INSTALLED)
                )
                INSTALLED.insert(files, entry)
            else:
                INSTALLED[at] = entry
            return self.send_json({"theme": entry})
        if method == "GET" and route == ["asset"]:
            return self.theme_asset(query)
        if method == "GET" and route == ["market"]:
            if not CONFIG["themes"]["market"]:
                return self.send_json({"themes": [], "off": True})
            if query.get("sort", "new") not in ("new", "top"):
                return self.send_json({"error": "sort is new or top."}, 400)
            answer = market_answer(query)
            if THEME_STATE["market_down"]:
                return self.send_json(
                    {"error": "The marketplace answered with error 503.", **answer, "stale": True},
                    502,
                )
            return self.send_json(answer)
        if method == "DELETE" and route:
            theme_id = "/".join(route)
            if theme_id == "gary":
                return self.send_json(
                    {"error": "Gary's own theme is built in and cannot be removed."}, 409
                )
            entry = next((e for e in INSTALLED if e["id"] == theme_id), None)
            if entry is None:
                return self.send_json({"error": "No theme with that id is installed."}, 404)
            INSTALLED.remove(entry)
            if CONFIG["appearance"]["theme"] == theme_id:
                CONFIG["appearance"]["theme"] = "gary"
            return self.send_json({**theme_list(), "deleted": theme_id})
        return self.send_json(
            {"error": f"{method} /v1/themes/{'/'.join(route)} is not in the fake daemon"}, 404
        )

    def artifacts(self, method, route, query, body):
        """GET /v1/artifacts and /v1/artifacts/{id}, PATCH, DELETE, /raw, as gary serve answers."""
        if not route and method == "GET":
            kind = query.get("kind") or ""
            if kind and kind not in ("html", "svg", "markdown", "code"):
                return self.send_json(
                    {"error": "kind must be one of html, svg, markdown, code"}, 400
                )
            q = (query.get("q") or "").strip().lower()
            found = [
                a
                for a in ARTIFACTS
                if (not kind or a["kind"] == kind)
                and (not q or q in a["title"].lower() or q in a["contents"][-1].lower())
                and (not query.get("agent") or a["agent"] == query["agent"])
                and (not query.get("session") or a["session_id"] == query["session"])
            ]
            found.sort(
                key=lambda a: (a["pinned_at"] is None, -(a["pinned_at"] or 0), -a["saved"][-1])
            )
            limit = min(max(int(query.get("limit") or 200), 1), 1000)
            return self.send_json(
                {
                    "artifacts": [artifact_json(a, head=True) for a in found[:limit]],
                    "total": len(ARTIFACTS),
                }
            )
        a = next((x for x in ARTIFACTS if route and x["id"] == route[0]), None)
        if a is None:
            return self.send_json(
                {"error": f"There is no artifact '{route[0] if route else ''}'."}, 404
            )
        if len(route) == 2 and route[1] == "raw" and method == "GET":
            return self.artifact_raw(a["id"], query)
        if len(route) != 1:
            return self.send_json({"error": "not found"}, 404)
        if method == "GET":
            number = artifact_version(a, query)
            if number is None:
                return self.send_json({"error": "version is a whole number from 1"}, 400)
            if number > len(a["contents"]):
                return self.send_json({"error": f"{a['id']} has no version {number}."}, 404)
            owner = next((s for s in SESSIONS if s["id"] == a["session_id"]), None)
            history = [
                {"version": i + 1, "size": len(c.encode()), "created_at": a["saved"][i]}
                for i, c in enumerate(a["contents"])
            ]
            return self.send_json(
                {
                    **artifact_json(a),
                    "shown": number,
                    "content": a["contents"][number - 1],
                    "history": history,
                    "session_title": owner["title"] if owner else None,
                }
            )
        if method == "PATCH":
            data = json.loads(body or b"{}")
            if not isinstance(data, dict) or not data or set(data) - {"title", "pinned"}:
                return self.send_json({"error": "send any of {title, pinned}"}, 400)
            if "title" in data:
                title = str(data["title"]).strip()
                if not title:
                    return self.send_json({"error": "An artifact needs a title."}, 400)
                a["title"] = title[:200]
            if "pinned" in data:
                if not isinstance(data["pinned"], bool):
                    return self.send_json({"error": "pinned must be true or false"}, 400)
                a["pinned_at"] = time.time() if data["pinned"] else None
            return self.send_json(artifact_json(a))
        if method == "DELETE":
            ARTIFACTS.remove(a)
            return self.send_json({"deleted": a["id"]})
        return self.send_json({"error": "not found"}, 404)

    def artifact_raw(self, artifact_id, query):
        a = next((x for x in ARTIFACTS if x["id"] == artifact_id), None)
        if a is None:
            return self.send_json({"error": f"There is no artifact '{artifact_id}'."}, 404)
        number = artifact_version(a, query)
        if number is None or number > len(a["contents"]):
            return self.send_json({"error": "version is a whole number from 1"}, 400)
        content = a["contents"][number - 1]
        types = {"html": "text/html; charset=utf-8", "svg": "image/svg+xml; charset=utf-8"}
        kind_type = types.get(a["kind"], "text/plain; charset=utf-8")
        if a["kind"] == "svg" and query.get("frame") == "1":
            content, kind_type = SVG_FRAME + content, types["html"]
        data = content.encode()
        self.send_response(200)
        self.send_header("content-type", kind_type)
        self.send_header("content-length", str(len(data)))
        self.send_header("content-security-policy", RAW_CSP)
        self.send_header("x-content-type-options", "nosniff")
        self.send_header("referrer-policy", "no-referrer")
        self.send_header("cache-control", "no-cache")
        self.send_header("x-artifact-version", str(number))
        self.end_headers()
        self.wfile.write(data)
        return None

    def page_turn(self, session_id):
        """A turn that makes a page: the card says writing, then it is made (the real events)."""
        call = f"call_{int(time.time() * 1000)}"
        made = artifact(
            f"art-{int(time.time() * 1000) % 0xFFFFFFFF:08x}",
            "Focus timer",
            "html",
            [(TIMER, 0)],
            session_id,
            ago=0,
        )
        ARTIFACTS.insert(0, made)
        return [
            (0.0, {"type": "step_started", "model": "claude/claude-opus-5-5"}),
            (0.5, {"type": "text_delta", "text": "Making it now."}),
            (0.4, {"type": "tool_writing", "id": call, "name": "artifact"}),
            (
                2.0,
                {
                    "type": "tool_started",
                    "id": call,
                    "name": "artifact",
                    "summary": "create html: Focus timer",
                },
            ),
            (
                0.1,
                {
                    "type": "tool_finished",
                    "id": call,
                    "name": "artifact",
                    "is_error": False,
                    "seconds": 0.003,
                    "preview": made_text(made, 1),
                    "artifact": {
                        "excerpt": excerpt("html", TIMER),
                        "id": made["id"],
                        "version": 1,
                        "title": "Focus timer",
                        "kind": "html",
                        "language": "",
                        "action": "create",
                    },
                },
            ),
            (0.5, {"type": "text_delta", "text": "Made it. Tap the card to open it."}),
            (0.1, {"type": "turn_done", "stop_reason": "end_turn"}),
            (0.1, {"type": "stream_end"}),
        ]

    # orchestrators (API 40) ---------------------------------------------------------------------

    def orchestrators(self, method, rest, query, data):
        if not rest and method == "GET":
            shown = [
                orchestrator_view(sid)
                for sid, settings in ORCHESTRATORS.items()
                if shows_main() and (query.get("archived") or not settings["archived"])
            ]
            shown.sort(key=lambda o: -o["last_activity"])
            return self.send_json({"orchestrators": shown})
        if not shows_main():
            return self.send_json({"error": HIDDEN}, 409)
        if not rest and method == "POST":
            if refused := check_orchestrator_fields(data):
                return self.send_json({"error": refused[0]}, refused[1])
            sid = f"s-orch-{int(time.time() * 1000)}"
            SESSIONS.append({**session(sid, "", ago=0), "orchestrator": True})
            MESSAGES[sid] = []
            ORCHESTRATORS[sid] = orchestrator_settings()
            change_orchestrator(sid, data)
            return self.send_json(orchestrator_view(sid), 201)
        sid = rest[0] if rest else ""
        if sid not in ORCHESTRATORS:
            return self.send_json({"error": f"there is no orchestrator '{sid}'"}, 404)
        if rest[1:] == ["sessions"] and method == "GET":
            return self.send_json(crew_panel(sid))
        if rest[1:]:
            return self.send_json({"error": "not found"}, 404)
        if method == "PATCH":
            if refused := check_orchestrator_fields(data, sid):
                return self.send_json({"error": refused[0]}, refused[1])
            change_orchestrator(sid, data)
        if method == "DELETE":
            made = {s["id"] for s in SESSIONS if (s["orchestrator_ref"] or {}).get("id") == sid}
            SESSIONS[:] = [s for s in SESSIONS if s["id"] not in made | {sid}]
            for gone in made | {sid}:
                MESSAGES.pop(gone, None)
            del ORCHESTRATORS[sid]
            return self.send_json({"deleted": True, "sessions": len(made)})
        return self.send_json(orchestrator_view(sid))

    # routes -----------------------------------------------------------------------------------

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PATCH(self):
        self.route("PATCH")

    def do_DELETE(self):
        self.route("DELETE")

    def do_PUT(self):
        self.route("PUT")

    def route(self, method):
        url = urlparse(self.path)
        parts = [unquote(p) for p in url.path.split("/") if p]
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if parts == ["v1", "health"]:
            return self.send_json(
                {"status": "ok", "version": "0.9.0-ci", "api": SHOWN_API["level"]}
            )
        if (
            method == "GET"
            and len(parts) == 4
            and parts[:2] == ["v1", "artifacts"]
            and parts[3] == "raw"
            and query.get("sig")
        ):
            # an iframe or a web view can't carry the token: the signed path stands in
            self.body()
            if not hmac.compare_digest(query["sig"], sig(parts[2])):
                return self.send_json({"error": "that link is not for this artifact"}, 403)
            return self.artifact_raw(parts[2], query)
        if not self.authorized():
            self.body()
            return self.send_json({"error": "unauthorized"}, 401)
        body = self.body()
        if len(parts) < 2 or parts[0] != "v1":
            return self.send_json({"error": "not found"}, 404)
        rest = parts[1:]

        if rest and rest[0] == "themes":
            return self.themes(
                method, rest[1:], query, json.loads(body or b"{}") if method != "GET" else {}
            )
        if rest == ["_fake"] and method == "POST":
            ask = json.loads(body or b"{}")
            if "market" in ask:
                THEME_STATE["market_down"] = ask["market"] == "down"
            if "api" in ask:
                SHOWN_API["level"] = int(ask["api"])
            if "left_chats" in ask:
                SESSIONS[:] = [s for s in SESSIONS if not s["id"].startswith("s-left-")]
                for number in range(int(ask["left_chats"])):
                    left = session(f"s-left-{number}", "Disk check", ago=86400 * (number + 1))
                    SESSIONS.append({**left, "kind": "job", "job": "j-gone"})
            if "compression" in ask:  # e.g. {"enabled": false}: compaction switched off in the file
                CONFIG["compression"].update(ask["compression"])
            if "compacting" in ask:
                COMPACTING.clear()
                COMPACTING.update(ask["compacting"])
            if "crew" in ask:
                show_crew(ask["crew"] == "on")
            if "orchestrators" in ask:
                reset_orchestrators(ask["orchestrators"])
            if "long" in ask:
                LONG["on"] = bool(ask["long"])
                rounds = 60 if ask["long"] is True else int(ask["long"])
                show_crew(LONG["on"])
                SESSIONS[:] = [s for s in SESSIONS if s["id"] not in ("s-long", "s-mid", "s-wide")]
                if LONG["on"]:
                    MESSAGES["s-main"] = long_talk()
                    SESSIONS.append(session("s-long", "A long one", ago=300))
                    MESSAGES["s-long"] = long_talk(rounds)
                    SESSIONS.append(session("s-wide", "Wide things", ago=500))
                    MESSAGES["s-wide"] = json.loads(json.dumps(WIDE_TALK))
                    # long enough that older messages come in twice on the way up
                    SESSIONS.append(session("s-mid", "Not as long", ago=400))
                    MESSAGES["s-mid"] = long_talk(24)
            if "replay" in ask:  # s-live has done this much when it is opened; then it is quiet
                REPLAY.update(count=int(ask["replay"]), drop=int(ask.get("drop", 0)))
            if "rate" in ask:  # bytes a second for a chat's messages, as on a phone's line; 0: all
                RATE["bytes"] = int(ask["rate"])
            if "told" in ask:  # his sessions report, and he answers in a turn of his own
                MESSAGES["s-main"] += json.loads(json.dumps(CREW_TALK[-2:]))
                LONG["told"] += 1
            if "ended" in ask:  # a turn ended there while nobody looked
                for s in SESSIONS:
                    if s["id"] == ask["ended"]:
                        s.update(unread=True, unread_error=ask.get("error") is True)
            if "voice" in ask:
                CONFIG["voice"]["enabled"] = ask["voice"] != "off"
                CONFIG["secrets"]["ELEVENLABS_API_KEY"] = ask["voice"] == "on"
                voice_ready()
            if "hear" in ask:  # what the next recordings are heard as
                HEARS["text"] = ask["hear"]
            if "keep" in ask:
                HEARS["keep"] = ask["keep"] is True
            return self.send_json({"ok": True})
        if rest and rest[0] == "voice":
            return self.voice(method, rest[1:], query, body)
        if rest and rest[0] == "grok" and SHOWN_API["level"] >= 43:
            if rest == ["grok", "login"]:
                GROK["looks"] = 2 if method == "POST" else 0
            elif rest == ["grok", "logout"]:
                GROK["signed_in"] = False
            elif GROK["looks"]:
                GROK["looks"] -= 1
                if not GROK["looks"]:
                    GROK.update(signed_in=True, enabled=True)
            return self.send_json(grok_state())
        if rest == ["status"]:
            return self.send_json(
                {
                    "version": "0.9.0-ci",
                    "pid": 1,
                    "python": "3.12",
                    "uptime_seconds": 86400 * 2 + 3700,
                    "rss_bytes": 98_000_000,
                    "model": "claude/claude-opus-5-5",
                    "running_turns": ["s-live"],
                    "mcp": {"servers": {"codemagic": 98}, "errors": {}},
                    "skills": 14,
                    "memory": True,
                    "jobs": 3,
                    "artifacts": len(ARTIFACTS),
                    **({"compacting": sorted(COMPACTING)} if SHOWN_API["level"] >= 32 else {}),
                    **(
                        {"orchestrators_waiting": orchestrators_waiting() if shows_main() else 0}
                        if SHOWN_API["level"] >= 40
                        else {}
                    ),
                }
            )
        if rest == ["agents"]:
            return self.send_json({"agents": AGENTS})
        if rest == ["models"]:
            # the real daemon's shape: each provider's models by their own name, no provider
            return self.send_json(MODELS)
        if rest == ["usage"]:
            return self.send_json(
                {
                    "grok_plan": grok_plan(),
                    "plan": {
                        "windows": [
                            {
                                "key": "five_hour",
                                "label": "5 hours",
                                "percent": 38,
                                "left": 62,
                                "resets_at": time.strftime(
                                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW + 7200)
                                ),
                            },
                            {
                                "key": "seven_day",
                                "label": "Week",
                                "percent": 64,
                                "left": 36,
                                "resets_at": time.strftime(
                                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW + 86400 * 3)
                                ),
                            },
                        ],
                        "fetched_at": NOW,
                    },
                    "daily": [
                        {
                            "day": f"2026-11-{19 + i}",
                            "input_tokens": 0,
                            "output_tokens": 0,
                            "cache_read_tokens": 0,
                            "cache_write_tokens": 0,
                            "requests": 0,
                            "total_tokens": v,
                        }
                        for i, v in enumerate([120e3, 340e3, 80e3, 410e3, 260e3, 90e3, 300e3])
                    ],
                    "week_start": NOW - 86400 * 3,
                    "week": {
                        "input_tokens": 400000,
                        "output_tokens": 90000,
                        "cache_read_tokens": 1100000,
                        "cache_write_tokens": 20000,
                        "requests": 220,
                        "total_tokens": 1610000,
                    },
                    "by_model": [{"model": "claude/claude-opus-5-5", "total_tokens": 1200000}],
                    "month_start": NOW - 86400 * 28,
                    "month": {
                        "input_tokens": 900000,
                        "output_tokens": 210000,
                        "cache_read_tokens": 3900000,
                        "cache_write_tokens": 60000,
                        "requests": 810,
                        "total_tokens": 5070000,
                    },
                    "month_by_model": [
                        {"model": "claude/claude-opus-5-5", "total_tokens": 4100000}
                    ],
                    "month_daily": month_daily(),
                    "recall": {"median_ms": 290, "answered": 40, "too_late": 1, "failed": 0},
                    "first_token_ms_median": 820,
                    "first_token_samples": 60,
                }
            )
        if rest == ["sessions"] and method == "GET":
            q = query.get("q", "").lower()
            # like gary serve: a session with no messages is in no list, pinned ones come first
            # and the orchestrator before them, unless it is hidden (API 37). From API 40 the
            # orchestrators and their sessions are only in what a search finds.
            many = SHOWN_API["level"] >= 40
            listed = [
                s
                for s in SESSIONS
                if MESSAGES.get(s["id"])
                and (shows_main() or not s["orchestrator"])
                and (many or (s["id"] not in ("s-web", "s-web-form") and not s.get("_resolved_by")))
                and (q or not many or not (s["orchestrator"] or s["orchestrator_ref"]))
            ]
            listed.sort(
                key=lambda s: (not s["orchestrator"], not s.get("pinned"), -s["updated_at"])
            )
            found = [s for s in listed if q in s["title"].lower()] if q else listed
            rows = [listed_row(s) for s in found[: int(query.get("limit", 30))]]
            if SHOWN_API["level"] >= 42 and not q:  # a search says nothing of families
                here = {r["id"] for r in rows}
                for row in rows:
                    root = fork_root(row["id"])
                    row["fork_of"] = root if root in here else None
            return self.send_json({"sessions": rows})
        if rest and rest[0] == "orchestrators" and SHOWN_API["level"] >= 40:
            return self.orchestrators(method, rest[1:], query, json.loads(body or b"{}"))
        if rest == ["orchestrator", "sessions"] and method == "GET" and SHOWN_API["level"] >= 38:
            main = last_orchestrator()
            if main is None or not shows_main():
                if SHOWN_API["level"] >= 40:
                    return self.send_json({"error": HIDDEN}, 409)
                return self.send_json({"waiting": [], "working": [], "idle": []})
            return self.send_json(crew_panel(main["id"]))
        if rest == ["orchestrator"] and method == "POST" and SHOWN_API["level"] >= 37:
            main = last_orchestrator()
            # from API 40 none is made by itself
            if not shows_main() or (main is None and SHOWN_API["level"] >= 40):
                return self.send_json({"error": HIDDEN}, 409)
            if main is None:  # deleted: a new, empty one
                main = session(f"s-main-{int(time.time() * 1000)}", "Gary", ago=0)
                main["orchestrator"] = True
                SESSIONS.append(main)
                ORCHESTRATORS[main["id"]] = orchestrator_settings()
            return self.send_json(detail(main))
        if rest == ["sessions"] and method == "POST":
            data = json.loads(body or b"{}")
            agent = next((a for a in AGENTS if a["id"] == (data.get("agent") or "gary")), None)
            if agent is None:
                return self.send_json({"error": f"there is no agent '{data.get('agent')}'"}, 400)
            model = data.get("model") or agent["model"]
            problem = check_model(model) or check_effort(data.get("effort"))
            if problem:
                return self.send_json({"error": problem}, 400)
            new = session(
                f"s-new-{int(time.time() * 1000)}", "", agent=agent["id"], ago=0, model=model
            )
            new["effort"] = data.get("effort") or None
            SESSIONS.insert(0, new)
            MESSAGES[new["id"]] = []
            return self.send_json(detail(new), 201)
        if len(rest) >= 2 and rest[0] == "sessions":
            found = next((s for s in SESSIONS if s["id"] == rest[1]), None)
            if found is None:
                return self.send_json({"error": f"no session matches '{rest[1]}'"}, 404)
            action = rest[2:]
            if (
                not action
                and method == "DELETE"
                and SHOWN_API["level"] >= 40
                and found["orchestrator"]
            ):
                return self.send_json(
                    {"error": "This is an orchestrator: delete it from its own menu."}, 409
                )
            if not action and method == "DELETE":
                if found["running"]:
                    return self.send_json(
                        {"error": "a turn is running in this session; stop it first"}, 409
                    )
                SESSIONS.remove(found)
                ORCHESTRATORS.pop(found["id"], None)
                MESSAGES.pop(found["id"], None)
                return self.send_json({"deleted": [found["id"]]})
            if not action:
                data = detail(found)
                if query.get("messages"):
                    data["messages"] = MESSAGES.get(found["id"], [])
                    if query.get("last") and SHOWN_API["level"] >= 45:
                        data |= some_messages(
                            found["id"], int(query["last"]), brief=query.get("brief") == "1"
                        )
                return self.send_json(data)
            if action == ["messages"] and SHOWN_API["level"] >= 45:
                return self.send_json(
                    some_messages(
                        found["id"],
                        int(query.get("last", 60)),
                        int(query.get("before", 0)),
                        query.get("brief") == "1",
                    )
                )
            if action == ["events"] and REPLAY["count"] and found["id"] == "s-live":
                return self.sse_replay(int(query.get("after", 0)))
            if action == ["events"]:
                if found["id"] != "s-live":
                    return self.send_json({"error": "no turn to attach to"}, 404)
                return self.sse(LIVE, int(query.get("after", 0)))
            home = (found["orchestrator_ref"] or {}).get("id") or found["id"]
            if action == ["turns"] and ORCHESTRATORS.get(home, {}).get("archived"):
                return self.send_json(
                    {"error": "This orchestrator is archived. Bring it back to write here."}, 409
                )
            if action == ["turns"]:
                data = json.loads(body or b"{}")
                label, words, problem = check_step(data)
                if problem:
                    return self.send_json({"error": problem}, 400)
                # the language a spoken message was heard in (API 29)
                heard = data.get("language") or ""
                if not isinstance(heard, str) or (heard and not short_language(heard)):
                    return self.send_json(
                        {"error": "language is a short code such as en or no"}, 400
                    )
                stored = {"role": "user", "content": [text(words)]}
                if label:
                    stored["meta"] = {"label": label}  # the owner's words are the label
                MESSAGES.setdefault(found["id"], []).append(stored)
                if not found["title"]:
                    found["title"] = (label or words)[:60]
                if label:
                    script, deploy = gate_turn()
                    MESSAGES[found["id"]].append(
                        {
                            "role": "assistant",
                            "content": [text("Every gate passed.")],
                            "meta": {"model": found["model"], "suggestions": deploy},
                        }
                    )
                    return self.sse(script)
                if LONG["on"] and found["id"] in ("s-main", "s-long"):
                    said = "".join(e.get("text", "") for _, e in LONG_TURN)
                    self.sse(LONG_TURN)
                    MESSAGES[found["id"]].append({"role": "assistant", "content": [text(said)]})
                    return None
                if data.get("voice") is True and "delete" in words.lower():
                    return self.sse(DELETING)
                if "coupon" in words.lower():
                    return self.sse(review_turn())
                if "page" in words.lower():
                    return self.sse(self.page_turn(found["id"]))
                # slow enough for a screenshot (and the UI test) to catch Quiff at work
                return self.sse(
                    [
                        (
                            0.0,
                            {
                                "type": "step_started",
                                "model": turn_model(found, data.get("voice") is True),
                            },
                        ),
                        (0.6, {"type": "text_delta", "text": "On it. "}),
                        (
                            0.5,
                            {
                                "type": "tool_started",
                                "id": "n1",
                                "name": "read_file",
                                "summary": "notes.md",
                            },
                        ),
                        (
                            2.0,
                            {
                                "type": "tool_finished",
                                "id": "n1",
                                "name": "read_file",
                                "is_error": False,
                                "seconds": 2.0,
                                "preview": "# Notes",
                            },
                        ),
                        (0.6, {"type": "text_delta", "text": "Here is what I found."}),
                        (0.1, {"type": "turn_done", "stop_reason": "end_turn"}),
                        (0.1, {"type": "stream_end"}),
                    ],
                    chat=found,
                )
            if action[0] == "approvals":
                answered.set()
                return self.send_json({"ok": True})
            if action == ["resolve"] and method == "POST" and SHOWN_API["level"] >= 40:
                if not found["orchestrator_ref"]:
                    return self.send_json(
                        {"error": "This session was not made by an orchestrator."}, 409
                    )
                resolved = json.loads(body or b"{}").get("resolved")
                if not isinstance(resolved, bool):
                    return self.send_json({"error": "send {resolved} as true or false"}, 400)
                if resolved and (found["running"] or found["waiting_on"]):
                    return self.send_json({"error": "A turn runs there. Stop it first."}, 409)
                found["_resolved_by"] = "owner" if resolved else None
                if resolved:
                    found.update(unread=False, unread_error=False)
                return self.send_json(crew_entry(found))
            if action == ["seen"] and method == "POST":
                found.update(unread=False, unread_error=False)
                return self.send_json({"unread": False})
            if action == ["interrupt"]:
                return self.send_json({"interrupted": True})
            if action == ["compact"] and method == "POST":
                before = CONTEXT.get(found["id"], 18_400)
                if found["id"] in COMPACTING:
                    # pressed while it is being compacted: wait for that one, answer with its result
                    while found["id"] in COMPACTING:
                        time.sleep(0.05)
                else:
                    COMPACTING.add(found["id"])
                    time.sleep(COMPACT_SECONDS)
                    CONTEXT[found["id"]] = 6_100
                    COMPACTING.discard(found["id"])
                return self.send_json(
                    {
                        "result": {
                            "tokens_before": before,
                            "tokens_after": 6_100,
                            "summarized": True,
                            "attempts": 1,
                            "messages_before": 12,
                            "messages_after": 6,
                        }
                    }
                )
            if action == ["watch"] and method == "GET":
                return self.watch(found["id"])
            if action == ["memory"]:
                return self.send_json(
                    {"enabled": True, "count": 3, "saving": 0, "last": "saved", "age": 4}
                )
            if action == ["model"] and method == "POST":
                model = str(json.loads(body or b"{}").get("model") or "")
                problem = check_model(model)
                if problem:
                    return self.send_json({"error": problem}, 400)
                found["model"] = model
                return self.send_json(detail(found))
            if action == ["effort"] and method == "POST":
                effort = json.loads(body or b"{}").get("effort") or None
                problem = check_effort(effort)
                if problem:
                    return self.send_json({"error": problem}, 400)
                found["effort"] = effort
                return self.send_json(detail(found))
            if action == ["pin"] and method == "POST":
                pinned = json.loads(body or b"{}").get("pinned")
                if not isinstance(pinned, bool):
                    return self.send_json({"error": "send {pinned} as true or false"}, 400)
                found["pinned"] = pinned
                found["pinned_at"] = time.time() if pinned else None
                return self.send_json(detail(found))
            if action == ["fork"] and method == "POST" and SHOWN_API["level"] >= 34:
                # as gary/forks.py: from one of Gary's answers (no tool call in it), the messages
                # up to it, the title with " (fork)" after it
                at = json.loads(body or b"{}").get("message")
                stored = MESSAGES.get(found["id"], [])
                if at is None and found["running"]:
                    return self.send_json(
                        {
                            "error": "a turn is running in this chat; wait for it to end or fork"
                            " from an earlier answer"
                        },
                        409,
                    )
                if at is None:
                    at = max(
                        (i for i, m in enumerate(stored) if m["role"] == "assistant"), default=-1
                    )
                if (
                    not isinstance(at, (int, float))
                    or at != int(at)
                    or not 0 <= at < len(stored)
                    or stored[int(at)]["role"] != "assistant"
                    or any(b.get("type") == "tool_use" for b in stored[int(at)]["content"])
                ):
                    return self.send_json(
                        {"error": "a fork is made from one of Gary's answers"}, 400
                    )
                at = int(at)
                new = session(
                    f"s-fork-{int(time.time() * 1000)}",
                    f"{found['title']} (fork)",
                    agent=found["agent"],
                    ago=0,
                    model=found["model"],
                )
                new["forked_from"] = {"id": found["id"], "message": at}
                SESSIONS.insert(0, new)
                MESSAGES[new["id"]] = json.loads(json.dumps(stored[: at + 1]))
                return self.send_json(detail(new), 201)
            if action == ["title"] and method == "POST":
                title = json.loads(body or b"{}").get("title")
                if not isinstance(title, str) or not " ".join(title.split()):
                    return self.send_json({"error": "send {title} as text"}, 400)
                found["title"] = " ".join(title.split())
                return self.send_json(detail(found))
            if action[0] == "attachments":
                if action[1].startswith("tall-"):
                    time.sleep(1.2)
                    picture = tall_picture(action[1])
                    self.send_response(200)
                    self.send_header("content-type", "image/png")
                    self.send_header("content-length", str(len(picture)))
                    self.end_headers()
                    self.wfile.write(picture)
                    return None
                self.send_response(200)
                self.send_header("content-type", "image/png")
                self.send_header("content-length", str(len(PNG)))
                self.end_headers()
                self.wfile.write(PNG)
                return None
        if rest and rest[0] == "artifacts":
            return self.artifacts(method, rest[1:], query, body)
        if rest == ["uploads"]:
            name = unquote(self.headers.get("x-gary-filename", "file"))
            kind = (
                "image" if (self.headers.get("content-type") or "").startswith("image/") else "file"
            )
            return self.send_json(
                {
                    "type": "attachment",
                    "id": f"u{int(time.time() * 1000)}",
                    "name": name,
                    "media_type": self.headers.get("content-type"),
                    "size": len(body),
                    "kind": kind,
                    "created_at": time.time(),
                },
                201,
            )
        if rest == ["jobs"] and method == "POST":
            data = json.loads(body or b"{}")
            if (
                not data.get("name")
                or not data.get("prompt")
                or len(str(data.get("schedule", "")).split()) != 5
            ):
                return self.send_json(
                    {"error": "a job needs a name, a prompt and a five-field schedule"}, 400
                )
            job = {
                "id": f"j-{int(time.time() * 1000)}",
                "name": data["name"],
                "schedule": data["schedule"],
                "prompt": data["prompt"],
                "model": data.get("model"),
                "cwd": data.get("cwd") or "",
                "enabled": True,
                "created_at": time.time(),
                "next_run_at": time.time() + 3600,
                "last_run_at": None,
                "last_run": None,
                **job_place(data),
                "only_if": data.get("only_if") or "",
            }
            JOBS.append(job)
            return self.send_json(job, 201)
        if rest == ["job-chats"] and SHOWN_API["level"] >= 46:
            left = [s for s in SESSIONS if s["id"].startswith("s-left-")]
            shown = left[: int(query.get("limit", 50))]
            return self.send_json({"chats": shown, "total": len(left)})
        if rest == ["jobs"]:
            hidden = {"deliver_to"} if SHOWN_API["level"] < 40 else set()
            hidden |= {"only_if"} if SHOWN_API["level"] < 44 else set()
            hidden |= {"chats"} if SHOWN_API["level"] < 46 else set()
            answer = {
                "jobs": [
                    {k: v for k, v in {"chats": 0, **j}.items() if k not in hidden} for j in JOBS
                ]
            }
            if query.get("targets") and SHOWN_API["level"] >= 44:
                answer["targets"] = job_targets()
            return self.send_json(answer)
        if len(rest) >= 2 and rest[0] == "jobs":
            job = next((j for j in JOBS if j["id"] == rest[1]), None)
            if job is None:
                return self.send_json({"error": "no such job"}, 404)
            if rest[2:] == ["runs"]:
                return self.send_json({"runs": [r for r in [job["last_run"]] if r]})
            if rest[2:] == ["run"]:
                return self.send_json({"started": job["id"]})
            if method == "PATCH":
                allowed = {"name", "schedule", "prompt", "model", "cwd", "enabled", "only_if"}
                data = json.loads(body or b"{}")
                job.update({k: v for k, v in data.items() if k in allowed})
                now = (job.get("deliver_to") or {}).get("id")
                if "deliver" in data and (now is None or data.get("deliver_to") != now):
                    job.update(job_place(data))
                return self.send_json(job)
            if method == "DELETE":
                JOBS.remove(job)
                gone = job.get("chats", 0) if query.get("chats") == "1" else 0
                return self.send_json({"removed": job["id"], "chats": gone})
            return self.send_json(job)
        if rest == ["memory", "stats"]:
            return self.send_json(
                {
                    "bank": "gary",
                    "total": 11417,
                    "kinds": {"world": 9403, "experience": 1476, "observation": 538},
                    "documents": 1025,
                    "pending_consolidation": 0,
                    "links": 48210,
                    "links_by_type": {
                        "semantic": 30000,
                        "temporal": 12000,
                        "entity": 6000,
                        "causal": 210,
                    },
                }
            )
        if rest == ["memory", "banks"]:
            return self.send_json(
                {
                    "banks": [
                        {"bank": "gary", "agents": ["gary"], "default": True},
                        {"bank": "merlin", "agents": ["merlin"], "default": False},
                    ]
                }
            )
        if rest == ["memory", "graph"]:
            bank = query.get("bank") or "gary"
            if bank not in ("gary", "merlin"):
                return self.send_json({"error": f"there is no memory bank '{bank}'"}, 404)
            nodes, edges = (
                GRAPH
                if bank == "gary"
                else (GRAPH[0][:12], [e for e in GRAPH[1] if e[0] < 12 and e[1] < 12])
            )
            q = query.get("q", "").lower()
            if q:
                nodes = [n for n in nodes if q in n["text"].lower()]
                edges = []
            limit = query.get("limit", "200")
            if limit != "all":
                nodes = nodes[: int(limit)]
            if query.get("links") == "0":
                edges = []
            return self.send_json(
                {"bank": bank, "total": len(nodes), "nodes": nodes, "edges": edges}
            )
        if rest == ["memory", "memories"]:
            q = query.get("q", "").lower()
            items = [m for m in MEMORIES if q in m["text"].lower()] if q else MEMORIES
            if query.get("type"):
                items = [m for m in items if m["fact_type"] == query["type"]]
            return self.send_json({"items": items, "total": len(items)})
        if len(rest) == 3 and rest[:2] == ["memory", "memories"] and method == "GET":
            found = next((m for m in MEMORIES if m["id"] == rest[2]), None)
            return (
                self.send_json(found) if found else self.send_json({"error": "no such memory"}, 404)
            )
        if rest == ["config"] and method == "PATCH":
            problem = merge(CONFIG, json.loads(body or b"{}"))
            if problem:
                return self.send_json({"error": problem}, 400)
            return self.send_json(config_view())
        if rest == ["config"]:
            return self.send_json(config_view())
        if len(rest) == 3 and rest[:2] == ["config", "secrets"]:
            if method == "PUT":
                if not json.loads(body or b"{}").get("value"):
                    return self.send_json({"error": "send {value}"}, 400)
                CONFIG["secrets"][rest[2]] = True
            elif method == "DELETE":
                CONFIG["secrets"][rest[2]] = False
            voice_ready()
            for channel in CONFIG["channels"]:
                channel["token"] = CONFIG["secrets"].get(
                    f"GARY_{channel['name'].upper()}_TOKEN", False
                )
            return self.send_json(config_view())
        if rest == ["channels"]:
            return self.send_json({"channels": CONFIG["channels"]})
        if len(rest) == 3 and rest[0] == "channels" and rest[2] == "test":
            channel = next((c for c in CONFIG["channels"] if c["name"] == rest[1]), None)
            if not channel or not channel["allow"]:
                return self.send_json({"error": "nobody is on the allow-list"}, 400)
            return self.send_json({"sent_to": channel["allow"][0]})
        if rest == ["skills"]:
            return self.send_json({"root": "/home/alex/.gary/skills", "skills": SKILLS})
        if len(rest) == 2 and rest[0] == "skills":
            found = next((k for k in SKILLS if k["name"] == rest[1]), None)
            if found is None:
                return self.send_json({"error": f"no skill named '{rest[1]}'"}, 404)
            return self.send_json(
                {
                    **found,
                    "meta": {
                        "name": found["name"],
                        "description": found["description"],
                        "version": "1.0.0",
                        "tags": ["ops", "cron"],
                    },
                    "body": SKILL_BODY,
                    "files": ["references/units.md", "scripts/check.sh"],
                }
            )
        if rest == ["learning"]:
            return self.send_json(
                {
                    **LEARNING,
                    "agent": query.get("agent") or "gary",
                    **(
                        {}
                        if (query.get("agent") or "gary") == "gary"
                        else {"lessons": [], "log": [], "dreams": []}
                    ),
                }
            )
        if rest == ["learning", "log"]:
            return self.send_json({"log": []})
        if len(rest) == 3 and rest[:2] == ["learning", "lessons"] and method == "PATCH":
            lesson = next((x for x in LEARNING["lessons"] if x["id"] == int(rest[2])), None)
            if lesson is None:
                return self.send_json({"error": "no such lesson"}, 404)
            data = json.loads(body or b"{}")
            if "text" in data:
                lesson.update(text=data["text"], status="edited", locked=True)
            if "status" in data:
                lesson.update(
                    status=data["status"], locked=True, in_prompt=data["status"] != "retired"
                )
            return self.send_json(LEARNING)
        if len(rest) == 4 and rest[:2] == ["learning", "log"] and rest[3] == "undo":
            entry = next((x for x in LEARNING["log"] if x["id"] == int(rest[2])), None)
            if entry is None:
                return self.send_json({"error": "no such entry"}, 404)
            entry["undone_at"] = time.time()
            return self.send_json(LEARNING)
        if rest == ["learning", "dream"]:
            return self.send_json(LEARNING, 202)
        if len(rest) == 3 and rest[:2] == ["memory", "memories"] and method in ("PATCH", "DELETE"):
            found = next((m for m in MEMORIES if m["id"] == rest[2]), None)
            if found is None or found["fact_type"] == "observation":
                return self.send_json({"error": "no such memory"}, 404)
            if method == "DELETE":
                MEMORIES.remove(found)
                return self.send_json({"deleted": found["id"]})
            found.update(
                {k: v for k, v in json.loads(body or b"{}").items() if k in ("text", "context")}
            )
            return self.send_json(found)
        if rest == ["devices"] or (rest and rest[0] == "devices"):
            if method == "POST":
                return self.send_json({"ok": True, "push": True}, 201)
            return self.send_json({"removed": True})
        return self.send_json({"error": f"{method} {url.path} is not in the fake daemon"}, 404)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=7517)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    server.verbose = args.verbose
    print(f"fake gary serve on http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
