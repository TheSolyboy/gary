/**
 * The client for `gary serve`. The app holds no logic of its own: everything it shows comes
 * from these routes (see the top of gary/server/app.py).
 */

import { readSSE } from "./sse";
import type { Theme, ThemeEntry, ThemeList } from "./theme";
import { defaultFetch } from "./transport";

/** The oldest API level this app can work with. gary serve says its level on /v1/health. */
export const MIN_API = 2;
/** From this level a memory can be edited and deleted. */
export const MEMORY_EDIT_API = 3;
/** Attachments (uploads, files with a turn) and effort on a new session. */
export const ATTACH_API = 6;
/** Background processes, questions, subagents and the session watch stream. */
export const AGENTIC_API = 8;
/** Learning: lessons, the learning log with undo, dreams (/v1/learning). */
export const LEARNING_API = 9;
/** Sessions can be pinned and deleted; this month's usage; the web UI and mascot switches. */
export const SESSIONS_API = 12;
/** The whole bank in one graph answer (`limit=all`), the compact shape, ETag and 304. */
export const GRAPH_ALL_API = 13;
/** Artifacts: /v1/artifacts, `artifact` on tool_finished, tool_writing, the [artifacts] switch. */
export const ARTIFACTS_API = 15;
/** The recall gate: `memory.gate` in the config, /v1/memory/gate, `skipped` on memory_recalled. */
export const GATE_API = 16;
/** Jobs at Hermes parity (kinds, scripts, agents, delivery) and the Inbox of job chats. */
export const INBOX_API = 17;
/** Sessions can be renamed (POST /v1/sessions/{id}/title). */
export const RENAME_API = 21;
/** send_file sends any file: video and audio play in the chat, byte ranges, ?download=1. */
export const SENT_FILES_API = 22;
/** Themes: /v1/themes (installed, active, install from GitHub, the marketplace). */
export const THEMES_API = 24;
/** Voice: /v1/voice (settings, voices, transcribe, speak) and `voice: true` on a turn. */
export const VOICE_API = 25;
/** Themes as packages: a stylesheet and pictures, from /v1/themes/asset. */
export const THEME_FILES_API = 27;
/** Voice mode in the apps: /v1/voice/usage, each voice's category and the default voice. */
export const VOICE_USAGE_API = 26;
/** Voice's own model and effort, and "Voice may only read" (`model`, `effort`, `read_only`). */
export const VOICE_MODEL_API = 28;
/** Voice, third round: `model` "" is a fast model by itself (`fast`), "chat" the chat's own; the
 * language heard goes with the turn and each clip; the speech models; the trace (`trace`). */
export const VOICE_THREE_API = 29;
/** Voice, fourth round: key terms, the speech to text models, kept recordings. */
export const VOICE_FOUR_API = 31;
/** Forks (docs/design/fork.md): POST /v1/sessions/{id}/fork, `forked_from` on a session. */
export const FORK_API = 34;
/** Delegation in the background (docs/design/agentic.md): delegate turns, Stop on a subagent,
 * the chat's interrupt stops its subagents when no turn runs. */
export const DELEGATE_BG_API = 36;
/** The orchestrator: Gary's one standing chat, first in the lists; Home writes into it, and a job
 * may deliver into it (docs/design/orchestrator.md). */
export const ORCHESTRATOR_API = 37;
/** The orchestrator works through sessions: `made_by`, its panel, Gary's own page. */
export const GARY_PAGE_API = 38;
/** Orchestrators: as many as the owner wants, each with its settings and sessions (`/v1/orchestrators`);
 * their sessions are in no list of chats (`orchestrator_ref` says whose they are). */
export const ORCHESTRATORS_API = 40;
/** A job may deliver to a session, and tell only if something is true (`only_if`). */
export const JOB_SESSIONS_API = 44;
/** A job says how many chats it has and can be deleted with them; those left behind are listed. */
export const JOB_CHATS_API = 46;

/** GET /v1/voice and `voice` in /v1/config (API 25). */
export interface VoiceSettings {
  enabled: boolean;
  /** On, and the provider's key is set. */
  ready: boolean;
  provider: string;
  /** A voice id; "" means the provider's default (the first stock voice, API 26). */
  voice: string;
  tts_model: string;
  stt_model: string;
  /** A short language code; "" means the provider detects it. */
  language: string;
  /** API 28: the model a spoken turn runs on (provider/model); "" means the chat's own. Since
   * API 29 "" means a fast model chosen by itself (`fast`) and "chat" the chat's own. */
  model?: string;
  /** API 28: its effort (low ... max); "" means the chat's own (API 29: low with the fast model). */
  effort?: string;
  /** API 28: a spoken turn may only read; harder jobs go to a subagent on the chat's model. */
  read_only?: boolean;
  /** API 29: voice mode sends its trace (no words, no audio) to the daemon. */
  trace?: boolean;
  /** API 29: the fast model each provider talks on when `model` is "", as provider/model. */
  fast?: Record<string, string>;
  /** API 31: his key terms, sent with every clip. */
  key_terms?: string[];
  /** API 31: this home's names (Gary, the agents, the MCP servers), sent after his by itself. */
  auto_terms?: string[];
  /** API 31: the speech to text models to choose from, the default first. */
  stt_models?: string[];
  /** API 31: his last spoken clips are kept on Gary for finding faults. */
  keep_clips?: boolean;
}

/** A text-to-speech model of the account (GET /v1/voice/models, API 29). */
export interface SpeechModelInfo {
  id: string;
  name: string;
  /** Short codes: "no", "en". */
  languages: string[];
  description?: string;
  most_chars?: number;
}

/** One thing voice mode did, for its trace (POST /v1/voice/trace): never words or audio. */
export interface TraceEvent {
  /** Milliseconds since voice mode opened. */
  t: number;
  kind: string;
  [key: string]: string | number | boolean | null;
}

export interface VoiceInfo {
  id: string;
  name: string;
  labels?: Record<string, string>;
  preview_url?: string;
  /** "premade" for a stock voice (API 26). */
  category?: string;
  /** The languages ElevenLabs has checked it in, short codes (API 29). */
  languages?: string[];
}

/** The provider's credits this period (GET /v1/voice/usage, API 26). */
export interface VoiceUsage {
  used: number;
  limit: number;
  left: number;
  /** Unix seconds, or null when the provider does not say. */
  resets_at: number | null;
  tier: string;
  unit: string;
}

/** The recall gate's settings (`memory.gate` in GET /v1/config, API 16). */
export interface GateSettings {
  enabled: boolean;
  provider: "jev" | "laya" | "custom" | string;
  /** Empty: the provider's own, in `default_urls`. */
  url: string;
  /** Empty: the provider's own, in `default_models`. */
  model: string;
  threshold: number;
  first_message: boolean;
  timeout_ms: number;
  /** The .env name the key is kept under. */
  api_key_env: string;
  key_set: boolean;
  /** Jev refuses a request without a key; Laya and a custom server may run without one. */
  key_needed: boolean;
  default_urls: Record<string, string>;
  default_models: Record<string, string>;
}

/** One decision of the recall gate (GET /v1/memory/gate). */
export interface GateDecision {
  id: number;
  ts: number;
  session_id: string | null;
  session_title: string | null;
  excerpt: string;
  decision: "skipped" | "searched" | "error" | string;
  score: number | null;
  ms: number;
  provider: string;
  error: string | null;
}

/** What POST /v1/memory/gate/test answers. Never logged. */
export interface GateAnswer {
  decision: "skipped" | "searched" | "error" | string;
  score: number | null;
  ms: number;
  provider: string;
  error: string | null;
}

export type ArtifactKind = "html" | "svg" | "markdown" | "code";

/** One artifact in a list (GET /v1/artifacts): no content, the newest version's facts. */
export interface ArtifactSummary {
  id: string;
  session_id: string | null;
  agent: string;
  title: string;
  kind: ArtifactKind;
  language: string;
  created_at: number;
  updated_at: number;
  pinned: boolean;
  pinned_at: number | null;
  /** The newest version's number (= how many there are). */
  version: number;
  versions: number;
  size: number;
  excerpt: string;
  /** The first lines (the list only), for a markdown or code card's picture. */
  head?: string;
  /** A signed path to /raw that needs no token (an iframe or a new tab can't send one). */
  raw: string;
}

/** One artifact with one version's content (GET /v1/artifacts/{id}). */
export interface ArtifactDetail extends ArtifactSummary {
  /** The version whose content this is. */
  shown: number;
  content: string;
  history: { version: number; size: number; created_at: number }[];
  /** The chat that made it; null when that chat was deleted (or it had none). */
  session_title: string | null;
}

/** What tool_finished.artifact says: the artifact tool made or changed one. */
export interface ArtifactEvent {
  id: string;
  version: number;
  title: string;
  kind: ArtifactKind;
  language: string;
  action: string;
}

/** What Gary learned, for the Learning screen (GET /v1/learning). */
export interface LearningSettings {
  live: boolean;
  dream: boolean;
  dream_at: string;
  dream_model: string | null;
}

export interface Lesson {
  id: number;
  agent: string;
  text: string;
  kind: string;
  source: "live" | "dreaming";
  session_id: string | null;
  message_id: number | null;
  evidence: { session_id: string | null; message_id: number | null }[];
  created_at: number;
  updated_at: number;
  times_shown: number;
  times_used: number;
  last_used_at: number | null;
  status: "active" | "retired" | "edited";
  /** Set by the person (edited, retired or brought back): dreaming leaves it alone. */
  locked: boolean;
  /** In the prompt of the next new session (the cap leaves some out). */
  in_prompt: boolean;
  session_title: string | null;
}

export interface LogEntry {
  id: number;
  at: number;
  agent: string;
  source: "live" | "dreaming" | "you";
  action: string;
  target: string;
  before: unknown;
  after: unknown;
  session_id: string | null;
  session_title: string | null;
  session_kind: string | null;
  dream_id: number | null;
  note: string;
  undo: "yes" | "partial" | "no";
  undo_note?: string;
  undone_at: number | null;
  undone_by: number | null;
}

export interface DreamRun {
  id: number;
  agent: string;
  started_at: number;
  finished_at: number | null;
  status: "running" | "done" | "partial" | "skipped" | "failed" | "busy";
  sessions: number;
  requests: number;
  tokens: number;
  session_id: string | null;
  summary: string;
  error: string | null;
}

export interface Learning {
  agent: string;
  agents: { id: string; name: string; colour: string }[];
  lessons: Lesson[];
  cap: { rules: number; chars: number };
  log: LogEntry[];
  dreams: DreamRun[];
  dreaming: boolean;
  next_dream: number | null;
  memory: boolean;
  settings: LearningSettings;
}

/** The settings the apps edit (GET /v1/config). Secrets say only whether they are set. */
export interface TrustState {
  enabled: boolean;
  /** Empty: the session's own model. */
  model: string;
  timeout: number;
  payment_locked: boolean;
  approval_mode: "ask" | "deny" | "allow";
}

export interface SecurityState {
  sandbox: boolean;
  /** Landlock works on this machine. */
  sandbox_available: boolean;
  /** On in the config and available: commands run sandboxed now. */
  sandbox_active: boolean;
  protect: string[];
  /** The Vault on or off (Features). */
  vault: boolean;
}

/** The Vault's state (GET /v1/vault, API 14). Never a secret. */
export interface VaultState {
  /** Off in Features: the screen shows only the switch. */
  enabled: boolean;
  state: "absent" | "locked" | "unlocked";
  unlock: "passphrase" | "auto" | null;
  items: number;
  locked_out_until: number | null;
  auto_unlock_offered: boolean;
}

/** One Vault item as lists show it: metadata only, never a value. */
export interface VaultItem {
  id: string;
  type: "login" | "card" | "secret";
  name: string;
  origin: string;
  hint: string;
  username: string;
  has_totp: boolean;
  cardholder: string;
  brand: string;
  last4: string;
  expiry: string;
  terminal: "ask" | "always" | "never";
  note: string;
  created_at: number;
  updated_at: number;
  last_used_at: number | null;
  last_used_session: string | null;
}

/** Gary's computer (GET /v1/computer). */
export interface ComputerInfo {
  enabled: boolean;
  docker: boolean;
  running: boolean;
  owner_control: boolean;
  url: string;
  size: [number, number];
  idle_minutes: number;
  blocked_ranges: string[];
  container: string;
  image: string;
  /** After "Return to Gary": the login the owner typed, if any (never its password). */
  save_offer?: { origin: string; username: string } | null;
}

/** One step in the computer's action log. */
export interface ComputerStep {
  id: number;
  ts: number;
  session_id: string | null;
  action: Record<string, unknown>;
  decision: string;
  url: string;
  before: boolean;
  after: boolean;
}

/** One trust check decision (GET /v1/trust/log). */
export interface TrustEntry {
  id: number;
  ts: number;
  session_id: string | null;
  session_title: string;
  call_id: string;
  tool: string;
  action: string;
  decision: "allow" | "ask" | "payment" | string;
  reason: string;
  quotes: { message_id: number; quote: string }[];
  model: string;
  ms: number | null;
  outcome: "ran" | "approved" | "denied" | "blocked" | null;
}

export interface ConfigState {
  model: string;
  effort: string | null;
  /** Models that answer, in order, when the model keeps failing (API 7). */
  fallback?: string[];
  efforts: string[];
  approval: { mode: "ask" | "deny" | "allow" };
  memory: {
    enabled: boolean;
    auto_retain: boolean;
    bank: string;
    running: boolean;
    /** The recall gate (API 16). */
    gate?: GateSettings;
  };
  /** Learning switches (API 9). */
  learning?: LearningSettings;
  mcp_servers: {
    name: string;
    enabled: boolean;
    transport: "http" | "stdio";
    state: "up" | "down" | "off";
    tools: number;
    error: string | null;
  }[];
  /** The agents as config.toml has them (unset model, effort and bank: the defaults). */
  agents?: {
    id: string;
    name: string;
    colour: string;
    model: string | null;
    effort: string | null;
    bank: string | null;
    prompt_text: string;
    /** API 18: the only tools it may use (null: all), and the tools only it has. */
    tools?: string[] | null;
    local_tools?: { name: string; kind: string; target: string }[];
    max_steps?: number | null;
  }[];
  channels?: ChannelState[];
  /** The web UI on or off in the config, and whether this daemon serves it now (API 12). */
  serve?: { web: boolean; web_running: boolean };
  /** The active theme as written in config.toml (API 24); /v1/themes says what to wear. */
  appearance?: { theme: string };
  /** Voice (API 25): the same object as GET /v1/voice. The key is `secrets.ELEVENLABS_API_KEY`. */
  voice?: VoiceSettings;
  /** The marketplace's address; empty turns it off (API 24). */
  themes?: { market: string };
  /** The terminal's look (API 12): Quiff over the status line. */
  ui?: { mascot: boolean };
  /** The trust check (API 14). Payments always ask: `payment_locked` is always true. */
  trust?: TrustState;
  /** The terminal sandbox (API 14). */
  security?: SecurityState;
  /** Gary's computer (API 14). */
  computer?: { enabled: boolean; idle_minutes: number; width: number; height: number; docker: boolean };
  /** Artifacts (API 15): the artifact tool and its skill. */
  artifacts?: { enabled: boolean };
  /** Review after build (API 20): a separate reviewer checks a turn that changed code. */
  review?: { enabled: boolean; max_rounds: number; model: string };
  /** Session titles (API 23): the small model that names a new chat; "" is off (the first line). */
  titles?: { model: string };
  /** Next steps as buttons (API 20): the suggest tool. */
  suggestions?: { enabled: boolean };
  /** The orchestrator (API 37): off hides it everywhere; it is compacted after `idle_minutes`
   * without use when `compact_at` tokens are in use (0: never). */
  orchestrator?: { enabled: boolean; compact_at: number; idle_minutes: number };
  /** Compaction (API 32): whether it is on, where it starts (a share of the window), and how low
   * and high the apps may set that. Older daemons leave it out: the mark cannot be moved. */
  compression?: { enabled: boolean; threshold: number; min: number; max: number };
  secrets: Record<string, boolean>;
  /** What can run a model now and how it is paid for (older daemons leave it out). */
  providers?: {
    list: {
      name: string;
      type: string;
      access: "subscription" | "key" | "none";
    }[];
    /** The provider that runs on the Claude subscription, if one does. */
    subscription: string | null;
    /** Whether the machine Gary runs on has a Claude Code login. */
    claude_code_login: boolean;
  };
  /** Changes written to config.toml that wait for gary serve to restart. */
  restart: string[];
  path: string;
}

/** Telegram or Discord (GET /v1/channels). */
export interface ChannelState {
  name: "telegram" | "discord";
  enabled: boolean;
  allow: string[];
  agent: string;
  token: boolean;
  running: boolean;
  connected: boolean;
  bot: string | null;
  last_error: string | null;
  last_error_at: number | null;
}

/** One of the agents in this Gary (GET /v1/agents). */
export interface Agent {
  id: string;
  name: string;
  colour: string;
  model: string;
  effort: string | null;
  bank: string;
  prompt: string | null;
  state: "idle" | "working" | "offline";
  running: number;
  /** API 18: the only tools it may use (null: all), and the tools only it has. */
  tools?: string[] | null;
  local_tools?: { name: string; kind: string; target: string }[];
  max_steps?: number | null;
}

/** A file sent with a message, as gary serve stores it. */
export interface AttachmentRef {
  type: "attachment";
  id: string;
  name: string;
  media_type: string;
  size: number;
  kind: "image" | "pdf" | "text" | "video" | "audio" | "file";
}

export interface Connection {
  url: string;
  token: string;
}

export type ErrorKind =
  "down" | "unauthorized" | "version" | "http" | "aborted" | "bad_url";

export class ApiError extends Error {
  constructor(
    readonly kind: ErrorKind,
    message: string,
    readonly status?: number,
    /** The JSON the daemon answered with, when it said more than `error`. */
    readonly body?: Record<string, unknown>,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export type Fetch = typeof fetch;

/** A theme in the marketplace (GET /v1/themes/market, API 24). */
export interface MarketTheme {
  id: string;
  repo: string;
  path: string;
  sha: string;
  url: string;
  name: string;
  author: string;
  description: string;
  version: string;
  theme: Theme;
  installs: number;
  created_at: string;
  updated_at: string;
  /** Installed here, and installed at another commit. */
  installed: boolean;
  update: boolean;
  /** It carries a stylesheet: it restyles the layout (API 27). */
  has_css?: boolean;
}

export interface MarketList {
  themes: MarketTheme[];
  total?: number;
  /** The marketplace is switched off ([themes] market = ""). */
  off?: boolean;
  /** The website did not answer: this is the list from before. */
  stale?: boolean;
}

// --- what the routes answer --------------------------------------------------------------------

export interface Health {
  status: string;
  version: string;
  api?: number;
}

export interface Status {
  version: string;
  pid: number;
  python: string;
  uptime_seconds: number;
  rss_bytes: number | null;
  model: string;
  running_turns: string[];
  mcp: { servers: Record<string, number>; errors: Record<string, string> };
  skills: number;
  memory: boolean;
  jobs: number;
  /** Job chats in the Inbox that wait unread (API 17). */
  inbox_unread?: number;
  /** How many artifacts there are (API 15). */
  artifacts?: number;
  /** How many of the orchestrators' sessions wait on the owner (API 40). */
  orchestrators_waiting?: number;
}

export interface UsageTotals {
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  requests: number;
  total_tokens: number;
}

export interface DayUsage extends UsageTotals {
  day: string;
}

/** One window of the Claude subscription, as Anthropic counts it. */
export interface PlanWindow {
  key:
    "five_hour" | "seven_day" | "seven_day_opus" | "seven_day_sonnet" | string;
  label: string;
  /** 0 to 100, used. */
  percent: number;
  left: number;
  resets_at: string | null;
}

export interface Usage {
  /** The Claude subscription's windows; null when no provider runs on it, or it cannot be asked. */
  plan?: { windows: PlanWindow[]; fetched_at: number } | null;
  /** The Grok subscription's week (some plans: month), and the plan's name (API 43). */
  grok_plan?: { windows: PlanWindow[]; tier: string | null; fetched_at: number } | null;
  daily: DayUsage[];
  week_start: number;
  week: UsageTotals;
  by_model: (UsageTotals & { model: string })[];
  /** This calendar month (API 12): its start (unix seconds), totals, models, and every day. */
  month_start?: number;
  month?: UsageTotals;
  month_by_model?: (UsageTotals & { model: string })[];
  month_daily?: DayUsage[];
  recall: {
    median_ms: number | null;
    answered: number;
    too_late: number;
    failed: number;
  };
  first_token_ms_median: number | null;
  first_token_samples: number;
}

export interface SessionSummary {
  id: string;
  profile: string;
  /** The agent the session belongs to (API 6; older daemons: none, which is Gary). */
  agent?: string;
  title: string;
  model: string;
  cwd: string;
  created_at: number;
  updated_at: number;
  effort: string | null;
  running?: boolean;
  snippet?: string;
  /** Pinned to the top of the lists (API 12), and since when (unix seconds). */
  pinned?: boolean;
  pinned_at?: number | null;
  /** The task list the model keeps with the todo tool (API 7). */
  todos?: TodoItem[] | null;
  /** Project instruction files read into the session (API 7): where is system or message. */
  context_files?: { path: string; where: string }[] | null;
  /** A job's chat in the Inbox (API 17): the job's id. */
  job?: string | null;
  /** Something in it has not been seen: a turn ended after the owner last had it open (API 39,
   * every chat; before that a job's delivery and the orchestrator only), and whether that turn
   * ended with an error. */
  unread?: boolean;
  unread_error?: boolean;
  /** API 39: "approval" or "question" while it waits for the owner. */
  waiting_on?: string | null;
  /** API 38: "orchestrator" for one Gary made, else "owner", "job" or "subagent". */
  made_by?: string;
  delivered_at?: number | null;
  /** An orchestrator itself (docs/design/orchestrator.md): the one of API 37, or one of several. */
  orchestrator?: boolean;
  /** API 40: the orchestrator that made this session, null for the rest. */
  orchestrator_ref?: { id: string; name: string } | null;
  /** API 35: Gary has answered in it, so there is an answer to fork from. */
  answered?: boolean;
  /** API 42, in a list: the chat there that its family of forks began with. */
  fork_of?: string | null;
  /** A subagent's session names its parent; a dream's or a job's has a kind. */
  parent_id?: string | null;
  kind?: string | null;
}

/** An orchestrator (API 40): one standing conversation, its settings and its sessions. Its id is
 * its session's, so everything that works on a chat works on it. */
export interface Orchestrator {
  id: string;
  name: string;
  archived: boolean;
  /** Given to it and to every new session it starts. */
  instructions: string;
  /** Where its new sessions start; null: Gary's usual place. */
  folder: string | null;
  /** The model and effort of its sessions; null: it picks for each piece of work (Auto). */
  session_model: string | null;
  session_effort: string | null;
  /** Its own. */
  model: string;
  effort: string | null;
  counts: { waiting: number; working: number; idle: number; resolved: number };
  unread: boolean;
  unread_error: boolean;
  running: boolean;
  /** Its own conversation waits for the owner: "approval", "question" or null. */
  waiting_on?: string | null;
  last_activity: number;
  /** One line of plain text: what it does now, or the first line of its last answer. */
  status: string;
  created_at: number;
}

export type OrchestratorFields = Partial<
  Pick<Orchestrator, "name" | "instructions" | "folder" | "session_model" | "session_effort" | "model" | "effort">
>;

export interface TodoItem {
  content: string;
  status: "pending" | "in_progress" | "completed" | string;
}

export interface ContentBlock {
  type: string;
  text?: string;
  id?: string;
  name?: string;
  /** An attachment's reference: its type, size in bytes and kind (image, pdf, text, file). */
  media_type?: string;
  size?: number;
  kind?: string;
  input?: unknown;
  summary?: string;
  tool_use_id?: string;
  content?: unknown;
  is_error?: boolean;
}

export interface StoredMessage {
  role: "user" | "assistant";
  content: ContentBlock[] | string;
  /** What a client draws besides the content (API 20); never sent to the model. */
  meta?: MessageMeta;
}

/** One finding of a review round (review_finished, and stored). */
export interface ReviewFinding {
  severity: string;
  file: string;
  line: number;
  problem: string;
  fix: string;
}

/** A next step the model offered with the suggest tool, shown as a button (API 20). */
export interface NextStep {
  label: string;
  prompt: string;
  /** "quality_gate": the daemon sends its fixed gate prompt with `prompt` appended. */
  action: string;
}

/** One session's news in Gary's own chat (docs/design/orchestrator.md): `kind` is ended, waits or
 * restarted, `state` done, failed, stopped or waits, `agent` a name, `text` the answer as one line
 * (API 39). */
export interface SessionReport {
  session: string;
  title: string;
  agent: string;
  kind: string;
  state: string;
  by: string;
  text?: string;
}

/** `label`: a next-step button the owner tapped (the content holds its prompt). `auto:
 * "review"`: a review's automatic fix message, Gary's words and not the owner's. `reviews` and
 * `suggestions`: drawn after the message. */
export interface MessageMeta {
  /** "orchestrator": Gary wrote it in a session he made, not the owner (API 38). */
  from?: string;
  /** What came back to Gary from his sessions, first in that turn (API 39): drawn as cards. */
  sessions_reported?: SessionReport[];
  label?: string;
  /** The skills "/name" put before this message (the label is what was typed). */
  skills?: string[];
  auto?: string;
  round?: number;
  findings?: number;
  reviews?: {
    round: number;
    verdict: string;
    findings: ReviewFinding[];
    error?: string;
    files?: string[];
    fixing?: boolean;
  }[];
  suggestions?: NextStep[];
  /** A turn Gary started in the orchestrator in which he chose to say nothing (API 37): not
   * drawn. */
  silent?: boolean;
  /** The model that wrote an assistant message, `provider/model` (API 30). Absent on the
   * messages of an older chat: a client then names the chat's own model. */
  model?: string;
}

/** A background process the model started (API 8). */
export interface ProcessInfo {
  id: string;
  session_id: string;
  command: string;
  cwd: string;
  pid: number;
  notify: boolean;
  state: "running" | "exited" | "killed" | string;
  exit_code: number | null;
  started: number;
  ended: number | null;
  output_bytes: number;
  tail?: string;
}

/** A subagent's session, as its parent lists it (API 8). */
export interface ChildSession {
  id: string;
  title: string;
  parent_call: string | null;
  run_state: string | null;
  model: string;
}

export interface SessionDetail extends SessionSummary {
  message_count: number;
  context_tokens: number | null;
  /** From API level 11: about how many tokens recall put into the session. */
  memory_tokens?: number;
  context_window: number;
  compact_at: number;
  usage: UsageTotals;
  running: boolean;
  /** API 32: the session is being compacted now, by whoever asked (the owner, or the agent in
   * the middle of a turn). */
  compacting?: boolean;
  /** API 32: the next message will compact it (the daemon's own answer). */
  compact_due?: boolean;
  messages?: StoredMessage[];
  /** The models that answered in the session, first first (API 7): a fallback shows here. */
  models_used?: string[];
  /** API 8: a subagent's session points at its parent; a parent lists its children. */
  parent_id?: string | null;
  parent_call?: string | null;
  run_state?: string | null;
  children?: ChildSession[];
  processes?: ProcessInfo[];
  skill_changes?: { name: string; action: string; file: string; at: number }[] | null;
  /** API 34: a fork says where it came from: the original (its title null once it was
   * deleted) and the answer's index in its messages (null when it is gone). */
  forked_from?: { id: string; title: string | null; message: number | null } | null;
}

export interface ModelGroup {
  name: string;
  access: string;
  models: string[];
}

export interface Models {
  providers: ModelGroup[];
  efforts: string[];
  default_effort: string | null;
}

export interface MemoryState {
  enabled: boolean;
  count?: number | null;
  /** How many turns of this session are being saved right now. */
  saving?: number;
  /** How the last save ended: saved or failed. */
  last?: string | null;
  /** Seconds since the last save ended. */
  age?: number | null;
  /** From API level 11: the bank, how many saves have ended, and what the last one made. */
  bank?: string;
  saves?: number;
  saved?: { id: string; text: string; kind: string | null; when: string | null }[];
}

export interface MemoryStats {
  bank: string;
  total: number;
  kinds: Record<string, number>;
  documents: number;
  pending_consolidation: number;
  /** From API level 5: every link, and how many of each type. */
  links?: number;
  links_by_type?: Record<string, number>;
}

/** From this level Home can show memories over time and the latest memory documents. */
export const MEMORY_HOME_API = 5;

export const MEMORY_PERIODS = ["1d", "7d", "30d", "90d"] as const;
export type MemoryPeriod = (typeof MEMORY_PERIODS)[number];

export interface MemoryBucket {
  /** Start of the bucket, ISO 8601 in UTC. */
  time: string;
  world: number;
  experience: number;
  observation: number;
}

export interface MemoryTimeseries {
  bank: string;
  period: string;
  time_field: string;
  /** How long one bucket is: minute, hour or day. */
  trunc: string;
  buckets: MemoryBucket[];
}

export interface MemoryDocument {
  id: string;
  created_at: string | null;
  updated_at: string | null;
  /** How many memories were made from it. */
  memories: number;
  context: string | null;
  /** The session it came from, when its tags say so. */
  session: string | null;
  /** The Gary session's title, when it is one of this Gary's sessions. */
  title: string | null;
  gary_session: boolean;
}

export interface JobRun {
  id: number;
  job_id: string;
  session_id: string | null;
  started_at: number;
  finished_at: number | null;
  status: "running" | "ok" | "error" | string;
  output: string;
  error: string | null;
  /** It delivered into the job's chat in the Inbox (API 17). */
  delivered?: boolean;
  /** Why nothing was delivered: "no output", "gate said no", "no change", "silent" (API 17). */
  note?: string;
}

export type JobKind = "agent" | "script" | "gate" | "watch";

export interface Job {
  id: string;
  name: string;
  /** A cron line, or "once" for a one-time job (its time is once_at). */
  schedule: string;
  prompt: string;
  model: string | null;
  cwd: string;
  enabled: boolean;
  created_at: number;
  next_run_at: number | null;
  last_run_at: number | null;
  last_run: JobRun | null;
  // API 17
  kind?: JobKind;
  script?: string;
  trusted?: boolean;
  agent?: string | null;
  timeout?: number | null;
  env_file?: string;
  timezone?: string;
  once_at?: number | null;
  skills?: string[];
  effort?: string | null;
  deliver?: Delivery;
  /** API 40: with "main", which orchestrator; API 44: with "session", which session. */
  deliver_to?: JobPlace | null;
  /** API 44: it tells only when this is true. */
  only_if?: string;
  push?: boolean;
  continue?: boolean;
  session_id?: string | null;
  source?: string;
  running?: boolean;
  /** API 46: how many chats its runs made. */
  chats?: number;
}

/** Where a job's results go: its chat in the Inbox, nowhere (kept on the job), or an orchestrator
 * (API 37; from API 40 `deliver_to` says which), or a session (API 44). */
export type Delivery = "inbox" | "silent" | "main" | "session";

export interface JobPlace {
  id: string;
  name: string;
  /** A session that was deleted: results go to `orchestrator`, or the Inbox when that is null. */
  gone?: boolean;
  orchestrator?: { id: string; name: string } | null;
}

/** GET /v1/jobs?targets=1 (API 44): what a job can deliver to besides the Inbox. */
export interface JobTargets {
  orchestrators: { id: string; name: string }[];
  sessions: { id: string; name: string; orchestrator: { id: string; name: string } | null }[];
}

export interface JobsAnswer {
  jobs: Job[];
  /** Whether a delivery reaches a phone, and why not (API 17). */
  push?: { ready: boolean; devices: number; reason: string };
  /** The files in the scripts folder (API 17). */
  scripts?: string[];
  sandbox?: boolean;
}

export interface SkillInfo {
  name: string;
  description: string;
  path: string;
  category: string | null;
}

export interface JobFields {
  name: string;
  schedule: string;
  prompt: string;
  model: string | null;
  cwd: string;
  kind?: JobKind;
  script?: string;
  trusted?: boolean;
  agent?: string | null;
  push?: boolean;
  deliver?: Delivery;
  /** With "main" (API 40) or "session" (API 44): its id. */
  deliver_to?: string;
  only_if?: string;
  continue?: boolean;
  once_at?: number | null;
  timezone?: string;
  timeout?: number | null;
}

export interface SkillDetail extends SkillInfo {
  meta: Record<string, unknown>;
  body: string;
  files: string[];
}

export const MEMORY_KINDS = ["world", "experience", "observation"] as const;
export type MemoryKind = (typeof MEMORY_KINDS)[number];

export const LINK_TYPES = ["semantic", "temporal", "entity", "causal"] as const;
export type LinkType = (typeof LINK_TYPES)[number];

export interface Memory {
  id: string;
  text: string;
  fact_type: string | null;
  date: string | null;
  mentioned_at: string | null;
  occurred_start: string | null;
  entities: string[];
  tags: string[];
  proof_count: number | null;
  context: string | null;
  document_id: string | null;
  state?: string | null;
  /** How many links of each type, in a graph answer. */
  links?: Record<LinkType, number>;
  /** From a compact graph answer: only the first words, no entities or tags (the detail panel
   * reads the whole memory). */
  short?: boolean;
}

/** A pair of linked memories: the indexes of both, the strongest weight, one bit per type. */
export type GraphEdge = [number, number, number, number];

export interface MemoryGraph {
  bank: string;
  total: number;
  nodes: Memory[];
  edges: GraphEdge[];
}

export interface MemoryBank {
  bank: string;
  /** The agents whose memories go here, Gary first when it is his. */
  agents: string[];
  default: boolean;
}

export interface MemoryFilter {
  /** Another agent's bank; Gary's own when unset. */
  bank?: string | null;
  type?: string | null;
  q?: string | null;
  session?: string | null;
  limit?: number;
}

export interface Entity {
  id: string;
  name: string;
  mentions: number;
  first_seen: string | null;
  last_seen: string | null;
}

export interface MemoryChanges {
  text?: string;
  context?: string;
  fact_type?: "world" | "experience";
  entities?: string[];
}

export interface CompactResult {
  result: {
    tokens_before: number;
    tokens_after: number;
    summarized: boolean;
  } | null;
}

/** One event of a turn, as gary serve sends it, with its position in the turn's stream. */
export interface WireEvent {
  seq: number;
  type: string;
  [key: string]: unknown;
}

// --- the client --------------------------------------------------------------------------------

export function normalizeUrl(raw: string): string {
  let url = raw.trim();
  if (!url) throw new ApiError("bad_url", "Enter the server address.");
  if (!/^[a-z]+:\/\//i.test(url)) url = `http://${url}`;
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    throw new ApiError("bad_url", `"${raw}" is not an address.`);
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new ApiError(
      "bad_url",
      "The address must start with http:// or https://.",
    );
  }
  return parsed.origin + parsed.pathname.replace(/\/+$/, "");
}

export class GaryClient {
  readonly base: string;
  private readonly fetchImpl: Fetch;
  /** The PC this app runs on, when it is paired (lib/pcs.ts): sent with each message, so that
   * Gary's PC tools use the PC the owner writes from. */
  writtenOn?: () => Promise<string | null>;

  constructor(
    readonly connection: Connection,
    fetchImpl?: Fetch,
  ) {
    this.base = normalizeUrl(connection.url);
    this.fetchImpl = fetchImpl ?? defaultFetch();
  }

  private async send(
    method: string,
    path: string,
    body?: unknown,
    signal?: AbortSignal,
    auth = true,
    raw?: { data: ArrayBuffer; headers: Record<string, string> },
    extra?: Record<string, string>,
  ): Promise<Response> {
    const headers: Record<string, string> = { ...(raw?.headers ?? {}), ...(extra ?? {}) };
    // The web UI has no token: its requests carry the session cookie instead.
    if (auth && this.connection.token.trim()) {
      headers.Authorization = `Bearer ${this.connection.token.trim()}`;
    }
    if (body !== undefined) headers["Content-Type"] = "application/json";
    let response: Response;
    try {
      response = await this.fetchImpl(this.base + path, {
        method,
        headers,
        body: raw
          ? raw.data
          : body === undefined
            ? undefined
            : JSON.stringify(body),
        signal,
        cache: "no-store",
      });
    } catch (error) {
      const timedOut =
        (error as Error)?.name === "TimeoutError" ||
        (signal?.reason as Error | undefined)?.name === "TimeoutError";
      if (timedOut)
        throw new ApiError(
          "down",
          `Gary did not answer at ${this.base} in time.`,
        );
      if (signal?.aborted || (error as Error)?.name === "AbortError") {
        throw new ApiError("aborted", "Stopped.");
      }
      throw new ApiError("down", `Gary does not answer at ${this.base}.`);
    }
    if (response.status === 401) {
      throw new ApiError("unauthorized", "The token is wrong.", 401);
    }
    // only asked for with If-None-Match (the memory graph): nothing changed
    if (response.status === 304) return response;
    if (!response.ok) {
      let message = `${method} ${path} answered ${response.status}.`;
      let data: Record<string, unknown> | undefined;
      try {
        data = (await response.json()) as Record<string, unknown>;
        if (typeof data?.error === "string" && data.error) message = data.error;
      } catch {
        /* the body was not JSON; keep the status line */
      }
      throw new ApiError("http", message, response.status, data ?? undefined);
    }
    return response;
  }

  async request<T>(
    method: string,
    path: string,
    body?: unknown,
    signal?: AbortSignal,
  ): Promise<T> {
    const response = await this.send(method, path, body, signal);
    const text = await response.text();
    return (text ? JSON.parse(text) : null) as T;
  }

  get<T>(path: string, signal?: AbortSignal): Promise<T> {
    return this.request<T>("GET", path, undefined, signal);
  }

  /** Is a Gary there, and does it speak an API level this app knows? Needs no token. */
  async health(signal?: AbortSignal): Promise<Health> {
    const response = await this.send(
      "GET",
      "/v1/health",
      undefined,
      signal,
      false,
    );
    let data: Health;
    try {
      data = (await response.json()) as Health;
    } catch {
      throw new ApiError(
        "down",
        `Something answers at ${this.base}, but it is not Gary.`,
      );
    }
    if (data?.status !== "ok") {
      throw new ApiError(
        "down",
        `Something answers at ${this.base}, but it is not Gary.`,
      );
    }
    if ((data.api ?? 1) < MIN_API) {
      throw new ApiError(
        "version",
        `Gary ${data.version} is too old for this app. Update Gary and restart gary serve.`,
      );
    }
    return data;
  }

  /** The whole connection check: the server, its version and the token. */
  async check(
    signal?: AbortSignal,
  ): Promise<{ health: Health; status: Status }> {
    const health = await this.health(signal);
    const status = await this.status(signal);
    return { health, status };
  }

  status(signal?: AbortSignal) {
    return this.get<Status>("/v1/status", signal);
  }
  usage(days = 28) {
    return this.get<Usage>(`/v1/usage?days=${days}`);
  }
  /** `families` (API 42): also the forks of the chats listed, and what the forks listed came from. */
  sessions(limit = 20, q?: string, families = false) {
    const query = new URLSearchParams({ limit: String(limit) });
    if (families && !q) query.set("families", "1");
    if (q) query.set("q", q);
    return this.get<{ sessions: SessionSummary[] }>(`/v1/sessions?${query}`);
  }
  session(id: string, messages = false) {
    return this.get<SessionDetail>(
      `/v1/sessions/${encodeURIComponent(id)}${messages ? "?messages=1" : ""}`,
    );
  }
  agents() {
    return this.get<{ agents: Agent[] }>("/v1/agents");
  }
  createSession(
    body: {
      model?: string;
      cwd?: string;
      effort?: string | null;
      agent?: string;
    } = {},
  ) {
    return this.request<SessionDetail>("POST", "/v1/sessions", body);
  }
  /** Gary's one standing chat (API 37), made when there is none; 409 while it is hidden. */
  orchestrator() {
    return this.request<SessionDetail>("POST", "/v1/orchestrator");
  }
  /** The sessions Gary made, by state (API 38): lib/made.ts. */
  madeSessions() {
    return this.get<unknown>("/v1/orchestrator/sessions");
  }
  /** Every orchestrator (API 40), the last active first, those put away (archived) too. Empty
   * while the feature is off. */
  orchestrators() {
    return this.get<{ orchestrators: Orchestrator[] }>("/v1/orchestrators?archived=1");
  }
  createOrchestrator(fields: OrchestratorFields) {
    return this.request<Orchestrator>("POST", "/v1/orchestrators", fields);
  }
  changeOrchestrator(id: string, change: OrchestratorFields & { archived?: boolean }) {
    return this.request<Orchestrator>("PATCH", `/v1/orchestrators/${enc(id)}`, change);
  }
  /** Delete one with its sessions, for good. */
  deleteOrchestrator(id: string) {
    return this.request<{ deleted: boolean; sessions: number }>("DELETE", `/v1/orchestrators/${enc(id)}`);
  }
  /** Its sessions by state and their artifacts: lib/made.ts. */
  orchestratorSessions(id: string) {
    return this.get<unknown>(`/v1/orchestrators/${enc(id)}/sessions`);
  }
  /** Put a session an orchestrator made among the resolved, or take it back. */
  resolveSession(id: string, resolved: boolean) {
    return this.request<{ resolved: boolean }>("POST", `/v1/sessions/${enc(id)}/resolve`, { resolved });
  }
  /** Delete a session for good (API 12); a running turn is refused with 409. */
  deleteSession(id: string) {
    return this.request<{ deleted: string[] }>("DELETE", `/v1/sessions/${enc(id)}`);
  }
  artifacts(filter: { q?: string; kind?: string; agent?: string; session?: string; limit?: number } = {}) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filter)) if (value) params.set(key, String(value));
    const query = params.toString();
    return this.get<{ artifacts: ArtifactSummary[]; total: number }>(`/v1/artifacts${query ? `?${query}` : ""}`);
  }

  artifact(id: string, version?: number | null) {
    return this.get<ArtifactDetail>(`/v1/artifacts/${enc(id)}${version ? `?version=${version}` : ""}`);
  }

  changeArtifact(id: string, change: { title?: string; pinned?: boolean }) {
    return this.request<ArtifactSummary>("PATCH", `/v1/artifacts/${enc(id)}`, change);
  }

  deleteArtifact(id: string) {
    return this.request<{ deleted: string }>("DELETE", `/v1/artifacts/${enc(id)}`);
  }

  /** The address of one version on its own (a sandboxed document): for an iframe or a tab. */
  artifactUrl(artifact: Pick<ArtifactSummary, "raw" | "kind">, version?: number | null, frame = false): string {
    const fit = frame && artifact.kind === "svg" ? "&frame=1" : "";
    return `${this.base}${artifact.raw}${version ? `&version=${version}` : ""}${fit}`;
  }

  /** The chat is on screen in the window in front: it is no longer unread (API 17). */
  seenSession(id: string) {
    return this.request<{ unread: boolean }>("POST", `/v1/sessions/${enc(id)}/seen`);
  }
  pinSession(id: string, pinned: boolean) {
    return this.request<SessionDetail>("POST", `/v1/sessions/${enc(id)}/pin`, { pinned });
  }
  /** Fork a session from the answer at index `message` of its messages, or from its last answer
   * (API 34): a new chat with a copy of it up to there. */
  forkSession(id: string, message?: number) {
    return this.request<SessionDetail>(
      "POST",
      `/v1/sessions/${enc(id)}/fork`,
      message === undefined ? {} : { message },
    );
  }
  /** Rename a session (API 21). */
  renameSession(id: string, title: string) {
    return this.request<SessionDetail>("POST", `/v1/sessions/${enc(id)}/title`, { title });
  }
  setModel(id: string, model: string) {
    return this.request<SessionDetail>(
      "POST",
      `/v1/sessions/${enc(id)}/model`,
      { model },
    );
  }
  setEffort(id: string, effort: string | null) {
    return this.request<SessionDetail>(
      "POST",
      `/v1/sessions/${enc(id)}/effort`,
      { effort },
    );
  }
  models() {
    return this.get<Models>("/v1/models");
  }
  /** Stop the turn that runs in a chat; with none (API 36), the chat's subagents working in the
   * background (`stopped` of them); on a subagent's own session, that subagent. */
  interrupt(id: string) {
    return this.request<{ interrupted: boolean; stopped?: number }>(
      "POST",
      `/v1/sessions/${enc(id)}/interrupt`,
    );
  }
  compact(id: string) {
    return this.request<CompactResult>(
      "POST",
      `/v1/sessions/${enc(id)}/compact`,
    );
  }
  answer(id: string, approvalId: string, approved: boolean) {
    return this.request<{ ok: boolean }>(
      "POST",
      `/v1/sessions/${enc(id)}/approvals/${enc(approvalId)}`,
      { approved },
    );
  }
  /** Answer a question the model asked (clarify); null leaves it to the model. */
  answerQuestion(id: string, questionId: string, answer: string | null) {
    return this.request<{ ok: boolean }>(
      "POST",
      `/v1/sessions/${enc(id)}/questions/${enc(questionId)}`,
      { answer },
    );
  }
  processes(id: string) {
    return this.get<{ processes: ProcessInfo[] }>(`/v1/sessions/${enc(id)}/processes`);
  }
  process(id: string, processId: string, tail = 4096) {
    return this.get<ProcessInfo>(
      `/v1/sessions/${enc(id)}/processes/${enc(processId)}?tail=${tail}`,
    );
  }
  killProcess(id: string, processId: string) {
    return this.request<ProcessInfo>(
      "POST",
      `/v1/sessions/${enc(id)}/processes/${enc(processId)}/kill`,
    );
  }
  memoryState(id: string) {
    return this.get<MemoryState>(`/v1/sessions/${enc(id)}/memory`);
  }
  memoryBanks() {
    return this.get<{ banks: MemoryBank[] }>("/v1/memory/banks");
  }
  memoryStats(bank?: string | null) {
    return this.get<MemoryStats>(`/v1/memory/stats${bankQuery(bank, "?")}`);
  }
  memoryTimeseries(
    period: MemoryPeriod,
    timeField = "created_at",
    bank?: string | null,
  ) {
    const query = new URLSearchParams({ period, time_field: timeField });
    if (bank) query.set("bank", bank);
    return this.get<MemoryTimeseries>(`/v1/memory/timeseries?${query}`);
  }
  memoryDocuments(limit = 5, bank?: string | null) {
    return this.get<{ bank: string; items: MemoryDocument[]; total: number }>(
      `/v1/memory/documents?limit=${limit}${bankQuery(bank, "&")}`,
    );
  }
  async jobTargets(): Promise<JobTargets> {
    const answer = await this.get<JobsAnswer & { targets: JobTargets }>("/v1/jobs?targets=1");
    return answer.targets;
  }

  jobs() {
    return this.get<JobsAnswer>("/v1/jobs");
  }
  createJob(fields: JobFields) {
    return this.request<Job>("POST", "/v1/jobs", fields);
  }
  updateJob(id: string, fields: Partial<JobFields> & { enabled?: boolean }) {
    return this.request<Job>("PATCH", `/v1/jobs/${enc(id)}`, fields);
  }
  /** `chats` (API 46): every chat its runs made goes too. */
  deleteJob(id: string, chats = false) {
    return this.request<{ removed: string }>("DELETE", `/v1/jobs/${enc(id)}${chats ? "?chats=1" : ""}`);
  }
  /** Job chats that are in no other list (API 46). */
  jobChats(limit: number) {
    return this.get<{ chats: SessionSummary[]; total: number }>(`/v1/job-chats?limit=${limit}`);
  }
  jobRuns(id: string) {
    return this.get<{ runs: JobRun[] }>(`/v1/jobs/${enc(id)}/runs`);
  }
  runJob(id: string) {
    return this.request<{ started: string }>("POST", `/v1/jobs/${enc(id)}/run`);
  }
  skills() {
    return this.get<{ root: string; skills: SkillInfo[] }>("/v1/skills");
  }
  skill(name: string) {
    return this.get<SkillDetail>(`/v1/skills/${enc(name)}`);
  }
  learning(agent?: string | null) {
    return this.get<Learning>(`/v1/learning${agent ? `?agent=${enc(agent)}` : ""}`);
  }
  learningLog(agent: string, before: number, limit = 50) {
    const query = new URLSearchParams({ agent, before: String(before), limit: String(limit) });
    return this.get<{ log: LogEntry[] }>(`/v1/learning/log?${query}`);
  }
  /** The person's own change to a lesson: new text, or retire or bring it back. */
  changeLesson(id: number, change: { text: string } | { status: "active" | "retired" }) {
    return this.request<Learning>("PATCH", `/v1/learning/lessons/${id}`, change);
  }
  undoEntry(id: number) {
    return this.request<Learning>("POST", `/v1/learning/log/${id}/undo`);
  }
  dreamNow(agent: string) {
    return this.request<Learning>("POST", "/v1/learning/dream", { agent });
  }
  memoryGraph(filter: MemoryFilter = {}, links = true, signal?: AbortSignal) {
    const query = memoryQuery(filter);
    if (!links) query.set("links", "0");
    return this.get<MemoryGraph>(`/v1/memory/graph?${query}`, signal);
  }
  /**
   * The memory graph as the pictures use it (API 13): the compact shape, the whole bank with
   * `limit: "all"`, and `etag` sent as If-None-Match. `text` is the answer as it came (kept as
   * it is in IndexedDB), null when Gary said nothing changed.
   */
  async memoryGraphTagged(
    filter: Omit<MemoryFilter, "limit"> & { limit: number | "all" },
    etag: string | null,
    signal?: AbortSignal,
  ): Promise<{ text: string | null; etag: string | null }> {
    const query = memoryQuery({ ...filter, limit: undefined });
    query.set("limit", String(filter.limit));
    query.set("shape", "compact");
    const response = await this.send(
      "GET",
      `/v1/memory/graph?${query}`,
      undefined,
      signal,
      true,
      undefined,
      etag ? { "If-None-Match": etag } : undefined,
    );
    const tag = response.headers.get("etag");
    if (response.status === 304) return { text: null, etag: tag ?? etag };
    return { text: await response.text(), etag: tag };
  }
  memories(filter: MemoryFilter = {}, offset = 0) {
    const query = memoryQuery(filter);
    if (offset) query.set("offset", String(offset));
    return this.get<{ items: Memory[]; total: number }>(
      `/v1/memory/memories?${query}`,
    );
  }
  memory(id: string, bank?: string | null) {
    return this.get<Memory>(
      `/v1/memory/memories/${enc(id)}${bankQuery(bank, "?")}`,
    );
  }
  memoryEntities(limit = 12, bank?: string | null) {
    return this.get<{ items: Entity[]; total: number }>(
      `/v1/memory/entities?limit=${limit}${bankQuery(bank, "&")}`,
    );
  }
  editMemory(id: string, changes: MemoryChanges, bank?: string | null) {
    return this.request<Memory>(
      "PATCH",
      `/v1/memory/memories/${enc(id)}${bankQuery(bank, "?")}`,
      changes,
    );
  }
  deleteMemory(id: string, bank?: string | null) {
    return this.request<{ deleted: string }>(
      "DELETE",
      `/v1/memory/memories/${enc(id)}${bankQuery(bank, "?")}`,
    );
  }

  /** Start a turn and read its events. The turn lives in the daemon: stopping the read does
   * not stop the turn, only interrupt() does. `attachments` are upload ids. `step`: a next-step
   * button the owner tapped (API 20): `text` is its prompt, its label is what the chat shows,
   * and its action is expanded by the daemon. */
  async *turn(
    id: string,
    text: string,
    signal?: AbortSignal,
    attachments: string[] = [],
    step?: NextStep,
    voice = false,
    language = "",
  ): AsyncGenerator<WireEvent> {
    const node = await this.writtenOn?.();
    const body = {
      text,
      ...(node ? { node } : {}),
      ...(attachments.length ? { attachments } : {}),
      ...(step ? { label: step.label, ...(step.action ? { action: step.action } : {}) } : {}),
      // spoken (API 25): the answer is read aloud, so the model answers in short sentences
      ...(voice ? { voice: true } : {}),
      // the language it was heard in (API 29): the model answers in it
      ...(voice && language ? { language } : {}),
    };
    const response = await this.send(
      "POST",
      `/v1/sessions/${enc(id)}/turns`,
      body,
      signal,
    );
    yield* this.events(response);
  }

  config() {
    return this.get<ConfigState>("/v1/config");
  }
  vault() {
    return this.get<VaultState>("/v1/vault");
  }
  vaultItems() {
    return this.get<{ items: VaultItem[] }>("/v1/vault/items");
  }
  /** setup, unlock, lock, passphrase, mode, import, export: one POST each. */
  vaultPost<T = VaultState>(action: string, body: Record<string, unknown> = {}) {
    return this.request<T>("POST", `/v1/vault/${action}`, body);
  }
  addVaultItem(fields: Record<string, unknown>) {
    return this.request<VaultItem>("POST", "/v1/vault/items", fields);
  }
  changeVaultItem(id: string, fields: Record<string, unknown>) {
    return this.request<VaultItem>("PATCH", `/v1/vault/items/${enc(id)}`, fields);
  }
  deleteVaultItem(id: string) {
    return this.request<{ deleted: boolean }>("DELETE", `/v1/vault/items/${enc(id)}`);
  }
  /** The one call that returns values: it needs the passphrase every time. */
  revealVaultItem(id: string, passphrase: string) {
    return this.request<Record<string, string>>("POST", `/v1/vault/items/${enc(id)}/reveal`, {
      passphrase,
    });
  }
  /** A value the server asked for (secret_needed); null cancels. */
  giveSecret(session: string, id: string, value: string | null) {
    return this.request<{ ok: boolean }>(
      "POST",
      `/v1/sessions/${enc(session)}/secret/${enc(id)}`,
      value ? { value } : { cancel: true },
    );
  }
  /** The trust check's decisions, newest first (API 14). */
  trustLog(options: { session?: string; limit?: number; before?: number } = {}) {
    const query = new URLSearchParams();
    if (options.session) query.set("session", options.session);
    if (options.limit) query.set("limit", String(options.limit));
    if (options.before) query.set("before", String(options.before));
    return this.get<{ entries: TrustEntry[] }>(`/v1/trust/log?${query}`);
  }
  /** The recall gate's settings and its last decisions, newest first (API 16). */
  gate(limit = 50) {
    return this.get<{ gate: GateSettings; decisions: GateDecision[] }>(`/v1/memory/gate?limit=${limit}`);
  }
  /** Ask the recall gate about a message now, with the settings as they are (never logged). */
  testGate(message: string, previous = "") {
    return this.request<GateAnswer>("POST", "/v1/memory/gate/test", { message, previous });
  }
  changeConfig(changes: Record<string, unknown>) {
    return this.request<ConfigState>("PATCH", "/v1/config", changes);
  }
  /** The installed themes and the active one (API 24). */
  themes() {
    return this.get<ThemeList>("/v1/themes");
  }
  useTheme(id: string) {
    return this.request<ThemeList>("PUT", "/v1/themes/active", { id });
  }
  /** Download a theme from GitHub (at `sha`, or its head) and keep it; again updates it. */
  installTheme(id: string, sha?: string) {
    return this.request<{ theme: ThemeEntry }>("POST", "/v1/themes/install", sha ? { id, sha } : { id });
  }
  /**
   * A file of an installed theme (API 27): its stylesheet or one of its pictures, by the name its
   * JSON lists. The app makes the bytes its own data (lib/look.ts); nothing is loaded by url.
   */
  async themeFile(id: string, name: string, signal?: AbortSignal): Promise<{ type: string; data: ArrayBuffer }> {
    const response = await this.send("GET", `/v1/themes/asset?id=${enc(id)}&name=${enc(name)}`, undefined, signal);
    const type = (response.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
    return { type, data: await response.arrayBuffer() };
  }
  removeTheme(id: string) {
    return this.request<ThemeList & { deleted: boolean }>("DELETE", `/v1/themes/${enc(id)}`);
  }
  /** The marketplace, through the daemon (which checks every theme in it again). */
  themeMarket(q = "", sort: "new" | "top" = "new") {
    const query = new URLSearchParams({ q, sort });
    return this.get<MarketList>(`/v1/themes/market?${query}`);
  }
  /** Voice (API 25): the settings, whether it is ready, the voices, the credits. */
  voice() {
    return this.get<VoiceSettings>("/v1/voice");
  }
  voices(language = "") {
    const query = language ? `?language=${enc(language)}` : "";
    return this.get<{ voices: VoiceInfo[]; default?: string }>(`/v1/voice/voices${query}`);
  }
  /** The account's speech models and the one in use (API 29). */
  voiceModels() {
    return this.get<{ models: SpeechModelInfo[]; chosen: string }>("/v1/voice/models");
  }
  /** Voice mode's trace, a batch at a time (API 29). */
  voiceTrace(id: string, client: string, events: TraceEvent[]) {
    return this.request<{ kept: number; dropped: number; off?: boolean }>("POST", "/v1/voice/trace", { id, client, events });
  }
  voiceUsage() {
    return this.get<VoiceUsage>("/v1/voice/usage");
  }
  /** A recording as text. `type` is the recording's media type (audio/wav, audio/mp4...).
   * `trace`: voice mode's trace session, kept with the clip when Gary keeps recordings (API 31;
   * an older Gary ignores it). */
  async transcribe(audio: Blob, signal?: AbortSignal, trace = ""): Promise<{ text: string; language: string; ms: number }> {
    const type = (audio.type || "audio/webm").split(";")[0].trim();
    const query = trace ? `?trace=${enc(trace)}` : "";
    const response = await this.send("POST", `/v1/voice/transcribe${query}`, undefined, signal, true, {
      data: await audio.arrayBuffer(),
      headers: { "Content-Type": type },
    });
    return (await response.json()) as { text: string; language: string; ms: number };
  }
  /** Text read aloud: the response streams audio/mpeg as the provider makes it. `language`: the
   * one his words were heard in (API 29), so the voice speaks it. */
  speak(text: string, signal?: AbortSignal, voice?: string, language?: string): Promise<Response> {
    const body = { text, ...(voice ? { voice } : {}), ...(language ? { language } : {}) };
    return this.send("POST", "/v1/voice/speak", body, signal);
  }
  channels() {
    return this.get<{ channels: ChannelState[] }>("/v1/channels");
  }
  testChannel(name: string) {
    return this.request<{ sent_to: string }>(
      "POST",
      `/v1/channels/${enc(name)}/test`,
    );
  }
  /** Set a secret (a value) or remove it (null). The daemon never sends one back. */
  setSecret(name: string, value: string | null) {
    return value === null
      ? this.request<ConfigState>("DELETE", `/v1/config/secrets/${enc(name)}`)
      : this.request<ConfigState>("PUT", `/v1/config/secrets/${enc(name)}`, {
          value,
        });
  }

  /** Upload a file for the next message; send its id with the turn. */
  async upload(file: File, signal?: AbortSignal): Promise<AttachmentRef> {
    const data = await file.arrayBuffer();
    const response = await this.send(
      "POST",
      "/v1/uploads",
      undefined,
      signal,
      true,
      {
        data,
        headers: {
          "Content-Type": file.type || "application/octet-stream",
          "X-Gary-Filename": encodeURIComponent(file.name || "file"),
        },
      },
    );
    return (await response.json()) as AttachmentRef;
  }

  /** The same file, as the response itself: for a download that shows how far it is. */
  attachmentResponse(sessionId: string, attachmentId: string, signal?: AbortSignal): Promise<Response> {
    return this.send("GET", `/v1/sessions/${enc(sessionId)}/attachments/${enc(attachmentId)}`, undefined, signal);
  }

  /** A file sent in a session, as a blob (the app cannot put its token in an <img src>). */
  async attachment(
    sessionId: string,
    attachmentId: string,
    signal?: AbortSignal,
  ): Promise<Blob> {
    const response = await this.send(
      "GET",
      `/v1/sessions/${enc(sessionId)}/attachments/${enc(attachmentId)}`,
      undefined,
      signal,
    );
    return response.blob();
  }

  /** Attach to the turn that runs (or last ran) in a session, from event number `after`. */
  async *attach(
    id: string,
    after: number,
    signal?: AbortSignal,
  ): AsyncGenerator<WireEvent> {
    const response = await this.send(
      "GET",
      `/v1/sessions/${enc(id)}/events?after=${after}`,
      undefined,
      signal,
    );
    yield* this.events(response);
  }

  /** Gary's computer (API 14). */
  computer() {
    return this.get<ComputerInfo>("/v1/computer");
  }
  computerPost<T = ComputerInfo>(action: string, body: Record<string, unknown> = {}) {
    return this.request<T>("POST", `/v1/computer/${action}`, body);
  }
  computerLog(session?: string) {
    const query = session ? `?session=${enc(session)}` : "";
    return this.get<{ steps: ComputerStep[] }>(`/v1/computer/log${query}`);
  }
  /** A step's small picture, as a blob (the app cannot put its token in an <img src>). */
  async computerPicture(step: number, which: "before" | "after"): Promise<Blob> {
    const response = await this.send("GET", `/v1/computer/log/${step}/${which}.jpg`);
    return response.blob();
  }
  /** The live view: calls `onFrame` with each frame until the returned function is called. */
  computerFrames(onFrame: (frame: WireEvent) => void, fps = 4): () => void {
    const stop = new AbortController();
    void (async () => {
      try {
        const response = await this.send("GET", `/v1/computer/frames?fps=${fps}`, undefined, stop.signal);
        for await (const frame of this.events(response)) onFrame(frame);
      } catch {
        // stopped, or the computer is off: the caller shows its own state
      }
    })();
    return () => stop.abort();
  }

  /** A session's own events while it is open: hello, then turn_started / turn_ended (also
   * turns started elsewhere: a process that ended, another app) and processes (API 8). */
  async *watch(id: string, signal?: AbortSignal): AsyncGenerator<WireEvent> {
    const response = await this.send(
      "GET",
      `/v1/sessions/${enc(id)}/watch`,
      undefined,
      signal,
    );
    yield* this.events(response);
  }

  private async *events(response: Response): AsyncGenerator<WireEvent> {
    if (!response.body) throw new ApiError("down", "The stream had no body.");
    for await (const message of readSSE(response.body)) {
      let data: Record<string, unknown>;
      try {
        data = JSON.parse(message.data) as Record<string, unknown>;
      } catch {
        continue;
      }
      const seq = Number(message.id ?? 0);
      yield {
        ...data,
        type: String(data.type ?? message.event),
        seq,
      } as WireEvent;
    }
  }
}

/** `?bank=x` or `&bank=x` for another agent's bank; nothing for Gary's own. */
export function bankQuery(
  bank: string | null | undefined,
  lead: "?" | "&",
): string {
  return bank ? `${lead}bank=${encodeURIComponent(bank)}` : "";
}

export function memoryQuery(filter: MemoryFilter): URLSearchParams {
  const query = new URLSearchParams();
  if (filter.bank) query.set("bank", filter.bank);
  if (filter.type) query.set("type", filter.type);
  if (filter.q?.trim()) query.set("q", filter.q.trim());
  if (filter.session) query.set("session", filter.session);
  if (filter.limit) query.set("limit", String(filter.limit));
  return query;
}

function enc(value: string): string {
  return encodeURIComponent(value);
}
