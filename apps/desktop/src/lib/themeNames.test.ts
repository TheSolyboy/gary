import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { foldName, passesForGary } from "./themeNames";

// the cases the daemon's test (tests/test_theme_names.py) and the phone's test read too
const cases = JSON.parse(
  readFileSync(new URL("../../../../tests/data/theme_names.json", import.meta.url), "utf8"),
) as {
  gary: string[];
  built_in: string[];
  fine: string[];
  judged: [string, boolean][];
  folds: { text: string; fold: string; fold_i: string }[];
};

describe("a name that passes for Gary (the daemon's rule, schema.py passes_for_gary)", () => {
  it("has the cases to judge by", () => {
    expect(cases.gary.length).toBeGreaterThan(40);
    expect(cases.built_in.length).toBeGreaterThan(30);
    expect(cases.fine.length).toBeGreaterThan(30);
    expect(cases.folds.length).toBeGreaterThan(100);
  });

  it("refuses every name that says Gary", () => {
    for (const text of cases.gary) expect(passesForGary(text), text).toContain('"Gary"');
  });

  it("refuses every name of the built-in look", () => {
    for (const text of cases.built_in) expect(passesForGary(text), text).toContain("built-in look");
  });

  it("still takes the ordinary names", () => {
    for (const text of cases.fine) expect(passesForGary(text), text).toBe("");
  });

  it("judges the odd cases as the daemon does", () => {
    for (const [text, refused] of cases.judged) expect(passesForGary(text) !== "", text).toBe(refused);
  });

  it("folds every case to the same skeleton as the daemon", () => {
    for (const { text, fold, fold_i } of cases.folds) {
      expect(foldName(text), text).toBe(fold);
      expect(foldName(text, "i"), text).toBe(fold_i);
    }
  });
});
