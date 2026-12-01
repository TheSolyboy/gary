/**
 * The memory cloud in small: the Memory screen's 3D engine in its preview mode (no dragging or
 * hovering, slower turning, at most 30 frames a second). Home shows it, and so does the chat's
 * Memory card, which also takes the engine (`onStage`) to light up and point at the memories a
 * turn recalled. Loaded only after the screen has drawn, so three.js never holds it up. Clicking
 * it is handled by the card around it.
 */

import { useEffect, useRef } from "react";
import type { Constellation as Scene } from "../../lib/graph";
import { Stage } from "./stage";

export interface MemoryPreviewProps {
  scene: Scene;
  /** False when the person asked for less motion: a still picture. */
  motion: boolean;
  /** WebGL could not start or was lost: the card shows the flat map instead. */
  onFail: () => void;
  /** The engine once it runs, and null when it is gone (the chat's memory flow). */
  onStage?: (stage: Stage | null, box: HTMLElement | null) => void;
  testId?: string;
}

export default function MemoryPreview({
  scene,
  motion,
  onFail,
  onStage,
  testId = "memory-preview-3d",
}: MemoryPreviewProps) {
  const box = useRef<HTMLDivElement>(null);
  const stage = useRef<Stage | null>(null);
  const shown = useRef<Scene | null>(null);
  const failed = useRef(onFail);
  failed.current = onFail;
  const handed = useRef(onStage);
  handed.current = onStage;

  useEffect(() => {
    const element = box.current;
    if (!element) return;
    let made: Stage;
    try {
      made = new Stage(
        element,
        { onSelect: () => {}, onHover: () => {}, onFail: () => failed.current() },
        motion,
        { preview: true },
      );
    } catch {
      failed.current();
      return;
    }
    stage.current = made;
    Object.assign(element, {
      garyFps: () => made.framesPerSecond,
      garyRunning: () => made.isRunning,
      // where each memory is on screen now (the end-to-end tests check the flow's dots by it)
      garyProject: () => Array.from(made.project()),
    });
    handed.current?.(made, element);
    return () => {
      handed.current?.(null, null);
      made.dispose();
      stage.current = null;
      shown.current = null;
    };
    // made once; data and motion reach it through the effects below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const made = stage.current;
    if (!made) return;
    // the same memories with some added at the end (the chat's memory flow): keep the view,
    // and do not unfold the cloud again
    const before = shown.current;
    const grown =
      before !== null &&
      scene.graph.nodes.length > before.graph.nodes.length &&
      before.graph.nodes.every((node, i) => scene.graph.nodes[i]?.id === node.id);
    made.setData(scene, { keep: grown });
    shown.current = scene;
  }, [scene]);
  useEffect(() => stage.current?.setMotion(motion), [motion]);

  return <div className="mprev3d" ref={box} data-testid={testId} aria-hidden="true" />;
}
