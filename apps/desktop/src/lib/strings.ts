/** Text the app shows that is shared with Gary's core, and small formatting helpers. */

import type { JobPlace } from "./api";

/** The prefix gary/store.py puts on a compaction summary stored as a user message. */
/** What a note from Gary about a background process starts with (gary/processes.py). */
export const NOTE_PREFIX = "[Gary note] ";
/** The first line of a job run's message in its chat (gary/jobs/runner.py NOTE_PREFIX). */
export const JOB_PREFIX = "[Gary job] ";
/** How the memories recall added to a message begin (RECALL_HEADER in gary/memory/manager.py). */
export const RECALL_PREFIX = "[Memories from earlier sessions";

export const SUMMARY_PREFIX =
  "[Context compaction] Earlier turns of this conversation were summarized to save space. " +
  "The summary below is a record of what happened, not a new request. The full original " +
  "history is still stored and searchable.\n\n";

/** 950, 12 k, 1.4 M: short enough for a chip. */
export function compactNumber(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)} M`;
  if (value >= 10_000) return `${Math.round(value / 1000)} k`;
  if (value >= 1_000) return `${(value / 1000).toFixed(1)} k`;
  return String(value);
}

/** 0.4s, 12s, 4m 12s, 2h 5m. */
export function duration(seconds: number): string {
  if (seconds > 0 && seconds < 0.1) return "<0.1s";
  if (seconds < 10) return `${seconds.toFixed(1)}s`;
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, "0")}s`;
  const h = Math.floor(m / 60);
  if (h < 48) return `${h}h ${m % 60}m`;
  return `${Math.floor(h / 24)}d ${h % 24}h`;
}

/** now, 5m, 2h, yesterday, Mon, 14 Nov: how long ago, from unix seconds. */
export function ago(timestamp: number, now = Date.now()): string {
  const seconds = Math.max(0, now / 1000 - timestamp);
  if (seconds < 60) return "now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`;
  const then = new Date(timestamp * 1000);
  if (seconds < 2 * 86400) return "yesterday";
  if (seconds < 7 * 86400)
    return then.toLocaleDateString("en-GB", { weekday: "short" });
  return then.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

/** When something will happen, from unix seconds: in 5m, in 3h, Tue 07:00. */
export function until(timestamp: number, now = Date.now()): string {
  const seconds = timestamp - now / 1000;
  if (seconds <= 60) return "now";
  if (seconds < 3600) return `in ${Math.round(seconds / 60)}m`;
  if (seconds < 12 * 3600) return `in ${Math.round(seconds / 3600)}h`;
  const then = new Date(timestamp * 1000);
  const day = then.toLocaleDateString("en-GB", { weekday: "short" });
  const time = then.toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
  });
  return `${day} ${time}`;
}

/** claude/claude-haiku-5-5 -> Haiku 5.5; anything else keeps its own name. */
export function modelLabel(spec: string): string {
  const name = spec.split("/").pop() ?? spec;
  const claude = /^claude-([a-z]+)-(\d+)(?:-(\d+))?/.exec(name);
  if (claude) {
    const family = claude[1][0].toUpperCase() + claude[1].slice(1);
    return `${family} ${claude[2]}${claude[3] ? `.${claude[3]}` : ""}`;
  }
  return name;
}

const PROVIDERS: Record<string, string> = { openai: "OpenAI", openrouter: "OpenRouter", chatgpt: "ChatGPT", xai: "xAI" };
const PAID: Record<string, string> = { subscription: "Subscription", key: "API key", none: "No API key", missing: "Not set up" };

/** A provider as people read it, with how it is paid for as /v1/models says: "Claude ·
 * Subscription", "Anthropic · API key". An access that is not known is left out, never guessed. */
export function providerLabel(name: string, access?: string): string {
  const shown = PROVIDERS[name] ?? name.slice(0, 1).toUpperCase() + name.slice(1);
  const paid = access ? PAID[access] : undefined;
  return paid ? `${shown} · ${paid}` : shown;
}

export function greeting(date = new Date()): {
  hello: string;
  headline: [string, string];
} {
  const hour = date.getHours();
  if (hour < 5)
    return { hello: "Up late", headline: ["What should we fix", "tonight?"] };
  if (hour < 12)
    return {
      hello: "Good morning",
      headline: ["What should we fix", "this morning?"],
    };
  if (hour < 18)
    return {
      hello: "Good afternoon",
      headline: ["What should we fix", "today?"],
    };
  return {
    hello: "Good evening",
    headline: ["What should we fix", "tonight?"],
  };
}

/** The recall row, worded like the terminal's (gary/strings.py recall.*). */
export function recallText(
  outcome: string,
  results: number,
  ms: number,
  score?: number | null,
): string {
  if (outcome === "skipped")
    return `memory skipped (${typeof score === "number" ? score.toFixed(2) : "?"})`;
  if (outcome === "timeout")
    return `memory came too late · ${ms} ms, answered without it`;
  if (outcome === "down") return "memory is not running, answered without it";
  if (outcome === "error") return "memory recall failed, answered without it";
  // a stored session does not keep how long recall took (ms < 0)
  const took = ms >= 0 ? ` · ${ms} ms` : "";
  if (results === 0) return `no memories matched${took}`;
  if (results === 1) return `recalled 1 memory${took}`;
  return `recalled ${results} memories${took}`;
}

/** A short title for a session; job runs are stored as "Jobb: name". */
export function sessionTitle(title: string, id: string): string {
  const clean = title.replace(/^Jobb: /, "").trim();
  return clean || `Session ${id.slice(-4)}`;
}

/** A job's chat: in the Inbox (API 17, `job` set), or an older run titled "Jobb: ...". */
export function isJobSession(title: string, job?: string | null): boolean {
  return Boolean(job) || title.startsWith("Jobb: ");
}

/** The session lists' two parts: chats, and the Inbox (job chats a run delivered into, the
 * newest delivery first). Old job runs from before the Inbox (titled "Jobb: ...") stay chats. */
export function splitInbox<T extends { job?: string | null; delivered_at?: number | null; updated_at: number }>(
  sessions: T[],
): { chats: T[]; inbox: T[] } {
  const inbox = sessions
    .filter((session) => session.job)
    .sort((a, b) => (b.delivered_at ?? b.updated_at) - (a.delivered_at ?? a.updated_at));
  return { chats: sessions.filter((session) => !session.job), inbox };
}

/** The sessions Gary made (API 38) apart from the owner's own: a group of their own, the last
 * active first. */
export function splitMade<T extends { made_by?: string; updated_at: number }>(
  sessions: T[],
): { own: T[]; made: T[] } {
  const made = sessions.filter((session) => session.made_by === "orchestrator");
  return {
    own: sessions.filter((session) => session.made_by !== "orchestrator"),
    made: made.sort((a, b) => b.updated_at - a.updated_at),
  };
}

/** The orchestrator (API 37) apart from the other sessions: it stands over every group. */
export function splitMain<T extends { orchestrator?: boolean }>(sessions: T[]): { main: T | null; rest: T[] } {
  const main = sessions.find((session) => session.orchestrator) ?? null;
  return { main, rest: main ? sessions.filter((session) => session !== main) : sessions };
}

/** Where a job's results go, said on its card; `to`: which orchestrator (API 40) or session (44). */
export function deliveryText(deliver?: string, to?: Pick<JobPlace, "name" | "gone" | "orchestrator"> | null): string {
  if (deliver === "silent") return "kept on the job (failures to the Inbox)";
  if (deliver === "session") {
    if (!to?.gone) return to?.name ?? "a session";
    return `${to.orchestrator?.name ?? "the Inbox"}, since the session "${to.name}" was deleted`;
  }
  return deliver === "main" ? (to?.name ?? "the orchestrator") : "the Inbox";
}

/** The same in a word or two, for the list of jobs. */
export function deliveryShort(deliver?: string, to?: Pick<JobPlace, "name" | "gone"> | null): string {
  if (deliver === "silent") return "nowhere";
  if (deliver === "session") return `${to?.name ?? "a session"}${to?.gone ? " (deleted)" : ""}`;
  return deliver === "main" ? (to?.name ?? "the orchestrator") : "Inbox";
}

/** How many Inbox rows show before "N more". */
export const INBOX_SHOWN = 5;

/** An agent's own tool settings in one short phrase for its Settings row, and the full list
 * for the tooltip (API 18). Empty for an agent with every tool and none of its own. */
export function agentToolsNote(agent: {
  tools?: string[] | null;
  local_tools?: { name: string; kind: string; target: string }[];
}): { short: string; full: string } {
  const own = agent.local_tools ?? [];
  const parts: string[] = [];
  const full: string[] = [];
  if (agent.tools) {
    parts.push(agent.tools.length ? `only ${agent.tools.length} tools` : "no tools");
    full.push(`Only: ${agent.tools.join(", ") || "none"}`);
  }
  if (own.length) {
    parts.push(`${own.length} of its own`);
    full.push(`Its own: ${own.map((tool) => `${tool.name} (${tool.target})`).join(", ")}`);
  }
  return { short: parts.join(" + "), full: full.join("\n") };
}

export function homePath(path: string): string {
  return path.replace(/^\/home\/[^/]+/, "~").replace(/^\/Users\/[^/]+/, "~");
}

/** When a window starts over, said the short way: "in 2 h 5 min", or a weekday and a time. */
export function resetsIn(iso: string | null, now = Date.now()): string {
  if (!iso) return "";
  const at = Date.parse(iso);
  if (Number.isNaN(at) || at <= now) return "";
  const minutes = Math.round((at - now) / 60_000);
  if (minutes < 60) return `resets in ${minutes} min`;
  if (minutes < 24 * 60) {
    const h = Math.floor(minutes / 60);
    const m = minutes % 60;
    return `resets in ${h} h${m ? ` ${m} min` : ""}`;
  }
  const d = new Date(at);
  const day = d.toLocaleDateString("en-GB", { weekday: "short" });
  const time = d.toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
  });
  return `resets ${day} ${time}`;
}

/** The groups of a session list by when it was last used, as Hermes Desktop shows them. */
export type SessionGroup =
  | "Pinned"
  | "Today"
  | "Yesterday"
  | "Earlier this week"
  | "Last week"
  | "Earlier this month"
  | "Older";

/** Which group a time (unix seconds) falls in, in local time. Weeks start on Monday. */
export function sessionGroup(
  timestamp: number,
  now = Date.now(),
): SessionGroup {
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  const day = 86_400_000;
  const startToday = today.getTime();
  const week = new Date(
    startToday - ((today.getDay() + 6) % 7) * day,
  ).getTime(); // Monday 00:00
  const month = new Date(today.getFullYear(), today.getMonth(), 1).getTime();
  const at = timestamp * 1000;
  if (at >= startToday) return "Today";
  if (at >= startToday - day) return "Yesterday";
  if (at >= week) return "Earlier this week";
  if (at >= week - 7 * day) return "Last week";
  if (at >= month) return "Earlier this month";
  return "Older";
}

/** Sessions cut into runs of one group each: the pinned ones first in one group (in the order
 * they come, which is the order they were pinned), then the rest by time, newest first. */
export function groupSessions<T extends { updated_at: number; pinned?: boolean }>(
  sessions: T[],
  now = Date.now(),
): { group: SessionGroup; sessions: T[] }[] {
  const runs: { group: SessionGroup; sessions: T[] }[] = [];
  const pinned = sessions.filter((session) => session.pinned);
  if (pinned.length) runs.push({ group: "Pinned", sessions: pinned });
  const rest = sessions
    .filter((session) => !session.pinned)
    .sort((a, b) => b.updated_at - a.updated_at);
  for (const session of rest) {
    const group = sessionGroup(session.updated_at, now);
    const last = runs[runs.length - 1];
    if (last && last.group === group) last.sessions.push(session);
    else runs.push({ group, sessions: [session] });
  }
  return runs;
}
