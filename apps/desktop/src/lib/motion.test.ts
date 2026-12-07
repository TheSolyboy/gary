// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  applyMotion,
  getMotionSetting,
  MOTION_KEY,
  motionAllowed,
  motionOn,
  parseMotion,
  BIG_MOTION_KEY,
  bigMotionOn,
  getBigMotionSetting,
  resetMotionForTests,
  setBigMotionSetting,
  setMotionSetting,
} from "./motion";

function systemAsksForLessMotion(reduce: boolean) {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: reduce && query.includes("reduce"),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia;
}

describe("motion", () => {
  beforeEach(() => {
    localStorage.clear();
    resetMotionForTests();
    systemAsksForLessMotion(false);
  });

  it("is full by default, even when the system asks for less", () => {
    systemAsksForLessMotion(true);
    expect(getMotionSetting()).toBe("full");
    expect(motionOn()).toBe(true);
  });

  it("follows the system only when asked to", () => {
    expect(motionAllowed("full", true)).toBe(true);
    expect(motionAllowed("system", true)).toBe(false);
    expect(motionAllowed("system", false)).toBe(true);
    expect(motionAllowed("reduced", false)).toBe(false);
  });

  it("keeps the choice and marks the root for CSS", () => {
    setMotionSetting("reduced");
    expect(localStorage.getItem(MOTION_KEY)).toBe("reduced");
    expect(document.documentElement.dataset.motion).toBe("reduced");
    resetMotionForTests();
    expect(getMotionSetting()).toBe("reduced");
    setMotionSetting("system");
    systemAsksForLessMotion(true);
    applyMotion();
    expect(document.documentElement.dataset.motion).toBe("reduced");
    systemAsksForLessMotion(false);
    applyMotion();
    expect(document.documentElement.dataset.motion).toBe("full");
  });

  it("reads anything unknown as full", () => {
    expect(parseMotion("sideways")).toBe("full");
    expect(parseMotion(null)).toBe("full");
    localStorage.setItem(MOTION_KEY, "nonsense");
    resetMotionForTests();
    expect(getMotionSetting()).toBe("full");
  });

  it("has a switch of its own for the big animations", () => {
    // on by default
    expect(getBigMotionSetting()).toBe(true);
    expect(bigMotionOn()).toBe(true);
    // off: the big ones stop, everything else still moves
    setBigMotionSetting(false);
    expect(localStorage.getItem(BIG_MOTION_KEY)).toBe("off");
    expect(bigMotionOn()).toBe(false);
    expect(motionOn()).toBe(true);
    // the choice is kept
    resetMotionForTests();
    expect(getBigMotionSetting()).toBe(false);
    setBigMotionSetting(true);
    expect(localStorage.getItem(BIG_MOTION_KEY)).toBe("on");
    expect(bigMotionOn()).toBe(true);
    // never while nothing moves at all, whatever the switch says
    setMotionSetting("reduced");
    expect(getBigMotionSetting()).toBe(true);
    expect(bigMotionOn()).toBe(false);
    setMotionSetting("system");
    systemAsksForLessMotion(true);
    expect(bigMotionOn()).toBe(false);
    systemAsksForLessMotion(false);
    expect(bigMotionOn()).toBe(true);
  });
});
