import { describe, expect, it } from "vitest";
import { halfGrid } from "./usageHalf";

// Wednesday 2 December 2026
const TODAY = new Date(2026, 11, 2, 15, 0);

describe("halfGrid", () => {
  it("covers July to December in weeks, Monday first, days outside the half left out", () => {
    const g = halfGrid([], TODAY);
    expect(g.label).toBe("Jul – Dec 2026");
    // 1 July 2026 is a Wednesday: Monday and Tuesday of the first week are outside
    expect(g.weeks[0][0]).toBeNull();
    expect(g.weeks[0][2]?.day).toBe("2026-07-01");
    const cells = g.weeks.flat().filter((c) => c !== null);
    expect(cells).toHaveLength(184);
    expect(cells[cells.length - 1]?.day).toBe("2026-12-31");
    expect(cells.find((c) => c?.today)?.day).toBe("2026-12-02");
    expect(cells.find((c) => c?.day === "2026-12-03")?.future).toBe(true);
    expect(g.weeks.length).toBe(27);
  });

  it("takes January to June in the first half", () => {
    const g = halfGrid([], new Date(2026, 2, 10));
    expect(g.label).toBe("Jan – Jun 2026");
    const cells = g.weeks.flat().filter((c) => c !== null);
    expect(cells[0]?.day).toBe("2026-01-01");
    expect(cells[cells.length - 1]?.day).toBe("2026-06-30");
  });

  it("counts totals, days used, busiest and streaks; ignores days outside the half and later", () => {
    const g = halfGrid(
      [
        { day: "2026-06-30", total_tokens: 1000 }, // first half: not counted
        { day: "2026-11-25", total_tokens: 5 },
        { day: "2026-11-26", total_tokens: 7 },
        { day: "2026-11-30", total_tokens: 10 },
        { day: "2026-12-01", total_tokens: 200 },
        { day: "2026-12-02", total_tokens: 30 },
        { day: "2026-12-03", total_tokens: 999 },
      ],
      TODAY,
    );
    expect(g.total).toBe(252);
    expect(g.used).toBe(5);
    expect(g.busiest?.day).toBe("2026-12-01");
    expect(g.busiest?.level).toBe(4);
    expect(g.streak).toBe(3);
    expect(g.longest).toBe(3);
  });

  it("names each month once, over the week of its 1st", () => {
    const g = halfGrid([], TODAY);
    expect(g.months.map((m) => m.label)).toEqual(["Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]);
    expect(g.months[0].column).toBe(0);
  });
});
