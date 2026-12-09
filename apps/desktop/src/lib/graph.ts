/**
 * The maths behind the Memory screen's constellation, the same as the terminal's
 * (gary/cli/constellation.py and memview.py): where each memory goes, which links are drawn,
 * how big and bright each dot is, and the camera. Nothing here touches the DOM.
 */

import type { GraphEdge, LinkType, Memory, MemoryGraph } from "./api";
import { LINK_TYPES } from "./api";
import { backbone, clusterLayout } from "./clusters";
import { layout3d } from "./graph3d";
import { DEFAULT_THEME, activeTheme, colour, keptColour, mixRgb, rgbOf } from "./theme";

export type Point = [number, number];


export const LINK_BITS: Record<LinkType, number> = {
  semantic: 1,
  temporal: 2,
  entity: 4,
  causal: 8,
};

export function linkTypesOf(bits: number): LinkType[] {
  return LINK_TYPES.filter((type) => bits & LINK_BITS[type]);
}

function bitsOf(mask: number): number {
  let count = 0;
  for (let m = mask; m; m &= m - 1) count++;
  return count;
}

/** How strongly a pair is linked: the weight, and more for each way they are linked. */
export function strength(edge: GraphEdge): number {
  return edge[2] + 0.25 * bitsOf(edge[3]);
}

export function degrees(count: number, edges: readonly GraphEdge[]): number[] {
  const out = new Array<number>(count).fill(0);
  for (const [a, b] of edges) {
    out[a]++;
    out[b]++;
  }
  return out;
}

/**
 * The indexes of each memory's `perNode` strongest links, without duplicates, sorted: the
 * backbone the layout is built from (links to memories that share most neighbours first), so
 * the lines drawn are the threads that hold each group together, not random cross-links.
 */
export function strongest(count: number, edges: readonly GraphEdge[], perNode: number): number[] {
  // the Memory page, Home's card and the chat card draw the same bank: pick once per link list
  const key = `${count}|${perNode}`;
  let known = picked.get(edges);
  if (!known) picked.set(edges, (known = new Map()));
  let links = known.get(key);
  if (!links) known.set(key, (links = backbone(count, edges, perNode)));
  return [...links];
}

const picked = new WeakMap<readonly GraphEdge[], Map<string, number[]>>();

/**
 * Positions for `count` memories inside the unit circle, centred on (0, 0): related memories in
 * lumps with threads between them (`clusterLayout` in two dimensions, the same as the 3D view).
 * The same bank always gets the same picture.
 */
export function layout(count: number, edges: readonly GraphEdge[], iterations?: number): Point[] {
  if (count === 0) return [];
  if (count === 1) return [[0, 0]];
  const { pos } = clusterLayout(count, edges, 2, iterations);
  const points: Point[] = [];
  for (let i = 0; i < count; i++) points.push([pos[i * 3], pos[i * 3 + 1]]);
  return normalise(points);
}

/** Centred on the middle of the cloud, the farthest memory at radius 1. */
export function normalise(points: Point[]): Point[] {
  if (!points.length) return [];
  const cx = points.reduce((sum, p) => sum + p[0], 0) / points.length;
  const cy = points.reduce((sum, p) => sum + p[1], 0) / points.length;
  const far = Math.max(...points.map(([x, y]) => Math.hypot(x - cx, y - cy))) || 1;
  return points.map(([x, y]) => [(x - cx) / far, (y - cy) / far]);
}

// --- looks: the same scale as gary/cli/memdraw.py ---------------------------------------------

export type RGB = [number, number, number];

export function mix(a: RGB, b: RGB, t: number): RGB {
  const k = Math.min(Math.max(t, 0), 1);
  return [
    Math.round(a[0] + (b[0] - a[0]) * k),
    Math.round(a[1] + (b[1] - a[1]) * k),
    Math.round(a[2] + (b[2] - a[2]) * k),
  ];
}

/** The dimmed dot colour, then --o, then --o2, as a memory gets more linked (the theme's). */
export function dotColour(share: number): RGB {
  const s = Math.min(Math.max(share, 0), 1);
  if (s < 0.6) return mix(mix(colour("o-dot"), colour("bg"), 0.3), colour("o"), s / 0.6);
  return mix(colour("o"), colour("o2"), (s - 0.6) / 0.4);
}

// --- colour by type, faded by age ----------------------------------------------------------------

/** The hue of each kind of memory. Gary's orange is his own experience; the rest step away
 * from it. The hues are the same in every theme (lib/theme.ts KEPT: on a light ground they are
 * only made darker until they read). Anything else the engine returns is drawn in the theme's
 * muted text colour. */
export function typeColours(night = false): Record<string, RGB> {
  const of = night ? keptColour : colour;
  return {
    experience: of("mem-exp"), // #f2902b, Gary's own orange
    world: of("mem-world"), // warm sand, #e8cfa0
    observation: of("mem-obs"), // soft teal, #5fbfae
  };
}
export function unknownColour(): RGB {
  return colour("mut");
}
export const TYPE_ORDER = ["experience", "world", "observation"] as const;

/** `night`: for the 3D picture, which has a dark ground of its own in every theme. */
export function typeColour(type: string | null | undefined, night = false): RGB {
  if (type === "experience" || type === "world" || type === "observation") return typeColours(night)[type];
  return night && activeTheme().theme.scheme === "light" ? rgbOf(DEFAULT_THEME.colors.muted) : unknownColour();
}

// How recall weighs a memory's age: the same curve as the reranker's default in
// memory/gary_memory/engine/search/reranking.py (compute_recency_decay, "linear"): 1.0 when new,
// straight down to a floor of 0.1 at RECENCY_WINDOW_DAYS. Keep these in step with
// DEFAULT_RECENCY_DECAY_LINEAR_WINDOW_DAYS in memory/gary_memory/config.py.
export const RECENCY_WINDOW_DAYS = 365;
export const RECENCY_FLOOR = 0.1;
/** A memory with no date counts as halfway, as the reranker's neutral value. */
export const RECENCY_UNKNOWN = 0.5;

/** 1.0 for a memory saved now, down to 0.1 after a year; `saved` in ms since 1970. */
export function freshness(saved: number | null, now = Date.now()): number {
  if (saved === null || Number.isNaN(saved)) return RECENCY_UNKNOWN;
  const days = (now - saved) / 86_400_000;
  return Math.max(RECENCY_FLOOR, Math.min(1, 1 - days / RECENCY_WINDOW_DAYS));
}

// how much colour the oldest memories keep: about a quarter of the saturation and a bit over
// half the brightness, so they read as dim grey-brown but stay visible on the dark glass
export const OLD_SATURATION = 0.25;
export const OLD_BRIGHTNESS = 0.55;

function toHsv([r, g, b]: RGB): [number, number, number] {
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const d = max - min;
  let h = 0;
  if (d) {
    if (max === r) h = ((g - b) / d) % 6;
    else if (max === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    h *= 60;
    if (h < 0) h += 360;
  }
  return [h, max ? d / max : 0, max / 255];
}

function fromHsv(h: number, s: number, v: number): RGB {
  const c = v * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = v - c;
  const [r, g, b] =
    h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x] : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  return [Math.round((r + m) * 255), Math.round((g + m) * 255), Math.round((b + m) * 255)];
}

/**
 * A memory's colour: the hue says its type, how much colour it has left says its age. Fresh
 * (1.0) is the type's full colour; at the reranker's floor (0.1) it keeps OLD_SATURATION of
 * its saturation and OLD_BRIGHTNESS of its brightness. On a light ground an old memory fades
 * towards the ground instead (darker would make it stand out more). `night`: for the 3D
 * picture, which has a dark ground of its own.
 */
export function memoryColour(type: string | null | undefined, fresh: number, night = false): RGB {
  const t = Math.min(Math.max((fresh - RECENCY_FLOOR) / (1 - RECENCY_FLOOR), 0), 1);
  const [h, s, v] = toHsv(typeColour(type, night));
  const keepS = OLD_SATURATION + (1 - OLD_SATURATION) * t;
  const keepV = OLD_BRIGHTNESS + (1 - OLD_BRIGHTNESS) * t;
  if (!night && activeTheme().theme.scheme === "light") {
    return mixRgb(fromHsv(h, s * keepS, v), colour("bg"), (1 - t) * 0.5);
  }
  return fromHsv(h, s * keepS, v * keepV);
}

/** The CSS colour of a memory, for legends and lists. */
export function memoryCss(type: string | null | undefined, fresh = 1): string {
  const [r, g, b] = memoryColour(type, fresh);
  return `rgb(${r}, ${g}, ${b})`;
}

/** A memory's dot in CSS pixels: bigger with more links, smaller in a crowded cloud. */
export function dotRadius(share: number, density: number, zoom = 1): number {
  // most memories small, the most linked about five times as wide (see nodeSize in graph3d.ts)
  const t = Math.min(Math.max(share, 0), 1) ** 2;
  const size = (1.6 + 7 * Math.pow(t, 1.3)) * (0.72 + 0.28 * density);
  return size * Math.pow(Math.min(Math.max(zoom, 1), 4), 0.35);
}

/** How crowded the cloud is: 1 up to 250 memories, less above. */
export function densityOf(count: number): number {
  return Math.min(1, Math.sqrt(250 / Math.max(count, 1)));
}

/** Links per memory that are drawn: fewer when there are many memories, more when zoomed in. */
export function linksPerMemory(count: number, zoom: number): number {
  return (count <= 300 ? 3 : count <= 600 ? 2 : 1) + (zoom >= 2 ? 1 : 0);
}

export function linkCount(memory: Memory): number {
  const links = memory.links;
  if (!links) return 0;
  return LINK_TYPES.reduce((sum, type) => sum + (links[type] ?? 0), 0);
}

/** 0 to 1 per memory: how linked it is among the loaded ones (square root, like the CLI). */
export function shares(counts: number[]): number[] {
  if (!counts.length) return [];
  const low = Math.min(...counts);
  const span = Math.max(Math.max(...counts) - low, 1);
  return counts.map((c) => Math.sqrt((c - low) / span));
}

// --- camera -------------------------------------------------------------------------------------

export const ZOOM_MIN = 0.4;
export const ZOOM_MAX = 16;
const FIT = 0.9;
const STRETCH = 1.3;

export interface Camera {
  x: number;
  y: number;
  zoom: number;
}

/** Pixels per world unit across and down, for a canvas of `width` x `height`. */
export function scales(camera: Camera, width: number, height: number): Point {
  const s = (Math.min(width, height) / 2) * FIT * camera.zoom;
  return [s * Math.min(Math.max(width / Math.max(height, 1), 1), STRETCH), s];
}

export function toScreen(camera: Camera, point: Point, width: number, height: number): Point {
  const [sx, sy] = scales(camera, width, height);
  return [width / 2 + (point[0] - camera.x) * sx, height / 2 + (point[1] - camera.y) * sy];
}

export function toWorld(camera: Camera, point: Point, width: number, height: number): Point {
  const [sx, sy] = scales(camera, width, height);
  return [camera.x + (point[0] - width / 2) / sx, camera.y + (point[1] - height / 2) / sy];
}

/** Zoom by `factor`, keeping the world point under `at` (screen pixels) where it is. */
export function zoomAt(
  camera: Camera,
  factor: number,
  at: Point,
  width: number,
  height: number,
): Camera {
  const before = toWorld(camera, at, width, height);
  const next = { ...camera, zoom: Math.min(Math.max(camera.zoom * factor, ZOOM_MIN), ZOOM_MAX) };
  const after = toWorld(next, at, width, height);
  return { ...next, x: next.x + before[0] - after[0], y: next.y + before[1] - after[1] };
}

/** Move the picture by this many pixels: the world under the canvas moves the other way. */
export function pan(
  camera: Camera,
  dxPixels: number,
  dyPixels: number,
  width: number,
  height: number,
): Camera {
  const [sx, sy] = scales(camera, width, height);
  return { ...camera, x: camera.x - dxPixels / sx, y: camera.y - dyPixels / sy };
}

/** The camera that centres `point` at the given zoom. */
export function focus(point: Point, zoom: number): Camera {
  return { x: point[0], y: point[1], zoom };
}

/** A step of an animation from `a` to `b`, `t` from 0 to 1, zoom moved on a log scale. */
export function between(a: Camera, b: Camera, t: number): Camera {
  const k = 1 - Math.pow(1 - Math.min(Math.max(t, 0), 1), 3);
  return {
    x: a.x + (b.x - a.x) * k,
    y: a.y + (b.y - a.y) * k,
    zoom: Math.exp(Math.log(a.zoom) + (Math.log(b.zoom) - Math.log(a.zoom)) * k),
  };
}

/** The index of the point closest to `target`, within `within` pixels, or -1. */
export function closest(points: readonly Point[], target: Point, within: number): number {
  let best = -1;
  let bestD = within * within;
  points.forEach((p, index) => {
    const d = (p[0] - target[0]) ** 2 + (p[1] - target[1]) ** 2;
    if (d <= bestD) {
      best = index;
      bestD = d;
    }
  });
  return best;
}

// --- the scene the canvas draws -----------------------------------------------------------------

export interface Constellation {
  graph: MemoryGraph;
  /** The flat layout (the 2D map), worked out when first read. */
  readonly points: Point[];
  /** The 3D layout as x, y, z triples inside the unit ball, worked out when first read. */
  readonly points3: Float32Array;
  counts: number[];
  share: number[];
  density: number;
  /** Memory index by id. */
  index: Map<string, number>;
  /** For each memory, its neighbours with the link's bits and weight. */
  neighbours: { other: number; bits: number; weight: number }[][];
}

/** Layouts already worked out, by the graph's link list: the same answer (a cached graph, or
 * one with an edited memory merged in) never runs the layout twice. */
const layouts = new WeakMap<readonly GraphEdge[], { flat?: Point[]; deep?: Float32Array }>();

/** The 3D positions worked out elsewhere (a Web Worker, or kept in IndexedDB) for a graph with
 * this link list, so its constellation never lays it out again. */
export function rememberLayout(edges: readonly GraphEdge[], deep: Float32Array) {
  const saved = layouts.get(edges) ?? {};
  saved.deep = deep;
  layouts.set(edges, saved);
}

/** The 3D positions already known for this link list, if any. */
export function knownLayout(edges: readonly GraphEdge[]): Float32Array | undefined {
  return layouts.get(edges)?.deep;
}

/**
 * Whether two answers of /v1/memory/graph hold the same picture: the same memories (id,
 * wording, type, dates, links) and the same links. A refresh that brings nothing new then keeps
 * the graph already shown, its layout and its camera.
 */
export function sameGraph(a: MemoryGraph | null, b: MemoryGraph | null): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  if (a.total !== b.total || a.nodes.length !== b.nodes.length || a.edges.length !== b.edges.length) return false;
  for (let i = 0; i < a.nodes.length; i++) {
    const x = a.nodes[i];
    const y = b.nodes[i];
    if (
      x.id !== y.id ||
      x.text !== y.text ||
      x.fact_type !== y.fact_type ||
      x.mentioned_at !== y.mentioned_at ||
      x.date !== y.date ||
      linkCount(x) !== linkCount(y)
    )
      return false;
  }
  for (let i = 0; i < a.edges.length; i++) {
    const x = a.edges[i];
    const y = b.edges[i];
    if (x.length !== y.length) return false;
    for (let k = 0; k < x.length; k++) if (x[k] !== y[k]) return false;
  }
  return true;
}

/** Scenes already made, by graph answer: going back to a picture (a kept graph) reuses its
 * scene, and with it the link scores the 3D view draws by (clusters.ts keeps them by the link
 * list), instead of working them out again for 22 000 memories. */
const scenes = new WeakMap<MemoryGraph, Constellation>();

export function constellation(graph: MemoryGraph): Constellation {
  const known = scenes.get(graph);
  if (known) return known;
  const made = makeConstellation(graph);
  scenes.set(graph, made);
  return made;
}

function makeConstellation(graph: MemoryGraph): Constellation {
  const count = graph.nodes.length;
  const valid = ([a, b]: GraphEdge) => a !== b && a >= 0 && b >= 0 && a < count && b < count;
  // the same list when nothing is dropped, so everything kept by the link list stays found
  const edges = graph.edges.every(valid) ? graph.edges : graph.edges.filter(valid);
  const counts = graph.nodes.map(linkCount);
  const neighbours: Constellation["neighbours"] = Array.from({ length: count }, () => []);
  for (const [a, b, weight, bits] of edges) {
    neighbours[a].push({ other: b, bits, weight });
    neighbours[b].push({ other: a, bits, weight });
  }
  // The layouts are worked out the first time a view asks for them: the 3D view never needs
  // the flat one, and the flat one never needs 3D. They are kept with the graph's link list.
  let saved = layouts.get(graph.edges);
  if (!saved) layouts.set(graph.edges, (saved = {}));
  const keep = saved;
  return {
    graph: { ...graph, edges },
    get points() {
      keep.flat ??= layout(count, edges);
      return keep.flat;
    },
    get points3() {
      keep.deep ??= layout3d(count, edges);
      return keep.deep;
    },
    counts,
    share: shares(counts),
    density: densityOf(count),
    index: new Map(graph.nodes.map((node, i) => [node.id, i])),
    neighbours,
  };
}

/** A memory's links grouped by type, strongest first, for the detail panel. */
export function linksByType(scene: Constellation, index: number): Record<LinkType, number[]> {
  const out = Object.fromEntries(LINK_TYPES.map((type) => [type, [] as number[]])) as Record<
    LinkType,
    number[]
  >;
  const mine = [...(scene.neighbours[index] ?? [])].sort((a, b) => b.weight - a.weight);
  for (const link of mine) {
    for (const type of linkTypesOf(link.bits)) out[type].push(link.other);
  }
  return out;
}
