import { describe, expect, it } from "vitest";
import {
  cellDate,
  daysInMonth,
  isoDay,
  labelledDay,
  levelOf,
  monthGrid,
  quantile,
  stripLayout,
} from "./usageMonth";

const filled = (grid: ReturnType<typeof monthGrid>) => grid.days;

describe("monthGrid", () => {
  it("a cell per day of the month, the 1st first, with its weekday", () => {
    // 1 November 2026 is a Sunday
    const grid = monthGrid([], new Date(2026, 10, 24, 12));
    expect(grid.days).toHaveLength(30);
    expect(grid.days[0]).toMatchObject({ day: "2026-11-01", date: 1, weekday: 6 });
    expect(grid.days[1]).toMatchObject({ day: "2026-11-02", date: 2, weekday: 0 });
    expect(grid.days.at(-1)).toMatchObject({ day: "2026-11-30", date: 30, weekday: 0 });
    grid.days.forEach((cell, i) => expect(cell.date).toBe(i + 1));
  });

  it("28, 30 and 31 days, and a leap February", () => {
    expect(daysInMonth(2027, 1)).toBe(28);
    expect(daysInMonth(2028, 1)).toBe(29);
    expect(daysInMonth(2026, 3)).toBe(30);
    expect(daysInMonth(2026, 11)).toBe(31);
    expect(monthGrid([], new Date(2027, 1, 10)).days).toHaveLength(28);
    const leap = monthGrid([], new Date(2028, 1, 29));
    expect(leap.days).toHaveLength(29);
    expect(leap.days.at(-1)).toMatchObject({ day: "2028-02-29", today: true, future: false });
    expect(monthGrid([], new Date(2026, 11, 1)).days).toHaveLength(31);
  });

  it("marks today and the days after it", () => {
    const grid = monthGrid([], new Date(2026, 10, 24, 9));
    const cells = filled(grid);
    expect(cells.filter((c) => c.today).map((c) => c.day)).toEqual(["2026-11-24"]);
    expect(cells.filter((c) => c.future)).toHaveLength(6);
  });

  it("levels come from the quartiles of the days that had any use", () => {
    const daily = [
      { day: isoDay(2026, 10, 2), total_tokens: 100 },
      { day: isoDay(2026, 10, 3), total_tokens: 200 },
      { day: isoDay(2026, 10, 4), total_tokens: 300 },
      { day: isoDay(2026, 10, 5), total_tokens: 400 },
      { day: isoDay(2026, 10, 6), total_tokens: 500 },
      { day: "2026-10-31", total_tokens: 9_999 }, // another month: left out
    ];
    const grid = monthGrid(daily, new Date(2026, 10, 24));
    expect(grid.steps).toEqual([200, 300, 400]);
    expect(grid.total).toBe(1500);
    const level = (date: number) => filled(grid).find((c) => c.date === date)?.level;
    expect([1, 2, 3, 4, 5, 6].map(level)).toEqual([0, 1, 1, 2, 3, 4]);
  });

  it("one busy day alone is the top step, and an empty month has no steps", () => {
    const one = monthGrid([{ day: "2026-11-03", total_tokens: 42 }], new Date(2026, 10, 24));
    expect(filled(one).find((c) => c.date === 3)?.level).toBe(4);
    const none = monthGrid(null, new Date(2026, 10, 24));
    expect(none.steps).toEqual([0, 0, 0]);
    expect(filled(none).every((c) => c.level === 0)).toBe(true);
  });
});

describe("helpers", () => {
  it("quantile, levels and the tooltip date", () => {
    expect(quantile([], 0.5)).toBe(0);
    expect(quantile([1, 3], 0.5)).toBe(2);
    expect(levelOf(0, [1, 2, 3], 4)).toBe(0);
    expect(levelOf(4, [1, 2, 3], 4)).toBe(4);
    expect(cellDate({ day: "2026-11-24" })).toBe("Tue 24 Nov");
  });
});

describe("stripLayout", () => {
  it("one row of squares when they fit at 8 px or more, never past 14 px", () => {
    // Home's card at 1600 px: about 346 px inside
    expect(stripLayout(346, 30)).toEqual({ rows: 1, columns: 30, cell: 8 });
    expect(stripLayout(346, 31)).toEqual({ rows: 1, columns: 31, cell: 8 });
    // a wide card: the squares stop at 14 px
    expect(stripLayout(900, 31)).toEqual({ rows: 1, columns: 31, cell: 14 });
  });

  it("wraps into two even rows on a narrow card", () => {
    // 31 squares at 8 px need 31 * 8 + 30 * 3 = 338 px
    expect(stripLayout(337, 31)).toEqual({ rows: 2, columns: 16, cell: 14 });
    expect(stripLayout(338, 31).rows).toBe(1);
    expect(stripLayout(300, 30)).toEqual({ rows: 2, columns: 15, cell: 14 });
    expect(stripLayout(200, 28)).toMatchObject({ rows: 2, columns: 14 });
    // very narrow: more rows, still even, and never under 8 px
    const tiny = stripLayout(120, 31);
    expect(tiny.rows).toBeGreaterThan(2);
    expect(tiny.cell).toBeGreaterThanOrEqual(8);
    expect(tiny.columns * 8 + (tiny.columns - 1) * 3).toBeLessThanOrEqual(120);
  });

  it("numbers under the first day of each week of the month", () => {
    expect([...Array(31)].map((_, i) => i + 1).filter(labelledDay)).toEqual([1, 8, 15, 22, 29]);
  });
});
