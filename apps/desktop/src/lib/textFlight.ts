/**
 * The text flight: Send in a chat turns what was typed into pixels where it stands, and the
 * pixels fly up and settle as the words of the new message. Not with motion reduced or Big
 * animations off: then the message is simply there.
 *
 * How: the typed text is drawn again on a hidden canvas, word by word where the browser laid it
 * out, and read back as a grid of lit cells. The same is done for the new message once it is in
 * the chat. Each cell of the first then travels to a cell of the second, in reading order, so a
 * word lands as that word. The message's own text is held back until they have landed.
 *
 * The maths (cells, pairing, the path) is here without the page, so it can be tested; the
 * iPhone app has the same in GaryKit's TextFlight.swift.
 */

import { bigMotionOn } from "./motion";
import { hash } from "./pixel";
import { colour } from "./theme";

/** How long the pixels are in the air, first to leave until last to land. */
export const FLIGHT_MS = 680;
/** The text stands as pixels this long before the first one leaves. */
export const STAND_MS = 110;
/** How much of the flight goes to letting the pixels go one after another, in reading order. */
export const SPREAD = 0.34;
/** On top of that, each pixel waits a little of its own, so a word is not a rigid block. */
export const JITTER = 0.08;
/** How far a pixel strays sideways in the middle of its way, in px. */
export const SCATTER = 14;
/** No more pixels than this in the air: a long message gets larger ones, then every other one. */
export const MOST = 2600;

export interface Cell {
  x: number;
  y: number;
}

/**
 * The lit cells of a picture of text: `alpha` is its coverage, one byte a pixel, `width` by
 * `height`. A cell is `cell` pixels square and lit when a third of it is covered. They come in
 * reading order: line by line (`lineHeight` pixels each), left to right.
 */
export function litCells(alpha: Uint8Array | Uint8ClampedArray, width: number, height: number, cell: number, lineHeight: number): Cell[] {
  const out: (Cell & { line: number })[] = [];
  if (width <= 0 || height <= 0 || cell <= 0) return [];
  const line = Math.max(1, lineHeight);
  for (let y = 0; y + cell <= height; y += cell)
    for (let x = 0; x + cell <= width; x += cell) {
      let sum = 0;
      for (let dy = 0; dy < cell; dy++) for (let dx = 0; dx < cell; dx++) sum += alpha[(y + dy) * width + x + dx];
      if (sum > 85 * cell * cell) out.push({ x, y, line: Math.floor((y + cell / 2) / line) });
    }
  out.sort((a, b) => a.line - b.line || a.x - b.x || a.y - b.y);
  return out.map(({ x, y }) => ({ x, y }));
}

/** Which of `targets` cells the pixel `index` of `sources` flies to: the same place in the text. */
export function targetOf(index: number, sources: number, targets: number): number {
  if (sources <= 0 || targets <= 0) return -1;
  return Math.min(targets - 1, Math.floor(((index + 0.5) * targets) / sources));
}

/**
 * How far pixel `index` of `count` has come (0 at the typed text, 1 landed) when the whole
 * flight is `progress` (0..1) through: they leave in reading order, each eased in and out.
 */
export function travel(progress: number, index: number, count: number): number {
  const wait = (count > 1 ? index / (count - 1) : 0) * SPREAD + hash(index, 7, 3) * JITTER;
  const k = (progress - wait) / (1 - SPREAD - JITTER);
  if (k <= 0) return 0;
  if (k >= 1) return 1;
  return k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
}

/** Where a pixel is when it has come `t` (see travel) of its way: straight, but straying a little. */
export function flightPoint(from: Cell, to: Cell, t: number, index: number): Cell {
  const stray = Math.sin(Math.PI * t) * (hash(index, 11, 5) - 0.5) * 2 * SCATTER;
  const lift = Math.sin(Math.PI * t) * (hash(index, 3, 9) - 0.5) * SCATTER * 0.5;
  return { x: from.x + (to.x - from.x) * t + stray, y: from.y + (to.y - from.y) * t + lift };
}

/** How orange a pixel is on its way: the text's own colour at both ends, warm in between. */
export function warmth(t: number): number {
  return Math.sin(Math.PI * Math.min(1, Math.max(0, t)));
}

/** At most `most` of `cells`, evenly picked, still in order. */
export function thin<T>(cells: T[], most: number): T[] {
  if (cells.length <= most) return cells;
  const out: T[] = [];
  for (let i = 0; i < most; i++) out.push(cells[Math.floor((i * cells.length) / most)]);
  return out;
}

// ---- the page ---------------------------------------------------------------------------------

interface Picture {
  cells: Cell[];
  /** Where the picture's top left is in the window. */
  left: number;
  top: number;
  color: [number, number, number];
}

function rgb(color: string): [number, number, number] {
  const m = /rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)/.exec(color);
  return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : [240, 236, 230];
}

/**
 * The text inside `root` as lit cells (in px from `root`'s top left), drawn the way the browser
 * laid it out: each word where its box is. Only what is inside `root`'s own box counts.
 */
function picture(root: HTMLElement, cell: number): Picture | null {
  const box = root.getBoundingClientRect();
  const width = Math.ceil(box.width);
  const height = Math.ceil(box.height);
  if (width <= 0 || height <= 0 || width * height > 4_000_000) return null;
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  const style = getComputedStyle(root);
  ctx.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
  if (style.letterSpacing !== "normal") (ctx as CanvasRenderingContext2D & { letterSpacing: string }).letterSpacing = style.letterSpacing;
  ctx.textBaseline = "alphabetic";
  ctx.fillStyle = "#fff";

  const range = document.createRange();
  const draw = (node: Text, from: number, to: number) => {
    range.setStart(node, from);
    range.setEnd(node, to);
    const rects = range.getClientRects();
    if (rects.length > 1 && to - from > 1) {
      // the word broke over two lines: letter by letter
      for (let i = from; i < to; i++) draw(node, i, i + 1);
      return;
    }
    const at = rects[0];
    if (!at || at.bottom <= box.top || at.top >= box.bottom) return;
    const word = node.data.slice(from, to);
    const m = ctx.measureText(word);
    const ascent = m.fontBoundingBoxAscent ?? m.actualBoundingBoxAscent;
    const descent = m.fontBoundingBoxDescent ?? m.actualBoundingBoxDescent;
    const baseline = at.top - box.top + (at.height - (ascent + descent)) / 2 + ascent;
    ctx.fillText(word, at.left - box.left, baseline);
  };
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    const words = /\S+/g;
    for (let m = words.exec(node.data); m; m = words.exec(node.data)) draw(node, m.index, m.index + m[0].length);
  }

  const rgba = ctx.getImageData(0, 0, width, height).data;
  const alpha = new Uint8Array(width * height);
  for (let i = 0; i < alpha.length; i++) alpha[i] = rgba[i * 4 + 3];
  const line = parseFloat(style.lineHeight) || parseFloat(style.fontSize) * 1.4;
  return { cells: litCells(alpha, width, height, cell, line), left: box.left, top: box.top, color: rgb(style.color) };
}

/** A hidden copy of a text box, laid out as the box lays its text out, to read the words' places. */
function mirrorOf(box: HTMLTextAreaElement): HTMLElement {
  const at = box.getBoundingClientRect();
  const style = getComputedStyle(box);
  const copy = document.createElement("div");
  copy.setAttribute("aria-hidden", "true");
  const take = [
    "fontFamily", "fontSize", "fontWeight", "fontStyle", "lineHeight", "letterSpacing", "wordSpacing", "textAlign", "textIndent",
    "paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "borderTopWidth", "borderRightWidth", "borderBottomWidth",
    "borderLeftWidth", "boxSizing", "tabSize", "color",
  ] as const;
  for (const key of take) copy.style[key] = style[key];
  Object.assign(copy.style, {
    position: "fixed",
    left: `${at.left}px`,
    top: `${at.top}px`,
    width: `${at.width}px`,
    height: `${at.height}px`,
    overflow: "hidden",
    borderStyle: "solid",
    borderColor: "transparent",
    whiteSpace: "pre-wrap",
    overflowWrap: "break-word",
    visibility: "hidden",
    pointerEvents: "none",
    margin: "0",
  });
  copy.textContent = box.value;
  document.body.append(copy);
  copy.scrollTop = box.scrollTop;
  return copy;
}

/** Until the new message is in the chat. After this the pixels just fade where they stand. */
const WAIT_MS = 700;
/** Whatever happens, the layer is never left lying longer than this. */
const STUCK_MS = 3000;

/**
 * Call right before the composer `box` is emptied by a send. The new message is looked for in
 * `feed` (a `.bub` that was not there before, holding `text`); the pixels fly to it.
 */
export function textFlight(box: HTMLElement | null, text: string, feed: () => ParentNode | null = () => document): void {
  if (typeof document === "undefined" || !box || !text.trim() || !bigMotionOn()) return;
  // a textarea's words cannot be asked where they are: a hidden copy of it can
  const mirror = box instanceof HTMLTextAreaElement ? mirrorOf(box) : null;
  const read = mirror ?? box;
  let source: Picture | null = null;
  let cellSize = 2;
  try {
    source = picture(read, cellSize);
    if (source && source.cells.length > MOST) {
      cellSize = 3;
      source = picture(read, cellSize);
    }
  } finally {
    mirror?.remove();
  }
  if (!source || !source.cells.length) return;
  const from = thin(source.cells, MOST).map((c) => ({ x: c.x + source.left, y: c.y + source.top }));
  const startColor = source.color;

  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const ratio = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = Math.ceil(window.innerWidth * ratio);
  canvas.height = Math.ceil(window.innerHeight * ratio);
  canvas.className = "text-flight";
  canvas.setAttribute("aria-hidden", "true");
  document.body.append(canvas);

  const before = new Set<Element>(feed()?.querySelectorAll(".m.me .bub") ?? []);
  const born = performance.now();
  let frame = 0;
  let done = false;
  let bubble: HTMLElement | null = null;
  let landing: Cell[] = [];
  let endColor = startColor;
  let landedAt = { left: 0, top: 0 };
  let took = 0;

  const end = () => {
    if (done) return;
    done = true;
    cancelAnimationFrame(frame);
    window.clearTimeout(stuck);
    canvas.remove();
    if (bubble) {
      bubble.classList.remove("flight-landing");
      bubble.classList.add("flight-landed");
      const shown = bubble;
      window.setTimeout(() => shown.classList.remove("flight-landed"), 400);
    }
  };
  const stuck = window.setTimeout(end, STUCK_MS);

  const find = () => {
    const all = feed()?.querySelectorAll<HTMLElement>(".m.me .bub") ?? [];
    for (let i = all.length - 1; i >= 0; i--) {
      if (before.has(all[i])) continue;
      if ((all[i].textContent ?? "").trim() !== text.trim()) continue;
      const target = picture(all[i], cellSize);
      if (!target || !target.cells.length) return;
      bubble = all[i];
      landing = target.cells;
      endColor = target.color;
      landedAt = { left: target.left, top: target.top };
      // its own words wait until the pixels have landed
      bubble.classList.add("flight-landing");
      took = performance.now();
      return;
    }
  };

  const draw = () => {
    const now = performance.now();
    if (!bubble) find();
    if (!bubble && now - born > WAIT_MS) return end();
    // the message can move while they fly (the chat scrolls to it): land where it is now
    let dx = 0;
    let dy = 0;
    if (bubble) {
      const at = bubble.getBoundingClientRect();
      dx = at.left - landedAt.left;
      dy = at.top - landedAt.top;
    }
    const start = Math.max(took, born + STAND_MS);
    const progress = bubble ? Math.min(1, Math.max(0, (now - start) / FLIGHT_MS)) : 0;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);
    // in the air the pixels are the theme's accent
    const WARM = colour("o");
    let last = "";
    for (let i = 0; i < from.length; i++) {
      const to = bubble ? landing[targetOf(i, from.length, landing.length)] : null;
      const t = to ? travel(progress, i, from.length) : 0;
      const at = to ? flightPoint(from[i], { x: to.x + landedAt.left + dx, y: to.y + landedAt.top + dy }, t, i) : from[i];
      // standing still it is the text's colour; in the air it is warm; landed it is the message's
      const warm = to ? warmth(t) : 0;
      const base = t < 0.5 ? startColor : endColor;
      const r = Math.round(base[0] + (WARM[0] - base[0]) * warm);
      const g = Math.round(base[1] + (WARM[1] - base[1]) * warm);
      const b = Math.round(base[2] + (WARM[2] - base[2]) * warm);
      const color = `rgb(${r},${g},${b})`;
      if (color !== last) {
        ctx.fillStyle = color;
        last = color;
      }
      ctx.fillRect(Math.round(at.x), Math.round(at.y), cellSize, cellSize);
    }
    if (progress >= 1) return end();
    frame = requestAnimationFrame(draw);
  };
  draw();
  if (!done) frame = requestAnimationFrame(draw);
}
