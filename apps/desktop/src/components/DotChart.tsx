/** The orange dot-matrix chart: columns of 6px cells, filled from the bottom. */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { keyPercent, percentAt } from "../lib/threshold";

export function DotChart({
  values,
  rows,
  highlightLast = true,
  mark,
  label,
}: {
  /** One value per column, from 0 to 1. */
  values: number[];
  rows: number;
  highlightLast?: boolean;
  /** A row (0-based from the bottom) to mark faintly in empty columns, such as a threshold. */
  mark?: number;
  label?: string;
}) {
  return (
    <div className="dchart" role="img" aria-label={label}>
      {values.map((value, column) => {
        const filled = value > 0 ? Math.max(1, Math.round(value * rows)) : 0;
        const last = highlightLast && column === values.length - 1;
        return (
          <div className="dc" key={column}>
            {Array.from({ length: rows }, (_, row) => {
              const on = row < filled;
              const cls = on ? (last ? "hi" : "on") : row === mark ? "mark" : "";
              return <i key={row} className={cls} />;
            })}
          </div>
        );
      })}
    </div>
  );
}

/** What makes a meter's mark movable: press or drag on it, or use the arrow keys. */
export interface MeterAdjust {
  /** Bounds as shares (0 to 1); the mark moves in whole percent between them. */
  min: number;
  max: number;
  /** What a screen reader calls it, and what it says the value is ("50 percent of the window"). */
  label: string;
  describe: (percent: number) => string;
  /** While a pointer drags or a key is pressed: the level it is at now, in whole percent. */
  onPreview: (percent: number) => void;
  /** The pointer let go, or the keys paused: this is the level to keep. */
  onCommit: (percent: number) => void;
  /** The drag was taken away (a scroll, a lost pointer): drop the preview. */
  onCancel: () => void;
  /** A level is being saved (shown, but the meter goes on taking new ones: the last wins). */
  busy?: boolean;
}

/** After the last arrow key the new level is kept this long after, so holding a key saves once. */
const KEY_PAUSE_MS = 350;
/** How long the number stays up after the last key. */
const KEY_SHOWN_MS = 1200;
/** A finger must move this far sideways before it counts as a drag (and not as a scroll). */
const TOUCH_SLOP = 6;

/** A meter drawn in the same cells: columns fill left to right as the share grows. With `adjust`
 * its mark (`markAt`, where compaction starts) can be pressed, dragged and moved by keys. */
export function DotMeter({
  share,
  columns = 24,
  rows = 6,
  markAt,
  label,
  adjust,
}: {
  share: number;
  columns?: number;
  rows?: number;
  /** Share (0 to 1) where a faint column marks a threshold. */
  markAt?: number;
  label?: string;
  adjust?: MeterAdjust;
}) {
  const cells = columns * rows;
  const filled = share > 0 ? Math.max(1, Math.round(Math.min(share, 1) * cells)) : 0;
  const markColumn = markAt === undefined ? -1 : Math.min(columns - 1, Math.round(markAt * columns));
  const chart = (
    <div className="dchart" role={adjust ? undefined : "img"} aria-label={adjust ? undefined : label}>
      {Array.from({ length: columns }, (_, column) => (
        <div className="dc" key={column}>
          {Array.from({ length: rows }, (_, row) => {
            const index = column * rows + row;
            const on = index < filled;
            const edge = on && index >= filled - rows;
            const mark = column === markColumn;
            const cls = [on ? (edge ? "hi" : "on") : "", mark ? "mark" : ""].filter(Boolean).join(" ");
            return <i key={row} className={cls || undefined} />;
          })}
        </div>
      ))}
    </div>
  );
  if (!adjust || markAt === undefined) return chart;
  return (
    <AdjustableMeter adjust={adjust} markAt={markAt} markColumn={markColumn} columns={columns}>
      {chart}
    </AdjustableMeter>
  );
}

function AdjustableMeter({
  adjust,
  markAt,
  markColumn,
  columns,
  children,
}: {
  adjust: MeterAdjust;
  markAt: number;
  markColumn: number;
  columns: number;
  children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const percent = Math.round(markAt * 100);
  const [dragging, setDragging] = useState(false);
  const [typing, setTyping] = useState(false);
  const live = useRef({ percent, adjust });
  live.current = { percent, adjust };
  /** The pointer that is down: where it went down, and whether it has become a drag. */
  const down = useRef<{ id: number; x: number; touch: boolean; moved: boolean } | null>(null);
  const keyTimer = useRef<number | undefined>(undefined);
  const shownTimer = useRef<number | undefined>(undefined);
  useEffect(
    () => () => {
      window.clearTimeout(keyTimer.current);
      window.clearTimeout(shownTimer.current);
    },
    [],
  );

  const levelAt = (clientX: number) => {
    const rect = box.current?.getBoundingClientRect();
    const { adjust: a } = live.current;
    return percentAt(clientX - (rect?.left ?? 0), rect?.width ?? 0, a.min, a.max);
  };
  const end = (commit: boolean, clientX: number) => {
    const state = down.current;
    down.current = null;
    setDragging(false);
    if (!state) return;
    if (commit && (state.moved || !state.touch || Math.abs(clientX - state.x) < TOUCH_SLOP)) {
      live.current.adjust.onCommit(levelAt(clientX));
    } else live.current.adjust.onCancel();
  };

  const onPointerDown = (event: React.PointerEvent) => {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    const touch = event.pointerType !== "mouse";
    down.current = { id: event.pointerId, x: event.clientX, touch, moved: !touch };
    box.current?.setPointerCapture(event.pointerId);
    window.clearTimeout(keyTimer.current);
    setDragging(true);
    // a mouse moves the mark at once; a finger waits to see whether this is a scroll
    if (!touch) adjust.onPreview(levelAt(event.clientX));
  };
  const onPointerMove = (event: React.PointerEvent) => {
    const state = down.current;
    if (!state || state.id !== event.pointerId) return;
    if (!state.moved) {
      if (Math.abs(event.clientX - state.x) < TOUCH_SLOP) return;
      state.moved = true;
    }
    adjust.onPreview(levelAt(event.clientX));
  };
  const onPointerUp = (event: React.PointerEvent) => {
    if (down.current?.id === event.pointerId) end(true, event.clientX);
  };
  const onPointerCancel = (event: React.PointerEvent) => {
    if (down.current?.id === event.pointerId) end(false, event.clientX);
  };

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const next = keyPercent(event.key, event.shiftKey, percent, adjust.min, adjust.max);
    if (next === null) return;
    event.preventDefault();
    setTyping(true);
    adjust.onPreview(next);
    window.clearTimeout(keyTimer.current);
    window.clearTimeout(shownTimer.current);
    keyTimer.current = window.setTimeout(() => {
      keyTimer.current = undefined;
      live.current.adjust.onCommit(next);
    }, KEY_PAUSE_MS);
    shownTimer.current = window.setTimeout(() => setTyping(false), KEY_SHOWN_MS);
  };

  const showing = dragging || typing;
  const at = ((markColumn + 0.5) / columns) * 100;
  return (
    <div
      ref={box}
      className={`dm${showing ? " active" : ""}${adjust.busy ? " busy" : ""}`}
      role="slider"
      tabIndex={0}
      aria-label={adjust.label}
      aria-orientation="horizontal"
      aria-valuemin={Math.ceil(adjust.min * 100 - 1e-9)}
      aria-valuemax={Math.floor(adjust.max * 100 + 1e-9)}
      aria-valuenow={percent}
      aria-valuetext={adjust.describe(percent)}
      aria-busy={adjust.busy || undefined}
      data-testid="compact-meter"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerCancel}
      onLostPointerCapture={onPointerCancel}
      onKeyDown={onKeyDown}
      onBlur={() => {
        setTyping(false);
        // leaving the meter keeps the level a key press chose
        if (keyTimer.current !== undefined) {
          window.clearTimeout(keyTimer.current);
          keyTimer.current = undefined;
          live.current.adjust.onCommit(live.current.percent);
        }
      }}
    >
      <div className="dm-top" aria-hidden="true">
        <span className="dm-handle" style={{ left: `${at}%` }} data-testid="compact-handle">
          <b className="mono">{percent}%</b>
          <svg width="10" height="6" viewBox="0 0 10 6">
            <path d="M0 0h10L5 6z" fill="currentColor" />
          </svg>
        </span>
      </div>
      {children}
    </div>
  );
}
