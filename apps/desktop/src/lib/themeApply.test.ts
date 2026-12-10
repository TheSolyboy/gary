// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  DEFAULT_ID,
  DEFAULT_THEME,
  STORE_KEY,
  activeTheme,
  applyTheme,
  checkTheme,
  colour,
  cssVariables,
  endPreview,
  followList,
  onThemeChange,
  resetTheme,
  restoreTheme,
  usable,
  type Theme,
  type ThemeList,
} from "./theme";

const root = () => document.documentElement;
const BOOT = readFileSync(join(import.meta.dirname, "../../public/theme-boot.js"), "utf8");

const PAPER: Theme = {
  ...DEFAULT_THEME,
  name: "Paper",
  author: "TheSolyboy",
  scheme: "light",
  colors: {
    ...DEFAULT_THEME.colors,
    bg: "#f4efe6",
    accent: "#b4541a",
    accent2: "#87401a",
    text: "#2a211b",
    muted: "#6e6660",
    dim: "#928a84",
    panel: "#e9e3dc",
    glow: "#c97f53",
  },
  glass: { opacity: 0.7, blur: 12 },
  radius: { control: 8, card: 12 },
  pixels: { glow: 0.5 },
};

const list = (active: string, themes: ThemeList["themes"]): ThemeList => ({ active, schema: 1, themes });
const gary = { id: "gary", source: "builtin" as const, theme: DEFAULT_THEME };

afterEach(() => {
  resetTheme();
  localStorage.clear();
  root().removeAttribute("style");
});

describe("checking a theme's shape", () => {
  it("takes the daemon's full theme and returns a clean copy", () => {
    const theme = checkTheme({ ...PAPER, extra: "<script>" });
    expect(theme).not.toBeNull();
    expect(theme).not.toHaveProperty("extra");
    expect(theme!.colors.bg).toBe("#f4efe6");
  });

  it.each([
    ["a colour that is not hex", { colors: { ...PAPER.colors, bg: "red" } }],
    ["a colour with a url in it", { colors: { ...PAPER.colors, bg: "url(https://x.example/a.png)" } }],
    ["a colour of the wrong length", { colors: { ...PAPER.colors, text: "#fff" } }],
    ["a missing colour", { colors: { ...PAPER.colors, glow: undefined } }],
    ["a huge number", { radius: { control: 1e9, card: 12 } }],
    ["a negative number", { glass: { opacity: -1, blur: 12 } }],
    ["a number that is not finite", { glass: { opacity: Number.NaN, blur: 12 } }],
    ["a number as text", { pixels: { glow: "1" } }],
    ["a font not on the list", { fonts: { ...PAPER.fonts, sans: "Comic Sans" } }],
    ["a font that is css", { fonts: { ...PAPER.fonts, mono: "x; background: url(y)" } }],
    ["another schema", { gary_theme: 3 }],
    ["another scheme", { scheme: "dim" }],
  ])("refuses %s", (_, change) => {
    expect(checkTheme({ ...PAPER, ...change })).toBeNull();
  });

  it("an entry with a problem is never usable, whatever its theme says", () => {
    expect(usable({ id: "file/x", source: "file", theme: null, problem: "colors.bg: must look like #1a2b3c" })).toBeNull();
    expect(usable({ id: "file/x", source: "file", theme: PAPER, problem: "changed by hand" })).toBeNull();
    expect(usable({ id: "file/x", source: "file", theme: PAPER })).not.toBeNull();
  });
});

describe("applying a theme", () => {
  it("sets known variables on the root element only, the scheme and the theme-color", () => {
    const changed = vi.fn();
    const stop = onThemeChange(changed);
    expect(applyTheme("gary-themes/paper", PAPER)).toBe(true);
    stop();
    expect(root().style.getPropertyValue("--bg")).toBe("#f4efe6");
    expect(root().style.getPropertyValue("--o-rgb")).toBe("180, 84, 26");
    expect(root().style.getPropertyValue("--glass-a")).toBe("0.7");
    expect(root().style.getPropertyValue("--rk")).toBe("0.8");
    expect(root().style.getPropertyValue("color-scheme")).toBe("light");
    expect(document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')!.content).toBe("#f4efe6");
    expect(document.body.getAttribute("style")).toBeNull();
    // every property set is a custom property or color-scheme, nothing else
    for (let i = 0; i < root().style.length; i++) expect(root().style[i]).toMatch(/^(--[a-z0-9-]+|color-scheme)$/);
    expect(changed).toHaveBeenCalledTimes(1);
    // the canvases read the same colours
    expect(colour("bg")).toEqual([244, 239, 230]);
    expect(activeTheme().id).toBe("gary-themes/paper");
  });

  it("refuses a broken theme and leaves the look alone", () => {
    applyTheme("gary-themes/paper", PAPER);
    expect(applyTheme("bad", { ...PAPER, colors: { ...PAPER.colors, bg: "javascript:alert(1)" } })).toBe(false);
    expect(activeTheme().id).toBe("gary-themes/paper");
    expect(root().style.getPropertyValue("--bg")).toBe("#f4efe6");
  });

  it("follows the list: the active entry, or Gary's own when it is missing or broken", () => {
    followList(list("gary-themes/paper", [gary, { id: "gary-themes/paper", source: "market", theme: PAPER }]));
    expect(activeTheme().id).toBe("gary-themes/paper");
    followList(list("file/broken", [gary, { id: "file/broken", source: "file", theme: null, problem: "not JSON" }]));
    expect(activeTheme().id).toBe(DEFAULT_ID);
    expect(root().style.getPropertyValue("--bg")).toBe("#0d0a08");
    followList(list("gone", [gary]));
    expect(activeTheme().id).toBe(DEFAULT_ID);
  });

  it("a preview is not kept, and Back returns to what the list says", () => {
    followList(list("gary", [gary]));
    applyTheme("gary-themes/paper", PAPER, { preview: true });
    expect(activeTheme().previewing).toBe("gary-themes/paper");
    expect(root().style.getPropertyValue("--bg")).toBe("#f4efe6");
    expect(JSON.parse(localStorage.getItem(STORE_KEY)!).id).toBe("gary");
    // a revalidation during the preview does not end it
    followList(list("gary", [gary]));
    expect(activeTheme().previewing).toBe("gary-themes/paper");
    endPreview(list("gary", [gary]), { id: "gary", theme: DEFAULT_THEME });
    expect(activeTheme()).toMatchObject({ id: "gary", previewing: null });
    expect(root().style.getPropertyValue("--bg")).toBe("#0d0a08");
  });

  it("disconnect forgets it: the default, and nothing stored", () => {
    applyTheme("gary-themes/paper", PAPER);
    resetTheme();
    expect(localStorage.getItem(STORE_KEY)).toBeNull();
    expect(root().style.getPropertyValue("--bg")).toBe("");
    expect(activeTheme().id).toBe(DEFAULT_ID);
    expect(colour("bg")).toEqual([13, 10, 8]);
  });
});

describe("before the first paint", () => {
  const boot = () => new Function(BOOT)();

  it("theme-boot.js puts the stored theme on, the same variables the app sets", () => {
    applyTheme("gary-themes/paper", PAPER);
    const stored = localStorage.getItem(STORE_KEY)!;
    root().removeAttribute("style");
    localStorage.setItem(STORE_KEY, stored);
    boot();
    for (const [name, value] of Object.entries(cssVariables(PAPER))) {
      expect(root().style.getPropertyValue(name), name).toBe(value);
    }
    expect(root().style.getPropertyValue("color-scheme")).toBe("light");
    // and the canvases start from it too
    resetThemeKeepingStorage(stored);
    restoreTheme();
    expect(activeTheme().id).toBe("gary-themes/paper");
  });

  it("nothing stored, or a broken entry: nothing is set", () => {
    boot();
    expect(root().getAttribute("style")).toBeNull();
    localStorage.setItem(STORE_KEY, "{not json");
    boot();
    expect(root().getAttribute("style")).toBeNull();
  });

  it("skips names and values that are not plain", () => {
    localStorage.setItem(
      STORE_KEY,
      JSON.stringify({
        v: 1,
        scheme: "light",
        bg: "#ffffff",
        vars: {
          "--bg": "#f4efe6",
          "--o": "url(https://x.example/leak)",
          "--sans": "var(--font-system)",
          "--rk": "1e9",
          "background-image": "url(https://x.example/a.png)",
          "--x": "expression(alert(1))",
        },
      }),
    );
    boot();
    expect(root().style.getPropertyValue("--bg")).toBe("#f4efe6");
    expect(root().style.getPropertyValue("--sans")).toBe("var(--font-system)");
    expect(root().style.getPropertyValue("--o")).toBe("");
    expect(root().style.getPropertyValue("--rk")).toBe("");
    expect(root().style.getPropertyValue("--x")).toBe("");
    expect(root().style.getPropertyValue("background-image")).toBe("");
  });
});

/** resetTheme() clears the storage; a new start keeps it. */
function resetThemeKeepingStorage(stored: string) {
  resetTheme();
  localStorage.setItem(STORE_KEY, stored);
}
