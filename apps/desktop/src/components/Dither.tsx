/**
 * The warm glow behind the panels, drawn as ordered-dither pixels that drift slowly instead of
 * blurred shapes (docs/design/STYLE.md, "The pixel layer"). A few frames a second are enough
 * for a drift; nothing is drawn while the window is hidden or the canvas is off screen, and
 * with motion reduced it is one still picture.
 *
 * The glow keeps out of anything marked `data-calm` (the chat's transcript): around it the
 * pixels thin out, so text is never read on top of them.
 */

import { useEffect, useRef } from "react";
import { useMotion } from "../lib/motion";
import {
  GLOW_RAMP,
  WINDOW_GLOW,
  calmFactor,
  colourBytes,
  ditherLevel,
  glowGrid,
  glowGridAt,
  type Blob,
  type Calm,
  type GlowGrid,
} from "../lib/pixel";

const FPS = 5;
/** A frame never touches more cells than this: a very large window gets larger cells. */
const MAX_CELLS = 90_000;
/** How far from a calm area the glow is back to full, in px. */
const FEATHER = 110;
const RAMP = GLOW_RAMP.map(colourBytes);

export function DitherGlow({
  blobs = WINDOW_GLOW,
  gain = 0.75,
  cell = 4,
  seed = 0,
}: {
  blobs?: readonly Blob[];
  gain?: number;
  cell?: number;
  seed?: number;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const moving = useMotion();

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext?.("2d");
    if (!canvas || !ctx) return;
    // the cells are drawn one pixel each on a small canvas, then scaled up with hard edges;
    // the gap between two dots is cut out with a pattern
    const small = document.createElement("canvas");
    const smallCtx = small.getContext("2d");
    if (!smallCtx) return;
    let grid: GlowGrid | null = null;
    let image: ImageData | null = null;
    let gaps: CanvasPattern | null = null;
    let size = cell;
    let scale = cell;
    // every still starts at the same moment, so the picture is the same from run to run
    let t = 3;
    let last = 0;
    let timer = 0;
    let onScreen = true;
    let calmKey = "";

    /** The calm rectangles on screen now, in the canvas's own px. */
    const calmNow = (): Calm[] => {
      const origin = canvas.getBoundingClientRect();
      return [...document.querySelectorAll("[data-calm]")].map((el) => {
        const r = el.getBoundingClientRect();
        return {
          left: r.left - origin.left,
          top: r.top - origin.top,
          right: r.right - origin.left,
          bottom: r.bottom - origin.top,
        };
      });
    };
    const keyOf = (calm: Calm[]) =>
      calm.map((r) => `${r.left | 0},${r.top | 0},${r.right | 0},${r.bottom | 0}`).join(";");

    /** Work out the grid again: after a resize, and when a calm area came, went or moved. */
    const lay = (calm: Calm[]) => {
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return false;
      size = cell;
      while ((rect.width / size) * (rect.height / size) > MAX_CELLS) size++;
      const w = Math.ceil(rect.width / size);
      const h = Math.ceil(rect.height / size);
      scale = Math.max(2, Math.round(size * Math.min(window.devicePixelRatio || 1, 2)));
      if (small.width !== w || small.height !== h || canvas.width !== w * scale) {
        small.width = w;
        small.height = h;
        canvas.width = w * scale;
        canvas.height = h * scale;
        image = smallCtx.createImageData(w, h);
        // a dot fills 4/5 of its cell
        const tile = document.createElement("canvas");
        tile.width = tile.height = scale;
        const gap = Math.max(1, Math.round(scale * 0.2));
        const tileCtx = tile.getContext("2d");
        if (tileCtx) {
          tileCtx.fillRect(scale - gap, 0, gap, scale);
          tileCtx.fillRect(0, scale - gap, scale, gap);
          gaps = ctx.createPattern(tile, "repeat");
        }
      }
      calmKey = keyOf(calm);
      const keep = calm.length
        ? (x: number, y: number) => calmFactor((x + 0.5) * size, (y + 0.5) * size, calm, FEATHER)
        : undefined;
      grid = glowGrid(blobs, w, h, gain, keep);
      return true;
    };

    const draw = () => {
      const calm = calmNow();
      if ((!grid || keyOf(calm) !== calmKey) && !lay(calm)) return;
      if (!grid || !image) return;
      const { w, cells } = grid;
      const data = image.data;
      data.fill(0);
      const frame = Math.floor(t * 7);
      for (let i = 0; i < cells.length; i++) {
        const at = cells[i];
        const level = ditherLevel(glowGridAt(grid, i, t, seed), at % w, (at / w) | 0, frame, RAMP.length);
        if (level < 0) continue;
        const c = RAMP[level];
        const o = at * 4;
        data[o] = c[0];
        data[o + 1] = c[1];
        data[o + 2] = c[2];
        data[o + 3] = c[3];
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
    };

    const fit = () => {
      if (lay(calmNow())) draw();
    };

    const awake = () => moving && onScreen && !document.hidden;
    const tick = () => {
      timer = 0;
      if (!awake()) return;
      const now = performance.now();
      t += Math.min(0.5, (now - last) / 1000);
      last = now;
      draw();
      timer = window.setTimeout(tick, 1000 / FPS);
    };
    const wake = () => {
      if (timer || !awake()) return;
      last = performance.now();
      timer = window.setTimeout(tick, 1000 / FPS);
    };

    fit();
    const resize = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(fit);
    resize?.observe(canvas);
    const seen =
      typeof IntersectionObserver === "undefined"
        ? null
        : new IntersectionObserver((entries) => {
            onScreen = entries[entries.length - 1].isIntersecting;
            wake();
          });
    seen?.observe(canvas);
    document.addEventListener("visibilitychange", wake);
    wake();
    // standing still (motion reduced): the picture is drawn again only when a calm area came,
    // went or moved, looked for once a second
    const still = moving
      ? 0
      : window.setInterval(() => {
          if (!document.hidden && keyOf(calmNow()) !== calmKey) draw();
        }, 1000);
    return () => {
      window.clearTimeout(timer);
      window.clearInterval(still);
      resize?.disconnect();
      seen?.disconnect();
      document.removeEventListener("visibilitychange", wake);
    };
  }, [moving, blobs, gain, cell, seed]);

  return <canvas ref={ref} className="dith" aria-hidden="true" data-testid="dither" data-moving={moving ? "1" : "0"} />;
}
