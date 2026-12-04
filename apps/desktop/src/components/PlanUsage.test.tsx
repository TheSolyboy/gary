// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { PlanWindow } from "../lib/api";
import { compactPlan } from "../lib/plan";
import { PlanCompact } from "./PlanUsage";

afterEach(cleanup);

const NOW = Date.parse("2026-12-04T12:00:00Z");
const win = (key: string, percent: number, resets_at: string | null = null): PlanWindow => ({
  key,
  label: key,
  percent,
  left: 100 - percent,
  resets_at,
});

describe("compactPlan", () => {
  it("is empty without a plan", () => {
    expect(compactPlan(null, NOW)).toEqual([]);
    expect(compactPlan(undefined, NOW)).toEqual([]);
    expect(compactPlan({ windows: [], fetched_at: 0 }, NOW)).toEqual([]);
  });

  it("keeps only the 5-hour and weekly windows, in that order", () => {
    const plan = {
      fetched_at: 0,
      windows: [win("seven_day_opus", 50), win("seven_day", 18.4), win("five_hour", 41.6), win("seven_day_sonnet", 3)],
    };
    const out = compactPlan(plan, NOW);
    expect(out.map((w) => [w.key, w.short, w.percent])).toEqual([
      ["five_hour", "5h", 42],
      ["seven_day", "Week", 18],
    ]);
  });

  it("clamps, marks a nearly used window hot and puts the reset in the title", () => {
    const plan = {
      fetched_at: 0,
      windows: [win("five_hour", 130, "2026-12-04T14:30:00Z"), win("seven_day", 79.4)],
    };
    const [five, week] = compactPlan(plan, NOW);
    expect(five.percent).toBe(100);
    expect(five.hot).toBe(true);
    expect(five.title).toBe("5-hour window: 100% used, resets in 2 h 30 min");
    expect(week.hot).toBe(false);
    expect(week.title).toBe("Week, all models: 79% used");
  });

  it("works with only one of the two windows", () => {
    const out = compactPlan({ fetched_at: 0, windows: [win("seven_day", 5)] }, NOW);
    expect(out.map((w) => w.key)).toEqual(["seven_day"]);
  });
});

describe("PlanCompact", () => {
  it("draws nothing without windows", () => {
    const { container } = render(<PlanCompact windows={[]} />);
    expect(container.innerHTML).toBe("");
  });

  it("draws one short meter per window with its bar and tooltip", () => {
    const windows = compactPlan(
      { fetched_at: 0, windows: [win("five_hour", 42, "2026-12-04T12:20:00Z"), win("seven_day", 85)] },
      NOW,
    );
    render(<PlanCompact windows={windows} />);
    expect(screen.getByTestId("session-plan")).toBeTruthy();
    const five = screen.getByTestId("session-plan-five_hour");
    expect(five.textContent).toBe("5h42%");
    expect(five.getAttribute("title")).toBe("5-hour window: 42% used, resets in 20 min");
    expect(five.getAttribute("role")).toBe("meter");
    expect(five.getAttribute("aria-valuenow")).toBe("42");
    expect((five.querySelector("i") as HTMLElement).style.getPropertyValue("--p")).toBe("42%");
    const week = screen.getByTestId("session-plan-seven_day");
    expect(week.textContent).toBe("Week85%");
    expect(week.className).toContain("hot");
    expect(five.className).not.toContain("hot");
  });
});
