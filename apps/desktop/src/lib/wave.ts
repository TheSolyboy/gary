/**
 * The page wave: Send on Home sets off one wave of dithered pixels from the button. The wave is
 * the line between the two pages: ahead of it is still Home, behind it is already the new chat.
 * Not with motion reduced or Big animations off: then the chat just opens.
 *
 * How: the chat is put in at once. A still copy of Home lies over it, cut away by a growing
 * circle; the wave's pixels are drawn on the circle's edge, solid at its crest, so the cut is
 * never seen.
 */

import { bigMotionOn } from "./motion";
import { threshold, waveCell, WAVE_BAND } from "./pixel";
import { colour } from "./theme";

const CELL = 6;
const WAVE_MS = 900;
/** Whatever happens, the copy of the old page is never left lying longer than this. */
const STUCK_MS = 4000;

/** From the wave's bright leading edge to its dark trailing one. */
const RAMP = ["o2", "o", "glow", "wave3"] as const;

/** A wave rolls: it starts and ends gently, and moves evenly in between. */
const roll = (p: number) => 0.5 - 0.5 * Math.cos(Math.PI * p);

/**
 * A still copy of `page` as it looks now (scroll positions, typed text and canvases included),
 * in a box of its own over the window, with the backdrop's glow behind it.
 */
function copyOf(page: HTMLElement): HTMLElement {
  const rect = page.getBoundingClientRect();
  const box = document.createElement("div");
  box.className = "page-wave-old";
  box.setAttribute("aria-hidden", "true");
  box.inert = true;
  Object.assign(box.style, { left: `${rect.left}px`, top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px` });

  const paint = (from: HTMLCanvasElement, to: HTMLCanvasElement) => {
    try {
      to.width = from.width;
      to.height = from.height;
      to.getContext("2d")?.drawImage(from, 0, 0);
    } catch {
      /* a canvas that cannot be read is left empty */
    }
  };
  const glow = document.querySelector<HTMLCanvasElement>(".bg canvas.dith");
  if (glow) {
    const still = document.createElement("canvas");
    const at = glow.getBoundingClientRect();
    Object.assign(still.style, {
      position: "absolute",
      left: `${at.left - rect.left}px`,
      top: `${at.top - rect.top}px`,
      width: `${at.width}px`,
      height: `${at.height}px`,
    });
    paint(glow, still);
    box.append(still);
  }

  const copy = page.cloneNode(true) as HTMLElement;
  const originals = page.querySelectorAll<HTMLElement>("*");
  const copies = copy.querySelectorAll<HTMLElement>("*");
  box.append(copy);
  document.body.append(box);
  for (let i = 0; i < originals.length && i < copies.length; i++) {
    const from = originals[i];
    const to = copies[i];
    // only one of each on the page: the copy is a picture, not a second Home
    to.removeAttribute("id");
    to.removeAttribute("data-testid");
    if (from instanceof HTMLCanvasElement && to instanceof HTMLCanvasElement) paint(from, to);
    else if (from instanceof HTMLTextAreaElement && to instanceof HTMLTextAreaElement) to.value = from.value;
    else if (from instanceof HTMLInputElement && to instanceof HTMLInputElement) to.value = from.value;
    if (from.scrollTop || from.scrollLeft) to.scrollTo(from.scrollLeft, from.scrollTop);
  }
  copy.removeAttribute("id");
  copy.removeAttribute("data-testid");
  return box;
}

/**
 * Take the picture of the page as it is now and get the wave ready. Call the result after the
 * new page has been put in: the wave then rolls out from `origin` (CSS px in the window).
 * Null when nothing should move.
 */
export function pageWave(origin: { x: number; y: number }, page: HTMLElement | null): (() => void) | null {
  if (typeof document === "undefined" || !page || !bigMotionOn()) return null;
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext?.("2d");
  if (!ctx) return null;
  const width = window.innerWidth;
  const height = window.innerHeight;
  const w = Math.ceil(width / CELL);
  const h = Math.ceil(height / CELL);
  canvas.width = w;
  canvas.height = h;
  canvas.className = "pixel-wave";
  canvas.setAttribute("aria-hidden", "true");

  const old = copyOf(page);
  const oldAt = old.getBoundingClientRect();
  document.body.append(canvas);

  // each cell's distance from the origin (0..1 of the farthest corner), its angle (for a ripple
  // along the front, so it reads as a wave and not a circle) and its dither threshold
  const far = Math.max(
    Math.hypot(origin.x, origin.y),
    Math.hypot(width - origin.x, origin.y),
    Math.hypot(origin.x, height - origin.y),
    Math.hypot(width - origin.x, height - origin.y),
  );
  const distance = new Float32Array(w * h);
  const angle = new Float32Array(w * h);
  const cellThreshold = new Float32Array(w * h);
  for (let y = 0, i = 0; y < h; y++)
    for (let x = 0; x < w; x++, i++) {
      const dx = (x + 0.5) * CELL - origin.x;
      const dy = (y + 0.5) * CELL - origin.y;
      distance[i] = Math.hypot(dx, dy) / far;
      angle[i] = Math.atan2(dy, dx);
      cellThreshold[i] = threshold(x, y);
    }
  const image = ctx.createImageData(w, h);
  const cx = origin.x - oldAt.left;
  const cy = origin.y - oldAt.top;

  let frame = 0;
  let done = false;
  let started = 0;
  const end = () => {
    if (done) return;
    done = true;
    cancelAnimationFrame(frame);
    window.clearTimeout(stuck);
    canvas.remove();
    old.remove();
  };
  const stuck = window.setTimeout(end, STUCK_MS);

  const draw = () => {
    const now = performance.now();
    const p = Math.min(1, (now - started) / WAVE_MS);
    // the front runs from 0 to 1 + band, so its trailing edge has left the last corner at the end
    const front = roll(p) * (1 + WAVE_BAND);
    // the old page is cut away up to the wave's crest
    const radius = Math.max(0, (front - WAVE_BAND / 2) * far);
    const cut = `radial-gradient(circle at ${cx}px ${cy}px, transparent ${radius}px, #000 ${radius + 1}px)`;
    old.style.maskImage = cut;
    old.style.webkitMaskImage = cut;
    const ripple = now / 240;
    const data = image.data;
    const ramp = RAMP.map((token) => colour(token));
    const last = ramp.length - 1;
    for (let i = 0; i < distance.length; i++) {
      const d = distance[i] * (1 + 0.02 * Math.sin(angle[i] * 5 + ripple));
      const cell = waveCell(d, front, cellThreshold[i]);
      const o = i * 4;
      if (cell.alpha <= 0) {
        data[o + 3] = 0;
        continue;
      }
      const at = cell.depth * last;
      const lo = Math.floor(at);
      const hi = Math.min(last, lo + 1);
      const f = at - lo;
      data[o] = ramp[lo][0] + (ramp[hi][0] - ramp[lo][0]) * f;
      data[o + 1] = ramp[lo][1] + (ramp[hi][1] - ramp[lo][1]) * f;
      data[o + 2] = ramp[lo][2] + (ramp[hi][2] - ramp[lo][2]) * f;
      data[o + 3] = 255 * cell.alpha;
    }
    ctx.putImageData(image, 0, 0);
    if (p >= 1) return end();
    frame = requestAnimationFrame(draw);
  };

  return () => {
    if (done || started) return;
    // two frames first, so the new page under the copy has been drawn
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        started = performance.now();
        frame = requestAnimationFrame(draw);
      }),
    );
  };
}

/** The wave's origin for an element: its centre. */
export function centreOf(el: Element | null): { x: number; y: number } {
  if (!el) return { x: window.innerWidth / 2, y: window.innerHeight / 2 };
  const r = el.getBoundingClientRect();
  return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
}
