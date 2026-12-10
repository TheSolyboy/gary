/**
 * Hold to approve: the answer to an action Gary cannot take back is a hold, not a click. A
 * segmented pixel bar fills while the button is held (a pointer, or Space or Enter), empties
 * when it is let go early, and a short pixel sweep confirms.
 *
 * A screen reader's activation arrives as a plain click with no press before it; a timed hold
 * cannot be done that way, so that click approves at once.
 *
 * In the protected zone (components/Guard.tsx) `accept` is asked when the hold starts and again
 * when it is full: a reason back (the card covered, faded, just moved) and the hold is refused,
 * with the reason on the button for a moment.
 */

import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";
import { motionOn } from "../lib/motion";
import { holdStep, segmentCount, segmentLevels } from "../lib/pixel";
import { SWEEP, pixelSweep } from "../lib/sweep";
import { Icon } from "./Icons";

/** After the bar is full: how long the confirmation shows before the answer is sent. */
const CONFIRM_MS = 280;

export function HoldButton({
  onDone,
  label = "Hold to approve",
  doneLabel = "Approved",
  testId,
  accept,
}: {
  onDone: () => void;
  label?: string;
  doneLabel?: string;
  testId?: string;
  accept?: (button: HTMLElement | null) => string | null;
}) {
  const [refused, setRefused] = useState<string | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const [count, setCount] = useState(16);
  const [progress, setProgress] = useState(0);
  const [done, setDone] = useState(false);
  const state = useRef({ p: 0, held: false, frame: 0, prev: 0, done: false, lastKey: 0, timer: 0 });
  const answer = useRef(onDone);
  answer.current = onDone;
  const check = useRef(accept);
  check.current = accept;
  /** The hold may go on: nothing to check, or the check passes (else it says why on the button). */
  const allowed = () => {
    const why = check.current?.(button.current) ?? null;
    if (why) setRefused(why);
    return !why;
  };

  useEffect(() => {
    if (!refused) return;
    const timer = window.setTimeout(() => setRefused(null), 2500);
    return () => window.clearTimeout(timer);
  }, [refused]);

  useEffect(() => {
    const el = button.current;
    if (!el) return;
    const fit = () => setCount(segmentCount(el.getBoundingClientRect().width || 144));
    fit();
    const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(fit);
    watch?.observe(el);
    const s = state.current;
    return () => {
      watch?.disconnect();
      cancelAnimationFrame(s.frame);
      window.clearTimeout(s.timer);
    };
  }, []);

  const finish = () => {
    const s = state.current;
    if (s.done) return;
    if (!allowed()) {
      s.held = false;
      s.p = 0;
      setProgress(0);
      return;
    }
    s.done = true;
    s.held = false;
    s.p = 1;
    setProgress(1);
    setDone(true);
    if (motionOn() && button.current) {
      pixelSweep(button.current, SWEEP.done, 480);
      s.timer = window.setTimeout(() => answer.current(), CONFIRM_MS);
    } else {
      answer.current();
    }
  };

  const loop = () => {
    const s = state.current;
    s.frame = 0;
    if (s.done) return;
    // one clock for the whole hold (a frame's own timestamp can have another origin)
    const now = performance.now();
    s.p = holdStep(s.p, s.held, now - s.prev);
    s.prev = now;
    setProgress(s.p);
    if (s.p >= 1 && s.held) return finish();
    if (s.p > 0 || s.held) s.frame = requestAnimationFrame(loop);
  };
  const run = () => {
    const s = state.current;
    if (s.frame) return;
    s.prev = performance.now();
    s.frame = requestAnimationFrame(loop);
  };
  const press = () => {
    const s = state.current;
    if (s.done || !allowed()) return;
    s.held = true;
    run();
  };
  const release = () => {
    const s = state.current;
    if (s.done || !s.held) return;
    s.held = false;
    if (s.p > 0) run();
  };

  const onPointerDown = (event: PointerEvent<HTMLButtonElement>) => {
    if (event.button !== 0) return;
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      /* a synthetic pointer has nothing to capture */
    }
    press();
  };
  const isHoldKey = (event: KeyboardEvent) => event.key === " " || event.key === "Enter";
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (!isHoldKey(event)) return;
    // no click from the key: the hold is the answer
    event.preventDefault();
    state.current.lastKey = performance.now();
    if (!event.repeat) press();
  };
  const onKeyUp = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (!isHoldKey(event)) return;
    event.preventDefault();
    state.current.lastKey = performance.now();
    release();
  };
  const onClick = (event: MouseEvent<HTMLButtonElement>) => {
    // a pointer's click has detail 1 or more and already went through the hold. A click with
    // none, and no key just before it, is assistive technology activating the button.
    if (event.detail !== 0) return;
    if (performance.now() - state.current.lastKey < 400) return;
    finish();
  };

  const levels = segmentLevels(progress, count);
  return (
    <button
      ref={button}
      type="button"
      className={`hold${done ? " done" : ""}${progress > 0 && !done ? " on" : ""}`}
      data-testid={testId}
      data-progress={progress.toFixed(2)}
      data-refused={refused ?? undefined}
      title="Hold the button, or Space or Enter, to approve"
      onPointerDown={onPointerDown}
      onPointerUp={release}
      onPointerCancel={release}
      onLostPointerCapture={release}
      onBlur={release}
      onKeyDown={onKeyDown}
      onKeyUp={onKeyUp}
      onClick={onClick}
      onContextMenu={(event) => event.preventDefault()}
    >
      <span className="segs" aria-hidden="true" style={{ gridTemplateColumns: `repeat(${count}, minmax(0, 1fr))` }}>
        {levels.map((level, i) => (
          <i key={i} data-l={level} />
        ))}
      </span>
      <span className="hold-label">
        {done && <Icon name="check" small />}
        {done ? doneLabel : refused ? `Not taken: ${refused}` : label}
      </span>
    </button>
  );
}
