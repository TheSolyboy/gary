/**
 * The browser-only demo (`vite build --mode demo`): a made-up Gary that lives in the page.
 *
 * Every request the app makes to /v1 is answered here, from demo-data.json: what the demo daemon
 * (scripts/readme_demo) answered when it was recorded, its times moved so the newest chat is from
 * a few minutes ago. A message gets one of a few scripted turns; what the visitor changes lives in
 * this tab only and is gone on reload. Nothing reaches a server, so there is nothing to break.
 */

import * as themes from "./themes";

interface Entry {
  status: number;
  type: string;
  text?: string;
  b64?: string;
}

interface DemoData {
  recorded_at: number;
  fixtures: Record<string, Entry>;
  raws: Record<string, string>;
  turns: Record<string, Event[]>;
  turn_artifacts: string[];
}

type Event = { type: string; [key: string]: unknown };
type Json = Record<string, unknown>;
type Session = Json & { id: string; messages: Json[] };

const MIN_S = 1.6e9;
const MAX_S = 2.1e9;
const ISO = /^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$/;

let data: DemoData;
let shift = 0; // seconds added to every recorded time
const parsed = new Map<string, unknown>();
const sessions = new Map<string, Session>();
let order: string[] = [];
const artifacts = new Map<string, Json>(); // made in the demo: id -> detail
const pending = new Map<string, (approved: boolean) => void>();
let seq = 0;
/** The browser's own fetch, for the demo's own files (a theme package's stylesheet and pictures). */
let realFetch: typeof fetch = (...args) => fetch(...args);

// --- times --------------------------------------------------------------------------------------

function moved(value: unknown): unknown {
  if (typeof value === "number") {
    if (value > MIN_S && value < MAX_S) return value + shift;
    if (value > MIN_S * 1000 && value < MAX_S * 1000) return value + shift * 1000;
    return value;
  }
  if (typeof value === "string") {
    if (value.length < 10 || value.length > 35 || !ISO.test(value)) return value;
    if (value.length === 10) {
      const day = new Date(`${value}T12:00:00Z`).getTime() + Math.round(shift / 86400) * 86400e3;
      return new Date(day).toISOString().slice(0, 10);
    }
    const when = Date.parse(value);
    return Number.isNaN(when) ? value : new Date(when + shift * 1000).toISOString();
  }
  if (Array.isArray(value)) return value.map(moved);
  if (value && typeof value === "object") {
    const out: Json = {};
    for (const [k, v] of Object.entries(value)) out[k] = moved(v);
    return out;
  }
  return value;
}

function fixture(key: string): unknown {
  if (parsed.has(key)) return structuredClone(parsed.get(key));
  const entry = data.fixtures[key];
  if (!entry?.text) return undefined;
  const value = moved(JSON.parse(entry.text));
  parsed.set(key, value);
  return structuredClone(value);
}

// --- answers ------------------------------------------------------------------------------------

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const missing = () => json({ error: "This part is not in the demo." }, 404);
const now = () => Date.now() / 1000;

function stream(
  signal: AbortSignal | null | undefined,
  run: (send: (e: Event) => void, wait: (ms: number) => Promise<void>) => Promise<void>,
  keepOpen = false,
): Response {
  const encoder = new TextEncoder();
  let n = 0;
  let closed = false;
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      const close = () => {
        if (closed) return;
        closed = true;
        try {
          controller.close();
        } catch {
          /* already closed */
        }
      };
      signal?.addEventListener("abort", close);
      const send = (event: Event) => {
        if (closed) return;
        n += 1;
        controller.enqueue(
          encoder.encode(`id: ${n}\nevent: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`),
        );
      };
      const wait = (ms: number) =>
        new Promise<void>((resolve) => setTimeout(resolve, closed ? 0 : ms));
      run(send, wait)
        .catch(() => {})
        .finally(() => {
          if (!keepOpen) close();
        });
    },
    cancel() {
      closed = true;
    },
  });
  return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
}

// --- sessions -----------------------------------------------------------------------------------

function loadSessions() {
  const list = (fixture("GET /v1/sessions?limit=200") as { sessions: Json[] }).sessions;
  for (const row of list) {
    const id = String(row.id);
    const detail = (fixture(`GET /v1/sessions/${encodeURIComponent(id)}?messages=1`) ?? row) as Session;
    detail.messages ??= [];
    sessions.set(id, detail);
  }
  order = list.map((row) => String(row.id));
}

function summary(s: Session): Json {
  const { messages: _messages, ...rest } = s;
  void _messages;
  return rest;
}

function listSessions(query: URLSearchParams): Json {
  const q = (query.get("q") ?? "").toLowerCase().trim();
  const limit = Number(query.get("limit") ?? 50) || 50;
  let rows = order.map((id) => sessions.get(id)!).filter(Boolean);
  if (q) {
    rows = rows.filter(
      (s) =>
        String(s.title ?? "").toLowerCase().includes(q) ||
        JSON.stringify(s.messages).toLowerCase().includes(q),
    );
  }
  rows.sort((a, b) => {
    const pin = Number(Boolean(b.pinned)) - Number(Boolean(a.pinned));
    return pin || Number(b.updated_at) - Number(a.updated_at);
  });
  return { sessions: rows.slice(0, limit).map(summary) };
}

function findSession(raw: string): Session | undefined {
  if (raw === "latest") return sessions.get(order[0]);
  return sessions.get(raw) ?? [...sessions.values()].find((s) => s.id.includes(raw));
}

function newSession(body: Json): Session {
  const base = sessions.get(order[order.length - 1]) ?? ({} as Session);
  const stamp = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  const id =
    `${stamp.getFullYear()}${pad(stamp.getMonth() + 1)}${pad(stamp.getDate())}-` +
    `${pad(stamp.getHours())}${pad(stamp.getMinutes())}${pad(stamp.getSeconds())}-` +
    Math.random().toString(16).slice(2, 6);
  const session: Session = {
    ...structuredClone(base),
    id,
    title: "",
    created_at: now(),
    updated_at: now(),
    effort: (body.effort as string) ?? null,
    model: (body.model as string) ?? base.model ?? "claude/claude-sonnet-5-5",
    agent: (body.agent as string) ?? "gary",
    pinned: false,
    pinned_at: null,
    job: null,
    job_id: null,
    kind: null,
    unread: false,
    running: false,
    message_count: 0,
    context_tokens: 0,
    memory_tokens: 0,
    usage: { input_tokens: 0, output_tokens: 0, cache_read_tokens: 0, cache_write_tokens: 0, requests: 0, total_tokens: 0 },
    children: [],
    processes: [],
    messages: [],
  };
  sessions.set(id, session);
  order.unshift(id);
  return session;
}

function title(text: string): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > 60 ? `${clean.slice(0, 60).trimEnd()}...` : clean;
}

// --- turns --------------------------------------------------------------------------------------

const TOUR = [
  { label: "What did we decide about Lisbon?", prompt: "What did we decide about the Lisbon trip?" },
  { label: "Fix the nightly backup", prompt: "The nightly backup failed again. Find out why and fix it if it's simple." },
  { label: "Make a page of my runs", prompt: "Make me a page that shows my running this month" },
  { label: "Free up disk space", prompt: "The server is almost out of disk. Clean it up." },
  { label: "Run the weekly review", prompt: "Run the weekly review." },
];

function pick(text: string): string {
  const low = text.toLowerCase();
  if (/lisbon|lisboa|trip|remember|decide/.test(low)) return "lisbon";
  if (/backup/.test(low)) return "backup";
  if (/run|page|chart|artifact|dashboard|graph/.test(low)) return "running";
  if (/disk|space|clean|docker|prune/.test(low)) return "disk";
  if (/weekly|review|week/.test(low)) return "weekly";
  return "hello";
}

function steps(except: string) {
  const names = ["lisbon", "backup", "running", "disk", "weekly"];
  return TOUR.filter((_, i) => names[i] !== except).slice(0, 3);
}

function words(text: string): Event[] {
  // the leading space goes with each word, as the model's deltas come
  return (text.match(/\s*\S+/g) ?? []).map((w) => ({ type: "text_delta", text: w }));
}

const USAGE: Event = {
  type: "step_usage",
  input_tokens: 5200,
  output_tokens: 340,
  cache_read_tokens: 4100,
  cache_write_tokens: 0,
  model: "claude-sonnet-5-5",
  first_token_ms: 600,
  total_ms: 1100,
};

const HELLO =
  "Hi! This is a demo Gary: the chats, memories, jobs and everything else here belong to " +
  "Alex, a person who doesn't exist, and nothing you do is saved or sent anywhere.\n\n" +
  "A real Gary runs on your own machine with your model, and can use a terminal, files, " +
  "the web, a browser of its own and a password vault, while it remembers what matters " +
  "across every chat.\n\nTry one of these to see how a turn looks:";

const DISK_INTRO =
  "Docker is the big one: about 41 GB of unused images, stopped containers, build cache and old volumes. Clearing it out:";

/** Every replay gets its own tool call ids, as a real turn would. */
function fresh(events: Event[], turn: number): Event[] {
  return events.map((event) =>
    typeof event.id === "string" && event.id.startsWith("call_") ? { ...event, id: `${event.id}_${turn}` } : event,
  );
}

function script(name: string, text: string): Event[] {
  return fresh(scripted(name, text), seq);
}

function scripted(name: string, text: string): Event[] {
  if (name === "hello") return [...words(HELLO), USAGE, { type: "suggestions", steps: TOUR.slice(0, 3) }];
  if (name === "disk") {
    return [
      ...words(DISK_INTRO),
      USAGE,
      { type: "tool_started", id: "call_disk", name: "terminal", summary: "docker system prune -af --volumes" },
      {
        type: "approval_needed",
        id: "call_disk",
        name: "terminal",
        summary: "docker system prune -af --volumes",
        reason: "Deletes every unused image, container, network and volume.",
      },
    ];
  }
  const recorded = data.turns[name] ?? [];
  void text;
  return [...structuredClone(recorded), { type: "suggestions", steps: steps(name) }];
}

function delay(event: Event, previous: Event | undefined): number {
  switch (event.type) {
    case "text_delta":
      return previous?.type === "text_delta" ? 28 : 450;
    case "memory_recalled":
      return 350;
    case "tool_writing":
      return 300;
    case "tool_started":
      return 250;
    case "tool_finished":
      return event.name === "memory_recall" ? 900 : 700;
    case "approval_needed":
      return 300;
    case "suggestions":
      return 250;
    default:
      return 0;
  }
}

/** The new artifact a replayed turn makes: a copy of the demo's own, in this chat. */
function copyArtifact(event: Event, session: Session) {
  const made = event.artifact as Json | undefined;
  if (!made) return;
  const source = (fixture("GET /v1/artifacts") as { artifacts: Json[] }).artifacts[0];
  if (!source) return;
  const detail = fixture(`GET /v1/artifacts/${source.id}`) as Json;
  const id = `art-demo${Math.random().toString(16).slice(2, 8)}`;
  const raw = rawUrl(String(source.id));
  const copy = { ...detail, id, raw, session_id: session.id, created_at: now(), updated_at: now(), session_title: session.title };
  artifacts.set(id, copy);
  const old = String(made.id ?? "");
  made.id = id;
  event.preview = String(event.preview ?? "").replace(old, id);
  if (typeof made.raw === "string") made.raw = raw;
}

function runTurn(session: Session, text: string, signal: AbortSignal | null | undefined): Response {
  const name = pick(text);
  const events = script(name, text);
  session.running = true;
  if (!session.title) session.title = title(text);
  session.updated_at = now();
  order = [session.id, ...order.filter((id) => id !== session.id)];
  session.messages.push({ role: "user", content: [{ type: "text", text }] });

  return stream(signal, async (send, wait) => {
    let previous: Event | undefined;
    let answer = "";
    const tools: Json[] = [];
    const flush = () => {
      const content: Json[] = [];
      if (answer) content.push({ type: "text", text: answer });
      content.push(...tools);
      if (content.length) session.messages.push({ role: "assistant", content });
      answer = "";
      tools.length = 0;
    };
    const play = async (event: Event) => {
      await wait(delay(event, previous));
      if (event.type === "text_delta") answer += String(event.text);
      if (event.type === "tool_started") {
        tools.push({ type: "tool_use", id: event.id, name: event.name, input: {}, summary: event.summary });
      }
      if (event.type === "tool_finished") {
        if (event.name === "artifact") copyArtifact(event, session);
        flush();
        session.messages.push({
          role: "user",
          content: [{ type: "tool_result", tool_use_id: event.id, content: String(event.preview ?? ""), ...(event.is_error ? { is_error: true } : {}) }],
        });
      }
      send(event);
      previous = event;
    };
    for (const event of events) await play(event);

    if (name === "disk") {
      const call = String(events.find((e) => e.type === "approval_needed")?.id);
      const approved = await new Promise<boolean>((resolve) => {
        pending.set(call, resolve);
        signal?.addEventListener("abort", () => resolve(false));
      });
      pending.delete(call);
      if (signal?.aborted) {
        send({ type: "interrupted" });
      } else if (approved) {
        await play({ type: "tool_finished", id: call, name: "terminal", is_error: false, seconds: 4.2, preview: "Total reclaimed space: 41.2GB" });
        for (const e of words("Done. 41.2 GB freed, the disk is at 58 % now.")) await play(e);
        await play(USAGE);
        await play({ type: "suggestions", steps: steps("disk") });
      } else {
        await play({ type: "tool_finished", id: call, name: "terminal", is_error: true, seconds: 0, preview: "The user denied this action." });
        for (const e of words("Fine, I left Docker alone. The disk is still at 94 %. Want me to look for big log files instead?")) await play(e);
        await play(USAGE);
        await play({ type: "suggestions", steps: steps("disk") });
      }
    }
    flush();
    send({ type: "turn_done", stop_reason: "end_turn", detail: null });
    session.running = false;
    session.updated_at = now();
    session.message_count = session.messages.length;
    send({ type: "stream_end" });
  });
}

// --- artifacts ----------------------------------------------------------------------------------

/** Where an artifact's page is: a file next to demo-data.json, as a path from the origin (the
 * app puts its server address in front). The sandboxed frame loads it by address. */
function rawUrl(id: string): string {
  const file = data.raws[id] ?? data.raws[Object.keys(data.raws)[0]];
  return `${new URL(file, document.baseURI).pathname}?demo=1`;
}

function withRaw<T>(value: T, source?: string): T {
  if (Array.isArray(value)) return value.map((v) => withRaw(v)) as T;
  if (value && typeof value === "object") {
    const v = value as Json;
    if (typeof v.raw === "string" && v.id) v.raw = rawUrl(source ?? String(v.id));
  }
  return value;
}

// --- memory -------------------------------------------------------------------------------------

function memories(query: URLSearchParams): unknown {
  const base = fixture("GET /v1/memory/memories?limit=50") as { items?: Json[]; memories?: Json[]; [k: string]: unknown };
  const q = (query.get("q") ?? "").toLowerCase().trim();
  const type = query.get("type");
  const key = base.items ? "items" : "memories";
  let rows = (base[key] as Json[] | undefined) ?? [];
  if (q) rows = rows.filter((m) => JSON.stringify(m).toLowerCase().includes(q));
  if (type) rows = rows.filter((m) => m.fact_type === type || m.type === type || m.kind === type);
  if (query.get("offset") && Number(query.get("offset")) > 0) rows = [];
  return { ...base, [key]: rows, total: rows.length };
}

// --- the router ---------------------------------------------------------------------------------

async function body(init?: RequestInit): Promise<Json> {
  if (!init?.body || typeof init.body !== "string") return {};
  try {
    return JSON.parse(init.body) as Json;
  } catch {
    return {};
  }
}

function recorded(method: string, path: string, search: string): Response | undefined {
  const exact = `${method} ${path}${search}`;
  let key: string | undefined = data.fixtures[exact] ? exact : undefined;
  if (!key) {
    // the same route with other paging or filters: the recorded one is close enough
    key = Object.keys(data.fixtures).find((k) => k.split("?")[0] === `${method} ${path}`);
  }
  if (!key) return undefined;
  const entry = data.fixtures[key];
  if (entry.b64) {
    const bytes = Uint8Array.from(atob(entry.b64), (c) => c.charCodeAt(0));
    return new Response(bytes, { status: entry.status, headers: { "Content-Type": entry.type } });
  }
  if (entry.status >= 400) return new Response(entry.text, { status: entry.status, headers: { "Content-Type": entry.type } });
  return json(withRaw(fixture(key)), entry.status);
}

const VOICE_OFF = {
  enabled: false,
  ready: false,
  provider: "elevenlabs",
  voice: "",
  tts_model: "eleven_flash_v2_5",
  stt_model: "scribe_v3",
  language: "",
  model: "",
  effort: "",
  read_only: true,
  trace: true,
  fast: { claude: "claude/claude-haiku-5-5" },
};

async function answer(method: string, url: URL, init?: RequestInit): Promise<Response> {
  const path = url.pathname;
  const query = url.searchParams;
  const parts = path.split("/").filter(Boolean).map(decodeURIComponent); // v1, ...
  const signal = init?.signal;
  seq += 1;

  if (path === "/v1/web/session") return json({ signed_in: true, csrf: "demo", expires: now() + 86400 });
  // recorded at API 23: the demo has themes too (API 24, packages 27), kept in this tab; voice
  // (25, 26, 28) is off: there is no daemon to listen or speak, so the mic button says so
  if (path === "/v1/health") return json({ ...(fixture("GET /v1/health") as Json), api: 29 });
  if (parts[1] === "voice") {
    if (parts.length === 2 && method === "GET") return json(VOICE_OFF);
    return json({ error: "Voice is off in the demo." }, 409);
  }
  if (path === "/v1/config" && method === "GET") {
    return json({ ...(withRaw(fixture("GET /v1/config")) as Json), voice: VOICE_OFF });
  }
  if (parts[1] === "themes") {
    if (parts.length === 2 && method === "GET") return json(themes.themeList());
    if (parts[2] === "market") return json(themes.market(query.get("q") ?? "", query.get("sort") ?? "new"));
    if (parts[2] === "asset" && method === "GET") {
      const file = themes.assetOf(query.get("id") ?? "", query.get("name") ?? "");
      if (!file) return json({ error: "That theme has no such file." }, 404);
      const got = await realFetch(new URL(file.path, document.baseURI));
      if (!got.ok) return json({ error: "The demo is missing that file." }, 404);
      return new Response(await got.arrayBuffer(), {
        status: 200,
        headers: { "content-type": file.type, "x-content-type-options": "nosniff" },
      });
    }
    if (parts[2] === "active" && method === "PUT") {
      const list = themes.chooseTheme(String((await body(init)).id ?? ""));
      return list ? json(list) : json({ error: "That theme is not installed." }, 404);
    }
    if (parts[2] === "install" && method === "POST") {
      const done = themes.installTheme(String((await body(init)).id ?? ""));
      return done ? json(done) : json({ error: "No such theme in the marketplace." }, 404);
    }
    if (parts.length >= 3 && method === "DELETE") {
      const gone = themes.removeTheme(parts.slice(2).join("/"));
      return gone ? json(gone) : json({ error: "Gary's own theme can't be removed." }, 409);
    }
  }
  if (path === "/v1/web/logout" || path === "/v1/web/login") return json({ csrf: "demo", expires: now() + 86400 });

  // sessions
  if (parts[1] === "sessions") {
    if (parts.length === 2) {
      if (method === "GET") return json(listSessions(query));
      if (method === "POST") return json(summary(newSession(await body(init))));
    }
    const session = parts[2] ? findSession(parts[2]) : undefined;
    if (!session) return json({ error: "no such session" }, 404);
    const action = parts[3];
    if (!action) {
      if (method === "DELETE") {
        sessions.delete(session.id);
        order = order.filter((id) => id !== session.id);
        return json({ deleted: [session.id] });
      }
      const out = query.get("messages") ? { ...session } : summary(session);
      return json({ ...out, message_count: session.messages.length });
    }
    if (action === "turns" && method === "POST") {
      const text = String((await body(init)).text ?? "");
      return runTurn(session, text, signal);
    }
    if (action === "watch") {
      return stream(signal, async (send) => {
        send({ type: "hello", running: false, source: null, processes: [] });
      }, true);
    }
    if (action === "events") return stream(signal, async () => {});
    if (action === "approvals" && parts[4]) {
      const approved = Boolean((await body(init)).approved);
      pending.get(parts[4])?.(approved);
      return json({ ok: true });
    }
    if (action === "interrupt") {
      for (const resolve of pending.values()) resolve(false);
      return json({ ok: true });
    }
    if (action === "discard") {
      if (!session.messages.length) {
        sessions.delete(session.id);
        order = order.filter((id) => id !== session.id);
      }
      return json({ deleted: [session.id] });
    }
    if (action === "seen") {
      session.unread = false;
      return json({ unread: false });
    }
    if (action === "pin") {
      const pinned = Boolean((await body(init)).pinned);
      session.pinned = pinned;
      session.pinned_at = pinned ? now() : null;
      return json(summary(session));
    }
    if (action === "title") {
      session.title = String((await body(init)).title ?? session.title);
      return json(summary(session));
    }
    if (action === "model" || action === "effort") {
      session[action] = (await body(init))[action] ?? null;
      return json(summary(session));
    }
    if (action === "processes") return json({ processes: [] });
    if (action === "memory") {
      return recorded("GET", path, "") ?? json({ memories: [], saving: false });
    }
    if (action === "compact") return json(summary(session));
  }

  // artifacts made in the demo
  if (parts[1] === "artifacts") {
    if (parts.length === 2 && method === "GET") {
      const list = fixture("GET /v1/artifacts") as { artifacts: Json[]; total?: number };
      list.artifacts = [...[...artifacts.values()].reverse(), ...withRaw(list.artifacts)];
      list.total = list.artifacts.length;
      return json(list);
    }
    const made = parts[2] ? artifacts.get(parts[2]) : undefined;
    if (made) return json(made);
    if (parts[2] && method === "GET" && !parts[3]) {
      const detail = fixture(`GET /v1/artifacts/${parts[2]}`);
      if (detail) return json(withRaw(detail));
    }
  }

  if (path === "/v1/memory/memories" && method === "GET") return json(memories(query));
  if (path === "/v1/computer/frames") return stream(signal, async () => {}, true);
  if (path === "/v1/uploads") return json({ error: "Files can't be sent in the demo." }, 403);
  if (path === "/v1/vault/items" && method === "POST") {
    return json({ error: "The demo's vault is read-only." }, 403);
  }
  if (/\/reveal$/.test(path)) return json({ error: "The demo's vault never shows a value." }, 403);

  if (method === "GET") return recorded("GET", path, url.search) ?? missing();

  // anything else that changes something: say yes, keep nothing
  const same = recorded("GET", path, "");
  if (same && same.ok) return same;
  return json({ ok: true });
}

// --- install ------------------------------------------------------------------------------------

function banner() {
  const bar = document.createElement("a");
  bar.href = "/#install";
  bar.className = "demo-banner";
  bar.textContent = "Demo with made-up data · nothing is saved · Get Gary →";
  const style = document.createElement("style");
  style.textContent = `.demo-banner{position:fixed;z-index:2147483000;left:50%;bottom:calc(10px + env(safe-area-inset-bottom));transform:translateX(-50%);padding:7px 14px;border-radius:999px;background:rgba(20,15,12,.86);border:1px solid rgba(255,179,92,.35);color:#efe9e3;font:500 12px/1.2 "Plus Jakarta Sans",system-ui,sans-serif;text-decoration:none;backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);white-space:nowrap;box-shadow:0 6px 24px rgba(0,0,0,.35)}.demo-banner:hover{border-color:#ffb35c;color:#fff}@media (max-width:760px){.demo-banner{bottom:auto;top:calc(8px + env(safe-area-inset-top));font-size:11px;padding:5px 11px}}`;
  document.head.appendChild(style);
  document.body.appendChild(bar);
}

export async function installDemo(): Promise<void> {
  const response = await fetch(new URL("demo-data.json", document.baseURI));
  data = (await response.json()) as DemoData;
  // moved by whole days, so the newest chat is from the last day and every clock time (and the
  // jobs' schedules) stays as it was recorded
  const list = JSON.parse(data.fixtures["GET /v1/sessions?limit=200"].text!) as { sessions: Json[] };
  const newest = Math.max(...list.sessions.map((s) => Number(s.updated_at) || 0));
  shift = Math.floor((now() - newest) / 86400) * 86400;
  loadSessions();

  const real = globalThis.fetch.bind(globalThis);
  realFetch = real;
  themes.startWith(new URLSearchParams(location.search).get("theme"));
  globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const href = input instanceof Request ? input.url : String(input);
    const url = new URL(href, location.href);
    if (url.origin === location.origin && url.pathname.startsWith("/v1/")) {
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
      try {
        return await answer(method, url, init);
      } catch (error) {
        return json({ error: (error as Error).message }, 500);
      }
    }
    return real(input, init);
  };
  banner();
}
