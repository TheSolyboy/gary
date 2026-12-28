/**
 * The live Quiff in flight: a fixed overlay that plays the jump (or hop, or the fade under
 * Reduced motion) from where Quiff stood to where it goes, then hands over to the Quiff waiting
 * there. While it flies it is the only live Quiff on screen (it carries `turn-quiff`; the one
 * waiting at the end is hidden until it lands).
 */

import { useLayoutEffect, useMemo, useRef } from "react";
import { createPortal } from "react-dom";
import { agentPalette, drawFrame, type QuiffSize, type QuiffState } from "../lib/quiff";
import { QUIFF } from "../lib/quiffData";
import { flightAt, inside, poseBox, type FlightKind, type Point } from "../lib/quiffJump";

export interface Flight {
  /** Changes for every flight, so a new one starts over. */
  key: number;
  kind: FlightKind;
  from: Point;
  fromSize: QuiffSize;
  /** It leaves the composer's agent picker, whose place stays empty meanwhile. */
  composer: boolean;
  /** Where it lands, measured again every frame: the transcript can move under it. Null while
   * the place is not laid out yet. */
  to: () => Point | null;
  /** The visible part of the transcript: a landing place outside it skips the flight. */
  view: () => { left: number; top: number; right: number; bottom: number } | null;
}

const SCALE = 2;
/** Frames to wait for the landing place to be laid out before giving up and just appearing. */
const WAIT_FRAMES = 8;

export function QuiffFlight({
  flight,
  colour,
  rest,
  onDone,
}: {
  flight: Flight;
  colour?: string | null;
  /** The state the Quiff at the end shows, drawn while it fades in. */
  rest: QuiffState;
  onDone: () => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const wrap = useRef<HTMLSpanElement>(null);
  const palette = useMemo(() => agentPalette(colour), [colour]);
  const done = useRef(onDone);
  done.current = onDone;
  const restNow = useRef(rest);
  restNow.current = rest;

  // first frame before paint: the overlay is in place the moment the Quiff it replaces is gone
  useLayoutEffect(() => {
    const el = canvas.current;
    const box = wrap.current;
    const ctx = el?.getContext("2d");
    if (!el || !box || !ctx) return;
    const ratio = Math.max(1, Math.round(window.devicePixelRatio || 1));
    let start: number | null = null;
    let waited = 0;
    let raf = 0;
    let finished = false;
    let last = "";
    const finish = () => {
      if (finished) return;
      finished = true;
      done.current();
    };
    const step = (now: number) => {
      const to = flight.to();
      if (!to) {
        // the landing place is not laid out yet: wait a frame or two, then give up
        if (++waited > WAIT_FRAMES) return finish();
        paint(flightAt(flight.kind, 0, flight.from, flight.from, flight.fromSize));
        raf = requestAnimationFrame(step);
        return;
      }
      if (start === null) {
        start = now;
        const view = flight.view();
        // off screen at either end: no flight, it is simply there
        if (view && (!inside(to, view, 40) || !inside(flight.from, { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight }))) {
          return finish();
        }
      }
      const t = now - start;
      const frame = flightAt(flight.kind, t, flight.from, to, flight.fromSize, restNow.current);
      paint(frame);
      if (frame.done) return finish();
      raf = requestAnimationFrame(step);
    };
    const paint = (frame: ReturnType<typeof flightAt>) => {
      const place = poseBox(frame.size, frame.state, frame.at, SCALE);
      box.style.transform = `translate(${place.left}px, ${place.top}px)`;
      box.style.opacity = String(frame.opacity);
      box.dataset.state = frame.state;
      const key = `${frame.size}:${frame.state}:${frame.index}`;
      if (key === last) return;
      last = key;
      el.width = place.width * SCALE * ratio;
      el.height = place.height * SCALE * ratio;
      el.style.width = `${place.width * SCALE}px`;
      el.style.height = `${place.height * SCALE}px`;
      // the frame's own box: its anchor is the idle body's corner
      const [ax, ay] = QUIFF[frame.size][frame.state].anchor;
      drawFrame(ctx, frame.size, frame.state, frame.index, SCALE * ratio, palette, [-ax, -ay, place.width, place.height]);
    };
    // the crouch shows where Quiff stood before the browser paints again
    paint(flightAt(flight.kind, 0, flight.from, flight.from, flight.fromSize, restNow.current));
    raf = requestAnimationFrame(step);
    return () => {
      cancelAnimationFrame(raf);
    };
  }, [flight, palette]);

  return createPortal(
    <span
      ref={wrap}
      className="qflight"
      data-testid="turn-quiff"
      data-flying="1"
      data-kind={flight.kind}
      data-running="1"
      aria-hidden="true"
    >
      <canvas ref={canvas} className="quiff" />
    </span>,
    document.body,
  );
}
