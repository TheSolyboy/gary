import { describe, expect, it } from "vitest";
import { runsScript, runsUnboxed } from "./jobkind";

describe("which jobs run a script", () => {
  it("every kind but agent does, and a kind not known yet does too", () => {
    expect(runsScript("script")).toBe(true);
    expect(runsScript("gate")).toBe(true);
    expect(runsScript("watch")).toBe(true);
    expect(runsScript("some-future-kind")).toBe(true);
    expect(runsScript("agent")).toBe(false);
    expect(runsScript(undefined)).toBe(false);
    expect(runsScript(null)).toBe(false);
  });

  it("a job runs outside the sandbox when it is trusted and runs a script", () => {
    expect(runsUnboxed({ kind: "gate", trusted: true })).toBe(true);
    expect(runsUnboxed({ kind: "watch", trusted: true })).toBe(true);
    expect(runsUnboxed({ kind: "script", trusted: true })).toBe(true);
    expect(runsUnboxed({ kind: "script", trusted: false })).toBe(false);
    expect(runsUnboxed({ kind: "gate" })).toBe(false);
    expect(runsUnboxed({ kind: "agent", trusted: true })).toBe(false);
    expect(runsUnboxed({ trusted: true })).toBe(false);
  });
});
