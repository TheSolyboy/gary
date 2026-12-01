/** Quiff, drawn on a canvas in whole pixels: a state that animates, or one still frame. */

import { useEffect, useMemo, useRef } from "react";
import {
  agentPalette,
  anim,
  ask,
  drawFrame,
  frameAt,
  nextChange,
  quiffBox,
  REST_MS,
  settle,
  type QuiffSize,
  type QuiffState,
  type Showing,
} from "../lib/quiff";
import { useMotion } from "../lib/motion";


export function Quiff({
  state,
  size = "full",
  scale = 2,
  still = false,
  states,
  onShow,
  onEnd,
  className,
  title,
  colour,
}: {
  state: QuiffState;
  /** The agent's colour; Gary's orange (or none) is Quiff as he always was. */
  colour?: string | null;
  size?: QuiffSize;
  /** Screen pixels per Quiff pixel. Whole numbers keep it crisp. */
  scale?: number;
  /** Only the first frame, never moving. The Motion setting at Reduced does the same. */
  still?: boolean;
  /** The states whose box this one is sized for; every state of the size by default, so the
   * body stays in one place when the state changes. */
  states?: QuiffState[];
  /** The state that shows changed (a new state can wait for the one before to have its time). */
  onShow?: (state: QuiffState) => void;
  /** A one-shot (done, error) has played. */
  onEnd?: (state: QuiffState) => void;
  className?: string;
  title?: string;
}) {
  const box = useMemo(() => quiffBox(size, states), [size, states]);
  const palette = useMemo(() => agentPalette(colour), [colour]);
  const canvas = useRef<HTMLCanvasElement>(null);
  const showing = useRef<Showing>({ state, since: performance.now(), pending: null });
  const shown = useRef<QuiffState | null>(null);
  const callbacks = useRef({ onShow, onEnd });
  callbacks.current = { onShow, onEnd };
  const wake = useRef<() => void>(() => {});
  const motion = useMotion();

  // The state asked for: it shows at once or after the one before has had its time.
  useEffect(() => {
    showing.current = ask(showing.current, state, performance.now());
    wake.current();
  }, [state]);

  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const ctx = el.getContext("2d");
    if (!ctx) return;
    const ratio = Math.max(1, Math.round(window.devicePixelRatio || 1));
    el.width = box[2] * scale * ratio;
    el.height = box[3] * scale * ratio;
    let timer: number | undefined;
    let visible = true;
    let last = "";
    const moving = !still && motion;

    const paint = () => {
      window.clearTimeout(timer);
      const now = performance.now();
      const before = showing.current.state;
      showing.current = settle(showing.current, size, now);
      const s = showing.current;
      if (before !== s.state && (before === "done" || before === "error")) {
        callbacks.current.onEnd?.(before);
      }
      if (shown.current !== s.state) {
        shown.current = s.state;
        callbacks.current.onShow?.(s.state);
      }
      const rest = REST_MS[s.state] ?? 0;
      const index = moving ? (frameAt(anim(size, s.state), now - s.since, rest) ?? 0) : 0;
      el.dataset.state = s.state;
      const key = `${s.state}:${index}`;
      if (key !== last) {
        drawFrame(ctx, size, s.state, index, scale * ratio, palette, box);
        last = key;
      }
      const oneShot = s.state === "done" || s.state === "error" || s.pending !== null;
      if (visible && (moving || oneShot) && !document.hidden) {
        timer = window.setTimeout(paint, nextChange(s, size, now));
      }
    };
    wake.current = paint;
    paint();

    const onVisibility = () => paint();
    document.addEventListener("visibilitychange", onVisibility);
    let seen: IntersectionObserver | undefined;
    if (typeof IntersectionObserver !== "undefined") {
      seen = new IntersectionObserver((entries) => {
        visible = entries.some((e) => e.isIntersecting);
        if (visible) paint();
        else window.clearTimeout(timer);
      });
      seen.observe(el);
    }
    return () => {
      window.clearTimeout(timer);
      wake.current = () => {};
      document.removeEventListener("visibilitychange", onVisibility);
      seen?.disconnect();
    };
  }, [box, scale, size, still, motion, palette]);

  return (
    <canvas
      ref={canvas}
      className={`quiff${className ? ` ${className}` : ""}`}
      style={{ width: box[2] * scale, height: box[3] * scale }}
      data-testid="quiff"
      role="img"
      aria-label={title ?? `Quiff, ${state}`}
    />
  );
}
