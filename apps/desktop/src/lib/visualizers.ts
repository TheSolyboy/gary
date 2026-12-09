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
  // radius follows the level, smoothed so it swells and settles like a breath of sound
  const target = side === "thinking" ? 0.2 : 0.28 + level * 0.55;
  const r0 = (memory.r as number | undefined) ?? target;
  const r = m.dt ? r0 + (target - r0) * Math.min(1, m.dt * 9) : target;
  memory.r = r;
  const cx = (w - 1) / 2;
  const cy = (h - 1) / 2;
  // the light is round on screen: cells are square, the field is wide
  const scale = h / 2;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const dx = (x - cx) / scale;
      const dy = (y - cy) / scale;
      const d = Math.hypot(dx, dy);
      const angle = Math.atan2(dy, Math.abs(dx)); // mirrored: low notes left and right alike
      const along = (angle + Math.PI / 2) / Math.PI; // 0 top .. 1 bottom
      const drift = m.still ? 0.5 : noise(along * 3 + m.t * 0.15, m.t * 0.1);
      let v = 0;
      let t = INK;
      if (side === "his") {
        const edge = r * 0.78 + bandAt(m.sound.bands, along) * 0.22 + (drift - 0.5) * 0.05;
        const width = 0.05 + level * 0.12;
        v = Math.exp(-(((d - edge) / width) ** 2)) * (0.55 + level * 0.6);
        // a little glow inside the ring while he talks
        if (d < edge) v = Math.max(v, (level * 0.45 * (1 - d / edge)) ** 1.5);
      } else if (side === "gary") {
        const edge = r * 0.75 + bandAt(m.sound.bands, along) * 0.3 + (drift - 0.5) * 0.04;
        v = clamp01((edge - d) / (edge * 0.55)) * (0.65 + level * 0.5);
        t = ACCENT;
      } else {
        // embers: a few soft spots on a slow orbit, the light gone out of the middle
        t = EMBER;
        const spin = m.t * 0.35;
        for (let k = 0; k < 5; k++) {
          const a = spin + (k * Math.PI * 2) / 5 + Math.sin(m.t * 0.21 + k) * 0.3;
          const ex = Math.cos(a) * 0.42;
          const ey = Math.sin(a) * 0.42;
          const q = Math.hypot(dx - ex, dy - ey);
          v = Math.max(v, Math.exp(-((q / 0.13) ** 2)) * 0.55);
        }
        v = Math.max(v, Math.exp(-((d / 0.1) ** 2)) * 0.35);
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
  const span = 3; // cells per column, one of them a gap
  const count = Math.floor(w / span);
  const left = Math.floor((w - count * span) / 2);
  const heights = (memory.heights as Float32Array | undefined)?.length === count ? (memory.heights as Float32Array) : new Float32Array(count);
  memory.heights = heights;
  value.fill(0);
  for (let c = 0; c < count; c++) {
    // the middle columns are the low notes
    const from = Math.abs(c - (count - 1) / 2) / ((count - 1) / 2);
    const band = bandAt(m.sound.bands, from);
    const quiet = m.still ? 0.5 : noise(c * 0.35 + m.t * 0.4, 7);
    let target: number;
    if (side === "thinking") target = 0.04 + 0.05 * (m.still ? 0.5 : Math.max(0, Math.sin(c * 0.22 - m.t * 1.3)));
    else target = 0.05 + quiet * 0.04 + band * (side === "gary" ? 1 : 0.9) * (0.35 + m.sound.level * 0.75);
    // up at once, down smoothly
    heights[c] = m.dt ? (target > heights[c] ? target : heights[c] + (target - heights[c]) * Math.min(1, m.dt * 7)) : target;
    const reach = heights[c] * mid;
    for (let y = 0; y < h; y++) {
      const off = Math.abs(y - mid);
      const v = clamp01(reach - off + 0.6);
      if (v <= 0) continue;
      // brighter towards the middle, the tip dithers away
      const lit = v * (0.55 + 0.45 * (1 - off / (mid + 1)));
      for (let k = 0; k < span - 1; k++) {
        const i = y * w + left + c * span + k;
        value[i] = Math.min(1, lit);
        tone[i] = side === "his" ? INK : side === "gary" ? ACCENT : EMBER;
      }
    }
  }
};

// --- 3. Trace: the conversation as a strip ----------------------------------------------------

/**
 * A strip of sound over time, like a voice print: each moment is a column of its spectrum
 * (low notes in the middle, mirrored). His voice comes in from the right edge and Gary's from
 * the left, the way their messages sit in the chat, and slides across as it is said, so a
 * conversation leaves its print. Thinking, the strip stops, dims and draws together towards
 * the middle line. With motion reduced it shows only the moment's spectrum, still.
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
  const column = (into: Float32Array, intoTone: Float32Array, x: number, t: number, gain: number) => {
    for (let y = 0; y < h; y++) {
      const off = Math.abs(y - mid) / (mid + 0.5);
      const b = bandAt(m.sound.bands, off);
      const v = clamp01((b * (0.4 + m.sound.level * 0.9) - off * 0.25) * gain + (off < 0.05 ? 0.12 : 0));
      into[y * w + x] = v;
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
  // fade with age; thinking draws it together towards the line and dims it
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
