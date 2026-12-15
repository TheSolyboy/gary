/**
 * Where compaction starts, as the context meter sets it: the pure rules behind pressing, dragging
 * and the arrow keys on the meter, and what is said when a chat is already past the mark.
 * The threshold is a share of the model's window (`[compression] threshold`, 0 to 1); the meter
 * works in whole percent.
 */

import type { WireEvent } from "./api";

/** From this API level the daemon says which sessions are compacting and takes the threshold. */
export const COMPACT_API = 32;
/** What the daemon allows when it does not say (`compression.min` and `max` in /v1/config). */
export const THRESHOLD_MIN = 0.2;
export const THRESHOLD_MAX = 0.9;

export interface Compression {
  enabled: boolean;
  /** Share of the window, 0 to 1. */
  threshold: number;
  min: number;
  max: number;
}

/** A level in whole percent, held between the bounds (percent, whole numbers). */
export function clampPercent(percent: number, min: number, max: number): number {
  const lo = Math.ceil(min * 100 - 1e-9);
  const hi = Math.floor(max * 100 + 1e-9);
  if (!Number.isFinite(percent)) return lo;
  return Math.min(hi, Math.max(lo, Math.round(percent)));
}

/** The percent under a pointer: `x` pixels from the meter's left edge, `width` pixels wide. */
export function percentAt(x: number, width: number, min: number, max: number): number {
  if (!(width > 0)) return clampPercent(NaN, min, max);
  return clampPercent((x / width) * 100, min, max);
}

/** One key press on the meter: arrows by one point, Page Up and Down and Shift by ten, Home and
 * End to the ends. Null for a key the meter does not use. */
export function keyPercent(
  key: string,
  shift: boolean,
  current: number,
  min: number,
  max: number,
): number | null {
  const big = shift ? 10 : 1;
  let next: number;
  switch (key) {
    case "ArrowRight":
    case "ArrowUp":
      next = current + big;
      break;
    case "ArrowLeft":
    case "ArrowDown":
      next = current - big;
      break;
    case "PageUp":
      next = current + 10;
      break;
    case "PageDown":
      next = current - 10;
      break;
    case "Home":
      next = min * 100;
      break;
    case "End":
      next = max * 100;
      break;
    default:
      return null;
  }
  return clampPercent(next, min, max);
}

/** The share to send to the daemon for a level in whole percent. */
export const shareOf = (percent: number): number => Math.round(percent) / 100;

/**
 * What the meter says about a chat that uses more than the mark. `due` is the daemon's own
 * answer (the next message compacts it); with an older daemon, or while a mark is being dragged,
 * it is whether the chat's size is past the mark.
 */
export function overTheMark(
  tokens: number | null,
  size: number,
  mark: number,
  due: boolean | undefined,
): boolean {
  if (due !== undefined) return due;
  return !!tokens && size > 0 && tokens >= mark;
}

/** Whether a chat is being compacted, after one of its watch events (hello, compaction_started
 * and compaction_ended); anything else leaves it as it was. */
export function compactingAfter(now: boolean, event: WireEvent): boolean {
  if (event.type === "hello") return event.compacting === true;
  if (event.type === "compaction_started") return true;
  if (event.type === "compaction_ended") return false;
  return now;
}
