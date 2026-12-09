/**
 * Home's "Usage this month": the month as one strip of small squares, a square per day from
 * the 1st to the last, coloured in five steps from empty to the light orange. The steps come
 * from the quartiles of the month's days that had any use, so a quiet month still shows its
 * busy days. The strip is one row when the squares fit at 8 px or more, else it wraps into
 * even rows (`stripLayout`). Nothing here touches the DOM, so it is tested with Vitest.
 */

import { colour, hexOf } from "./theme";

export interface DayTokens {
  /** YYYY-MM-DD, local. */
  day: string;
  total_tokens: number;
}

export interface MonthCell {
  day: string;
  /** Day of the month, 1 to 31. */
  date: number;
  /** 0 (Monday) to 6 (Sunday). */
  weekday: number;
  tokens: number;
  /** 0 (none) to 4 (the busiest quarter). */
  level: number;
  today: boolean;
  /** After today: drawn as a faint outline. */
  future: boolean;
}

export interface MonthGrid {
  year: number;
  /** 0 to 11. */
  month: number;
  /** Every day of the month, the 1st first. */
  days: MonthCell[];
  /** The token counts where levels 2, 3 and 4 begin (above the first, second, third). */
  steps: [number, number, number];
  total: number;
}

/** YYYY-MM-DD of a local date. */
export function isoDay(year: number, month: number, date: number): string {
  return `${year}-${String(month + 1).padStart(2, "0")}-${String(date).padStart(2, "0")}`;
}

export function daysInMonth(year: number, month: number): number {
  return new Date(year, month + 1, 0).getDate();
}

/** The value below which a share `q` of the sorted values lie (linear between neighbours). */
export function quantile(sorted: readonly number[], q: number): number {
  if (!sorted.length) return 0;
  const at = (sorted.length - 1) * q;
  const low = Math.floor(at);
  const high = Math.ceil(at);
  return sorted[low] + (sorted[high] - sorted[low]) * (at - low);
}

/** Level 0 to 4 of a day's tokens against the month's quartiles. The busiest day is always 4. */
export function levelOf(tokens: number, steps: readonly number[], max: number): number {
  if (tokens <= 0) return 0;
  if (tokens >= max) return 4;
  if (tokens > steps[2]) return 4;
  if (tokens > steps[1]) return 3;
  if (tokens > steps[0]) return 2;
  return 1;
}

/** The month that holds `today` (local time), a cell per day. */
export function monthGrid(daily: readonly DayTokens[] | null, today = new Date()): MonthGrid {
  const year = today.getFullYear();
  const month = today.getMonth();
  const count = daysInMonth(year, month);
  const byDay = new Map((daily ?? []).map((d) => [d.day, d.total_tokens]));
  const tokens = Array.from({ length: count }, (_, i) => byDay.get(isoDay(year, month, i + 1)) ?? 0);
  const used = tokens.filter((t) => t > 0).sort((a, b) => a - b);
  const steps: [number, number, number] = [
    quantile(used, 0.25),
    quantile(used, 0.5),
    quantile(used, 0.75),
  ];
  const max = used[used.length - 1] ?? 0;
  const days = tokens.map((value, i): MonthCell => {
    const date = i + 1;
    return {
      day: isoDay(year, month, date),
      date,
      weekday: (new Date(year, month, date).getDay() + 6) % 7,
      tokens: value,
      level: levelOf(value, steps, max),
      today: date === today.getDate(),
      future: date > today.getDate(),
    };
  });
  return { year, month, days, steps, total: tokens.reduce((a, b) => a + b, 0) };
}

/** The strip's squares: at most 14 px, at least 8 px, 3 px apart. */
export const STRIP = { max: 14, min: 8, gap: 3 } as const;

export interface StripLayout {
  rows: number;
  /** Squares per row; the last row may hold fewer. */
  columns: number;
  /** Side of a square in px. */
  cell: number;
}

/** How `days` squares fit `width` px: one row when a square can be `min` or more, else the
 * fewest even rows that make it so. A square never grows past `max`. */
export function stripLayout(width: number, days: number, size = STRIP): StripLayout {
  const fit = (columns: number) => Math.floor((width - size.gap * (columns - 1)) / columns);
  let rows = 1;
  while (rows < days && fit(Math.ceil(days / rows)) < size.min) rows++;
  const columns = Math.ceil(days / rows);
  return { rows, columns, cell: Math.max(size.min, Math.min(size.max, fit(columns))) };
}

/** The days that get a tiny number under them: the first of each week of the month. */
export function labelledDay(date: number): boolean {
  return date % 7 === 1;
}

/** "Tue 24 Nov" for a cell's tooltip. */
export function cellDate(cell: Pick<MonthCell, "day">): string {
  const [y, m, d] = cell.day.split("-").map(Number);
  const at = new Date(y, m - 1, d);
  const weekday = at.toLocaleDateString("en-GB", { weekday: "short" });
  // fixed names: en-GB says "Sept", which is one letter wider than the rest
  const month = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m - 1];
  return `${weekday} ${d} ${month}`;
}

/** The five steps' colours, from an empty cell to the theme's light accent (--o2). */
export function levelColours(): string[] {
  const [r, g, b] = colour("hi");
  return [`rgba(${r}, ${g}, ${b}, 0.06)`, ...(["use1", "use2", "use3", "o2"] as const).map((token) => hexOf(colour(token)))];
}
