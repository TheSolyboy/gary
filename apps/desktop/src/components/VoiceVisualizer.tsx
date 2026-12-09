/**
 * The canvas every voice visualizer draws on (lib/visualizers.ts): 4px cells, each a dot that
 * fills 4/5 of its cell, lit through the Bayer 4 x 4 thresholds so a soft edge dithers away,
 * in the active theme's colours (his voice in the text colour, Gary's in the accent, thinking
 * in the deep glow). A change of state crossfades over a quarter of a second.
 *
 * About thirty frames a second while voice mode is on; nothing while the window is hidden.
 * With motion reduced the time stands still and only the level moves the picture.
 */

import { useEffect, useRef } from "react";
import { useThemeStamp } from "../lib/hooks";
import { useMotion } from "../lib/motion";
import { ditherFade, threshold } from "../lib/pixel";
import { colour, glowStrength, type RGB } from "../lib/theme";
import { VISUALIZERS, makeField, type Field, type VisualizerId } from "../lib/visualizers";
import type { Sound } from "../lib/voiceAudio";
import type { Phase } from "../lib/voiceLoop";

const CELL = 4;
const FRAME_MS = 1000 / 30;
const CROSSFADE_S = 0.25;

/** Three ramps, dim to bright, for the three tones: his, Gary's, thinking. */
function ramps(): RGB[][] {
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
function cellColour(all: RGB[][], tone: number, value: number): RGB {
  const at = (ramp: RGB[]) => {
    const x = Math.min(1, value * 1.1) * (ramp.length - 1);
    const i = Math.min(ramp.length - 2, Math.floor(x));
    return mix(ramp[i], ramp[i + 1], x - i);
  };
  const lo = Math.min(all.length - 2, Math.floor(tone));
  const f = tone - lo;
  return f <= 0.001 ? at(all[lo]) : mix(at(all[lo]), at(all[lo + 1]), f);
}

export function VoiceVisualizer({
  kind,
  phase,
  sample,
  onFrame,
}: {
  kind: VisualizerId;
  phase: Phase;
  /** The sound now (lib/voice.ts `sample`). */
  sample: () => Sound;
  /** Called after each frame is drawn (measurements). */
  onFrame?: () => void;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const moving = useMotion();
  const stamp = useThemeStamp();
  const phaseNow = useRef(phase);
  phaseNow.current = phase;
  const frameHook = useRef(onFrame);
  frameHook.current = onFrame;

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext?.("2d");
    if (!canvas || !ctx) return;
    const draw = VISUALIZERS[kind].draw;
    const colours = ramps();
    // a theme with pixels.glow 0 still shows the voice, a little less bright
    const strength = 0.75 + 0.25 * Math.min(1, glowStrength());
    const small = document.createElement("canvas");
    const smallCtx = small.getContext("2d");
    if (!smallCtx) return;
    let field: Field | null = null;
    let before: Field | null = null;
    let image: ImageData | null = null;
    let gaps: CanvasPattern | null = null;
    let scale = CELL;
    const memory: Record<string, unknown> = {};
    const memoryBefore: Record<string, unknown> = {};
    let shown: Phase = phaseNow.current;
    let from: Phase = shown;
    let blend = 1;
    let t = 2;
    let last = performance.now();
    let timer = 0;

    const lay = () => {
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return false;
      const w = Math.max(8, Math.floor(rect.width / CELL));
      const h = Math.max(8, Math.floor(rect.height / CELL));
      scale = Math.max(2, Math.round(CELL * Math.min(window.devicePixelRatio || 1, 2)));
      if (field && field.w === w && field.h === h) return true;
      field = makeField(w, h);
      before = makeField(w, h);
      small.width = w;
      small.height = h;
      canvas.width = w * scale;
      canvas.height = h * scale;
      image = smallCtx.createImageData(w, h);
      const tile = document.createElement("canvas");
      tile.width = tile.height = scale;
      const gap = Math.max(1, Math.round(scale * 0.2));
      const tileCtx = tile.getContext("2d");
      if (tileCtx) {
        tileCtx.fillRect(scale - gap, 0, gap, scale);
        tileCtx.fillRect(0, scale - gap, scale, gap);
        gaps = ctx.createPattern(tile, "repeat");
      }
      return true;
    };

    const frame = (dt: number) => {
      if (!field || !before || !image) return;
      const sound = sample();
      const phase = phaseNow.current;
      if (phase !== shown) {
        from = shown;
        shown = phase;
        blend = 0;
        Object.assign(memoryBefore, memory);
      }
      const still = !moving;
      draw(field, { t, dt, sound, phase: shown, still }, memory);
      if (blend < 1) {
        blend = still ? 1 : Math.min(1, blend + dt / CROSSFADE_S);
        draw(before, { t, dt, sound, phase: from, still }, memoryBefore);
      }
      const data = image.data;
      const { w, h, value, tone } = field;
      for (let y = 0; y < h; y++) {
        for (let x = 0; x < w; x++) {
          const i = y * w + x;
          let v = value[i];
          let tn = tone[i];
          if (blend < 1) {
            const k = blend * blend * (3 - 2 * blend);
            v = before.value[i] * (1 - k) + v * k;
            tn = v > 0 ? (before.tone[i] * before.value[i] * (1 - k) + tn * value[i] * k) / Math.max(1e-4, before.value[i] * (1 - k) + value[i] * k) : tn;
          }
          const o = i * 4;
          const lit = v > 0.01 ? ditherFade(v, threshold(x, y), 0.16) : 0;
          if (lit <= 0) {
            data[o + 3] = 0;
            continue;
          }
          const c = cellColour(colours, tn, v);
          data[o] = c[0];
          data[o + 1] = c[1];
          data[o + 2] = c[2];
          data[o + 3] = 255 * lit * strength;
        }
      }
      smallCtx.putImageData(image, 0, 0);
      ctx.globalCompositeOperation = "copy";
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(small, 0, 0, canvas.width, canvas.height);
      if (gaps) {
        ctx.globalCompositeOperation = "destination-out";
        ctx.fillStyle = gaps;
        ctx.fillRect(0, 0, canvas.width, canvas.height);
      }
      frameHook.current?.();
    };

    const tick = () => {
      timer = 0;
      if (document.hidden) return;
      const now = performance.now();
      if (now - last >= FRAME_MS - 4) {
        const dt = Math.min(0.25, (now - last) / 1000);
        last = now;
        if (moving) t += dt;
        frame(moving ? dt : 0);
      }
      timer = requestAnimationFrame(tick);
    };
    const wake = () => {
      if (timer || document.hidden) return;
      last = performance.now();
      timer = requestAnimationFrame(tick);
    };

    lay();
    const resize = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => lay() && frame(0));
    resize?.observe(canvas);
    document.addEventListener("visibilitychange", wake);
    wake();
    return () => {
      cancelAnimationFrame(timer);
      resize?.disconnect();
      document.removeEventListener("visibilitychange", wake);
    };
  }, [kind, moving, stamp, sample]);

  return <canvas ref={ref} className="vviz" aria-hidden="true" data-testid="voice-visualizer" data-kind={kind} data-phase={phase} />;
}
