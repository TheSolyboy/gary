import { describe, expect, it } from "vitest";
import { dataUrl, jpeg, png, webp } from "./pictures.fixtures";
import {
  KEYFRAMES_PREFIX,
  checkFiles,
  cleanDeclaration,
  isWayBackKey,
  pictureOf,
  pixelBudget,
  plainFlag,
  splitDeclarations,
  unescapeCss,
} from "./look";
import {
  DEFAULT_LOOK,
  DEFAULT_THEME,
  ROOT_ATTRIBUTES,
  checkTheme,
  cssVariables,
  hasFiles,
  lookOf,
  palette,
  rootAttributes,
} from "./theme";

const PICTURES = { "bg.webp": "blob:http://127.0.0.1:1420/0b4a4f2e-1c55-4c1e-9a43-1f1f1f1f1f1f" };

describe("a theme's declarations, made safe", () => {
  it("undoes escapes as the browser reads them", () => {
    expect(unescapeCss("u\\72l(x)")).toBe("url(x)");
    expect(unescapeCss("\\75 \\72 l(")).toBe("url(");
    expect(unescapeCss('"\\201C"')).toBe('"\u201C"');
    expect(unescapeCss("\\0")).toBe("\ufffd");
  });

  it("splits a block into declarations, minding strings and brackets", () => {
    expect(splitDeclarations('color: red; content: "a;b"; --x: {a;b}; background: url("x;y.png") !important;')).toEqual([
      { name: "color", value: "red", important: false },
      { name: "content", value: '"a;b"', important: false },
      { name: "--x", value: "{a;b}", important: false },
      { name: "background", value: 'url("x;y.png")', important: true },
    ]);
  });

  it("turns a listed picture into the app's own blob", () => {
    expect(cleanDeclaration("background", 'url("bg.webp") center / cover', PICTURES)).toBe(
      `url("${PICTURES["bg.webp"]}") center / cover`,
    );
    expect(cleanDeclaration("--pic", "url(bg.webp)", PICTURES)).toBe(`url("${PICTURES["bg.webp"]}")`);
    expect(cleanDeclaration("mask-image", "url('bg.webp')", PICTURES)).toBe(`url("${PICTURES["bg.webp"]}")`);
  });

  it.each([
    ["another site", "background", 'url("https://evil.example/x.png")'],
    ["the app's own server", "background", 'url("/v1/themes")'],
    ["a picture not listed", "background", 'url("other.png")'],
    ["a protocol-relative url", "background", 'url("//evil.example/x")'],
    ["an escaped url()", "--x", "u\\72l(https://evil.example/x)"],
    ["escapes beside a url", "background", 'url("bg.webp") \\75rl(x)'],
    ["image-set", "background", 'image-set(url("bg.webp") 1x)'],
    ["-webkit-image-set", "background", '-webkit-image-set("bg.webp" 1x)'],
    ["src()", "background", 'src("bg.webp")'],
    ["image()", "background", 'image("bg.webp")'],
    ["cross-fade", "background", "cross-fade(red, blue)"],
    ["element()", "background", "element(#root)"],
    ["paint()", "background", "paint(x)"],
    ["expression()", "width", "expression(alert(1))"],
    ["behavior", "behavior", "url(x.htc)"],
    ["-moz-binding", "-moz-binding", "url(x.xml)"],
    ["a javascript: url", "--x", "javascript:alert(1)"],
    ["attr() with a type", "content", "attr(data-x url)"],
    ["a pointer picture", "cursor", 'url("bg.webp"), auto'],
    ["a large data: picture", "background", `url("data:image/png;base64,${"A".repeat(12000)}")`],
    ["a data: page", "background", 'url("data:text/html,<b>x</b>")'],
    ["an odd property name", "x;y", "red"],
  ])("leaves out %s", (_, name, value) => {
    expect(cleanDeclaration(name, value, PICTURES)).toBeNull();
  });

  it("keeps the ordinary", () => {
    expect(cleanDeclaration("color", "var(--o)", PICTURES)).toBe("var(--o)");
    expect(cleanDeclaration("content", "attr(title)", PICTURES)).toBe("attr(title)");
    expect(cleanDeclaration("background", "linear-gradient(180deg, #fff, #000)", PICTURES)).toBe(
      "linear-gradient(180deg, #fff, #000)",
    );
    const dot = dataUrl("image/png", png(2, 2));
    expect(cleanDeclaration("background", `url("${dot}")`, PICTURES)).toBe(`url("${dot}")`);
    expect(cleanDeclaration("cursor", "pointer", PICTURES)).toBe("pointer");
  });

  it("leaves out a data: picture that is animated, unreadable, not what it says, or over the package's pixels", () => {
    for (const address of [
      dataUrl("image/png", png(240, 80, "acTL")),
      dataUrl("image/webp", webp(240, 80, "flag")),
      "data:image/png;base64,iVBORw0KGgo=",
      dataUrl("image/png", jpeg(4, 4)),
    ]) {
      expect(cleanDeclaration("background", `url("${address}")`, PICTURES), address.slice(0, 40)).toBeNull();
    }
    // each address counts once against what the package may still cost
    const budget = pixelBudget(5000);
    const a = dataUrl("image/png", png(60, 60));
    const b = dataUrl("image/png", png(40, 40));
    expect(cleanDeclaration("background", `url("${a}")`, PICTURES, new Set(), budget)).not.toBeNull();
    expect(cleanDeclaration("background", `url("${a}")`, PICTURES, new Set(), budget)).not.toBeNull();
    expect(cleanDeclaration("background", `url("${b}")`, PICTURES, new Set(), budget)).toBeNull();
  });

  it("follows a theme's renamed keyframes in its animations, and only those", () => {
    const own = new Set(["rise", "glow"]);
    expect(cleanDeclaration("animation", "rise 1s ease, spin 2s", PICTURES, own)).toBe(`${KEYFRAMES_PREFIX}rise 1s ease, spin 2s`);
    expect(cleanDeclaration("animation-name", "glow", PICTURES, own)).toBe(`${KEYFRAMES_PREFIX}glow`);
    expect(cleanDeclaration("transition", "rise 1s", PICTURES, own)).toBe("rise 1s");
  });
});

describe("pictures from Gary", () => {
  const bytes = (...b: number[]) => new Uint8Array([...b, ...new Array(16).fill(0)]).buffer;
  const buffer = (b: Uint8Array) => b.slice().buffer;
  it("takes a picture whose bytes are what its type says", () => {
    expect(pictureOf("image/png", buffer(png(64, 64)))).toBeInstanceOf(Blob);
    expect(pictureOf("image/jpeg", buffer(jpeg(64, 64)))).toBeInstanceOf(Blob);
    expect(pictureOf("image/webp", buffer(webp(64, 64)))).toBeInstanceOf(Blob);
  });
  it("refuses an animated picture, one that cannot be read, and one too big", () => {
    expect(pictureOf("image/png", buffer(png(240, 80, "acTL")))).toBeNull();
    expect(pictureOf("image/webp", buffer(webp(240, 80, "anmf")))).toBeNull();
    expect(pictureOf("image/png", bytes(0x89, 0x50, 0x4e, 0x47))).toBeNull();
    expect(pictureOf("image/png", buffer(png(8192, 8192)))).toBeNull();
    expect(pictureOf("image/png", buffer(jpeg(64, 64)))).toBeNull();
  });
  it("refuses a picture that is not one, an SVG, or one too large", () => {
    expect(pictureOf("image/png", bytes(0xff, 0xd8, 0xff))).toBeNull();
    expect(pictureOf("image/svg+xml", new TextEncoder().encode("<svg/>").buffer)).toBeNull();
    expect(pictureOf("image/png", new ArrayBuffer(2 * 1024 * 1024 + 1))).toBeNull();
    expect(pictureOf("image/png", new ArrayBuffer(0))).toBeNull();
  });
});

describe("a theme's files, checked again wherever they came from", () => {
  const theme = (assets: string[]) => checkTheme({ ...DEFAULT_THEME, gary_theme: 2, name: "Pics", author: "x", assets, background: { image: assets[0] ?? "", fit: "cover", dim: 0, blur: 0 }, css: "", layout: { messages: "bubbles", density: "normal" }, buttons: { style: "glass", shape: "round" } })!;
  const blob = (b: Uint8Array, type = "image/png") => new Blob([b.slice()], { type });
  it("takes still pictures and says how many pixels they take", async () => {
    expect(await checkFiles({ css: "", pictures: { "a.png": blob(png(100, 10)) } }, theme(["a.png"]))).toBe(1000);
  });
  it("refuses an animated picture kept from an app before the rule", async () => {
    await expect(checkFiles({ css: "", pictures: { "bg.png": blob(png(240, 80, "acTL")) } }, theme(["bg.png"]))).rejects.toThrow(/bg\.png: it is animated/);
  });
  it("refuses pictures that together decode to more than the package may cost", async () => {
    const names = Array.from({ length: 20 }, (_, i) => `p${i}.png`);
    const pictures = Object.fromEntries(names.map((n) => [n, blob(png(8192, 4394))]));
    await expect(checkFiles({ css: "", pictures }, theme(names))).rejects.toThrow(/million pixels together/);
  });
});

describe("the way back", () => {
  const key = (over: Partial<KeyboardEvent>) => ({ ctrlKey: false, metaKey: false, shiftKey: false, altKey: false, code: "", ...over });
  it("is Ctrl or Cmd, Shift and the 0 key, whatever the layout makes of it", () => {
    expect(isWayBackKey(key({ ctrlKey: true, shiftKey: true, code: "Digit0" }))).toBe(true);
    expect(isWayBackKey(key({ metaKey: true, shiftKey: true, code: "Digit0" }))).toBe(true);
    expect(isWayBackKey(key({ ctrlKey: true, code: "Digit0" }))).toBe(false);
    expect(isWayBackKey(key({ ctrlKey: true, shiftKey: true, altKey: true, code: "Digit0" }))).toBe(false);
    expect(isWayBackKey(key({ ctrlKey: true, shiftKey: true, code: "Digit9" }))).toBe(false);
  });
  it("reads ?plain in the address", () => {
    expect(plainFlag("?plain")).toBe(true);
    expect(plainFlag("?a=1&plain=1")).toBe(true);
    expect(plainFlag("?plainly")).toBe(false);
    expect(plainFlag("")).toBe(false);
  });
});

const PACKAGE = {
  ...DEFAULT_THEME,
  gary_theme: 2,
  name: "Dusk",
  author: "someone",
  background: { image: "bg.webp", fit: "tile", dim: 0.35, blur: 4 },
  layout: { messages: "plain", density: "compact" },
  buttons: { style: "outline", shape: "pill" },
  css: "theme.css",
  assets: ["bg.webp", "mark.png"],
};

describe("schema 2 in the app", () => {
  it("takes a package and keeps its choices", () => {
    const theme = checkTheme(PACKAGE);
    expect(theme?.gary_theme).toBe(2);
    expect(lookOf(theme!)).toEqual({
      background: PACKAGE.background,
      layout: PACKAGE.layout,
      buttons: PACKAGE.buttons,
      css: "theme.css",
      assets: ["bg.webp", "mark.png"],
    });
    expect(hasFiles(theme)).toBe(true);
  });

  it("gives a round-one theme Gary's own choices and no files", () => {
    expect(lookOf(DEFAULT_THEME)).toEqual(DEFAULT_LOOK);
    expect(hasFiles(DEFAULT_THEME)).toBe(false);
    expect(rootAttributes(DEFAULT_THEME)).toEqual({});
  });

  it("a schema 2 theme with Gary's own everything is Gary's own look, colour for colour", () => {
    const own = checkTheme({ ...DEFAULT_THEME, gary_theme: 2, ...DEFAULT_LOOK }, true)!;
    expect(palette(own)).toEqual(palette(DEFAULT_THEME));
    expect(cssVariables(own)).toEqual(cssVariables(DEFAULT_THEME));
    expect(rootAttributes(own)).toEqual({});
  });

  it("puts the choices on the root as attributes, only those that differ, from the list", () => {
    const attrs = rootAttributes(checkTheme(PACKAGE)!);
    expect(attrs).toEqual({
      "data-messages": "plain",
      "data-density": "compact",
      "data-buttons": "outline",
      "data-shape": "pill",
      "data-bgfit": "tile",
    });
    for (const [name, value] of Object.entries(attrs)) expect(ROOT_ATTRIBUTES[name]).toContain(value);
    const vars = cssVariables(checkTheme(PACKAGE)!);
    expect(vars["--bg-dim"]).toBe("0.35");
    expect(vars["--bg-blur"]).toBe("4px");
  });

  it.each([
    ["a choice not on the list", { layout: { messages: "cards" } }],
    ["a key it does not know", { buttons: { glow: "on" } }],
    ["a dim too strong", { background: { image: "bg.webp", dim: 0.95 } }],
    ["a blur too large", { background: { image: "bg.webp", blur: 41 } }],
    ["a background picture not in assets", { background: { image: "other.webp" } }],
    ["a stylesheet not ending in .css", { css: "theme.txt" }],
    ["a stylesheet in a folder", { css: "../theme.css" }],
    ["an SVG picture", { assets: ["logo.svg"] }],
    ["a picture listed twice", { assets: ["bg.webp", "bg.webp"] }],
    ["a hidden file", { assets: [".bg.png"] }],
    ["the theme itself as a file", { css: "gary-theme.json" }],
    ["21 pictures", { assets: Array.from({ length: 21 }, (_, i) => `p${i}.png`), background: {} }],
  ])("refuses %s", (_, change) => {
    expect(checkTheme({ ...PACKAGE, ...change })).toBeNull();
  });
});
