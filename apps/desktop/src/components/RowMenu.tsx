/** The menu of a row in a list (the ⋯ button, or a right-click): where it opens, what closes it,
 * and the menu itself, drawn over everything. */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { part } from "../lib/parts";
import { Icon } from "./Icons";

const WIDTH = 170;

export interface RowMenuState {
  /** The row it is open for. */
  id: string | null;
  at: { x: number; y: number };
  /** `row`: the row or button it hangs from. */
  open: (id: string, x: number, y: number, row: Element) => void;
  close: () => void;
  row: Element | null;
}

/** A menu is placed beside its row: only a scroll that moves the row (its own list, or the page)
 * closes it. A chat that scrolls beside the list, as an answer streams in, leaves it open. */
export const movesRow = (event: Event, row: Element | null): boolean =>
  !row || (event.target instanceof Node && event.target.contains(row));

/** A row clicked with the mouse or a finger gives up the focus: the next Shift or arrow key would
 * otherwise draw the keyboard's ring on it. A row opened with Enter or Space keeps it. */
export function letGo(event: { detail: number; currentTarget: HTMLElement }): void {
  if (event.detail > 0) event.currentTarget.blur();
}

export function useRowMenu(height = 200): RowMenuState {
  const [menu, setMenu] = useState<{ id: string; x: number; y: number; row: Element } | null>(null);
  return {
    id: menu?.id ?? null,
    at: menu ?? { x: 0, y: 0 },
    row: menu?.row ?? null,
    open: (id, x, y, row) =>
      setMenu({
        id,
        row,
        x: Math.max(8, Math.min(x, window.innerWidth - WIDTH - 8)),
        y: Math.max(8, Math.min(y, window.innerHeight - height)),
      }),
    close: () => setMenu(null),
  };
}

/** The ⋯ at the end of a row. */
export function RowMore({ menu, id, label, testId }: { menu: RowMenuState; id: string; label: string; testId: string }) {
  const open = menu.id === id;
  return (
    <button
      className="smore"
      aria-label={label}
      aria-haspopup="menu"
      aria-expanded={open}
      data-testid={testId}
      onMouseDown={(event) => open && event.stopPropagation()}
      onClick={(event) => {
        if (open) return menu.close();
        const box = event.currentTarget.getBoundingClientRect();
        menu.open(id, box.right - WIDTH, box.bottom + 4, event.currentTarget);
      }}
    >
      <Icon name="more" small />
    </button>
  );
}

export function RowMenu({
  menu,
  label,
  testId,
  children,
}: {
  menu: RowMenuState;
  label: string;
  testId: string;
  children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(menu.close);
  close.current = menu.close;
  const row = useRef(menu.row);
  row.current = menu.row;
  // a click outside it, Escape, and its list scrolling close it
  useEffect(() => {
    const shut = (event: Event) => {
      if (event instanceof KeyboardEvent && event.key !== "Escape") return;
      if (event.type === "mousedown" && box.current?.contains(event.target as Node)) return;
      if (event.type === "scroll" && !movesRow(event, row.current)) return;
      close.current();
    };
    document.addEventListener("mousedown", shut);
    document.addEventListener("keydown", shut);
    window.addEventListener("resize", shut);
    document.addEventListener("scroll", shut, true);
    box.current?.querySelector<HTMLButtonElement>("button")?.focus({ preventScroll: true });
    return () => {
      document.removeEventListener("mousedown", shut);
      document.removeEventListener("keydown", shut);
      window.removeEventListener("resize", shut);
      document.removeEventListener("scroll", shut, true);
    };
  }, []);
  return createPortal(
    <div
      ref={box}
      className="pop floating smenu"
      {...part("menu")}
      role="menu"
      aria-label={label}
      style={{ left: menu.at.x, top: menu.at.y, width: WIDTH }}
      data-testid={testId}
    >
      {children}
    </div>,
    document.body,
  );
}
