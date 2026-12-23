/**
 * Which picture the Memory screen shows: the 3D nebula (three.js, loaded only when needed) or
 * the flat map. 3D is the default wherever WebGL works; without WebGL, or if the 3D view fails
 * to load or loses its GPU, the flat map takes over with a note rather than a blank panel.
 */

import { Component, forwardRef, lazy, Suspense, useCallback, useState } from "react";
import type { ReactNode } from "react";
import type { Constellation as Scene } from "../lib/graph";
import { hasWebGL, type ViewKind } from "../lib/graph3d";
import { useThemeStamp } from "../lib/hooks";
import { Constellation, type ConstellationHandle } from "./Constellation";
import { Spinner } from "./Icons";

const Memory3D = lazy(() => import("./memory3d/Memory3D"));

let webgl: boolean | null = null;

/** Whether this window can draw WebGL (tried once). */
export function webglWorks(): boolean {
  webgl ??= hasWebGL(() => document.createElement("canvas"));
  return webgl;
}

/** True when things may move: the Motion setting (and the system, when it is followed). */
export { useMotion } from "../lib/motion";

const PREFERENCE = "gary.memoryView";

/** 3D or flat, as the person last chose (kept in this browser or app). */
export function useViewPreference(): [ViewKind | null, (kind: ViewKind) => void] {
  const [preference, setPreference] = useState<ViewKind | null>(() => {
    try {
      const saved = localStorage.getItem(PREFERENCE);
      return saved === "3d" || saved === "flat" ? saved : null;
    } catch {
      return null;
    }
  });
  const choose = useCallback((kind: ViewKind) => {
    setPreference(kind);
    try {
      localStorage.setItem(PREFERENCE, kind);
    } catch {
      /* not kept; it still applies until the page closes */
    }
  }, []);
  return [preference, choose];
}

class Boundary extends Component<{ onError: () => void; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch() {
    this.props.onError();
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}

export interface MemoryViewProps {
  kind: ViewKind;
  scene: Scene;
  selected: number;
  matched: Set<number> | null;
  hidden: Set<number>;
  resetKey?: string;
  /** A refreshed answer for the same picture: the 3D view swaps it in without unfolding. */
  calm?: boolean;
  /** How much of the picture's lower edge something covers, in pixels. */
  covered?: number;
  motion: boolean;
  onSelect: (index: number) => void;
  onFail: () => void;
}

export const MemoryView = forwardRef<ConstellationHandle, MemoryViewProps>(function MemoryView(
  { kind, motion, onFail, ...view },
  ref,
) {
  // the 3D picture is built in the theme's colours: a new theme builds it again
  const stamp = useThemeStamp();
  if (kind === "flat") return <Constellation ref={ref} {...view} words />;
  return (
    <Boundary onError={onFail}>
      <Suspense
        fallback={
          <div className="mnote">
            <Spinner /> Starting the 3D view…
          </div>
        }
      >
        <Memory3D key={stamp} ref={ref} {...view} motion={motion} onFail={onFail} />
      </Suspense>
    </Boundary>
  );
});
