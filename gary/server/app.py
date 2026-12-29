"""The HTTP API of ``gary serve``. The terminal uses it today; the desktop and phone apps later.

Every request needs ``Authorization: Bearer <token>``, except ``GET /v1/health``.

    GET  /v1/health                               is anything there, its version and API level
    GET  /v1/status                               version, uptime, memory, MCP servers, turns
    GET  /v1/models                               providers and models for a picker, and efforts
    GET  /v1/agents                               the agents in this Gary: name, colour, model,
                                                  effort, bank, and state (idle, working,
                                                  offline)
    GET  /v1/sessions?limit=20&q=text             list (pinned first), or search with q; each
                                                  says `pinned` and `pinned_at`, and
                                                  `answered`: Gary has answered in it
    POST /v1/sessions                             {model?, cwd?, effort?, agent?}
    GET  /v1/sessions/{id}?messages=1             id or part of it; "latest" for the newest.
                                                  &last=N: only its newest messages, N or a few
                                                  more (from where a turn begins), with
                                                  `messages_from`, the number of the first (0:
                                                  there are no older); &brief=1: long tool
                                                  results and arguments are cut
    GET  /v1/sessions/{id}/messages?before=I&last=N  the ones before number I, the same way:
                                                  {messages, messages_from, children}
    DELETE /v1/sessions/{id}                      delete it for good: messages, compactions,
                                                  its subagents' sessions and its files (409
                                                  while a turn runs). Usage stays, unlinked;
                                                  memories made from it stay in the bank
    POST /v1/sessions/{id}/pin                    {pinned}: keep it at the top of the lists
    POST /v1/sessions/{id}/title                  {title}: rename it (1-200 characters)
    POST /v1/sessions/{id}/fork                   {message?}: a new chat with a copy of this one
                                                  up to the answer at that index of its
                                                  messages (none: the last answer; 409 while a
                                                  turn runs) -> 201, the new session, which says
                                                  `forked_from` {id, title, message}
                                                  (docs/design/fork.md)
    POST /v1/sessions/{id}/model                  {model}
    POST /v1/sessions/{id}/effort                 {effort}: low ... max, or null for the config's
    POST /v1/sessions/{id}/turns                  {text, cwd?, attachments?: [upload id],
                                                  preface?: [text], voice?: true, language?:
                                                  the short code it was heard in} -> event
                                                  stream; voice: the text was spoken and the
                                                  answer is read aloud (the model is told, for
                                                  this turn only; it runs on [voice] model and
                                                  effort, and with read_only it may only read);
                                                  preface
                                                  goes before text (skills a caller loads)
                                                  text that starts with /name loads that
                                                  skill before it (a skill_loaded event, and
                                                  meta.skills on the stored message); an
                                                  unknown /name is a turn_error
    GET  /v1/sessions/{id}/attachments/{aid}      a file sent in the session (its bytes; Range
                                                  for a part, ?download=1 to save it)
    POST /v1/uploads                              the file's bytes as the body, its name in
                                                  X-Gary-Filename (percent-encoded) -> {id, name,
                                                  media_type, size, kind}; send the id with a turn
    GET  /v1/sessions/{id}/events?after=N         attach to the turn that is running
    POST /v1/sessions/{id}/approvals/{approval}   {approved}
    POST /v1/sessions/{id}/questions/{question}   {answer}: the answer to a clarify question
                                                  (null: nobody answers, the model decides)
    POST /v1/sessions/{id}/secret/{request}       {value} | {cancel: true}: a secret_needed
                                                  value (a passphrase, a security code), used
                                                  once by the server, never stored or echoed
    GET  /v1/trust                                the trust check's settings (payments locked)
    GET  /v1/trust/log?session=&limit=&before=    its decisions, newest first
    GET  /v1/vault                                {state, unlock, items, locked_out_until}
    POST /v1/vault/setup | unlock | lock          {passphrase, unlock?}
    POST /v1/vault/passphrase | mode              {old, new} | {unlock, passphrase}
    GET/POST /v1/vault/items, PATCH/DELETE /v1/vault/items/{id}   metadata only, ever
    POST /v1/vault/items/{id}/reveal              {passphrase}: the one route with values
    POST /v1/vault/import | export                {csv, format?} | {passphrase}
    GET  /v1/vault/uses                           every fill, command secret and reveal
    GET  /v1/orchestrators                        {orchestrators}, last active first (docs/design/
                                                  orchestrator.md); ?archived=1 for those too
    POST /v1/orchestrators                        {name, instructions?, folder?, session_model?,
                                                  session_effort?, model?, effort?}: a new one
    GET/PATCH/DELETE /v1/orchestrators/{id}       one of them; PATCH any setting or {archived};
                                                  DELETE takes its sessions too
    GET  /v1/orchestrators/{id}/sessions          {waiting, working, idle, resolved, artifacts}
    POST /v1/sessions/{id}/resolve                {resolved}: a session an orchestrator made
    POST /v1/orchestrator                         for apps from before there were several: the
    GET  /v1/orchestrator/sessions                one used last, like GET /v1/sessions/{id};
                                                  409 when there is none or they are hidden
    GET  /v1/sessions/{id}/watch                  the session's own events (SSE): hello,
                                                  turn_started {source}, turn_ended, processes,
                                                  memory_saved {bank, outcome, saves, memories}
                                                  session_title {title} (the titles model),
                                                  compaction_started, compaction_ended {result}
                                                  (hello says `compacting`)
    GET  /v1/sessions/{id}/processes              its background processes
    GET  /v1/sessions/{id}/processes/{pid}?tail=N one, with the last N bytes of output
    POST /v1/sessions/{id}/processes/{pid}/kill
    POST /v1/sessions/{id}/interrupt              the running turn; with none, the chat's
                                                  subagents working in the background; on a
                                                  subagent's session, that subagent
    POST /v1/sessions/{id}/compact                compact it now (409 while a turn runs); while the
                                                  session is already being compacted it waits for
                                                  that one and answers with its result
    POST /v1/sessions/{id}/discard                deletes it, only if it has no messages
    GET  /v1/sessions/{id}/memory                 memories made from it, and whether it is saving
                                                  (with what the last save made: saves, saved)
    GET  /v1/memory/gate                          the recall gate's settings and its last 50
                                                  decisions (works with memory off too)
    POST /v1/memory/gate/test                     {message, previous?} -> {score, decision, ms,
                                                  error}: asks the gate now, never logged
    GET  /v1/memory/banks                         every bank and the agents that use it. Every
                                                  /v1/memory/... route takes ?bank= (default:
                                                  Gary's own bank)
    GET  /v1/memory/stats                         the bank: counts by type, documents, links by
                                                  type, pending consolidation
    GET  /v1/memory/timeseries?period=7d&time_field=created_at   memories made per hour or day,
                                                  by type (period 1h 12h 1d 7d 30d 90d)
    GET  /v1/memory/documents?limit=10            what memories were last made from, with the
                                                  Gary session's title when it is one
    GET  /v1/memory/memories?type=&q=&session=&limit=&offset=   one page, newest first
    GET  /v1/memory/entities?limit=&offset=
    GET  /v1/memory/graph?type=&q=&session=&limit=&links=   memories and the links between them
    GET  /v1/memory/memories/{id}                 one fact (not an observation); state says
                                                  whether it was deleted (invalidated)
    PATCH  /v1/memory/memories/{id}               any of {text, context, fact_type, entities}
    DELETE /v1/memory/memories/{id}               take a fact out of memory (Hindsight
                                                  invalidates it: see MemoryBrowser.forget)
    GET  /v1/usage?days=28                        this week by model, tokens per day, this month
                                                  (`month`, `month_by_model`, `month_daily`: every
                                                  day of the month, later days empty), and `plan`:
                                                  the Claude subscription's 5h and week windows;
                                                  `grok_plan`: the Grok subscription's week
    GET  /v1/jobs                                 every job with its last run, `push` (whether a
                                                  delivery reaches a phone, and why not) and
                                                  `scripts` (the files in the scripts folder)
    POST /v1/jobs                                 {name, schedule | once_at, prompt?, kind?,
                                                  script?, trusted?, agent?, model?, cwd?,
                                                  timeout?, env_file?, timezone?, skills?,
                                                  effort?, deliver?, push?, continue?, enabled?}
    GET  /v1/jobs/{id}
    PATCH  /v1/jobs/{id}                          any of those, and enabled
    DELETE /v1/jobs/{id}
    GET  /v1/jobs/{id}/runs                       newest first: status, output, error,
                                                  delivered, note (why nothing was delivered)
    POST /v1/jobs/{id}/run                        run it now (409 while it runs)
    POST /v1/sessions/{id}/seen                   the owner has the chat on screen: not unread
    GET  /v1/grok                                 the Grok subscription: {installed, install,
                                                  signed_in, enabled, login: {state, url, code,
                                                  error}}; state is idle, starting, waiting or
                                                  failed
    POST /v1/grok/login                           sign in: the link and the code come with GET
    DELETE /v1/grok/login                         stop signing in
    POST /v1/grok/logout                          forget the sign-in
    GET  /v1/config                               the settings the apps edit, which secrets are
                                                  set (never their values), what waits for a
                                                  restart
    PATCH  /v1/config                             any of {model, effort, fallback: [model],
                                                  approval: {mode},
                                                  memory: {enabled, auto_retain, bank, gate:
                                                  {enabled, provider, url, model, threshold,
                                                  first_message, timeout_ms}},
                                                  learning: {live, dream, dream_at, dream_model},
                                                  mcp_servers: {name: {enabled}}, agents: {id:
                                                  {name, colour, model, effort, bank,
                                                  prompt_text} or null}, channels: {name:
                                                  {enabled, allow, agent}}, serve: {web},
                                                  ui: {mascot}, artifacts: {enabled},
                                                  appearance: {theme}, themes: {market}, voice:
                                                  {enabled, voice, tts_model, stt_model,
                                                  language, model, effort, read_only},
                                                  compression: {threshold}}; written
                                                  to config.toml with
                                                  comments kept
    PUT    /v1/config/secrets/{NAME}              {value}: set a secret in .env (mode 600)
    DELETE /v1/config/secrets/{NAME}
    GET  /v1/channels                             Telegram and Discord: on or off, allow-list,
                                                  agent, token set or not, connected, bot name,
                                                  last error
    POST /v1/channels/{name}/test                 send a test message to the first allowed user
    GET  /v1/learning?agent=gary                  lessons (and which go into a new prompt), the
                                                  learning log, the last dreams, the next dream
    GET  /v1/learning/log?agent=&before=&limit=   older log entries, newest first
    PATCH  /v1/learning/lessons/{id}              {text} or {status: active|retired}: the
                                                  person's own change (locks the lesson)
    POST /v1/learning/log/{entry}/undo            undo one entry where that can be done
    POST /v1/learning/dream                       {agent}: dream now (202; 409 when one runs)
    GET  /v1/artifacts?q=&kind=&agent=&session=&limit=   newest first, pinned on top, without
                                                  content: version count, an excerpt, the first
                                                  lines (`head`), `raw` (a signed /raw path)
    GET  /v1/artifacts/{id}?version=N             one, with that version's content (newest when
                                                  unset), every version, and its session's title
                                                  (`session_title` null: the chat was deleted)
    PATCH  /v1/artifacts/{id}                     any of {title, pinned}
    DELETE /v1/artifacts/{id}                     for good, every version
    GET  /v1/artifacts/{id}/raw?version=N&sig=S   the content on its own (an svg with frame=1:
                                                  in a page that fits it), as its own document in
                                                  a sandbox (Content-Security-Policy: sandbox,
                                                  no network): with the token, or with the
                                                  `sig` the list and the detail give, so an
                                                  <iframe src> or a new tab can open it
    GET  /v1/skills                               installed skills: name, description, where
    GET  /v1/skills/{name}                        one skill: its SKILL.md and its files
    POST /v1/devices                              {token, name?, environment?, watch?}: a phone
                                                  that wants notifications (APNs), and the session
                                                  whose turn should notify when it ends ->
                                                  {ok, push}: whether this Gary sends any
    DELETE /v1/devices/{token}
    GET  /v1/nodes                                the owner's PCs (docs/design/pc.md): {nodes:
                                                  [{id, name, os, online, default, paired_at}],
                                                  pairing: [{id, name, os, expires_in}]}
    POST /v1/nodes                                {name, own_name, os, key_hash, code_hash}: a PC
                                                  asks to be paired -> 201 {id, expires_in};
                                                  own_name is what the computer is called
    POST /v1/nodes/{id}/confirm                   {code}: the code that PC shows
    PATCH  /v1/nodes/{id}                         {default: true | false}
    DELETE /v1/nodes/{id}                         unpair it (also with the PC's own key)
    GET  /v1/nodes/{id}/calls                     the PC's stream, with its own key as the bearer
                                                  token (X-Gary-PC-Name: the computer's name,
                                                  percent-encoded): waiting, hello, call {id,
                                                  tool, args, chat, ask}, answer {id,
                                                  approved}, cancel {id}, removed
    POST /v1/nodes/{id}/calls/{call}              {state: taken | asking {why, remote} | running
                                                  | done {output, is_error}}, with the PC's key;
                                                  409: nobody waits for it, drop it; 410: this
                                                  Gary does not know that PC
    GET  /v1/themes                               {active, schema, themes: [{id, source: builtin |
                                                  market | file, theme (the whole theme: schema 2
                                                  in full, a schema 1 theme in its own shape),
                                                  rev? (when it has a stylesheet or pictures: it
                                                  changes when they do), repo?, path?, sha?,
                                                  installed_at?, problem?}]}, Gary's own first; a
                                                  stored theme that no longer passes the checks,
                                                  its files included, has `problem` and a null
                                                  theme
    GET  /v1/themes/asset?id=&name=               one file of an installed theme: its stylesheet
                                                  (text/css) or a picture (image/png, jpeg or
                                                  webp), only a name the theme's own JSON lists,
                                                  checked again as it is read; 404 no such theme
                                                  or file, 409 it no longer passes
    PUT  /v1/themes/active                        {id} -> like GET (404 unknown, 409 broken)
    POST /v1/themes/install                       {id: owner/repo[/folder], sha?} -> {theme}: the
                                                  daemon fetches gary-theme.json and the files it
                                                  lists from GitHub at that commit (the head when
                                                  sha is left out) and checks them itself; 422
                                                  {error, errors} when they do not pass
    DELETE /v1/themes/{id}                        a market or file theme with its files (the id
                                                  url-encoded); the active one falls back to
                                                  `gary`; `gary` is 409
    GET  /v1/themes/market?q=&sort=new|top        the website's list, each theme checked again
                                                  here, with `installed`, `update` and `has_css`;
                                                  `off` when [themes] market is empty; 502 {error}
                                                  when the website is down (with the last list and
                                                  `stale` when there is one)
    GET  /v1/voice                                {enabled, ready (on and the key is set), provider,
                                                  voice, tts_model, stt_model, language, model and
                                                  effort (a spoken turn's own; model "" = a fast
                                                  model by itself, "chat" = the chat's; effort ""
                                                  = low with the fast model, else the chat's),
                                                  fast: {provider: provider/model}, read_only (a
                                                  spoken turn may only read; harder jobs go to a
                                                  subagent on the chat's model), trace}
    GET  /v1/voice/voices?language=xx             {voices: [{id, name, labels?, preview_url?,
                                                  category?, languages?}], default: the id used
                                                  when none is chosen (for the language: a voice
                                                  checked in it; else the first stock voice)},
                                                  kept 10 minutes; 409 when voice is off or has
                                                  no key
    GET  /v1/voice/models                         {models: [{id, name, languages, description?,
                                                  most_chars?}], chosen}: the account's speech
                                                  models, kept 10 minutes
    POST /v1/voice/trace                          {id, client, events: [{t, kind, ...}]} ->
                                                  {kept, dropped} (`off` when [voice] trace is
                                                  off); no words, no audio (gary/voice/trace.py)
    GET  /v1/voice/traces                         {traces: [{id, bytes, modified}]}, newest first
    GET  /v1/voice/usage                          {used, limit, left, resets_at (Unix s or null),
                                                  tier, unit: "characters"}: this period's
                                                  credits at the provider, asked each time
    POST /v1/voice/transcribe?language=xx         the audio itself as the body (audio/webm, ogg,
                                                  mp4, mpeg or wav, at most 25 MB; 415 and 413
                                                  otherwise) -> {text, language (a short code
                                                  such as no or en), ms}
    POST /v1/voice/speak                          {text (1-3000 characters), voice?, language?}
                                                  -> audio/mpeg (in [voice] language, else in
                                                  `language`, the one he was heard in) as the
                                                  provider makes it, chunk by chunk; a
                                                  provider error is JSON before the first byte
    POST /v1/web/login                            {token} -> session cookie (web UI only)
    GET  /v1/web/session                          signed in? and the cookie's CSRF value
    POST /v1/web/logout
    GET  /, /assets/..., /<client route>          the web UI, when [serve] web is on

Pages from the desktop app's origins (``[serve] cors_origins`` adds more) may call the API from
a browser engine; see ``gary.server.http.cors_headers``.

The memory routes read, except PATCH and DELETE on one memory, which a person asks for in the
desktop app. When memory is off or Hindsight does not answer they say so with 503 and
``{error, reason}``, where reason is off, not_installed, down or failed. Observations cannot be
changed (Hindsight makes them from the facts): a PATCH or DELETE on one answers 404.

A turn belongs to the daemon, not to the connection that started it: if the client goes away the
turn keeps running, and any client can attach to it again with ``/events``. Stopping a turn is
always an explicit ``/interrupt``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import os
import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from gary import __version__
from gary.agent.events import (
    ApprovalNeeded,
    ClarifyNeeded,
    Event,
    ProcessNote,
    SecretNeeded,
    SubagentsReported,
    to_wire,
)
from gary.agent.loop import INTERRUPTED
from gary.artifacts import ArtifactStore
from gary.artifacts import excerpt as artifact_excerpt
from gary.config import DEFAULT_AGENT, EFFORTS, THRESHOLD_MAX, THRESHOLD_MIN, ConfigError
from gary.configedit import ChangeError, ConfigEditor
from gary.jobs.runner import ERROR as JOB_FAILED
from gary.jobs.runner import (
    MAIN,
    SESSION,
    Job,
    JobContext,
    JobError,
    JobRun,
    JobStore,
    Scheduler,
    delete_answers,
)
from gary.learning.dream import DreamScheduler, agent_ids
from gary.learning.store import YOU, LearningError, LearningStore
from gary.nodes import NodeError
from gary.orchestrator import (
    JOB_SOURCE,
    OrchestratorRow,
    Orchestrators,
    SettingsError,
    check_settings,
)
from gary.orchestrator import create as create_orchestrator
from gary.providers.registry import parse_model
from gary.push import (
    DeviceError,
    Pusher,
    approval_message,
    check_device,
    inbox_message,
    orchestrator_message,
    question_message,
    turn_message,
)
from gary.runtime import Runtime
from gary.sandbox import settings as sandbox_settings
from gary.server import web
from gary.server.grok_login import GrokLogin
from gary.server.http import ByteStream, EventStream, HttpError, Request, Response
from gary.store import Session, UsageTotals, month_start, week_start, without_crew
from gary.strings import t
from gary.themes import market as theme_market
from gary.themes import schema as theme_schema
from gary.themes.ids import BUILTIN as BUILTIN_THEME
from gary.themes.ids import SHA as COMMIT_SHA
from gary.themes.ids import ThemeIdError, parse_id
from gary.themes.store import ThemeFileMissing, ThemeInvalid, ThemeStore, active_id
from gary.voice import VoiceError
from gary.voice import service as voice_service
from gary.voice import terms as voice_terms
from gary.voice.clips import Clips
from gary.voice.trace import TraceError, Traces

# Types a browser may show as they are; anything else is sent as text or as bytes.
SAFE_INLINE = (
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
    "video/",
    "audio/",
    "application/pdf",
    "text/plain",
    "text/csv",
    "text/markdown",
    "application/json",
    "application/zip",
    "application/octet-stream",
)
TEXTUAL = ("text/", "application/xml", "application/xhtml", "image/svg", "application/javascript")


def byte_range(header: str, size: int) -> tuple[int, int] | None:
    """The one range a ``Range: bytes=...`` header asks for, as (start, end inclusive); None
    for no header, a header this does not serve (several ranges), or one past the end."""
    header = header.strip()
    if not header.startswith("bytes=") or "," in header:
        return None
    first, _, last = header[len("bytes=") :].partition("-")
    try:
        if not first:  # the last N bytes
            count = int(last)
            if count <= 0:
                return None
            return max(0, size - count), size - 1
        start = int(first)
        end = int(last) if last else size - 1
    except ValueError:
        return None
    if start >= size or end < start:
        return None
    return start, min(end, size - 1)


def file_response(
    path: Path, media_type: str, name: str, range_header: str = "", *, download: bool = False
) -> Response:
    """A stored file, sent in chunks; one byte range when asked (a video player seeking)."""
    size = path.stat().st_size
    how = "attachment" if download else "inline"
    if not media_type.startswith(SAFE_INLINE):
        # HTML, SVG, scripts: shown as text, never run on the daemon's own origin
        media_type = (
            "text/plain; charset=utf-8"
            if media_type.startswith(TEXTUAL)
            else ("application/octet-stream")
        )
    headers = {
        "content-security-policy": "sandbox",
        "content-type": media_type,
        "cache-control": "private, max-age=86400",
        "content-disposition": f"{how}; filename*=UTF-8''{quote(name)}",
        "x-content-type-options": "nosniff",
        "accept-ranges": "bytes",
    }
    if range_header:
        wanted = byte_range(range_header, size)
        if wanted is None:
            raise HttpError(416, "that range is not in the file")
        start, end = wanted
        headers["content-range"] = f"bytes {start}-{end}/{size}"
        return Response(206, headers=headers, file=(path, start, end - start + 1))
    return Response(200, headers=headers, file=(path, 0, size))


FINISHED_TURNS_KEPT = 32
GRAPH_LIMIT = 50_000  # memories in one /v1/memory/graph answer, at most (`limit=all`)
USAGE_DAYS_MAX = 366
# Raised when a route a client may depend on is added or changed, so a client can tell a daemon
# that is too old for it from one that is down. 2: skills, job editing, usage per day, CORS.
# 3: one memory can be read, edited and deleted. 4: the web UI and its cookie login.
# 5: links by type in the memory stats, memories over time, and the latest memory documents.
# 6: attachments (uploads, turns with files, a session's files) and effort on a new session,
#    the settings API (/v1/config), agents (/v1/agents, `agent` on sessions), and channels.
# 7: the harness's first round: turn events retrying, model_fallback, project_context and
#    todo_updated; `todos`, `context_files` and `models_used` on a session; `fallback` in
#    /v1/config.
# 8: the agentic round: background processes (routes, `processes` on a session), questions
#    (clarify_needed, /questions), subagents (subagent_* events, `child` on approvals, parent
#    and children on a session), skill_changed and process_note events, and /watch.
# 9: learning: /v1/learning (lessons, the log, undo, dreams), `learning` in /v1/config, and
#    `lessons` and `kind` on a session.
# 10: push to the iPhone app: phones register with /v1/devices.
# 11: memory flow: memory_recalled carries bank, ids, memories and tokens; tool_finished of
#     memory_recall carries `memory`; /memory of a session says what the last save made
#     (`saves`, `saved`) and /watch sends memory_saved; `memory_tokens` on a session.
# 12: sessions can be deleted (DELETE) and pinned (/pin, `pinned` in lists, pinned first); this
#     month's usage on /v1/usage; `serve.web` and `ui.mascot` in /v1/config.
# 13: /v1/memory/graph takes `limit=all` (the whole bank) and `shape=compact`, answers with an
#     ETag (304 on If-None-Match, gzip on Accept-Encoding); GET of one observation works.
# 14: security (docs/design/security.md): tool results with outside content are data blocks;
#     the trust check (`trust` on tool_finished, `trust_reason` on approval_needed, /v1/trust and
#     /v1/trust/log, `trust` and `security` in /v1/config); the Vault (/v1/vault, secret_needed
#     and secret_done events); Gary's computer (/v1/computer, computer_state).
# 15: artifacts: /v1/artifacts (list, one with its versions, PATCH, DELETE, /raw), `artifact`
#     on tool_finished, the tool_writing event, `artifacts` in /v1/config and /v1/status.
# 16: the recall gate: `memory.gate` in /v1/config (PATCH memory: {gate: {...}}), GET
#     /v1/memory/gate (settings + last decisions), POST /v1/memory/gate/test, and memory_recalled
#     carries `skipped` and `score` (outcome `skipped`).
# 17: jobs at Hermes parity: kinds (agent, script, gate, watch) and their fields on /v1/jobs
#     (script, trusted, agent, timeout, env_file, timezone, once_at, skills, effort, deliver,
#     push, continue), `push` and `scripts` on GET /v1/jobs, `delivered` and `note` on runs;
#     the Inbox: job chats in the session lists with `job` and `unread`, POST
#     /v1/sessions/{id}/seen, `inbox_unread` in /v1/status; a delivery pushes kind `job`.
# 18: per-agent tools: `tools` (the allowlist, null = all), `local_tools` ({name, kind, target})
#     and `max_steps` on /v1/agents and the agents in /v1/config (read only; set in config.toml
#     or by `gary agents import-hermes`).
# 19: `auto_memory` on /v1/agents and the agents in /v1/config (false: no recall before and no
#     save after its turns; read only, set in config.toml); POST /v1/sessions/{id}/turns takes
#     `preface` (texts put before the message, never the speaker's words: `gary -p --skill`);
#     commands get GARY_SESSION_ID; the terminal has `gary -p --format stream-json`.
# 20: review after build and next steps as buttons: the review_started, review_finished and
#     suggestions events; `meta` on stored messages (`label` of a tapped step, `auto: review`
#     with `round` and `findings` on a review's automatic message, `reviews` and `suggestions`
#     after an answer); POST /v1/sessions/{id}/turns takes `label` and `action` (quality_gate);
#     `review` and `suggestions` in /v1/config (PATCH review: {enabled, max_rounds, model},
#     suggestions: {enabled}).
# 21: sessions can be renamed (POST /v1/sessions/{id}/title).
# 22: send_file sends any file (big images, video, audio, anything): the `audio` kind, and
#     GET /v1/sessions/{id}/attachments/{aid} answers byte ranges (206) and takes ?download=1.
# 23: session titles by a small model: `titles` in /v1/config (PATCH titles: {model}), and the
#     session_title {title} event, in the running turn and on /watch.
# 24: themes (docs/themes.md): /v1/themes (the list, the active theme, install from GitHub,
#     remove, the marketplace's list), `appearance` and `themes` in /v1/config (PATCH themes:
#     {market}).
# 25: voice (docs/config.md, gary/voice): /v1/voice (settings, voices, transcribe, speak),
#     `voice` in /v1/config (PATCH voice: {...}) and the ELEVENLABS_API_KEY secret, and
#     `voice: true` on POST /v1/sessions/{id}/turns for a spoken message.
# 26: voice mode in the apps: GET /v1/voice/usage (the provider's characters used and the
#     limit), `default` and each voice's `category` in /v1/voice/voices; with no voice chosen
#     the first stock ("premade") voice speaks, not the account's first.
# 27: themes are packages (schema 2, docs/themes.md): a stylesheet and pictures next to
#     gary-theme.json, `background`, `layout` and `buttons` in the theme, GET /v1/themes/asset
#     for an installed theme's files, `rev` on entries that have files, `has_css` in the
#     marketplace list.
# 28: voice, second round (docs/config.md, Voice): [voice] model, effort and read_only in GET
#     /v1/voice, /v1/config and PATCH voice. A spoken turn runs on the voice model and effort
#     (the chat's own when empty); with read_only (on by default) its own tool calls may only
#     read (the terminal held to reading by the kernel) and a delegate it makes runs on the
#     chat's model with every tool. A spoken message is stored with `meta.voice: true`.
# 29: voice, third round (docs/config.md, Voice): a spoken turn ends with its answer (no
#     review, next steps after the answer end it, memory waits about a second); [voice] model
#     empty is a fast model by itself (`fast` in GET /v1/voice says which, per provider) and
#     "chat" the chat's own; `language` on POST /v1/voice/speak and short codes from transcribe;
#     GET /v1/voice/models (the account's speech models), `languages` on voices and
#     ?language= for the default voice; [voice] trace and POST /v1/voice/trace (GET .../traces).
# 30: the model that wrote an answer: a `step_started {model}` event before each model step (and
#     again after a fallback took over), and `meta.model` on each stored assistant message. A
#     spoken turn is written by the voice model, not the session's; a message of an older chat
#     has no `meta.model`.
# 31: voice, fourth round (docs/config.md, Voice): speech to text is scribe_v2 by default and
#     takes key terms ([voice] key_terms, his own; `auto_terms` in GET /v1/voice are this home's
#     names, always sent after them), `stt_models` (what can be chosen) and `keep_clips` (kept
#     recordings in cache/voice-clips/, GET /v1/voice/clips) in GET /v1/voice and PATCH voice;
#     POST /v1/voice/transcribe?trace=<id> names the trace a kept clip belongs to.
# 32: compaction in the apps: `compacting` on a session (and in /v1/status, as the list of
#     sessions being compacted), compaction_started and compaction_ended on /watch (hello says
#     `compacting`), and `compression` {enabled, threshold, min, max} in /v1/config with PATCH
#     compression: {threshold}, which sets the share of the window where compaction starts, and
#     `compact_due` on a session (the next message will compact it).
# 33: `notice` on `context_compacted`: why a compaction could not make enough room, when it could
#     not (docs/config.md, Compaction of long sessions). Absent from older daemons; an older app
#     ignores it. A compaction may now also come inside a long turn, between tool rounds.
# 34: forks (docs/design/fork.md): POST /v1/sessions/{id}/fork {message?} -> 201 and the new
#     session; `forked_from` {id, title, message} on a fork's GET /v1/sessions/{id}. An app shows
#     its fork control only against 34 or later.
# 35: `answered` on each session of GET /v1/sessions (and its search, and GET /v1/sessions/{id}):
#     whether Gary has answered in it, so there is an answer to fork from. The apps' Fork item in
#     a session's menu is disabled without it; an app reading an older daemon offers it and shows
#     the daemon's refusal.
# 36: delegation that does not block the chat (docs/design/agentic.md): in a chat a delegate
#     call returns at once and its subagents run in the background. Their reports come as a turn
#     with source "delegate" that starts with `subagents_reported` {call_id, children: [{child_id,
#     name, state}], interrupted}; an approval one of them asks while the chat is idle is held
#     in a "delegate" turn of its own (answered by the usual approvals route); their progress
#     with no turn running goes to /watch (`subagent_update`, `subagent_finished`). POST
#     .../interrupt on a chat with no turn running stops its subagents (`stopped`), and on a
#     subagent's session stops that one. A child's `run_state` may be `queued`. An older app sees
#     the delegate turns as turns started by Gary, and the cards update when it reloads.
# 37: the orchestrator (docs/design/orchestrator.md), Gary's one standing chat: `orchestrator:
#     true` on that session, first in GET /v1/sessions (made there when there is none), POST
#     /v1/orchestrator (the session, made when needed; 409 while hidden), `orchestrator` {enabled,
#     compact_at, idle_minutes} in /v1/config with PATCH. A job's `deliver` may be "main": its
#     result starts a turn there with source "job" and a first event `jobs_reported` {jobs: [{job,
#     run, status, text}]}. In a turn Gary started there he may choose to say nothing: the event
#     `turn_silent` before `stream_end`, and `meta.silent` on that turn's stored messages, which
#     an app does not draw. It is `unread` after a turn of Gary's own until POST .../seen. To an
#     older app it is an ordinary session, such a turn shows as "[SILENT]", and a job that
#     delivers there reads as one that delivers to the Inbox.
# 38: the orchestrator works through sessions (docs/design/orchestrator.md): it is shown under
#     the agent's own name (Gary's), and its title cannot be changed (409). `made_by` on every
#     session ("orchestrator" for one it made, else "owner", "job" or "subagent"); its messages
#     in such a session are user messages with `meta.from: "orchestrator"` (`meta.outside` when
#     written after outside content: for the trust check, not for the apps), and a turn it starts
#     there has source "orchestrator" and the first event `from_orchestrator` {name, text}. What
#     comes back from its sessions starts a turn in it with source "sessions" and the first event
#     `sessions_reported` {sessions: [{session, title, agent, kind, state, by}]}. GET
#     /v1/orchestrator/sessions: its sessions by state {waiting, working, idle}, each {id, title,
#     agent, made_by, state, waiting_on, status, last_activity, queued}; the orchestrator's
#     /watch says `sessions` in hello and sends `orchestrator_sessions` (the same shape) when one
#     changes. An older app sees ordinary chats, its messages as the user's, and no panel.
# 39: finished, not seen yet, in every chat: `unread` on every session (a turn there ended after
#     the owner last had it open; not one he stopped, never a subagent's) until POST
#     /v1/sessions/{id}/seen, and `unread_error` when that turn ended with an error. `waiting_on`
#     ("approval", "question" or null) on every session. Both `unread` fields are in the
#     orchestrator's panel too. Each of `sessions_reported.sessions` has `text`, the answer as one
#     line of plain text (at most 200 characters), and the stored message of that turn keeps the
#     same list in `meta.sessions_reported`. `inbox_unread` still counts job chats only.
# 40: orchestrators (docs/design/orchestrator.md): as many as the owner wants, one for each project,
#     and none made by itself. An orchestrator is its session (all ids are session ids) with
#     settings of its own: /v1/orchestrators and /v1/orchestrators/{id} {id, name, archived,
#     instructions, folder, session_model, session_effort, model, effort, counts {waiting,
#     working, idle, resolved}, unread, unread_error, running, waiting_on, last_activity, status,
#     created_at}. `session_model` null is Auto; `effort` null is the default. GET
#     /v1/orchestrators/{id}/sessions, and `sessions` in hello and `orchestrator_sessions` on its
#     /watch: {waiting, working, idle, resolved, artifacts: [{id, title, kind, session,
#     updated_at}]}; an entry has `model` and `resolved_by` (owner, orchestrator, time or null)
#     too, and one that failed is in `waiting` until it is seen. POST /v1/sessions/{id}/resolve
#     {resolved}. Every session has `orchestrator_ref` {id, name} or null: the one that made it.
#     GET /v1/sessions has neither the orchestrators nor their sessions; with `q` both. A job that
#     delivers to one has `deliver_to` {id, name}. `orchestrators_waiting` in /v1/status. While
#     they are off these answer 409, and the list is empty. An older app gets the one used last
#     from POST /v1/orchestrator, or a 409.
# 41: the owner's PCs (docs/design/pc.md): /v1/nodes (list, pair with a code, default, unpair, and
#     the PC's own stream of calls), the tools pc_run, pc_read, pc_write and pc_list while one is
#     online, `node` on POST /v1/sessions/{id}/turns (the PC the owner writes from), and the event
#     tool_waiting {id, where, why}: a call waits for a yes at that PC. An older app shows such a
#     call as one that is still running.
# 42: `fork_of` on each session of GET /v1/sessions: the chat in that list that its family of
#     forks began with (a fork of a fork says the first one too), or null; and ?families=1, which
#     adds the forks of the listed chats, and the originals of the listed forks, beyond `limit`.
# 43: the Grok subscription: /v1/grok (sign in with a link and a code, sign out), and `grok_plan`
#     in /v1/usage. `subscription` under `providers` in /v1/config is Claude's only.
# 44: a job may deliver to a session: `deliver` "session", with `deliver_to` {id, name, gone,
#     orchestrator: {id, name} or null} (send the id): its result starts a turn there with source
#     "job" and `jobs_reported`, as in an orchestrator (37), and `turn_silent` may end it. Gone:
#     the session was deleted, and results go to that orchestrator, or the Inbox when null; the
#     run's `note` then says so though `delivered` is true. `only_if` on a job: tell only when
#     that is true. GET /v1/jobs?targets=1 adds `targets` {orchestrators, sessions}, what can be
#     chosen. To an older app such a job reads as one that delivers to the Inbox.
# 45: a long chat in parts: `last` and `brief` on GET /v1/sessions/{id}?messages=1, which then says
#     `messages_from`, and GET /v1/sessions/{id}/messages for older ones. An older Gary knows no
#     `last` and sends the whole chat without `messages_from`; without `last` nothing is changed.
#     `children` are then those of the calls that were sent.
# 46: a deleted job's chats: `chats` on each job (how many it has), DELETE /v1/jobs/{id}?chats=1
#     deletes them with it, and GET /v1/job-chats lists those that are in no other list.
API_LEVEL = 46
log = logging.getLogger(__name__)
WIPE_REST = 0.02  # seconds between two steps of ``Store.wipe``, for everything else
PAGE_MAX = 500  # messages asked for at once
# with `brief`: what is left of one text in a tool's arguments or result
BRIEF, BRIEF_ARTIFACT = 1000, 6000
TARGET_CHATS = 30  # chats, and sessions of each orchestrator, a job's picker offers
# the logins "Save login to Vault" may keep: https, or this computer itself
SAVEABLE = ("https://", "http://127.", "http://localhost")
PROCESS_TAIL_MAX = 64 * 1024
# POST /turns {preface}: texts that go before the message (skills a caller loads, like a job's)
MAX_PREFACE = 9
MAX_PREFACE_CHARS = 400_000


def _step(body: dict[str, Any], text: str) -> tuple[str | None, str]:
    """POST /turns from a next-step button: ``label`` (what the owner tapped, what the chat
    shows) and ``action`` (quality_gate: the fixed gate prompt with ``text`` appended). Returns
    the label, or None for a typed message, and the text the model gets."""
    from gary.agent.gate import ACTIONS, expand
    from gary.tools.suggest import MAX_LABEL

    label = body.get("label")
    action = body.get("action") or ""
    if label is None:
        if action:
            raise HttpError(400, "action needs the label of the step it comes from")
        return None, text
    if not isinstance(label, str) or not label.strip() or len(label.strip()) > MAX_LABEL:
        raise HttpError(400, f"label must be text of 1 to {MAX_LABEL} characters")
    if action not in ACTIONS:
        raise HttpError(400, "action must be quality_gate or empty")
    return " ".join(label.split()), expand(text, action)


def _agent_tools(agent: Any) -> dict[str, Any]:
    """An agent's own tool settings, for the apps: what it may use and its local tools."""
    return {
        "tools": list(agent.tools) if agent.tools is not None else None,
        "local_tools": [
            {"name": s.name, "kind": s.kind, "target": s.url or s.script} for s in agent.local_tools
        ],
        "max_steps": agent.max_steps,
        "auto_memory": agent.auto_memory,
    }


def session_json(session: Session, **extra: Any) -> dict[str, Any]:
    data = asdict(session)
    data.pop("system_prompt", None)
    data["pinned"] = session.pinned_at is not None
    # a job's chat: the job's id (its name is the title)
    data["job"] = session.job_id if session.kind == "job" else None
    # the agent the session belongs to: its profile, where "default" (from before agents) is Gary
    data["agent"] = DEFAULT_AGENT if session.profile in ("", "default") else session.profile
    return {**data, **extra}


def usage_json(totals: UsageTotals) -> dict[str, int]:
    return {**asdict(totals), "total_tokens": totals.total_tokens}


def whole(request: Request, name: str, default: int | None = None, *, least: int = 1) -> int:
    """A whole number from the query."""
    raw = request.query.get(name)
    if raw is None and default is not None:
        return default
    if raw is None or not raw.isascii() or not raw.isdigit() or int(raw) < least:
        raise HttpError(400, f"{name} must be a whole number, {least} or more")
    return int(raw) if name == "before" else min(int(raw), PAGE_MAX)


def shortened(message: dict[str, Any]) -> dict[str, Any]:
    """A stored message for a client that draws one line of each call (``brief``): long texts in
    arguments and results are cut, and the block says so (``cut``). What was said is whole."""
    content = message.get("content")
    if not isinstance(content, list):
        return message
    blocks = []
    for block in content:
        kind = block.get("type") if isinstance(block, dict) else None
        key = {"tool_use": "input", "tool_result": "content"}.get(kind or "")
        if key:
            most = BRIEF_ARTIFACT if block.get("name") == "artifact" else BRIEF
            short = _cut(block.get(key), most)
            if short != block.get(key):
                block = {**block, key: short, "cut": True}
        blocks.append(block)
    return {**message, "content": blocks}


def _cut(value: Any, most: int) -> Any:
    if isinstance(value, str):
        # the first line that says something is the one that is drawn
        return value if len(value) <= most else value.lstrip()[:most]
    if isinstance(value, list):
        return [_cut(v, most) for v in value]
    if isinstance(value, dict):
        return {k: _cut(v, most) for k, v in value.items()}
    return value


class ActiveTurn:
    """One turn's events, kept so that clients can attach at any point and replay from there.
    ``source`` is user (a client sent a message), notify (a background process ended),
    subagent (a delegate call runs this session as a child) or delegate (the subagents of a
    delegate call that ran in the background report, or one of them waits for an approval while
    the chat is idle: see ``TurnHub.hold``) or job (jobs delivered to this chat)."""

    def __init__(self, session_id: str, source: str = "user") -> None:
        self.session_id = session_id
        self.source = source
        self.events: list[dict[str, Any]] = []
        self.done = False
        self.changed = asyncio.Condition()
        self.approvals: dict[str, ApprovalNeeded] = {}
        self.questions: dict[str, ClarifyNeeded] = {}
        self.secrets: dict[str, SecretNeeded] = {}
        self.task: asyncio.Task[None] | None = None
        # in the orchestrator, a turn Gary started: the last message before it, whether he chose
        # to say nothing, and whether his answer is pushed
        self.after = 0
        self.silent = False
        self.push = False

    @property
    def failed(self) -> bool:
        return any(event.get("type") == "turn_error" for event in self.events)

    @property
    def why(self) -> str:
        """The first error of a turn that failed."""
        errors = (e for e in self.events if e.get("type") == "turn_error")
        return next((str(e.get("message") or "") for e in errors), "")

    def keep(self, event: Event) -> None:
        """Remember what someone can answer."""
        if isinstance(event, ApprovalNeeded):
            self.approvals[event.id] = event
        elif isinstance(event, ClarifyNeeded):
            self.questions[event.id] = event
        elif isinstance(event, SecretNeeded):
            self.secrets[event.id] = event

    async def publish(self, event: dict[str, Any], *, last: bool = False) -> None:
        async with self.changed:
            self.events.append(event)
            self.done = self.done or last
            self.changed.notify_all()

    def put(self, event: dict[str, Any], *, last: bool = False) -> None:
        """``publish`` from code that cannot wait: the event is in place at once, in order."""
        self.events.append(event)
        self.done = self.done or last
        asyncio.get_running_loop().create_task(self._wake())

    async def _wake(self) -> None:
        async with self.changed:
            self.changed.notify_all()

    def close(self) -> None:
        for approval in self.approvals.values():
            approval.resolve(False)
        for question in self.questions.values():
            question.resolve(None)
        for secret in self.secrets.values():
            secret.resolve(None)

    async def stream(self, after: int = 0):
        index = max(after, 0)
        # what had happened before this client attached comes marked `replay`: a client draws
        # it, but does not play it again (the memory animation, sounds)
        past = len(self.events)
        while True:
            async with self.changed:
                await self.changed.wait_for(lambda seen=index: len(self.events) > seen or self.done)
                batch = self.events[index:]
                finished = self.done
            for event in batch:
                index += 1
                yield (
                    index,
                    str(event["type"]),
                    ({**event, "replay": True} if index <= past else event),
                )
            if finished and index >= len(self.events):
                return


DELEGATE_SOURCE = "delegate"


class TurnHub:
    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self.turns: dict[str, ActiveTurn] = {}
        from gary.agent.delegations import Delegations

        # subagents that run after the delegate call that made them returned (in a chat)
        self.delegations = Delegations(runtime.store)
        self.delegations.on_event = self.child_event
        self.delegations.on_done = self._delegated
        # reports of finished background delegate calls, by chat, waiting for it to be idle:
        # (call id, children, the message, a restart cut them off)
        self.results: dict[str, list[tuple[str, list[dict[str, Any]], str, bool]]] = {}
        # clients watching a session (GET /watch): their queues, by session
        self.watchers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._later: set[asyncio.Task[Any]] = set()
        # told about every event of every turn (gary serve sends some of them to the phone)
        self.on_event: Callable[[ActiveTurn, dict[str, Any]], None] | None = None
        self.main: Orchestrators | None = None  # the app sets it
        self.closing = False  # Gary stops: a turn that ends now was cut off

    def _emit(self, turn: ActiveTurn, event: dict[str, Any]) -> None:
        if self.on_event is None:
            return
        with contextlib.suppress(Exception):  # a listener must never break a turn
            self.on_event(turn, event)

    def running(self, session_id: str) -> ActiveTurn | None:
        turn = self.turns.get(session_id)
        return turn if turn is not None and not turn.done else None

    def tell(self, session_id: str, event: dict[str, Any]) -> None:
        for queue in self.watchers.get(session_id, ()):
            queue.put_nowait(event)

    def titled(self, session_id: str, title: str) -> None:
        """The titles model named a session: the clients that follow its turn or watch it
        show the new title at once (the others with their next session list)."""
        event = {"type": "session_title", "title": title}
        turn = self.running(session_id)
        if turn is not None:
            turn.put(event)
        self.tell(session_id, event)
        self.panel_changed(session_id)

    def panel_changed(self, session_id: str) -> None:
        """A session looks different now: the orchestrator's panel, if it made it."""
        if self.main is not None:
            with contextlib.suppress(Exception):  # a listener must never break what it follows
                self.main.crew.changed(session_id)

    def compaction(self, session_id: str, started: bool, result: Any) -> None:
        """A compaction of a session began or ended, whoever asked for it (the owner's button, a
        turn before its next request, or the agent in the middle of a turn): the clients that
        watch the session know at once."""
        if started:
            event: dict[str, Any] = {"type": "compaction_started"}
        else:
            event = {
                "type": "compaction_ended",
                "result": asdict(result) if result is not None else None,
            }
        self.tell(session_id, event)
        if self.main is None:
            return
        made = self.main.crew.made(session_id)
        if made:
            self.panel_changed(session_id)
        # what the orchestrator or a job sent meanwhile goes now
        if not started and (made or self.main.waits(session_id)):
            self._soon(self.after_turn(session_id))

    def _register(self, turn: ActiveTurn) -> None:
        self.turns[turn.session_id] = turn
        finished = [key for key, value in self.turns.items() if value.done]
        for key in finished[: max(0, len(finished) - FINISHED_TURNS_KEPT)]:
            del self.turns[key]
        self.tell(turn.session_id, {"type": "turn_started", "source": turn.source})
        if self.main is not None:
            with contextlib.suppress(Exception):
                self.main.crew.reopened(turn.session_id)
        self.panel_changed(turn.session_id)

    def start(
        self,
        session_id: str,
        text: str,
        cwd: Path | None,
        attachments: list[dict[str, Any]] | None = None,
        *,
        source: str = "user",
        first: list[Event] | None = None,
        speaker: str | None = None,
        preface: list[str] | None = None,
        label: str | None = None,
        voice: bool = False,
        language: str = "",
        tainted: bool = False,
        meta: dict[str, Any] | None = None,
    ) -> ActiveTurn:
        """``speaker``: the human who typed ``text`` ("owner", "channel:<platform>:<user>"),
        None for a turn no human started (see Agent.run_turn). ``label``: the next-step button
        the owner tapped (``text`` is its prompt). ``voice``: ``text`` was spoken and the
        answer is read aloud. ``tainted``: ``text`` itself carries outside content. ``meta``:
        marks the stored message (the orchestrator's in one of its sessions)."""
        if self.running(session_id) or session_id in self.runtime.processes.busy:
            raise HttpError(409, "a turn is already running in this session")
        if self.main is not None:
            if self.main.archived(session_id):
                raise HttpError(409, t("orchestration.archived"))
            if self.main.owns(session_id):
                self.main.fresh_prompt(session_id)  # its settings may have changed
        turn = ActiveTurn(session_id, source)
        self._register(turn)
        if self.main is not None and self.main.owns(session_id):
            turn.after = self.runtime.store.last_message_id(session_id)
            if source == "user":
                self.runtime.store.orchestrator_used(session_id)
                # what came back from its sessions and was not told yet goes with his message
                told = self.main.crew.for_owner(session_id)
                if told is not None:
                    preface = [told[0], *(preface or [])]
                    tainted = tainted or told[1]
            text += self.main.hint(session_id, source)
            # which of its sessions can take new work (for the model; _shown leaves it out)
            preface = [*(preface or []), self.main.crew.crew_note(session_id)]
        elif self.main is not None and (self.main.crew.made(session_id) or source == JOB_SOURCE):
            turn.after = self.runtime.store.last_message_id(session_id)
        ours = self.main is not None and (
            self.main.owns(session_id) or self.main.crew.made(session_id)
        )
        if tainted and ours:
            # what was read outside goes on in words here, not in a data block the next turn
            # would find: the message says so itself (Store.came_from_outside)
            meta = {**(meta or {}), "outside": True}
        turn.task = asyncio.create_task(
            self._run(
                turn,
                text,
                cwd,
                attachments,
                first or [],
                speaker,
                preface,
                label,
                voice,
                language,
                tainted,
                meta,
            )
        )
        return turn

    async def _run(
        self,
        turn: ActiveTurn,
        text: str,
        cwd: Path | None,
        attachments: list[dict[str, Any]] | None = None,
        first: list[Event] | None = None,
        speaker: str | None = None,
        preface: list[str] | None = None,
        label: str | None = None,
        voice: bool = False,
        language: str = "",
        tainted: bool = False,
        meta: dict[str, Any] | None = None,
    ) -> None:
        closing: dict[str, Any] = {"type": "stream_end"}
        session = self.runtime.store.get_session(turn.session_id)
        agent = self.runtime.agent_of(session)
        try:
            for event in first or []:
                await turn.publish(to_wire(event))
                self._seen(turn, to_wire(event))
            blocks = [{"type": "text", "text": p} for p in preface or []] or None
            async for event in agent.run_turn(
                turn.session_id,
                text,
                cwd=cwd,
                attachments=attachments,
                speaker=speaker,
                preface=blocks,
                **({"label": label} if label else {}),
                **({"voice": True} if voice else {}),
                **({"language": language} if voice and language else {}),
                **({"tainted": True} if tainted else {}),
                **({"meta": meta} if meta else {}),
                # its sessions have no memory: what they reported is saved here, and never as the
                # user's words
                **(
                    {"auto_memory": False, "remember": self.main.crew.memory_text(meta)}
                    if turn.source == "sessions" and self.main is not None
                    else {}
                ),
            ):
                turn.keep(event)
                wire = to_wire(event)
                await turn.publish(wire)
                self._emit(turn, wire)
                self._seen(turn, wire)
        except asyncio.CancelledError:
            closing = {"type": "interrupted"}
        except Exception as exc:  # report it to the client instead of dying silently
            await turn.publish({"type": "turn_error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            turn.close()
            if self.main is not None:
                with contextlib.suppress(Exception):  # the turn must close whatever happens
                    note = self.main.ended(turn, stopped=closing["type"] == "interrupted")
                    if note is not None:
                        turn.put(note)
            # before the clients hear that it ended, so one that shows it can say it was seen
            with contextlib.suppress(Exception):
                self._unread(turn, stopped=closing["type"] == "interrupted")
            await asyncio.shield(turn.publish(closing, last=True))
            self._emit(turn, closing)
            self.tell(turn.session_id, {"type": "turn_ended", "source": turn.source})
            if self.main is not None:
                with contextlib.suppress(Exception):  # told to the orchestrator, if it made it
                    self.main.crew.ended(turn, closing["type"])
            # What waited for the turn to end: subagents' reports, a subagent's approval, a
            # background process that ended during the turn and was not told about yet.
            self._soon(self.after_turn(turn.session_id))

    def _unread(self, turn: ActiveTurn, *, stopped: bool) -> None:
        """A turn is over: the chat is unread until the owner has it on screen, unless he
        stopped it, or Gary chose to say nothing in it. One that Gary's own stop cut off did not
        finish: that is an error to see (in the orchestrator, only of a message of his)."""
        store = self.runtime.store
        if turn.silent:
            return
        if not stopped:
            store.mark_ended(turn.session_id, error=turn.failed, why=turn.why)
        elif not self.closing:
            store.mark_stopped(turn.session_id)
        elif turn.source == "user" or self.main is None or not self.main.owns(turn.session_id):
            store.mark_ended(turn.session_id, error=True)

    def _seen(self, turn: ActiveTurn, wire: dict[str, Any]) -> None:
        """An event of a turn: the orchestrator follows those of the sessions it made."""
        if self.main is not None:
            with contextlib.suppress(Exception):  # a listener must never break a turn
                self.main.crew.seen(turn, wire)

    def _soon(self, work: Any) -> None:
        task = asyncio.get_running_loop().create_task(work)
        self._later.add(task)
        task.add_done_callback(self._later.discard)

    # background processes and subagents --------------------------------------------------------

    async def notify(self, session_id: str) -> None:
        """Run a short turn that tells the model which of its background processes ended, if
        the session is idle and has such notes. A running turn takes them itself."""
        await asyncio.sleep(0)  # let the turn that just ended finish closing
        if self.main is not None and self.main.archived(session_id):
            return
        registry = self.runtime.processes
        if not registry.pending.get(session_id):
            return
        if self.running(session_id) or session_id in registry.busy:
            return
        session = self.runtime.store.get_session(session_id)
        if session is None or session.parent_id is not None:
            registry.take_notes(session_id)  # a subagent's notes die with it
            return
        if not registry.may_notify(session_id):
            return  # too many already: they wait for the user's next turn
        from gary.processes import notify_text

        notices = registry.take_notes(session_id)
        first = [ProcessNote(n.process_id, n.command, n.exit_code, n.tail) for n in notices]
        self.start(session_id, notify_text(notices), None, source="notify", first=first)

    async def after_turn(self, session_id: str) -> None:
        """The chat is idle (a turn ended, or something came for it): the next thing that
        waited for that starts. Reports of background subagents first, one delegate call per
        turn; then an approval a subagent waits for; then what jobs delivered here; then a
        background process's note."""
        await asyncio.sleep(0)  # let the turn that just ended finish closing
        if self.running(session_id) or session_id in self.runtime.processes.busy:
            return
        if self.main is not None and self.main.archived(session_id):
            return  # at rest: it goes on when the orchestrator is brought back
        waiting = self.results.get(session_id)
        if waiting:
            call_id, children, text, interrupted = waiting.pop(0)
            if not waiting:
                del self.results[session_id]
            if self.runtime.store.get_session(session_id) is None:
                return  # the chat was deleted meanwhile
            first = [SubagentsReported(call_id, children, interrupted)]
            self.start(session_id, text, None, source=DELEGATE_SOURCE, first=first)
            return
        if self.delegations.pending_approvals(session_id):
            self.hold(session_id)
            return
        if self.main is not None and self.main.start_jobs(session_id):
            return
        if self.main is not None and self.main.crew.start_reports(session_id):
            return
        if self.main is not None and self.main.crew.next_send(session_id):
            return  # a message the orchestrator queued for this session goes now
        await self.notify(session_id)

    def child_event(self, session_id: str, event: Event) -> None:
        """A subagent of a delegate call that runs in the background sent ``event`` for chat
        ``session_id``. It goes into the chat's running turn, whoever started it (the clients
        follow that turn); with no turn running, an approval is held on screen in a turn of its
        own (``hold``) and anything else goes to the clients that watch the chat."""
        wire = to_wire(event)
        turn = self.running(session_id)
        if turn is not None:
            # never kept in ``turn.approvals``: the end of this turn must not refuse it, the
            # approvals route finds it in ``delegations``, and a ``hold`` turn shows it again
            # if it is still waiting when this turn ends
            turn.put(wire)
            self._emit(turn, wire)
            self._seen(turn, wire)
        elif isinstance(event, ApprovalNeeded):
            self._soon(self.after_turn(session_id))
        else:
            self.tell(session_id, wire)

    def _delegated(self, run: Any, text: str) -> None:
        """The last subagent of a background delegate call is done: its report turn starts
        when the chat is idle."""
        self.results.setdefault(run.session_id, []).append((run.call_id, run.info(), text, False))
        self._soon(self.after_turn(run.session_id))

    def recover(self) -> None:
        """At start: background delegate calls a restart cut off. Each chat gets a turn that
        says which work was interrupted."""
        found = self.delegations.interrupted()
        for session_id, call_id, children, text in found:
            self.results.setdefault(session_id, []).append((call_id, children, text, True))
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop (a test): the reports wait for the chat's next turn to end
        for session_id in {f[0] for f in found}:
            self._soon(self.after_turn(session_id))

    def hold(self, session_id: str) -> ActiveTurn:
        """A turn that only holds the approvals a background subagent waits for, while the chat
        is otherwise idle: every app shows it as it shows any approval of a running turn, the
        pushed notice included, and answers it through the same route. It ends when none is
        waiting any more. Stopping it stops the chat's subagents. Never spoken."""
        turn = ActiveTurn(session_id, DELEGATE_SOURCE)
        self._register(turn)
        turn.task = asyncio.create_task(self._hold(turn))
        return turn

    async def _hold(self, turn: ActiveTurn) -> None:
        closing: dict[str, Any] = {"type": "stream_end"}
        try:
            for approval in self.delegations.pending_approvals(turn.session_id):
                wire = to_wire(approval)
                await turn.publish(wire)
                self._emit(turn, wire)
                self._seen(turn, wire)
            # an approval that comes while this turn runs is put into it by ``child_event``
            changed = self.delegations.changed
            while True:
                changed.clear()
                if not self.delegations.pending_approvals(turn.session_id):
                    break
                await changed.wait()
        except asyncio.CancelledError:
            closing = {"type": "interrupted"}
            self.delegations.stop_session(turn.session_id)
        finally:
            turn.close()
            await asyncio.shield(turn.publish(closing, last=True))
            self._emit(turn, closing)
            self.tell(turn.session_id, {"type": "turn_ended", "source": turn.source})
            self.panel_changed(turn.session_id)
            self._soon(self.after_turn(turn.session_id))

    async def stop(self, session_id: str) -> dict[str, Any]:
        """The chat's Stop: the turn that runs in it; with none running, the subagents it has
        working in the background; for a subagent's own session, that subagent."""
        if await self.interrupt(session_id):
            return {"interrupted": True}
        stopped = self.delegations.stop_session(session_id)
        if not stopped and self.delegations.stop_child(session_id):
            stopped = 1
        # as before when there was nothing to stop
        return {"interrupted": True, "stopped": stopped} if stopped else {"interrupted": False}

    def child_turn(self, session_id: str) -> Any:
        """A delegate call runs a subagent in ``session_id``: its events go into a turn of its
        own here, so a client can open the child's session and follow it live."""
        turn = ActiveTurn(session_id, "subagent")
        self._register(turn)

        def sink(event: Event | None) -> None:
            if event is None:
                turn.close()
                turn.put({"type": "stream_end"}, last=True)
                self.tell(session_id, {"type": "turn_ended", "source": "subagent"})
                return
            turn.keep(event)
            turn.put(to_wire(event))

        return sink

    async def interrupt(self, session_id: str) -> bool:
        turn = self.running(session_id)
        if turn is None or turn.task is None:
            return False
        turn.task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await turn.task
        return True

    async def aclose(self) -> None:
        self.closing = True
        await self.delegations.aclose()
        for session_id in list(self.turns):
            await self.interrupt(session_id)


def _rss_bytes() -> int | None:
    """Resident memory of this process, where the system makes it cheap to read."""
    try:
        with open("/proc/self/statm", encoding="ascii") as handle:
            return int(handle.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError, IndexError):
        return None


class App:
    def __init__(self, runtime: Runtime, token: str, *, web_root: Path | None = None) -> None:
        self.runtime = runtime
        self.store = runtime.store
        self.token = token
        self._wiping: asyncio.Task[None] | None = None
        self.site: web.StaticSite | None = None
        self.web: web.WebAuth | None = None
        if runtime.config.serve_web:
            self.site = web.StaticSite(web_root or web.WEB_ROOT)
            self.web = web.WebAuth(runtime.config.home, token)
        self.hub = TurnHub(runtime)
        runtime.set_child_sink(self.hub.child_turn)
        runtime.on_memory_saved = lambda session_id, event: self.hub.tell(
            session_id, {"type": "memory_saved", **event}
        )
        runtime.on_title = self.hub.titled
        runtime.compactions.listener = self.hub.compaction
        runtime.processes.on_notice = lambda notice: self.hub._soon(
            self.hub.notify(notice.session_id)
        )
        runtime.processes.on_change = self._processes_changed
        runtime.set_delegations(self.hub.delegations)
        runtime.store.stop_stale_children()  # subagents a stopped daemon left running
        # delegate calls whose subagents that stop cut off: their chats are told
        self.hub.recover()
        # chats whose turn a restart cut off say so, instead of just ending
        starting = time.time()
        cut_off = runtime.store.close_interrupted_turns(
            t("error.restarted"), INTERRUPTED, since=time.time() - 2 * 86400
        )
        self.hub.on_event = self._turn_event
        self.pusher = Pusher(runtime.config.push, runtime.config.home)
        self.jobs = JobStore(runtime.store, runtime.config.timezone)
        self.main = Orchestrators(runtime, self.hub, self.jobs)
        self.main.to_inbox = self._to_inbox
        self.hub.main = self.main
        runtime.set_orchestration(self.main.crew)
        self.main.recover()
        # the orchestrator's sessions that the restart cut off are told there
        self.main.crew.recover(cut_off)
        for session_id in cut_off:  # a crash had no time to mark them
            request = runtime.store.last_request(session_id)
            own = self.main.owns(session_id) and not (request and request["speaker"])
            if not own and not runtime.store.was_stopped(session_id, starting):
                runtime.store.mark_ended(session_id, error=True)
        self.learning = LearningStore(runtime.store.conn)
        self.dreams = DreamScheduler(runtime, busy=lambda sid: self.hub.running(sid) is not None)
        self.scheduler = Scheduler(
            runtime.unattended_for,
            self.jobs,
            default_model=runtime.config.model,
            ctx=self._job_context(),
        )
        # the jobs tool's run starts a job the way POST /v1/jobs/{id}/run does
        runtime.set_job_starter(lambda job: self.scheduler.start(job) is not None)
        runtime.set_job_telling(self.main.telling)
        self.started_at = time.time()
        self.editor = ConfigEditor(runtime.config.home)
        # the recall gate's key can be set from Settings, under the name its config gives
        self.editor.extra_secrets = lambda: (self.runtime.config.memory.gate.api_key_env,)
        from gary.channels import ChannelManager

        self.channels = ChannelManager(self)
        # what this process started with, to tell which changes wait for a restart
        self.boot_config = runtime.config
        self.grok_login = GrokLogin()
        self.boot_secrets = self._secrets_seen()
        self._manual_runs: set[asyncio.Task[Any]] = set()
        self._browser: Any = None
        self._bank_browsers: dict[str, Any] = {}  # agents' own banks, by name
        from gary.memory.graphcache import GraphCache

        self.graph_cache = GraphCache()  # /v1/memory/graph answers, by bank and filter
        self.themes = ThemeStore(runtime.config.home)
        self.theme_market = theme_market.Market()
        self._theme_tasks: set[asyncio.Task[Any]] = set()
        self.voices = voice_service.VoiceVoices()
        self.traces = Traces(runtime.config.home)
        self.clips = Clips(runtime.config.home)

    def _processes_changed(self, session_id: str) -> None:
        items = [p.info() for p in self.runtime.processes.of_session(session_id)]
        self.hub.tell(session_id, {"type": "processes", "items": items})

    async def aclose(self) -> None:
        await self.channels.aclose()
        await self.hub.aclose()
        await self.pusher.aclose()
        if self._browser is not None:
            await self._browser.aclose()
        self.grok_login.cancel()
        wiping = [self._wiping] if self._wiping is not None else []
        for task in [*self._manual_runs, *self._theme_tasks, *wiping]:
            task.cancel()

    # plumbing --------------------------------------------------------------------------------

    def _authorized(self, request: Request) -> bool:
        """A right bearer token, or a web session cookie (with the CSRF check when the request
        changes something). A wrong bearer token is never saved by a cookie."""
        header = request.headers.get("authorization")
        if header is not None:
            scheme, _, given = header.partition(" ")
            return scheme.lower() == "bearer" and hmac.compare_digest(
                given.strip().encode(), self.token.encode()
            )
        session = self.web.session(request) if self.web is not None else None
        if session is None:
            return False
        if request.method not in web.SAFE_METHODS and not self.web.allows(request, session):
            raise HttpError(403, "this request did not come from Gary's own page")
        return True

    def _session(self, ref: str) -> Session:
        session = (
            self.store.latest_session() if ref == "latest" else self.store.resolve_session(ref)
        )
        if session is None:
            raise HttpError(404, f"no session matches '{ref}'")
        return session

    async def handle(self, request: Request) -> Response | EventStream | ByteStream:
        parts = [part for part in request.path.split("/") if part]
        method = request.method
        if parts[:1] != ["v1"]:
            if self.site is not None and method in ("GET", "HEAD"):
                return self.site.answer(request)
            raise HttpError(404, "not found")
        route = parts[1:]
        if method == "GET" and route == ["health"]:
            return Response(200, {"status": "ok", "version": __version__, "api": API_LEVEL})
        if route[:1] == ["web"]:
            if self.web is None:
                raise HttpError(404, "the web UI is off ([serve] web = false)")
            return self.web.handle(method, route[1:], request)
        if (
            method == "GET"
            and len(route) == 3
            and route[0] == "artifacts"
            and route[2] == "raw"
            and request.query.get("sig")
        ):
            # an <iframe src> or a new tab can't carry the token: the signed path stands in
            if not hmac.compare_digest(str(request.query["sig"]), self._artifact_sig(route[1])):
                raise HttpError(403, "that link is not for this artifact")
            return self._artifact_raw(route[1], request)
        if route[:1] == ["nodes"] and len(route) > 1:
            answer = self._node(method, route[1], route[2:], request)
            if answer is not None:
                return answer
        if not self._authorized(request):
            return Response(
                401, {"error": "missing or wrong token"}, {"www-authenticate": "Bearer"}
            )

        if method == "GET" and route == ["status"]:
            return Response(200, self._status())
        if method == "GET" and route == ["usage"]:
            usage = self._usage(_int(request.query.get("days"), 28))
            usage["plan"] = await self._plan()
            usage["grok_plan"] = await self._grok_plan()
            return Response(200, usage)
        if method == "GET" and route == ["models"]:
            return Response(200, await self._models())
        if method == "GET" and route == ["agents"]:
            return Response(200, {"agents": self._agents()})
        if route[:1] == ["sessions"]:
            return await self._sessions(method, route[1:], request)
        if route[:1] == ["orchestrators"]:
            return await self._orchestrators(method, route[1:], request)
        if route in (["orchestrator"], ["orchestrator", "sessions"]):
            # an app from before API 40 knows one: the one used last
            if method != ("GET" if len(route) == 2 else "POST"):
                raise HttpError(405, "method not allowed")
            row = self._shown_orchestrators().last_used()
            if row is None:
                raise HttpError(409, t("orchestration.no_one"))
            if len(route) == 2:
                limit = _int(request.query.get("limit"), 50)
                return Response(200, self.main.crew.panel(row.id, limit))
            return Response(200, self._describe(self._session(row.id)))
        if method == "POST" and route == ["uploads"]:
            return self._upload(request)
        if route[:1] == ["config"]:
            return await self._config(method, route[1:], request)
        if route[:1] == ["grok"]:
            return await self._grok(method, route[1:], request)
        if route[:1] == ["channels"]:
            return await self._channels(method, route[1:])
        if method == "GET" and route == ["job-chats"]:
            return self._left_job_chats(_int(request.query.get("limit"), 50))
        if method == "DELETE" and len(route) == 2 and route[0] == "jobs":
            return await self._delete_job(route[1], chats=request.query.get("chats") == "1")
        if route[:1] == ["jobs"]:
            return self._jobs(method, route[1:], request)
        if route[:1] == ["skills"] and method == "GET":
            return self._skills(route[1:])
        if route[:2] == ["memory", "gate"]:
            return await self._gate(method, route[2:], request)
        if route[:1] == ["memory"]:
            return await self._memory(method, route[1:], request)
        if route[:1] == ["learning"]:
            return await self._learning(method, route[1:], request)
        if route[:1] == ["devices"]:
            return self._devices(method, route[1:], request)
        if route[:1] == ["nodes"]:
            return self._nodes(method, route[1:], request)
        if route[:1] == ["trust"] and method == "GET":
            return self._trust(route[1:], request)
        if route[:1] == ["vault"]:
            return self._vault(method, route[1:], request)
        if route[:1] == ["computer"]:
            return await self._computer(method, route[1:], request)
        if route[:1] == ["artifacts"]:
            return self._artifacts(method, route[1:], request)
        if route[:1] == ["themes"]:
            return await self._themes(method, route[1:], request)
        if route[:1] == ["voice"]:
            return await self._voice(method, route[1:], request)
        raise HttpError(404, "not found")

    # voice -------------------------------------------------------------------------------------

    def _voice_json(self) -> dict[str, Any]:
        from gary.agent.voice import fast_models

        config = self.runtime.config
        # the fast model each provider would talk on when [voice] model is empty (automatic), and
        # the names this home sends with every clip after his own key terms
        return {
            **voice_service.state(config.voice),
            "fast": fast_models(config),
            "auto_terms": voice_terms.automatic(config),
        }

    async def _voice(
        self, method: str, route: list[str], request: Request
    ) -> Response | ByteStream:
        config = self.runtime.config.voice
        if not route and method == "GET":
            return Response(200, self._voice_json())
        if method == "POST" and request.headers.get("x-gary-agent"):
            # Gary's own tools may not spend the owner's credits on speech
            raise HttpError(403, "Gary can't use voice by itself")
        if route == ["trace"] and method == "POST":
            if not config.trace:
                return Response(200, {"kept": 0, "dropped": 0, "off": True})
            try:
                return Response(200, self.traces.add(request.json()))
            except TraceError as exc:
                raise HttpError(400, str(exc)) from exc
        if route == ["traces"] and method == "GET":
            return Response(200, {"traces": self.traces.list()})
        if route == ["clips"] and method == "GET":
            return Response(200, {"clips": self.clips.list(), "on": config.keep_clips})
        try:
            if route == ["voices"] and method == "GET":
                provider = voice_service.ready(config)
                language = request.query.get("language", "") or config.language
                return Response(
                    200,
                    await self.voices.list(
                        provider, voice_service.short_language(language), config.tts_model
                    ),
                )
            if route == ["models"] and method == "GET":
                provider = voice_service.ready(config)
                return Response(200, await voice_service.models(provider, config, self.voices))
            if route == ["usage"] and method == "GET":
                provider = voice_service.ready(config)
                return Response(200, await voice_service.usage(provider))
            if route == ["transcribe"] and method == "POST":
                provider = voice_service.ready(config)
                heard = await voice_service.transcribe(
                    provider, config, request, voice_terms.sent(self.runtime.config)
                )
                if config.keep_clips:
                    voice_service.keep_clip(self.clips, config, request, heard)
                elif self.clips.folder.exists():
                    self.clips.clear()  # the switch went off in the file itself
                return Response(200, heard)
            if route == ["speak"] and method == "POST":
                provider = voice_service.ready(config)
                chunks = await voice_service.speak(provider, config, self.voices, request.json())
                return ByteStream(chunks, "audio/mpeg")
        except VoiceError as exc:
            raise HttpError(exc.status, str(exc)) from exc
        raise HttpError(404, "not found")

    # themes ------------------------------------------------------------------------------------

    def _themes_json(self) -> dict[str, Any]:
        entries = self.themes.list()
        return {
            "active": active_id(self.runtime.config.appearance.theme, entries),
            "schema": theme_schema.SCHEMA,
            "themes": entries,
        }

    def _theme_id(self, text: Any) -> Any:
        try:
            return parse_id(text)
        except ThemeIdError as exc:
            raise HttpError(400, t("themes.bad_id")) from exc

    async def _themes(self, method: str, route: list[str], request: Request) -> Response:
        if method != "GET" and request.headers.get("x-gary-agent"):
            # Gary's own tools may read themes, never change what the apps look like
            raise HttpError(403, "Gary can't change its own settings")
        if not route and method == "GET":
            return Response(200, self._themes_json())
        if route == ["active"] and method == "PUT":
            tid = self._theme_id(request.json().get("id"))
            entry = self.themes.get(tid)
            if entry is None:
                raise HttpError(404, t("themes.unknown"))
            if entry.get("problem"):
                raise HttpError(409, t("themes.broken", problem=entry["problem"]))
            self._use_theme(tid.id)
            return Response(200, self._themes_json())
        if route == ["install"] and method == "POST":
            return await self._theme_install(request.json())
        if route == ["market"] and method == "GET":
            return await self._theme_market(request)
        if route == ["asset"] and method == "GET":
            return await self._theme_asset(request)
        if route and method == "DELETE":
            # the id comes from the path as the client wrote it, not from its split-up pieces
            tid = self._theme_id(request.path.partition("/v1/themes/")[2])
            if tid.kind == "builtin":
                raise HttpError(409, t("themes.builtin_stays"))
            if not self.themes.remove(tid):
                raise HttpError(404, t("themes.unknown"))
            if self.runtime.config.appearance.theme == tid.id:
                self._use_theme(BUILTIN_THEME)
            return Response(200, {**self._themes_json(), "deleted": tid.id})
        raise HttpError(404, "not found")

    def _use_theme(self, theme_id: str) -> None:
        try:
            config, _ = self.editor.change({"appearance": {"theme": theme_id}})
        except ChangeError as exc:
            raise HttpError(400, str(exc)) from exc
        self.runtime.reconfigure(config)

    async def _theme_install(self, body: dict[str, Any]) -> Response:
        tid = self._theme_id(body.get("id"))
        if tid.kind != "market":
            raise HttpError(400, t("themes.not_market_id"))
        sha = body.get("sha")
        if sha is not None:
            sha = sha.lower() if isinstance(sha, str) else ""
            if not COMMIT_SHA.fullmatch(sha):
                raise HttpError(400, t("themes.bad_sha"))
        try:
            sha = sha or await theme_market.head_commit(tid)
            data, files = await theme_market.fetch_package(tid, sha)
            # checking the stylesheet and the pictures takes a moment: not on the daemon's loop
            entry, first = await asyncio.to_thread(self.themes.save_market, tid, sha, data, files)
        except theme_market.MarketError as exc:
            raise HttpError(exc.status, str(exc)) from exc
        except ThemeInvalid as exc:
            return Response(422, {"error": t("themes.invalid"), "errors": exc.errors})
        market = self.runtime.config.themes.market
        if first and market:
            task = asyncio.get_running_loop().create_task(
                theme_market.tell_installed(market, tid.id)
            )
            self._theme_tasks.add(task)
            task.add_done_callback(self._theme_tasks.discard)
        return Response(200, {"theme": entry})

    async def _theme_asset(self, request: Request) -> Response:
        name = request.query.get("name")
        if not name or "id" not in request.query:
            raise HttpError(400, t("themes.file_args"))
        tid = self._theme_id(request.query["id"])
        try:
            raw, kind = await asyncio.to_thread(self.themes.read_file, tid, name)
        except ThemeFileMissing as exc:
            raise HttpError(404, t("themes.no_file")) from exc
        except ThemeInvalid as exc:
            raise HttpError(409, t("themes.broken", problem=exc.errors[0])) from exc
        return Response(
            200,
            body=raw,
            headers={
                "content-type": kind,
                "content-security-policy": "sandbox",
                "x-content-type-options": "nosniff",
                "cache-control": "private, no-cache",
            },
        )

    async def _theme_market(self, request: Request) -> Response:
        market = self.runtime.config.themes.market
        if not market:
            return Response(200, {"themes": [], "off": True})
        q = " ".join(str(request.query.get("q") or "").split())[:100]
        sort = request.query.get("sort") or "new"
        if sort not in theme_market.SORTS:
            raise HttpError(400, t("themes.bad_sort"))
        try:
            data, stale, failed = await self.theme_market.themes(market, q, sort)
        except theme_market.MarketError as exc:
            raise HttpError(502, str(exc)) from exc
        have = {e["id"]: e for e in self.themes.list() if e["source"] == "market"}
        themes = [
            {
                **item,
                "installed": item["id"] in have,
                "update": item["id"] in have and have[item["id"]].get("sha") != item["sha"],
            }
            for item in data["themes"]
        ]
        answer: dict[str, Any] = {"themes": themes, "total": data["total"]}
        if failed is None:
            return Response(200, answer)
        return Response(502, {"error": str(failed), **answer, "stale": True})

    # artifacts ---------------------------------------------------------------------------------

    def _artifact_sig(self, artifact_id: str) -> str:
        """What lets a link open one artifact without the token: a MAC of its id under the token,
        so it opens that artifact's /raw and nothing else, and dies with the token."""
        mac = hmac.new(self.token.encode(), f"artifact-raw:{artifact_id}".encode(), "sha256")
        return mac.hexdigest()[:32]

    def _artifact_json(self, artifact: Any, store: Any, *, head: bool = False) -> dict[str, Any]:
        _, content = store.content(artifact.id, artifact.version)
        data = artifact.public()
        data["excerpt"] = artifact_excerpt(artifact.kind, content)
        if head:
            data["head"] = "\n".join(content[:4000].splitlines()[:14])
        sig = self._artifact_sig(artifact.id)
        data["raw"] = f"/v1/artifacts/{quote(artifact.id)}/raw?sig={sig}"
        return data

    def _artifacts(self, method: str, route: list[str], request: Request) -> Response:
        from gary.artifacts import KINDS, ArtifactError, ArtifactStore, NotFound

        store = ArtifactStore(self.store.conn)
        try:
            if not route and method == "GET":
                query = request.query
                kind = query.get("kind") or ""
                if kind and kind not in KINDS:
                    raise HttpError(400, f"kind must be one of {', '.join(KINDS)}")
                limit = min(max(_int(query.get("limit"), 200), 1), 1000)
                found = store.list(
                    query=(query.get("q") or "").strip(),
                    kind=kind,
                    agent=query.get("agent") or "",
                    session=query.get("session") or "",
                    limit=limit,
                )
                return Response(
                    200,
                    {
                        "artifacts": [self._artifact_json(a, store, head=True) for a in found],
                        "total": store.count(),
                    },
                )
            if len(route) == 1:
                artifact = store.get(route[0])
                if method == "GET":
                    raw = request.query.get("version")
                    version = None if raw in (None, "") else _int(raw, -1)
                    if version is not None and version < 1:
                        raise HttpError(400, "version is a whole number from 1")
                    number, content = store.content(artifact.id, version)
                    session = (
                        self.store.get_session(artifact.session_id) if artifact.session_id else None
                    )
                    return Response(
                        200,
                        {
                            **self._artifact_json(artifact, store),
                            "shown": number,
                            "content": content,
                            "history": store.versions(artifact.id),
                            "session_title": session.title if session else None,
                        },
                    )
                if method == "PATCH":
                    body = request.json()
                    if not isinstance(body, dict) or not body or set(body) - {"title", "pinned"}:
                        raise HttpError(400, "send any of {title, pinned}")
                    if "title" in body:
                        artifact = store.rename(artifact.id, body["title"])
                    if "pinned" in body:
                        if not isinstance(body["pinned"], bool):
                            raise HttpError(400, "pinned must be true or false")
                        artifact = store.set_pinned(artifact.id, body["pinned"])
                    return Response(200, self._artifact_json(artifact, store))
                if method == "DELETE":
                    store.delete(artifact.id)
                    return Response(200, {"deleted": artifact.id})
            if len(route) == 2 and route[1] == "raw" and method == "GET":
                return self._artifact_raw(route[0], request)
        except NotFound as exc:
            raise HttpError(404, str(exc)) from exc
        except ArtifactError as exc:
            raise HttpError(400, str(exc)) from exc
        raise HttpError(404, "not found")

    def _artifact_raw(self, artifact_id: str, request: Request) -> Response:
        """One version as a document of its own, in a sandbox with an opaque origin."""
        from gary.artifacts import (
            CONTENT_TYPES,
            RAW_CSP,
            SVG_FRAME,
            ArtifactStore,
            NotFound,
            file_name,
        )

        store = ArtifactStore(self.store.conn)
        raw = request.query.get("version")
        try:
            artifact = store.get(artifact_id)
            version = None if raw in (None, "") else _int(raw, -1)
            if version is not None and version < 1:
                raise HttpError(400, "version is a whole number from 1")
            number, content = store.content(artifact.id, version)
        except NotFound as exc:
            raise HttpError(404, str(exc)) from exc
        name = file_name(artifact.title, artifact.kind, artifact.language)
        kind_type = CONTENT_TYPES[artifact.kind]
        if artifact.kind == "svg" and request.query.get("frame") == "1":
            # in a frame, an svg sits in a page of its own, scaled to fit, on Gary's dark ground
            content = SVG_FRAME + content
            kind_type = CONTENT_TYPES["html"]
        return Response(
            200,
            body=content.encode("utf-8"),
            headers={
                "content-type": kind_type,
                "content-security-policy": RAW_CSP,
                "x-content-type-options": "nosniff",
                "referrer-policy": "no-referrer",
                "cache-control": "no-cache",
                "content-disposition": f"inline; filename*=UTF-8''{quote(name)}",
                "x-artifact-version": str(number),
            },
        )

    # Gary's computer -------------------------------------------------------------------------

    async def _computer(
        self, method: str, route: list[str], request: Request
    ) -> Response | EventStream:
        from gary.computer import ComputerError

        comp = self.runtime.computer
        try:
            if route == [] and method == "GET":
                return Response(200, await comp.state())
            if method == "GET" and route == ["log"]:
                limit = min(max(_int(request.query.get("limit"), 100), 1), 500)
                session = request.query.get("session") or None
                return Response(200, {"steps": comp.log_entries(session, limit)})
            if method == "GET" and len(route) == 3 and route[0] == "log":
                which = route[2].removesuffix(".jpg")
                if which not in ("before", "after") or not route[1].isdigit():
                    raise HttpError(404, "not found")
                path = comp.log_dir / f"{int(route[1])}-{which}.jpg"
                if not path.is_file():
                    raise HttpError(404, "no picture for that step")
                return Response(200, body=path.read_bytes(), headers={"content-type": "image/jpeg"})
            if not comp.enabled:
                raise HttpError(403, "Gary's computer is off. Turn it on in Settings > Features.")
            if method == "POST" and route == ["start"]:
                await comp.ensure()
                return Response(200, await comp.state())
            if method == "POST" and route == ["stop"]:
                comp.give_back()
                await comp.backend.stop()
                return Response(200, await comp.state())
            if method == "POST" and route == ["reset"]:
                comp.give_back()
                await comp.backend.reset()
                return Response(200, await comp.state())
            if method == "POST" and route == ["takeover"]:
                await comp.ensure()
                comp.take_over()
                return Response(200, await comp.state())
            if method == "POST" and route == ["return"]:
                offer = comp.give_back()
                state = await comp.state()
                # the offer to save the typed login; its password stays on the server
                state["save_offer"] = (
                    {"origin": offer["origin"], "username": offer.get("username", "")}
                    if offer and offer.get("origin", "").startswith(SAVEABLE)
                    else None
                )
                comp.pending_offer = offer or None
                return Response(200, state)
            if method == "POST" and route == ["save-login"]:
                offer = getattr(comp, "pending_offer", None)
                comp.pending_offer = None
                if not offer:
                    raise HttpError(404, "there is no login to save")
                name = str(request.json().get("name") or "").strip()
                item = self.runtime.vault.add(
                    {
                        "type": "login",
                        "name": name or offer["origin"].split("://", 1)[-1],
                        "origin": offer["origin"],
                        "username": offer.get("username", ""),
                        "password": offer["password"],
                    }
                )
                return Response(201, item.public())
            if method == "POST" and route == ["input"]:
                await comp.owner_input(request.json())
                return Response(200, {"ok": True, "url": comp.url, "tabs": comp.tabs})
            if method == "GET" and route == ["frames"]:
                return EventStream(self._frames(comp, _int(request.query.get("fps"), 4)))
        except ComputerError as exc:
            raise HttpError(409, str(exc)) from exc
        except Exception as exc:
            from gary.vault import VaultError

            if isinstance(exc, VaultError):
                raise HttpError(exc.status, str(exc)) from exc
            raise
        raise HttpError(404, "not found")

    async def _frames(self, comp: Any, fps: int):
        """The live view: JPEG frames as server-sent events, for as long as someone watches.
        It starts nothing: a stopped computer sends one note and waits."""
        from gary.computer import ComputerError

        period = 1 / min(max(fps, 1), 10)
        index = 0
        while True:
            started = asyncio.get_running_loop().time()
            frame: dict[str, Any]
            try:
                if not await comp.backend.running():
                    frame = {"type": "stopped", "owner_control": comp.owner_control}
                    await asyncio.sleep(2)
                else:
                    # quick: a busy page skips a frame, it doesn't hold up the agent's steps
                    shot = await comp.call(
                        {"op": "screenshot", "format": "jpeg", "quality": 55, "quick": True}
                    )
                    if index % 4 == 0:  # the tabs and address now and then, for the bars above
                        try:
                            comp.tabs = list((await comp.call({"op": "tabs"})).get("tabs") or [])
                        except ComputerError:  # an image from before tabs: the address alone
                            await comp.call({"op": "origin"})
                    frame = {
                        "type": "frame",
                        "data": shot["data"],
                        "width": shot.get("width"),
                        "height": shot.get("height"),
                        "url": comp.url,
                        "tabs": comp.tabs,
                        "owner_control": comp.owner_control,
                    }
            except ComputerError as exc:
                frame = {"type": "error", "message": str(exc)}
                await asyncio.sleep(2)
            index += 1
            yield index, str(frame["type"]), frame
            spent = asyncio.get_running_loop().time() - started
            await asyncio.sleep(max(0.0, period - spent))

    # the Vault -------------------------------------------------------------------------------
    # Only metadata leaves these routes, except POST .../reveal, which checks the passphrase
    # every time (a Gary token alone never shows a secret) and is rate-limited by the Vault.

    def _vault(self, method: str, route: list[str], request: Request) -> Response:
        from gary import sandbox
        from gary.vault import VaultError

        vault = self.runtime.vault

        def state() -> dict[str, Any]:
            return {
                **vault.status(),
                "enabled": self.runtime.config.security.vault,
                "auto_unlock_offered": sandbox.available() and self.runtime.config.security.sandbox,
            }

        if not self.runtime.config.security.vault and not (route == [] and method == "GET"):
            raise HttpError(403, "The Vault is off. Turn it on in Settings > Features.")
        try:
            if route == [] and method == "GET":
                return Response(200, state())
            if route == ["setup"] and method == "POST":
                body = request.json()
                unlock = str(body.get("unlock") or "passphrase")
                if unlock == "auto" and not state()["auto_unlock_offered"]:
                    raise HttpError(400, "auto-unlock needs the terminal sandbox (Linux)")
                vault.setup(str(body.get("passphrase") or ""), unlock)
                return Response(200, state())
            if route == ["unlock"] and method == "POST":
                vault.unlock(str(request.json().get("passphrase") or ""))
                return Response(200, state())
            if route == ["lock"] and method == "POST":
                vault.lock()
                return Response(200, state())
            if route == ["passphrase"] and method == "POST":
                body = request.json()
                vault.change_passphrase(str(body.get("old") or ""), str(body.get("new") or ""))
                return Response(200, state())
            if route == ["mode"] and method == "POST":
                body = request.json()
                mode = str(body.get("unlock") or "")
                if mode == "auto" and not state()["auto_unlock_offered"]:
                    raise HttpError(400, "auto-unlock needs the terminal sandbox (Linux)")
                vault.set_unlock_mode(mode, str(body.get("passphrase") or ""))
                return Response(200, state())
            if route == ["items"] and method == "GET":
                return Response(200, {"items": [i.public() for i in vault.items()]})
            if route == ["items"] and method == "POST":
                return Response(201, vault.add(request.json()).public())
            if route == ["uses"] and method == "GET":
                limit = min(max(_int(request.query.get("limit"), 50), 1), 500)
                return Response(200, {"uses": vault.uses(limit)})
            if route == ["import"] and method == "POST":
                body = request.json()
                kind = body.get("format") or None
                return Response(200, vault.import_csv(str(body.get("csv") or ""), kind))
            if route == ["export"] and method == "POST":
                return Response(200, vault.export(str(request.json().get("passphrase") or "")))
            if len(route) == 2 and route[0] == "items":
                if method == "PATCH":
                    return Response(200, vault.update(route[1], request.json()).public())
                if method == "DELETE":
                    vault.delete(route[1])
                    return Response(200, {"deleted": True})
                if method == "GET":
                    return Response(200, vault.get(route[1]).public())
            if (
                len(route) == 3
                and route[0] == "items"
                and route[2] == "reveal"
                and method == "POST"
            ):
                passphrase = str(request.json().get("passphrase") or "")
                return Response(200, vault.reveal(route[1], passphrase))
        except VaultError as exc:
            raise HttpError(exc.status, str(exc)) from exc
        raise HttpError(404, "not found")

    # the recall gate --------------------------------------------------------------------------

    def _gate_config(self) -> dict[str, Any]:
        from gary.config import GATE_MODELS, GATE_URLS
        from gary.memory.gate import key_for, needs_key

        gate = self.runtime.config.memory.gate
        return {
            "enabled": gate.enabled,
            "provider": gate.provider,
            "url": gate.url,  # empty: the provider's own, below
            "model": gate.model,
            "threshold": gate.threshold,
            "first_message": gate.first_message,
            "timeout_ms": gate.timeout_ms,
            "api_key_env": gate.api_key_env,
            "key_set": key_for(gate) is not None,
            "key_needed": needs_key(gate),
            "default_urls": dict(GATE_URLS),
            "default_models": dict(GATE_MODELS),
        }

    async def _gate(self, method: str, route: list[str], request: Request) -> Response:
        if not route and method == "GET":
            limit = min(max(_int(request.query.get("limit"), 50), 1), 200)
            return Response(
                200, {"gate": self._gate_config(), "decisions": self.store.gate_log(limit=limit)}
            )
        if route == ["test"] and method == "POST":
            body = request.json()
            message = body.get("message") if isinstance(body, dict) else None
            previous = body.get("previous") or "" if isinstance(body, dict) else ""
            if not isinstance(message, str) or not message.strip():
                raise HttpError(400, "send {message} as text")
            if not isinstance(previous, str):
                raise HttpError(400, "previous must be text")
            # the settings as they are now, on or off: the test box is for trying it first
            found = await self.runtime.gate.score(
                message, previous, settings=self.runtime.config.memory.gate
            )
            return Response(200, found.wire())
        if route in ([], ["test"]):
            raise HttpError(405, "method not allowed")
        raise HttpError(404, "not found")

    # trust -----------------------------------------------------------------------------------

    def _trust_state(self) -> dict[str, Any]:
        config = self.runtime.config
        return {
            "enabled": config.trust.enabled,
            "model": config.trust.model,
            "timeout": config.trust.timeout,
            "payment_locked": True,  # payments always ask; not a setting
            "approval_mode": config.approval_mode,
        }

    def _trust(self, route: list[str], request: Request) -> Response:
        if not route:
            return Response(200, self._trust_state())
        if route == ["log"]:
            limit = min(max(_int(request.query.get("limit"), 100), 1), 500)
            before = _int(request.query.get("before"), 0) or None
            session = request.query.get("session") or None
            entries = self.store.trust_log(session_id=session, limit=limit, before=before)
            titles: dict[str, str] = {}
            for entry in entries:
                sid = entry.get("session_id")
                if sid and sid not in titles:
                    found = self.store.get_session(sid)
                    titles[sid] = found.title if found else ""
                entry["session_title"] = titles.get(sid or "", "")
            return Response(200, {"entries": entries})
        raise HttpError(404, "not found")

    # status and usage ------------------------------------------------------------------------

    def _status(self) -> dict[str, Any]:
        mcp = self.runtime.mcp
        return {
            "version": __version__,
            "pid": os.getpid(),
            "python": sys.version.split()[0],
            "uptime_seconds": int(time.time() - self.started_at),
            "rss_bytes": _rss_bytes(),
            "model": self.runtime.config.model,
            "running_turns": sorted(s for s in self.hub.turns if self.hub.running(s)),
            "compacting": self.runtime.compactions.sessions(),
            "mcp": {
                "servers": {name: len(tools) for name, tools in mcp.tools.items()} if mcp else {},
                "errors": dict(mcp.errors) if mcp else {},
            },
            "skills": len(self.runtime.skills.skills),
            "memory": self.runtime.memory is not None,
            "jobs": len(self.jobs.every()),
            "inbox_unread": self.store.unread_count(),
            "orchestrators_waiting": self.main.waiting(),
            "artifacts": ArtifactStore(self.store.conn).count(),
            "web": self.site is not None and self.site.built,
        }

    def _usage(self, days: int = 28) -> dict[str, Any]:
        since = week_start().timestamp()
        month = month_start().timestamp()
        median, count = self.store.latency_since(since)
        return {
            "daily": self._daily(min(max(days, 1), USAGE_DAYS_MAX)),
            "week_start": since,
            "week": usage_json(self.store.usage_this_week()),
            "by_model": [
                {"model": model, **usage_json(totals)}
                for model, totals in self.store.usage_by_model_since(since)
            ],
            "month_start": month,
            "month": usage_json(self.store.usage_since(month)),
            "month_by_model": [
                {"model": model, **usage_json(totals)}
                for model, totals in self.store.usage_by_model_since(month)
            ],
            "month_daily": self._month_daily(),
            "recall": self.store.recall_latency_since(since),
            "first_token_ms_median": median,
            "first_token_samples": count,
        }

    async def _plan(self) -> dict[str, Any] | None:
        """The Claude subscription's 5-hour and weekly windows, when a provider runs on it."""
        from gary import plan_usage

        if not plan_usage.uses_subscription(self.runtime.config):
            return None
        usage = await asyncio.to_thread(plan_usage.fetch)
        return usage.to_json() if usage else None

    async def _grok_plan(self) -> dict[str, Any] | None:
        """The Grok subscription's week, when a provider runs on it."""
        from gary import grok_plan

        plan = await asyncio.to_thread(grok_plan.fetch, self.runtime.config)
        return plan.to_json() if plan else None

    def _daily(self, days: int) -> list[dict[str, Any]]:
        """Tokens per local day for the last ``days`` days, today last, with empty days kept."""
        today = date.today()
        first = today - timedelta(days=days - 1)
        since = datetime.combine(first, datetime.min.time()).timestamp()
        found = dict(self.store.usage_by_day_since(since))
        out = []
        for offset in range(days):
            day = (first + timedelta(days=offset)).isoformat()
            out.append({"day": day, **usage_json(found.get(day, UsageTotals()))})
        return out

    def _month_daily(self) -> list[dict[str, Any]]:
        """Tokens per local day for every day of the current month, the days after today
        empty."""
        first = month_start().date()
        following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
        found = dict(self.store.usage_by_day_since(month_start().timestamp()))
        out = []
        day = first
        while day < following:
            out.append(
                {"day": day.isoformat(), **usage_json(found.get(day.isoformat(), UsageTotals()))}
            )
            day += timedelta(days=1)
        return out

    async def _models(self) -> dict[str, Any]:
        """The providers that are set up and their models, for a model picker. Providers whose
        answer is a day old are asked again first, in a thread so nothing else waits."""
        from gary.providers.catalog import Catalog, in_picker_order, model_groups

        config = self.runtime.config
        fetched = await asyncio.to_thread(Catalog(config).refresh)
        used = [config.model, *(session.model for session in self.store.list_sessions(15))]
        return {
            "providers": [
                {"name": group.provider, "access": group.access, "models": list(group.models)}
                for group in in_picker_order(model_groups(config, used, fetched))
            ],
            "efforts": list(EFFORTS),
            "default_effort": config.effort,
        }

    # sessions --------------------------------------------------------------------------------

    def _describe(
        self, session: Session, *, messages: bool = False, last: int | None = None, brief=False
    ) -> dict[str, Any]:
        from gary.agent.compression import context_window

        compression = self.runtime.config.compression
        window = context_window(session.model, compression)
        data = session_json(
            session,
            **self._marks(session, self.store.unread([session.id])),
            **self._made(session, self.store.made_by([session.id])),
            message_count=self.store.message_count(session.id),
            answered=bool(self.store.answered([session.id])),
            orchestrator=self.main.owns(session.id),
            context_tokens=self.store.context_tokens(session.id),
            memory_tokens=self.store.memory_tokens(session.id),
            context_window=window,
            compact_at=int(window * compression.threshold),
            usage=usage_json(self.store.usage_for_session(session.id)),
            models_used=self.store.models_used(session.id),
            running=self.hub.running(session.id) is not None,
            compacting=self.runtime.compactions.active(session.id),
            # whether the next message compacts it: the compressor's own answer, so the apps
            # never guess (it is false when compaction is off, or just ran and left it large)
            compact_due=self.runtime.agent_for(session.profile).compressor.should_compact(session),
            children=self._children(session),
            processes=[p.info() for p in self.runtime.processes.of_session(session.id)],
        )
        if session.run_state:
            data["run_state"] = self._run_state(session)
        origin = self.store.forked_from(session.id)
        if origin is not None:
            found = self.store.get_session(origin["id"])
            ids = self.store.message_ids(origin["id"]) if found else []
            data["forked_from"] = {
                "id": origin["id"],
                "title": found.title if found else None,  # None: the original was deleted
                # the answer's index in the original's messages (None when it is gone)
                "message": ids.index(origin["message"]) if origin["message"] in ids else None,
            }
        if messages and last is not None:
            data |= self._some_messages(session, data["children"], last, None, brief)
        elif messages:
            data["messages"] = [self._with_summaries(m) for m in self.store.messages(session.id)]
        return data

    def _some_messages(
        self,
        session: Session,
        children: list[dict[str, Any]],
        last: int,
        before: int | None,
        brief: bool,
    ) -> dict[str, Any]:
        """A part of a chat, with the subagents of the calls in it."""
        found, first = self.store.newest_messages(session.id, last, before)
        calls = {
            block.get("id")
            for message in found
            if isinstance(message["content"], list)
            for block in message["content"]
            if isinstance(block, dict) and block.get("type") == "tool_use"
        }
        found = [self._with_summaries(m) for m in found]
        return {
            "messages": [shortened(m) for m in found] if brief else found,
            "messages_from": first,
            "children": [c for c in children if c["parent_call"] in calls],
        }

    def _children(self, session: Session) -> list[dict[str, Any]]:
        return [
            {
                "id": child.id,
                "title": child.title,
                "parent_call": child.parent_call,
                "run_state": self._run_state(child),
                "model": child.model,
            }
            for child in self.store.children(session.id)
        ]

    def _marks(self, session: Session, unread: dict[str, bool]) -> dict[str, Any]:
        """What the mark at the left of a chat's row shows, besides ``running``."""
        return {
            "unread": session.id in unread,
            "unread_error": unread.get(session.id, False),
            "waiting_on": self.main.crew.waiting_on(session.id),
        }

    @staticmethod
    def _made(session: Session, made: dict[str, tuple[str, str]]) -> dict[str, Any]:
        """Who made a session: an orchestrator (and which), a job, a delegate call, or the
        owner."""
        if session.id in made:
            main, name = made[session.id]
            return {"made_by": "orchestrator", "orchestrator_ref": {"id": main, "name": name}}
        by = "job" if session.kind == "job" else "subagent" if session.parent_id else "owner"
        return {"made_by": by, "orchestrator_ref": None}

    # orchestrators ---------------------------------------------------------------------------

    def _shown_orchestrators(self) -> Orchestrators:
        if not self.main.enabled:
            raise HttpError(409, t("orchestration.hidden"))
        return self.main

    async def _orchestrators(self, method: str, route: list[str], request: Request) -> Response:
        if not route and method == "GET":
            archived = request.query.get("archived") in ("1", "true")
            found = self.main.listed(archived=archived) if self.main.enabled else []
            return Response(200, {"orchestrators": found})
        main = self._shown_orchestrators()
        if method != "GET" and request.headers.get("x-gary-agent"):
            # their instructions reach every later session (docs/design/security.md)
            raise HttpError(403, "Gary can't change orchestrators this way")
        if not route:
            if method != "POST":
                raise HttpError(405, "method not allowed")
            fields = self._orchestrator_settings(request.json())
            row = create_orchestrator(self.store, self.runtime.config, fields)
            return Response(201, main.describe(row))
        row = self._orchestrator(route[0])
        if route[1:] == ["sessions"] and method == "GET":
            limit = _int(request.query.get("limit"), 50)
            return Response(200, main.crew.panel(row.id, limit))
        if len(route) > 1:
            raise HttpError(404, "not found")
        if method == "GET":
            return Response(200, main.describe(row))
        if method == "PATCH":
            fields = self._orchestrator_settings(request.json(), row)
            return Response(200, main.describe(await main.change(row, fields)))
        if method == "DELETE":
            return Response(200, await self._delete_orchestrator(row))
        raise HttpError(405, "method not allowed")

    def _orchestrator(self, ref: str) -> OrchestratorRow:
        session = self.store.resolve_session(ref)
        row = self.store.orchestrator(session.id) if session is not None else None
        if row is None:
            raise HttpError(404, f"no orchestrator matches '{ref}'")
        return row

    def _orchestrator_settings(
        self, body: Any, row: OrchestratorRow | None = None
    ) -> dict[str, Any]:
        try:
            return check_settings(self.store, body, self._check_model, row=row)
        except SettingsError as exc:
            raise HttpError(exc.status, str(exc)) from exc

    async def _delete_orchestrator(self, row: OrchestratorRow) -> dict[str, Any]:
        """The orchestrator and its sessions, for good. Files and branches they made stay."""
        await self.main.archive(row.id)  # nothing starts there from now on
        members = self.main.crew.ids_of(row.id)
        gone = 0
        for session_id in [*members, row.id]:
            session = self.store.get_session(session_id)
            if session is None:
                continue
            await self._delete_session(session)
            gone += session_id != row.id
        return {"deleted": True, "sessions": gone}

    def _resolve(self, session: Session, request: Request) -> Response:
        self._shown_orchestrators()
        if request.headers.get("x-gary-agent"):
            raise HttpError(403, "Gary can't change orchestrators this way")
        if not self.main.crew.made(session.id):
            raise HttpError(409, t("orchestration.not_there"))
        body = request.json()
        resolved = body.get("resolved") if isinstance(body, dict) else None
        if not isinstance(resolved, bool):
            raise HttpError(400, "send {resolved} as true or false")
        problem = self.main.crew.set_resolved(session.id, "owner" if resolved else None)
        if problem:
            raise HttpError(409, problem)
        return Response(200, self.main.crew.entry(self._session(session.id)))

    def _run_state(self, session: Session) -> str | None:
        """A child marked running is only running while its turn is here, or while it waits
        for its turn in a delegate call that runs in the background (``queued``)."""
        if session.run_state == "running" and self.hub.running(session.id) is None:
            return self.hub.delegations.child_state(session.id) or "stopped"
        return session.run_state

    def _with_summaries(self, message: dict[str, Any]) -> dict[str, Any]:
        """A stored message, with the one-line summary the live stream shows on each tool call
        (``tool_started.summary``), so a client can draw old turns the way it drew them live.
        What only the model is to see in an orchestrator (``crew_note``) is left out."""
        if message.get("role") == "user":
            return {**message, "content": without_crew(message.get("content"))}
        content = message.get("content")
        if not isinstance(content, list) or not any(
            isinstance(block, dict) and block.get("type") == "tool_use" for block in content
        ):
            return message
        blocks = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                name = str(block.get("name"))
                tool = self.runtime.tools.get(name)
                if tool is None:  # the sessions tool: only the orchestrators have it
                    tool = self.runtime.orchestrator_agent.tools.get(name)
                summary = ""
                if tool is not None:
                    with contextlib.suppress(Exception):
                        summary = tool.summarize(block.get("input") or {})
                block = {**block, "summary": summary}
            blocks.append(block)
        return {**message, "content": blocks}

    async def _sessions(
        self, method: str, route: list[str], request: Request
    ) -> Response | EventStream:
        store = self.store
        if not route:
            if method == "GET":
                limit = _int(request.query.get("limit"), 20)
                if request.query.get("q"):
                    hits = store.search(request.query["q"], limit)
                    answered = store.answered(h.session.id for h in hits)
                    made = store.made_by(h.session.id for h in hits)
                    unread = store.unread(h.session.id for h in hits)
                    return Response(
                        200,
                        {
                            "sessions": [
                                session_json(
                                    h.session,
                                    **self._marks(h.session, unread),
                                    running=self.hub.running(h.session.id) is not None,
                                    **self._made(h.session, made),
                                    snippet=h.snippet,
                                    answered=h.session.id in answered,
                                    orchestrator=self.main.owns(h.session.id),
                                )
                                for h in hits
                            ]
                        },
                    )
                listed = store.list_sessions(limit)
                if request.query.get("families"):
                    listed = store.with_families(listed)
                roots, here = store.fork_roots(), {s.id for s in listed}
                answered = store.answered(s.id for s in listed)
                unread = store.unread(s.id for s in listed)
                return Response(
                    200,
                    {
                        "sessions": [
                            session_json(
                                s,
                                **self._marks(s, unread),
                                **self._made(s, {}),  # theirs are not in this list
                                running=self.hub.running(s.id) is not None,
                                answered=s.id in answered,
                                orchestrator=False,
                                fork_of=roots.get(s.id) if roots.get(s.id) in here else None,
                            )
                            for s in listed
                        ]
                    },
                )
            if method == "POST":
                body = request.json()
                config = self.runtime.config
                agent_id = body.get("agent") or DEFAULT_AGENT
                if agent_id not in config.agents:
                    raise HttpError(400, f"there is no agent '{agent_id}'")
                agent = config.agent(agent_id)
                model = body.get("model") or agent.model or config.model
                self._check_model(model)
                effort = body.get("effort") or None
                if effort is not None and effort not in EFFORTS:
                    raise HttpError(400, f"effort must be one of {', '.join(EFFORTS)}, or null")
                # Gary's sessions keep the profile they always had; other agents' carry their id
                profile = config.profile if agent_id == DEFAULT_AGENT else agent_id
                session = store.create_session(
                    model=model, cwd=str(body.get("cwd") or ""), profile=profile
                )
                if effort is not None:
                    store.set_effort(session.id, effort)
                    session = self._session(session.id)
                return Response(201, self._describe(session))
            raise HttpError(405, "method not allowed")

        session = self._session(route[0])
        action = route[1:] or [""]
        if method == "GET" and action == [""]:
            last = whole(request, "last") if "last" in request.query else None
            brief = request.query.get("brief") == "1"
            wanted = "messages" in request.query
            return Response(200, self._describe(session, messages=wanted, last=last, brief=brief))
        if method == "GET" and action == ["messages"]:
            page = self._some_messages(
                session,
                self._children(session),
                whole(request, "last", 60),
                whole(request, "before", least=0),
                request.query.get("brief") == "1",
            )
            return Response(200, page)
        if method == "DELETE" and action == [""]:
            if self.main.owns(session.id):  # its sessions go too: only where that is said
                raise HttpError(409, t("orchestration.delete_there"))
            return Response(200, await self._delete_session(session))
        if method == "POST" and action == ["seen"]:
            store.mark_seen(session.id)
            if self.main.owns(session.id):
                store.orchestrator_used(session.id)
            self.hub.panel_changed(session.id)
            return Response(200, {"unread": False})
        if method == "POST" and action == ["resolve"]:
            return self._resolve(session, request)
        if method == "POST" and action == ["pin"]:
            pinned = request.json().get("pinned")
            if not isinstance(pinned, bool):
                raise HttpError(400, "send {pinned} as true or false")
            store.set_pinned(session.id, pinned)
            return Response(200, self._describe(self._session(session.id)))
        if method == "POST" and action == ["title"]:
            title = request.json().get("title")
            row = store.orchestrator(session.id)
            if row is not None:  # its title is its name
                await self.main.change(row, self._orchestrator_settings({"name": title}, row))
                return Response(200, self._describe(self._session(session.id)))
            if not isinstance(title, str) or not " ".join(title.split()):
                raise HttpError(400, "send {title} as text")
            title = " ".join(title.split())
            if len(title) > 200:
                raise HttpError(400, "the title is longer than 200 characters")
            store.set_title(session.id, title)
            self.hub.panel_changed(session.id)
            return Response(200, self._describe(self._session(session.id)))
        if method == "POST" and action == ["fork"]:
            from gary import forks

            body = request.json() if request.body else {}
            if not isinstance(body, dict):
                raise HttpError(400, "send {message} or nothing")
            try:
                forked = forks.fork(
                    store,
                    self.runtime.agent.uploads,
                    session,
                    body.get("message"),
                    running=self.hub.running(session.id) is not None,
                )
            except forks.ForkError as exc:
                raise HttpError(exc.status, str(exc)) from exc
            return Response(201, self._describe(forked))
        if method == "POST" and action == ["model"]:
            model = str(request.json().get("model") or "")
            self._check_model(model)
            store.set_model(session.id, model)
            return Response(200, self._describe(self._session(session.id)))
        if method == "POST" and action == ["effort"]:
            effort = request.json().get("effort") or None
            if effort is not None and effort not in EFFORTS:
                raise HttpError(400, f"effort must be one of {', '.join(EFFORTS)}, or null")
            store.set_effort(session.id, effort)
            return Response(200, self._describe(self._session(session.id)))
        if method == "POST" and action == ["turns"]:
            body = request.json()
            text = str(body.get("text") or "")
            ids = body.get("attachments") or []
            if not isinstance(ids, list):
                raise HttpError(400, "attachments must be a list of upload ids")
            if not text.strip() and not ids:
                raise HttpError(400, "text must not be empty")
            preface = body.get("preface") or []
            if (
                not isinstance(preface, list)
                or len(preface) > MAX_PREFACE
                or not all(isinstance(p, str) and len(p) <= MAX_PREFACE_CHARS for p in preface)
            ):
                raise HttpError(
                    400, f"preface must be a list of at most {MAX_PREFACE} texts (skills to load)"
                )
            label, text = _step(body, text)
            voice = body.get("voice", False)
            if not isinstance(voice, bool):
                raise HttpError(400, "voice must be true or false")
            # the language a spoken message was heard in (transcribe's `language`)
            heard = body.get("language") or ""
            if not isinstance(heard, str) or (heard and not voice_service.short_language(heard)):
                raise HttpError(400, "language is a short code such as en or no")
            node = body.get("node")
            if node is not None and not isinstance(node, str):
                raise HttpError(400, "node is the id of the PC this is written from")
            if self.hub.running(session.id):
                raise HttpError(409, "a turn is already running in this session")
            blocks = self._attach(session, ids)
            self.runtime.nodes.written_from(session.id, node)
            cwd = Path(body["cwd"]) if body.get("cwd") else None
            store.mark_seen(session.id)  # he writes in it: he has read it
            return EventStream(
                self.hub.start(
                    session.id,
                    text,
                    cwd,
                    blocks,
                    speaker="owner",
                    preface=preface,
                    label=label,
                    voice=voice,
                    language=voice_service.short_language(heard) if voice else "",
                ).stream()
            )
        if method == "GET" and len(action) == 2 and action[0] == "attachments":
            found = self.runtime.agent.uploads.get(session.id, action[1])
            if found is None:
                raise HttpError(404, "no such file in this session")
            meta, path = found
            return file_response(
                path,
                meta.media_type,
                meta.name,
                request.headers.get("range", ""),
                download=request.query.get("download") == "1",
            )
        if method == "GET" and action == ["events"]:
            turn = self.hub.turns.get(session.id)
            if turn is None:
                raise HttpError(404, "no turn to attach to in this session")
            return EventStream(turn.stream(_int(request.query.get("after"), 0)))
        if method == "POST" and action == ["interrupt"]:
            return Response(200, await self.hub.stop(session.id))
        if method == "POST" and len(action) == 2 and action[0] == "approvals":
            turn = self.hub.running(session.id)
            approval = turn.approvals.get(action[1]) if turn else None
            if approval is None:  # a background subagent's, whatever turn runs now
                approval = self.hub.delegations.approval(session.id, action[1])
            if approval is None or not approval.pending:
                raise HttpError(404, "no such approval is waiting")
            approval.resolve(bool(request.json().get("approved")))
            self.hub.panel_changed(session.id)
            return Response(200, {"ok": True})
        if method == "POST" and len(action) == 2 and action[0] == "questions":
            turn = self.hub.running(session.id)
            question = turn.questions.get(action[1]) if turn else None
            if question is None or not question.pending:
                raise HttpError(404, "that question is no longer waiting")
            answer = request.json().get("answer")
            if answer is not None and not isinstance(answer, str):
                raise HttpError(400, "answer must be a string, or null to leave it to Gary")
            question.resolve(answer)
            self.hub.panel_changed(session.id)
            return Response(200, {"ok": True})
        if method == "POST" and len(action) == 2 and action[0] == "secret":
            # a value for the server only: it is used once and never stored or sent back
            turn = self.hub.running(session.id)
            secret = turn.secrets.get(action[1]) if turn else None
            if secret is None or not secret.pending:
                raise HttpError(404, "nothing is waiting for that value")
            body = request.json()
            if body.get("cancel"):
                secret.resolve(None)
            else:
                value = body.get("value")
                if not isinstance(value, str) or not value or len(value) > 4096:
                    raise HttpError(400, "send {value} as a string, or {cancel: true}")
                secret.resolve(value)
            self.hub.panel_changed(session.id)
            return Response(200, {"ok": True})
        if method == "GET" and action == ["watch"]:
            return EventStream(self._watch(session.id))
        if action[:1] == ["processes"]:
            return await self._processes(method, session.id, action[1:], request)
        if method == "GET" and action == ["memory"]:
            return Response(200, await self._memory_state(session.id))
        if method == "POST" and action == ["discard"]:
            # Only a session nobody wrote in, and not while a turn runs in it.
            if self.hub.running(session.id):
                return Response(200, {"discarded": False})
            return Response(200, {"discarded": store.discard_if_empty(session.id)})
        if method == "POST" and action == ["compact"]:
            if self.hub.running(session.id):
                raise HttpError(409, "a turn is running in this session")
            # the session's own agent, as a compaction inside one of its turns
            agent = self.runtime.agent_of(session)
            result = await agent.compact(session.id)
            return Response(200, {"result": asdict(result) if result else None})
        raise HttpError(404, "not found")

    async def _delete_session(self, session: Session) -> dict[str, Any]:
        """Delete a session with its subagents and files. Refused while a turn runs in any of
        them: the turn would write into a session that is gone."""
        family = self.store.family(session.id)
        if any(self.hub.running(sid) for sid in family) or self.hub.delegations.of_session(
            session.id
        ):
            raise HttpError(409, "a turn is running in this session; stop it first")
        for sid in family:
            await self.runtime.processes.kill_session(sid)
        deleted = self.store.delete_session(session.id)
        uploads = self.runtime.agent.uploads
        for sid in deleted:
            uploads.remove_session(sid)
            self.hub.turns.pop(sid, None)
            self.hub.panel_changed(sid)
            self.main.crew.forget(sid)
        self.store.forget_orchestrator()
        self.main.rehome()  # a job's result that waited there
        self.wipe_soon()
        return {"deleted": deleted}

    def wipe_soon(self) -> None:
        """Take what deleted chats said out of the database's file, beside everything else (at
        start too: a restart may have come between)."""
        if self._wiping is None or self._wiping.done():
            self._wiping = asyncio.get_running_loop().create_task(self._wipe())

    async def _wipe(self) -> None:
        try:
            for _ in self.store.wipe():
                await asyncio.sleep(WIPE_REST)
        except sqlite3.Error:  # the mark stays: the next deletion or start goes on
            log.warning("the text of deleted chats is not wiped yet", exc_info=True)

    async def _watch(self, session_id: str):
        """A session's own events, for as long as the client listens: what runs in it now, then
        every turn that starts or ends (whoever started it) and every change to its processes."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.hub.watchers.setdefault(session_id, set()).add(queue)
        try:
            turn = self.hub.running(session_id)
            hello = {
                "type": "hello",
                "running": turn is not None,
                "source": turn.source if turn else None,
                "compacting": self.runtime.compactions.active(session_id),
                "processes": [p.info() for p in self.runtime.processes.of_session(session_id)],
            }
            if self.main.owns(session_id):
                hello["sessions"] = self.main.crew.panel(session_id)  # the right panel, at once
            index = 1
            yield index, "hello", hello
            while True:
                event = await queue.get()
                index += 1
                yield index, str(event["type"]), event
        finally:
            watchers = self.hub.watchers.get(session_id)
            if watchers is not None:
                watchers.discard(queue)
                if not watchers:
                    del self.hub.watchers[session_id]

    async def _processes(
        self, method: str, session_id: str, route: list[str], request: Request
    ) -> Response:
        registry = self.runtime.processes
        if not route and method == "GET":
            return Response(200, {"processes": [p.info() for p in registry.of_session(session_id)]})
        process = registry.get(route[0], session_id) if route else None
        if process is None:
            raise HttpError(404, "no such process in this session (they end when Gary stops)")
        if method == "GET" and len(route) == 1:
            tail = min(max(_int(request.query.get("tail"), 4096), 0), PROCESS_TAIL_MAX)
            return Response(200, process.info(tail=tail))
        if method == "POST" and route[1:] == ["kill"]:
            await registry.kill(process)
            return Response(200, process.info(tail=4096))
        raise HttpError(404, "not found")

    # settings --------------------------------------------------------------------------------

    async def _config(self, method: str, route: list[str], request: Request) -> Response:
        if not route:
            if method == "GET":
                return Response(200, self._config_json())
            if method == "PATCH":
                if request.headers.get("x-gary-agent"):
                    # Gary's own tools (web_fetch) send this header: the agent may never change
                    # its own settings (docs/design/security.md, self-protection)
                    raise HttpError(403, "Gary can't change its own settings")
                try:
                    config, restart = self.editor.change(request.json())
                except ChangeError as exc:
                    raise HttpError(400, str(exc)) from exc
                self.runtime.reconfigure(config)
                self.main.recover()  # hidden now: what waited for it goes to the Inbox
                self.scheduler.default_model = config.model
                self.jobs.default_zone = config.timezone
                await self.channels.apply(config)
                if not config.voice.keep_clips:
                    # kept recordings go as soon as the switch is off
                    self.clips.clear()
                return Response(200, self._config_json())
            raise HttpError(405, "method not allowed")
        if len(route) == 2 and route[0] == "secrets" and method in ("PUT", "DELETE"):
            value = None
            if method == "PUT":
                value = request.json().get("value")
                if not isinstance(value, str):
                    raise HttpError(400, "send {value} as a string")
            try:
                self.editor.set_secret(route[1], value)
            except ChangeError as exc:
                raise HttpError(400, str(exc)) from exc
            await self.channels.apply(self.runtime.config)  # a bot token works at once
            return Response(200, self._config_json())
        raise HttpError(404, "not found")

    async def _grok(self, method: str, route: list[str], request: Request) -> Response:
        """Signing in to the Grok subscription from an app: a link and a code to confirm at
        x.ai. The sign-in itself never leaves this machine."""
        if method == "GET" and not route:
            return Response(200, self.grok_login.state(self.runtime.config))
        if request.headers.get("x-gary-agent"):
            raise HttpError(403, "Gary can't change its own settings")
        if route == ["login"] and method == "POST":
            self.grok_login.start(self.runtime.config, self._use_grok)
        elif route == ["login"] and method == "DELETE":
            self.grok_login.cancel()
        elif route == ["logout"] and method == "POST":
            # the CLI first: one that runs could write the sign-in back
            self.grok_login.cancel()
            await self.runtime.providers.retire("grok")
            await self.grok_login.sign_out()
        else:
            raise HttpError(404, "not found")
        return Response(200, self.grok_login.state(self.runtime.config))

    def _use_grok(self) -> None:
        """Signed in: its models can be picked at once."""
        from gary import grok_plan

        grok_plan.reset()
        config, _ = self.editor.change({"grok_subscription": True})
        self.runtime.reconfigure(config)

    async def _channels(self, method: str, route: list[str]) -> Response:
        config = self.runtime.config
        if method == "GET" and not route:
            return Response(200, {"channels": self.channels.status(config)})
        if method == "POST" and len(route) == 2 and route[1] == "test":
            if route[0] not in config.channels:
                raise HttpError(404, f"no channel named '{route[0]}'")
            try:
                sent_to = await self.channels.test(config, route[0])
            except Exception as exc:  # the platform's answer, for the person to read
                raise HttpError(400, f"The test message did not go: {exc}") from exc
            return Response(200, {"sent_to": sent_to})
        raise HttpError(404, "not found")

    def _secrets_seen(self) -> dict[str, str]:
        """A fingerprint of each secret in the environment (never the value itself)."""
        import hashlib

        from gary.configedit import SECRET_NAMES

        return {
            name: hashlib.sha256(os.environ[name].encode()).hexdigest()
            for name in SECRET_NAMES
            if os.environ.get(name)
        }

    def _restart_needed(self) -> list[str]:
        """Settings that differ from what this process started with and that it only reads at
        start: memory, MCP servers, the web UI and provider keys. Changed and changed back is no
        change."""
        boot, now = self.boot_config, self.runtime.config
        out = []
        memory = (now.memory.enabled, now.memory.auto_retain, now.memory.bank)
        if memory != (boot.memory.enabled, boot.memory.auto_retain, boot.memory.bank):
            out.append("memory")
        enabled = {name: server.enabled for name, server in now.mcp_servers.items()}
        if enabled != {name: server.enabled for name, server in boot.mcp_servers.items()}:
            out.append("mcp_servers")
        if now.serve_web != boot.serve_web:
            out.append("serve")
        providers = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY")
        seen = self._secrets_seen()
        if any(seen.get(name) != self.boot_secrets.get(name) for name in providers):
            out.append("secrets")
        return out

    def _providers_json(self) -> dict[str, Any]:
        """The providers that can run a model now and how each is paid for, and whether this
        machine has a Claude Code login the subscription could use."""
        from gary import subscription
        from gary.providers.catalog import MISSING, access

        config = self.runtime.config
        listed = []
        for name, provider in sorted(config.providers.items()):
            how = access(config, name)
            if how != MISSING:
                listed.append({"name": name, "type": provider.type, "access": how})
        return {
            "list": listed,
            # the provider that runs on the Claude subscription, if one does
            "subscription": next(
                (
                    p["name"]
                    for p in listed
                    if p["access"] == "subscription" and p["type"] == "anthropic"
                ),
                None,
            ),
            "claude_code_login": subscription.read_credentials() is not None,
        }

    def _config_json(self) -> dict[str, Any]:
        config = self.runtime.config
        mcp = self.runtime.mcp
        servers = []
        for name, server in config.mcp_servers.items():
            if not server.enabled:
                state = "off"
            elif mcp is not None and name in mcp.tools:
                state = "up"
            else:
                state = "down"
            servers.append(
                {
                    "name": name,
                    "enabled": server.enabled,
                    "transport": "http" if server.url else "stdio",
                    "state": state,
                    "tools": len(mcp.tools.get(name, [])) if mcp is not None else 0,
                    "error": (mcp.errors.get(name) if mcp is not None else None),
                }
            )
        memory = config.memory
        return {
            "model": config.model,
            "effort": config.effort,
            "timezone": config.timezone,
            "fallback": list(config.fallback),
            "efforts": list(EFFORTS),
            "approval": {"mode": config.approval_mode},
            "memory": {
                "enabled": memory.enabled,
                "auto_retain": memory.auto_retain,
                "bank": memory.bank,
                "running": self.runtime.memory is not None,
                "gate": self._gate_config(),
            },
            "mcp_servers": servers,
            "learning": {
                "live": config.learning.live,
                "dream": config.learning.dream,
                "dream_at": config.learning.dream_at,
                "dream_model": config.learning.dream_model,
            },
            "agents": [
                {
                    "id": agent_id,
                    "name": agent.name,
                    "colour": agent.colour,
                    "model": agent.model,
                    "effort": agent.effort,
                    "bank": agent.bank,
                    "prompt_text": self.editor.prompt_text(agent.prompt),
                    **_agent_tools(agent),
                }
                for agent_id, agent in config.agents.items()
            ],
            "channels": self.channels.status(config),
            # the web UI: on in the config, and whether this process serves it now
            "serve": {"web": config.serve_web, "web_running": self.site is not None},
            # the terminal's own look: Quiff over the status line (read when a terminal starts)
            "ui": {"mascot": config.ui.mascot},
            "trust": self._trust_state(),
            "security": self._security_state(),
            "computer": {
                "enabled": config.computer.enabled,
                "idle_minutes": config.computer.idle_minutes,
                "width": config.computer.width,
                "height": config.computer.height,
                "docker": self._docker_ok(),
            },
            "artifacts": {"enabled": config.artifacts.enabled},
            "review": {
                "enabled": config.review.enabled,
                "max_rounds": config.review.max_rounds,
                "model": config.review.model,
            },
            "titles": {"model": config.titles.model},
            "suggestions": {"enabled": config.suggestions.enabled},
            "orchestrator": asdict(config.orchestrator),
            "compression": {
                "enabled": config.compression.enabled,
                "threshold": config.compression.threshold,
                "min": THRESHOLD_MIN,
                "max": THRESHOLD_MAX,
            },
            "appearance": {"theme": config.appearance.theme},
            "themes": {"market": config.themes.market},
            "voice": self._voice_json(),
            "secrets": self.editor.secrets(),
            "providers": self._providers_json(),
            "restart": self._restart_needed(),
            "path": str(self.editor.path),
        }

    def _docker_ok(self) -> bool:
        from gary.computer import docker_available

        cached = getattr(self, "_docker_seen", None)
        if cached is None or time.time() - cached[1] > 60:
            cached = (docker_available(), time.time())
            self._docker_seen = cached
        return cached[0]

    def _security_state(self) -> dict[str, Any]:
        from gary import sandbox

        config = self.runtime.config
        return {
            "sandbox": config.security.sandbox,
            "sandbox_available": sandbox.available(),
            "sandbox_active": config.security.sandbox and sandbox.available(),
            "protect": list(config.security.protect),
            "vault": config.security.vault,
        }

    # attachments -----------------------------------------------------------------------------

    def _upload(self, request: Request) -> Response:
        from gary.attachments import AttachmentError

        name = unquote(request.headers.get("x-gary-filename", "")) or "file"
        try:
            attachment = self.runtime.agent.uploads.save(
                name, request.body, request.headers.get("content-type")
            )
        except AttachmentError as exc:
            raise HttpError(400, str(exc)) from exc
        return Response(201, attachment.block() | {"created_at": attachment.created_at})

    def _attach(self, session: Session, ids: list[Any]) -> list[dict[str, Any]]:
        """Claim the uploads for a turn, and refuse images the session's model cannot read
        before the turn starts."""
        from gary.attachments import AttachmentError

        if not ids:
            return []
        try:
            images, _ = self.runtime.providers.media_support(session.model)
        except ConfigError as exc:
            raise HttpError(400, str(exc)) from exc
        try:
            claimed = self.runtime.agent.uploads.claim(session.id, [str(i) for i in ids])
        except AttachmentError as exc:
            raise HttpError(400, str(exc)) from exc
        if not images and any(a.kind == "image" for a in claimed):
            from gary.strings import t

            raise HttpError(400, t("error.no_images", model=session.model))
        return [a.block() for a in claimed]

    # memory ----------------------------------------------------------------------------------

    @property
    def browser(self) -> Any:
        if self._browser is None:
            from gary.memory.browse import MemoryBrowser

            memory = self.runtime.memory
            self._browser = MemoryBrowser(
                self.runtime.config, client=memory.client if memory is not None else None
            )
        return self._browser

    def _banks(self) -> list[dict[str, Any]]:
        """Every memory bank in this Gary and the agents that use it, Gary's bank first."""
        config = self.runtime.config
        banks: dict[str, list[str]] = {config.memory.bank: []}
        ids = [DEFAULT_AGENT, *(a for a in config.agents if a != DEFAULT_AGENT)]
        for agent_id in ids:
            agent = config.agent(agent_id)
            banks.setdefault(str(agent.bank or config.memory.bank), []).append(agent_id)
        return [
            {"bank": bank, "agents": agents, "default": bank == config.memory.bank}
            for bank, agents in banks.items()
        ]

    def _browser_for(self, bank: str | None) -> Any:
        """The browser for one bank: Gary's own by default, or the bank of one of the agents.
        A bank no agent uses is refused, so a typo never makes a new, empty bank."""
        config = self.runtime.config
        if not bank or bank == config.memory.bank or self.runtime.memory is None:
            return self.browser
        if bank not in {b["bank"] for b in self._banks()}:
            raise HttpError(404, f"no agent uses the memory bank '{bank}'")
        if bank not in self._bank_browsers:
            from gary.memory.browse import MemoryBrowser

            settings = replace(config.memory, bank=bank)
            self._bank_browsers[bank] = MemoryBrowser(
                replace(config, memory=settings), client=self.runtime._bank(bank).client
            )
        return self._bank_browsers[bank]

    async def _memory_state(self, session_id: str) -> dict[str, Any]:
        session = self.store.get_session(session_id)
        agent = self.runtime.agent_for(session.profile if session else None)
        if agent.memory is None:
            return {"enabled": False}
        from gary.memory.browse import session_state

        browser = self.browser
        if agent.memory is not self.runtime.memory:
            bank = self.runtime.config.agent(session.profile if session else None).bank
            browser = self._browser_for(str(bank))
        return await session_state(agent.memory, browser, session_id)

    def _agents(self) -> list[dict[str, Any]]:
        """Every agent with its settings and state: working while a turn of one of its
        sessions runs, offline when its model's provider is not configured."""
        config = self.runtime.config
        running: dict[str, int] = {}
        for session_id in self.hub.turns:
            if self.hub.running(session_id):
                session = self.store.get_session(session_id)
                agent_id = config.agent(session.profile if session else None).id
                running[agent_id] = running.get(agent_id, 0) + 1
        out = []
        for agent_id in config.agents:
            agent = config.agent(agent_id)
            try:
                self.runtime.providers.media_support(str(agent.model))
                state = "working" if running.get(agent_id) else "idle"
            except ConfigError:
                state = "offline"
            out.append(
                {
                    "id": agent.id,
                    "name": agent.name,
                    "colour": agent.colour,
                    "model": agent.model,
                    "effort": agent.effort,
                    "bank": agent.bank,
                    "prompt": agent.prompt,
                    "state": state,
                    "running": running.get(agent_id, 0),
                    **_agent_tools(agent),
                }
            )
        return out

    async def _graph(self, browser: Any, request: Request) -> Response:
        """``GET /v1/memory/graph``: kept per bank and filter (gary/memory/graphcache.py),
        with an ETag, ``limit=all`` for the whole bank and ``shape=compact`` for the apps."""
        from gary.memory.graphcache import compact

        query = request.query
        raw_limit = query.get("limit")
        limit = (
            GRAPH_LIMIT if raw_limit == "all" else min(max(_int(raw_limit, 200), 1), GRAPH_LIMIT)
        )
        session = query.get("session") or None
        kind = query.get("type") or None
        text = query.get("q") or None
        links = query.get("links") != "0"
        shape = "compact" if query.get("shape") == "compact" else "full"
        if text or not links:
            # a search: a new question each time, small, and never worth keeping (it would push
            # the whole bank's answer out of the cache)
            graph = await browser.graph(
                session_id=session, kind=kind, query=text, limit=limit, links=links
            )
            return Response(200, compact(graph) if shape == "compact" else graph)
        key = (browser.bank, session, kind, text, limit, links)

        async def fingerprint() -> Any:
            newest = await browser.memories(
                session_id=session, kind=kind, query=text, limit=1, offset=0
            )
            items = newest.get("items") or []
            first = items[0] if items else {}
            return (newest.get("total"), first.get("id"), first.get("text"))

        async def load() -> dict[str, Any]:
            return await browser.graph(
                session_id=session, kind=kind, query=text, limit=limit, links=links
            )

        entry = await self.graph_cache.get(key, fingerprint, load)
        etag = entry.etag(shape)
        headers = {"etag": etag, "cache-control": "no-cache"}
        if etag in {tag.strip() for tag in request.headers.get("if-none-match", "").split(",")}:
            return Response(304, headers=headers)
        headers["content-type"] = "application/json"
        if "gzip" in request.headers.get("accept-encoding", ""):
            headers["content-encoding"] = "gzip"
            headers["vary"] = "Accept-Encoding"
            return Response(200, body=entry.gzipped(shape), headers=headers)
        return Response(200, body=entry.body(shape), headers=headers)

    async def _memory(self, method: str, route: list[str], request: Request) -> Response:
        from gary.memory.browse import (
            MemoryNotFound,
            MemoryRefused,
            MemoryUnavailable,
            check_changes,
        )

        browser = self._browser_for(request.query.get("bank") or None)
        if len(route) == 2 and route[0] == "memories":
            memory_id = route[1]
            try:
                if method == "GET":
                    try:
                        return Response(200, await browser.memory(memory_id))
                    except MemoryNotFound:
                        # an observation: the engine's one-memory route does not know them, a
                        # kept graph answer does (with its full text)
                        found = self.graph_cache.find(browser.bank, memory_id)
                        if found is None:
                            raise
                        return Response(200, found)
                if method == "PATCH":
                    try:
                        changes = check_changes(request.json())
                    except ValueError as exc:
                        raise HttpError(400, str(exc)) from exc
                    edited = await browser.edit(memory_id, changes)
                    self.graph_cache.invalidate(browser.bank)
                    return Response(200, edited)
                if method == "DELETE":
                    forgotten = await browser.forget(memory_id)
                    self.graph_cache.invalidate(browser.bank)
                    return Response(200, {"deleted": memory_id, "memory": forgotten})
            except MemoryNotFound as exc:
                raise HttpError(404, str(exc)) from exc
            except MemoryRefused as exc:
                raise HttpError(400, str(exc)) from exc
            except MemoryUnavailable as exc:
                return Response(503, {"error": exc.message, "reason": exc.reason})
            raise HttpError(405, "method not allowed")
        if method != "GET":
            raise HttpError(405, "method not allowed")

        query = request.query
        if route == ["graph"]:
            try:
                return await self._graph(browser, request)
            except MemoryUnavailable as exc:
                return Response(503, {"error": exc.message, "reason": exc.reason})
        limit = min(max(_int(query.get("limit"), 50), 1), 200)
        offset = max(_int(query.get("offset"), 0), 0)
        try:
            if route == ["banks"]:
                return Response(200, {"banks": self._banks()})
            if route == ["stats"]:
                return Response(200, await browser.stats())
            if route == ["timeseries"]:
                try:
                    series = await browser.timeseries(
                        period=query.get("period") or "7d",
                        time_field=query.get("time_field") or "created_at",
                    )
                except ValueError as exc:
                    raise HttpError(400, str(exc)) from exc
                return Response(200, series)
            if route == ["documents"]:
                page = await browser.documents(limit=min(limit, 50))
                for item in page["items"]:
                    # Gary keeps a session's turns in one document named after the session
                    session = self.store.get_session(item["session"] or item["id"])
                    if session is not None:
                        item.update(session=session.id, title=session.title, gary_session=True)
                return Response(200, page)
            if route == ["memories"]:
                page = await browser.memories(
                    session_id=query.get("session") or None,
                    kind=query.get("type") or None,
                    query=query.get("q") or None,
                    limit=limit,
                    offset=offset,
                )
                return Response(200, page)
            if route == ["entities"]:
                return Response(200, await browser.entities(limit=limit, offset=offset))
        except MemoryUnavailable as exc:
            return Response(503, {"error": exc.message, "reason": exc.reason})
        raise HttpError(404, "not found")

    # learning --------------------------------------------------------------------------------

    def _learning_agent(self, ref: str | None) -> str:
        config = self.runtime.config
        agent = ref or DEFAULT_AGENT
        if agent not in agent_ids(config):
            raise HttpError(404, f"there is no agent '{agent}'")
        return config.agent(agent).id

    def _entry_json(self, entry: Any) -> dict[str, Any]:
        data = entry.json()
        session = self.store.get_session(entry.session_id) if entry.session_id else None
        data["session_title"] = session.title if session else None
        data["session_kind"] = session.kind if session else None
        return data

    def _learning_json(self, agent: str) -> dict[str, Any]:
        config = self.runtime.config
        settings = config.learning
        lessons = self.learning.lessons(agent)
        chosen = {
            lesson.id
            for lesson in self.learning.for_prompt(
                agent, max_rules=settings.max_rules, max_chars=settings.max_chars
            )
        }
        sessions = {}
        for lesson in lessons:
            if lesson.session_id and lesson.session_id not in sessions:
                found = self.store.get_session(lesson.session_id)
                sessions[lesson.session_id] = found.title if found else None
        next_at = self.dreams.plan()
        return {
            "agent": agent,
            "agents": [
                {"id": a, "name": config.agent(a).name, "colour": config.agent(a).colour}
                for a in agent_ids(config)
            ],
            "lessons": [
                {
                    **lesson.json(),
                    "in_prompt": lesson.id in chosen,
                    "session_title": sessions.get(lesson.session_id or ""),
                }
                for lesson in lessons
            ],
            "cap": {"rules": settings.max_rules, "chars": settings.max_chars},
            "log": [self._entry_json(e) for e in self.learning.entries(agent, limit=50)],
            "dreams": [d.json() for d in self.learning.dreams(agent, 5)],
            "dreaming": self.dreams.running(agent),
            "next_dream": next_at.timestamp() if next_at else None,
            "memory": self.runtime.agent_for(agent).memory is not None,
            "settings": {
                "live": settings.live,
                "dream": settings.dream,
                "dream_at": settings.dream_at,
                "dream_model": settings.dream_model,
            },
        }

    def _memory_client(self, bank: str) -> Any:
        if self.runtime.memory is None:
            return None
        if bank == self.runtime.config.memory.bank:
            return self.runtime.memory.client
        return self.runtime._bank(bank).client

    async def _learning(self, method: str, route: list[str], request: Request) -> Response:
        query = request.query
        if method == "GET" and not route:
            return Response(200, self._learning_json(self._learning_agent(query.get("agent"))))
        if method == "GET" and route == ["log"]:
            agent = self._learning_agent(query.get("agent"))
            before = _int(query.get("before"), 0) or None
            limit = min(max(_int(query.get("limit"), 50), 1), 200)
            entries = self.learning.entries(agent, limit=limit, before=before)
            return Response(200, {"log": [self._entry_json(e) for e in entries]})
        try:
            if method == "PATCH" and len(route) == 2 and route[0] == "lessons":
                body = request.json()
                lesson = self.learning.get(_int(route[1], 0))
                if lesson is None:
                    raise HttpError(404, f"there is no lesson #{route[1]}")
                if set(body) - {"text", "status"} or len(body) != 1:
                    raise HttpError(400, "send {text} or {status}")
                if "text" in body:
                    changed = self.learning.change(
                        lesson.agent, lesson.id, body["text"], source=YOU
                    )
                else:
                    changed = self.learning.set_status(
                        lesson.agent, lesson.id, str(body["status"]), source=YOU
                    )
                return Response(200, self._learning_json(changed.agent))
            if method == "POST" and len(route) == 3 and route[0] == "log" and route[2] == "undo":
                entry = self.learning.entry(_int(route[1], 0))
                if entry is None:
                    raise HttpError(404, f"there is no log entry {route[1]}")
                await self.learning.undo(
                    entry.id,
                    home=self.runtime.config.home,
                    skills_root=self.runtime.skills.root,
                    memory=self._memory_client,
                )
                self.runtime.skills.reload()
                return Response(200, self._learning_json(entry.agent))
        except LearningError as exc:
            raise HttpError(409, str(exc)) from exc
        if method == "POST" and route == ["dream"]:
            agent = self._learning_agent(request.json().get("agent"))
            if self.dreams.start(agent) is None:
                raise HttpError(409, "a dream is already running for this agent")
            return Response(202, self._learning_json(agent))
        raise HttpError(404, "not found")

    def _check_model(self, model: str) -> None:
        try:
            parse_model(model)
            self.runtime.providers.resolve(model)
        except ConfigError as exc:
            raise HttpError(400, str(exc)) from exc

    # jobs ------------------------------------------------------------------------------------

    def _job_context(self) -> JobContext:
        ctx = JobContext.for_runtime(self.runtime)
        ctx.on_delivered = self._job_delivered
        ctx.to_main = self.main.take
        return ctx

    def _push_state(self) -> dict[str, Any]:
        """Whether a delivery reaches a phone, and if not, why (the Jobs page says it)."""
        devices = len(self.pusher.devices.all())
        if not self.pusher.enabled:
            reason = "not set up: no APNs key in [push]"
        elif devices == 0:
            reason = "no phone has registered yet"
        else:
            reason = ""
        return {"ready": self.pusher.enabled and devices > 0, "devices": devices, "reason": reason}

    def _job_json(self, job: Job, last: JobRun | None, chats: int | None = None) -> dict[str, Any]:
        data = asdict(job)
        data.pop("watch_output", None)
        # the orchestrator a `deliver: "main"` job delivers to
        to, name = data.pop("deliver_to"), data.pop("deliver_name")
        gone, main = data.pop("deliver_gone"), data.pop("deliver_main")
        data["deliver_to"] = {"id": to, "name": name} if to else None
        if job.deliver == SESSION:
            row = self.store.orchestrator(main) if main and self.main.awake(main) else None
            data["deliver_to"] |= {
                "gone": gone,
                "orchestrator": {"id": row.id, "name": row.name} if row else None,
            }
        data["continue"] = data.pop("continue_session")
        data["running"] = self.scheduler.running(job.id)
        data["chats"] = self.store.job_chat_counts().get(job.id, 0) if chats is None else chats
        return {**data, "last_run": asdict(last) if last else None}

    def _job_fields(self, body: dict[str, Any], *, creating: bool) -> dict[str, Any]:
        """The fields of a job body, type-checked; ``JobStore`` checks that they make a job."""
        if not isinstance(body, dict):
            raise HttpError(400, "send the job as a JSON object")
        fields: dict[str, Any] = {}
        for key in ("name", "schedule", "prompt", "kind", "script", "env_file", "timezone"):
            if key in body:
                value = body.get(key)
                if value is None:
                    value = ""
                if not isinstance(value, str):
                    raise HttpError(400, f"{key} must be a string")
                fields[key] = value if key == "prompt" else value.strip()
        if creating and not fields.get("name"):
            raise HttpError(400, "name must be a non-empty string")
        if "name" in fields and not fields["name"]:
            raise HttpError(400, "name must be a non-empty string")
        for key, column in (
            ("trusted", "trusted"),
            ("push", "push"),
            ("continue", "continue_session"),
        ):
            if key in body:
                if not isinstance(body[key], bool):
                    raise HttpError(400, f"{key} must be true or false")
                fields[column] = body[key]
        if "model" in body:
            model = body.get("model") or None
            if model is not None:
                self._check_model(str(model))
            fields["model"] = model
        if "agent" in body:
            agent = body.get("agent") or None
            if agent not in (None, DEFAULT_AGENT) and agent not in self.runtime.config.agents:
                raise HttpError(400, f"there is no agent '{agent}'")
            fields["agent"] = None if agent == DEFAULT_AGENT else agent
        if "effort" in body:
            fields["effort"] = body.get("effort") or None
        if "timeout" in body:
            timeout = body.get("timeout")
            if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, int)):
                raise HttpError(400, "timeout must be whole seconds, or null")
            fields["timeout"] = timeout
        if "once_at" in body:
            fields["once_at"] = _when(body.get("once_at"))
        if "skills" in body:
            skills = body.get("skills") or []
            if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
                raise HttpError(400, "skills must be a list of names")
            fields["skills"] = [s.strip() for s in skills if s.strip()]
        if "deliver" in body:
            fields["deliver"] = body.get("deliver") or "inbox"
        if body.get("deliver_to"):
            to = body["deliver_to"]
            to = to.get("id") if isinstance(to, dict) else to  # as it is sent back, or the id
            if not isinstance(to, str) or not to:
                raise HttpError(400, "deliver_to must be the id of an orchestrator or a session")
            fields["deliver_to"] = to
        if "only_if" in body:
            if not isinstance(body["only_if"], str | None):
                raise HttpError(400, "only_if must be text")
            fields["only_if"] = body["only_if"] or ""
        if "cwd" in body:
            fields["cwd"] = str(body.get("cwd") or "")
        return fields

    def _scripts(self) -> list[str]:
        folder = self.runtime.config.home / "scripts"
        try:
            return sorted(
                str(p.relative_to(folder))
                for p in folder.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts and not p.name.startswith(".")
            )
        except OSError:
            return []

    def _job_targets(self) -> dict[str, Any]:
        """What a job can deliver to besides the Inbox, for the apps' pickers: the orchestrators,
        and the sessions, the last active first (an orchestrator's that are not resolved)."""
        mains = self.store.orchestrators() if self.main.enabled else []
        sessions = [
            {"id": s.id, "name": s.title or "untitled", "orchestrator": None}
            for s in self.store.list_sessions(TARGET_CHATS)
            if self.store.can_take_jobs(s)
        ]
        for row in mains:
            states = self.main.crew.states(row.id)
            for sid in [i for i, state in states.items() if state != "resolved"][:TARGET_CHATS]:
                session = self.store.get_session(sid)
                if session is not None:
                    ref = {"id": row.id, "name": row.name}
                    name = session.title or "untitled"
                    sessions.append({"id": sid, "name": name, "orchestrator": ref})
        return {
            "orchestrators": [{"id": m.id, "name": m.name} for m in mains],
            "sessions": sessions,
        }

    def _left_job_chats(self, limit: int) -> Response:
        chats, total = self.store.left_job_chats(max(1, min(limit, 500)))
        unread = self.store.unread(s.id for s in chats)
        listed = [
            session_json(
                s,
                **self._marks(s, unread),
                running=self.hub.running(s.id) is not None,
                orchestrator=False,
            )
            for s in chats
        ]
        return Response(200, {"chats": listed, "total": total})

    async def _delete_job(self, job_id: str, *, chats: bool) -> Response:
        """The job, and with ``chats`` every chat its runs made and the answers kept beside them
        (jobs/output/<id>). Without it nothing of them is touched."""
        job = self.jobs.get(job_id)
        if job is None:
            raise HttpError(404, f"no job with id '{job_id}'")
        deleted: list[str] = []
        if chats:
            ids = self.store.job_chats(job.id)
            if self.scheduler.running(job.id) or any(
                self.hub.running(sid) for chat in ids for sid in self.store.family(chat)
            ):
                raise HttpError(409, "the job or one of its chats is running; stop it first")
            for chat in ids:
                session = self.store.get_session(chat)
                if session is not None:
                    await self._delete_session(session)
                    deleted.append(chat)
            await asyncio.to_thread(delete_answers, self.runtime.config.home, job.id)
        self.jobs.remove(job.id)
        return Response(200, {"removed": job.id, "chats": len(deleted)})

    def _jobs(self, method: str, route: list[str], request: Request) -> Response:
        if method == "GET" and not route:
            last, chats = self.jobs.last_runs(), self.store.job_chat_counts()
            return Response(
                200,
                {
                    "jobs": [
                        self._job_json(job, last.get(job.id), chats.get(job.id, 0))
                        for job in self.jobs.every()
                    ],
                    "push": self._push_state(),
                    "scripts": self._scripts(),
                    "sandbox": sandbox_settings(self.runtime.config)[0],
                    **({"targets": self._job_targets()} if request.query.get("targets") else {}),
                },
            )
        if method == "POST" and not route:
            body = request.json()
            fields = self._job_fields(body, creating=True)
            enabled = body.get("enabled", True)
            if not isinstance(enabled, bool):
                raise HttpError(400, "enabled must be true or false")
            try:
                job = self.jobs.add(**fields, enabled=enabled)
            except JobError as exc:
                raise HttpError(400, str(exc)) from exc
            return Response(201, self._job_json(job, None))
        if len(route) == 1:
            job = self.jobs.get(route[0])
            if job is None:
                raise HttpError(404, f"no job with id '{route[0]}'")
            if method == "GET":
                return Response(200, self._job_json(job, self.jobs.last_runs().get(job.id)))
            if method == "PATCH":
                body = request.json()
                fields = self._job_fields(body, creating=False)
                try:
                    updated = self.jobs.update(job.id, **fields) if fields else job
                    if "enabled" in body:
                        self.jobs.set_enabled(job.id, bool(body["enabled"]))
                        updated = self.jobs.get(job.id)
                except JobError as exc:
                    raise HttpError(400, str(exc)) from exc
                assert updated is not None
                return Response(200, self._job_json(updated, self.jobs.last_runs().get(job.id)))
            raise HttpError(405, "method not allowed")
        if len(route) == 2:
            job = self.jobs.get(route[0])
            if job is None:
                raise HttpError(404, f"no job with id '{route[0]}'")
            if method == "GET" and route[1] == "runs":
                limit = min(_int(request.query.get("limit"), 30), 200)
                return Response(200, {"runs": [asdict(r) for r in self.jobs.runs(job.id, limit)]})
            if method == "POST" and route[1] == "run":
                if self.scheduler.start(job) is None:
                    raise HttpError(409, "this job is running already")
                return Response(202, {"started": job.id})
        raise HttpError(404, "not found")

    # push to the phone -----------------------------------------------------------------------

    def _devices(self, method: str, route: list[str], request: Request) -> Response:
        if method == "POST" and not route:
            body = request.json()
            if not isinstance(body, dict):
                raise HttpError(400, "send {token, name?, environment?, watch?}")
            try:
                device = check_device(body)
            except DeviceError as exc:
                raise HttpError(400, str(exc)) from exc
            self.pusher.devices.save(device)
            return Response(201, {"ok": True, "push": self.pusher.enabled})
        if method == "DELETE" and len(route) == 1:
            return Response(200, {"removed": self.pusher.devices.remove(route[0])})
        raise HttpError(404, "not found")

    # the owner's PCs ---------------------------------------------------------------------------

    def _node(
        self, method: str, node_id: str, route: list[str], request: Request
    ) -> Response | EventStream | None:
        """What a PC does with its own key, which opens nothing else in Gary. None: not one of
        those requests."""
        nodes = self.runtime.nodes
        scheme, _, key = request.headers.get("authorization", "").partition(" ")
        node = nodes.signed_in(node_id, key.strip()) if scheme.lower() == "bearer" else None
        if route[:1] == ["calls"]:
            if node is None:
                raise HttpError(410, t("pc.unknown"))
            if method == "GET" and len(route) == 1:
                own = unquote(request.headers.get("x-gary-pc-name", ""))
                return EventStream(nodes.stream(node_id, own))
            if method == "POST" and len(route) == 2:
                try:
                    nodes.report(node_id, route[1], request.json())
                except NodeError as exc:
                    raise HttpError(exc.status, str(exc)) from exc
                return Response(200, {"ok": True})
            raise HttpError(405, "method not allowed")
        if node is not None and method == "DELETE" and not route:
            return Response(200, {"removed": nodes.remove(node_id)})
        return None

    def _nodes(self, method: str, route: list[str], request: Request) -> Response:
        nodes = self.runtime.nodes
        if not route and method == "GET":
            return Response(200, nodes.state())
        if request.headers.get("x-gary-agent"):
            raise HttpError(403, "Gary can't change its own settings")
        body = request.json() if method in ("POST", "PATCH") else {}
        try:
            if not route and method == "POST":
                return Response(201, nodes.begin(body))
            if len(route) == 2 and route[1] == "confirm" and method == "POST":
                nodes.confirm(route[0], str(body.get("code") or ""))
                return Response(200, nodes.state())
            if len(route) == 1 and method == "PATCH":
                if not isinstance(body.get("default"), bool):
                    raise HttpError(400, "send {default: true | false}")
                if not nodes.make_default(route[0], body["default"]):
                    raise HttpError(404, t("pc.unknown"))
                return Response(200, nodes.state())
            if len(route) == 1 and method == "DELETE":
                if not nodes.remove(route[0]):
                    raise HttpError(404, t("pc.unknown"))
                return Response(200, nodes.state())
        except NodeError as exc:
            raise HttpError(exc.status, str(exc)) from exc
        raise HttpError(404, "not found")

    def _turn_event(self, turn: ActiveTurn, event: dict[str, Any]) -> None:
        """An approval or a question goes to every phone; the end of a turn to the phones that
        watch it."""
        kind = event.get("type")
        if not self.pusher.enabled or kind not in (
            "approval_needed",
            "clarify_needed",
            "stream_end",
            "interrupted",
        ):
            return
        main = self.main.owns(turn.session_id)
        if main and not self.main.enabled:
            return  # hidden: it never reaches a phone
        session = self.store.get_session(turn.session_id)
        agent = self.runtime.config.agent(session.profile if session else None).name
        if main and session is not None:
            agent = session.title  # an orchestrator goes by its name
        if kind == "approval_needed":
            self.pusher.spawn(
                approval_message(agent, turn.session_id, event), collapse=str(event.get("id") or "")
            )
            return
        if kind == "clarify_needed":
            self.pusher.spawn(
                question_message(agent, turn.session_id, event), collapse=str(event.get("id") or "")
            )
            return
        if main and turn.source != "user":
            if turn.push:  # Gary wrote by himself: every phone, whoever watches
                answer = self.store.last_answer(turn.session_id, turn.after)
                self.pusher.spawn(orchestrator_message(agent, turn.session_id, answer))
            return
        if turn.source == JOB_SOURCE and turn.push:
            # a job's result came into this session and its agent has something to say
            answer = self.store.last_answer(turn.session_id, turn.after)
            name = (session.title if session else "") or agent
            self.pusher.spawn(orchestrator_message(name, turn.session_id, answer))
            return
        watching = {d.token for d in self.pusher.devices.all() if d.watch == turn.session_id}
        if not watching:
            return
        title = session.title if session else ""
        message = turn_message(agent, turn.session_id, title, list(turn.events))
        self.pusher.spawn(message, only=lambda device: device.token in watching)
        for token in watching:
            self.pusher.devices.unwatch(token)

    def _job_delivered(self, job: Job, run: JobRun, session_id: str) -> None:
        """A run delivered into its chat: tell the phones, unless the job says not to. One that
        was for an orchestrator, while they are hidden, waits unread in the Inbox without a push."""
        self.hub.tell(session_id, {"type": "job_delivered", "job": job.id, "run": run.id})
        if job.push and (job.deliver != MAIN or self.main.enabled):
            self.pusher.spawn(
                inbox_message(job.name, run.status, run.output, run.error, session_id)
            )

    def _to_inbox(self, job: Job, run: JobRun) -> None:
        """A run an orchestrator could not take after all: into the job's chat in the Inbox."""
        assert run.session_id is not None
        self.store.mark_delivered(run.session_id, error=run.status == JOB_FAILED)
        self._job_delivered(job, run, run.session_id)

    # skills ----------------------------------------------------------------------------------

    def _skills(self, route: list[str]) -> Response:
        from gary.skills.loader import parse_front_matter

        skills = self.runtime.skills
        # Skills can be added while the daemon runs; a list is cheap to build again.
        skills.reload()
        if not route:
            return Response(
                200,
                {
                    "root": str(skills.root),
                    "skills": [self._skill_json(skill) for skill in skills.skills.values()],
                },
            )
        if len(route) != 1:
            raise HttpError(404, "not found")
        skill = skills.skills.get(route[0])
        if skill is None:
            raise HttpError(404, f"no skill named '{route[0]}'")
        try:
            text = skill.file.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise HttpError(500, f"could not read the skill: {exc.strerror or exc}") from exc
        meta, body = parse_front_matter(text)
        return Response(
            200,
            {
                **self._skill_json(skill),
                "meta": meta,
                "body": body,
                "files": skills._files(skill),
            },
        )

    def _skill_json(self, skill: Any) -> dict[str, Any]:
        root = self.runtime.skills.root
        try:
            parts = skill.directory.relative_to(root).parts
        except ValueError:
            parts = ()
        return {
            "name": skill.name,
            "description": skill.description,
            "path": str(skill.directory),
            # the Skills page groups by category: Gary's own skills get a group of their own
            "category": "built in"
            if getattr(skill, "builtin", False)
            else (parts[0] if len(parts) > 1 else None),
            "builtin": bool(getattr(skill, "builtin", False)),
        }


def _when(value: Any) -> float | None:
    """A time from a client: epoch seconds, or an ISO 8601 date-time (without a zone it is this
    machine's local time). None clears it."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise HttpError(400, "once_at must be a time")
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).timestamp()
        except ValueError as exc:
            raise HttpError(400, f"once_at: '{value}' is not an ISO date-time") from exc
    raise HttpError(400, "once_at must be a time")


def _int(value: str | None, default: int) -> int:
    try:
        return int(value) if value is not None else default
    except ValueError as exc:
        raise HttpError(400, f"'{value}' is not a number") from exc
