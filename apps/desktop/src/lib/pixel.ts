/**
 * The pixel layer's maths (docs/design/STYLE.md, "The pixel layer"): ordered dither, the warm
 * glow as a field, and the hold-to-approve bar. Pure functions, so they are tested; the drawing
 * is in components/Dither.tsx, lib/sweep.ts and components/HoldButton.tsx.
 */

import { colour, glowStrength } from "./theme";

/** Bayer 4 x 4, as thresholds in 0..1. The same matrix the website and the iPhone app use. */
export const BAYER: readonly number[] = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map(
  (v) => (v + 0.5) / 16,
);

/** The dither threshold of cell (x, y). */
export function threshold(x: number, y: number): number {
  return BAYER[(y & 3) * 4 + (x & 3)];
}

/** A stable 0..1 number for a cell and a frame: the flicker. */
export function hash(x: number, y: number, seed: number): number {
  let h = (Math.imul(x, 374761393) + Math.imul(y, 668265263) + Math.imul(seed, 982451653)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}

/** A soft light: centre x, centre y, radius x, radius y (all in 0..1 of the surface), strength. */
export type Blob = readonly [number, number, number, number, number];

/**
 * The window's glows: a light over the top and one in each lower corner. The middle, where the
 * work is, stays dark.
 */
export const WINDOW_GLOW: readonly Blob[] = [
  [0.6, -0.14, 0.62, 0.52, 1],
  [-0.08, 1.02, 0.34, 0.46, 0.55],
  [1.06, 1.1, 0.4, 0.42, 0.45],
];

/**
 * From dark to light, picked by how strong the field is in a cell. A working tool has text
 * straight on its ground, so the window's ramp stays in the browns; the bright one is for a
 * contained picture (the website's plates). These are Gary's own colours; the app draws the
 * theme's (`glowRamp()`).
 */
export const GLOW_RAMP: readonly string[] = [
  "rgba(120,52,14,.4)",
  "rgba(160,76,20,.5)",
  "rgba(194,98,28,.6)",
  "#c9701f",
];
export const GLOW_RAMP_BRIGHT: readonly string[] = [
  "rgba(120,52,14,.55)",
  "rgba(194,98,28,.7)",
  "#e2801f",
  "#ffb35c",
];

/**
 * The window's ramp in the active theme, as bytes for image data: built from the theme's glow
 * and ground (lib/theme.ts ramp0..2, glow), each step as strong as the theme's `pixels.glow`
 * says (1 is Gary's own, 0 draws nothing).
 */
export function glowRamp(): [number, number, number, number][] {
  const k = glowStrength();
  return (
    [
      ["ramp0", 0.4],
      ["ramp1", 0.5],
      ["ramp2", 0.6],
      ["glow", 1],
    ] as const
  ).map(([token, alpha]) => [...colour(token), Math.round(alpha * k * 255)] as [number, number, number, number]);
}

/** A rectangle the glow keeps out of (the chat's transcript), in the same units as the point. */
export type Calm = { left: number; top: number; right: number; bottom: number };

/**
 * How much of the glow is left at (x, y): nothing inside a calm rectangle, all of it `feather`
 * away, a smooth step in between. The dither turns that step into pixels thinning out.
 */
export function calmFactor(x: number, y: number, calm: readonly Calm[], feather: number): number {
  let factor = 1;
  for (const r of calm) {
    const dx = Math.max(r.left - x, 0, x - r.right);
    const dy = Math.max(r.top - y, 0, y - r.bottom);
    const d = Math.min(1, Math.hypot(dx, dy) / feather);
    factor *= d * d * (3 - 2 * d);
  }
  return factor;
}

/** The glow at (u, v) in 0..1 at time t (seconds): the lights, with a slow wave through them. */
export function glowAt(
  blobs: readonly Blob[],
  u: number,
  v: number,
  t: number,
  gain = 1,
  seed = 0,
): number {
  let d = 0;
  for (const [cx, cy, rx, ry, a] of blobs) {
    const q = ((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2;
    if (q < 1) d += a * (1 - q) * (1 - q);
  }
  return gain * d * (0.7 + 0.3 * Math.sin(t * 0.9 + seed + u * 9 - v * 5));
}

/**
 * The same glow over a grid of w x h cells, with everything that does not change from frame to
 * frame worked out once: only the cells a light reaches are kept, each with its strength (the
 * calm areas already taken out) and the sine and cosine of its place in the wave.
 */
export type GlowGrid = {
  w: number;
  h: number;
  /** Indexes (y * w + x) of the cells that can light up. */
  cells: Uint32Array;
  strength: Float32Array;
  sin: Float32Array;
  cos: Float32Array;
  /** Each kept cell's dither threshold, and the sine and cosine of its own shimmer phase. */
  threshold: Float32Array;
  shimmerSin: Float32Array;
  shimmerCos: Float32Array;
};

export function glowGrid(
  blobs: readonly Blob[],
  w: number,
  h: number,
  gain = 1,
  /** How much of the glow is left in cell (x, y), 0..1 (see calmFactor). */
  keep?: (x: number, y: number) => number,
): GlowGrid {
  const cells: number[] = [];
  const strength: number[] = [];
  const sin: number[] = [];
  const cos: number[] = [];
  const thresholds: number[] = [];
  const shimmerSin: number[] = [];
  const shimmerCos: number[] = [];
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const u = x / w;
      const v = y / h;
      let d = 0;
      for (const [cx, cy, rx, ry, a] of blobs) {
        const q = ((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2;
        if (q < 1) d += a * (1 - q) * (1 - q);
      }
      d *= gain;
      if (d > 0.01 && keep) d *= keep(x, y);
      if (d <= 0.01) continue;
      const phase = u * 9 - v * 5;
      cells.push(y * w + x);
      strength.push(d);
      sin.push(Math.sin(phase));
      cos.push(Math.cos(phase));
      thresholds.push(threshold(x, y));
      const own = hash(x, y, 0) * Math.PI * 2;
      shimmerSin.push(Math.sin(own));
      shimmerCos.push(Math.cos(own));
    }
  return {
    w,
    h,
    cells: Uint32Array.from(cells),
    strength: Float32Array.from(strength),
    sin: Float32Array.from(sin),
    cos: Float32Array.from(cos),
    threshold: Float32Array.from(thresholds),
    shimmerSin: Float32Array.from(shimmerSin),
    shimmerCos: Float32Array.from(shimmerCos),
  };
}

/** The value of the grid's i-th kept cell at time t: glowAt, from the parts worked out before. */
export function glowGridAt(grid: GlowGrid, i: number, t: number, seed = 0): number {
  const a = t * 0.9 + seed;
  // sin(a + phase) = sin a cos phase + cos a sin phase
  return grid.strength[i] * (0.7 + 0.3 * (Math.sin(a) * grid.cos[i] + Math.cos(a) * grid.sin[i]));
}

/**
 * How lit a cell is, 0..1. A hard dither pops a cell on at its threshold; here it fades in over
 * `soft` above the threshold, so a wave passing through looks smooth at any frame rate.
 */
export function ditherFade(value: number, cellThreshold: number, soft = 0.12): number {
  const k = (value - cellThreshold) / soft;
  if (k <= 0) return 0;
  if (k >= 1) return 1;
  return k * k * (3 - 2 * k);
}

/** How much each cell's own slow shimmer adds to or takes from the glow. */
export const SHIMMER = 0.07;

/**
 * Paint the glow at time t into RGBA `data` (w x h, one pixel a cell, cleared first): every kept
 * cell fades in above its threshold and takes its colour from along the ramp, so nothing jumps
 * from one frame to the next.
 */
export function paintGlow(
  grid: GlowGrid,
  data: Uint8ClampedArray,
  t: number,
  ramp: readonly (readonly [number, number, number, number])[],
  seed = 0,
): void {
  data.fill(0);
  const wave = t * 0.9 + seed;
  const sw = Math.sin(wave);
  const cw = Math.cos(wave);
  const own = t * 1.3;
  const so = Math.sin(own);
  const co = Math.cos(own);
  const last = ramp.length - 1;
  const { cells, strength, sin, cos, threshold: th, shimmerSin, shimmerCos } = grid;
  for (let i = 0; i < cells.length; i++) {
    const value =
      strength[i] * (0.7 + 0.3 * (sw * cos[i] + cw * sin[i])) + SHIMMER * (so * shimmerCos[i] + co * shimmerSin[i]);
    const fade = ditherFade(value, th[i]);
    if (fade <= 0) continue;
    const at = Math.min(last, Math.max(0, value * ramp.length * 0.9));
    const lo = Math.floor(at);
    const hi = Math.min(last, lo + 1);
    const f = at - lo;
    const a = ramp[lo];
    const b = ramp[hi];
    const o = cells[i] * 4;
    data[o] = a[0] + (b[0] - a[0]) * f;
    data[o + 1] = a[1] + (b[1] - a[1]) * f;
    data[o + 2] = a[2] + (b[2] - a[2]) * f;
    data[o + 3] = (a[3] + (b[3] - a[3]) * f) * fade;
  }
}

/** "rgba(120,52,14,.4)" or "#c9701f" as four bytes, for writing straight into image data. */
export function colourBytes(colour: string): [number, number, number, number] {
  const hex = /^#([0-9a-f]{6})$/i.exec(colour);
  if (hex) {
    const n = parseInt(hex[1], 16);
    return [n >> 16, (n >> 8) & 255, n & 255, 255];
  }
  const parts = /^rgba?\(([^)]+)\)$/.exec(colour)?.[1].split(",").map(Number);
  if (!parts || parts.length < 3 || parts.some(Number.isNaN)) throw new Error(`not a colour: ${colour}`);
  return [parts[0], parts[1], parts[2], Math.round((parts[3] ?? 1) * 255)];
}

/**
 * Which step of the ramp cell (x, y) is drawn in for a field value, or -1 when it stays dark:
 * the value plus a little flicker against the cell's threshold.
 */
export function ditherLevel(
  value: number,
  x: number,
  y: number,
  frame: number,
  levels: number,
  flicker = 0.16,
): number {
  if (value <= 0.01) return -1;
  const v = value + (hash(x, y, frame) - 0.5) * flicker;
  if (v <= threshold(x, y)) return -1;
  return Math.min(levels - 1, Math.floor(v * levels * 0.9));
}

/** Hold to approve: how long a hold takes, and how fast the bar empties when let go. */
export const HOLD_MS = 1200;
export const DRAIN_MS = 380;

/** The bar after `dt` milliseconds: it fills while held and empties when not. 0..1. */
export function holdStep(progress: number, held: boolean, dt: number): number {
  const next = progress + (held ? dt / HOLD_MS : -dt / DRAIN_MS);
  return Math.max(0, Math.min(1, next));
}

/**
 * The bar's segments at a progress: each goes 0 (empty), 1 (coarse dither), 2 (fine dither),
 * 3 (full) as the fill passes through it.
 */
export function segmentLevels(progress: number, count: number): number[] {
  const filled = Math.max(0, Math.min(1, progress)) * count;
  return Array.from({ length: count }, (_, i) =>
    filled >= i + 1 ? 3 : filled > i + 0.66 ? 2 : filled > i + 0.33 ? 1 : 0,
  );
}

/** How many segments fit a bar this wide (one per 9 px, between 8 and 40). */
export function segmentCount(width: number): number {
  return Math.max(8, Math.min(40, Math.round(width / 9)));
}

/**
 * The sweep: whether cell (x, y) is lit when the band's head is at `head` (in cells). The band
 * is densest at its head and thins out to both sides by the dither thresholds.
 */
export function sweepLit(x: number, y: number, head: number, band: number): boolean {
  return 1 - Math.abs(x - head) / band > threshold(x, y) + 0.05;
}

/** The page wave (lib/wave.ts): how wide the wave is, in parts of its whole reach. */
export const WAVE_BAND = 0.24;

/**
 * One cell of the page wave, the line between the old page and the new one. `distance` is how
 * far the cell is from the wave's origin (0..1) and `front` how far the wave's leading edge has
 * come. `alpha` is how solid the cell is: nothing ahead of the wave or behind it, dithered at
 * both edges, solid at the crest (the middle), where the old page is cut away. `depth` runs
 * from 0 at the leading edge to 1 at the trailing one, for the colour.
 */
export function waveCell(distance: number, front: number, cellThreshold: number): { alpha: number; depth: number } {
  const depth = (front - distance) / WAVE_BAND;
  if (depth <= 0 || depth >= 1) return { alpha: 0, depth: 0 };
  // 0 at both edges, 1 at the crest; the ordered dither decides which cells of an edge are lit
  const crest = 1 - Math.abs(2 * depth - 1);
  return { alpha: ditherFade(crest * 1.3, cellThreshold * 0.85, 0.15), depth };
}
