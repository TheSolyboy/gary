/**
 * Voice mode's visualizers: three ways to draw the sound in Gary's pixel layer
 * (docs/design/STYLE.md). Each is a small function from time, the sound and the loop's state to
 * a grid of cells; components/VoiceVisualizer.tsx draws the grid with the ordered dither in the
 * theme's colours, so all three share one canvas.
 *
 * A cell has a `value` (0..1, how lit it is; the dither decides which cells of a soft edge show)
 * and a `tone` that picks its colours: 0 is his voice (the text colour), 1 is Gary's (the
 * accent), 2 is thinking (the deep glow). So who is talking reads at a glance, and each
 * visualizer also gives the three states their own shape.
 *
 * Nothing pulses on a timer: what moves is the sound, or a slow drift. With motion reduced the
 * time stands still, and the level still shows.
 */

import { ditherFade, threshold } from "./pixel";
import type { RGB } from "./theme";
import type { Phase } from "./voiceLoop";
import type { Sound } from "./voiceAudio";

export const INK = 0;
export const ACCENT = 1;
export const EMBER = 2;

export interface Field {
  w: number;
  h: number;
  value: Float32Array;
  tone: Float32Array;
}

export interface Moment {
  /** Seconds; stands still with motion reduced. */
  t: number;
  /** Seconds since the last frame (0 when still). */
  dt: number;
  sound: Sound;
  phase: Phase;
  still: boolean;
}

/** A visualizer: fills `field` for a moment. `memory` is its own, kept between frames. */
export type Visualizer = (field: Field, moment: Moment, memory: Record<string, unknown>) => void;

export function makeField(w: number, h: number): Field {
  return { w, h, value: new Float32Array(w * h), tone: new Float32Array(w * h) };
}

/** Which picture a phase gets: his (listening), Gary's (speaking), or thinking. */
export function sideOf(phase: Phase): "his" | "gary" | "thinking" {
  if (phase === "listening" || phase === "hearing" || phase === "opening") return "his";
  if (phase === "speaking") return "gary";
  return "thinking";
}

/** A band of the spectrum at a place 0..1, read between bands. */
function bandAt(bands: Float32Array, at: number): number {
  const x = Math.max(0, Math.min(1, at)) * (bands.length - 1);
  const i = Math.floor(x);
  const f = x - i;
  return bands[i] * (1 - f) + (bands[Math.min(bands.length - 1, i + 1)] ?? 0) * f;
}

/** Smooth noise in 0..1 (value noise), for the slow drift. */
export function noise(x: number, y: number): number {
  const xi = Math.floor(x);
  const yi = Math.floor(y);
  const xf = x - xi;
  const yf = y - yi;
  const u = xf * xf * (3 - 2 * xf);
  const v = yf * yf * (3 - 2 * yf);
  const a = rand(xi, yi);
  const b = rand(xi + 1, yi);
  const c = rand(xi, yi + 1);
  const d = rand(xi + 1, yi + 1);
  return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
}

function rand(x: number, y: number): number {
  let h = (Math.imul(x, 374761393) + Math.imul(y, 668265263)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}

const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v);

// --- 1. Ember: one round light ----------------------------------------------------------------

/**
 * A round light in the middle. Listening it is a ring in his colour that his voice pushes out
 * and thickens, its edge bent by the spectrum; quiet, a thin ring that drifts a little.
 * Speaking it is a solid orb in Gary's colour that swells with his voice. Thinking it falls
 * apart into a few dim embers circling slowly.
 */
export const ember: Visualizer = (field, m, memory) => {
  const { w, h, value, tone } = field;
  const side = sideOf(m.phase);
  const level = m.sound.level;
  // the radius follows the level, eased so it swells and settles with the voice
  const target = side === "thinking" ? 0.5 : side === "his" ? 0.42 + level * 0.42 : 0.34 + level * 0.46;
  const r0 = (memory.r as number | undefined) ?? target;
  const r = m.dt ? r0 + (target - r0) * Math.min(1, m.dt * 10) : target;
  memory.r = r;
  const cx = (w - 1) / 2;
  const cy = (h - 1) / 2;
  // round on screen: cells are square, the field is wide; 1 is half the field's height
  const scale = h / 2;
  // thinking: where the embers are this frame
  const spin = m.t * 0.3;
  const embers: [number, number][] = [];
  if (side === "thinking") {
    for (let k = 0; k < 6; k++) {
      const a = spin + (k * Math.PI * 2) / 6 + 0.35 * Math.sin(m.t * 0.17 + k * 1.7);
      const orbit = r * (0.9 + 0.12 * Math.sin(m.t * 0.13 + k));
      embers.push([Math.cos(a) * orbit, Math.sin(a) * orbit]);
    }
  }
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const dx = (x - cx) / scale;
      const dy = (y - cy) / scale;
      const d = Math.hypot(dx, dy);
      let v = 0;
      let t = INK;
      if (d < 1.25) {
        // mirrored both ways: the low notes push the sides out, the high ones the top and bottom
        const along = Math.abs(Math.atan2(dy, Math.abs(dx))) / (Math.PI / 2);
        const drift = m.still ? 0.5 : noise(along * 4 + m.t * 0.12, m.t * 0.08 + (dx < 0 ? 5 : 0));
        if (side === "his") {
          // a ring his voice pushes out and thickens, its edge bent by his spectrum
          const edge = r * 0.82 + bandAt(m.sound.bands, along) * 0.2 + (drift - 0.5) * 0.06;
          const width = 0.06 + level * 0.11;
          v = Math.exp(-(((d - edge) / width) ** 2)) * (0.62 + level * 0.5);
          if (d < edge) v = Math.max(v, 0.5 * level * (d / edge) ** 3);
        } else if (side === "gary") {
          // a full orb, bright in the middle, its edge bent by Gary's spectrum, a halo around
          const edge = r * 0.8 + bandAt(m.sound.bands, along) * 0.26 + (drift - 0.5) * 0.05;
          const core = Math.sqrt(clamp01((edge - d) / (edge * 0.75)));
          const halo = Math.exp(-(((d - edge) / (0.07 + level * 0.1)) ** 2)) * 0.42;
          v = Math.max(core * (0.78 + level * 0.3), halo);
          t = ACCENT;
        } else {
          // thinking: the light gone out of the middle, a few embers drifting round it
          t = EMBER;
          for (const [ex, ey] of embers) {
            const q2 = (dx - ex) ** 2 + (dy - ey) ** 2;
            if (q2 < 0.09) v = Math.max(v, Math.exp(-q2 / 0.0121) * 0.62);
          }
        }
      }
      const i = y * w + x;
      value[i] = clamp01(v);
      tone[i] = t;
    }
  }
};

// --- 2. Columns: the spectrum as a row of bars ------------------------------------------------

/**
 * A row of pixel columns, mirrored up and down from the middle line, one per part of the
 * spectrum (low notes in the middle, high ones at the edges). Listening they are his colour;
 * speaking Gary's, and taller. Quiet, a dotted line that wanders slightly. Thinking, the line
 * alone in the deep glow, with a slow ripple running along it.
 */
export const columns: Visualizer = (field, m, memory) => {
  const { w, h, value, tone } = field;
  const side = sideOf(m.phase);
  const mid = (h - 1) / 2;
  const span = 4; // cells per column: three lit, one gap
  const count = Math.floor((w + 1) / span);
  const left = Math.floor((w + 1 - count * span) / 2);
  const kept = memory.heights as Float32Array | undefined;
  const heights = kept?.length === count ? kept : new Float32Array(count);
  memory.heights = heights;
  value.fill(0);
  const t = side === "his" ? INK : side === "gary" ? ACCENT : EMBER;
  for (let c = 0; c < count; c++) {
    // the low notes in the middle, the high ones out at both edges
    const from = Math.abs(c - (count - 1) / 2) / ((count - 1) / 2);
    const band = bandAt(m.sound.bands, from * 0.85);
    const quiet = m.still ? 0.5 : noise(c * 0.3 + m.t * 0.25, 7);
    let target: number;
    if (side === "thinking") {
      // a low line with a slow swell drifting along it
      target = 0.05 + 0.07 * (m.still ? 0.5 : noise(c * 0.08 - m.t * 0.35, 3)) ** 2;
    } else {
      const shape = 1 - from * 0.35; // taller towards the middle
      target = 0.05 + quiet * 0.035 + Math.min(0.92, band * shape * (0.45 + m.sound.level * 0.8));
    }
    // up at once, down smoothly
    heights[c] = m.dt ? (target > heights[c] ? target : heights[c] + (target - heights[c]) * Math.min(1, m.dt * 8)) : target;
    const reach = heights[c] * (mid + 1);
    for (let y = 0; y < h; y++) {
      const off = Math.abs(y - mid);
      const tip = reach - off;
      if (tip <= 0) continue;
      // solid inside, the last cell dithers away; brighter towards the middle line
      const v = Math.min(1, tip) * (0.55 + 0.45 * (1 - off / (mid + 1)));
      for (let k = 0; k < span - 1; k++) {
        const x = left + c * span + k;
        if (x >= w) continue;
        value[y * w + x] = v;
        tone[y * w + x] = t;
      }
    }
  }
};

// --- 3. Trace: the conversation as a strip ----------------------------------------------------

/**
 * A strip of sound over time, like a voice print: each moment is a column of its spectrum
 * (low notes in the middle, mirrored). His voice comes in from the right edge and Gary's from
 * the left, the way their messages sit in the chat, and slides across as it is said, so a
 * conversation leaves its print. Each moment is as tall as it was loud. Thinking, the strip
 * stops and dims. With motion reduced it shows only the moment, still, in the middle.
 */
export const trace: Visualizer = (field, m, memory) => {
  const { w, h, value, tone } = field;
  const side = sideOf(m.phase);
  const mid = (h - 1) / 2;
  let strip = memory.strip as Float32Array | undefined;
  let tones = memory.tones as Float32Array | undefined;
  if (!strip || strip.length !== w * h) {
    strip = new Float32Array(w * h);
    tones = new Float32Array(w * h);
    memory.strip = strip;
    memory.tones = tones;
    memory.carry = 0;
  }
  // one moment: as tall as it is loud, its spectrum the texture inside (low notes in the middle)
  const column = (into: Float32Array, intoTone: Float32Array, x: number, t: number, gain: number) => {
    const reach = Math.min(1, m.sound.instant * 1.15) * gain;
    for (let y = 0; y < h; y++) {
      const off = Math.abs(y - mid) / (mid + 0.5);
      const body = clamp01((reach - off) / 0.18);
      const b = bandAt(m.sound.bands, off * 0.8);
      into[y * w + x] = body * (0.45 + 0.6 * b);
      intoTone[y * w + x] = t;
    }
  };
  if (m.still) {
    value.fill(0);
    const t = side === "his" ? INK : side === "gary" ? ACCENT : EMBER;
    const cx = Math.floor(w / 2);
    for (let x = cx - 8; x <= cx + 8; x++) column(value, tone, x, t, 1 - Math.abs(x - cx) / 10);
    return;
  }
  // slide: about 28 cells a second, in whole cells
  const speed = side === "thinking" ? 0 : 28;
  let carry = (memory.carry as number) + m.dt * speed;
  const steps = Math.min(w, Math.floor(carry));
  carry -= steps;
  memory.carry = carry;
  const fromRight = side === "his";
  for (let s = 0; s < steps; s++) {
    for (let y = 0; y < h; y++) {
      const row = y * w;
      if (fromRight) {
        strip.copyWithin(row, row + 1, row + w);
        tones!.copyWithin(row, row + 1, row + w);
      } else {
        strip.copyWithin(row + 1, row, row + w - 1);
        tones!.copyWithin(row + 1, row, row + w - 1);
      }
    }
    column(strip, tones!, fromRight ? w - 1 : 0, side === "his" ? INK : ACCENT, 1);
  }
  // it fades with age; thinking stops it, and it dims faster
  const fade = side === "thinking" ? Math.exp(-m.dt * 0.9) : Math.exp(-m.dt * 0.12);
  for (let i = 0; i < strip.length; i++) strip[i] *= fade;
  for (let y = 0; y < h; y++) {
    const off = Math.abs(y - mid) / (mid + 0.5);
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      // the middle line is always there, faintly: quiet is calm, not dead
      const line = off < 0.05 ? (side === "thinking" ? 0.3 : 0.22) * (0.75 + 0.25 * noise(x * 0.15 + m.t * 0.3, 3)) : 0;
      const v = strip[i];
      value[i] = Math.max(v, line);
      tone[i] = v > line ? tones![i] : side === "thinking" ? EMBER : side === "gary" ? ACCENT : INK;
    }
  }
};

// --- painting -----------------------------------------------------------------------------------

/** Three ramps, dim to bright, for the three tones: his (text), Gary's (accent), thinking. */
export function toneRamps(colour: (token: string) => RGB): RGB[][] {
  return [
    [colour("dim"), colour("mut"), colour("txt")],
    [colour("glow"), colour("o"), colour("o2")],
    [colour("ramp1"), colour("ramp2"), colour("glow")],
  ];
}

function mix(a: RGB, b: RGB, f: number): RGB {
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
}

/** The colour of a cell: along its tone's ramp by how lit it is, between tones by its tone. */
export function cellColour(ramps: RGB[][], tone: number, value: number): RGB {
  const at = (ramp: RGB[]) => {
    const x = Math.min(1, value * 1.1) * (ramp.length - 1);
    const i = Math.min(ramp.length - 2, Math.floor(x));
    return mix(ramp[i], ramp[i + 1], x - i);
  };
  const lo = Math.max(0, Math.min(ramps.length - 2, Math.floor(tone)));
  const f = Math.min(1, tone - lo);
  return f <= 0.001 ? at(ramps[lo]) : mix(at(ramps[lo]), at(ramps[lo + 1]), f);
}

/**
 * The field as RGBA, one pixel a cell: each cell lit through its Bayer threshold (a soft edge
 * dithers away), `before` crossfaded in while `blend` < 1. `strength` scales the alpha.
 */
export function paintField(
  field: Field,
  data: Uint8ClampedArray,
  ramps: RGB[][],
  strength = 1,
  before: Field | null = null,
  blend = 1,
): void {
  const { w, h, value, tone } = field;
  const k = blend * blend * (3 - 2 * blend);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      let v = value[i];
      let tn = tone[i];
      if (before && blend < 1) {
        const a = before.value[i] * (1 - k);
        const b = v * k;
        v = a + b;
        tn = v > 1e-4 ? (before.tone[i] * a + tn * b) / v : tn;
      }
      const o = i * 4;
      // thresholds scaled so a cell at 1 is always fully lit
      const lit = v > 0.01 ? ditherFade(v, threshold(x, y) * 0.84, 0.16) : 0;
      if (lit <= 0) {
        data[o + 3] = 0;
        continue;
      }
      const c = cellColour(ramps, tn, v);
      data[o] = c[0];
      data[o + 1] = c[1];
      data[o + 2] = c[2];
      data[o + 3] = 255 * lit * strength;
    }
  }
}

export const VISUALIZERS = {
  ember: { label: "Ember", about: "One round light: a ring for your voice, a full orb for Gary's.", draw: ember },
  columns: { label: "Columns", about: "The voice's spectrum as a row of pixel bars.", draw: columns },
  trace: { label: "Trace", about: "A strip of the conversation: you from the right, Gary from the left.", draw: trace },
} as const;

export type VisualizerId = keyof typeof VISUALIZERS;
export const DEFAULT_VISUALIZER: VisualizerId = "ember";

export function visualizerId(value: unknown): VisualizerId {
  return typeof value === "string" && value in VISUALIZERS ? (value as VisualizerId) : DEFAULT_VISUALIZER;
}
