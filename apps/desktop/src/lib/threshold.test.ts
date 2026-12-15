import { describe, expect, it } from "vitest";
import {
  clampPercent,
  compactingAfter,
  keyPercent,
  overTheMark,
  percentAt,
  shareOf,
} from "./threshold";

describe("the percent under a pointer", () => {
  it("is the position on the meter, in whole percent", () => {
    expect(percentAt(150, 300, 0.2, 0.9)).toBe(50);
    expect(percentAt(100, 300, 0.2, 0.9)).toBe(33);
    expect(percentAt(101.4, 300, 0.2, 0.9)).toBe(34);
  });
  it("is held within the bounds, also for a pointer far outside the meter", () => {
    expect(percentAt(-500, 300, 0.2, 0.9)).toBe(20);
    expect(percentAt(0, 300, 0.2, 0.9)).toBe(20);
    expect(percentAt(300, 300, 0.2, 0.9)).toBe(90);
    expect(percentAt(9000, 300, 0.2, 0.9)).toBe(90);
  });
  it("takes the daemon's bounds, not its own", () => {
    expect(percentAt(0, 300, 0.3, 0.8)).toBe(30);
    expect(percentAt(300, 300, 0.3, 0.8)).toBe(80);
  });
  it("does not fall over on a meter with no width or a lost pointer", () => {
    expect(percentAt(10, 0, 0.2, 0.9)).toBe(20);
    expect(percentAt(NaN, 300, 0.2, 0.9)).toBe(20);
  });
  it("rounds a bound that is not a whole percent inwards", () => {
    expect(clampPercent(0, 0.205, 0.9)).toBe(21);
    expect(clampPercent(100, 0.2, 0.895)).toBe(89);
  });
});

describe("the keyboard", () => {
  it("moves one point with an arrow and ten with Shift or Page Up and Down", () => {
    expect(keyPercent("ArrowRight", false, 50, 0.2, 0.9)).toBe(51);
    expect(keyPercent("ArrowUp", false, 50, 0.2, 0.9)).toBe(51);
    expect(keyPercent("ArrowLeft", false, 50, 0.2, 0.9)).toBe(49);
    expect(keyPercent("ArrowDown", false, 50, 0.2, 0.9)).toBe(49);
    expect(keyPercent("ArrowRight", true, 50, 0.2, 0.9)).toBe(60);
    expect(keyPercent("PageDown", false, 50, 0.2, 0.9)).toBe(40);
    expect(keyPercent("PageUp", false, 50, 0.2, 0.9)).toBe(60);
  });
  it("goes to the ends with Home and End and stops at them", () => {
    expect(keyPercent("Home", false, 50, 0.2, 0.9)).toBe(20);
    expect(keyPercent("End", false, 50, 0.2, 0.9)).toBe(90);
    expect(keyPercent("ArrowLeft", false, 20, 0.2, 0.9)).toBe(20);
    expect(keyPercent("ArrowRight", true, 85, 0.2, 0.9)).toBe(90);
  });
  it("leaves other keys alone", () => {
    expect(keyPercent("a", false, 50, 0.2, 0.9)).toBeNull();
    expect(keyPercent("Tab", false, 50, 0.2, 0.9)).toBeNull();
  });
});

it("sends the share as a number from 0 to 1", () => {
  expect(shareOf(35)).toBe(0.35);
  expect(shareOf(20)).toBe(0.2);
  expect(shareOf(90)).toBe(0.9);
});

describe("a chat that is past the mark", () => {
  it("believes the daemon when it says whether the next message compacts", () => {
    expect(overTheMark(60_000, 100_000, 50_000, true)).toBe(true);
    // compaction is off, or it just ran and has not grown enough: nothing is due
    expect(overTheMark(60_000, 100_000, 50_000, false)).toBe(false);
  });
  it("compares the sizes with an older daemon, and while the mark is being dragged", () => {
    expect(overTheMark(60_000, 100_000, 50_000, undefined)).toBe(true);
    expect(overTheMark(40_000, 100_000, 50_000, undefined)).toBe(false);
    expect(overTheMark(50_000, 100_000, 50_000, undefined)).toBe(true);
    expect(overTheMark(null, 100_000, 50_000, undefined)).toBe(false);
    expect(overTheMark(5, 0, 0, undefined)).toBe(false);
  });
});

describe("whether a chat is being compacted", () => {
  const event = (type: string, more: object = {}) => ({ seq: 0, type, ...more });
  it("follows the watch stream", () => {
    let now = compactingAfter(false, event("hello", { compacting: true }));
    expect(now).toBe(true);
    now = compactingAfter(now, event("processes", { items: [] }));
    expect(now).toBe(true);
    now = compactingAfter(now, event("compaction_ended", { result: null }));
    expect(now).toBe(false);
    now = compactingAfter(now, event("compaction_started"));
    expect(now).toBe(true);
    expect(compactingAfter(true, event("hello", { compacting: false }))).toBe(false);
    // an older daemon's hello says nothing: not compacting
    expect(compactingAfter(true, event("hello"))).toBe(false);
  });
});
