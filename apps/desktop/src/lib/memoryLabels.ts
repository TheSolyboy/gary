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
  /** How far from the dot it stands now. */
  gap?: number;
  /** What it says: the same words are not written twice. */
  text?: string;
  /** The open memory: its words may stand across a link before it goes without. */
  main?: boolean;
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
  gap: number;
}

/** From the dot to its words, in pixels. A well-linked memory sits in the middle of its topic with
 * no room beside it: its words then stand further out, with a thin line back to it. */
export const LABEL_GAP = 7;
const GAPS = [LABEL_GAP, 24, 44];
/** Words stay this far from every other dot, in pixels. */
const CLEAR = 5;

/** Where a label's box is for a dot at (x, y). */
export function labelRect(x: number, y: number, r: number, width: number, height: number, side: Side, gap = LABEL_GAP): Rect {
  const corner = r * 0.7 + gap * 0.6;
  const left =
    side === "right" ? x + r + gap
    : side === "left" ? x - r - gap - width
    : side === "ne" || side === "se" ? x + corner
    : side === "nw" || side === "sw" ? x - corner - width
    : x - width / 2;
  const top =
    side === "below" ? y + r + gap
    : side === "above" ? y - r - gap - height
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

/** The line back from words that stand further out, from the dot's edge to them; null for words
 * right beside their dot. */
export function leader(x: number, y: number, r: number, box: Rect, gap: number): Line | null {
  if (gap <= LABEL_GAP) return null;
  const tx = Math.min(Math.max(x, box.left - 5), box.right + 5);
  const ty = Math.min(Math.max(y, box.top + 4), box.bottom - 4);
  const length = Math.hypot(tx - x, ty - y);
  if (length <= r + 6) return null;
  return [x + ((tx - x) * (r + 2)) / length, y + ((ty - y) * (r + 2)) / length, tx, ty];
}

/** How far a point is from a box. */
function off(box: Rect, x: number, y: number): number {
  return Math.hypot(Math.max(box.left - x, 0, x - box.right), Math.max(box.top - y, 0, y - box.bottom));
}

/** How near a line passes a point. */
function passes([x1, y1, x2, y2]: Line, x: number, y: number): number {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const t = Math.min(1, Math.max(0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(x1 + dx * t - x, y1 + dy * t - y);
}

function cut([ax, ay, bx, by]: Line, [cx, cy, dx, dy]: Line): boolean {
  const side = (px: number, py: number, qx: number, qy: number, rx: number, ry: number) =>
    Math.sign((qx - px) * (ry - py) - (qy - py) * (rx - px));
  return (
    side(ax, ay, bx, by, cx, cy) !== side(ax, ay, bx, by, dx, dy) &&
    side(cx, cy, dx, dy, ax, ay) !== side(cx, cy, dx, dy, bx, by)
  );
}

/** With fewer words than this in the picture, some may stand across a link. */
const AT_LEAST = 3;
/** So many words within this many pixels, and the rest of that topic goes without. */
const TOPIC_MOST = 3;
const TOPIC_REACH = 130;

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
  const leaders: Line[] = [];
  const at: { x: number; y: number }[] = [];
  const said = new Set<string>();
  const order = [...wishes].sort((a, b) => b.score - a.score || a.index - b.index);
  const place = (wish: LabelWish, crossings: number): boolean => {
    if (wish.text && said.has(wish.text)) return false;
    // a few from every topic in view, not all of one
    const beside = at.filter((p) => Math.hypot(p.x - wish.x, p.y - wish.y) < TOPIC_REACH).length;
    if (!lines.length && beside >= TOPIC_MOST) return false;
    // only the dots its words could reach on any side: a whole bank has thousands in view
    const most = GAPS[GAPS.length - 1];
    const wide = wish.width + wish.r + most + CLEAR;
    const tall = wish.height + wish.r + most + CLEAR;
    const near = dots.filter(
      (d) => d.index !== wish.index && Math.abs(d.x - wish.x) < wide + d.r && Math.abs(d.y - wish.y) < tall + d.r,
    );
    const spots: [Side, number][] = GAPS.flatMap((gap) => SIDES.map((side): [Side, number] => [side, gap]));
    if (wish.side) spots.unshift([wish.side, wish.gap ?? LABEL_GAP]);
    for (const [side, gap] of spots) {
      const box = labelRect(wish.x, wish.y, wish.r, wish.width, wish.height, side, gap);
      if (box.left < view.left || box.right > view.right || box.top < view.top || box.bottom > view.bottom) continue;
      if (rects.some((r) => meet(box, r, 7)) || taken.some((r) => meet(box, r, 4))) continue;
      // nearer to another dot than to their own they would read as that one's (a line back helps)
      const own = off(box, wish.x, wish.y) - wish.r;
      const clear = gap > LABEL_GAP ? CLEAR + 3 : Math.max(CLEAR, own + 3);
      const covers = near.some((d) => off(box, d.x, d.y) - d.r < clear);
      if (covers || lines.filter((line) => crosses(line, box)).length > crossings) continue;
      if (leaders.some((line) => crosses(line, box))) continue;
      const line = leader(wish.x, wish.y, wish.r, box, gap);
      if (
        line &&
        (rects.some((r) => crosses(line, r)) ||
          leaders.some((other) => cut(line, other)) ||
          near.some((d) => passes(line, d.x, d.y) < d.r + 4))
      )
        continue;
      out.push({ index: wish.index, side, gap });
      rects.push(box);
      at.push(wish);
      if (line) leaders.push(line);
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
    if (wish.main || out.length < Math.min(AT_LEAST, most)) place(wish, 2);
  }
  return out;
}

/** The most labels a picture of this size shows: a few on a phone, never a wall of text. */
export function mostLabels(width: number, height: number): number {
  return Math.round(Math.min(16, Math.max(4, (width * height) / 48_000)));
}
