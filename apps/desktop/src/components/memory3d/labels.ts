/**
 * The words beside the memories, as elements over the canvas (real text: sharp at any zoom, in
 * the theme's font). `lib/memoryLabels.ts` chooses them a few times a second; in between they only
 * follow their dots. They never take the pointer: the canvas asks `hit()`, so a drag that starts
 * on a word still turns the picture and a click on it opens the memory.
 */

import type { Memory } from "../../lib/api";
import { colour, hexOf, luminance, mixRgb } from "../../lib/theme";
import {
  LABEL_GAP,
  labelRect,
  labelText,
  leader,
  mostLabels,
  placeLabels,
  type LabelRoom,
  type LabelWish,
  type Rect,
  type Side,
} from "../../lib/memoryLabels";

/** A memory that may get words, where it is now. */
export interface Candidate {
  index: number;
  x: number;
  y: number;
  r: number;
  score: number;
  /** 0..1, how far back it is: the words fade with their dot. */
  visible: number;
  /** The open memory: brighter, on up to three lines. */
  main?: boolean;
}

interface Item {
  element: HTMLDivElement;
  /** The thin line back to the dot, for words that stand further out. */
  line: HTMLElement;
  index: number;
  width: number;
  height: number;
  side: Side;
  gap: number;
  main: boolean;
  shown: boolean;
  rect: Rect | null;
}

/** Candidates measured at most, best first: enough to fill the picture with some to spare. */
const TRIED = 40;

export class LabelLayer {
  readonly element: HTMLDivElement;
  private readonly items = new Map<number, Item>();
  private readonly pool: { element: HTMLDivElement; line: HTMLElement }[] = [];
  private ink: [number, number, number] = [255, 255, 255];

  /** `ground`: the colour behind the picture (the 3D view's own night, or the page's). */
  constructor(
    box: HTMLElement,
    groundToken: "night" | "bg",
    /** A dot's colour (0..255): a touch of it in the words says whose they are. */
    private readonly hue: (index: number) => readonly [number, number, number] | undefined,
  ) {
    this.element = document.createElement("div");
    this.element.className = "mlabels";
    this.element.setAttribute("aria-hidden", "true");
    this.element.setAttribute("data-testid", "memory-labels");
    this.colours(groundToken);
    box.append(this.element);
  }

  /** The theme's colours for words on this ground. The 3D picture is dark in every theme
   * (`night`): there it is the theme's text where that is light, else its light ground. */
  colours(groundToken: "night" | "bg") {
    const ground = colour(groundToken);
    const text = colour("txt");
    const ink = Math.abs(luminance(text) - luminance(ground)) > 0.3 ? text : colour("bg");
    this.ink = [ink[0], ink[1], ink[2]];
    this.element.style.setProperty("--lab-ground", hexOf(ground));
    this.element.style.setProperty("--lab-soft", hexOf(mixRgb(ink, ground, 0.14)));
  }

  /** The memories that have words now. */
  get shown(): number[] {
    return [...this.items.values()].filter((item) => item.shown).map((item) => item.index);
  }

  /** Choose again, in the room there is. */
  choose(candidates: Candidate[], nodes: readonly Memory[], room: LabelRoom) {
    const { view } = room;
    this.element.classList.toggle("small", view.right - view.left < 520);
    const most = mostLabels(view.right - view.left, view.bottom - view.top);
    const best = [...candidates]
      .sort((a, b) => this.rank(b) - this.rank(a) || a.index - b.index)
      .slice(0, TRIED);
    // write every new text first, then measure them all at once
    for (const c of best) this.ready(c, nodes[c.index]);
    const wishes: LabelWish[] = best.map((c) => {
      const item = this.items.get(c.index)!;
      if (!item.width) {
        this.fit(item.element);
        item.width = item.element.offsetWidth;
        item.height = item.element.offsetHeight;
      }
      return { ...c, score: this.rank(c), width: item.width, height: item.height, side: item.shown ? item.side : undefined, gap: item.gap, text: item.element.textContent ?? "" };
    });
    const placed = new Map(placeLabels(wishes, room, most).map((p) => [p.index, p]));
    const at = new Map(best.map((c) => [c.index, c]));
    for (const [index, item] of [...this.items]) {
      const spot = placed.get(index);
      const c = at.get(index);
      if (spot && c) {
        item.side = spot.side;
        item.gap = spot.gap;
        item.shown = true;
        item.element.style.opacity = (0.45 + 0.55 * Math.min(1, c.visible)).toFixed(2);
        this.put(item, c.x, c.y, c.r);
      } else {
        // fading out; its element is used again once it is no candidate and has had time to fade
        if (!item.shown && !c) this.drop(index, item);
        item.shown = false;
        this.hide(item);
      }
    }
  }

  /** Follow the dots: `place` gives where a memory is now, or null when it is out of the picture. */
  follow(place: (index: number) => { x: number; y: number; r: number } | null) {
    for (const item of this.items.values()) {
      const at = place(item.index);
      if (at) this.put(item, at.x, at.y, at.r);
      else this.hide(item);
    }
  }

  get following(): number[] {
    return [...this.items.keys()];
  }

  /** All words fade away, and are gone the next time this is asked. */
  fade() {
    for (const [index, item] of [...this.items]) {
      if (!item.shown) this.drop(index, item);
      item.shown = false;
      this.hide(item);
    }
  }

  /** The memory whose words are under a point of the box, or -1. */
  hit(x: number, y: number): number {
    for (const item of this.items.values()) {
      const r = item.rect;
      if (item.shown && r && x >= r.left - 2 && x <= r.right + 2 && y >= r.top - 2 && y <= r.bottom + 2) return item.index;
    }
    return -1;
  }

  clear() {
    for (const [index, item] of [...this.items]) this.drop(index, item);
  }

  dispose() {
    this.clear();
    this.element.remove();
  }

  /** Words already there stay while they are about as good as the ones that would replace them. */
  private rank(c: Candidate): number {
    return c.score * (this.items.get(c.index)?.shown ? 1.35 : 1);
  }

  private ready(c: Candidate, node: Memory | undefined) {
    let item = this.items.get(c.index);
    if (!item) {
      const { element, line } = this.pool.pop() ?? { element: document.createElement("div"), line: document.createElement("i") };
      element.className = "mlab";
      line.className = "mlab-line";
      element.style.opacity = line.style.opacity = "0";
      if (!element.isConnected) this.element.append(line, element);
      item = { element, line, index: c.index, width: 0, height: 0, side: "right", gap: LABEL_GAP, main: false, shown: false, rect: null };
      element.textContent = node ? labelText(node) : "";
      this.paint(item, c);
      this.items.set(c.index, item);
    }
    const main = Boolean(c.main);
    if (item.main !== main) {
      item.main = main;
      this.paint(item, c);
      item.element.classList.toggle("on", main);
      item.element.textContent = node ? labelText(node, main ? 92 : undefined) : "";
      item.width = item.height = 0;
    }
  }

  private hide(item: Item) {
    item.rect = null;
    item.element.style.opacity = item.line.style.opacity = "0";
  }

  private paint(item: Item, c: Candidate) {
    const hue = this.hue(c.index);
    item.element.style.color = hue ? hexOf(mixRgb(this.ink, [...hue], c.main ? 0.15 : 0.38)) : "";
  }

  /** Shorten the words until they fit their lines: a cut without its dots reads as a mistake. */
  private fit(element: HTMLDivElement) {
    for (let tries = 0; tries < 5 && element.scrollHeight > element.clientHeight + 1; tries++) {
      const text = element.textContent ?? "";
      element.textContent = labelText({ text: text.replace(/…$/, "") }, Math.floor(text.length * 0.86));
    }
  }

  private put(item: Item, x: number, y: number, r: number) {
    const rect = labelRect(x, y, r, item.width, item.height, item.side, item.gap);
    item.rect = item.shown ? rect : null;
    item.element.dataset.side = item.side;
    // on whole screen pixels: letters between them are soft and stand unevenly
    const dpr = window.devicePixelRatio || 1;
    const snap = (v: number) => Math.round(v * dpr) / dpr;
    item.element.style.transform = `translate(${snap(rect.left)}px, ${snap(rect.top)}px)`;
    const line = item.shown ? leader(x, y, r, rect, item.gap) : null;
    item.line.style.opacity = line ? "0.5" : "0";
    if (!line) return;
    const [x1, y1, x2, y2] = line;
    item.line.style.width = `${Math.hypot(x2 - x1, y2 - y1).toFixed(1)}px`;
    item.line.style.transform = `translate(${x1.toFixed(2)}px, ${y1.toFixed(2)}px) rotate(${Math.atan2(y2 - y1, x2 - x1).toFixed(4)}rad)`;
  }

  private drop(index: number, item: Item) {
    this.items.delete(index);
    this.hide(item);
    this.pool.push(item);
  }
}
