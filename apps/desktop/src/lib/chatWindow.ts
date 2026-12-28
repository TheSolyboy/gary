/**
 * A chat is drawn from the bottom: the newest part when it is opened, older parts as the reader
 * scrolls up. The whole chat is still fetched and kept; only the drawing waits, which is where the
 * time goes in a long one.
 */

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { flushSync } from "react-dom";
import type { Item } from "./transcript";

/** How many rows of the transcript a chat opens with, and how many more each step up adds. */
export const FIRST_ITEMS = 30;
export const MORE_ITEMS = 40;
/** Drawn rows past which the top is let go again, for a reader who is at the bottom and never went
 * up: a long turn that is replayed or streams for hours would draw itself whole. */
export const MOST_ITEMS = 150;

/** A row that still waits for someone or still works: it is drawn however far up it is. */
function open(item: Item): boolean {
  if (item.kind === "question" || item.kind === "secret") return item.state === "pending" || item.state === "sending";
  if (item.kind !== "tools") return false;
  return item.tools.some(
    (row) =>
      row.approval?.state === "pending" ||
      row.approval?.state === "sending" ||
      row.children?.some(
        (child) => child.state === "queued" || child.state === "running" || child.approval?.state === "pending",
      ),
  );
}

/** How many of the oldest rows stay undrawn when a chat is opened. */
export function firstHidden(items: Item[]): number {
  const hidden = Math.max(0, items.length - FIRST_ITEMS);
  const waits = items.findIndex(open);
  return waits >= 0 && waits < hidden ? waits : hidden;
}

/** The blocks to draw when the first `hidden` rows are not. A block keeps its key and all its rows
 * (`all`, for what is said of the whole answer) while only its end is drawn, so what is on screen is
 * not made again when the rest arrives above it. */
export function drawnBlocks<B extends { user?: string; items: Item[] }>(blocks: B[], hidden: number): (B & { all: Item[] })[] {
  const out: (B & { all: Item[] })[] = [];
  let left = hidden;
  for (const block of blocks) {
    const size = block.user !== undefined ? 1 : block.items.length;
    if (left >= size) {
      left -= size;
      continue;
    }
    let from = left;
    // a run of session cards that go together is one panel: not cut in two
    while (from > 0 && block.items[from]?.kind === "made" && block.items[from - 1].kind === "made") from--;
    left = 0;
    out.push({ ...block, items: from ? block.items.slice(from) : block.items, all: block.items });
  }
  return out;
}

/** What the reader looks at: the first message or row of an answer that reaches into the feed. */
function readingAt(feed: HTMLElement): { node: Element; top: number } | null {
  const top = feed.getBoundingClientRect().top;
  const below = (node: Element) => node.getBoundingClientRect().bottom > top;
  for (const message of feed.querySelectorAll(":scope > .m")) {
    if (!below(message)) continue;
    // not an answer's head: what comes in above the rows goes between the head and them
    const rows = message.querySelectorAll(":scope > .gcol > :not(.gw)");
    const node = [...rows].find(below) ?? message;
    return { node, top: node.getBoundingClientRect().top };
  }
  return null;
}

/** Keys that look through the whole page, where all of it has to be there. */
function wantsAll(event: KeyboardEvent): boolean {
  if (event.key === "F3") return true;
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return false;
  const key = event.key.toLowerCase();
  if (key === "f" || key === "g") return true;
  const at = event.target as HTMLElement | null;
  // select all, but not inside a box one types in
  return key === "a" && !at?.closest?.("input, textarea, [contenteditable]");
}

export function useChatWindow(items: Item[], feed: RefObject<HTMLDivElement | null>, stick: RefObject<boolean>) {
  const [kept, setKept] = useState<number | null>(null);
  /** The reader asked for older rows: from then on the top stays. */
  const wentUp = useRef(false);
  // set when the chat's rows are there; what streams in after does not move the top
  let hidden = kept;
  if (!items.length) hidden = null;
  else if (kept === null || kept >= items.length) hidden = firstHidden(items);
  else if (!wentUp.current && stick.current && items.length - kept > MOST_ITEMS) hidden = Math.max(kept, firstHidden(items));
  if (hidden !== kept) setKept(hidden);
  const count = hidden ?? 0;

  const held = useRef<{ node: Element; top: number } | null>(null);
  const reading = useRef<{ node: Element; top: number } | null>(null);

  const show = useCallback(
    (next: number) => {
      const el = feed.current;
      if (el) {
        held.current = readingAt(el);
        el.style.overflowAnchor = "none"; // one of the two keeps the place, not both
      }
      setKept(Math.max(0, next));
    },
    [feed],
  );
  const earlier = useCallback(() => {
    if (count === 0) return;
    if (!stick.current) wentUp.current = true;
    show(count - MORE_ITEMS);
  }, [count, show, stick]);

  // rows came in above: what was read stays where it was
  useLayoutEffect(() => {
    const el = feed.current;
    if (!el) return;
    const was = held.current;
    held.current = null;
    if (stick.current) el.scrollTop = el.scrollHeight;
    else if (was?.node.isConnected) el.scrollTop += was.node.getBoundingClientRect().top - was.top;
    el.style.overflowAnchor = "";
  }, [hidden, feed, stick]);

  // too little to scroll in (a tall window, small rows): draw more without being asked
  useLayoutEffect(() => {
    const el = feed.current;
    if (el && count > 0 && el.clientHeight > 0 && el.scrollHeight < el.clientHeight * 2) earlier();
  });

  const onScroll = useCallback(() => {
    const el = feed.current;
    if (!el) return;
    if (count > 0 && el.scrollTop < el.clientHeight * 1.5) earlier();
    else reading.current = stick.current ? null : readingAt(el);
  }, [count, earlier, feed, stick]);

  // a picture above that loads late: Chrome and Firefox keep the place themselves, WebKit does not
  useEffect(() => {
    const el = feed.current;
    if (!el || (typeof CSS !== "undefined" && CSS.supports?.("overflow-anchor", "auto"))) return;
    const keep = () => {
      const was = reading.current;
      if (stick.current || !was?.node.isConnected) return;
      el.scrollTop += was.node.getBoundingClientRect().top - was.top;
    };
    el.addEventListener("load", keep, true);
    return () => el.removeEventListener("load", keep, true);
  }, [feed, stick]);

  useEffect(() => {
    if (count === 0) return;
    // drawn before the browser's own find opens or prints, so the key is left to it
    const all = () => {
      wentUp.current = true;
      flushSync(() => show(0));
    };
    const key = (event: KeyboardEvent) => {
      if (wantsAll(event)) all();
    };
    window.addEventListener("keydown", key, true);
    window.addEventListener("beforeprint", all);
    return () => {
      window.removeEventListener("keydown", key, true);
      window.removeEventListener("beforeprint", all);
    };
  }, [count, show]);

  /** Another chat takes this one's place: its own end is what gets drawn. */
  const reset = useCallback(() => {
    wentUp.current = false;
    setKept(null);
  }, []);

  return { hidden: count, earlier, onScroll, reset };
}
