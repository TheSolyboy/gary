/**
 * Memory flow in the chat (the app and the web UI): the right column's Memory card shows the
 * agent's memory as the live 3D cloud. When a turn recalls, the memories it found light up and
 * dots fly from each one's place in the cloud to the live Quiff under the answer (automatic recall)
 * or to the memory_recall row in the transcript. When a save has made new memories, green dots
 * fly from that Quiff into the cloud, to the new memories, which then show a green ring.
 * Nothing flies while a save is only running: it may make nothing.
 *
 * The cloud is the whole bank as Home and the Memory page show it: the same graph (graphStore,
 * kept in memory and IndexedDB by ETag, so whichever opens first warms the others), its layout,
 * and Home's even sample of it, plus every memory a turn recalled or saved that the sample did
 * not pick, each at its own place in the bank (lib/memoryFlow.ts flowScene).
 *
 * Every dot starts at a real memory: the ids come with the events (API level 11). One overlay
 * canvas draws them all, only while something moves, and nothing flies with Motion at Reduced
 * (the memories still light up and the list still fills).
 */

import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { GaryClient, MemoryGraph, MemoryState, WireEvent } from "../lib/api";
import { useGary } from "../lib/context";
import type { Constellation as Scene } from "../lib/graph";
import { PREVIEW_MAX, loadGraph, type GraphAsk } from "../lib/graphStore";
import { sharedBank } from "../lib/memoryBank";
import {
  DOTS_PER_HIT,
  HITS_WITH_DOTS,
  MAX_DOTS,
  SAVE_DOTS,
  clampTo,
  curve,
  flowScene,
  indexesOf,
  lineText,
  linesOf,
  overlap,
  phaseAfter,
  phaseLive,
  phaseText,
  recallOf,
  savedOf,
  type Box,
  type FlowLine,
  type FlowMemory,
  type Phase,
  type Saved,
  type XY,
} from "../lib/memoryFlow";
import { useBigMotion, useMotion } from "../lib/motion";
import { useThemeStamp } from "../lib/hooks";
import { colour, rgba } from "../lib/theme";
import { Constellation } from "./Constellation";
import { Icon } from "./Icons";
import { webglWorks } from "./MemoryView";
import { part } from "../lib/parts";

// the same lazy chunk as Home's cloud
const MemoryPreview = lazy(() => import("./memory3d/MemoryPreview"));

/** Save dots are on their way this long before the new memories' rings show. */
const SAVE_FLIGHT_MS = 1300;
/** How long recalled memories stay lit, and a result stays in the header. */
const HOLD_MS = 4500;
const NO_HIDDEN = new Set<number>();

type RGB = [number, number, number];
// the theme's colours, read when a dot or a ring starts: recalled memories fly in the light
// accent, saved ones in a light green
const ORANGE = (): RGB => colour("o2");
const GREEN = (): RGB => colour("ok-flow");

/** What the flow needs of the 3D engine. */
interface StageLike {
  project(only?: readonly number[]): Float32Array;
  setMatched(matched: Set<number> | null): void;
}

type Target = () => XY | null;

interface Dot {
  from: Target;
  to: Target;
  start: number;
  duration: number;
  bend: number;
  lift: number;
  size: number;
  colour: RGB;
  trail: XY[];
  last?: XY;
  end?: XY;
  land?: () => void;
}

interface Ring {
  index: number;
  start: number;
  duration: number;
  colour: RGB;
  dot: boolean;
}

function rectBox(rect: DOMRect): Box {
  return { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom };
}

function viewport(): Box {
  return { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight };
}

/** The part of an element that can be seen: inside its scrolling column and the window. */
function seen(element: Element | null): Box | null {
  if (!element) return null;
  let box: Box | null = rectBox(element.getBoundingClientRect());
  const column = element.closest(".rcol, .feed");
  if (column && column !== element) box = box && overlap(box, rectBox(column.getBoundingClientRect()));
  return box && overlap(box, viewport());
}

/**
 * The dots, rings and the search pulse, drawn on one canvas over the window. It runs a frame
 * loop only while something is on it.
 */
export class FlowFx {
  stage: StageLike | null = null;
  box: HTMLElement | null = null;
  motion = true;
  private canvas: HTMLCanvasElement | null = null;
  private dots: Dot[] = [];
  private rings: Ring[] = [];
  private searching: number | null = null;
  private frame = 0;
  private projected: Float32Array | null = null;
  /** The memories whose places were worked out since the last measure (a whole bank is too many
   * to project every frame; the dots need a few). */
  private placed = new Set<number>();
  private cloud: Box | null = null;
  private cloudRect: Box | null = null;
  private stillTimer = 0;

  attach(canvas: HTMLCanvasElement | null) {
    this.canvas = canvas;
  }

  /** Another session or bank: whatever was flying belongs to the old one. */
  reset() {
    this.dots = [];
    this.rings = [];
    this.searching = null;
    window.clearTimeout(this.stillTimer);
    this.clear();
  }

  get flying(): number {
    return this.dots.length;
  }

  search(on: boolean) {
    this.searching = on && this.motion ? performance.now() : null;
    if (on) this.wake();
  }

  private measure() {
    this.projected = null;
    this.placed.clear();
    const rect = this.box ? rectBox(this.box.getBoundingClientRect()) : null;
    this.cloudRect = rect;
    this.cloud = this.box ? seen(this.box) : null;
  }

  /** Whether dots fly now: motion is on and the cloud can be seen. */
  get flies(): boolean {
    this.measure();
    return this.motion && !!this.cloud;
  }

  /** Where memory `index` is on the screen now, or null when the cloud cannot be seen. */
  nodeAt(index: number): XY | null {
    const cloud = this.cloud;
    const rect = this.cloudRect;
    if (!cloud || !rect) return null;
    if (this.stage && index >= 0 && !this.placed.has(index)) {
      this.projected = this.stage.project([index]);
      this.placed.add(index);
    }
    const p = this.projected;
    // not drawn yet (the cloud is taking in a memory it lacked): no place to start from yet
    if (!p || index < 0 || index * 4 + 3 >= p.length) return null;
    if (p[index * 4 + 3] <= 0) {
      return { x: (cloud.left + cloud.right) / 2, y: (cloud.top + cloud.bottom) / 2 };
    }
    return clampTo({ x: rect.left + p[index * 4], y: rect.top + p[index * 4 + 1] }, cloud, 2);
  }

  /** The middle of the visible cloud. */
  centre(): XY | null {
    const cloud = this.cloud;
    return cloud ? { x: (cloud.left + cloud.right) / 2, y: (cloud.top + cloud.bottom) / 2 } : null;
  }

  /** Dots from each recalled memory to `to`. Only with motion, and only when the cloud shows. */
  recall(indexes: number[], to: Target, onLand: () => void) {
    this.measure();
    if (!this.motion || !this.cloud || !indexes.length) return;
    const now = performance.now();
    indexes.slice(0, HITS_WITH_DOTS).forEach((index, k) => {
      const at = now + 140 + k * 220;
      this.rings.push({ index, start: at, duration: 900, colour: colour("o-ring"), dot: false });
      for (let j = 0; j < DOTS_PER_HIT; j++) {
        this.add({
          from: () => this.nodeAt(index),
          to,
          start: at + j * 70,
          duration: 1000 + Math.random() * 350,
          bend: (Math.random() - 0.5) * 180,
          lift: -80 - Math.random() * 120,
          size: 2.2,
          colour: ORANGE(),
          trail: [],
          land: onLand,
        });
      }
    });
    this.wake();
  }

  /** Green dots from `from` into the cloud: to the memories the save made, or its middle. */
  save(from: Target, toward: number[]) {
    this.measure();
    if (!this.motion || !this.cloud) return;
    const now = performance.now();
    for (let j = 0; j < SAVE_DOTS; j++) {
      const index = toward.length ? toward[j % toward.length] : -1;
      this.add({
        from,
        to: () => (index >= 0 ? this.nodeAt(index) : this.centre()),
        start: now + j * 70,
        duration: 1250 + Math.random() * 300,
        bend: (Math.random() - 0.5) * 160,
        lift: -90 - Math.random() * 110,
        size: 2.6,
        colour: GREEN(),
        trail: [],
      });
    }
    this.wake();
  }

  /** The memories a save made: a green ring on each. Without motion it stays still a moment. */
  landed(indexes: number[]) {
    if (!indexes.length) return;
    const now = performance.now();
    indexes.forEach((index, k) =>
      this.rings.push({ index, start: now + 150 + k * 160, duration: 2600, colour: GREEN(), dot: true }),
    );
    if (this.motion) {
      this.wake();
      return;
    }
    // Reduced: one still picture of the rings, taken away after a while
    window.setTimeout(() => {
      this.measure();
      this.draw(performance.now() + 900, true);
    }, 400);
    window.clearTimeout(this.stillTimer);
    this.stillTimer = window.setTimeout(() => {
      this.rings = [];
      this.clear();
    }, 5000);
  }

  private add(dot: Dot) {
    if (this.dots.length >= MAX_DOTS) return;
    this.dots.push(dot);
  }

  private wake() {
    if (this.frame || !this.canvas) return;
    this.frame = requestAnimationFrame(this.tick);
  }

  private clear() {
    const canvas = this.canvas;
    if (!canvas) return;
    canvas.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
  }

  private tick = (now: number) => {
    this.frame = 0;
    this.measure();
    const busy = this.draw(now, false);
    if (busy) this.frame = requestAnimationFrame(this.tick);
    else this.clear();
  };

  /** One frame. Returns whether anything is still moving. */
  private draw(now: number, still: boolean): boolean {
    const canvas = this.canvas;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return false;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    const width = window.innerWidth;
    const height = window.innerHeight;
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);

    // searching: soft rings out of the middle of the cloud
    const cloud = this.cloud;
    if (this.searching !== null && cloud) {
      // a frame's time can be a little before the moment the search began
      const elapsed = Math.max(0, now - this.searching) / 1000;
      const cx = (cloud.left + cloud.right) / 2;
      const cy = (cloud.top + cloud.bottom) / 2;
      const reach = Math.max(cloud.right - cloud.left, cloud.bottom - cloud.top) * 0.6;
      ctx.save();
      ctx.beginPath();
      ctx.rect(cloud.left, cloud.top, cloud.right - cloud.left, cloud.bottom - cloud.top);
      ctx.clip();
      for (let k = 0; k < 3; k++) {
        const r = (elapsed * 90 + k * (reach / 3)) % reach;
        ctx.strokeStyle = rgba("o2", 0.32 * (1 - r / reach));
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.restore();
    }

    this.rings = this.rings.filter((ring) => {
      const e = (now - ring.start) / ring.duration;
      if (e >= 1) return false;
      if (e < 0) return true;
      const p = this.nodeAt(ring.index);
      if (!p) return true;
      const [r, g, b] = ring.colour;
      const k = still ? 0.35 : e;
      ctx.strokeStyle = `rgba(${r},${g},${b},${0.9 * (1 - k)})`;
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      ctx.arc(p.x, p.y, 4 + k * 14, 0, Math.PI * 2);
      ctx.stroke();
      if (ring.dot) {
        ctx.fillStyle = `rgba(${r},${g},${b},${Math.min(1, (1 - k) * 2)})`;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 2.4, 0, Math.PI * 2);
        ctx.fill();
      }
      return true;
    });

    if (!still) {
      this.dots = this.dots.filter((dot) => {
        const e = (now - dot.start) / dot.duration;
        if (e < 0) return true;
        // a dot leaves from where its memory is right now, and lands where its target is
        if (!dot.last) {
          const from = dot.from();
          if (!from) return e < 1; // the start is not on screen: wait a moment, then drop it
          dot.last = from;
        }
        const a = dot.from() ?? dot.last;
        dot.last = a;
        const b = dot.to() ?? dot.end;
        if (!b) return false;
        dot.end = b;
        if (e >= 1) {
          dot.land?.();
          return false;
        }
        const p = curve(a, b, dot.bend, dot.lift, e);
        dot.trail.push(p);
        if (dot.trail.length > 14) dot.trail.shift();
        const [r, g, bl] = dot.colour;
        dot.trail.forEach((t, j) => {
          const f = j / dot.trail.length;
          ctx.fillStyle = `rgba(${r},${g},${bl},${0.45 * f})`;
          ctx.beginPath();
          ctx.arc(t.x, t.y, dot.size * f, 0, Math.PI * 2);
          ctx.fill();
        });
        const glow = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, 10);
        glow.addColorStop(0, `rgba(${r},${g},${bl},0.9)`);
        glow.addColorStop(1, `rgba(${r},${g},${bl},0)`);
        ctx.fillStyle = glow;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 10, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = rgba("o-spark");
        ctx.beginPath();
        ctx.arc(p.x, p.y, dot.size * 0.8, 0, Math.PI * 2);
        ctx.fill();
        return true;
      });
    }
    return this.searching !== null || this.dots.length > 0 || this.rings.length > 0;
  }
}

// --- where dots land and leave from ------------------------------------------------------------

function feedBox(): Box | null {
  return seen(document.querySelector('[data-testid="feed"]'));
}

/** The live Quiff, wherever it is: under the newest answer, in the composer of a new chat, or
 * in flight between the two (there is only ever one). Its body, not its box: the box holds the
 * room every state needs, and the body sits at its bottom. */
export function liveQuiff(): Element | null {
  return document.querySelector('[data-testid="turn-quiff"]');
}

function quiffTarget(): XY | null {
  const element = liveQuiff();
  const canvas = element?.querySelector("canvas") ?? element;
  const box = canvas ? rectBox(canvas.getBoundingClientRect()) : null;
  if (!box) return null;
  // the full Quiff's body is the lower part of its box; aim at its middle
  const full = element instanceof HTMLElement && element.dataset.place === "transcript";
  return { x: (box.left + box.right) / 2, y: full ? box.bottom - (box.bottom - box.top) * 0.33 : (box.top + box.bottom) / 2 };
}

function callElement(callId: string): Element | null {
  const id = CSS.escape(callId);
  return document.querySelector(`[data-call-id="${id}"]`) ?? document.querySelector(`[data-calls~="${id}"]`);
}

/** A tool call's row: its status icon. Scrolled out of view, the edge of the transcript
 * nearest it; not drawn at all (a folded group without it), the Quiff. */
function rowTarget(callId: string): Target {
  return () => {
    const element = callElement(callId);
    const feed = feedBox();
    if (!element || !feed) return quiffTarget();
    const icon = element.matches(".tl") ? element.querySelector(".tic") : null;
    const box = rectBox((icon ?? element).getBoundingClientRect());
    const point = icon
      ? { x: (box.left + box.right) / 2, y: (box.top + box.bottom) / 2 }
      : { x: box.left + 22, y: (box.top + box.bottom) / 2 };
    return clampTo(point, feed, 10);
  };
}

/** Where the newest answer's memories go: the live Quiff (under the answer, whose portrait steps
 * aside for it, or in flight there), or, with no live Quiff on screen, the newest portrait. */
export function avatarElement(): Element | null {
  const live = liveQuiff();
  if (live) return live;
  const all = document.querySelectorAll('[data-testid="feed"] .m.gary .gav:not(.tq-quiet)');
  return all[all.length - 1] ?? null;
}

/** The newest answer's live Quiff (or portrait). Scrolled out of view, the edge of the
 * transcript nearest it; nothing in the transcript yet (or Quiff in flight), the live Quiff. */
function avatarTarget(): XY | null {
  const element = avatarElement();
  const feed = feedBox();
  if (!element || !feed) return quiffTarget();
  if (element.matches('[data-testid="turn-quiff"]')) {
    // in the transcript it can scroll away: the edge nearest it; in flight, where it is
    const point = quiffTarget();
    return point && element.closest('[data-testid="feed"]') ? clampTo(point, feed, 10) : point;
  }
  const box = rectBox(element.getBoundingClientRect());
  return clampTo({ x: (box.left + box.right) / 2, y: (box.top + box.bottom) / 2 }, feed, 10);
}

/** A short glow on whatever the dots land on (the Quiff, a tool row). */
function glow(element: Element | null) {
  if (!element) return;
  element.classList.add("mflow-land");
  const timers = element as unknown as { __mflow?: number };
  window.clearTimeout(timers.__mflow);
  timers.__mflow = window.setTimeout(() => element.classList.remove("mflow-land"), 260);
}

// --- the hook Chat uses ------------------------------------------------------------------------

export interface MemoryFlow {
  /** Every event of a turn, and memory_saved from the session's watch stream. */
  handle: (event: WireEvent) => void;
  card: MemoryFlowCardProps;
  /** About how many tokens recall put into the session (null: the daemon does not say). */
  tokens: number | null;
  fx: FlowFx;
}

/** How long a recall waits for the cloud to load (a new chat's first turn): 70 × 150 ms. */
const RECALL_WAIT_TRIES = 70;
const RECALL_WAIT_MS = 150;

export function useMemoryFlow({
  client,
  bank,
  sessionId,
  memory,
  running,
  enabled,
  storedTokens,
}: {
  client: GaryClient;
  /** The session's agent's bank; null for Gary's own. */
  bank: string | null;
  sessionId: string | null;
  memory: MemoryState | null;
  running: boolean;
  /** Memory is on for this agent. */
  enabled: boolean;
  /** What the daemon counted for the session when it was last read (API 11). */
  storedTokens: number | undefined;
}): MemoryFlow {
  const motion = useMotion();
  // the dots that fly between the cloud and Quiff are one of the big animations
  const flying = useBigMotion();
  const fxRef = useRef<FlowFx | null>(null);
  fxRef.current ??= new FlowFx();
  const fx = fxRef.current;
  fx.motion = flying;

  const { health } = useGary();
  const api = health.api ?? 1;
  // Gary's own bank by name is the graph Home and the Memory page hold already
  const shared = sharedBank(client, bank);
  const ask: GraphAsk = useMemo(() => ({ bank: shared, limit: "all" }), [shared]);
  const [graph, setGraph] = useState<MemoryGraph | null>(null);
  /** The memories this session's flow pointed at (hits, new ones), in the order they came. */
  const [forced, setForced] = useState<FlowMemory[]>([]);
  const [lines, setLines] = useState<{ label: string; items: FlowLine[] }>({ label: "Last recall", items: [] });
  const [phase, setPhase] = useState<Phase>({ kind: "on" });
  /** The memories lit now, by id: their indexes follow whatever scene is drawn. */
  const [lit, setLit] = useState<string[] | null>(null);
  const [liveTokens, setLiveTokens] = useState(0);
  const scene = useMemo(() => flowScene(graph, forced), [graph, forced]);
  const matched = useMemo(() => {
    const indexes = lit && scene ? indexesOf(scene, lit) : [];
    return indexes.length ? new Set(indexes) : null;
  }, [lit, scene]);
  const sceneNow = useRef<Scene | null>(null);
  sceneNow.current = scene;
  const graphNow = useRef<MemoryGraph | null>(null);
  graphNow.current = graph;
  const forcedNow = useRef<FlowMemory[]>(forced);
  forcedNow.current = forced;
  const lastSaves = useRef<number | null>(null);
  const lastSaving = useRef(0);
  const holdTimer = useRef(0);
  const phaseTimer = useRef(0);

  // another bank (or memory turned off): nothing of the old picture is kept
  useEffect(() => {
    setGraph(null);
    setForced([]);
    forcedNow.current = [];
    fx.reset();
  }, [client, bank, enabled, fx]);

  // the cloud: the whole bank, the same graph Home and the Memory page show, after the chat has
  // drawn. What is kept paints at once; Gary is then asked whether it changed (ETag, 304).
  useEffect(() => {
    if (!enabled) return;
    const abort = new AbortController();
    const start = () =>
      loadGraph(client, api, ask, (tagged) => setGraph(tagged.graph), abort.signal).catch(() => {});
    const idle = window.requestIdleCallback
      ? window.requestIdleCallback(() => void start(), { timeout: 1200 })
      : window.setTimeout(() => void start(), 300);
    return () => {
      abort.abort();
      if (window.cancelIdleCallback) window.cancelIdleCallback(idle);
      else window.clearTimeout(idle);
    };
    // a session opened again asks too: a save since then is in the bank now
  }, [client, api, ask, enabled, sessionId]);

  // the lit memories reach the 3D engine (again after the scene changed under them)
  useEffect(() => fx.stage?.setMatched(matched), [fx, matched]);

  const light = useCallback((ids: string[] | null) => {
    window.clearTimeout(holdTimer.current);
    setLit(ids && ids.length ? ids : null);
    if (ids && ids.length) holdTimer.current = window.setTimeout(() => setLit(null), HOLD_MS);
  }, []);

  const show = useCallback((next: Phase, hold = false) => {
    window.clearTimeout(phaseTimer.current);
    setPhase(next);
    if (hold) phaseTimer.current = window.setTimeout(() => setPhase({ kind: "on" }), HOLD_MS);
  }, []);

  // a new session: nothing of the last one flies on
  useEffect(() => {
    fx.reset();
    light(null);
    show({ kind: "on" });
    setLines({ label: "Last recall", items: [] });
    setLiveTokens(0);
    // the picture goes back to the bank's own sample
    setForced([]);
    forcedNow.current = [];
    lastSaves.current = null;
    lastSaving.current = 0;
  }, [sessionId, fx, light, show]);

  useEffect(
    () => () => {
      window.clearTimeout(holdTimer.current);
      window.clearTimeout(phaseTimer.current);
      fx.reset();
    },
    [fx],
  );

  // the session was read again: its count has what came live until now
  useEffect(() => setLiveTokens(0), [storedTokens]);

  // a turn starts with recall, before any event comes
  const wasRunning = useRef(running);
  useEffect(() => {
    if (running && !wasRunning.current && enabled) {
      show({ kind: "searching" });
      fx.search(true);
    }
    if (!running && wasRunning.current) fx.search(false);
    wasRunning.current = running;
  }, [running, enabled, fx, show]);

  /** Make sure the memories are in the cloud (at their place in the whole bank), and give their
   * indexes there. The scene only grows: what is drawn keeps its index. */
  const place = useCallback((memories: FlowMemory[]): number[] => {
    const before = forcedNow.current;
    const have = new Set(before.map((m) => m.id));
    const add = memories.filter((m) => !have.has(m.id) && have.add(m.id));
    const next = add.length ? [...before, ...add] : before;
    if (next !== before) {
      forcedNow.current = next;
      setForced(next);
    }
    // not loaded yet: they are in the picture once it comes, nothing to point at now
    const current = flowScene(graphNow.current, next);
    if (!current) return [];
    sceneNow.current = current;
    return indexesOf(current, memories.map((m) => m.id));
  }, []);

  const landSaved = useCallback(
    (saved: Saved | null) => {
      if (!saved || saved.saves <= (lastSaves.current ?? 0)) return;
      lastSaves.current = saved.saves;
      if (!saved.memories.length) {
        show({ kind: "on" });
        return;
      }
      const drawn = graphNow.current;
      const sameBank = !saved.bank || !drawn || saved.bank === drawn.bank;
      const indexes = sameBank ? place(saved.memories) : [];
      setLines({
        label: "Saved from this turn",
        items: linesOf(saved.memories, "saved"),
      });
      show({ kind: "saved", count: saved.memories.length }, true);
      // once the cloud has the new memories: dots from the answer's Quiff to them, then rings
      window.setTimeout(() => {
        fx.save(avatarTarget, indexes);
        window.setTimeout(() => fx.landed(indexes), fx.flies ? SAVE_FLIGHT_MS : 0);
      }, 60);
    },
    [fx, place, show],
  );

  // the save state: a save starting after a turn, and what a finished one made
  useEffect(() => {
    if (!memory?.enabled) return;
    const saving = memory.saving ?? 0;
    if (lastSaves.current === null) {
      // what was saved, or was being saved, before this window opened the session is not news:
      // a save still going finishes as saves + 1, which must not fly either
      lastSaves.current = (memory.saves ?? 0) + saving;
      lastSaving.current = saving;
      return;
    }
    if (saving > lastSaving.current && !running) {
      // no dots yet: a save may make nothing new, and what it makes is not known until it ends
      show({ kind: "saving" });
    } else if (saving === 0 && lastSaving.current > 0) {
      setPhase((p) => (p.kind === "saving" ? { kind: "on" } : p));
    }
    lastSaving.current = saving;
    landSaved(savedOf(memory));
  }, [memory, running, fx, show, landSaved]);

  const handleNow = useRef<(event: WireEvent, tries?: number) => void>(() => {});
  const handle = useCallback(
    (event: WireEvent, tries = 0) => {
      if (!enabled) return;
      const recall = recallOf(event);
      if (recall) {
        // A new chat's first turn: recall can come before the cloud has loaded. Wait for it a
        // moment, so the dots still fly from the memories that were found.
        if (recall.memories.length && (!sceneNow.current || !fx.stage) && tries < RECALL_WAIT_TRIES) {
          window.setTimeout(() => handleNow.current(event, tries + 1), RECALL_WAIT_MS);
          return;
        }
        fx.search(false);
        show(phaseAfter(recall), true);
        if (recall.tokens) setLiveTokens((n) => n + recall.tokens);
        if (!recall.memories.length) return;
        const drawn = graphNow.current;
        const sameBank = !recall.bank || !drawn || recall.bank === drawn.bank;
        const indexes = sameBank ? place(recall.memories) : [];
        setLines({
          label: recall.source === "auto" ? "Recalled automatically" : "Recalled by memory_recall",
          items: linesOf(recall.memories, "recall"),
        });
        light(sameBank ? recall.memories.map((m) => m.id) : null);
        const to = recall.source === "auto" ? avatarTarget : rowTarget(recall.callId ?? "");
        const onLand =
          recall.source === "auto" ? () => glow(avatarElement()) : () => glow(callElement(recall.callId ?? ""));
        // one frame later, so the cloud has any memory it was missing
        window.setTimeout(() => fx.recall(indexes, to, onLand), 50);
        return;
      }
      switch (event.type) {
        case "tool_started":
          if (event.name === "memory_recall") {
            show({ kind: "searching" });
            fx.search(true);
            return;
          }
          break;
        case "tool_finished":
          if (event.name === "memory_recall") {
            // an error, or a daemon too old to say what it found
            fx.search(false);
            show({ kind: "on" });
            return;
          }
          // the dots fly when the save has made something (memory_saved), not before
          if (event.name === "memory_retain" && !event.is_error) show({ kind: "saving" });
          break;
        case "memory_saved":
          landSaved(savedOf(event));
          return;
        default:
          break;
      }
      // the answer has begun: the automatic recall is over, whether it came or not
      if (["text_delta", "step_usage", "tool_started", "turn_done", "turn_error"].includes(event.type)) {
        setPhase((p) => {
          if (p.kind !== "searching") return p;
          fx.search(false);
          return { kind: "on" };
        });
      }
    },
    [enabled, fx, landSaved, light, place, show],
  );
  handleNow.current = handle;

  return {
    handle,
    tokens: storedTokens === undefined && !liveTokens ? null : (storedTokens ?? 0) + liveTokens,
    fx,
    card: {
      scene,
      loaded: graph !== null,
      bank: graph?.bank ?? bank ?? "",
      phase,
      lines,
      matched,
      flat: () => {
        // without WebGL: the flat map draws an even sample, lit by the same memories
        const small = flowScene(graph, forced, PREVIEW_MAX);
        const indexes = lit && small ? indexesOf(small, lit) : [];
        return { scene: small, matched: indexes.length ? new Set(indexes) : null };
      },
      count: memory?.count ?? null,
      motion,
      onStage: (stage, box) => {
        fx.stage = stage;
        fx.box = box;
        if (stage) stage.setMatched(matched);
      },
    },
  };
}

// --- the card -----------------------------------------------------------------------------------

export interface MemoryFlowCardProps {
  scene: Scene | null;
  loaded: boolean;
  bank: string;
  phase: Phase;
  lines: { label: string; items: FlowLine[] };
  matched: Set<number> | null;
  /** The flat map's own scene and lit memories (an even sample), worked out only when it shows. */
  flat: () => { scene: Scene | null; matched: Set<number> | null };
  count: number | null;
  motion: boolean;
  onStage: (stage: StageLike | null, box: HTMLElement | null) => void;
}

export function MemoryFlowCard({
  flow,
  onOpen,
}: {
  flow: MemoryFlowCardProps;
  onOpen?: () => void;
}) {
  const { scene, loaded, bank, phase, lines, matched, count, motion, onStage } = flow;
  const [failed, setFailed] = useState(false);
  const stamp = useThemeStamp();
  const webgl = useMemo(() => webglWorks(), []);
  const flatNow = !(webgl && !failed);
  const flatPick = flow.flat;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const flat = useMemo(() => (flatNow && scene ? flatPick() : null), [flatNow, scene, matched]);
  let picture = null;
  if (scene && webgl && !failed) {
    picture = (
      <Suspense fallback={null}>
        <MemoryPreview
          key={stamp}
          scene={scene}
          motion={motion}
          onFail={() => setFailed(true)}
          onStage={onStage}
          testId="memory-flow-3d"
        />
      </Suspense>
    );
  } else if (scene) {
    // without WebGL: the flat map, lit the same way; the dots need the 3D cloud's places
    picture = (
      <div className="hm-flat" data-testid="memory-flow-flat" aria-hidden="true">
        <Constellation
          scene={flat?.scene ?? scene}
          selected={-1}
          matched={flat ? flat.matched : matched}
          hidden={NO_HIDDEN}
          onSelect={() => {}}
        />
      </div>
    );
  } else if (loaded) {
    picture = <div className="hm-empty">Nothing remembered yet.</div>;
  }
  return (
    <div {...part("card")} className="card glass mflow" data-testid="memory-card" data-phase={phase.kind}>
      <div className="ch">
        <b>Memory</b>
        <em className={`mono${phaseLive(phase) ? " o" : ""}`} data-testid="memory-flow-state">
          {phaseText(phase, bank)}
        </em>
      </div>
      <div
        className="mflow-pic"
        data-testid="memory-flow-cloud"
        data-nodes={scene?.graph.nodes.length ?? 0}
        data-lit={matched ? [...matched].join(" ") : undefined}
      >
        {picture}
      </div>
      <div className="mflow-hits" data-testid="memory-flow-hits">
        <div className="mflow-lab">{lines.label}</div>
        {lines.items.length === 0 && <div className="mflow-none">Nothing recalled in this session yet.</div>}
        {lines.items.map((line, k) => (
          <div
            className={`mflow-line ${line.kind}`}
            key={`${line.kind}-${line.id}`}
            title={line.text}
            style={{ animationDelay: `${k * 90}ms` }}
            data-testid="memory-flow-line"
            data-id={line.id}
          >
            <i />
            <span>{lineText(line.text)}</span>
          </div>
        ))}
      </div>
      <div className="kv">
        <span>From this session</span>
        <b className="mono">{count ?? "–"}</b>
      </div>
      {onOpen && (
        <div className="acts">
          <button {...part("button")} className="ab" onClick={onOpen} data-testid="open-memory">
            <Icon name="memory" small />
            Show in Memory
          </button>
        </div>
      )}
    </div>
  );
}

/** The canvas the dots fly on: over the whole window, never in the way of a click. */
export function MemoryFlowLayer({ fx }: { fx: FlowFx }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    fx.attach(ref.current);
    return () => fx.attach(null);
  }, [fx]);
  return <canvas ref={ref} className="mflow-fx" data-testid="memory-flow-fx" aria-hidden="true" />;
}
