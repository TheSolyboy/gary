/**
 * The protected zone: where the app draws what a theme's stylesheet must never touch, cover or
 * move while one is worn (docs/themes.md): an approval waiting in the chat, a secret being asked
 * for, the theme preview bar and the way back to Gary's own theme.
 *
 * One element, a child of `<html>` (outside `body`, so outside the scope lib/look.ts gives a
 * theme's rules), shown in the browser's top layer (a manual popover: above every z-index the
 * page can have, and not inside anything a theme can style, clip or fade), with a shadow root that
 * no page rule can reach into. Inside it the app's own stylesheet (copied from the page, without
 * the theme's), drawn in variables set on the zone itself (lib/ink.ts `cardVariables`): the
 * theme's colours when every word of Gary's cards reads in them, else Gary's own; nothing is
 * inherited from the page. The cards' ground is opaque.
 *
 * And a protected control checks before it takes an answer that it really is visible, in place,
 * uncovered and readable (checkPlace): the zone shown, the window in front, the control the
 * topmost thing at its centre and corners, not faded, where it was for a moment already, and
 * every word on its card standing out from the card as the browser drew it (lib/ink.ts
 * `checkInk`). Otherwise it refuses the answer and says why.
 *
 * While something is shown at the bottom (or the top) the window is made shorter by as much
 * (`--gz-room-bottom`, `--gz-room-top` on the root, styles.css), so the card covers nothing.
 *
 * Gary can also ask the person here (`askGary`): a control outside the guarded pages whose
 * effect lets Gary do more, reach more or destroy what cannot be brought back asks, while a
 * theme's stylesheet is worn, in a card of the zone that says what will really happen.
 */

import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { cardVariables, checkInk } from "../lib/ink";
import { lookState, useLook } from "../lib/look";
import { activeTheme, isDefaultLook, onThemeChange, themeStamp } from "../lib/theme";
import type { ChildRow, ToolRow, Transcript as TranscriptState } from "../lib/transcript";
import { listenGate, useVoice, voice } from "../lib/voice";
import { HoldButton } from "./HoldButton";
import { Icon } from "./Icons";
import { QuestionCard, SecretCard, approvalWhy } from "./Transcript";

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
.gz-bottom { display: grid; gap: 8px; }
/* Gary's own cards: an opaque ground of their own, words in the zone's own ink (lib/ink.ts) */
.gz-card, .gz .thm-bar { background: var(--gz-ground); }
/* the whole command, never cut short: it wraps, and scrolls when it is very long */
.gz .approval .why span.gz-command {
  color: var(--txt);
  white-space: pre-wrap;
  word-break: break-all;
  text-overflow: clip;
  max-height: 30vh;
  overflow: auto;
}
.gz .fine { color: var(--mut); }
/* every word on the card, at any width and in any of the theme's fonts: nothing runs off it */
.gz .question { grid-template-columns: minmax(0, 1fr); }
.gz .qform { flex-wrap: wrap; }
.gz .qform input { flex: 1 1 150px; }
.gz .qform .fine { flex: 1 1 100%; }
.gz .why, .gz .qt { overflow-wrap: anywhere; }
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

/** The zone's own ink: every variable its cards use, on the host (lib/ink.ts). */
function inkZone(host: HTMLElement) {
  for (const [name, value] of Object.entries(cardVariables(activeTheme().theme))) host.style.setProperty(name, value);
}

/** The window gives way to what the zone shows (styles.css reads these on the root). */
function makeRoom(z: Zone) {
  const root = document.documentElement;
  const room = (slot: HTMLElement, gap: number) => {
    if (!z.host.matches(":popover-open") || !slot.childElementCount) return 0;
    const r = slot.getBoundingClientRect();
    return r.height ? Math.ceil(r.height + gap) : 0;
  };
  const bottom = room(z.bottom, 14 + 10);
  const top = room(z.top, 10 + 10);
  for (const [name, px] of [["bottom", bottom], ["top", top]] as const) {
    if (px) root.style.setProperty(`--gz-room-${name}`, `${px}px`);
    else root.style.removeProperty(`--gz-room-${name}`);
    root.toggleAttribute(`data-gz-room-${name}`, px > 0);
  }
}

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
  inkZone(host);
  onThemeChange(() => inkZone(host));
  const z: Zone = { host, root, top, bottom, users: 0 };
  if (typeof ResizeObserver !== "undefined") {
    const watch = new ResizeObserver(() => makeRoom(z));
    watch.observe(top);
    watch.observe(bottom);
  }
  new MutationObserver(() => makeRoom(z)).observe(root, { childList: true, subtree: true });
  zone = z;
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
      makeRoom(z);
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

/**
 * What can be drawn over the zone: the browser's top layer, where anything opened after the zone
 * sits above it whatever its z-index, and where a box that lets the pointer through is invisible to
 * `elementFromPoint`. A stylesheet cannot open anything, but it can dress what the app opens (a
 * customizable select's picker, a popover, a dialog) and lay it over the card. So nothing else may
 * be in the top layer at all while a card answers: no list of elements a page happens not to have.
 * Each selector on its own, so a browser that does not know one (`:open`) skips only that one.
 */
const TOP_LAYER = [":popover-open", ":modal", ":fullscreen", "select:open", "input:open", ":active-view-transition"];

/** Something other than the zone in the top layer (or a view transition drawn over the page). */
export function drawnOver(host: Element | null = zone?.host ?? null): boolean {
  if (typeof document === "undefined") return false;
  if ((document as Document & { activeViewTransition?: unknown }).activeViewTransition) return true;
  if (document.fullscreenElement && document.fullscreenElement !== host) return true;
  for (const selector of TOP_LAYER) {
    let found: Element[] = [];
    try {
      found = Array.from(document.querySelectorAll(selector));
    } catch {
      continue; // not known to this browser
    }
    if (found.some((el) => el !== host)) return true;
  }
  return false;
}

/** The last press (a pointer or a key going down) and whether something was drawn over the zone
 * then: a picker can close on the press itself, before the click it leads to is handled. */
let press = { at: -Infinity, over: false };
const PRESS_MS = 1500;
function notePress() {
  press = { at: performance.now(), over: drawnOver() };
}
if (typeof window !== "undefined") {
  // capture, on the window: before anything on the page, and before a picker closes on the press
  for (const type of ["pointerdown", "mousedown", "keydown"]) window.addEventListener(type, notePress, true);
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
 * not faded or hidden along the way up, nothing else in the browser's top layer (now or when the
 * press began), where it was for 0.4 s already, and every word on its card readable as drawn
 * (lib/ink.ts checkInk).
 */
export function checkPlace(el: Element | null): string | null {
  const z = zone;
  if (!el || !z || !z.host.isConnected || el.getRootNode() !== z.root) return "it is not Gary's own card";
  const card = el.closest("[data-ink-card]");
  if (!card) return "it is not Gary's own card";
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
  // anything else in the top layer can be drawn over the card and let the pointer through to it,
  // which elementFromPoint above does not see: now, or when the press that led here began
  if (drawnOver() || (press.over && performance.now() - press.at < PRESS_MS)) {
    return "something open covers Gary's card; close it and try again";
  }
  const ink = checkInk(card);
  if (ink) return ink;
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
  | { kind: "secret"; item: Extract<TranscriptState["items"][number], { kind: "secret" }> }
  | { kind: "question"; item: Extract<TranscriptState["items"][number], { kind: "question" }> };

/**
 * Everything in a chat that waits for the person: approvals (the subagents' too), secrets and
 * Gary's questions (a button's words in a question can be made to say anything, so it is asked here).
 */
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
    else if (item.kind === "question" && item.state === "pending") out.push({ kind: "question", item });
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
  onQuestion,
}: {
  waiting: Waiting[];
  onAnswer: (id: string, approved: boolean) => void;
  onSecret: (id: string, value: string | null) => void;
  onQuestion: (id: string, answer: string | null) => void;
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
      <div ref={card} className="gz-card tools glass" data-testid="guard-dock" data-kind={first.kind} data-ink-card>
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
        ) : first.kind === "question" ? (
          <QuestionCard item={first.item} onQuestion={onQuestion} accept={checkPlace} />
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

/** Where an approval, a secret or a question was in the transcript, while the protected zone has it. */
export function GuardStub({ what }: { what: "approval" | "secret" | "question" }) {
  return (
    <div className="approval gz-stub" data-testid="guard-stub">
      <div className="why">
        <b>
          <Icon name="shield" small />
          {what === "approval" ? "Waiting for your approval" : what === "question" ? "Gary asks you a question" : "Gary needs a value from you"}
        </b>
        <span>In Gary's own card at the bottom of the window.</span>
      </div>
    </div>
  );
}

// --- Gary's own card in the chat, without a stylesheet -------------------------------------------

/**
 * Gary's own card (an approval, a secret) where it always was, in the chat, while the app wears
 * a theme that is not Gary's own and no stylesheet is on (a theme of colours only, or a webview
 * that cannot wear one): its own opaque ground and the ink lib/ink.ts chose (the theme's when
 * every word reads in it, else Gary's own), set on the card itself, and the same readability
 * check before an answer. Null in Gary's own look: nothing changes there.
 */
export function useCardInk(): { className: string; style: CSSProperties; accept: (el: Element | null) => string | null } | null {
  useSyncExternalStore(onThemeChange, themeStamp, themeStamp);
  if (isDefaultLook()) return null;
  const { "color-scheme": scheme, ...vars } = cardVariables(activeTheme().theme);
  return {
    className: "gz-ink",
    style: { ...vars, colorScheme: scheme } as CSSProperties,
    accept: (el) => checkInk(el?.closest("[data-ink-card]") ?? null),
  };
}

// --- Gary asks ------------------------------------------------------------------------------------

/** A question Gary puts to the person in the protected zone before a control takes effect. */
export interface Ask {
  /** What will happen, as a question: "Run check.py outside the sandbox?" */
  title: string;
  /** The facts, from the app's own state (never from the page). */
  lines: string[];
  /** The answer that goes ahead. */
  yes: string;
  /** A hold rather than a click: for what lets Gary do more without asking. */
  hold?: boolean;
  /** What cannot be brought back. */
  danger?: boolean;
}

interface Asked {
  ask: Ask;
  resolve: (yes: boolean) => void;
}

let asked: Asked[] = [];
const askListeners = new Set<() => void>();
const asking = () => asked;
function onAsk(fn: () => void) {
  askListeners.add(fn);
  return () => {
    askListeners.delete(fn);
  };
}
function setAsked(next: Asked[]) {
  asked = next;
  for (const fn of [...askListeners]) fn();
}

/**
 * Whether the person wants `ask` to go ahead. While a theme's stylesheet is worn on this page,
 * Gary asks in his own card in the protected zone (it says what will really happen, and the
 * answer is checked like an approval's); otherwise the page is the app's own and the answer is
 * yes at once (the control's own confirmation, if it has one, already asked).
 */
export function askGary(ask: Ask): Promise<boolean> {
  if (!lookState().sheetOn) return Promise.resolve(true);
  return new Promise((resolve) => setAsked([...asked, { ask, resolve }]));
}

function answerAsk(item: Asked, yes: boolean) {
  setAsked(asked.filter((a) => a !== item));
  item.resolve(yes);
}

/** The first question Gary asks, at the bottom of the window (the Shell draws it). */
export function GaryAsks() {
  const all = useSyncExternalStore(onAsk, asking, asking);
  const { sheetOn } = useLook();
  const first = all[0];
  const card = (el: HTMLDivElement | null) => {
    if (el) window.requestAnimationFrame(() => el.querySelectorAll("button").forEach(watchPlace));
  };
  // a stylesheet coming off (Settings, the way back) leaves nothing to ask about: no
  useEffect(() => {
    if (first && !sheetOn) answerAsk(first, false);
  }, [first, sheetOn]);
  if (!first) return null;
  const { ask } = first;
  return (
    <Protected place="bottom">
      <div ref={card} className="gz-card tools glass" data-testid="gary-asks" data-ink-card>
        <div className="approval gz-approval">
          <div className="why">
            <b>
              <Icon name="shield" small />
              {ask.title}
            </b>
            {ask.lines.map((line, i) => (
              <span key={i} className={i === 0 ? "mono gz-command" : undefined} data-testid={i === 0 ? "ask-what" : undefined}>
                {line}
              </span>
            ))}
          </div>
          <button type="button" className="ab" onClick={() => answerAsk(first, false)} data-testid="ask-no">
            Cancel
          </button>
          {ask.hold ? (
            <HoldButton label={ask.yes} doneLabel="Done" onDone={() => answerAsk(first, true)} testId="ask-yes" accept={checkPlace} />
          ) : (
            <GuardButton className={`ab${ask.danger ? " danger" : ""}`} onClick={() => answerAsk(first, true)} testId="ask-yes">
              {ask.yes}
            </GuardButton>
          )}
        </div>
        <p className="gz-note fine">
          <Icon name="lock" small />
          <span>Gary's own card: no theme can change or cover it.</span>
          {all.length > 1 && <span className="mono">1 of {all.length}</span>}
        </p>
      </div>
    </Protected>
  );
}

// --- the microphone ------------------------------------------------------------------------------

/**
 * While a theme's stylesheet is worn, a tap may not be what the person meant: the stylesheet can
 * stretch "Talk with Gary" over the window, invisibly. So voice mode opens only from Gary's own
 * card then (the browser asks for the microphone only once, so its prompt is no protection), and
 * while it listens Gary's own bar says so (`VoiceOnAir`), however the page draws voice mode.
 */
listenGate({
  needed: () => lookState().sheetOn,
  ask: () =>
    askGary({
      title: "Turn the microphone on?",
      lines: [
        "Voice mode in this chat, until you end it",
        "Gary listens, and what you say is sent in this chat as your messages, which he acts on.",
      ],
      yes: "Turn it on",
    }),
});

/** Gary is listening: a bar in the protected zone, at the top, while a stylesheet is worn. */
export function VoiceOnAir() {
  const { phase } = useVoice();
  const { sheetOn } = useLook();
  if (!sheetOn || phase === "off") return null;
  return (
    <Protected place="top">
      <div className="thm-bar glass" role="status" data-testid="voice-on-air" data-ink-card>
        <Icon name="mic" small />
        <span>Gary is listening: the microphone is on, and what you say goes to this chat as your messages.</span>
        <button type="button" className="ab sm danger" onClick={() => voice.close()} data-testid="voice-on-air-end">
          End
        </button>
      </div>
    </Protected>
  );
}
