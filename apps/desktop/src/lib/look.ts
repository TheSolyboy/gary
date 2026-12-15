/**
 * The rest of a theme package (docs/themes.md): its stylesheet and its pictures, worn by the app
 * the moment Gary's list says so and from the first frame at the next start, through the walls
 * the brief set (docs/PROMPT-themes-voice.md, "Themes, second round").
 *
 * - **Nothing is loaded by url.** The daemon downloaded the files once, at the theme's pinned
 *   commit; the app fetches them from `GET /v1/themes/asset` with its own token (in the desktop
 *   app through the HTTP plugin, like every request) and turns the pictures into `blob:` urls of
 *   its own, which the Content-Security-Policy allows (`img-src 'self' data: blob:`). Every
 *   `url()` in the stylesheet must name one of the theme's listed pictures (or be a small
 *   `data:` picture) and is rewritten to that blob, or the declaration is left out.
 * - **The browser's own parser, rule by rule.** The text is parsed into a stylesheet that applies
 *   to nothing; each rule the parser made is rebuilt from its parts (only kinds on a list, every
 *   declaration checked) and put with `insertRule` into `@layer theme { @scope (body > *) { } }`,
 *   so no text can leave its place: the layer comes after the app's (styles.css), whose
 *   `!important` rules therefore outrank a theme's, and the scope keeps `html`, `body` and the
 *   protected zone (a child of `html`, components/Guard.tsx) out of reach. `@keyframes` get a name
 *   of their own; `@property`, `@font-face`, `@import`, a nested `@scope` and every other kind of
 *   rule are left out.
 * - **Switched off where a click changes what Gary may do**: all of Settings, the Vault (the
 *   Shell says which page shows), and everything outside the Shell (Connect, the web sign-in).
 *   There only the theme's colours apply, and its background picture is hidden too.
 * - **The way back**: Ctrl (Cmd) Shift 0 anywhere, or `?plain` in the address, makes this window
 *   wear Gary's own theme whatever Gary says, with a bar (in the protected zone) to make that
 *   Gary's choice or to wear the theme again; Settings > Appearance has a button for the same.
 *
 * The files of the theme worn last are kept in IndexedDB under the theme's `rev`; main.tsx waits
 * (briefly) for them before the first render, so a theme that moves the layout does not flash
 * Gary's own first.
 */

import { useSyncExternalStore } from "react";
import type { GaryClient } from "./api";
import { PACKAGE_MAX_PIXELS, dataPictureBytes, pictureFacts, pictureProblem, type PictureKind } from "./pictures";
import { activeTheme, hasFiles, isPlain, lookOf, onThemeChange, wearPlain, type Theme, type ThemeList } from "./theme";

// --- what the browser can do ---------------------------------------------------------------------

/**
 * Whether this webview can wear a stylesheet safely: cascade layers, `@scope`, the top layer
 * (popover) and shadow roots. Without them the theme's colours, pictures and choices still apply
 * and its stylesheet does not.
 */
export function canWearCss(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof CSSLayerBlockRule !== "undefined" &&
    typeof (window as unknown as { CSSScopeRule?: unknown }).CSSScopeRule !== "undefined" &&
    typeof HTMLElement !== "undefined" &&
    typeof HTMLElement.prototype.showPopover === "function" &&
    typeof Element.prototype.attachShadow === "function" &&
    typeof CSSStyleSheet.prototype.replaceSync === "function" &&
    "adoptedStyleSheets" in ShadowRoot.prototype
  );
}

// --- the stylesheet, checked ---------------------------------------------------------------------

/** Where theme rules go: their own layer, and nothing outside `body`'s children. */
export const SCOPE = "body > *";
/** The prefix a theme's `@keyframes` names get (and the references to them in its rules). */
export const KEYFRAMES_PREFIX = "theme-";
/** A `data:` picture in a stylesheet: at most 8 KB decoded (schema.py's check_css). */
const DATA_URL = /^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/=]{1,11000}$/;
const BLOB_URL = /^blob:[A-Za-z0-9:/._%-]{1,200}$/;
/** Functions that load something without url(), and the old script hooks. */
const LOADERS = /(^|[^\w-])(-webkit-|-moz-)?(image-set|src|image|cross-fade|element|paint|expression)\s*\(/i;
const HOOKS = /(^|[^\w-])(behavior|-moz-binding)\s*:|javascript:|vbscript:/i;
/** attr() only as a plain attribute name: a type or a fallback could make a url. */
const ATTR = /(^|[^\w-])attr\s*\(\s*([^)]*)\)/gi;
const URL_TOKEN = /url\(\s*(?:"((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)'|([^\s"'()\\]*))\s*\)/gi;
const PROPERTY = /^(--[A-Za-z0-9_-]{1,80}|-?[a-z][a-z-]{0,60})$/;

/** Undo CSS escapes, as the browser reads them (`u\72l(` is `url(`). */
export function unescapeCss(text: string): string {
  return text.replace(/\\(?:([0-9a-fA-F]{1,6})\s?|([\s\S]))/g, (_, hex: string | undefined, char: string | undefined) => {
    if (hex) {
      const code = parseInt(hex, 16);
      return code === 0 || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff) ? "�" : String.fromCodePoint(code);
    }
    return char === "\n" ? "" : (char ?? "");
  });
}

/**
 * A declaration block's text (as the browser serialises it) split into its declarations:
 * `name: value` with `!important` taken off. Strings, brackets and comments are respected.
 */
export function splitDeclarations(text: string): { name: string; value: string; important: boolean }[] {
  const out: { name: string; value: string; important: boolean }[] = [];
  let depth = 0;
  let quote = "";
  let start = 0;
  const take = (end: number) => {
    const part = text.slice(start, end).trim();
    start = end + 1;
    if (!part) return;
    const colon = part.indexOf(":");
    if (colon <= 0) return;
    const name = part.slice(0, colon).trim();
    let value = part.slice(colon + 1).trim();
    const important = /!\s*important$/i.test(value);
    if (important) value = value.replace(/!\s*important$/i, "").trim();
    out.push({ name, value, important });
  };
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quote) {
      if (c === "\\") i++;
      else if (c === quote) quote = "";
      continue;
    }
    if (c === "\\") i++;
    else if (c === '"' || c === "'") quote = c;
    else if (c === "(" || c === "[" || c === "{") depth++;
    else if (c === ")" || c === "]" || c === "}") depth = Math.max(0, depth - 1);
    else if (c === ";" && depth === 0) take(i);
  }
  take(text.length);
  return out;
}

export interface Pictures {
  /** A listed picture's name -> the blob: url the app made of its bytes. */
  [name: string]: string;
}

/** What a stylesheet's own `data:` pictures may still cost, decoded (each address counted once). */
export interface PixelBudget {
  left: number;
  seen: Set<string>;
}

export const pixelBudget = (left = PACKAGE_MAX_PIXELS): PixelBudget => ({ left, seen: new Set() });

/** Whether a small `data:` picture of a stylesheet may be drawn: what it says it is, still, small
 * enough, and within what the package may cost in all. */
function dataPictureOk(address: string, budget: PixelBudget): boolean {
  if (budget.seen.has(address)) return true;
  const declared = /^data:image\/(png|jpeg|webp);/i.exec(address)?.[1].toLowerCase();
  const bytes = dataPictureBytes(address);
  const facts = bytes ? pictureFacts(bytes) : null;
  if (!facts || facts.kind !== declared || pictureProblem(facts)) return false;
  budget.left -= facts.width * facts.height;
  if (budget.left < 0) return false;
  budget.seen.add(address);
  return true;
}

/**
 * One declaration of a theme, made safe, or null to leave it out: every url() a listed picture
 * (now its blob) or a small data: picture, no other loader, no pointer pictures (a pointer drawn
 * away from where it points could lie about what is under it), `@keyframes` names of the theme
 * renamed in `animation` and `animation-name`.
 */
export function cleanDeclaration(
  name: string,
  value: string,
  pictures: Pictures,
  keyframes: ReadonlySet<string> = new Set(),
  budget: PixelBudget = pixelBudget(),
): string | null {
  if (!PROPERTY.test(name)) return null;
  const plain = unescapeCss(value);
  if (LOADERS.test(plain) || HOOKS.test(plain) || HOOKS.test(`${name}:`)) return null;
  for (const m of plain.matchAll(ATTR)) if (!/^\s*[A-Za-z_][\w-]*\s*$/.test(m[2])) return null;
  const urls = (plain.match(/url\s*\(/gi) ?? []).length;
  if (urls) {
    // escapes and a url together: what the browser reads might not be what is checked here
    if (value !== plain || /^cursor$/i.test(name)) return null;
    let seen = 0;
    let bad = false;
    value = value.replace(URL_TOKEN, (_, a?: string, b?: string, c?: string) => {
      seen++;
      const target = (a ?? b ?? c ?? "").trim();
      const own = Object.prototype.hasOwnProperty.call(pictures, target) ? pictures[target] : null;
      if (own && BLOB_URL.test(own)) return `url("${own}")`;
      if (DATA_URL.test(target) && dataPictureOk(target, budget)) return `url("${target}")`;
      bad = true;
      return "none";
    });
    if (bad || seen !== urls) return null;
  }
  if (keyframes.size && /^(animation|animation-name)$/i.test(name)) {
    value = value.replace(/(^|[\s,])(-?[A-Za-z_][\w-]*)(?=$|[\s,])/g, (whole, before: string, word: string) =>
      keyframes.has(word) ? `${before}${KEYFRAMES_PREFIX}${word}` : whole,
    );
  }
  return value;
}

function declarations(style: CSSStyleDeclaration, pictures: Pictures, keyframes: ReadonlySet<string>, budget: PixelBudget): string {
  const parts: string[] = [];
  for (const { name, value, important } of splitDeclarations(style.cssText)) {
    const clean = cleanDeclaration(name, value, pictures, keyframes, budget);
    if (clean !== null) parts.push(`${name}: ${clean}${important ? " !important" : ""};`);
  }
  return parts.join(" ");
}

/** The kinds of rule a theme may have, by the name of their CSSOM class. */
const GROUPS: Record<string, (rule: CSSRule) => string | null> = {
  CSSMediaRule: (rule) => `@media ${(rule as CSSMediaRule).media.mediaText}`,
  CSSSupportsRule: (rule) => `@supports ${(rule as CSSSupportsRule).conditionText}`,
  CSSContainerRule: (rule) => {
    const text = rule.cssText;
    const prelude = text.slice(0, text.indexOf("{")).trim();
    return /^@container [^{};]{1,400}$/.test(prelude) ? prelude : null;
  },
  CSSLayerBlockRule: (rule) => {
    const name = (rule as CSSLayerBlockRule).name;
    return name ? (/^[\w.-]{1,80}$/.test(name) ? `@layer ${name}` : null) : "@layer";
  },
  CSSStartingStyleRule: () => "@starting-style",
};

/**
 * Every rule of a parsed theme stylesheet, rebuilt from its parts as text the app made: style
 * rules (nested ones too), `@media`, `@supports`, `@container`, `@layer`, `@starting-style` and
 * `@keyframes` (renamed). `dropped` names what was left out, for the Themes screen.
 */
export function themeRules(sheet: CSSStyleSheet, pictures: Pictures, budget: PixelBudget = pixelBudget()): { rules: string[]; dropped: string[] } {
  const dropped: string[] = [];
  const keyframes = new Set<string>();
  const findKeyframes = (rules: CSSRuleList) => {
    for (const rule of Array.from(rules)) {
      if (rule.constructor.name === "CSSKeyframesRule") keyframes.add((rule as CSSKeyframesRule).name);
      const inner = (rule as CSSGroupingRule).cssRules;
      if (inner && rule.constructor.name in GROUPS) findKeyframes(inner);
    }
  };
  findKeyframes(sheet.cssRules);

  const build = (rule: CSSRule, nested: boolean): string | null => {
    const kind = rule.constructor.name;
    if (kind === "CSSStyleRule") {
      const style = rule as CSSStyleRule;
      const inner = Array.from(style.cssRules ?? [])
        .map((r) => build(r, true))
        .filter((r): r is string => r !== null);
      return `${style.selectorText} { ${declarations(style.style, pictures, keyframes, budget)} ${inner.join(" ")} }`;
    }
    if (kind === "CSSNestedDeclarations" && nested) {
      return declarations((rule as CSSStyleRule).style, pictures, keyframes, budget) || null;
    }
    if (kind === "CSSKeyframesRule" && !nested) {
      const frames = rule as CSSKeyframesRule;
      if (!/^-?[A-Za-z_][\w-]{0,80}$/.test(frames.name)) return null;
      const steps = Array.from(frames.cssRules).map((step) => {
        const key = (step as CSSKeyframeRule).keyText;
        return /^[\d.%a-z, ]{1,200}$/i.test(key) ? `${key} { ${declarations((step as CSSKeyframeRule).style, pictures, keyframes, budget)} }` : "";
      });
      return `@keyframes ${KEYFRAMES_PREFIX}${frames.name} { ${steps.join(" ")} }`;
    }
    if (kind === "CSSLayerStatementRule") {
      const names = (rule as CSSLayerStatementRule).nameList;
      return names.every((n) => /^[\w.-]{1,80}$/.test(n)) ? `@layer ${names.join(", ")};` : null;
    }
    const prelude = GROUPS[kind]?.(rule);
    if (!prelude || /[{};]/.test(prelude)) {
      dropped.push(kind === "CSSStyleRule" ? "rule" : rule.cssText.slice(0, rule.cssText.indexOf("{") >>> 0 || 40).trim());
      return null;
    }
    const inner = Array.from((rule as CSSGroupingRule).cssRules)
      .map((r) => build(r, nested))
      .filter((r): r is string => r !== null);
    return `${prelude} { ${inner.join(" ")} }`;
  };

  const rules: string[] = [];
  for (const rule of Array.from(sheet.cssRules)) {
    const text = build(rule, false);
    if (text !== null) rules.push(text);
  }
  return { rules, dropped: dropped.map((d) => d.slice(0, 60)) };
}

/**
 * Put a theme's stylesheet into `target` (an empty sheet of the page): parsed by the browser in
 * a sheet that applies to nothing, rebuilt by themeRules, inserted rule by rule into the theme's
 * layer and scope. A rule the browser will not take is left out. Returns how many went in.
 */
export function fillSheet(target: CSSStyleSheet, text: string, pictures: Pictures, pixelsLeft = PACKAGE_MAX_PIXELS): { count: number; dropped: string[] } {
  const parsed = new CSSStyleSheet();
  // replaceSync never loads anything: @import is not allowed in it
  parsed.replaceSync(text);
  const { rules, dropped } = themeRules(parsed, pictures, pixelBudget(pixelsLeft));
  while (target.cssRules.length) target.deleteRule(0);
  target.insertRule(`@layer theme { @scope (${SCOPE}) { } }`, 0);
  const scope = (target.cssRules[0] as CSSLayerBlockRule).cssRules[0] as CSSGroupingRule;
  let count = 0;
  for (const rule of rules) {
    try {
      scope.insertRule(rule, scope.cssRules.length);
      count++;
    } catch {
      dropped.push(rule.slice(0, 60));
    }
  }
  return { count, dropped };
}

// --- the files -------------------------------------------------------------------------------------

/** A theme's files, as the app keeps them. */
export interface Files {
  css: string;
  pictures: Record<string, Blob>;
}

const PICTURE_TYPES: Record<string, (b: Uint8Array) => boolean> = {
  "image/png": (b) => b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47,
  "image/jpeg": (b) => b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff,
  "image/webp": (b) => String.fromCharCode(...b.slice(0, 4)) === "RIFF" && String.fromCharCode(...b.slice(8, 12)) === "WEBP",
};
const MAX_PICTURE = 2 * 1024 * 1024;
const MAX_CSS = 256 * 1024;

const KIND_OF_TYPE: Record<string, PictureKind> = { "image/png": "png", "image/jpeg": "jpeg", "image/webp": "webp" };

/** Why a picture the daemon sent (or the app kept) may not be drawn, or null: its type said and
 * its bytes agreeing, readable, still, and not too big (lib/pictures.ts). */
export function checkPicture(type: string, data: ArrayBuffer): string | null {
  const check = PICTURE_TYPES[type];
  if (!check || data.byteLength === 0 || data.byteLength > MAX_PICTURE) return "it is not a PNG, JPEG or WebP picture of at most 2 MB";
  const bytes = new Uint8Array(data);
  if (!check(bytes.subarray(0, 16))) return "its bytes are not the picture its type says";
  const facts = pictureFacts(bytes);
  if (facts && facts.kind !== KIND_OF_TYPE[type]) return "its bytes are not the picture its type says";
  return pictureProblem(facts);
}

/** A picture the daemon sent, as a blob, or null when checkPicture refuses it. */
export function pictureOf(type: string, data: ArrayBuffer): Blob | null {
  return checkPicture(type, data) ? null : new Blob([data], { type });
}

/**
 * Check a theme's files again, wherever they came from (fetched now, or kept from an app before
 * these rules): every listed picture as checkPicture says, and all of them together at most
 * PACKAGE_MAX_PIXELS decoded. Returns how many pixels they take; throws why not.
 */
export async function checkFiles(files: Files, theme: Theme): Promise<number> {
  let pixels = 0;
  for (const name of lookOf(theme).assets) {
    const blob = files.pictures[name];
    if (!blob) continue;
    const data = await blob.arrayBuffer();
    const problem = checkPicture(blob.type, data);
    if (problem) throw new Error(`${name}: ${problem}`);
    const facts = pictureFacts(new Uint8Array(data))!;
    pixels += facts.width * facts.height;
  }
  if (pixels > PACKAGE_MAX_PIXELS) {
    throw new Error(`its pictures decode to ${Math.round(pixels / 1e6)} million pixels together, more than ${PACKAGE_MAX_PIXELS / 1e6} million`);
  }
  return pixels;
}

/** Ask Gary for a theme's stylesheet and pictures (only those its checked JSON lists). */
export async function fetchFiles(client: GaryClient, id: string, theme: Theme): Promise<Files> {
  const look = lookOf(theme);
  const files: Files = { css: "", pictures: {} };
  if (look.css) {
    const { type, data } = await client.themeFile(id, look.css);
    if (type !== "text/css" || data.byteLength > MAX_CSS) throw new Error("the theme's stylesheet did not come as a stylesheet");
    files.css = new TextDecoder("utf-8", { fatal: true }).decode(data);
  }
  for (const name of look.assets) {
    const { type, data } = await client.themeFile(id, name);
    const problem = checkPicture(type, data);
    if (problem) throw new Error(`${name}: ${problem}`);
    files.pictures[name] = new Blob([data], { type });
  }
  return files;
}

const DB = "gary-theme";
const STORE = "files";

function openDb(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === "undefined") return Promise.resolve(null);
  return new Promise((resolve) => {
    try {
      const request = indexedDB.open(DB, 1);
      request.onupgradeneeded = () => request.result.createObjectStore(STORE);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => resolve(null);
      request.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

/** The files kept for a theme at a rev, or null. */
export async function keptFiles(key: string): Promise<Files | null> {
  const db = await openDb();
  if (!db) return null;
  return new Promise((resolve) => {
    try {
      const request = db.transaction(STORE, "readonly").objectStore(STORE).get(key);
      request.onsuccess = () => {
        const value = request.result as Files | undefined;
        resolve(value && typeof value.css === "string" && value.pictures ? value : null);
      };
      request.onerror = () => resolve(null);
    } catch {
      resolve(null);
    } finally {
      db.close();
    }
  });
}

/** Keep one theme's files (the one worn), and forget every other. */
export async function keepFiles(key: string | null, files?: Files): Promise<void> {
  const db = await openDb();
  if (!db) return;
  await new Promise<void>((resolve) => {
    try {
      const tx = db.transaction(STORE, "readwrite");
      const store = tx.objectStore(STORE);
      store.clear();
      if (key && files) store.put(files, key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
      tx.onabort = () => resolve();
    } catch {
      resolve();
    }
  });
  db.close();
}

// --- wearing them ----------------------------------------------------------------------------------

const SHEET_ID = "gary-theme-css";

interface Worn {
  key: string;
  urls: Record<string, string>;
  background: string;
  css: boolean;
  dropped: string[];
  error: string;
}

const state = {
  client: null as GaryClient | null,
  /** The Shell is on screen (not Connect, not the web sign-in). */
  shell: false,
  /** The page shown is one where the stylesheet is off (Settings, the Vault). */
  guarded: false,
  worn: null as Worn | null,
  /** The theme whose files are being fetched, so a slow answer for another one is dropped. */
  wanted: "",
  /** Files fetched this session, by key (id and rev), so a preview and back costs nothing. */
  memory: new Map<string, Files>(),
  stamp: 0,
};
const listeners = new Set<() => void>();

function notify() {
  state.stamp++;
  for (const fn of [...listeners]) fn();
}

const keyOf = (id: string, rev: string, theme: Theme) => `${id}\n${rev || JSON.stringify(lookOf(theme))}`;

function sheetElement(): HTMLStyleElement {
  let element = document.getElementById(SHEET_ID) as HTMLStyleElement | null;
  if (!element) {
    element = document.createElement("style");
    element.id = SHEET_ID;
    document.head.appendChild(element);
  }
  return element;
}

/** The stylesheet on or off, the background picture shown or not, as the page and the Shell say. */
function place() {
  if (typeof document === "undefined") return;
  const worn = state.worn;
  const root = document.documentElement;
  const element = document.getElementById(SHEET_ID) as HTMLStyleElement | null;
  const on = Boolean(worn?.css) && state.shell && !state.guarded;
  if (element?.sheet) element.sheet.disabled = !on;
  root.toggleAttribute("data-theme-css", on);
  const picture = worn?.background ? worn.urls[worn.background] : "";
  if (picture && BLOB_URL.test(picture) && !state.guarded) {
    root.style.setProperty("--bg-picture", `url("${picture}")`);
    root.setAttribute("data-bgpic", "");
  } else {
    root.style.removeProperty("--bg-picture");
    root.removeAttribute("data-bgpic");
  }
}

function takeOff() {
  const worn = state.worn;
  state.worn = null;
  if (worn) for (const url of Object.values(worn.urls)) URL.revokeObjectURL(url);
  const element = typeof document !== "undefined" ? (document.getElementById(SHEET_ID) as HTMLStyleElement | null) : null;
  if (element?.sheet) while (element.sheet.cssRules.length) element.sheet.deleteRule(0);
}

/** Wear a theme's files (checked by checkFiles, whose pixels they take): pictures as blobs, the
 * stylesheet (whose own small pictures may take what is left). */
function wear(key: string, theme: Theme, files: Files, pixels: number) {
  takeOff();
  const look = lookOf(theme);
  const urls: Record<string, string> = {};
  for (const name of look.assets) {
    const blob = files.pictures[name];
    if (blob) urls[name] = URL.createObjectURL(blob);
  }
  const worn: Worn = { key, urls, background: look.background.image, css: false, dropped: [], error: "" };
  if (look.css && files.css && canWearCss()) {
    try {
      const sheet = sheetElement().sheet;
      if (sheet) {
        const { count, dropped } = fillSheet(sheet, files.css, urls, PACKAGE_MAX_PIXELS - pixels);
        worn.css = count > 0;
        worn.dropped = dropped;
      }
    } catch (error) {
      worn.error = (error as Error).message;
    }
  }
  state.worn = worn;
  place();
  notify();
}

/** Follow the theme lib/theme.ts wears now: fetch and wear its files, or take them off. */
async function follow(): Promise<void> {
  const { id, rev, theme } = activeTheme();
  if (!hasFiles(theme) || isPlain()) {
    state.wanted = "";
    if (state.worn) {
      takeOff();
      place();
      notify();
    }
    return;
  }
  const key = keyOf(id, rev, theme);
  if (state.worn?.key === key || state.wanted === key) return;
  state.wanted = key;
  const failed = (error: unknown) => {
    if (state.wanted !== key) return;
    state.wanted = "";
    takeOff();
    state.worn = { key, urls: {}, background: "", css: false, dropped: [], error: (error as Error).message };
    place();
    notify();
  };
  let files = state.memory.get(key) ?? (await keptFiles(key));
  if (!files && state.client) {
    try {
      files = await fetchFiles(state.client, id, theme);
    } catch (error) {
      failed(error);
      return;
    }
  }
  if (state.wanted !== key) return;
  if (!files) {
    state.wanted = "";
    return; // no connection yet: the Shell's client will ask
  }
  // checked again wherever they came from: files kept by an app from before a rule are not trusted
  let pixels: number;
  try {
    pixels = await checkFiles(files, theme);
  } catch (error) {
    failed(error);
    return;
  }
  if (state.wanted !== key) return;
  state.wanted = "";
  state.memory.set(key, files);
  if (state.memory.size > 4) state.memory.delete(state.memory.keys().next().value as string);
  wear(key, theme, files, pixels);
  // kept for the next start unless it is only a preview
  if (!activeTheme().previewing) void keepFiles(key, files);
}

let followed = 0;
function changed() {
  const mine = ++followed;
  void follow().then(() => {
    if (mine === followed) notify();
  });
}

/** The client to fetch files with, from the Shell; null when it goes (disconnect). */
export function lookClient(client: GaryClient | null): void {
  state.client = client;
  if (client) changed();
}

/** The Shell is on screen or not: the stylesheet only applies inside it. */
export function lookShell(on: boolean): void {
  state.shell = on;
  place();
  notify();
}

/** The routes whose page wears no stylesheet (a click there changes what Gary may do). */
export const GUARDED_ROUTES = ["settings", "vault"];

/** The page shown: the stylesheet is switched off on Settings and the Vault. */
export function lookPage(route: string): void {
  const guarded = GUARDED_ROUTES.includes(route);
  if (guarded === state.guarded) return;
  state.guarded = guarded;
  if (typeof document !== "undefined") document.documentElement.toggleAttribute("data-guarded", guarded);
  place();
  notify();
}

/** Disconnect or sign-out: forget the files too. */
export function forgetLook(): void {
  takeOff();
  state.memory.clear();
  place();
  notify();
  void keepFiles(null);
}

export interface LookState {
  /** A theme stylesheet applies to the page shown now: the protected zone is in use. */
  sheetOn: boolean;
  /** The theme worn has a stylesheet (on this page or not). */
  hasCss: boolean;
  /** The files are on their way. */
  loading: boolean;
  /** Why the files could not be worn. */
  error: string;
  /** Rules of the stylesheet that were left out. */
  dropped: string[];
  /** This window wears Gary's own theme by the way back. */
  plain: boolean;
  /** This webview cannot wear a stylesheet safely. */
  unsupported: boolean;
}

let snapshot: LookState | null = null;
let snapshotStamp = -1;

export function lookState(): LookState {
  if (snapshot && snapshotStamp === state.stamp) return snapshot;
  const worn = state.worn;
  snapshotStamp = state.stamp;
  snapshot = {
    sheetOn: Boolean(worn?.css) && state.shell && !state.guarded,
    hasCss: Boolean(worn?.css),
    loading: Boolean(state.wanted),
    error: worn?.error ?? "",
    dropped: worn?.dropped ?? [],
    plain: isPlain(),
    unsupported: !canWearCss(),
  };
  return snapshot;
}

export function onLookChange(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export function useLook(): LookState {
  return useSyncExternalStore(onLookChange, lookState, lookState);
}

// --- the way back ----------------------------------------------------------------------------------

/** The way back's shortcut: Ctrl (Cmd on a Mac) Shift 0, by the key's place, whatever the layout. */
export function isWayBackKey(event: Pick<KeyboardEvent, "ctrlKey" | "metaKey" | "shiftKey" | "altKey" | "code">): boolean {
  return (event.ctrlKey || event.metaKey) && event.shiftKey && !event.altKey && event.code === "Digit0";
}

/** `?plain` in the address. */
export function plainFlag(search: string): boolean {
  return /[?&]plain(=|&|$)/.test(search);
}

/** Wear Gary's own theme in this window now (the shortcut, the flag). */
export function goPlain(): void {
  wearPlain(true);
}

/** Wear Gary's choice again. */
export function leavePlain(list: ThemeList | null | undefined): void {
  wearPlain(false, list);
}

let started = false;

/**
 * At start, before the first render: the way back's flag and shortcut, and the files of the
 * theme worn last (from IndexedDB), waited for at most `most` ms so a theme that moves the
 * layout is there in the first frame.
 */
export async function startLook(most = 400): Promise<void> {
  if (started || typeof window === "undefined") return;
  started = true;
  // capture: before anything on the page, which a theme cannot change anyway
  window.addEventListener(
    "keydown",
    (event) => {
      if (!isWayBackKey(event)) return;
      event.preventDefault();
      event.stopPropagation();
      goPlain();
    },
    true,
  );
  if (plainFlag(window.location.search)) goPlain();
  onThemeChange(changed);
  await Promise.race([follow(), new Promise((resolve) => window.setTimeout(resolve, most))]);
}
