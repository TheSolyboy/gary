/**
 * The numbers behind Home's Memory section: shares of a whole for the stacked bars, the
 * buckets of the "saved over time" chart as stacked dot columns, and where a memory document
 * leads. Pure functions, tested in homeMemory.test.ts.
 */

import type { MemoryBucket, MemoryDocument } from "./api";
import type { Route } from "./context";

export const KIND_ORDER = ["world", "experience", "observation"] as const;
export type KindKey = (typeof KIND_ORDER)[number];
export const LINK_ORDER = ["semantic", "temporal", "entity", "causal"] as const;

export interface Part {
  key: string;
  count: number;
  /** 0 to 1 of the whole. */
  share: number;
  /** Whole percent; the parts that are not 0 add up to 100. */
  percent: number;
}

/**
 * Every key's count and share of the whole, in the order given. Percents are rounded so that
 * they add up to 100 (largest remainder), and a part that is there never shows as 0 %.
 */
export function parts(counts: Record<string, number> | undefined, order: readonly string[]): {
  total: number;
  parts: Part[];
} {
  const values = order.map((key) => Math.max(0, Math.round(counts?.[key] ?? 0)));
  const total = values.reduce((a, b) => a + b, 0);
  if (total === 0) {
    return { total, parts: order.map((key) => ({ key, count: 0, share: 0, percent: 0 })) };
  }
  const exact = values.map((v) => (v / total) * 100);
  const percent = exact.map((p, i) => (values[i] > 0 ? Math.max(1, Math.floor(p)) : 0));
  let left = 100 - percent.reduce((a, b) => a + b, 0);
  const byRemainder = exact
    .map((p, i) => ({ i, rest: p - Math.floor(p) }))
    .filter(({ i }) => values[i] > 0)
    .sort((a, b) => b.rest - a.rest);
  for (let k = 0; left > 0 && byRemainder.length; k++, left--) {
    percent[byRemainder[k % byRemainder.length].i] += 1;
  }
  // a tiny part lifted to 1 % can push the sum over 100: take it back from the biggest
  while (left < 0) {
    const biggest = percent.indexOf(Math.max(...percent));
    percent[biggest] -= 1;
    left++;
  }
  return {
    total,
    parts: order.map((key, i) => ({
      key,
      count: values[i],
      share: values[i] / total,
      percent: percent[i],
    })),
  };
}

/**
 * Share `cells` between counts: each gets its share (largest remainder), and a count that is
 * not 0 gets at least one cell while there are cells enough for that.
 */
export function allocate(counts: readonly number[], cells: number): number[] {
  const out = counts.map(() => 0);
  const total = counts.reduce((a, b) => a + Math.max(0, b), 0);
  if (total <= 0 || cells <= 0) return out;
  const present = counts.map((_, i) => i).filter((i) => counts[i] > 0);
  if (present.length >= cells) {
    [...present]
      .sort((a, b) => counts[b] - counts[a] || a - b)
      .slice(0, cells)
      .forEach((i) => (out[i] = 1));
    return out;
  }
  const want = (i: number) => (counts[i] / total) * cells;
  for (const i of present) out[i] = Math.max(1, Math.floor(want(i)));
  let sum = present.reduce((a, i) => a + out[i], 0);
  while (sum > cells) {
    // lifting small counts to one cell went over: take from the biggest
    const biggest = present.reduce((a, b) => (out[b] > out[a] ? b : a));
    out[biggest] -= 1;
    sum--;
  }
  const byRest = [...present].sort((a, b) => want(b) - out[b] - (want(a) - out[a]) || a - b);
  for (let k = 0; sum < cells; k++, sum++) out[byRest[k % byRest.length]] += 1;
  return out;
}

/**
 * Fewer, wider buckets: neighbours are added together until there are at most `columns`.
 * Each merged bucket keeps the time of its first. 90 days become 30 columns of 3 days.
 */
export function mergeBuckets(buckets: readonly MemoryBucket[], columns: number): MemoryBucket[] {
  if (buckets.length <= columns) return buckets.slice();
  const size = Math.ceil(buckets.length / columns);
  const out: MemoryBucket[] = [];
  // the newest bucket stays whole at the right edge: group from the end
  for (let end = buckets.length; end > 0; end -= size) {
    const group = buckets.slice(Math.max(0, end - size), end);
    out.unshift({
      time: group[0].time,
      world: group.reduce((a, b) => a + b.world, 0),
      experience: group.reduce((a, b) => a + b.experience, 0),
      observation: group.reduce((a, b) => a + b.observation, 0),
    });
  }
  return out;
}

export function bucketTotal(bucket: MemoryBucket): number {
  return bucket.world + bucket.experience + bucket.observation;
}

/**
 * One column of the stacked dot chart, from the bottom up: which kind each lit cell shows,
 * the rest empty. The column's height follows its total against `max`; a bucket with any
 * memories gets at least one cell, and every kind in it at least one cell when there is room.
 */
export function stackCells(bucket: MemoryBucket, max: number, rows: number): (KindKey | null)[] {
  const total = bucketTotal(bucket);
  const cells: (KindKey | null)[] = Array.from({ length: rows }, () => null);
  if (total <= 0 || max <= 0) return cells;
  const lit = Math.min(rows, Math.max(1, Math.round((total / max) * rows)));
  return cellRow(KIND_ORDER, KIND_ORDER.map((kind) => bucket[kind]), lit, rows);
}

/** `length` cells: each key's share of `lit` cells in order, then empty ones. */
export function cellRow<K extends string>(
  keys: readonly K[],
  counts: readonly number[],
  lit: number,
  length = lit,
): (K | null)[] {
  const shares = allocate(counts, lit);
  const cells: (K | null)[] = [];
  keys.forEach((key, i) => {
    for (let n = 0; n < shares[i]; n++) cells.push(key);
  });
  while (cells.length < length) cells.push(null);
  return cells;
}

/** A label under the chart: "14:00" for hours, "23 Nov" for days, in local time. */
export function bucketLabel(time: string, trunc: string): string {
  const date = new Date(time);
  if (Number.isNaN(date.getTime())) return "";
  if (trunc === "hour" || trunc === "minute") {
    return date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  }
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}

/** What a period is called next to its total: "today", "this week", "30 days", "90 days". */
export function periodLabel(period: string): string {
  return (
    { "1d": "last 24 hours", "7d": "last 7 days", "30d": "last 30 days", "90d": "last 90 days" }[
      period
    ] ?? period
  );
}

/** What a memory document is called on Home: the Gary session's title, else its id. */
export function documentTitle(doc: Pick<MemoryDocument, "id" | "title" | "gary_session">): {
  text: string;
  plain: boolean;
} {
  const title = doc.title?.trim();
  if (doc.gary_session && title) return { text: title, plain: true };
  if (doc.gary_session) return { text: "Untitled session", plain: true };
  return { text: doc.id, plain: false };
}

/**
 * Where a click on a memory document goes: a Gary session opens in Chat; anything else opens
 * Memory filtered to the session it was saved from.
 */
export function documentRoute(doc: Pick<MemoryDocument, "id" | "session" | "gary_session">): Route {
  if (doc.gary_session) return { name: "chat", id: doc.session ?? doc.id };
  return { name: "memory", session: doc.session ?? null };
}

/** Unix seconds from an ISO time, or null. */
export function isoSeconds(time: string | null | undefined): number | null {
  if (!time) return null;
  const ms = Date.parse(time);
  return Number.isNaN(ms) ? null : ms / 1000;
}
