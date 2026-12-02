/**
 * Home's "Usage this year": the last 53 weeks as a GitHub-style grid, a column per week
 * (Monday on top) and a square per day, today in the last column. Colours come in five steps
 * from the quartiles of the year's days that had any use (`levelOf`, as in the month strip).
 * Nothing here touches the DOM, so it is tested with Vitest.
 */

import { isoDay, levelOf, quantile, type DayTokens } from "./usageMonth";

export const WEEKS = 53;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export interface YearCell {
  /** YYYY-MM-DD, local. */
  day: string;
  tokens: number;
  /** 0 (none) to 4 (the busiest quarter). */
  level: number;
  today: boolean;
  /** After today (the rest of this week): not drawn. */
  future: boolean;
}

export interface YearGrid {
  /** WEEKS columns of 7 days, Monday first; the last column holds today. */
  weeks: YearCell[][];
  /** A month's short name over the first column whose Monday is in it. */
  months: { column: number; label: string }[];
  total: number;
  /** Days with any use. */
  used: number;
  busiest: YearCell | null;
  /** Days in a row with use, ending today (or yesterday, when today has none yet). */
  streak: number;
  longest: number;
}

function addDays(date: Date, days: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
}

function iso(date: Date): string {
  return isoDay(date.getFullYear(), date.getMonth(), date.getDate());
}

export function yearGrid(daily: readonly DayTokens[] | null, today = new Date()): YearGrid {
  const byDay = new Map((daily ?? []).map((d) => [d.day, d.total_tokens]));
  const now = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const monday = addDays(now, -((now.getDay() + 6) % 7));
  const first = addDays(monday, -7 * (WEEKS - 1));

  const days: YearCell[] = [];
  for (let i = 0; i < WEEKS * 7; i++) {
    const date = addDays(first, i);
    const future = date > now;
    days.push({
      day: iso(date),
      tokens: future ? 0 : (byDay.get(iso(date)) ?? 0),
      level: 0,
      today: date.getTime() === now.getTime(),
      future,
    });
  }
  const used = days.filter((d) => d.tokens > 0).map((d) => d.tokens).sort((a, b) => a - b);
  const steps = [quantile(used, 0.25), quantile(used, 0.5), quantile(used, 0.75)];
  const max = used[used.length - 1] ?? 0;
  for (const d of days) d.level = levelOf(d.tokens, steps, max);

  const weeks = Array.from({ length: WEEKS }, (_, w) => days.slice(w * 7, w * 7 + 7));
  const months: YearGrid["months"] = [];
  let last = -1;
  weeks.forEach((week, column) => {
    const [y, m] = week[0].day.split("-").map(Number);
    const month = y * 12 + m;
    if (month !== last) {
      // the first column is often a month's tail: label it only with room before the next
      if (column > 0 || weeks[2]?.[0].day.slice(0, 7) === week[0].day.slice(0, 7)) {
        months.push({
          column,
          label: MONTHS[m - 1],
        });
      }
      last = month;
    }
  });

  const past = days.filter((d) => !d.future);
  let longest = 0;
  let run = 0;
  for (const d of past) {
    run = d.tokens > 0 ? run + 1 : 0;
    longest = Math.max(longest, run);
  }
  let streak = 0;
  // today without use yet does not break the streak
  let i = past.length - 1;
  if (i >= 0 && past[i].tokens === 0) i--;
  while (i >= 0 && past[i].tokens > 0) {
    streak++;
    i--;
  }
  const busiest = past.reduce<YearCell | null>((best, d) => (d.tokens > (best?.tokens ?? 0) ? d : best), null);
  return {
    weeks,
    months,
    total: past.reduce((sum, d) => sum + d.tokens, 0),
    used: used.length,
    busiest,
    streak,
    longest,
  };
}
