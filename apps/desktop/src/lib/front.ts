/** Whether this window is the one in front: on screen and in use. A chat open in a window behind
 * another one has not been seen (docs/design/orchestrator.md). */

import { useSyncExternalStore } from "react";

export function inFront(): boolean {
  if (typeof document === "undefined") return false;
  return document.visibilityState === "visible" && document.hasFocus();
}

function subscribe(notify: () => void) {
  // the focus moves into a frame (an artifact) without leaving the window: asked a moment later
  const later = () => window.setTimeout(notify, 0);
  window.addEventListener("focus", later);
  window.addEventListener("blur", later);
  window.addEventListener("pageshow", later);
  document.addEventListener("visibilitychange", later);
  return () => {
    window.removeEventListener("focus", later);
    window.removeEventListener("blur", later);
    window.removeEventListener("pageshow", later);
    document.removeEventListener("visibilitychange", later);
  };
}

export function useInFront(): boolean {
  return useSyncExternalStore(subscribe, inFront, () => false);
}
