/**
 * The words beside the memories, once the picture is close enough to read some: which memories
 * get them, on which side, and what they say. Shared by the 3D view, the flat map and the
 * iPhone's bundled stage. Nothing here touches the DOM (components/memory3d/labels.ts does).
 */

import type { Memory } from "./api";
import { oneLine, splitFact } from "./memory";

/** A memory in words short enough to stand beside its dot: the fact without its notes, cut at a
 * word. */
export function labelText(memory: Pick<Memory, "text">, most = 50): string {
  const line = oneLine(splitFact(memory.text ?? "").fact);
  if (line.length <= most) return line;
  const cut = line.slice(0, most - 1);
  // a cut that falls right after a word keeps it
  const space = line[most - 1] === " " ? cut.length : cut.lastIndexOf(" ");
  return `${cut.slice(0, space > most * 0.6 ? space : most - 1).replace(/[\s,.;:|(–-]+$/, "")}…`;
}

export interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export interface LabelWish {
  index: number;
  x: number;
  y: number;
  /** The dot's radius in CSS pixels (with its ring). */
  r: number;
  /** Higher goes first. */
  score: number;
  width: number;
  height: number;
  /** The side it stands on now, kept while it still fits so words do not jump about. */
  side?: Side;
  /** What it says: the same words are not written twice. */
  text?: string;
}

/** Beside the dot, else at a corner, else over or under it. */
export type Side = "right" | "left" | "ne" | "se" | "nw" | "sw" | "below" | "above";
const SIDES: Side[] = ["right", "left", "ne", "se", "nw", "sw", "below", "above"];

/** A link on the screen: x1, y1, x2, y2. */
export type Line = [number, number, number, number];

/** What the words have to fit in between. */
export interface LabelRoom {
  /** The part of the picture that can be seen. */
  view: Rect;
  /** What lies over it. */
  taken: readonly Rect[];
  /** Dots words must not cover. */
  dots: readonly { index: number; x: number; y: number; r: number }[];
  /** Links words must not cross. */
  lines?: readonly Line[];
}

export interface Placed {
  index: number;
  side: Side;
}

export const LABEL_GAP = 7;
/** Words stay this far from every other dot, in pixels. */
const CLEAR = 5;

/** Where a label's box is for a dot at (x, y). */
export function labelRect(x: number, y: number, r: number, width: number, height: number, side: Side): Rect {
  const corner = r * 0.7 + LABEL_GAP * 0.6;
  const left =
    side === "right" ? x + r + LABEL_GAP
    : side === "left" ? x - r - LABEL_GAP - width
    : side === "ne" || side === "se" ? x + corner
    : side === "nw" || side === "sw" ? x - corner - width
    : x - width / 2;
  const top =
    side === "below" ? y + r + LABEL_GAP
    : side === "above" ? y - r - LABEL_GAP - height
    : side === "ne" || side === "nw" ? y - corner - height
    : side === "se" || side === "sw" ? y + corner
    : y - height / 2;
  return { left, top, right: left + width, bottom: top + height };
}

function meet(a: Rect, b: Rect, room = 0): boolean {
  return a.left < b.right + room && b.left < a.right + room && a.top < b.bottom + room && b.top < a.bottom + room;
}

/** Whether a line passes through a box (Liang and Barsky's clipping). */
export function crosses([x1, y1, x2, y2]: Line, box: Rect): boolean {
  let from = 0;
  let to = 1;
  const dx = x2 - x1;
  const dy = y2 - y1;
  for (const [p, q] of [
    [-dx, x1 - box.left],
    [dx, box.right - x1],
    [-dy, y1 - box.top],
    [dy, box.bottom - y1],
  ]) {
    if (p === 0) {
      if (q < 0) return false;
      continue;
    }
    const t = q / p;
    if (p < 0) from = Math.max(from, t);
    else to = Math.min(to, t);
    if (from > to) return false;
  }
  return true;
}

/** With fewer words than this in the picture, some may stand across a link. */
const AT_LEAST = 3;

/**
 * Who gets words: best first, each on the first side (the one it had before the others) where
 * they are inside the view and touch no other words, no bright dot, no lit link and nothing lying
 * over the picture. One that fits nowhere goes without: tangled words are worse than none. Only
 * when nearly all would (a memory with links to every side), a few may stand across one or two
 * links; the outline round the letters keeps them readable.
 */
export function placeLabels(wishes: readonly LabelWish[], room: LabelRoom, most: number): Placed[] {
  const { view, taken, dots, lines = [] } = room;
  const out: Placed[] = [];
  const rects: Rect[] = [];
  const said = new Set<string>();
  const order = [...wishes].sort((a, b) => b.score - a.score || a.index - b.index);
  const place = (wish: LabelWish, crossings: number): boolean => {
    if (wish.text && said.has(wish.text)) return false;
    // only the dots its words could reach on any side: a whole bank has thousands in view
    const wide = wish.width + wish.r + LABEL_GAP + CLEAR;
    const tall = wish.height + wish.r + LABEL_GAP + CLEAR;
    const near = dots.filter(
      (d) => d.index !== wish.index && Math.abs(d.x - wish.x) < wide + d.r && Math.abs(d.y - wish.y) < tall + d.r,
    );
    const sides = wish.side ? [wish.side, ...SIDES.filter((side) => side !== wish.side)] : SIDES;
    for (const side of sides) {
      const box = labelRect(wish.x, wish.y, wish.r, wish.width, wish.height, side);
      if (box.left < view.left || box.right > view.right || box.top < view.top || box.bottom > view.bottom) continue;
      if (rects.some((r) => meet(box, r, 7)) || taken.some((r) => meet(box, r, 4))) continue;
      // near another dot they would read as that one's
      const covers = near.some(({ x, y, r }) => {
        const reach = r + CLEAR;
        return box.left < x + reach && box.right > x - reach && box.top < y + reach && box.bottom > y - reach;
      });
      if (covers || lines.filter((line) => crosses(line, box)).length > crossings) continue;
      out.push({ index: wish.index, side });
      rects.push(box);
      if (wish.text) said.add(wish.text);
      return true;
    }
    return false;
  };
  const without: LabelWish[] = [];
  for (const wish of order) {
    if (out.length >= most) break;
    if (!place(wish, 0)) without.push(wish);
  }
  for (const wish of without) {
    if (out.length >= Math.min(AT_LEAST, most)) break;
    place(wish, 2);
  }
  return out;
}

/** The most labels a picture of this size shows: a few on a phone, never a wall of text. */
export function mostLabels(width: number, height: number): number {
  return Math.round(Math.min(16, Math.max(4, (width * height) / 48_000)));
}
