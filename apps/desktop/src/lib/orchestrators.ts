/**
 * The orchestrators (docs/design/orchestrator.md, API 40): as many as the owner wants, each with
 * its settings and its own sessions. One copy of the list for the whole window, as for one's
 * sessions (lib/made.ts): the rail counts what waits, the Orchestrators screen and Home's
 * composer list them.
 */

import { useEffect, useSyncExternalStore } from "react";
import { ORCHESTRATORS_API, type GaryClient, type Orchestrator, type SessionSummary } from "./api";
import { cacheKey, invalidate, onCacheClear, watch } from "./cache";
import { markOf, type Mark } from "./marks";

export interface OrchestratorsState {
  /** Those in use, the last active first. */
  list: Orchestrator[];
  archived: Orchestrator[];
  /** The feature is off in Settings, or this Gary is older. */
  off: boolean;
  /** The daemon has answered at least once. */
  loaded: boolean;
  /** Why it could not be read, until it can. */
  error: string | null;
}

const EMPTY: OrchestratorsState = { list: [], archived: [], off: false, loaded: false, error: null };
const OLD: OrchestratorsState = { ...EMPTY, off: true, loaded: true };

let states = new Map<string, OrchestratorsState>();
const listeners = new Set<() => void>();
const publish = (base: string, next: OrchestratorsState) => {
  states.set(base, next);
  for (const listener of listeners) listener();
};
onCacheClear(() => {
  states = new Map();
  for (const listener of listeners) listener();
});

const loading = new Map<string, { again: boolean; done: Promise<void> }>();

/** Ask the daemon, once for everyone who asks at the same time; `changed`: what is on its way may
 * be old by now, so it is asked again after it. */
export function loadOrchestrators(client: GaryClient, changed = false): Promise<void> {
  const going = loading.get(client.base);
  if (going) {
    going.again ||= changed;
    return going.done;
  }
  const mine = { again: false, done: Promise.resolve() };
  mine.done = (async () => {
    do {
      mine.again = false;
      await ask(client);
    } while (mine.again);
    loading.delete(client.base);
  })();
  loading.set(client.base, mine);
  return mine.done;
}

async function ask(client: GaryClient): Promise<void> {
  try {
    const { orchestrators } = await client.orchestrators();
    // none, or none because the feature is off: only the settings say which
    const off = orchestrators.length === 0 && (await client.config()).orchestrator?.enabled === false;
    publish(client.base, {
      list: orchestrators.filter((one) => !one.archived),
      archived: orchestrators.filter((one) => one.archived),
      off,
      loaded: true,
      error: null,
    });
  } catch (error) {
    // what is known stays; the next round asks again
    publish(client.base, { ...orchestratorsNow(client), error: (error as Error).message });
  }
}

export const orchestratorsNow = (client: { base: string }): OrchestratorsState => states.get(client.base) ?? EMPTY;

/** One was changed or made here: shown at once, before the list is asked for again. */
export function putOrchestrator(client: GaryClient, one: Orchestrator): void {
  const now = orchestratorsNow(client);
  const others = [...now.list, ...now.archived].filter((other) => other.id !== one.id);
  const all = [...others, one].sort((a, b) => b.last_activity - a.last_activity);
  publish(client.base, {
    ...now,
    list: all.filter((other) => !other.archived),
    archived: all.filter((other) => other.archived),
    loaded: true,
  });
  invalidate(cacheKey(client, "sessions"));
}

export function dropOrchestrator(client: GaryClient, id: string): void {
  const now = orchestratorsNow(client);
  const rest = (list: Orchestrator[]) => list.filter((one) => one.id !== id);
  publish(client.base, { ...now, list: rest(now.list), archived: rest(now.archived) });
  invalidate(cacheKey(client, "sessions"));
}

/** Its panel said how many sessions it has in each state: the list and the rail say the same. */
export function countOrchestrator(client: { base: string }, id: string, news: Partial<Orchestrator["counts"]>): void {
  const now = orchestratorsNow(client);
  const old = now.list.find((one) => one.id === id)?.counts;
  if (!old) return;
  const counts = { ...old, ...news };
  if ((Object.keys(counts) as (keyof typeof counts)[]).every((key) => counts[key] === old[key])) return;
  publish(client.base, { ...now, list: now.list.map((one) => (one.id === id ? { ...one, counts } : one)) });
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The list, asked for every `every` ms and when `version` changes (0: only when nothing is known
 * yet). */
export function useOrchestrators(client: GaryClient, api: number, every: number, version = 0): OrchestratorsState {
  const has = api >= ORCHESTRATORS_API;
  const state = useSyncExternalStore(
    subscribe,
    () => (has ? orchestratorsNow(client) : OLD),
    () => EMPTY,
  );
  useEffect(() => {
    if (!has) return;
    if (every || !orchestratorsNow(client).loaded) void loadOrchestrators(client);
    const timer = every ? window.setInterval(() => void loadOrchestrators(client), every) : undefined;
    // a chat was seen, renamed or deleted, or Settings changed
    const stops = [cacheKey(client, "sessions:orchestrators"), cacheKey(client, "config:orchestrators")].map((key) =>
      watch(key, () => void loadOrchestrators(client, true)),
    );
    return () => {
      window.clearInterval(timer);
      for (const stop of stops) stop();
    };
  }, [client, has, every, version]);
  return state;
}

/** Where Home sends: the one chosen in its composer, or null for a new chat (also when the chosen one
 * is gone). Until the list has come, the choice as it was kept. */
export const homeDestination = (
  state: OrchestratorsState,
  chosen: { id: string; name: string } | null,
): { id: string; name: string } | null =>
  chosen && state.loaded ? (state.list.find((one) => one.id === chosen.id) ?? null) : chosen;

/** How many of their sessions wait on the owner, in all. */
export const waitingIn = (list: Orchestrator[]): number => list.reduce((sum, one) => sum + one.counts.waiting, 0);

/** The mark of its row: its own conversation's, or that its sessions work. */
export const orchestratorMark = (one: Orchestrator, seen: boolean): Mark =>
  markOf({ ...one, running: one.running || one.counts.working > 0 }, seen);

export const sessionsOf = ({ counts }: Orchestrator): number =>
  counts.waiting + counts.working + counts.idle + counts.resolved;

/** Not a chat of the owner's own: an orchestrator, or a session one made. They are in no list of
 * chats (one the app kept from before an upgrade may still have them). */
export const ofOrchestrator = (session: Pick<SessionSummary, "orchestrator" | "orchestrator_ref" | "made_by">): boolean =>
  Boolean(session.orchestrator || session.orchestrator_ref || session.made_by === "orchestrator");

const LAST = "gary.lastOrchestrator";

/** The one opened last on this device, for `#/orchestrators` without a name. */
export function rememberOrchestrator(id: string): void {
  try {
    localStorage.setItem(LAST, id);
  } catch {
    /* storage can be off; the last active one opens then */
  }
}

export function lastOrchestrator(list: Orchestrator[]): Orchestrator | null {
  let id: string | null = null;
  try {
    id = localStorage.getItem(LAST);
  } catch {
    /* as above */
  }
  return list.find((one) => one.id === id) ?? list[0] ?? null;
}
