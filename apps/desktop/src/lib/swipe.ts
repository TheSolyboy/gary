/**
 * Swiping the chat's session list open and shut on a phone: right opens it, left closes it.
 *
 * The decisions are pure functions (tested in swipe.test.ts); `useDrawerSwipe` wires them to
 * touch events. A gesture is only taken once it is clearly sideways (past a small slop, more
 * across than down), so scrolling the transcript stays scrolling. It is left alone when it starts
 * in a field, in something that scrolls sideways itself (a wide code block or table), or while
 * text is selected. While it moves, the list follows the finger (`--drawer-p`, 0 shut to 1 open);
 * on release it opens or shuts with the CSS transition.
 */

import { useEffect, useRef, type RefObject } from "react";

/** How far a finger moves before the gesture's direction is decided. */
export const SWIPE_SLOP = 10;
/** How far across a swipe must go to open or shut the list. */
export const SWIPE_MIN = 50;
/** The layout where the list folds away and the gesture applies (see styles.css). */
export const SWIPE_MEDIA = "(max-width: 760px)";

export type SwipeAxis = "none" | "x" | "y";

/** Which way a gesture goes: undecided inside the slop, then sideways or up and down. */
export function swipeAxis(dx: number, dy: number, slop = SWIPE_SLOP): SwipeAxis {
  if (Math.abs(dx) < slop && Math.abs(dy) < slop) return "none";
  return Math.abs(dx) > Math.abs(dy) ? "x" : "y";
}

/** Whether the list is open after a sideways gesture of (dx, dy) that started `open`. */
export function swipeResult(dx: number, dy: number, open: boolean, min = SWIPE_MIN): boolean {
  if (Math.abs(dx) <= Math.abs(dy)) return open;
  if (!open && dx >= min) return true;
  if (open && dx <= -min) return false;
  return open;
}

/** How far open the list is while the finger is down: 0 shut, 1 open. */
export function drawerProgress(dx: number, open: boolean, width: number): number {
  if (width <= 0) return open ? 1 : 0;
  const p = (open ? 1 : 0) + dx / width;
  return Math.min(1, Math.max(0, p));
}

const FIELDS = "input, textarea, select, [contenteditable]:not([contenteditable='false']), [data-noswipe]";

/** Whether a touch on `target` belongs to something else: a field, or an element between it and
 * `root` that scrolls sideways (a code block or table wider than the column). */
export function swipeBlocked(target: EventTarget | null, root: Element): boolean {
  if (!(target instanceof Element)) return false;
  if (target.closest(FIELDS)) return true;
  for (let el: Element | null = target; el && el !== root; el = el.parentElement) {
    if (el.scrollWidth > el.clientWidth + 1) {
      const overflow = getComputedStyle(el).overflowX;
      if (overflow === "auto" || overflow === "scroll") return true;
    }
  }
  return false;
}

function narrow(): boolean {
  try {
    return window.matchMedia?.(SWIPE_MEDIA).matches ?? false;
  } catch {
    return false;
  }
}

function selecting(): boolean {
  const selection = typeof window.getSelection === "function" ? window.getSelection() : null;
  return Boolean(selection && !selection.isCollapsed && selection.toString().trim());
}

/**
 * Swipe the session list on `root` (the chat's grid): sets `--drawer-p` and the class
 * `drawer-drag` on it while a finger drags, and calls `setOpen` on release.
 */
export function useDrawerSwipe(
  root: RefObject<HTMLElement | null>,
  open: boolean,
  setOpen: (open: boolean) => void,
  /** The list itself, to know its width. */
  drawer = ".spane",
) {
  const state = useRef({ open, setOpen });
  state.current = { open, setOpen };

  useEffect(() => {
    const el = root.current;
    if (!el) return;
    let start: { x: number; y: number; width: number; open: boolean } | null = null;
    let axis: SwipeAxis = "none";
    let dx = 0;
    let dy = 0;

    const stopDrag = () => {
      el.classList.remove("drawer-drag");
      el.style.removeProperty("--drawer-p");
    };
    const reset = () => {
      start = null;
      axis = "none";
      stopDrag();
    };

    const onStart = (event: TouchEvent) => {
      reset();
      if (event.touches.length !== 1 || !narrow() || selecting()) return;
      if (swipeBlocked(event.target, el)) return;
      const touch = event.touches[0];
      const list = el.querySelector<HTMLElement>(drawer);
      const width = list?.offsetWidth || Math.min(320, window.innerWidth * 0.84);
      start = { x: touch.clientX, y: touch.clientY, width, open: state.current.open };
      dx = 0;
      dy = 0;
    };

    const onMove = (event: TouchEvent) => {
      if (!start || event.touches.length !== 1) return;
      const touch = event.touches[0];
      dx = touch.clientX - start.x;
      dy = touch.clientY - start.y;
      if (axis === "none") {
        axis = swipeAxis(dx, dy);
        if (axis === "y") {
          start = null; // a scroll: leave the rest of it alone
          return;
        }
        if (axis === "none") return;
        // shut and pulled left, or open and pushed right: nothing to follow
        if ((!start.open && dx < 0) || (start.open && dx > 0)) {
          start = null;
          axis = "none";
          return;
        }
        el.classList.add("drawer-drag");
      }
      if (event.cancelable) event.preventDefault();
      el.style.setProperty("--drawer-p", drawerProgress(dx, start.open, start.width).toFixed(3));
    };

    const onEnd = () => {
      const began = start;
      const sideways = axis === "x";
      reset();
      if (!began || !sideways) return;
      const next = swipeResult(dx, dy, began.open);
      if (next !== began.open) state.current.setOpen(next);
    };

    el.addEventListener("touchstart", onStart, { passive: true });
    el.addEventListener("touchmove", onMove, { passive: false });
    el.addEventListener("touchend", onEnd);
    el.addEventListener("touchcancel", reset);
    return () => {
      el.removeEventListener("touchstart", onStart);
      el.removeEventListener("touchmove", onMove);
      el.removeEventListener("touchend", onEnd);
      el.removeEventListener("touchcancel", reset);
      stopDrag();
    };
  }, [root, drawer]);
}
