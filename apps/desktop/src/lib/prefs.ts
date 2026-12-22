/**
 * Small choices kept in this app or browser (localStorage), read by React through
 * `usePref`. The Motion setting has its own module (motion.ts) because CSS reads it too.
 */

import { useSyncExternalStore } from "react";

export interface Prefs {
  /** Tool groups in a transcript start open instead of folded. */
  toolsOpen: boolean;
  /** The rail is wide, with a label beside each icon. */
  railOpen: boolean;
  /** The artifact panel's share of the chat's width (lib/artifacts.ts PANEL). */
  artifactShare: number;
  /** Voice mode's visualizer (lib/visualizers.ts). */
  visualizer: string;
  /** Voice mode: talking over Gary stops him (off: only a tap, Space or Esc do). */
  bargeIn: boolean;
  /** Where Home's composer sends: an orchestrator (with its name, to show before the list is
   * there), or null for a new chat. */
  homeTo: { id: string; name: string } | null;
}

const DEFAULTS: Prefs = { toolsOpen: false, railOpen: false, artifactShare: 0.45, visualizer: "ember", bargeIn: false, homeTo: null };
const KEY = "gary.prefs";

let cached: Prefs | null = null;
const listeners = new Set<() => void>();

function read(): Prefs {
  if (cached) return cached;
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Prefs>;
    cached = { ...DEFAULTS, ...(raw && typeof raw === "object" ? raw : {}) };
  } catch {
    cached = { ...DEFAULTS };
  }
  return cached;
}

export function getPref<K extends keyof Prefs>(key: K): Prefs[K] {
  return read()[key];
}

export function setPref<K extends keyof Prefs>(key: K, value: Prefs[K]) {
  cached = { ...read(), [key]: value };
  try {
    localStorage.setItem(KEY, JSON.stringify(cached));
  } catch {
    /* kept until the window closes */
  }
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function usePref<K extends keyof Prefs>(key: K): [Prefs[K], (value: Prefs[K]) => void] {
  const value = useSyncExternalStore(subscribe, () => read()[key], () => DEFAULTS[key]);
  return [value, (next) => setPref(key, next)];
}

export function resetPrefsForTests() {
  cached = null;
}
