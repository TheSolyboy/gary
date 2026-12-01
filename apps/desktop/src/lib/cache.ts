/**
 * What the screens last loaded from Gary, so Home, Settings, Memory, the session list and Jobs
 * open with their data at once and refresh it in the background (stale-while-revalidate).
 *
 * Entries live in a map for as long as the app runs, keyed by the daemon (its URL) and a name
 * (`usage:31`, `config`, `memory:graph:<bank>:...`). Small answers that hold no secrets
 * (sessions, usage, config, agents, banks, memory stats, jobs) are also written to localStorage,
 * so a cold start or a page reload paints at once; the memory graph is MBs and stays in memory
 * only. The storage keys carry a version, and entries from another version are dropped when the
 * app starts. Everything is cleared on disconnect, a switch of daemon and web sign-out.
 *
 * Nothing here touches React; `useCached` in hooks.ts is the hook on top.
 */

/** Bump when the shape of a cached answer changes: older entries are then dropped. */
export const CACHE_VERSION = 1;
const ROOT = "gary.cache.";
const PREFIX = `${ROOT}v${CACHE_VERSION}|`;
/** Answers bigger than this (characters of JSON) are never written to storage. */
const MAX_STORED = 300_000;

interface Entry {
  data: unknown;
  at: number;
  group?: string;
}

export interface PutOptions {
  /** Also write it to localStorage (small answers without secrets only). */
  persist?: boolean;
  /** Keep at most `max` entries of this group in memory, the newest (for the graphs). */
  group?: string;
  max?: number;
}

type KeyValueStore = Pick<Storage, "getItem" | "setItem" | "removeItem" | "key" | "length">;

const entries = new Map<string, Entry>();
const resets = new Set<() => void>();
const watchers = new Map<string, Set<() => void>>();
let store: KeyValueStore | null = (() => {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
})();

/** The storage to persist in (tests pass their own; null turns persisting off). */
export function setCacheStorage(next: KeyValueStore | null) {
  store = next;
}

function storedKeys(): string[] {
  if (!store) return [];
  const out: string[] = [];
  for (let i = 0; i < store.length; i++) {
    const key = store.key(i);
    if (key) out.push(key);
  }
  return out;
}

/** Drop what an older (or newer) version of the app stored. Runs when the app starts. */
export function dropOtherVersions() {
  for (const key of storedKeys()) {
    if (key.startsWith(ROOT) && !key.startsWith(PREFIX)) store?.removeItem(key);
  }
}
dropOtherVersions();

/** The cache key for `name` on the daemon a client talks to. */
export function cacheKey(client: { base: string }, name: string): string {
  return `${client.base}|${name}`;
}

/** What was last loaded for `key`, from memory or storage, or undefined. */
export function peek<T>(key: string): T | undefined {
  const hit = entries.get(key);
  if (hit) return hit.data as T;
  if (!store) return undefined;
  try {
    const raw = store.getItem(PREFIX + key);
    if (raw === null) return undefined;
    const { data, at } = JSON.parse(raw) as { data: T; at: number };
    entries.set(key, { data, at });
    return data;
  } catch {
    return undefined;
  }
}

/** Remember `data` for `key`. */
export function put(key: string, data: unknown, options: PutOptions = {}) {
  entries.delete(key); // to the end: the map's order is the age order
  entries.set(key, { data, at: Date.now(), group: options.group });
  if (options.group && options.max) {
    const same = [...entries].filter(([, entry]) => entry.group === options.group);
    for (const [old] of same.slice(0, Math.max(0, same.length - options.max))) entries.delete(old);
  }
  if (!options.persist || !store) return;
  try {
    const raw = JSON.stringify({ data, at: Date.now() });
    if (raw.length <= MAX_STORED) store.setItem(PREFIX + key, raw);
    else store.removeItem(PREFIX + key);
  } catch {
    // storage full or not allowed: memory is enough
  }
}

/** Change every cached value whose key starts with `prefix` (e.g. an edited memory in the
 * graphs of its bank). `change` returns the new value, or undefined to drop the entry. */
export function update<T>(prefix: string, change: (data: T, key: string) => T | undefined) {
  for (const [key, entry] of [...entries]) {
    if (!key.startsWith(prefix)) continue;
    const next = change(entry.data as T, key);
    if (next === undefined) entries.delete(key);
    else entry.data = next;
  }
}

/**
 * Forget everything whose key starts with `prefix`, after a change of Gary's own data (a
 * Settings save, a pinned or deleted session, an edited memory), and tell the screens showing
 * it to load it again. With `refetch: false` the screens are not told (they already show the
 * change themselves), the next one to open loads afresh.
 */
export function invalidate(prefix: string, options: { refetch?: boolean } = {}) {
  for (const key of [...entries.keys()]) if (key.startsWith(prefix)) entries.delete(key);
  for (const key of storedKeys()) {
    if (key.startsWith(PREFIX + prefix)) store?.removeItem(key);
  }
  if (options.refetch === false) return;
  for (const [key, fns] of [...watchers]) {
    if (key.startsWith(prefix)) for (const fn of [...fns]) fn();
  }
}

/** Forget everything, in memory and stored: disconnect, another daemon, web sign-out. */
export function clearCache() {
  entries.clear();
  for (const key of storedKeys()) if (key.startsWith(ROOT)) store?.removeItem(key);
  for (const reset of [...resets]) reset();
}

/** Run `reset` whenever the cache is cleared (lists kept elsewhere, like the agents). */
export function onCacheClear(reset: () => void): () => void {
  resets.add(reset);
  return () => resets.delete(reset);
}

/** Be told when `key` is invalidated. Returns the way to stop. */
export function watch(key: string, fn: () => void): () => void {
  let set = watchers.get(key);
  if (!set) watchers.set(key, (set = new Set()));
  set.add(fn);
  return () => {
    set.delete(fn);
    if (!set.size) watchers.delete(key);
  };
}

/** How many entries are in memory (for tests). */
export function cachedCount(): number {
  return entries.size;
}
