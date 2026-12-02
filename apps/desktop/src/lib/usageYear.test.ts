import { describe, expect, it } from "vitest";
import { WEEKS, yearGrid } from "./usageYear";

// Wednesday 2 December 2026
const TODAY = new Date(2026, 11, 2, 15, 0);

describe("yearGrid", () => {
  it("lays 53 weeks Monday first, today in the last column, later days future", () => {
    const g = yearGrid([], TODAY);
    expect(g.weeks).toHaveLength(WEEKS);
    expect(g.weeks.every((w) => w.length === 7)).toBe(true);
    const lastWeek = g.weeks[WEEKS - 1];
    expect(lastWeek[0].day).toBe("2026-11-30");
    expect(lastWeek[2].today).toBe(true);
    expect(lastWeek[3].future).toBe(true);
    expect(g.weeks[0][0].day).toBe("2025-12-01");
  });

  it("counts totals, days used, busiest and streaks", () => {
    const g = yearGrid(
      [
        { day: "2026-11-25", total_tokens: 5 },
        { day: "2026-11-26", total_tokens: 7 },
        { day: "2026-11-30", total_tokens: 10 },
        { day: "2026-12-01", total_tokens: 200 },
        { day: "2026-12-02", total_tokens: 30 },
        { day: "2026-12-03", total_tokens: 999 }, // future: ignored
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

  it("keeps the streak when today has no use yet", () => {
    const g = yearGrid(
      [
        { day: "2026-11-30", total_tokens: 1 },
        { day: "2026-12-01", total_tokens: 1 },
      ],
      TODAY,
    );
    expect(g.streak).toBe(2);
  });

  it("labels each month once, at the first week that starts in it", () => {
    const g = yearGrid([], TODAY);
    const labels = g.months.map((m) => m.label);
    expect(labels).toContain("Jan");
    expect(labels.filter((l) => l === "Jan")).toHaveLength(1);
    expect(labels[labels.length - 1]).toBe("Nov");
  });
});
