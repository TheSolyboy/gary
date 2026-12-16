import { describe, expect, it } from "vitest";
import type { AutoUsage } from "./api";
import {
  AUTO_MEASURED,
  autoLine,
  autoReady,
  autoSplit,
  fastAnswered,
  handoverText,
  hasAuto,
  reasonsText,
  roleOf,
  routeMark,
  routedText,
  slashRoute,
} from "./auto";
import { routeDots } from "../components/AutoUsage";

const MODELS = {
  fast: "claude/claude-haiku-5-5",
  fast_effort: "low",
  smart: "claude/claude-opus-5-5",
  smart_effort: "",
  default: false,
};

describe("whether a daemon has Auto", () => {
  it("is from API 34, and an unknown level has none", () => {
    expect(hasAuto(34)).toBe(true);
    expect(hasAuto(35)).toBe(true);
    expect(hasAuto(33)).toBe(false);
    expect(hasAuto(undefined)).toBe(false);
  });
  it("needs a fast model to be picked", () => {
    expect(autoReady(MODELS)).toBe(true);
    expect(autoReady({ ...MODELS, fast: "" })).toBe(false);
    expect(autoReady(undefined)).toBe(false);
  });
});

describe("the words", () => {
  it("name both models in the picker's line", () => {
    expect(autoLine(MODELS)).toBe("Haiku 5.5 answers, hands hard messages to Opus 5.5");
    expect(autoLine({ ...MODELS, fast: "" })).toContain("No fast model found");
    expect(autoLine(undefined)).toBe("");
  });
  it("say what was measured and not more", () => {
    // docs/evals.md, "Auto", Verdict: what Settings may promise
    expect(AUTO_MEASURED).toContain("handed over 2 of 3 hard messages and none of the easy ones");
    expect(AUTO_MEASURED).toContain("as often as the smart model's");
    expect(AUTO_MEASURED).not.toMatch(/quality|always|every hard|guarantee/i);
  });
  it("draw the hand-over as one line, with or without the model", () => {
    expect(handoverText("claude/claude-opus-5-5", "a proof with a catch")).toBe("Handed to Opus 5.5: a proof with a catch");
    expect(handoverText("claude/claude-opus-5-5", "", false)).toBe("Handing over to Opus 5.5");
    expect(handoverText("", "why")).toBe("Handed to the smart model: why");
  });
  it("say why a turn went straight to the smart model, only when the owner did not choose", () => {
    expect(routedText("long", "claude/claude-opus-5-5")).toContain("too long for the fast model");
    expect(routedText("media", "claude/claude-opus-5-5")).toContain("picture or PDF");
    expect(routedText("owner", "claude/claude-opus-5-5")).toBe("");
  });
  it("mark a message the owner overruled", () => {
    expect(routeMark("smart", "claude/claude-opus-5-5")).toBe("to Opus 5.5");
    expect(routeMark("fast", "claude/claude-opus-5-5")).toBe("kept fast");
    expect(routeMark(undefined, "x")).toBe("");
  });
});

describe("/smart and /fast", () => {
  it("are read at the start of what was typed, as the daemon reads them", () => {
    expect(slashRoute("/smart why is the sky blue")).toEqual({ route: "smart", text: "why is the sky blue" });
    expect(slashRoute("/FAST  hei\nand more")).toEqual({ route: "fast", text: "hei\nand more" });
    expect(slashRoute("  /smart  x ")).toEqual({ route: "smart", text: "x" });
  });
  it("send a bare /smart as asking again, and leave a bare /fast to the daemon", () => {
    expect(slashRoute("/smart")).toEqual({ route: "again", text: "" });
    expect(slashRoute("/fast")).toBeNull();
  });
  it("are not other words or the middle of a sentence", () => {
    expect(slashRoute("/smarter ting")).toBeNull();
    expect(slashRoute("hei /smart")).toBeNull();
    expect(slashRoute("/new")).toBeNull();
  });
});

describe("which model answered", () => {
  const smart = "claude/claude-opus-5-5";
  const fast = "claude/claude-haiku-5-5";
  it("is a fast answer when the last writer is not the chat's own model", () => {
    expect(fastAnswered([fast], smart)).toBe(true);
    expect(fastAnswered([fast, smart], smart)).toBe(false);
    expect(fastAnswered([smart], smart)).toBe(false);
    // a chat from before API 30 notes no model: the smart model's
    expect(fastAnswered([], smart)).toBe(false);
  });
  it("is the role beside the model's name", () => {
    expect(roleOf(fast, smart)).toBe("fast");
    expect(roleOf(smart, smart)).toBe("smart");
    expect(roleOf(null, smart)).toBeNull();
  });
});

const tokens = (n: number) => ({ input_tokens: n, output_tokens: n, cache_read_tokens: n, cache_write_tokens: n, requests: 1 });
const usage = (over: Partial<AutoUsage> = {}): AutoUsage => ({
  turns: 10,
  routes: { fast: 5, handed: 3, smart: 2 },
  reasons: { auto: 8, owner: 1, again: 1 },
  fast: tokens(10),
  smart: tokens(100),
  handover_cost: tokens(2),
  median_ms: { fast: 500, handed: 3000, smart: 1500 },
  ...over,
});

describe("the usage split", () => {
  it("adds up what the fast model answered alone, and each role's tokens", () => {
    const split = autoSplit(usage());
    expect(split).toMatchObject({ turns: 10, fast: 5, handed: 3, smart: 2, share: 0.5 });
    expect(split.fastTokens).toBe(40);
    expect(split.smartTokens).toBe(400);
    expect(split.decidingTokens).toBe(8);
  });
  it("has no share for a window with no turns", () => {
    expect(autoSplit(usage({ turns: 0, routes: {} })).share).toBe(0);
  });
  it("names why turns did not go by Auto's own decision, and leaves its own out", () => {
    expect(reasonsText({ auto: 8, owner: 2, again: 3, media: 1 })).toBe("3 asked again, 2 overruled by you, 1 picture or PDF");
    expect(reasonsText({ auto: 4 })).toBe("");
  });
  it("draws dots in proportion, one at least for each route that has any", () => {
    const dots = routeDots(5, 3, 2);
    expect(dots).toHaveLength(32);
    expect(dots.filter((d) => d === "fast").length).toBeGreaterThan(dots.filter((d) => d === "smart").length);
    expect(routeDots(100, 0, 1).includes("smart")).toBe(true);
    expect(routeDots(0, 0, 0)).toEqual([]);
  });
});
