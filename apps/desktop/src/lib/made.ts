/**
 * Gary's own chat (the orchestrator) and the sessions he made, by state, as the daemon gives them
 * for the right panel (docs/design/orchestrator.md, API 38). One copy for the whole window: the
 * rail counts those that wait on the owner, his page draws the panel and its cards, and the page's
 * live events (`orchestrator_sessions`) land in the same place as what is polled.
 */

import { useEffect, useSyncExternalStore } from "react";
import { GARY_PAGE_API, type GaryClient, type SessionSummary, type WireEvent } from "./api";
import { cacheKey, onCacheClear, watch } from "./cache";

export type MadeWork = "waiting" | "working" | "idle";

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
}

export type MadePanelData = Record<MadeWork, MadeSession[]>;

export interface MadeState extends MadePanelData {
  /** The orchestrator itself, null until it is known. */
  main: SessionSummary | null;
  /** It is hidden in Settings, or this Gary is older: no page. */
  hidden: boolean;
  /** The daemon has answered at least once. */
  loaded: boolean;
}

const EMPTY: MadeState = { waiting: [], working: [], idle: [], main: null, hidden: false, loaded: false };
const OLD: MadeState = { ...EMPTY, hidden: true, loaded: true };

let states = new Map<string, MadeState>();
const listeners = new Set<() => void>();
const publish = (base: string, next: MadeState) => {
  states.set(base, next);
  for (const listener of listeners) listener();
};
onCacheClear(() => {
  states = new Map();
  for (const listener of listeners) listener();
});

/** The panel as the daemon sent it, from an answer or an event; null when it is not one. */
export function panelOf(raw: unknown): MadePanelData | null {
  const value = raw as Partial<Record<MadeWork, unknown>> | null;
  if (!value || typeof value !== "object") return null;
  const rows = (state: MadeWork) => (Array.isArray(value[state]) ? (value[state] as MadeSession[]) : null);
  const [waiting, working, idle] = [rows("waiting"), rows("working"), rows("idle")];
  return waiting && working && idle ? { waiting, working, idle } : null;
}

/** The orchestrator's watch stream: the panel in `hello`, and again when one changes. */
export function madeEvent(client: GaryClient, event: WireEvent): void {
  const panel = panelOf(event.type === "hello" ? event.sessions : event.type === "orchestrator_sessions" ? event : null);
  if (panel) publish(client.base, { ...(states.get(client.base) ?? EMPTY), ...panel });
}

const loading = new Map<string, { again: boolean }>();

/** Ask the daemon, once for everyone who asks at the same time. `changed`: something is different
 * now, so an answer already on its way may be old and it is asked again after it. */
async function load(client: GaryClient, changed = false): Promise<void> {
  const going = loading.get(client.base);
  if (going) {
    going.again ||= changed;
    return;
  }
  const mine = { again: false };
  loading.set(client.base, mine);
  await ask(client);
  loading.delete(client.base);
  if (mine.again) await load(client);
}

async function ask(client: GaryClient): Promise<void> {
  try {
    const [{ sessions }, raw] = await Promise.all([client.sessions(1), client.madeSessions()]);
    const main = sessions.find((session) => session.orchestrator) ?? null; // it is first in the list
    const panel = panelOf(raw) ?? { waiting: [], working: [], idle: [] };
    publish(client.base, { ...panel, main, hidden: main === null, loaded: true });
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

/** His chat and his sessions, asked for every `every` ms and when `version` changes (0: only when
 * nothing is known yet). */
export function useMade(client: GaryClient, api: number, every: number, version = 0): MadeState {
  const has = api >= GARY_PAGE_API;
  const state = useSyncExternalStore(
    subscribe,
    () => (has ? (states.get(client.base) ?? EMPTY) : OLD),
    () => EMPTY,
  );
  useEffect(() => {
    if (!has) return;
    // a card that only looks something up does not ask again for what is known
    if (every || !states.get(client.base)?.loaded) void load(client);
    const timer = every ? window.setInterval(() => void load(client), every) : undefined;
    // a chat was seen, renamed or deleted, or Settings changed
    const stops = [cacheKey(client, "sessions:made"), cacheKey(client, "config:made")].map((key) =>
      watch(key, () => void load(client, true)),
    );
    return () => {
      window.clearInterval(timer);
      for (const stop of stops) stop();
    };
  }, [client, has, every, version]);
  return state;
}

export const allMade = (state: MadePanelData): MadeSession[] => [...state.waiting, ...state.working, ...state.idle];

/** Gary's own page in words, under his name. */
export function madeSummary(state: MadePanelData): { waits: string; works: string } {
  const [waits, works] = [state.waiting.length, state.working.length];
  return {
    waits: waits ? `${waits} ${waits === 1 ? "session waits" : "sessions wait"} on you` : "",
    works: works ? `${works} working` : "",
  };
}
