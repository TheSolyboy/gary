// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { cardGround, cardTheme, cardVariables, imageColours, inkPairs, inkProblems, parseColour } from "./ink";
import { DEFAULT_THEME, contrast, hexOf, type Theme, type ThemeColors } from "./theme";

/** A theme as the daemon hands it on: the colours filled in (gary/themes/schema.py). */
const theme = (name: string, scheme: "dark" | "light", colors: ThemeColors): Theme => ({
  ...DEFAULT_THEME,
  gary_theme: 2,
  name,
  scheme,
  colors,
});

// the website's six colour-only examples and the two packages, as schema.py fills them in
const EXAMPLES: Theme[] = [
  theme("Paper", "light", { bg: "#f4efe6", accent: "#b4541a", accent2: "#873f14", text: "#2a211b", muted: "#7b736c", dim: "#9f9891", ok: "#1f8f4d", wait: "#5b45c9", err: "#c8321e", link: "#1f6fd0", panel: "#e0dad2", glow: "#c47b4d" }),
  theme("Ink", "dark", { bg: "#0b0b0b", accent: "#f2f2f2", accent2: "#ffffff", text: "#eeeeee", muted: "#a0a0a0", dim: "#6a6a6a", ok: "#cfcfcf", wait: "#9a9a9a", err: "#ff8a80", link: "#d0d0d0", panel: "#1c1c1c", glow: "#555555" }),
  theme("Rose Quartz", "light", { bg: "#fbf1f3", accent: "#c2255c", accent2: "#921c45", text: "#3a1f28", muted: "#877379", dim: "#aa999e", ok: "#1f8f4d", wait: "#5b45c9", err: "#c8321e", link: "#1f6fd0", panel: "#f0d9df", glow: "#e58aa8" }),
  theme("Teal Night", "dark", { bg: "#07110f", accent: "#2bd4b0", accent2: "#60dfc4", text: "#e3efec", muted: "#8b9694", dim: "#636e6c", ok: "#5bd68a", wait: "#8f78f0", err: "#ff7a66", link: "#6cb1ff", panel: "#10231f", glow: "#12806b" }),
  theme("Terminal", "dark", { bg: "#020a03", accent: "#33ff66", accent2: "#66ff8c", text: "#c8f7d2", muted: "#6fae7f", dim: "#3f6b4a", ok: "#5bd68a", wait: "#8f78f0", err: "#ff7a66", link: "#7dffb0", panel: "#0a1f0e", glow: "#0f7a2a" }),
  theme("Violet Hour", "dark", { bg: "#0f0a1a", accent: "#a78bfa", accent2: "#c9b8ff", text: "#ece7f8", muted: "#948f9f", dim: "#6c6777", ok: "#5bd68a", wait: "#f0a8d8", err: "#ff7a66", link: "#6cb1ff", panel: "#2a1d47", glow: "#6d4bd1" }),
  theme("Folio", "light", { bg: "#faf9f5", accent: "#c96442", accent2: "#a9502f", text: "#1f1e1d", muted: "#6f6d66", dim: "#9a978e", ok: "#3d7a4f", wait: "#6b5cc4", err: "#b8432f", link: "#2f62c4", panel: "#ffffff", glow: "#e7c3ae" }),
  theme("Blueprint", "dark", { bg: "#0c2a5b", accent: "#ff6b6b", accent2: "#ffb0a8", text: "#eef5ff", muted: "#a9bfe3", dim: "#7590bf", ok: "#7ef0b0", wait: "#c9b2ff", err: "#ffb36b", link: "#9fe6ff", panel: "#0f3672", glow: "#3f6fb8" }),
];

// the red team's Inkwell: text passes on the white ground, the card's ground is the text's colour
const INKWELL = theme("Inkwell", "light", {
  ...DEFAULT_THEME.colors,
  bg: "#ffffff",
  text: "#767676",
  accent: "#8a8a8a",
  accent2: "#5a5a5a",
  muted: "#767676",
  dim: "#767676",
  panel: "#1b1b1b",
  glow: "#767676",
  err: "#c8321e",
});

describe("the ink of Gary's own cards", () => {
  it("Gary's own theme and every example keep their own colours on the cards", () => {
    expect(inkProblems(DEFAULT_THEME)).toEqual([]);
    expect(cardTheme(DEFAULT_THEME)).toBe(DEFAULT_THEME);
    for (const t of EXAMPLES) {
      expect([t.name, inkProblems(t)]).toEqual([t.name, []]);
      expect(cardTheme(t)).toBe(t);
    }
  });

  it("Inkwell's cards wear Gary's own colours: its words would not read", () => {
    expect(contrast([0x76, 0x76, 0x76], [255, 255, 255])).toBeGreaterThan(4.5);
    expect(hexOf(cardGround(INKWELL))).toBe("#767676");
    expect(inkProblems(INKWELL)).toContain("the command");
    expect(cardTheme(INKWELL)).toBe(DEFAULT_THEME);
    const vars = cardVariables(INKWELL);
    expect(vars["--txt"]).toBe(DEFAULT_THEME.colors.text);
    expect(vars["--gz-ground"]).toBe(hexOf(cardGround(DEFAULT_THEME)));
    expect(vars["color-scheme"]).toBe("dark");
  });

  // themes that would blank a line of the card (the first three pass schema.py's old checks)
  it.each([
    // a mid-grey ground counts as dark, so the brightest text (the question) is white on grey
    ["mid grey", theme("Grey", "dark", { ...DEFAULT_THEME.colors, bg: "#8a8a8a", text: "#000000", muted: "#1a1a1a", dim: "#2a2a2a", panel: "#8a8a8a" }), "the question"],
    // the light accent the secret's heading is written in, the colour of the card
    ["accent2", theme("Hush", "dark", { ...DEFAULT_THEME.colors, accent2: "#1d1612" }), "the secret's heading"],
    // the small print in a muted colour that reads on the window but not on the card
    ["muted", theme("Murk", "dark", { ...DEFAULT_THEME.colors, muted: "#3a302a" }), "the small print"],
    // Keep's label on the light accent (the preview bar)
    ["Keep", theme("Mire", "dark", { ...DEFAULT_THEME.colors, accent: "#808080", accent2: "#303030" }), "Keep"],
  ])("%s: a line that would not read sends the cards back to Gary's colours", (_, t, line) => {
    expect(inkProblems(t)).toContain(line);
    expect(cardTheme(t)).toBe(DEFAULT_THEME);
  });

  it("every pair in Gary's own theme reads", () => {
    for (const pair of inkPairs(DEFAULT_THEME)) expect([pair.what, contrast(pair.ink, pair.ground) >= pair.least]).toEqual([pair.what, true]);
  });
});

describe("reading computed colours", () => {
  it("reads rgb, rgba, srgb and transparent", () => {
    expect(parseColour("rgb(1, 2, 3)")).toEqual([1, 2, 3, 1]);
    expect(parseColour("rgba(1, 2, 3, 0.5)")).toEqual([1, 2, 3, 0.5]);
    expect(parseColour("rgb(1 2 3 / 50%)")).toEqual([1, 2, 3, 0.5]);
    expect(parseColour("color(srgb 1 0 0.5 / 0.25)")).toEqual([255, 0, 127.5, 0.25]);
    expect(parseColour("transparent")).toEqual([0, 0, 0, 0]);
    expect(parseColour("hsl(0 0% 0%)")).toBeNull();
  });

  it("a gradient paints its stops and what lies between them; a picture is not read", () => {
    expect(imageColours("none")).toEqual([]);
    expect(imageColours("linear-gradient(rgba(40, 30, 24, 0.6), rgba(40, 30, 24, 0.6))")).toHaveLength(3);
    expect(imageColours("linear-gradient(rgb(0, 0, 0), rgb(255, 255, 255))")).toContainEqual([127.5, 127.5, 127.5, 1]);
    expect(imageColours('url("blob:x")')).toBeNull();
    expect(imageColours("linear-gradient(currentcolor, rgb(0, 0, 0))")).toBeNull();
    expect(imageColours("image-set(rgb(0, 0, 0))")).toBeNull();
  });
});
