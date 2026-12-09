/**
 * A pixel sweep: a short band of dithered pixels that runs across a button, on a canvas laid
 * behind its label. On hover for the main buttons (a mouse only) and on success for Copy and
 * the approval. Nothing runs when motion is reduced.
 */

import { motionOn } from "./motion";
import { sweepLit } from "./pixel";
import { rgba } from "./theme";

const CELL = 3;
const running = new WeakSet<HTMLCanvasElement>();

/** Run one sweep across `el`. The element must be `position: relative` and clip its content. */
export function pixelSweep(el: HTMLElement, color: string, ms = 520): void {
  if (!motionOn() || typeof document === "undefined") return;
  let canvas = el.querySelector<HTMLCanvasElement>(":scope > canvas.sweep");
  if (!canvas) {
    canvas = document.createElement("canvas");
    canvas.className = "sweep";
    canvas.setAttribute("aria-hidden", "true");
    el.prepend(canvas);
  }
  if (running.has(canvas)) return;
  const cv = canvas;
  const rect = el.getBoundingClientRect();
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  cv.width = Math.max(1, Math.round(rect.width * dpr));
  cv.height = Math.max(1, Math.round(rect.height * dpr));
  const ctx = cv.getContext("2d");
  if (!ctx) return;
  const s = CELL * dpr;
  const w = Math.ceil(cv.width / s);
  const h = Math.ceil(cv.height / s);
  const band = Math.max(12, w * 0.4);
  const started = performance.now();
  running.add(cv);
  const step = (now: number) => {
    const p = Math.min(1, (now - started) / ms);
    const head = -band + p * (w + band * 2);
    ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.fillStyle = color;
    for (let y = 0; y < h; y++)
      for (let x = 0; x < w; x++) if (sweepLit(x, y, head, band)) ctx.fillRect(x * s, y * s, s - dpr, s - dpr);
    if (p < 1 && cv.isConnected) requestAnimationFrame(step);
    else {
      ctx.clearRect(0, 0, cv.width, cv.height);
      running.delete(cv);
    }
  };
  requestAnimationFrame(step);
}

/** The colours a sweep is drawn in, from the theme: over a dark button, over the light one, on
 * success. */
export const SWEEP = {
  get dark() {
    return rgba("o2", 0.3);
  },
  get light() {
    return rgba("o", 0.3);
  },
  get done() {
    return rgba("o-done", 0.6);
  },
  get ok() {
    return rgba("ok", 0.35);
  },
};

/**
 * Hover sweeps for the main buttons, one listener for the whole window. A mouse only: a finger
 * has no hover, and a touch would leave the sweep running under it.
 */
export function watchHoverSweeps(root: Document = document): () => void {
  const over = (event: PointerEvent) => {
    if (event.pointerType !== "mouse") return;
    const target = event.target instanceof Element ? event.target.closest<HTMLElement>(".gen") : null;
    if (!target || target.matches(":disabled")) return;
    // only when the pointer comes in from outside the button, not between its children
    const from = event.relatedTarget;
    if (from instanceof Node && target.contains(from)) return;
    pixelSweep(target, SWEEP.light, 560);
  };
  root.addEventListener("pointerover", over);
  return () => root.removeEventListener("pointerover", over);
}
