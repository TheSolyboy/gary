/**
 * Quiff's jump out of the composer into the transcript, and its hop down to a new message: where
 * it is and which frame shows at each moment. Pure, so Vitest can step through it; the overlay in
 * `components/QuiffFlight.tsx` draws it.
 *
 * A point is where Quiff's feet are: the bottom centre of its idle body, in screen pixels. Every
 * pose is drawn with its idle-body corner placed from that point, so the body does not slide when
 * the frames change or when the compact sprite gives way to the full one at take-off.
 */

import { QUIFF } from "./quiffData";
import type { QuiffSize, QuiffState } from "./quiff";

export interface Point {
  x: number;
  y: number;
}

/** jump: out of the composer (compact crouch, full sprite from take-off). hop: from under one
 * answer down to under the new message (full all the way, a lower arc). fade: Motion is reduced,
 * so no flight, a fade out where it was and a fade in where it goes. */
export type FlightKind = "jump" | "hop" | "fade";

export const CROUCH_MS = 150;
export const FLIGHT_MS = 450;
export const LAND_MS = 150;
export const FADE_MS = 150;

export function flightMs(kind: FlightKind): number {
  return kind === "fade" ? FADE_MS * 2 : CROUCH_MS + FLIGHT_MS + LAND_MS;
}

/** How high the arc rises over the higher of the two points, in px. */
export function arcHeight(kind: FlightKind, from: Point, to: Point): number {
  const distance = Math.hypot(to.x - from.x, to.y - from.y);
  if (kind === "hop") return Math.round(Math.min(48, Math.max(24, distance * 0.3)));
  return Math.round(Math.min(90, Math.max(60, 60 + distance * 0.05)));
}

export interface FlightFrame {
  size: QuiffSize;
  /** The pose: a jump move (crouch, air, land), or the state shown while fading. */
  state: QuiffState;
  index: number;
  /** The feet, in whole screen pixels. */
  at: Point;
  opacity: number;
  done: boolean;
}

/**
 * The frame `t` ms into a flight from `from` (where Quiff stands now, in `fromSize`) to `to`
 * (under the newest message, always the full sprite). `rest` is the state the real Quiff shows
 * there, drawn while fading in.
 */
export function flightAt(
  kind: FlightKind,
  t: number,
  from: Point,
  to: Point,
  fromSize: QuiffSize,
  rest: QuiffState = "idle",
): FlightFrame {
  const whole = (p: Point): Point => ({ x: Math.round(p.x), y: Math.round(p.y) });
  const total = flightMs(kind);
  if (kind === "fade") {
    if (t < FADE_MS) {
      return { size: fromSize, state: "idle", index: 0, at: whole(from), opacity: 1 - Math.max(0, t) / FADE_MS, done: false };
    }
    const into = Math.min(1, (t - FADE_MS) / FADE_MS);
    return { size: "full", state: rest, index: 0, at: whole(to), opacity: into, done: t >= total };
  }
  if (t < CROUCH_MS) {
    const size = kind === "jump" ? fromSize : "full";
    return { size, state: "crouch", index: frameOf(size, "crouch", Math.max(0, t)), at: whole(from), opacity: 1, done: false };
  }
  if (t < CROUCH_MS + FLIGHT_MS) {
    const u = (t - CROUCH_MS) / FLIGHT_MS;
    const at = { x: from.x + (to.x - from.x) * u, y: arcY(u, from.y, to.y, arcHeight(kind, from, to)) };
    return { size: "full", state: "air", index: frameOf("full", "air", t - CROUCH_MS), at: whole(at), opacity: 1, done: false };
  }
  const landed = t - CROUCH_MS - FLIGHT_MS;
  return {
    size: "full",
    state: "land",
    index: frameOf("full", "land", Math.min(landed, LAND_MS - 1)),
    at: whole(to),
    opacity: 1,
    done: t >= total,
  };
}

/**
 * A thrown body: even speed across, and a parabola that tops out `height` px over the higher of
 * the two ends, so it rises, turns and comes down onto where it lands (straight up to the first
 * message as much as down to the next one). y(u) = y0 + d·u − A·u(1 − u), with A chosen so the
 * top is where it should be.
 */
export function arcY(u: number, y0: number, y1: number, height: number): number {
  const d = y1 - y0;
  const k = y0 - Math.min(y0, y1) + height; // from the start up to the top, > 0
  const a = d + 2 * k + Math.sqrt(Math.max(0, (d + 2 * k) ** 2 - d * d));
  return y0 + d * u - a * u * (1 - u);
}

function frameOf(size: QuiffSize, state: QuiffState, elapsed: number): number {
  const a = QUIFF[size][state];
  return Math.min(a.frames.length - 1, Math.floor(elapsed / a.ms));
}

/** The idle body of a size, in Quiff pixels: width and height. */
export function bodySize(size: QuiffSize): [number, number] {
  const frame = QUIFF[size].idle.frames[0];
  return [frame[0].length, frame.length];
}

/**
 * The feet of a Quiff canvas on screen: its rect, the box it is drawn in (`quiffBox`) and its
 * scale. The idle body's corner sits at (-left, -top) Quiff pixels into the box.
 */
export function feetOf(
  rect: { left: number; top: number; width: number; height: number },
  size: QuiffSize,
  box: [number, number, number, number],
  scale: number,
): Point {
  const [w, h] = bodySize(size);
  return {
    x: rect.left + (-box[0] + w / 2) * scale,
    y: rect.top + (-box[1] + h) * scale,
  };
}

/** Where a pose's canvas goes so the idle body's feet land on `at`: its top left corner, in
 * whole pixels, and its size in Quiff pixels (the frame's own). */
export function poseBox(size: QuiffSize, state: QuiffState, at: Point, scale: number): { left: number; top: number; width: number; height: number } {
  const a = QUIFF[size][state];
  const [w, h] = bodySize(size);
  const cornerX = at.x - (w * scale) / 2;
  const cornerY = at.y - h * scale;
  return {
    left: Math.round(cornerX - a.anchor[0] * scale),
    top: Math.round(cornerY - a.anchor[1] * scale),
    width: a.frames[0][0].length,
    height: a.frames[0].length,
  };
}

/** Whether a point is inside a rect, with a margin. */
export function inside(p: Point, r: { left: number; top: number; right: number; bottom: number }, margin = 0): boolean {
  return p.x >= r.left - margin && p.x <= r.right + margin && p.y >= r.top - margin && p.y <= r.bottom + margin;
}
