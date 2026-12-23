/**
 * The look of the app: the active theme from Gary (docs/themes.md) turned into the CSS variables
 * styles.css is written in, and the colours the canvases draw with.
 *
 * A theme is data: twelve colours, three font choices from a fixed list and a few numbers, made
 * whole and checked by the daemon (gary/themes/schema.py). It is checked again here for shape
 * (hex colours, numbers in range, fonts from the list) before anything is used, and it reaches
 * the page only through `style.setProperty` of known variables on the root element.
 *
 * Every colour in the app is a token. The twelve theme colours are tokens of their own (`--bg`,
 * `--o`, `--txt` ...); the rest of the look (soft text, the glass tints, the light error text,
 * the glow's ramp) are DERIVED tokens: in Gary's own theme each is the exact colour it always
 * was, in any other theme a mix of two anchors (theme colours, plus `hi` towards the text and
 * `lo` towards the ground, so a light theme works). Each colour has a `--name` (hex) and a
 * `--name-rgb` ("r, g, b") form, for `rgba(var(--name-rgb), .3)`: custom properties only, which
 * every webview the app ships in has supported for years, and which gives the default theme the
 * very same computed colours as before. KEPT colours are fixed on purpose (the memory types and
 * the code highlighting keep their hues) and only get darker on a light ground until they read.
 *
 * The last applied theme is kept in localStorage; public/theme-boot.js applies it before the
 * first paint, so a light theme never flashes dark. Canvases read colours through `colour()` and
 * redraw on `onThemeChange` (or hooks.ts `useThemeStamp()`). Nothing here touches React, so
 * the iPhone's memory stage can bundle it.
 */

import { themeNameProblem } from "./themeNames";

export type RGB = [number, number, number];

export interface ThemeColors {
  bg: string;
  accent: string;
  accent2: string;
  text: string;
  muted: string;
  dim: string;
  ok: string;
  wait: string;
  err: string;
  link: string;
  panel: string;
  glow: string;
}

/** What schema 2 adds: a background picture, the structured choices, a stylesheet and pictures. */
export interface ThemeLook {
  background: { image: string; fit: "cover" | "contain" | "tile"; dim: number; blur: number };
  layout: { messages: "plain" | "bubbles"; density: "compact" | "normal" | "roomy" };
  buttons: { style: "glass" | "solid" | "outline"; shape: "round" | "pill" | "square" };
  /** The stylesheet's file name, "" for none. */
  css: string;
  /** The pictures' file names. */
  assets: string[];
}

export interface Theme extends Partial<ThemeLook> {
  /** 1: the first round (JSON only, none of ThemeLook); 2: a package (ThemeLook filled in). */
  gary_theme: 1 | 2;
  name: string;
  author: string;
  description: string;
  version: string;
  scheme: "dark" | "light";
  colors: ThemeColors;
  fonts: { sans: string; mono: string; display: string };
  glass: { opacity: number; blur: number };
  radius: { control: number; card: number };
  pixels: { glow: number };
}

/** One theme as GET /v1/themes lists it. `theme` is null when the stored file has a `problem`. */
export interface ThemeEntry {
  id: string;
  source: "builtin" | "market" | "file";
  theme: Theme | null;
  repo?: string;
  path?: string;
  sha?: string;
  installed_at?: string;
  problem?: string;
  /** A theme with files: changes when the JSON or any file does (API 27). */
  rev?: string;
}

export interface ThemeList {
  active: string;
  schema: number;
  themes: ThemeEntry[];
}

export const DEFAULT_ID = "gary";

/** Gary's own theme: gary/themes/schema.py default_theme(), and docs/design/STYLE.md. */
export const DEFAULT_THEME: Theme = {
  gary_theme: 1,
  name: "Gary",
  author: "Gary",
  description: "Warm glass over a dark ground, orange accent.",
  version: "1.0",
  scheme: "dark",
  colors: {
    bg: "#0d0a08",
    accent: "#f2902b",
    accent2: "#ffb35c",
    text: "#efe9e3",
    muted: "#9a9089",
    dim: "#6d655f",
    ok: "#5bd68a",
    wait: "#8f78f0",
    err: "#ff7a66",
    link: "#6cb1ff",
    panel: "#281e18",
    glow: "#c9701f",
  },
  fonts: { sans: "jakarta", mono: "geist", display: "doto" },
  glass: { opacity: 0.55, blur: 22 },
  radius: { control: 10, card: 14 },
  pixels: { glow: 1 },
};

// --- shape checks --------------------------------------------------------------------------------

const COLOR_KEYS = Object.keys(DEFAULT_THEME.colors) as (keyof ThemeColors)[];
export const FONTS = {
  sans: ["jakarta", "system", "serif", "mono"],
  mono: ["geist", "system"],
  display: ["doto", "mono", "sans"],
} as const;
const NUMBERS = {
  glass: { opacity: [0, 1], blur: [0, 40] },
  radius: { control: [0, 16], card: [0, 24] },
  pixels: { glow: [0, 1] },
} as const;
const HEX = /^#[0-9a-fA-F]{6}$/;

/** Schema 2's choices, each (options, default): the defaults are Gary's own look. */
export const CHOICES = {
  background: { fit: [["cover", "contain", "tile"], "cover"] },
  layout: { messages: [["plain", "bubbles"], "bubbles"], density: [["compact", "normal", "roomy"], "normal"] },
  buttons: { style: [["glass", "solid", "outline"], "glass"], shape: [["round", "pill", "square"], "round"] },
} as const;
const BACKGROUND_NUMBERS = { dim: [0, 0.9], blur: [0, 40] } as const;
/** A file of a package: lower case, no folders, nothing hidden (schema.py _FILE). */
export const FILE_NAME = /^[a-z0-9][a-z0-9._-]{0,63}$/;
const fileName = (value: unknown): value is string =>
  typeof value === "string" && FILE_NAME.test(value) && !value.includes("..") && value !== "gary-theme.json";
export const PICTURE = /\.(png|jpe?g|webp)$/;

/** Gary's own look for everything schema 2 adds. */
export const DEFAULT_LOOK: ThemeLook = {
  background: { image: "", fit: "cover", dim: 0, blur: 0 },
  layout: { messages: "bubbles", density: "normal" },
  buttons: { style: "glass", shape: "round" },
  css: "",
  assets: [],
};

/** Schema 2's part of a theme, checked; null when anything in it is off. */
function checkLook(value: Record<string, unknown>): ThemeLook | null {
  const assets = value.assets ?? [];
  if (!Array.isArray(assets) || assets.length > 20) return null;
  if (!assets.every((name) => fileName(name) && PICTURE.test(name))) return null;
  if (new Set(assets).size !== assets.length) return null;
  const css = value.css ?? "";
  if (css !== "" && !(fileName(css) && css.endsWith(".css"))) return null;
  const out = structuredClone(DEFAULT_LOOK) as unknown as Record<string, Record<string, unknown>>;
  for (const [group, fields] of Object.entries(CHOICES)) {
    const given = value[group] ?? {};
    if (!isObject(given)) return null;
    for (const [key, choice] of Object.entries(given)) {
      const options = (fields as Record<string, readonly [readonly string[], string]>)[key]?.[0];
      if (options) {
        if (typeof choice !== "string" || !options.includes(choice)) return null;
        out[group][key] = choice;
      } else if (group === "background" && key in BACKGROUND_NUMBERS) {
        const [low, high] = BACKGROUND_NUMBERS[key as keyof typeof BACKGROUND_NUMBERS];
        if (typeof choice !== "number" || !Number.isFinite(choice) || choice < low || choice > high) return null;
        out[group][key] = choice;
      } else if (group === "background" && key === "image") {
        if (choice !== "" && !(typeof choice === "string" && assets.includes(choice))) return null;
        out[group][key] = choice;
      } else return null;
    }
  }
  return { ...(out as unknown as ThemeLook), css, assets: [...assets] as string[] };
}

/** A theme's schema 2 part, Gary's own for a round-one theme. */
export function lookOf(theme: Theme): ThemeLook {
  return {
    background: theme.background ?? DEFAULT_LOOK.background,
    layout: theme.layout ?? DEFAULT_LOOK.layout,
    buttons: theme.buttons ?? DEFAULT_LOOK.buttons,
    css: theme.css ?? "",
    assets: theme.assets ?? [],
  };
}

/** Whether a theme carries files the app has to fetch (a stylesheet or a background picture). */
export function hasFiles(theme: Theme | null | undefined): boolean {
  return Boolean(theme && (theme.css || theme.background?.image));
}

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const text = (value: unknown, most: number): string | null =>
  typeof value === "string" && value.length <= most ? value : null;

/**
 * A theme as the daemon sends it, checked for shape: every colour a hex colour, every number a
 * finite number in its range, every font from the list. Returns a clean copy with nothing else
 * in it, or null. `own` for Gary's own theme, the only one that may carry his name.
 */
export function checkTheme(value: unknown, own = false): Theme | null {
  if (!isObject(value) || (value.gary_theme !== 1 && value.gary_theme !== 2)) return null;
  const look = value.gary_theme === 2 ? checkLook(value) : null;
  if (value.gary_theme === 2 && !look) return null;
  const name = text(value.name, 40);
  const author = text(value.author, 40);
  const description = text(value.description ?? "", 140);
  const version = text(value.version ?? "1.0", 14);
  if (!name || author === null || description === null || version === null) return null;
  // a name or an author that passes for Gary is the daemon's to refuse; one it let through (an
  // older daemon, a file changed under it) is still not worn or shown here. Gary's own may.
  if (!own && themeNameProblem(name, author)) return null;
  if (value.scheme !== "dark" && value.scheme !== "light") return null;
  const colors = value.colors;
  const fonts = value.fonts;
  if (!isObject(colors) || !isObject(fonts)) return null;
  const clean = {} as ThemeColors;
  for (const key of COLOR_KEYS) {
    const colour = colors[key];
    if (typeof colour !== "string" || !HEX.test(colour)) return null;
    clean[key] = colour.toLowerCase();
  }
  const font = {} as Theme["fonts"];
  for (const key of Object.keys(FONTS) as (keyof typeof FONTS)[]) {
    const choice = fonts[key];
    if (typeof choice !== "string" || !(FONTS[key] as readonly string[]).includes(choice)) return null;
    font[key] = choice;
  }
  const numbers: Record<string, Record<string, number>> = {};
  for (const [group, fields] of Object.entries(NUMBERS)) {
    const given = value[group];
    if (!isObject(given)) return null;
    numbers[group] = {};
    for (const [key, [low, high]] of Object.entries(fields)) {
      const n = given[key];
      if (typeof n !== "number" || !Number.isFinite(n) || n < low || n > high) return null;
      numbers[group][key] = n;
    }
  }
  return {
    gary_theme: value.gary_theme,
    ...(look ?? {}),
    name,
    author,
    description,
    version,
    scheme: value.scheme,
    colors: clean,
    fonts: font,
    glass: numbers.glass as Theme["glass"],
    radius: numbers.radius as Theme["radius"],
    pixels: numbers.pixels as Theme["pixels"],
  };
}

/** The theme of a list entry that can be applied, or null (a `problem`, or a bad shape). */
export function usable(entry: ThemeEntry | undefined | null): Theme | null {
  if (!entry || entry.problem) return null;
  return checkTheme(entry.theme, isOwn(entry));
}

/** Gary's own theme as the daemon lists it. */
export function isOwn(entry: ThemeEntry): boolean {
  return entry.id === DEFAULT_ID && entry.source === "builtin";
}

/** Why an entry may not be used or shown under its own name: the daemon's `problem`, or its name
 * or author passes for Gary or his own look (the daemon's rule, held here as well). */
export function entryProblem(entry: ThemeEntry): string | null {
  if (entry.problem) return entry.problem;
  if (isOwn(entry) || !isObject(entry.theme)) return null;
  return themeNameProblem(entry.theme.name, entry.theme.author);
}

// --- colours -------------------------------------------------------------------------------------

export function rgbOf(hex: string): RGB {
  const n = parseInt(hex.slice(1), 16);
  return [n >> 16, (n >> 8) & 255, n & 255];
}

export function hexOf([r, g, b]: RGB): string {
  return `#${[r, g, b].map((c) => Math.round(c).toString(16).padStart(2, "0")).join("")}`;
}

/** `share` of b into a. */
export function mixRgb(a: RGB, b: RGB, share: number): RGB {
  return [0, 1, 2].map((i) => Math.round(a[i] + (b[i] - a[i]) * share)) as RGB;
}

/** WCAG relative luminance, as schema.py works it out. */
export function luminance([r, g, b]: RGB): number {
  const channel = (v: number) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

export function contrast(a: RGB, b: RGB): number {
  const [x, y] = [luminance(a), luminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

/** The theme colours' own tokens. */
const BASE: Record<string, keyof ThemeColors> = {
  bg: "bg",
  o: "accent",
  o2: "accent2",
  txt: "text",
  mut: "muted",
  dim: "dim",
  ok: "ok",
  wait: "wait",
  err: "err",
  link: "link",
  panel: "panel",
  glow: "glow",
};

type Anchor = keyof typeof BASE | "hi" | "lo" | "white" | "black" | "shade" | "ink" | "night";
type Derived = readonly [value: string, a: Anchor, b: Anchor, share: number];

/**
 * The rest of the look, from dark to light within each group. In Gary's own theme a token is
 * exactly `value`; in any other it is `share` of b into a. The shares were fitted to Gary's own
 * colours, so the same mix of another theme's colours plays the same part.
 */
export const DERIVED: Record<string, Derived> = {
  "txt-soft": ["#d6cabf", "txt", "mut", 0.349],
  "txt-warm": ["#e8dccf", "txt", "glow", 0.106],
  "txt-low": ["#c9bfb7", "txt", "mut", 0.47],
  "txt-rail": ["#cfc4ba", "txt", "mut", 0.417],
  "txt-ph": ["#a3978d", "txt", "mut", 0.925],
  "txt-pill": ["#d8cdc3", "txt", "mut", 0.315],
  "txt-greet": ["#dccfc3", "txt", "mut", 0.293],
  "txt-list": ["#d9cfc6", "txt", "mut", 0.292],
  "txt-md": ["#e6ddd4", "txt", "mut", 0.137],
  "txt-bub": ["#f6efe8", "txt", "hi", 0.252],
  "txt-hi": ["#f1ece6", "txt", "hi", 0.119],
  "txt-step": ["#bfb3a8", "txt", "mut", 0.611],
  "txt-art": ["#b9aca0", "txt", "mut", 0.69],
  "txt-js": ["#cdb9a6", "txt", "mut", 0.544],
  "txt-ask": ["#ead6cc", "txt", "err", 0.174],
  "txt-todo": ["#fff3ea", "o2", "hi", 0.866],
  "cwin-txt": ["#a8a29b", "txt", "dim", 0.543],
  "seg-on": ["#f4efe9", "txt", "hi", 0.249],
  "gen-end": ["#d9d3cd", "txt", "dim", 0.168],
  "on-hi": ["#1b1714", "bg", "dim", 0.142],
  "o-deep": ["#e5781a", "o", "glow", 0.528],
  "o-end": ["#ef8a24", "o", "glow", 0.14],
  "o-text": ["#ffbf7a", "o2", "hi", 0.179],
  "o-code": ["#ffcf99", "o2", "hi", 0.373],
  "o-pale": ["#ffd2a0", "o2", "hi", 0.416],
  "o-pale2": ["#ffd2a1", "o2", "hi", 0.421],
  "o-pale3": ["#ffd29e", "o2", "hi", 0.405],
  "o-knob": ["#ffe2c2", "o2", "hi", 0.624],
  "o-dot": ["#b9671f", "panel", "glow", 0.899],
  "o-umber": ["#a95c1b", "bg", "glow", 0.824],
  "o-ember": ["#c2621c", "bg", "glow", 0.939],
  "o-flare": ["#ffaa50", "o", "o2", 0.762],
  "o-line": ["#f2a05a", "o", "o2", 0.754],
  "o-done": ["#ffe0a6", "o2", "hi", 0.479],
  "o-ring": ["#ffc88c", "o2", "hi", 0.291],
  "o-spark": ["#fff3e4", "o2", "hi", 0.836],
  "o-nebula": ["#ff9a3d", "o", "o2", 0.369],
  "tint": ["#ffecdc", "o", "hi", 0.834],
  "tint2": ["#ffdcc0", "o", "hi", 0.7],
  "hl": ["#fff0e1", "o2", "white", 0.814],
  "hl-act": ["#ffc896", "o2", "white", 0.342],
  "on-o": ["#1d1007", "o", "ink", 0.881],
  "on-logo": ["#1a1006", "o", "ink", 0.891],
  "ramp0": ["#78340e", "glow", "lo", 0.436],
  "ramp1": ["#a04c14", "glow", "lo", 0.234],
  "ramp2": ["#c2621c", "glow", "lo", 0.057],
  "wave3": ["#6e3410", "glow", "lo", 0.473],
  "use1": ["#5c3216", "bg", "glow", 0.416],
  "use2": ["#94501d", "bg", "glow", 0.713],
  "use3": ["#d27424", "glow", "o", 0.196],
  "haze0": ["#5a2a10", "night", "glow", 0.387],
  "haze1": ["#3a1e0f", "night", "glow", 0.23],
  "haze2": ["#1e120b", "night", "glow", 0.088],
  "haze-flat": ["#5a2a10", "bg", "glow", 0.387],
  "err-text": ["#ffab9c", "err", "hi", 0.36],
  "err-soft": ["#ffc4b8", "err", "hi", 0.545],
  "err-pale": ["#ffd0c6", "err", "hi", 0.636],
  "err-mid": ["#ff8a7a", "err", "hi", 0.126],
  "ok-text": ["#8fe3ae", "ok", "hi", 0.314],
  "ok-pale": ["#c4f0d4", "ok", "hi", 0.637],
  "ok-flow": ["#78f0a5", "ok", "hi", 0.212],
  "wait-text": ["#bfb2ff", "wait", "hi", 0.433],
  "glass2": ["#18120e", "bg", "panel", 0.399],
  "deep": ["#080605", "bg", "lo", 0.387],
  "deeper": ["#050302", "bg", "lo", 0.667],
  "sunk": ["#0a0806", "bg", "lo", 0.225],
  "well": ["#140f0c", "bg", "panel", 0.255],
  "tip-end": ["#1c1510", "bg", "panel", 0.544],
  "tip-top": ["#2c211a", "panel", "txt", 0.015],
  "greet-bg": ["#140e0a", "bg", "panel", 0.217],
  "side-bg": ["#1a130e", "bg", "panel", 0.453],
  "pane-bg": ["#140f0b", "bg", "panel", 0.243],
  "hint-bg": ["#14100c", "bg", "panel", 0.269],
  "stage-bg": ["#18100b", "bg", "panel", 0.336],
  "hold-bg": ["#120d09", "bg", "panel", 0.152],
  "quiffy-bg": ["#16100c", "bg", "panel", 0.308],
  "art-bg": ["#120d0a", "bg", "panel", 0.164],
  "pop-top": ["#2a1f19", "panel", "txt", 0.007],
  "pop-end": ["#1a130f", "bg", "panel", 0.464],
  "cfocus": ["#0f0d0c", "bg", "dim", 0.032],
  "art-kind": ["#17110d", "bg", "panel", 0.354],
  "cwin": ["#2b2622", "bg", "dim", 0.307],
  "ctabs": ["#171412", "bg", "txt", 0.045],
  "idle": ["#4a423c", "panel", "dim", 0.502],
};

/** Fixed on purpose: the memory types and the code highlighting keep their hues in every theme. */
export const KEPT: Record<string, string> = {
  "mem-exp": "#f2902b",
  "mem-world": "#e8cfa0",
  "mem-obs": "#5fbfae",
  "mem-exp-text": "#ffbf7a",
  "mem-obs-text": "#8fd6c9",
  "syn-str": "#c8e3a0",
  "syn-type": "#d9a3ff",
  "syn-title": "#f6d7b0",
};

/**
 * The extra anchors: towards the text (`hi`), towards the ground (`lo`), shadows, text on the
 * accent, and `night`: the ground of the 3D memory picture, whose light is added up and so needs
 * a dark ground (the theme's own in a dark theme, its text colour made deeper in a light one).
 */
function anchors(theme: Theme): Record<Anchor, RGB> {
  const c = Object.fromEntries(Object.entries(BASE).map(([token, key]) => [token, rgbOf(theme.colors[key])]));
  const light = theme.scheme === "light";
  const white: RGB = [255, 255, 255];
  const black: RGB = [0, 0, 0];
  const accent = c.o;
  return {
    ...(c as Record<keyof typeof BASE, RGB>),
    hi: light ? c.txt : white,
    lo: light ? white : black,
    white,
    black,
    shade: light ? mixRgb(c.bg, c.txt, 0.45) : black,
    ink: contrast(accent, black) >= contrast(accent, white) ? black : white,
    night: light ? mixRgb(c.txt, black, 0.3) : c.bg,
  };
}

/** A kept colour on this ground: as it is, or darker (lighter on a dark one) until it reads. */
export function readable(colour: RGB, ground: RGB, least = 3): RGB {
  let out = colour;
  const towards: RGB = luminance(ground) > 0.4 ? [0, 0, 0] : [255, 255, 255];
  for (let step = 1; step <= 20 && contrast(out, ground) < least; step++) out = mixRgb(colour, towards, step * 0.05);
  return out;
}

function sameAsDefault(theme: Theme): boolean {
  const d = DEFAULT_THEME;
  return (
    theme.scheme === d.scheme &&
    COLOR_KEYS.every((key) => theme.colors[key] === d.colors[key]) &&
    theme.fonts.sans === d.fonts.sans &&
    theme.fonts.mono === d.fonts.mono &&
    theme.fonts.display === d.fonts.display &&
    theme.glass.opacity === d.glass.opacity &&
    theme.glass.blur === d.glass.blur &&
    theme.radius.control === d.radius.control &&
    theme.radius.card === d.radius.card &&
    theme.pixels.glow === d.pixels.glow &&
    JSON.stringify(lookOf(theme)) === JSON.stringify(DEFAULT_LOOK)
  );
}

/** Every colour token of a theme. `exact`: Gary's own colours as they are (his theme only). */
export function palette(theme: Theme, exact = sameAsDefault(theme)): Record<string, RGB> {
  const a = anchors(theme);
  const out: Record<string, RGB> = {};
  for (const token of [...Object.keys(BASE), "hi", "lo", "shade", "night"] as Anchor[]) out[token] = a[token];
  for (const [token, [value, x, y, share]] of Object.entries(DERIVED)) {
    out[token] = exact ? rgbOf(value) : mixRgb(a[x], a[y], share);
  }
  for (const [token, value] of Object.entries(KEPT)) {
    out[token] = theme.scheme === "light" ? readable(rgbOf(value), a.bg) : rgbOf(value);
  }
  return out;
}

const FONT_VARS: Record<string, Record<string, string>> = {
  sans: { jakarta: "var(--font-jakarta)", system: "var(--font-system)", serif: "var(--font-serif)", mono: "var(--mono)" },
  mono: { geist: "var(--font-geist)", system: "var(--font-sysmono)" },
  display: { doto: "var(--font-doto)", mono: "var(--mono)", sans: "var(--sans)" },
};

const num = (n: number) => String(Math.round(n * 1000) / 1000);

/** The CSS variables of a theme, name -> value, for the root element. */
export function cssVariables(theme: Theme): Record<string, string> {
  const vars: Record<string, string> = {};
  for (const [token, rgb] of Object.entries(palette(theme))) {
    vars[`--${token}`] = hexOf(rgb);
    vars[`--${token}-rgb`] = rgb.join(", ");
  }
  vars["--sans"] = FONT_VARS.sans[theme.fonts.sans];
  vars["--mono"] = FONT_VARS.mono[theme.fonts.mono];
  vars["--dot"] = FONT_VARS.display[theme.fonts.display];
  const d = DEFAULT_THEME;
  vars["--glass-a"] = num(theme.glass.opacity);
  // the lower stop of the glass gradient: .5 where the upper one is .55
  vars["--glass-a2"] = theme.glass.opacity === d.glass.opacity ? "0.5" : num((theme.glass.opacity * 0.5) / 0.55);
  vars["--blur"] = `${num(theme.glass.blur)}px`;
  vars["--rk"] = num(theme.radius.control / d.radius.control);
  vars["--rk-card"] = num(theme.radius.card / d.radius.card);
  // the composer's pickers on a phone: room for a label in a monospace font
  vars["--pill-max"] = theme.fonts.sans === "mono" ? "150px" : "110px";
  // the veil over a background picture, and its blur (lib/look.ts puts the picture in)
  const { background } = lookOf(theme);
  if (background.image) {
    vars["--bg-dim"] = num(background.dim);
    vars["--bg-blur"] = `${num(background.blur)}px`;
  }
  return vars;
}

/**
 * The structured choices as attributes of the root element, only where they are not Gary's own
 * (styles.css draws them; no stylesheet of the theme is needed). The values come from CHOICES.
 */
export function rootAttributes(theme: Theme): Record<string, string> {
  const { layout, buttons, background } = lookOf(theme);
  const d = DEFAULT_LOOK;
  const attrs: Record<string, string> = {};
  if (layout.messages !== d.layout.messages) attrs["data-messages"] = layout.messages;
  if (layout.density !== d.layout.density) attrs["data-density"] = layout.density;
  if (buttons.style !== d.buttons.style) attrs["data-buttons"] = buttons.style;
  if (buttons.shape !== d.buttons.shape) attrs["data-shape"] = buttons.shape;
  if (background.image && background.fit !== d.background.fit) attrs["data-bgfit"] = background.fit;
  return attrs;
}

/** The attributes rootAttributes may set, and their values (public/theme-boot.js checks the same). */
export const ROOT_ATTRIBUTES: Record<string, readonly string[]> = {
  "data-messages": ["plain"],
  "data-density": ["compact", "roomy"],
  "data-buttons": ["solid", "outline"],
  "data-shape": ["pill", "square"],
  "data-bgfit": ["contain", "tile"],
};

/** What may be stored and applied before the first paint (public/theme-boot.js checks the same). */
export const VAR_NAME = /^--[a-z][a-z0-9-]{0,40}$/;
export const VAR_VALUE = /^(#[0-9a-f]{6}|\d{1,3}, \d{1,3}, \d{1,3}|\d{1,3}(\.\d{1,3})?(px)?|var\(--[a-z][a-z-]{0,20}\))$/;

// --- applying -------------------------------------------------------------------------------------

export const STORE_KEY = "gary.theme";

interface Stored {
  v: 1;
  id: string;
  theme: Theme;
  scheme: "dark" | "light";
  bg: string;
  vars: Record<string, string>;
  /** The structured choices (rootAttributes); an older theme-boot.js ignores them. */
  attrs?: Record<string, string>;
  /** The theme's rev when it has files (lib/look.ts keeps them under it). */
  rev?: string;
}

type KeyValue = Pick<Storage, "getItem" | "setItem" | "removeItem">;

function storage(): KeyValue | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

let currentId = DEFAULT_ID;
let currentRev = "";
let currentTheme: Theme = DEFAULT_THEME;
let currentPalette: Record<string, RGB> = palette(DEFAULT_THEME);
let previewing: string | null = null;
let stamp = 0;
const listeners = new Set<() => void>();

/** The theme the canvases draw with now. */
export function activeTheme(): { id: string; rev: string; theme: Theme; previewing: string | null } {
  return { id: currentId, rev: currentRev, theme: currentTheme, previewing };
}

/** A colour token as [r, g, b] (`o`, `glow`, `mem-world` ...). */
export function colour(token: string): RGB {
  return currentPalette[token] ?? currentPalette.txt;
}

/** A colour token as CSS: `rgba(r,g,b,alpha)`, for canvases. */
export function rgba(token: string, alpha = 1): string {
  const [r, g, b] = colour(token);
  return `rgba(${r},${g},${b},${alpha})`;
}

/** A kept colour as it is, for a picture on a dark ground of its own (the 3D memory picture). */
export function keptColour(token: string): RGB {
  return KEPT[token] ? rgbOf(KEPT[token]) : colour(token);
}

/** The theme's colour for words and marks on this ground. The 3D memory picture is dark in every
 * theme (`night`): there it is the theme's text where that is light, else its light ground. */
export function inkOn(ground: "night" | "bg"): RGB {
  const text = colour("txt");
  return Math.abs(luminance(text) - luminance(colour(ground))) > 0.3 ? text : colour("bg");
}

/** Whether the app wears Gary's own look (shaders keep their exact numbers then). */
export function isDefaultLook(): boolean {
  return sameAsDefault(currentTheme);
}

/** How strong the dithered light is (the theme's `pixels.glow`, 0 draws none). */
export function glowStrength(): number {
  return currentTheme.pixels.glow;
}

export function onThemeChange(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

/** A number that changes whenever the theme does (hooks.ts useThemeStamp). */
export function themeStamp(): number {
  return stamp;
}

function setVariables(theme: Theme, root: HTMLElement): Stored {
  const vars = cssVariables(theme);
  for (const name of LOOK_VARS) if (!(name in vars)) root.style.removeProperty(name);
  for (const [name, value] of Object.entries(vars)) {
    if (VAR_NAME.test(name) && VAR_VALUE.test(value)) root.style.setProperty(name, value);
  }
  root.style.setProperty("color-scheme", theme.scheme);
  const attrs = rootAttributes(theme);
  for (const [name, values] of Object.entries(ROOT_ATTRIBUTES)) {
    const value = attrs[name];
    if (value !== undefined && values.includes(value)) root.setAttribute(name, value);
    else root.removeAttribute(name);
  }
  return { v: 1, id: currentId, theme, scheme: theme.scheme, bg: theme.colors.bg, vars, attrs, rev: currentRev };
}

/** Variables only some themes set: taken off again when the next one does not. */
const LOOK_VARS = ["--bg-dim", "--bg-blur"];

function setMeta(name: string, content: string) {
  if (typeof document === "undefined") return;
  let meta = document.head.querySelector<HTMLMetaElement>(`meta[name="${name}"]`);
  if (!meta) {
    meta = document.createElement("meta");
    meta.name = name;
    document.head.appendChild(meta);
  }
  meta.content = content;
}

function changed() {
  stamp++;
  for (const fn of [...listeners]) fn();
}

/**
 * Make `theme` the look of the app: the variables on the root element, `color-scheme`, the
 * theme-color, the canvases. Kept for the next start unless it is a preview.
 */
export function applyTheme(
  id: string,
  value: unknown,
  options: { preview?: boolean; rev?: string; judged?: boolean } = {},
): boolean {
  // `judged`: the caller has held the name rule already (the iPhone app hands its memory picture
  // the theme it wears, Gary's own included, under one id)
  const theme = checkTheme(value, id === DEFAULT_ID || options.judged === true);
  if (!theme) return false;
  const rev = typeof options.rev === "string" && /^[0-9a-f]{1,64}$/.test(options.rev) ? options.rev : "";
  const same = id === currentId && rev === currentRev && JSON.stringify(theme) === JSON.stringify(currentTheme);
  const wasPreview = previewing;
  previewing = options.preview ? id : null;
  currentId = id;
  currentRev = rev;
  currentTheme = theme;
  currentPalette = palette(theme);
  if (typeof document !== "undefined") {
    const stored = setVariables(theme, document.documentElement);
    setMeta("color-scheme", theme.scheme);
    setMeta("theme-color", theme.colors.bg);
    if (!options.preview) {
      try {
        storage()?.setItem(STORE_KEY, JSON.stringify(stored));
      } catch {
        /* storage full or not allowed: it still applies until the window closes */
      }
    }
  }
  if (!same || wasPreview !== previewing) changed();
  return true;
}

/** Back to Gary's own theme and forget the stored one: disconnect, another daemon, sign-out. */
export function resetTheme() {
  storage()?.removeItem(STORE_KEY);
  previewing = null;
  if (typeof document !== "undefined") {
    const root = document.documentElement;
    for (const name of [...Object.keys(cssVariables(DEFAULT_THEME)), ...LOOK_VARS]) root.style.removeProperty(name);
    for (const name of Object.keys(ROOT_ATTRIBUTES)) root.removeAttribute(name);
    root.style.removeProperty("color-scheme");
    setMeta("color-scheme", "dark");
    setMeta("theme-color", DEFAULT_THEME.colors.bg);
  }
  const was = currentId !== DEFAULT_ID || currentTheme !== DEFAULT_THEME;
  currentId = DEFAULT_ID;
  currentRev = "";
  currentTheme = DEFAULT_THEME;
  currentPalette = palette(DEFAULT_THEME);
  if (was) changed();
}

/** The theme stored by the last start, for the canvases (theme-boot.js has set the variables). */
export function restoreTheme(): void {
  try {
    const raw = storage()?.getItem(STORE_KEY);
    if (!raw) return;
    const stored = JSON.parse(raw) as Partial<Stored>;
    const theme = checkTheme(stored.theme, stored.id === DEFAULT_ID);
    if (!theme || typeof stored.id !== "string") return;
    currentId = stored.id;
    currentRev = typeof stored.rev === "string" ? stored.rev : "";
    currentTheme = theme;
    currentPalette = palette(theme);
  } catch {
    /* a broken entry: the default */
  }
}
restoreTheme();

/**
 * The theme a list says to wear: its `active` entry when that can be applied, else Gary's own.
 * A preview in progress is left alone (a revalidation must not end it), unless `ending`: a
 * change the person made (Use, Keep, Remove) ends it.
 */
export function followList(list: ThemeList | null | undefined, ending = false): void {
  if (ending) previewing = null;
  if (!list || previewing) return;
  if (plain) {
    applyTheme(DEFAULT_ID, DEFAULT_THEME);
    return;
  }
  const entry = list.themes.find((t) => t.id === list.active);
  const theme = usable(entry);
  if (theme && entry) applyTheme(entry.id, theme, { rev: entry.rev });
  else applyTheme(DEFAULT_ID, DEFAULT_THEME);
}

let plain = false;

/**
 * The way back (lib/look.ts: a shortcut, the URL flag `?plain`): this window wears Gary's own
 * theme whatever Gary says, until `wearPlain(false)`. Nothing is changed on Gary.
 */
export function wearPlain(on: boolean, list?: ThemeList | null): void {
  if (plain === on) return;
  plain = on;
  previewing = null;
  if (on) applyTheme(DEFAULT_ID, DEFAULT_THEME);
  else if (list) followList(list);
  changed();
}

export function isPlain(): boolean {
  return plain;
}

/** Leave a preview: back to what the list says, or to the theme worn before it. */
export function endPreview(
  list: ThemeList | null | undefined,
  before: { id: string; rev?: string; theme: Theme },
): void {
  previewing = null;
  if (list) followList(list);
  else applyTheme(before.id, before.theme, { rev: before.rev });
}
