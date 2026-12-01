import { describe, expect, it } from "vitest";
import { describeCron, looksLikeCron } from "./cron";

describe("describeCron", () => {
  it("says the common schedules in words", () => {
    expect(describeCron("0 7 * * *")).toBe("every day at 07:00");
    expect(describeCron("30 7 * * 1-5")).toBe("weekdays at 07:30");
    expect(describeCron("0 8 * * 0")).toBe("Sundays at 08:00");
    expect(describeCron("0 9 * * 1,3")).toBe("Mondays, Wednesdays at 09:00");
    expect(describeCron("0 10 * * 6,0")).toBe("weekends at 10:00");
    expect(describeCron("*/15 * * * *")).toBe("every 15 minutes");
    expect(describeCron("* * * * *")).toBe("every minute");
    expect(describeCron("0 * * * *")).toBe("every hour");
    expect(describeCron("5 * * * *")).toBe("every hour at :05");
    expect(describeCron("0 */6 * * *")).toBe("every 6 hours at :00");
    expect(describeCron("0 7,19 * * *")).toBe("every day at 07:00 and 19:00");
    expect(describeCron("0 6 1 * *")).toBe("day 1 of every month at 06:00");
  });

  it("falls back to the expression for anything else", () => {
    expect(describeCron("0 7 * 1 *")).toBe("0 7 * 1 *");
    expect(describeCron("0-5 7 * * *")).toBe("0-5 7 * * *");
    expect(describeCron("nonsense")).toBe("nonsense");
  });

  it("checks the shape only", () => {
    expect(looksLikeCron(" 0 7 * * 1-5 ")).toBe(true);
    expect(looksLikeCron("0 7 * *")).toBe(false);
    expect(looksLikeCron("0 7 * * ? ")).toBe(false);
  });
});
