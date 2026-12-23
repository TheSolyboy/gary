/**
 * The Memory screen's 3D view (loaded only when Memory opens, so other screens don't carry
 * three.js): the bank as a slowly turning nebula whose memories float a little. Drag turns it, the wheel or a
 * pinch zooms, a right-drag or two fingers move it; hovering shows a tooltip, a click opens a
 * memory and the camera flies to it. It has the same handle as the flat map, so the screen
 * drives either the same way.
 */

import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import type { Constellation as Scene } from "../../lib/graph";
import { controlsOver, fillTip, type ConstellationHandle } from "../Constellation";
import { Stage } from "./stage";

export interface Memory3DProps {
  scene: Scene;
  selected: number;
  matched: Set<number> | null;
  hidden: Set<number>;
  /** When this changes (other filters, a reload), the view goes back to the whole cloud. */
  resetKey?: string;
  /** A refreshed answer for the same picture (it was shown from the cache first): swap the
   * memories in without unfolding again or moving the camera. */
  calm?: boolean;
  /** How much of the picture's lower edge something covers, in pixels (the open memory's sheet on
   * a phone): the picture centres in the rest. */
  covered?: number;
  /** False when the person asked for less motion: no floating, no sparks, no turning. */
  motion: boolean;
  onSelect: (index: number) => void;
  /** WebGL could not start or was lost: the screen shows the flat map instead. */
  onFail: () => void;
}

const Memory3D = forwardRef<ConstellationHandle, Memory3DProps>(function Memory3D(
  { scene, selected, matched, hidden, resetKey, calm, covered = 0, motion, onSelect, onFail },
  ref,
) {
  const box = useRef<HTMLDivElement>(null);
  const tip = useRef<HTMLDivElement>(null);
  const stage = useRef<Stage | null>(null);
  const handlers = useRef({ onSelect, onFail, scene, selected });
  const calmly = useRef(calm);
  calmly.current = calm;
  handlers.current = { onSelect, onFail, scene, selected };
  const shownTip = useRef(-1);
  // F shows how many frames a second it draws, to check a machine
  const [meter, setMeter] = useState<number | null>(null);
  const metering = meter !== null;
  useEffect(() => {
    if (!metering) return;
    const timer = window.setInterval(
      () => setMeter(Math.round(stage.current?.framesPerSecond ?? 0)),
      500,
    );
    return () => window.clearInterval(timer);
  }, [metering]);

  // the stage lives as long as the view
  useEffect(() => {
    const element = box.current;
    if (!element) return;
    let made: Stage;
    try {
      made = new Stage(
        element,
        {
          onSelect: (index) => handlers.current.onSelect(index),
          onFail: () => handlers.current.onFail(),
          onHover: (index, x, y) => placeTip(index, x, y),
        },
        motion,
      );
    } catch {
      handlers.current.onFail();
      return;
    }
    stage.current = made;
    made.setAvoid(() => controlsOver(element));
    // For the end-to-end tests: where each memory is on the screen, how linked it is, and how
    // fast the view draws.
    Object.assign(element, {
      garyPoints: () => {
        const projected = made.project();
        const counts = handlers.current.scene.counts;
        return counts.map((links, i) =>
          projected[i * 4 + 3] > 0
            ? { x: projected[i * 4], y: projected[i * 4 + 1], links }
            : { x: -9999, y: -9999, links },
        );
      },
      garyFps: () => made.framesPerSecond,
      garyRunning: () => made.isRunning,
      garyTurning: () => made.isTurning,
      garySelected: () => made.selectedIndex,
      garyBrightness: () => made.meanBrightness(),
      garyClock: () => made.clock,
      garyLabels: () => made.labelled,
      garyDistance: () => made.distance,
    });
    return () => {
      made.dispose();
      stage.current = null;
    };
    // the stage is made once; motion and data reach it through the effects below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    stage.current?.setData(scene, { keep: calmly.current });
    shownTip.current = -1;
    if (tip.current) tip.current.style.opacity = "0";
  }, [scene, resetKey]);

  useEffect(() => stage.current?.setMotion(motion), [motion]);
  useEffect(() => stage.current?.setCover({ bottom: covered }), [covered]);
  useEffect(() => stage.current?.setMatched(matched), [matched, scene]);
  useEffect(() => stage.current?.setHidden(hidden), [hidden, scene]);
  useEffect(() => {
    const view = stage.current;
    if (!view) return;
    view.setSelected(selected);
    // a memory that opens is flown to
    if (selected >= 0) view.focus(selected);
  }, [selected, scene]);

  useImperativeHandle(
    ref,
    () => ({
      zoomBy: (factor: number) => stage.current?.zoomBy(factor),
      reset: () => stage.current?.home(true),
      focus: (index: number) => stage.current?.focus(index),
    }),
    [],
  );

  function placeTip(index: number, x: number, y: number) {
    const element = tip.current;
    const container = box.current;
    if (!element || !container) return;
    const { scene, selected } = handlers.current;
    if (index < 0 || index === selected) {
      element.style.opacity = "0";
      shownTip.current = -1;
      return;
    }
    if (shownTip.current !== index) {
      fillTip(element, scene.graph.nodes[index]);
      shownTip.current = index;
    }
    const w = container.clientWidth;
    const h = container.clientHeight;
    const tw = element.offsetWidth || 290;
    const th = element.offsetHeight || 110;
    const gap = 18;
    let left = x + gap;
    let top = y - th / 2;
    if (left + tw > w - 8) left = x - gap - tw;
    if (left < 8) {
      left = x - tw / 2;
      top = y - gap - th >= 8 ? y - gap - th : y + gap;
    }
    left = Math.min(Math.max(left, 8), Math.max(w - tw - 8, 8));
    top = Math.min(Math.max(top, 8), Math.max(h - th - 8, 8));
    element.style.opacity = "1";
    element.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }

  return (
    <div
      className="constellation m3d"
      ref={box}
      data-testid="constellation"
      data-view="3d"
      tabIndex={0}
      aria-label="Memory in 3D. Arrows turn it, plus and minus zoom, zero resets, F shows the frame rate, Escape closes a memory."
      onKeyDown={(event) => {
        const view = stage.current;
        if (!view) return;
        const step = 0.22;
        const turns: Record<string, [number, number]> = {
          ArrowLeft: [-step, 0],
          ArrowRight: [step, 0],
          ArrowUp: [0, -step],
          ArrowDown: [0, step],
        };
        if (turns[event.key]) {
          event.preventDefault();
          view.orbit(...turns[event.key]);
        } else if (event.key === "+" || event.key === "=") view.zoomBy(1.4);
        else if (event.key === "-") view.zoomBy(1 / 1.4);
        else if (event.key === "0") view.home(true);
        else if (event.key === "f" || event.key === "F") setMeter((m) => (m === null ? 0 : null));
        else if (event.key === "Escape") handlers.current.onSelect(-1);
      }}
    >
      <div className="mtip" ref={tip} data-testid="memory-tooltip" />
      {meter !== null && (
        <div className="mfps mono" data-testid="memory-fps">
          {meter} fps
        </div>
      )}
    </div>
  );
});

export default Memory3D;
