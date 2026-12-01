/**
 * Memory flow in the chat: which memories a turn recalled or saved, and the plain geometry the
 * flying dots use. Everything here comes from real events (`memory_recalled`, `tool_finished` of
 * memory_recall, the session's save state, `memory_saved` on the watch stream); nothing is made
 * up. The drawing itself is in components/MemoryFlow.tsx.
 */

import type { Memory, MemoryGraph, MemoryState, WireEvent } from "./api";
import { constellation, type Constellation, type Point } from "./graph";
import { sampleGraph } from "./graphStore";
import { hash01, placeOf } from "./place";

export { hash01, placeOf } from "./place";

/** From this API level the events carry the memories themselves (ids, text, bank). */
export const MEMORY_FLOW_API = 11;

/** One memory as the events give it. */
export interface FlowMemory {
  id: string;
  text: string;
  kind: string | null;
  when: string | null;
}

/** What one recall found: from automatic recall or from a memory_recall call. */
export interface Recall {
  source: "auto" | "tool";
  /** The tool call, for a memory_recall. */
  callId?: string;
  bank: string;
  memories: FlowMemory[];
  /** About how many tokens it added to the context. */
  tokens: number;
  /** ok, timeout, down or error (automatic recall); ok for a tool call that answered. */
  outcome: string;
  /** How many memories it found (a daemon before API 11 says only this). */
  results: number;
  /** The recall gate's score, when it was asked (API 16); outcome is "skipped" when it said no. */
  score?: number | null;
}

function memoriesOf(raw: unknown): FlowMemory[] {
  if (!Array.isArray(raw)) return [];
  const out: FlowMemory[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const m = item as Record<string, unknown>;
    if (typeof m.id !== "string" || !m.id) continue;
    out.push({
      id: m.id,
      text: String(m.text ?? ""),
      kind: typeof m.kind === "string" ? m.kind : null,
      when: typeof m.when === "string" ? m.when : null,
    });
  }
  return out;
}

/** The recall in an event, or null when the event is not one (or comes from a daemon too old
 * to say which memories it found: then there is nothing to point at). */
export function recallOf(event: WireEvent): Recall | null {
  if (event.type === "memory_recalled") {
    return {
      source: "auto",
      bank: String(event.bank ?? ""),
      memories: memoriesOf(event.memories),
      tokens: Number(event.tokens ?? 0) || 0,
      outcome: event.skipped ? "skipped" : String(event.outcome ?? "ok"),
      results: Number(event.results ?? 0) || 0,
      score: typeof event.score === "number" ? event.score : null,
    };
  }
  if (event.type === "tool_finished" && event.name === "memory_recall" && !event.is_error) {
    const memory = event.memory as Record<string, unknown> | undefined | null;
    if (!memory || typeof memory !== "object") return null;
    return {
      source: "tool",
      callId: String(event.id ?? ""),
      bank: String(memory.bank ?? ""),
      memories: memoriesOf(memory.memories),
      tokens: Number(memory.tokens ?? 0) || 0,
      outcome: "ok",
      results: memoriesOf(memory.memories).length,
    };
  }
  return null;
}

/** What a finished save made, from the save state or a `memory_saved` event. */
export interface Saved {
  /** Which save this is (they are counted per session), so one is never shown twice. */
  saves: number;
  bank: string;
  memories: FlowMemory[];
}

export function savedOf(source: MemoryState | WireEvent | null | undefined): Saved | null {
  if (!source) return null;
  const record = source as Record<string, unknown>;
  const saves = Number(record.saves ?? 0);
  if (!saves) return null;
  const raw = "type" in record && record.type === "memory_saved" ? record.memories : record.saved;
  return { saves, bank: String(record.bank ?? ""), memories: memoriesOf(raw) };
}

/** What the Memory card's header says. */
export type Phase =
  | { kind: "on" }
  | { kind: "searching" }
  | { kind: "hits"; count: number }
  | { kind: "none" }
  | { kind: "failed"; outcome: string }
  | { kind: "skipped"; score: number | null }
  | { kind: "saving" }
  | { kind: "saved"; count: number };

export function phaseText(phase: Phase, bank: string): string {
  switch (phase.kind) {
    case "searching":
      return "searching…";
    case "hits":
      return phase.count === 1 ? "1 hit" : `${phase.count} hits`;
    case "none":
      return "no hits";
    case "failed":
      return phase.outcome === "timeout" ? "too late" : phase.outcome === "down" ? "not running" : "failed";
    case "skipped":
      return phase.score === null ? "Skipped" : `Skipped · ${phase.score.toFixed(2)}`;
    case "saving":
      return "saving…";
    case "saved":
      return phase.count === 1 ? "saved 1" : `saved ${phase.count}`;
    default:
      return bank ? `on · ${bank}` : "on";
  }
}

/** Whether the header is lit (something is happening now). */
export function phaseLive(phase: Phase): boolean {
  return phase.kind === "searching" || phase.kind === "saving" || phase.kind === "hits";
}

/** The phase a recall leaves the card in. */
export function phaseAfter(recall: Recall): Phase {
  if (recall.outcome === "skipped") return { kind: "skipped", score: recall.score ?? null };
  if (recall.outcome !== "ok") return { kind: "failed", outcome: recall.outcome };
  const count = recall.memories.length || recall.results;
  return count ? { kind: "hits", count } : { kind: "none" };
}

// --- the cloud: hits that are not in the drawn graph ---------------------------------------------

/** A memory from an event as a graph node (no links: the events do not carry them). */
export function asNode(memory: FlowMemory): Memory {
  return {
    id: memory.id,
    text: memory.text,
    fact_type: memory.kind,
    date: memory.when,
    mentioned_at: memory.when,
    occurred_start: null,
    entities: [],
    tags: [],
    proof_count: null,
    context: null,
    document_id: null,
  };
}

/**
 * The scene with `extra` memories added at the end, for hits the drawn graph did not have and
 * memories a save just made. Every memory already there keeps its index and its place, so the
 * cloud never jumps; the new ones have no links. Returns the same scene when nothing is new.
 */
export function withMemories(scene: Constellation, extra: FlowMemory[]): Constellation {
  const fresh: FlowMemory[] = [];
  const seen = new Set<string>();
  for (const memory of extra) {
    if (scene.index.has(memory.id) || seen.has(memory.id)) continue;
    seen.add(memory.id);
    fresh.push(memory);
  }
  if (!fresh.length) return scene;
  const base = scene.points3;
  const count = scene.graph.nodes.length;
  const points3 = new Float32Array((count + fresh.length) * 3);
  points3.set(base);
  fresh.forEach((memory, k) => points3.set(placeOf(memory.id), (count + k) * 3));
  // the flat map: around the middle of the drawn memories, by id too
  let cx = 0;
  let cy = 0;
  let spread = 1;
  let flat: Point[] | null = null;
  const flatPoints = (): Point[] => {
    if (flat) return flat;
    const old = scene.points;
    if (old.length) {
      cx = old.reduce((sum, [x]) => sum + x, 0) / old.length;
      cy = old.reduce((sum, [, y]) => sum + y, 0) / old.length;
      spread = Math.max(1, ...old.map(([x, y]) => Math.hypot(x - cx, y - cy))) * 0.6;
    }
    flat = [
      ...old,
      ...fresh.map((memory): Point => {
        const angle = hash01(memory.id, 4) * Math.PI * 2;
        const r = spread * (0.2 + 0.6 * hash01(memory.id, 5));
        return [cx + r * Math.cos(angle), cy + r * Math.sin(angle)];
      }),
    ];
    return flat;
  };
  const nodes = [...scene.graph.nodes, ...fresh.map(asNode)];
  const index = new Map(scene.index);
  fresh.forEach((memory, k) => index.set(memory.id, count + k));
  const low = Math.min(...scene.share, 0);
  return {
    graph: { ...scene.graph, nodes },
    get points() {
      return flatPoints();
    },
    points3,
    counts: [...scene.counts, ...fresh.map(() => 0)],
    share: [...scene.share, ...fresh.map(() => low)],
    density: scene.density,
    index,
    neighbours: [...scene.neighbours, ...fresh.map(() => [])],
  };
}

/** The scene for a graph answer, or null when it is empty. */
export function sceneOf(graph: { nodes: Memory[] } | null): Constellation | null {
  return graph && graph.nodes.length ? constellation(graph as Parameters<typeof constellation>[0]) : null;
}

/**
 * The scene of a small picture of the whole bank, Home's card and the chat's Memory card alike:
 * every memory in the whole bank's layout (the Memory page's own scene object; the 3D engine's
 * preview mode draws it as a scaled-down Memory page), plus every memory the chat's flow has
 * pointed at (`forced`: recall hits and new memories, in the order they came) that the graph
 * lacks, at `placeOf` (saved after the graph was read). `max` (the flat map, without WebGL) draws
 * an even sample instead, with the forced memories kept in it at their whole-bank places. A longer
 * `forced` only adds memories at the end, so nothing drawn moves or gets another index.
 */
export function flowScene(
  graph: MemoryGraph | null,
  forced: readonly FlowMemory[],
  max = Infinity,
): Constellation | null {
  if (!graph) return null;
  const sample = sampleGraph(graph, max, forced.map(asNode));
  return sample.nodes.length ? constellation(sample) : null;
}

/** The node indexes of `ids` in the scene (ids it does not have are left out). */
export function indexesOf(scene: Constellation, ids: string[]): number[] {
  const out: number[] = [];
  for (const id of ids) {
    const index = scene.index.get(id);
    if (index !== undefined && !out.includes(index)) out.push(index);
  }
  return out;
}

// --- the card's list ----------------------------------------------------------------------------

export interface FlowLine {
  id: string;
  text: string;
  /** recall: a memory brought into the turn; saved: one the turn made. */
  kind: "recall" | "saved";
}

/** At most this many lines under the cloud. */
export const LINES = 4;

/** One line of memory text: its first sentence or clause, without the date Hindsight appends. */
export function lineText(text: string): string {
  const first = text.split(" | ")[0].trim();
  return first.replace(/\s+/g, " ");
}

/** How much of a line the card has room for: lines that begin the same look the same. */
const LINE_KEY = 30;

/** The card's lines for some memories: at most LINES, and memories that begin with the same
 * words (a fact and the observation made from it, say) only once, since the card would show
 * them as the same line. */
export function linesOf(memories: FlowMemory[], kind: FlowLine["kind"]): FlowLine[] {
  const seen = new Set<string>();
  const out: FlowLine[] = [];
  for (const memory of memories) {
    const text = lineText(memory.text);
    const same = text.toLowerCase().slice(0, LINE_KEY);
    if (!text || seen.has(same)) continue;
    seen.add(same);
    out.push({ id: memory.id, text: memory.text, kind });
    if (out.length === LINES) break;
  }
  return out;
}

// --- the dots -----------------------------------------------------------------------------------

export interface XY {
  x: number;
  y: number;
}

/** At most this many dots fly at once, whatever happens. */
export const MAX_DOTS = 72;
/** Dots per memory that lands, and how many memories get dots (the rest only light up). */
export const DOTS_PER_HIT = 4;
export const HITS_WITH_DOTS = 8;
/** Green dots per save. */
export const SAVE_DOTS = 14;

export function ease(t: number): number {
  const x = Math.min(Math.max(t, 0), 1);
  return x < 0.5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2;
}

/** A point on the curved path from `a` to `b`: a quadratic curve through a control point
 * `bend` to the side and `lift` above the higher end. */
export function curve(a: XY, b: XY, bend: number, lift: number, t: number): XY {
  const k = ease(t);
  const cx = (a.x + b.x) / 2 + bend;
  const cy = Math.min(a.y, b.y) + lift;
  const u = 1 - k;
  return { x: u * u * a.x + 2 * u * k * cx + k * k * b.x, y: u * u * a.y + 2 * u * k * cy + k * k * b.y };
}

export interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export function inside(point: XY, box: Box): boolean {
  return point.x >= box.left && point.x <= box.right && point.y >= box.top && point.y <= box.bottom;
}

/** The point, or the nearest point on the box's edge when it lies outside (a tool row that
 * scrolled out of the transcript: the dots land on the transcript's edge nearest it). */
export function clampTo(point: XY, box: Box, margin = 0): XY {
  return {
    x: Math.min(Math.max(point.x, box.left + margin), box.right - margin),
    y: Math.min(Math.max(point.y, box.top + margin), box.bottom - margin),
  };
}

/** The overlap of two boxes, or null. */
export function overlap(a: Box, b: Box): Box | null {
  const box = {
    left: Math.max(a.left, b.left),
    top: Math.max(a.top, b.top),
    right: Math.min(a.right, b.right),
    bottom: Math.min(a.bottom, b.bottom),
  };
  return box.right > box.left && box.bottom > box.top ? box : null;
}
