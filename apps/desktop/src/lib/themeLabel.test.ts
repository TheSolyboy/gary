import { describe, expect, it } from "vitest";
import { OWN_LOOK, themeLabel, themeName } from "./themeLabel";

describe("a theme is always shown as a theme", () => {
  it("puts the name in quotes and the id beside it; Gary's own look has neither", () => {
    expect(themeName("Dusk")).toBe("“Dusk”");
    expect(themeLabel("Dusk", "someone/dusk")).toBe("“Dusk” (someone/dusk)");
    expect(OWN_LOOK).toBe("Gary's own look");
    for (const name of ["Gary's own look", "Gary", "Gary’s own look"]) {
      expect(themeName(name)).not.toBe(OWN_LOOK);
      expect(themeName(name).startsWith("“")).toBe(true);
    }
  });

  it("takes quotes, brackets and invisible characters out of a name, so it cannot end its own quote", () => {
    expect(themeName('Dusk" (gary) “own”')).toBe("“Dusk' 'gary' 'own'”");
    expect(themeName("Ga​ry")).toBe("“Gary”");
    expect(themeName("a‮b\u0007c﻿d")).toBe("“abcd”");
    expect(themeLabel("x", "a/b (c)")).toBe("“x” (a/b 'c')");
  });

  it("a theme without a name is still a theme", () => {
    expect(themeName("")).toBe("a theme");
    expect(themeName(undefined)).toBe("a theme");
    expect(themeName("​")).toBe("a theme");
  });
});
