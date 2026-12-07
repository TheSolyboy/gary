/**
 * How much the UI moves: the Motion setting (Settings > Appearance).
 *
 * `full` (the default) animates everything: the memory cloud turns, breathes and beats, Quiff
 * idles and works, spinners spin. `system` follows the operating system's "reduce motion"
 * (`prefers-reduced-motion`; on Windows that is "Animation effects" in Accessibility, which many
 * people have off without knowing). `reduced` stops it all: still pictures, no spinners.
 *
 * Kept per app or browser in localStorage. Every animation reads it through `useMotion()` (React)
 * or `motionOn()`; CSS reads `data-motion` on the root element, which `applyMotion()` keeps
 * current.
 *
 * Big animations have a switch of their own next to it: the large set pieces (the page wave from
 * Home's Send, what was typed flying up to the new message, Quiff's jump to it, the dots that fly
 * between the memory cloud and Quiff). Off, those are left out and everything small still moves.
 * They read `useBigMotion()` or `bigMotionOn()`, which is never true when Motion says still.
 */

import { useSyncExternalStore } from "react";

export type MotionSetting = "full" | "system" | "reduced";

export const MOTION_SETTINGS: { value: MotionSetting; label: string; hint: string }[] = [
  { value: "full", label: "Full", hint: "Everything moves" },
  { value: "system", label: "Follow system", hint: "Still when the system asks for less motion" },
  { value: "reduced", label: "Reduced", hint: "Still pictures, nothing moves" },
];

export const MOTION_KEY = "gary.motion";
/** "off" when the big animations are switched off; anything else is on. */
export const BIG_MOTION_KEY = "gary.motion.big";
const QUERY = "(prefers-reduced-motion: reduce)";

/** Whether things move, for a setting and whether the system asks for less motion. */
export function motionAllowed(setting: MotionSetting, systemReduced: boolean): boolean {
  if (setting === "reduced") return false;
  if (setting === "system") return !systemReduced;
  return true;
}

export function parseMotion(value: unknown): MotionSetting {
  return value === "system" || value === "reduced" || value === "full" ? value : "full";
}

function readSetting(): MotionSetting {
  try {
    return parseMotion(localStorage.getItem(MOTION_KEY));
  } catch {
    return "full";
  }
}

function systemReduced(): boolean {
  try {
    return window.matchMedia?.(QUERY).matches ?? false;
  } catch {
    return false;
  }
}

function readBig(): boolean {
  try {
    return localStorage.getItem(BIG_MOTION_KEY) !== "off";
  } catch {
    return true;
  }
}

let setting: MotionSetting | null = null;
let big: boolean | null = null;
const listeners = new Set<() => void>();
let watching = false;

function current(): MotionSetting {
  setting ??= readSetting();
  return setting;
}

function notify() {
  applyMotion();
  for (const listener of listeners) listener();
}

function watchSystem() {
  if (watching || typeof window === "undefined") return;
  watching = true;
  try {
    window.matchMedia?.(QUERY).addEventListener("change", notify);
  } catch {
    /* an old engine without change events: the setting still applies */
  }
  // another window or tab of the same app changed it
  window.addEventListener("storage", (event) => {
    if (event.key === MOTION_KEY) setting = parseMotion(event.newValue);
    else if (event.key === BIG_MOTION_KEY) big = event.newValue !== "off";
    else return;
    notify();
  });
}

export function getMotionSetting(): MotionSetting {
  return current();
}

export function setMotionSetting(value: MotionSetting) {
  setting = value;
  try {
    localStorage.setItem(MOTION_KEY, value);
  } catch {
    /* not kept; it applies until the window closes */
  }
  notify();
}

/** Whether things move right now. */
export function motionOn(): boolean {
  return motionAllowed(current(), systemReduced());
}

/** Mark the root element so CSS animations follow the setting. Called at start and on change. */
export function applyMotion() {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.motion = motionOn() ? "full" : "reduced";
}

function subscribe(listener: () => void) {
  watchSystem();
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The setting, and a way to change it. */
export function useMotionSetting(): [MotionSetting, (value: MotionSetting) => void] {
  const value = useSyncExternalStore(subscribe, current, () => "full" as MotionSetting);
  return [value, setMotionSetting];
}

/** True when things may move (the setting, and the system when it is followed). */
export function useMotion(): boolean {
  return useSyncExternalStore(subscribe, motionOn, () => true);
}

// --- big animations ----------------------------------------------------------------------------

function currentBig(): boolean {
  big ??= readBig();
  return big;
}

/** The Big animations switch as it is set (whatever Motion says). */
export function getBigMotionSetting(): boolean {
  return currentBig();
}

export function setBigMotionSetting(on: boolean) {
  big = on;
  try {
    localStorage.setItem(BIG_MOTION_KEY, on ? "on" : "off");
  } catch {
    /* not kept; it applies until the window closes */
  }
  notify();
}

/** Whether the big animations play right now: the switch is on, and things move at all. */
export function bigMotionOn(): boolean {
  return currentBig() && motionOn();
}

/** The switch, and a way to change it. */
export function useBigMotionSetting(): [boolean, (on: boolean) => void] {
  const value = useSyncExternalStore(subscribe, currentBig, () => true);
  return [value, setBigMotionSetting];
}

/** True when the big animations may play (the switch, and Motion). */
export function useBigMotion(): boolean {
  return useSyncExternalStore(subscribe, bigMotionOn, () => true);
}

/** For tests: forget the cached settings so the next read goes to storage. */
export function resetMotionForTests() {
  setting = null;
  big = null;
}
