/**
 * The protected zone: where the app draws what a theme's stylesheet must never touch, cover or
 * move while one is worn (docs/themes.md): an approval waiting in the chat, a secret being asked
 * for, the theme preview bar and the way back to Gary's own theme.
 *
 * One element, a child of `<html>` (outside `body`, so outside the scope lib/look.ts gives a
 * theme's rules), shown in the browser's top layer (a manual popover: above every z-index the
 * page can have, and not inside anything a theme can style, clip or fade), with a shadow root that
 * no page rule can reach into. Inside it the app's own stylesheet (copied from the page, without
 * the theme's) and the variables lib/theme.ts set on the root from the theme's checked JSON: so
 * the cards look as Gary draws them, in the theme's checked colours only.
 *
 * And a protected control checks before it takes an answer that it really is visible, in place
 * and uncovered (checkPlace): the zone shown, the window in front, the control the topmost thing
 * at its centre and corners, not faded, and where it was for a moment already. Otherwise it
 * refuses the answer and says why.
 */

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { ChildRow, ToolRow, Transcript as TranscriptState } from "../lib/transcript";
import { HoldButton } from "./HoldButton";
import { Icon } from "./Icons";
import { SecretCard, approvalWhy } from "./Transcript";

const ZONE_CSS = `
/* no page rule reaches the host (it is outside body); these only undo the popover's own look */
:host {
  all: initial;
  display: block;
  position: fixed;
  inset: 0;
  width: auto;
  height: auto;
  max-width: none;
  max-height: none;
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
  overflow: visible;
  opacity: 1;
  visibility: visible;
  pointer-events: none;
  color-scheme: inherit;
  font-family: var(--sans);
  color: var(--txt);
  font-size: 13px;
  line-height: 1.45;
  -webkit-font-smoothing: antialiased;
}
.gz { position: absolute; left: 50%; transform: translateX(-50%); pointer-events: auto; cursor: default; }
.gz-top { top: 10px; max-width: calc(100vw - 20px); }
.gz-bottom { bottom: 14px; width: min(760px, calc(100vw - 20px)); }
.gz-bottom:empty, .gz-top:empty { display: none; }
`;

/** The page's own stylesheet as text, without the theme's: the cards wear what Gary draws. */
function appCss(): string {
  const parts: string[] = [];
  for (const sheet of Array.from(document.styleSheets)) {
    const owner = sheet.ownerNode as Element | null;
    if (owner?.id === "gary-theme-css") continue;
    try {
      for (const rule of Array.from(sheet.cssRules)) parts.push(rule.cssText);
    } catch {
      /* not readable (another origin): not the app's */
    }
  }
  return parts.join("\n");
}

interface Zone {
  host: HTMLElement;
  root: ShadowRoot;
  top: HTMLElement;
  bottom: HTMLElement;
  users: number;
}

let zone: Zone | null = null;

function openZone(): Zone {
  if (zone?.host.isConnected) return zone;
  const host = document.createElement("div");
  host.setAttribute("popover", "manual");
  host.setAttribute("data-guard", "");
  // outside body: no theme rule can match it or anything it is inside of
  document.documentElement.appendChild(host);
  const root = host.attachShadow({ mode: "open" });
  const app = new CSSStyleSheet();
  app.replaceSync(appCss());
  const own = new CSSStyleSheet();
  own.replaceSync(ZONE_CSS);
  root.adoptedStyleSheets = [app, own];
  const top = document.createElement("div");
  top.className = "gz gz-top";
  const bottom = document.createElement("div");
  bottom.className = "gz gz-bottom";
  root.append(top, bottom);
  zone = { host, root, top, bottom, users: 0 };
  return zone;
}

function show(z: Zone) {
  try {
    if (!z.host.matches(":popover-open")) z.host.showPopover();
  } catch {
    /* already shown */
  }
}

/** Draw `children` in the protected zone, at the top of the window or at its bottom. */
export function Protected({ place, children }: { place: "top" | "bottom"; children: ReactNode }) {
  const [target, setTarget] = useState<HTMLElement | null>(null);
  useLayoutEffect(() => {
    const z = openZone();
    z.users++;
    show(z);
    setTarget(place === "top" ? z.top : z.bottom);
    return () => {
      z.users--;
      if (z.users <= 0) {
        try {
          z.host.hidePopover();
        } catch {
          /* not shown */
        }
      }
    };
  }, [place]);
  return target ? createPortal(children, target) : null;
}

// --- is it really there ------------------------------------------------------------------------

const MIN_STILL_MS = 400;
const seen = new WeakMap<Element, { rect: string; at: number }>();
/** The slots of the protected zone with a control in them, whose place is noted ten times a
 * second while shown. */
const watched = new Set<Element>();
let watching = 0;

/** Follow a control's place from now on (until it leaves the page). */
export function watchPlace(el: Element | null): void {
  if (!el) return;
  el = el.closest(".gz") ?? el;
  watched.add(el);
  notePlace(el);
  if (watching) return;
  watching = window.setInterval(() => {
    for (const control of watched) {
      if (control.isConnected) notePlace(control);
      else watched.delete(control);
    }
    if (!watched.size) {
      window.clearInterval(watching);
      watching = 0;
    }
  }, 100);
}

/** Note where a control is now (it is checked against this when it is answered). */
export function notePlace(el: Element | null): void {
  if (!el) return;
  const r = el.getBoundingClientRect();
  const rect = [r.left, r.top, r.width, r.height].map(Math.round).join(",");
  if (seen.get(el)?.rect !== rect) seen.set(el, { rect, at: performance.now() });
}

/**
 * Whether a protected control may take an answer now: null if so, else why not, in words. It
 * must be inside the zone, the zone shown, the window in front, the control at least a small
 * button's size, wholly in the window, the topmost thing at its centre and four inner corners,
 * not faded or hidden along the way up, and where it was for 0.4 s already.
 */
export function checkPlace(el: Element | null): string | null {
  const z = zone;
  if (!el || !z || !z.host.isConnected || el.getRootNode() !== z.root) return "it is not Gary's own card";
  if (!z.host.matches(":popover-open")) return "the card is not shown";
  if (document.visibilityState !== "visible") return "the window is hidden";
  const r = el.getBoundingClientRect();
  if (r.width < 24 || r.height < 16) return "the control is too small";
  if (r.left < 0 || r.top < 0 || r.right > window.innerWidth || r.bottom > window.innerHeight) return "the control is not wholly in view";
  const inset = Math.min(4, r.width / 4, r.height / 4);
  const points: [number, number][] = [
    [(r.left + r.right) / 2, (r.top + r.bottom) / 2],
    [r.left + inset, r.top + inset],
    [r.right - inset, r.top + inset],
    [r.left + inset, r.bottom - inset],
    [r.right - inset, r.bottom - inset],
  ];
  for (const [x, y] of points) {
    if (document.elementFromPoint(x, y) !== z.host) return "something covers the card";
    const inner = z.root.elementFromPoint(x, y);
    if (!inner || !(el === inner || el.contains(inner))) return "something covers the control";
  }
  for (let node: Element | null = el; node; node = node.parentElement) {
    const style = getComputedStyle(node);
    if (style.visibility !== "visible" || style.display === "none" || Number(style.opacity) < 1) return "the card is faded";
  }
  const host = getComputedStyle(z.host);
  if (Number(host.opacity) < 1 || host.visibility !== "visible") return "the card is faded";
  // still: the card's slot (a control itself may press in under the finger)
  const slot = el.closest(".gz") ?? el;
  const box = slot.getBoundingClientRect();
  const now = [box.left, box.top, box.width, box.height].map(Math.round).join(",");
  const before = seen.get(slot);
  if (!before || before.rect !== now) {
    seen.set(slot, { rect: now, at: performance.now() });
    return "the card just moved; try again";
  }
  if (performance.now() - before.at < MIN_STILL_MS) return "the card just appeared; try again";
  return null;
}

/** A plain button of the protected zone: it answers only when checkPlace says it may. */
export function GuardButton({
  onClick,
  className,
  children,
  testId,
  disabled,
}: {
  onClick: () => void;
  className: string;
  children: ReactNode;
  testId?: string;
  disabled?: boolean;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  const [refused, setRefused] = useState<string | null>(null);
  useEffect(() => watchPlace(ref.current), []);
  useEffect(() => {
    if (!refused) return;
    const timer = window.setTimeout(() => setRefused(null), 2500);
    return () => window.clearTimeout(timer);
  }, [refused]);
  return (
    <button
      ref={ref}
      type="button"
      className={className}
      disabled={disabled}
      data-testid={testId}
      data-refused={refused ?? undefined}
      title={refused ? `Not taken: ${refused}` : undefined}
      onClick={() => {
        const why = checkPlace(ref.current);
        if (why) setRefused(why);
        else onClick();
      }}
    >
      {children}
    </button>
  );
}

// --- what waits for an answer ------------------------------------------------------------------

export type Waiting =
  | { kind: "approval"; id: string; tool: string; command: string; why: string; from?: string }
  | { kind: "secret"; item: Extract<TranscriptState["items"][number], { kind: "secret" }> };

/** Everything in a chat that waits for the person: approvals (the subagents' too) and secrets. */
export function waitingIn(t: TranscriptState): Waiting[] {
  const out: Waiting[] = [];
  const child = (c: ChildRow) => {
    if (c.approval?.state === "pending") {
      out.push({
        kind: "approval",
        id: c.approval.id,
        tool: c.approval.name,
        command: c.approval.summary,
        why: c.approval.reason,
        from: c.name,
      });
    }
  };
  const row = (r: ToolRow) => {
    if (r.approval?.state === "pending") {
      out.push({ kind: "approval", id: r.id, tool: r.name, command: r.preview || r.summary, why: approvalWhy(r.approval) });
    }
    r.children?.forEach(child);
  };
  for (const item of t.items) {
    if (item.kind === "tools") item.tools.forEach(row);
    else if (item.kind === "secret" && item.state === "pending") out.push({ kind: "secret", item });
  }
  return out;
}

/**
 * The first thing waiting in a chat, drawn in the protected zone at the bottom of the window,
 * while a theme's stylesheet is worn (the transcript shows only a line where the card was).
 */
export function GuardDock({
  waiting,
  onAnswer,
  onSecret,
}: {
  waiting: Waiting[];
  onAnswer: (id: string, approved: boolean) => void;
  onSecret: (id: string, value: string | null) => void;
}) {
  const first = waiting[0];
  // where its controls are, followed while shown, so an answer can be checked against it
  // (checkPlace); a place that has not changed keeps its time
  const card = (el: HTMLDivElement | null) => {
    if (el) window.requestAnimationFrame(() => el.querySelectorAll("button, input").forEach(watchPlace));
  };
  if (!first) return null;
  return (
    <Protected place="bottom">
      <div ref={card} className="gz-card tools glass" data-testid="guard-dock" data-kind={first.kind}>
        {first.kind === "approval" ? (
          <div className="approval gz-approval" data-testid="approval">
            <div className="why">
              <b>
                <Icon name="shield" small />
                Approve this {first.tool === "terminal" ? "command" : "action"}
                {first.from ? ` from ${first.from}` : ""}?
              </b>
              <span className="mono gz-command" data-testid="guard-command">
                {first.command}
              </span>
              <span data-testid="approval-reason">{first.why}</span>
            </div>
            <GuardButton className="ab danger" onClick={() => onAnswer(first.id, false)} testId="deny">
              Deny
            </GuardButton>
            <HoldButton onDone={() => onAnswer(first.id, true)} testId="approve" accept={checkPlace} />
          </div>
        ) : (
          <SecretCard item={first.item} onSecret={onSecret} accept={checkPlace} />
        )}
        <p className="gz-note fine" data-testid="guard-note">
          <Icon name="lock" small />
          <span>Gary's own card: no theme can change or cover it.</span>
          {waiting.length > 1 && <span className="mono">1 of {waiting.length} waiting</span>}
        </p>
      </div>
    </Protected>
  );
}

/** Where an approval or a secret was in the transcript, while the protected zone has it. */
export function GuardStub({ what }: { what: "approval" | "secret" }) {
  return (
    <div className="approval gz-stub" data-testid="guard-stub">
      <div className="why">
        <b>
          <Icon name="shield" small />
          {what === "approval" ? "Waiting for your approval" : "Gary needs a value from you"}
        </b>
        <span>In Gary's own card at the bottom of the window.</span>
      </div>
    </div>
  );
}
