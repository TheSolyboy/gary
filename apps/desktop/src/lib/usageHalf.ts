/**
 * Home's usage card: this half of the year (January to June, or July to December) as a
 * GitHub-style grid, a column per week (Monday on top) and a square per day. Days outside the
 * half are left out; days after today are faint outlines. Colours come in five steps from the
 * quartiles of the half's days that had any use (`levelOf`, as in the month strip).
 * Nothing here touches the DOM, so it is tested with Vitest.
 */

import { isoDay, levelOf, quantile, type DayTokens } from "./usageMonth";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export interface YearCell {
  /** YYYY-MM-DD, local. */
  day: string;
  tokens: number;
  /** 0 (none) to 4 (the busiest quarter). */
  level: number;
  today: boolean;
  /** After today: drawn as a faint outline. */
  future: boolean;
}

export interface HalfGrid {
  /** "Jul – Dec 2026". */
  label: string;
  /** A column per week, 7 slots Monday first; null where a day is outside the half. */
  weeks: (YearCell | null)[][];
  /** A month's short name over the column that holds its 1st. */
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

export function halfGrid(daily: readonly DayTokens[] | null, today = new Date()): HalfGrid {
  const byDay = new Map((daily ?? []).map((d) => [d.day, d.total_tokens]));
  const now = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const year = now.getFullYear();
  const firstMonth = now.getMonth() < 6 ? 0 : 6;
  const start = new Date(year, firstMonth, 1);
  const end = new Date(year, firstMonth + 6, 0);
  const firstMonday = addDays(start, -((start.getDay() + 6) % 7));

  const weeks: (YearCell | null)[][] = [];
  const months: HalfGrid["months"] = [];
  const cells: YearCell[] = [];
  for (let monday = firstMonday; monday <= end; monday = addDays(monday, 7)) {
    const column = weeks.length;
    const week: (YearCell | null)[] = [];
    for (let d = 0; d < 7; d++) {
      const date = addDays(monday, d);
      if (date < start || date > end) {
        week.push(null);
        continue;
      }
      if (date.getDate() === 1) months.push({ column, label: MONTHS[date.getMonth()] });
      const future = date > now;
      const cell: YearCell = {
        day: iso(date),
        tokens: future ? 0 : (byDay.get(iso(date)) ?? 0),
        level: 0,
        today: date.getTime() === now.getTime(),
        future,
      };
      week.push(cell);
      cells.push(cell);
    }
    weeks.push(week);
  }

  const used = cells.filter((c) => c.tokens > 0).map((c) => c.tokens).sort((a, b) => a - b);
  const steps = [quantile(used, 0.25), quantile(used, 0.5), quantile(used, 0.75)];
  const max = used[used.length - 1] ?? 0;
  for (const c of cells) c.level = levelOf(c.tokens, steps, max);

  const past = cells.filter((c) => !c.future);
  let longest = 0;
  let run = 0;
  for (const c of past) {
    run = c.tokens > 0 ? run + 1 : 0;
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
  const busiest = past.reduce<YearCell | null>((best, c) => (c.tokens > (best?.tokens ?? 0) ? c : best), null);
  return {
    label: `${MONTHS[firstMonth]} – ${MONTHS[firstMonth + 5]} ${year}`,
    weeks,
    months,
    total: past.reduce((sum, c) => sum + c.tokens, 0),
    used: used.length,
    busiest,
    streak,
    longest,
  };
}
