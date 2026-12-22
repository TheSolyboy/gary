/** A dialog over the window: a title, what it asks, and a way out (its ×, Escape, a press beside
 * it). The focus goes in, stays in, and goes back where it was. */

import { useEffect, useId, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { part } from "../lib/parts";
import { Icon } from "./Icons";

const FOCUSABLE = "button:not(:disabled), input:not(:disabled), textarea:not(:disabled), a[href], [tabindex='0']";

export function Dialog({
  title,
  onClose,
  children,
  testId,
  wide = false,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  testId: string;
  wide?: boolean;
}) {
  const box = useRef<HTMLDivElement>(null);
  const heading = useId();
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    if (!box.current?.contains(before)) {
      const first = box.current?.querySelector<HTMLElement>("[data-first]") ?? box.current;
      first?.focus({ preventScroll: true });
    }
    return () => before?.focus?.({ preventScroll: true });
  }, []);
  return createPortal(
    <div
      className="dlg-wrap"
      onMouseDown={(event) => event.target === event.currentTarget && onClose()}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          if (document.querySelector(".pop.floating")) return; // it closes the picker that is open
          event.stopPropagation();
          onClose();
        }
        if (event.key !== "Tab" || !box.current?.contains(event.target as Node)) return;
        const all = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.offsetParent !== null);
        const edge = event.shiftKey ? all[0] : all[all.length - 1];
        if (event.target !== edge && event.target !== box.current) return;
        event.preventDefault();
        (event.shiftKey ? all[all.length - 1] : all[0])?.focus();
      }}
    >
      <div
        ref={box}
        className={`dlg glass${wide ? " wide" : ""}`}
        {...part("dialog")}
        role="dialog"
        aria-modal="true"
        aria-labelledby={heading}
        tabIndex={-1}
        data-testid={testId}
      >
        <header>
          <h2 id={heading}>{title}</h2>
          <button {...part("button", "button-icon")} className="tb" aria-label="Close" onClick={onClose} data-testid={`${testId}-close`}>
            <Icon name="x" small />
          </button>
        </header>
        {children}
      </div>
    </div>,
    document.body,
  );
}
