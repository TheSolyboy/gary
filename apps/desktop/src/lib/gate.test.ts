import { describe, expect, it } from "vitest";
import type { GateSettings } from "./api";
import { GATE_MAX, GATE_MIN, decisionChip, keyLabel, keyMissing, providerNote, scoreText, sliderValue, verdict } from "./gate";
import { phaseAfter, phaseText, recallOf } from "./memoryFlow";
import { recallText } from "./strings";

const gate = (more: Partial<GateSettings> = {}): GateSettings => ({
  enabled: true,
  provider: "jev",
  url: "",
  model: "",
  threshold: 0.3,
  first_message: false,
  timeout_ms: 1000,
  api_key_env: "JEV_API_KEY",
  key_set: true,
  key_needed: true,
  default_urls: {},
  default_models: {},
  ...more,
});

describe("the recall gate's words", () => {
  it("says what the test box found", () => {
    expect(verdict({ decision: "searched", score: 0.78, ms: 210, provider: "jev", error: null }).text).toBe(
      "Would search memory (0.78)",
    );
    expect(verdict({ decision: "skipped", score: 0.08, ms: 190, provider: "jev", error: null })).toEqual({
      text: "Would skip (0.08)",
      tone: "idle",
    });
    expect(verdict({ decision: "error", score: null, ms: 3, provider: "jev", error: "HTTP 401" }).text).toBe(
      "No answer, would search as usual: HTTP 401",
    );
  });

  it("a missing Jev key blocks it; Laya needs none", () => {
    expect(keyMissing(gate({ key_set: false }))).toBe(true);
    expect(keyMissing(gate())).toBe(false);
    expect(keyMissing(gate({ provider: "laya", key_set: false, key_needed: false }))).toBe(false);
    expect(keyLabel("jev")).toBe("Jev key");
    expect(keyLabel("custom")).toBe("API key");
  });

  it("explains each provider in one line", () => {
    expect(providerNote("laya")).toBe("Measured worse than Jev on your messages, and needs ~5 GB RAM.");
    expect(providerNote("jev")).toBe(
      "Jev is a TypeSafe cloud service: each later message and the end of Gary's last answer are sent to it.",
    );
    for (const p of ["jev", "laya", "custom"]) expect(providerNote(p)).not.toMatch(/[—–]/);
  });

  it("keeps the slider on its steps and in its range", () => {
    expect(sliderValue(0.3)).toBe(0.3);
    expect(sliderValue(0.33)).toBe(0.35);
    expect(sliderValue(0)).toBe(GATE_MIN);
    expect(sliderValue(1)).toBe(GATE_MAX);
  });

  it("labels decisions and scores", () => {
    const row = { id: 1, ts: 0, session_id: null, session_title: null, excerpt: "ok", ms: 1, provider: "jev", error: null };
    expect(decisionChip({ ...row, decision: "skipped", score: 0.1 })).toEqual({ text: "Skipped", tone: "idle" });
    expect(decisionChip({ ...row, decision: "searched", score: 0.9 }).text).toBe("Searched");
    expect(decisionChip({ ...row, decision: "error", score: null }).text).toBe("Error");
    expect(scoreText(null)).toBe("–");
    expect(scoreText(0.125)).toBe("0.13");
  });
});

describe("a skipped turn in the chat", () => {
  const event = { seq: 3, type: "memory_recalled", ms: 180, results: 0, outcome: "skipped", skipped: true, score: 0.12, bank: "gary", memories: [], ids: [], tokens: 0 };

  it("the Memory card says Skipped with the score", () => {
    const recall = recallOf(event)!;
    expect(recall.outcome).toBe("skipped");
    expect(phaseText(phaseAfter(recall), "gary")).toBe("Skipped · 0.12");
    expect(phaseText({ kind: "skipped", score: null }, "gary")).toBe("Skipped");
  });

  it("the recall row says memory skipped, like the terminal", () => {
    expect(recallText("skipped", 0, 180, 0.12)).toBe("memory skipped (0.12)");
    // a searched turn reads as before
    expect(recallText("ok", 2, 900, 0.8)).toBe("recalled 2 memories · 900 ms");
  });
});
