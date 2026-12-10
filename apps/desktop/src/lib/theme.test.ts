import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { GLOW_RAMP, colourBytes, glowRamp } from "./pixel";
import {
  DEFAULT_THEME,
  DERIVED,
  KEPT,
  OWN_LOOK,
  VAR_NAME,
  VAR_VALUE,
  contrast,
  cssVariables,
  palette,
  rgbOf,
  themeLabel,
  themeName,
  type Theme,
} from "./theme";

const CSS = readFileSync(join(import.meta.dirname, "../styles.css"), "utf8");
const ROOT = CSS.slice(CSS.indexOf(":root {"), CSS.indexOf("}", CSS.indexOf(":root {")));

describe("every colour comes from the theme", () => {
  it("the :root block of styles.css is the default theme, value for value", () => {
    const vars = cssVariables(DEFAULT_THEME);
    const declared = [...ROOT.matchAll(/^\s*(--[a-z0-9-]+):\s*([^;]+);/gm)];
    expect(declared.length).toBeGreaterThan(60);
    for (const [, name, value] of declared) {
      if (name in vars) expect(`${name}: ${value}`).toBe(`${name}: ${vars[name]}`);
    }
    // and every token the stylesheet uses is declared there
    const used = new Set([...CSS.matchAll(/var\((--[a-z0-9-]+)\)/g)].map((m) => m[1]));
    const names = new Set(declared.map((m) => m[1]));
    for (const name of used) {
      if (name in vars) expect(names.has(name), `${name} is not in :root`).toBe(true);
    }
  });

  it("styles.css has no colour literal outside :root, except the ones fixed on purpose", () => {
    const literal = /rgba?\(\s*\d|#[0-9a-fA-F]{3,8}\b|(?<![-\w])(white|black)(?![-\w])/;
    const body = CSS.slice(CSS.indexOf("}", CSS.indexOf(":root {")));
    const stray = body
      .split("\n")
      .filter((line) => literal.test(line.replace(/\/\*.*?\*\//g, "")))
      .filter((line) => !line.includes("/* fixed:") && !/mask-image/.test(line) && !/var\(--agent, #f2902b\)/.test(line));
    expect(stray).toEqual([]);
  });

  it("Gary's own theme gives his exact colours", () => {
    const own = palette(DEFAULT_THEME);
    for (const [token, [value]] of Object.entries(DERIVED)) expect(own[token]).toEqual(rgbOf(value));
    for (const [token, value] of Object.entries(KEPT)) expect(own[token]).toEqual(rgbOf(value));
    expect(own.bg).toEqual([13, 10, 8]);
    expect(own.hi).toEqual([255, 255, 255]);
    expect(own.lo).toEqual([0, 0, 0]);
    // the dithered light is the ramp it always was
    expect(glowRamp()).toEqual(GLOW_RAMP.map(colourBytes));
  });

  it("the mixes, worked out from Gary's own colours, land close to his exact ones", () => {
    const mixed = palette(DEFAULT_THEME, false);
    for (const [token, [value]] of Object.entries(DERIVED)) {
      const want = rgbOf(value);
      const off = Math.max(...want.map((c, i) => Math.abs(c - mixed[token][i])));
      expect(off, `${token}: ${mixed[token]} for ${want}`).toBeLessThanOrEqual(17);
    }
  });

  it("only known variables with plain values are made", () => {
    for (const [name, value] of Object.entries(cssVariables(DEFAULT_THEME))) {
      expect(name).toMatch(VAR_NAME);
      expect(value).toMatch(VAR_VALUE);
    }
  });

  it("a light theme turns the white overlays towards its text and keeps the memory types readable", () => {
    const paper: Theme = {
      ...DEFAULT_THEME,
      scheme: "light",
      colors: {
        ...DEFAULT_THEME.colors,
        bg: "#f4efe6",
        text: "#2b2622",
        muted: "#6b625a",
        dim: "#8a8178",
        accent: "#c4570f",
        panel: "#e9e2d6",
        glow: "#d98a4a",
      },
    };
    const p = palette(paper);
    expect(p.hi).toEqual(rgbOf("#2b2622"));
    expect(p.lo).toEqual([255, 255, 255]);
    for (const token of ["mem-exp", "mem-world", "mem-obs", "syn-str", "syn-type"]) {
      expect(contrast(p[token], p.bg), token).toBeGreaterThanOrEqual(3);
    }
    // light text tones become dark ones on a light ground
    expect(contrast(p["txt-soft"], p.bg)).toBeGreaterThan(4);
    expect(contrast(p["err-text"], p.bg)).toBeGreaterThan(3);
  });
});

describe("a theme is always shown as a theme", () => {
  it("puts the name in quotes and the id beside it; Gary's own look has neither", () => {
    expect(themeName("Dusk")).toBe("\u201cDusk\u201d");
    expect(themeLabel("Dusk", "someone/dusk")).toBe("\u201cDusk\u201d (someone/dusk)");
    expect(OWN_LOOK).toBe("Gary's own look");
    for (const name of ["Gary's own look", "Gary", "Gary\u2019s own look"]) {
      expect(themeName(name)).not.toBe(OWN_LOOK);
      expect(themeName(name).startsWith("\u201c")).toBe(true);
    }
  });

  it("takes quotes, brackets and invisible characters out of a name, so it cannot end its own quote", () => {
    expect(themeName('Dusk" (gary) \u201cown\u201d')).toBe("\u201cDusk' 'gary' 'own'\u201d");
    expect(themeName("Ga\u200bry")).toBe("\u201cGary\u201d");
    expect(themeName("a\u202eb\u0007c\ufeffd")).toBe("\u201cabcd\u201d");
    expect(themeLabel("x", "a/b (c)")).toBe("\u201cx\u201d (a/b 'c')");
  });

  it("a theme without a name is still a theme", () => {
    expect(themeName("")).toBe("a theme");
    expect(themeName(undefined)).toBe("a theme");
    expect(themeName("\u200b")).toBe("a theme");
  });
});
