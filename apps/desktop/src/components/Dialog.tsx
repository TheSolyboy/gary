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
  // on the document: a picker that closes leaves the focus on nothing, and the keys still work
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (document.querySelector(".pop.floating")) return; // the picker that is open has the keys
      if (event.key === "Escape") {
        event.stopPropagation();
        close.current();
      }
      if (event.key !== "Tab" || !box.current) return;
      if (document.querySelector("[data-guard]:popover-open")) return; // Gary asks over it: let the focus go there
      const all = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.offsetParent !== null);
      const [first, last] = [all[0], all[all.length - 1]];
      const now = document.activeElement;
      if (box.current.contains(now) && now !== box.current && now !== (event.shiftKey ? first : last)) return;
      event.preventDefault();
      (event.shiftKey ? last : first)?.focus();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, []);
  return createPortal(
    <div
      className="dlg-wrap"
      onMouseDown={(event) => event.target === event.currentTarget && onClose()}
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
