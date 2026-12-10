/**
 * The ink of Gary's own cards: the approval, the secret, the preview and way-back bars and Gary's
 * own questions (components/Guard.tsx), wherever they are drawn while the app wears anything but
 * Gary's own look (docs/themes.md, "Gary's own cards").
 *
 * What those cards say must not depend on a theme for being readable. Two things make sure:
 *
 * - **The ink is chosen, not inherited.** The cards are drawn on an opaque ground of their own
 *   (the panel colour at 60 % over the ground, solid) and in the theme's colours only when every
 *   pair of text and ground the cards use reads well on it (`inkPairs`, worked out here from the
 *   checked JSON, the same way lib/theme.ts makes the variables). One pair that does not, and
 *   the cards wear Gary's own colours instead, whatever the theme says (`cardTheme`). Gary's own
 *   theme and the example themes pass, so they look as before.
 * - **And it is measured on screen before an answer is taken** (`checkInk`): every piece of text
 *   in the card, as the browser computed it, must be shown, not faded or see-through, at least
 *   10 px, and in a colour that stands out from every colour that can be under it (the grounds of
 *   the element and its parents up to the card, composited, gradients by their stops). A card
 *   whose words cannot be read refuses the answer and says why.
 *
 * Nothing here reads a variable from the page: the colours come from the theme object, and the
 * measurement from computed styles.
 */

import { DEFAULT_THEME, contrast, cssVariables, hexOf, mixRgb, palette, type RGB, type Theme } from "./theme";

/** How much contrast the words of a card need: body text, and the small print beside it. */
export const INK_LEAST = 4.5;
export const INK_LEAST_FINE = 3;

/** `top` laid over `ground` at `alpha`. */
const over = (top: RGB, alpha: number, ground: RGB): RGB => mixRgb(ground, top, alpha);

/** A card's ground in a theme: the panel colour at 60 % over the window's ground, opaque. */
export function cardGround(theme: Theme): RGB {
  const p = palette(theme);
  return over(p.panel, 0.6, p.bg);
}

export interface InkPair {
  what: string;
  ink: RGB;
  ground: RGB;
  least: number;
}

/**
 * Every pair of text colour and ground Gary's own cards draw with (styles.css, `.gz-card`,
 * `.approval`, `.question`, `.thm-bar`, `.ab`, `.hold`, `.gen`, and the zone's own rules in
 * components/Guard.tsx), in this theme. A gradient counts by its two ends and its middle.
 */
export function inkPairs(theme: Theme): InkPair[] {
  const p = palette(theme);
  const g = cardGround(theme);
  const soft = over(p.hi, 0.04, g);
  const pairs: InkPair[] = [];
  const add = (what: string, ink: RGB, grounds: RGB[], least = INK_LEAST) => {
    for (const ground of grounds) pairs.push({ what, ink, ground, least });
  };
  const ramp = (a: RGB, b: RGB) => [a, mixRgb(a, b, 0.5), b];
  add("the question", p.hi, [g]);
  add("the command", p.txt, [g]);
  add("the reason", p["txt-js"], [g]);
  add("a button", p["txt-soft"], [soft, g]);
  add("Hold to approve", p.txt, [over(p["hold-bg"], 0.7, g)]);
  add("the value asked for", p.txt, [over(p.lo, 0.25, g)]);
  // a filled button's one word, in bold (FINE below)
  add("Send", p["on-hi"], ramp(p.hi, p["gen-end"]), INK_LEAST_FINE);
  add("Keep", p["on-o"], ramp(p.o2, p["o-end"]), INK_LEAST_FINE);
  add("the bar", p.txt, [g]);
  add("the small print", p.mut, [g], INK_LEAST_FINE);
  add("the secret's heading", p.o2, [g], INK_LEAST_FINE);
  add("a refusal", p["err-text"], [g], INK_LEAST_FINE);
  return pairs;
}

/** What would not read on Gary's own cards in this theme ([] when everything does). */
export function inkProblems(theme: Theme): string[] {
  const out = new Set<string>();
  for (const pair of inkPairs(theme)) if (contrast(pair.ink, pair.ground) < pair.least) out.add(pair.what);
  return [...out];
}

const chosen = new WeakMap<Theme, Theme>();

/** The theme Gary's own cards wear: this one when all of their words read in it, else Gary's own. */
export function cardTheme(theme: Theme): Theme {
  let out = chosen.get(theme);
  if (!out) {
    out = inkProblems(theme).length ? DEFAULT_THEME : theme;
    chosen.set(theme, out);
  }
  return out;
}

/**
 * The variables Gary's own cards are drawn with, set on the card (or the zone) itself so nothing
 * inherited from the page counts: every colour, font and corner of `cardTheme`, the card's opaque
 * ground (`--gz-ground`) and its colour scheme.
 */
export function cardVariables(theme: Theme): Record<string, string> {
  const own = cardTheme(theme);
  const vars = cssVariables(own);
  vars["--gz-ground"] = hexOf(cardGround(own));
  vars["color-scheme"] = own.scheme;
  return vars;
}

// --- measured on screen ----------------------------------------------------------------------------

type RGBA = [number, number, number, number];

/** A computed colour (`rgb()`, `rgba()`, `color(srgb ...)`) as [r, g, b, a], or null. */
export function parseColour(text: string): RGBA | null {
  const t = text.trim();
  if (t === "transparent") return [0, 0, 0, 0];
  let m = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:\s*[,/]\s*([\d.]+)(%?))?\s*\)$/.exec(t);
  if (m) {
    const alpha = m[4] === undefined ? 1 : Number(m[4]) / (m[5] ? 100 : 1);
    return [Number(m[1]), Number(m[2]), Number(m[3]), alpha];
  }
  m = /^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\s*\)$/.exec(t);
  if (m) return [Number(m[1]) * 255, Number(m[2]) * 255, Number(m[3]) * 255, m[4] === undefined ? 1 : Number(m[4])];
  return null;
}

/** The colours a `background-image` can paint, or null when it paints something unknown. */
export function imageColours(image: string): RGBA[] | null {
  if (!image || image === "none") return [];
  if (/url\(|image\(|image-set|element\(|paint\(|cross-fade/i.test(image)) return null;
  const found = image.match(/rgba?\([^)]*\)|color\(srgb[^)]*\)|transparent/g) ?? [];
  const out: RGBA[] = [];
  for (const text of found) {
    const c = parseColour(text);
    if (!c) return null;
    out.push(c);
  }
  // a computed gradient writes its colours as rgb(); anything else in it is not read here
  const rest = image.replace(/rgba?\([^)]*\)|color\(srgb[^)]*\)|transparent/g, "");
  if (/currentcolor|color\(|color-mix|hsl|hwb|lab\(|lch\(|#/i.test(rest)) return null;
  // a gradient also paints what lies between its stops: the middle of each pair
  const between: RGBA[] = [];
  for (let i = 1; i < out.length; i++) {
    const [a, b] = [out[i - 1], out[i]];
    between.push([0, 1, 2, 3].map((k) => (a[k] + b[k]) / 2) as RGBA);
  }
  return [...out, ...between];
}

const compose = (top: RGBA, ground: RGB): RGB => [0, 1, 2].map((k) => ground[k] + (top[k] - ground[k]) * top[3]) as RGB;

/**
 * Every colour that can be under the text of `el`: the opaque ground of its nearest parent with
 * one (at most `stop`), and everything painted above that on the way down, composited. Null when
 * there is no opaque ground up to `stop`, or something paints a picture.
 */
export function groundsOf(el: Element, stop: Element): RGB[] | null {
  const chain: Element[] = [];
  for (let node: Element | null = el; node; node = node.parentElement) {
    chain.push(node);
    if (node === stop) break;
  }
  if (chain[chain.length - 1] !== stop) return null;
  let base = -1;
  for (let i = 0; i < chain.length; i++) {
    const c = parseColour(getComputedStyle(chain[i]).backgroundColor);
    if (c && c[3] >= 0.999) {
      base = i;
      break;
    }
  }
  if (base < 0) return null;
  let grounds: RGB[] = [];
  for (let i = base; i >= 0; i--) {
    const style = getComputedStyle(chain[i]);
    const colour = parseColour(style.backgroundColor);
    const image = imageColours(style.backgroundImage);
    if (!colour || !image) return null;
    if (i === base) grounds = [[colour[0], colour[1], colour[2]]];
    else if (colour[3] > 0) grounds = grounds.map((g) => compose(colour, g));
    if (image.length) grounds = grounds.flatMap((g) => image.map((c) => compose(c, g)));
    if (grounds.length > 64) grounds = grounds.slice(0, 64);
  }
  return grounds;
}

/** The small print and the one-word filled buttons of a card, which need INK_LEAST_FINE. */
const FINE = "[data-ink='fine'], .fine, .gz-note, .ab.use, .gen, .qt b, .err";

/** Where the element's own words are drawn (not its children's), or null. */
function textBox(el: Element): DOMRect | null {
  if (el instanceof HTMLInputElement) return el.getBoundingClientRect();
  let box: { l: number; t: number; r: number; b: number } | null = null;
  for (const node of Array.from(el.childNodes)) {
    if (node.nodeType !== Node.TEXT_NODE || !node.textContent?.trim()) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const r of Array.from(range.getClientRects())) {
      if (!r.width || !r.height) continue;
      box = box ? { l: Math.min(box.l, r.left), t: Math.min(box.t, r.top), r: Math.max(box.r, r.right), b: Math.max(box.b, r.bottom) } : { l: r.left, t: r.top, r: r.right, b: r.bottom };
    }
  }
  return box ? new DOMRect(box.l, box.t, box.r - box.l, box.b - box.t) : null;
}

const inside = (a: DOMRect, b: DOMRect) => a.left >= b.left - 1 && a.top >= b.top - 1 && a.right <= b.right + 1 && a.bottom <= b.bottom + 1;

/**
 * Whether the element's words are wholly on the card: not cut off by the card's edge or by a
 * parent that hides what overflows it (a parent that scrolls is fine, if it is on the card).
 */
function wholeOnCard(el: Element, stop: Element): boolean {
  const words = textBox(el);
  if (!words) return false;
  const card = stop.getBoundingClientRect();
  let scrolled = false;
  // the element itself too: a line of its own that runs out of its box and is hidden is cut off
  for (let node: Element | null = el instanceof HTMLInputElement ? el.parentElement : el; node && node !== stop; node = node.parentElement) {
    const style = getComputedStyle(node);
    const kinds = [style.overflowX, style.overflowY];
    if (kinds.some((k) => k === "auto" || k === "scroll")) {
      if (!inside(node.getBoundingClientRect(), card)) return false;
      scrolled = true;
    } else if (!scrolled && kinds.some((k) => k === "hidden" || k === "clip") && !inside(words, node.getBoundingClientRect())) {
      return false;
    }
  }
  return scrolled || el instanceof HTMLInputElement || inside(words, card);
}

/** The text of an element itself (not of its children), or "". */
function ownText(el: Element): string {
  if (el instanceof HTMLInputElement) return el.type === "hidden" ? "" : el.value;
  let text = "";
  for (const node of Array.from(el.childNodes)) if (node.nodeType === Node.TEXT_NODE) text += node.textContent ?? "";
  return text.trim();
}

/**
 * Whether every word in `card` can be read on screen now: null if so, else why not. `card` must
 * have an opaque ground of its own (or a parent of it up to `stop`, by default the card).
 */
export function checkInk(card: Element | null, stop: Element | null = card): string | null {
  if (!card || !stop) return "the card is not there";
  const elements = [card, ...Array.from(card.querySelectorAll("*"))];
  let words = 0;
  for (const el of elements) {
    // an icon, or a control that cannot be used now (it answers nothing)
    if (el.closest("svg, button:disabled, input:disabled")) continue;
    const text = ownText(el);
    if (!text) continue;
    words++;
    const style = getComputedStyle(el);
    if (style.display === "none" || style.visibility !== "visible") return "words on the card are hidden";
    const rects = Array.from(el.getClientRects());
    if (!rects.some((r) => r.width >= 1 && r.height >= 1)) return "words on the card take no room";
    if (parseFloat(style.fontSize) < 10) return "words on the card are too small to read";
    if (!wholeOnCard(el, stop)) return "words on the card are cut off";
    for (let node: Element | null = el; node && node !== stop.parentElement; node = node.parentElement) {
      if (Number(getComputedStyle(node).opacity) < 1) return "words on the card are faded";
    }
    const ink = parseColour(style.getPropertyValue("-webkit-text-fill-color") || style.color);
    const colour = parseColour(style.color);
    if (!ink || !colour || ink[3] < 0.999 || colour[3] < 0.999 || ink.slice(0, 3).join() !== colour.slice(0, 3).join()) {
      return "words on the card are see-through";
    }
    const grounds = groundsOf(el, stop);
    if (!grounds?.length) return "the card has no ground of its own";
    const fine = el.closest(FINE) !== null;
    const least = fine ? INK_LEAST_FINE : INK_LEAST;
    for (const ground of grounds) {
      if (contrast([ink[0], ink[1], ink[2]], ground) < least - 0.05) return "words on the card do not stand out from it";
    }
  }
  return words ? null : "the card says nothing";
}
