import { describe, expect, it } from "vitest";
import { KEEP_CLIPS_HINT, hearingModelHint, hearingModelName, keyTerms, keyTermsHint, keyTermsText } from "./voiceHearing";

// The phone's VoiceHearingTests.swift has the same cases.
describe("how Gary hears you (Settings > Voice, API 31)", () => {
  it("reads key terms as he types them: commas or lines, trimmed, each once", () => {
    expect(keyTerms(" Haugesund,  Karmøy   bru \nPip, haugesund,, ")).toEqual(["Haugesund", "Karmøy bru", "Pip"]);
    expect(keyTerms("")).toEqual([]);
    expect(keyTermsText(["Haugesund", "Karmøy bru"])).toBe("Haugesund, Karmøy bru");
    expect(keyTerms(keyTermsText(["Haugesund", "Karmøy bru"]))).toEqual(["Haugesund", "Karmøy bru"]);
  });

  it("says what Gary sends by itself and what key terms cost", () => {
    expect(keyTermsHint(["Gary", "Merlin"])).toContain("Gary also sends Gary, Merlin by itself.");
    expect(keyTermsHint([])).not.toContain("also sends");
    expect(keyTermsHint([])).toContain("20% more");
  });

  it("names the speech to text models and says why scribe_v2 is the default", () => {
    expect(hearingModelName("scribe_v2")).toBe("Scribe v2");
    expect(hearingModelName("my_model")).toBe("my_model");
    expect(hearingModelHint("scribe_v2")).toMatch(/^The default/);
    expect(hearingModelHint("scribe_v3")).toMatch(/newest/);
    expect(hearingModelHint("other")).toBe("A model set in Gary's config.");
  });

  it("says plainly what keeping recordings does", () => {
    expect(KEEP_CLIPS_HINT).toContain("last 20");
    expect(KEEP_CLIPS_HINT).toContain("nowhere else");
    expect(KEEP_CLIPS_HINT).toContain("deletes them");
    for (const text of [KEEP_CLIPS_HINT, keyTermsHint(["Gary"]), hearingModelHint("scribe_v2")]) expect(text).not.toMatch(/—/);
  });
});
