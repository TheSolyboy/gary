/**
 * An orchestrator's sessions by state, as the daemon gives them for the right panel
 * (docs/design/orchestrator.md): of each orchestrator (API 40), or of Gary's one standing chat (API
 * 38 and 39, where `main` is that chat). One copy for the whole window: the page draws the panel
 * and its cards, and its live events (`orchestrator_sessions`) land in the same place as what is
 * polled.
 */

import { useEffect, useSyncExternalStore } from "react";
import { GARY_PAGE_API, ORCHESTRATORS_API, type GaryClient, type SessionSummary, type WireEvent } from "./api";
import { cacheKey, onCacheClear, watch } from "./cache";
import { countOrchestrator } from "./orchestrators";

export type MadeWork = "waiting" | "working" | "idle" | "resolved";

export interface MadeSession {
  id: string;
  title: string;
  agent: string;
  state: MadeWork;
  /** approval, question, secret, or null when it does not wait. */
  waiting_on: string | null;
  /** One line: what it waits for, does now, or answered last. */
  status: string;
  last_activity: number;
  /** Messages Gary sent that wait behind its turn. */
  queued: number;
  /** API 39: finished, not seen yet. */
  unread?: boolean;
  unread_error?: boolean;
  /** API 40: what it runs on, and who put it among the resolved (owner, orchestrator, time). */
  model?: string;
  resolved_by?: string | null;
}

/** An artifact one of its sessions made (API 40), `session` that session's id. */
export interface MadeArtifact {
  id: string;
  title: string;
  kind: string;
  session: string;
  updated_at: number;
}

export type MadePanelData = Record<MadeWork, MadeSession[]> & { artifacts: MadeArtifact[] };

export interface MadeState extends MadePanelData {
  /** The orchestrator itself, null until it is known. */
  main: SessionSummary | null;
  /** It is hidden in Settings, or this Gary is older: no page. */
  hidden: boolean;
  /** The daemon has answered at least once. */
  loaded: boolean;
}

const NONE: MadePanelData = { waiting: [], working: [], idle: [], resolved: [], artifacts: [] };
const EMPTY: MadeState = { ...NONE, main: null, hidden: false, loaded: false };
const OLD: MadeState = { ...EMPTY, hidden: true, loaded: true };

let states = new Map<string, MadeState>();
const listeners = new Set<() => void>();
/** One orchestrator's place in `states`; without an id, Gary's one chat (below API 40). */
const slot = (base: string, id?: string | null) => `${base}|${id ?? ""}`;
const publish = (key: string, next: MadeState) => {
  states.set(key, next);
  for (const listener of listeners) listener();
};
onCacheClear(() => {
  states = new Map();
  for (const listener of listeners) listener();
});

/** The panel as the daemon sent it, from an answer or an event; null when it is not one. */
export function panelOf(raw: unknown): MadePanelData | null {
  const value = raw as Partial<Record<MadeWork | "artifacts", unknown>> | null;
  if (!value || typeof value !== "object") return null;
  const rows = <T = MadeSession>(state: MadeWork | "artifacts") => (Array.isArray(value[state]) ? (value[state] as T[]) : null);
  const [waiting, working, idle] = [rows("waiting"), rows("working"), rows("idle")];
  if (!waiting || !working || !idle) return null;
  // the last two from API 40 only
  return { waiting, working, idle, resolved: rows("resolved") ?? [], artifacts: rows<MadeArtifact>("artifacts") ?? [] };
}

/** The orchestrator's watch stream: the panel in `hello`, and again when one changes. `id`: whose
 * (API 40); null for Gary's one chat. */
export function madeEvent(client: GaryClient, event: WireEvent, id: string | null = null): void {
  const panel = panelOf(event.type === "hello" ? event.sessions : event.type === "orchestrator_sessions" ? event : null);
  if (panel) show(client, id, panel, id !== null);
}

function show(client: GaryClient, id: string | null, panel: MadePanelData, loaded: boolean): void {
  const key = slot(client.base, id);
  const now = states.get(key) ?? EMPTY;
  publish(key, { ...now, ...panel, loaded: now.loaded || loaded });
  if (id === null) return;
  const { waiting, working, idle, resolved } = panel;
  countOrchestrator(client, id, {
    waiting: waiting.length,
    working: working.length,
    idle: idle.length,
    // the panel has the newest of them only
    ...(resolved.length < RESOLVED_SENT ? { resolved: resolved.length } : {}),
  });
}

/** How many resolved sessions the daemon puts in a panel, at most. */
const RESOLVED_SENT = 50;

const loading = new Map<string, { again: boolean }>();

/** Ask the daemon, once for everyone who asks at the same time. `changed`: something is different
 * now, so an answer already on its way may be old and it is asked again after it. */
async function load(client: GaryClient, id: string | null, changed = false): Promise<void> {
  const key = slot(client.base, id);
  const going = loading.get(key);
  if (going) {
    going.again ||= changed;
    return;
  }
  const mine = { again: false };
  loading.set(key, mine);
  await ask(client, id);
  loading.delete(key);
  if (mine.again) await load(client, id);
}

async function ask(client: GaryClient, id: string | null): Promise<void> {
  try {
    if (id !== null) return show(client, id, panelOf(await client.orchestratorSessions(id)) ?? NONE, true);
    const [{ sessions }, raw] = await Promise.all([client.sessions(1), client.madeSessions()]);
    const main = sessions.find((session) => session.orchestrator) ?? null; // it is first in the list
    const panel = panelOf(raw) ?? NONE;
    publish(slot(client.base), { ...panel, main, hidden: main === null, loaded: true });
  } catch {
    // keep what is known; the next round asks again
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** An orchestrator's sessions, asked for every `every` ms and when `version` changes (0: only when
 * nothing is known yet). `main`: which (API 40, nothing is asked without it); an older Gary has one. */
export function useMade(client: GaryClient, api: number, every: number, version = 0, main: string | null = null): MadeState {
  const id = api >= ORCHESTRATORS_API ? main : null;
  const has = api >= ORCHESTRATORS_API ? id !== null : api >= GARY_PAGE_API;
  const state = useSyncExternalStore(
    subscribe,
    () => (has ? (states.get(slot(client.base, id)) ?? EMPTY) : OLD),
    () => EMPTY,
  );
  useEffect(() => {
    if (!has) return;
    // a card that only looks something up does not ask again for what is known
    if (every || !states.get(slot(client.base, id))?.loaded) void load(client, id);
    const timer = every ? window.setInterval(() => void load(client, id), every) : undefined;
    // a chat was seen, renamed or deleted, or Settings changed
    const stops = [cacheKey(client, "sessions:made"), cacheKey(client, "config:made")].map((key) =>
      watch(key, () => void load(client, id, true)),
    );
    return () => {
      window.clearInterval(timer);
      for (const stop of stops) stop();
    };
  }, [client, has, id, every, version]);
  return state;
}

export const allMade = (state: MadePanelData): MadeSession[] => [
  ...state.waiting,
  ...state.working,
  ...state.idle,
  ...state.resolved,
];

/** Who put a session among the resolved, in words. */
export function resolvedText(by: string | null | undefined, name: string): string {
  if (by === "owner") return "You resolved it";
  if (by === "orchestrator") return `${name} resolved it`;
  return by === "time" ? "Resolved after a week without activity" : "Resolved";
}

/** Its page in words, under its name. */
export function madeSummary(state: Pick<MadePanelData, "waiting" | "working">): { waits: string; works: string } {
  const [waits, works] = [state.waiting.length, state.working.length];
  return {
    waits: waits ? `${waits} ${waits === 1 ? "session waits" : "sessions wait"} on you` : "",
    works: works ? `${works} working` : "",
  };
}
