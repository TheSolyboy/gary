/**
 * The whole bank's memory graph, kept so the Memory page and Home's cloud paint at once
 * (round 4): in memory across route changes (lib/cache.ts) and in IndexedDB per daemon, bank and
 * filter with the ETag Gary gave it, so a cold start paints too and Gary is only asked "has it
 * changed?" (If-None-Match, 304). The 3D positions are kept in IndexedDB by that ETag as well,
 * and worked out in a Web Worker when there are none (22 000 memories take about a second).
 *
 * localStorage is never used for this: the graph is MBs.
 */

import { type GaryClient, type GraphEdge, type Memory, type MemoryGraph, GRAPH_ALL_API } from "./api";
import { cacheKey, onCacheClear, peek, put, update } from "./cache";
import { compactGraph, expandGraph } from "./graphShape";
import { LAYOUT_VERSION, sameLinks } from "./clusters";
import { knownLayout, rememberLayout, sameGraph } from "./graph";
import { layout3d } from "./graph3d";
import { placeOf } from "./place";

/** A graph answer and the ETag it came with. */
export interface TaggedGraph {
  graph: MemoryGraph;
  etag: string | null;
}

/** What a memory picture asks for. `limit` "all" is the whole bank. */
export interface GraphAsk {
  bank: string | null;
  type?: string | null;
  session?: string | null;
  limit: number | "all";
}

/** The most a daemon before API 13 sends in one answer. */
export const OLD_GRAPH_LIMIT = 5000;
/** What the Memory page says when that older daemon leaves memories out. */
export const GRAPH_ALL_API_NOTE = "This Gary sends the newest 5,000. Update it to see every memory.";
/** Graphs kept in memory at once (a whole bank is tens of MB as objects). */
const HOT = 4;

export { compactGraph, expandGraph } from "./graphShape";

// --- where it is kept: IndexedDB, or what a test hands in ----------------------------------

/** The two stores graphs and layouts are kept in. */
export type ShelfName = "graphs" | "layouts";

/** A key-value store by name (IndexedDB in the app, a Map in the tests). */
export interface Shelf {
  get(store: ShelfName, key: string): Promise<unknown>;
  put(store: ShelfName, key: string, value: unknown): Promise<void>;
  keys(store: ShelfName): Promise<string[]>;
  remove(store: ShelfName, key: string): Promise<void>;
  clear(): Promise<void>;
}

/** Kept per store, the newest. */
const KEEP = 6;

function request<T>(req: IDBRequest<T>): Promise<T | undefined> {
  return new Promise((resolve) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => resolve(undefined);
  });
}

function indexedShelf(): Shelf | null {
  if (typeof indexedDB === "undefined") return null;
  let opening: Promise<IDBDatabase | null> | null = null;
  const open = () =>
    (opening ??= new Promise((resolve) => {
      try {
        const req = indexedDB.open("gary-cache", 1);
        req.onupgradeneeded = () => {
          req.result.createObjectStore("graphs");
          req.result.createObjectStore("layouts");
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => resolve(null);
        req.onblocked = () => resolve(null);
      } catch {
        resolve(null);
      }
    }));
  const run = async <T,>(
    store: ShelfName,
    mode: IDBTransactionMode,
    act: (s: IDBObjectStore) => IDBRequest<T>,
  ): Promise<T | undefined> => {
    const base = await open();
    if (!base) return undefined;
    try {
      return await request(act(base.transaction(store, mode).objectStore(store)));
    } catch {
      return undefined; // full, blocked or gone: memory is enough
    }
  };
  return {
    get: (store, key) => run(store, "readonly", (s) => s.get(key)),
    put: async (store, key, value) => void (await run(store, "readwrite", (s) => s.put(value, key))),
    keys: async (store) => ((await run(store, "readonly", (s) => s.getAllKeys())) ?? []) as string[],
    remove: async (store, key) => void (await run(store, "readwrite", (s) => s.delete(key))),
    clear: async () => {
      await run("graphs", "readwrite", (s) => s.clear());
      await run("layouts", "readwrite", (s) => s.clear());
    },
  };
}

let shelf: Shelf | null = indexedShelf();

/** Where graphs are kept across starts (tests hand in their own; null keeps nothing). */
export function setGraphShelf(next: Shelf | null) {
  shelf = next;
}

async function keep(store: ShelfName, key: string, value: { at: number }) {
  const into = shelf;
  if (!into) return;
  await into.put(store, key, value);
  // only the newest few: each is MBs
  const keys = await into.keys(store);
  if (keys.length <= KEEP) return;
  const ages = await Promise.all(
    keys.map(async (k) => [k, ((await into.get(store, k)) as { at?: number } | undefined)?.at ?? 0] as const),
  );
  ages.sort((a, b) => a[1] - b[1]);
  for (const [k] of ages.slice(0, ages.length - KEEP)) await into.remove(store, k);
}

/** Forget every graph and layout kept (disconnect, another daemon, web sign-out). */
export async function clearGraphs() {
  await shelf?.clear();
}
onCacheClear(() => void clearGraphs());

// --- the layout --------------------------------------------------------------------------------

let worker: Worker | null | undefined;
let asked = 0;
const waiting = new Map<number, (points: Float32Array | null) => void>();

function layoutWorker(): Worker | null {
  if (worker !== undefined) return worker;
  try {
    worker =
      typeof Worker === "undefined"
        ? null
        : new Worker(new URL("./layout.worker.ts", import.meta.url), { type: "module" });
  } catch {
    worker = null;
  }
  worker?.addEventListener("message", (event: MessageEvent<{ id: number; points: Float32Array }>) => {
    waiting.get(event.data.id)?.(event.data.points);
    waiting.delete(event.data.id);
  });
  worker?.addEventListener("error", () => {
    // the worker could not start (an odd webview): lay out here from now on
    worker = null;
    for (const done of waiting.values()) done(null);
    waiting.clear();
  });
  return worker;
}

/** The 3D positions of `count` memories with these links, from a Web Worker (or right here
 * where there is none). */
export function layoutOffThread(count: number, edges: readonly GraphEdge[]): Promise<Float32Array> {
  const clean = edges.filter(([a, b]) => a !== b && a >= 0 && b >= 0 && a < count && b < count);
  const helper = layoutWorker();
  if (!helper) return Promise.resolve(layout3d(count, clean));
  return new Promise((resolve) => {
    const id = ++asked;
    waiting.set(id, (points) =>
      resolve(points && points.length === count * 3 ? points : layout3d(count, clean)),
    );
    helper.postMessage({ id, count, edges: clean });
  });
}

/**
 * Make sure `tagged` has its 3D positions before a picture asks: known already, kept for this
 * ETag, or worked out off the main thread (then kept). Returns how it got them.
 */
export async function prepareLayout(
  client: { base: string },
  tagged: TaggedGraph,
): Promise<"known" | "kept" | "worked"> {
  const { graph, etag } = tagged;
  const count = graph.nodes.length;
  if (knownLayout(graph.edges)?.length === count * 3) return "known";
  const key = etag ? `${client.base}|${etag}|${count}|v${LAYOUT_VERSION}` : null;
  if (key && shelf) {
    const kept = (await shelf.get("layouts", key)) as { points?: Float32Array } | undefined;
    if (kept?.points && kept.points.length === count * 3) {
      rememberLayout(graph.edges, kept.points);
      return "kept";
    }
  }
  const started = performance.now();
  const points = await layoutOffThread(count, graph.edges);
  rememberLayout(graph.edges, points);
  measure("gary:layout", started, count);
  if (key) void keep("layouts", key, { points, at: Date.now() } as { at: number });
  return "worked";
}

/** A timing the end-to-end tests and the F meter can read (performance.getEntriesByName). */
function measure(name: string, start: number, count: number) {
  try {
    performance.measure(name, { start, end: performance.now(), detail: { count } });
  } catch {
    // an old webview without measure options
  }
}

// --- the graph ---------------------------------------------------------------------------------

/** The name of a graph in the caches. */
export function graphName(ask: GraphAsk): string {
  return `memory:graph:${ask.bank ?? ""}:${ask.type ?? "all"}:${ask.session ?? ""}:${ask.limit}`;
}

function remember(name: string, tagged: TaggedGraph) {
  put(name, tagged, { group: "graph", max: HOT });
}

/** Only what memory holds for `ask` (no IndexedDB), for a first render. */
export function hotGraph(client: { base: string }, ask: GraphAsk): TaggedGraph | null {
  return peek<TaggedGraph>(cacheKey(client, graphName(ask))) ?? null;
}

/** What is kept for `ask`, from memory or else IndexedDB, or null. */
export async function keptGraph(
  client: { base: string },
  ask: GraphAsk,
): Promise<TaggedGraph | null> {
  const name = cacheKey(client, graphName(ask));
  const hot = peek<TaggedGraph>(name);
  if (hot) return hot;
  const cold = (await shelf?.get("graphs", name)) as
    | { text: string; etag: string | null }
    | undefined;
  if (!cold) return null;
  try {
    const started = performance.now();
    const tagged = { graph: expandGraph(JSON.parse(cold.text)), etag: cold.etag };
    measure("gary:graph-read", started, tagged.graph.nodes.length);
    // another picture of the same bank may have put it in memory meanwhile
    const meanwhile = peek<TaggedGraph>(name);
    if (meanwhile) return meanwhile;
    remember(name, tagged);
    return tagged;
  } catch {
    return null;
  }
}

/**
 * Ask Gary for `ask`'s graph, sending the ETag of what is kept. Returns the new graph, or null
 * when nothing changed (304, or the same picture: the kept one stays). A daemon before API 13
 * gets the old question (the newest 5000 at most, the full shape, no ETag).
 */
export async function fetchGraph(
  client: GaryClient,
  api: number,
  ask: GraphAsk,
  kept: TaggedGraph | null,
  signal?: AbortSignal,
): Promise<TaggedGraph | null> {
  const name = cacheKey(client, graphName(ask));
  if (api < GRAPH_ALL_API) {
    const limit = ask.limit === "all" ? OLD_GRAPH_LIMIT : ask.limit;
    const graph = await client.memoryGraph(
      { bank: ask.bank, type: ask.type, session: ask.session, limit },
      true,
      signal,
    );
    if (kept && sameGraph(kept.graph, graph)) return null;
    const tagged = { graph, etag: null };
    remember(name, tagged);
    return tagged;
  }
  const answer = await client.memoryGraphTagged(
    { bank: ask.bank, type: ask.type, session: ask.session, limit: ask.limit },
    kept?.etag ?? null,
    signal,
  );
  if (answer.text === null) return null;
  const stored = { text: answer.text, etag: answer.etag, at: Date.now() };
  const graph = expandGraph(JSON.parse(answer.text));
  if (kept && sameGraph(kept.graph, graph)) {
    // the same picture under a new tag (Gary restarted, a change came and went): keep the one
    // on screen, its layout and its camera
    remember(name, { graph: kept.graph, etag: answer.etag });
    void keep("graphs", name, stored);
    return null;
  }
  const tagged = { graph, etag: answer.etag };
  remember(name, tagged);
  void keep("graphs", name, stored);
  return tagged;
}

/**
 * The whole flow a picture runs: what is kept (memory, then IndexedDB) is shown as soon as its
 * layout is ready, then Gary is asked whether it changed and a new answer replaces it. `show`
 * gets `fresh` false for what was kept. A failed refresh throws (the caller keeps what it
 * shows).
 */
export async function loadGraph(
  client: GaryClient,
  api: number,
  ask: GraphAsk,
  show: (tagged: TaggedGraph, fresh: boolean) => void,
  signal: AbortSignal,
): Promise<void> {
  const kept = await keptGraph(client, ask);
  if (signal.aborted) return;
  if (kept) {
    await prepareLayout(client, kept);
    if (signal.aborted) return;
    show(kept, false);
  }
  const fresh = await fetchGraph(client, api, ask, kept, signal);
  if (signal.aborted || !fresh) return;
  await prepareLayout(client, fresh);
  if (!signal.aborted) show(fresh, true);
}

/** `graph` without memory `id`: the links to it go, the rest keep their indexes in order. The
 * 3D positions known for it are carried over, so the picture does not move. */
export function withoutMemory(graph: MemoryGraph, id: string): MemoryGraph {
  const at = graph.nodes.findIndex((node) => node.id === id);
  if (at < 0) return graph;
  const shift = (i: number) => (i > at ? i - 1 : i);
  const edges = graph.edges
    .filter(([a, b]) => a !== at && b !== at)
    .map(([a, b, weight, bits]) => [shift(a), shift(b), weight, bits] as GraphEdge);
  const deep = knownLayout(graph.edges);
  if (deep && deep.length === graph.nodes.length * 3) {
    const next = new Float32Array(deep.length - 3);
    next.set(deep.subarray(0, at * 3));
    next.set(deep.subarray(at * 3 + 3), at * 3);
    rememberLayout(edges, next);
  }
  return {
    ...graph,
    total: Math.max(0, graph.total - 1),
    nodes: graph.nodes.filter((_, i) => i !== at),
    edges,
  };
}

/**
 * After an edit or a delete made in this app: every kept graph of the daemon gets the change,
 * in memory and in IndexedDB, so no picture shows the old wording, even after a restart. The
 * ETags stay: Gary dropped its own kept answer, so the next ask gets the real new one.
 */
export async function changeKept(
  client: { base: string },
  edited: Memory | null,
  deleted: string | null,
): Promise<void> {
  const prefix = cacheKey(client, "memory:graph:");
  const change = (graph: MemoryGraph): MemoryGraph | null => {
    if (deleted) {
      return graph.nodes.some((node) => node.id === deleted) ? withoutMemory(graph, deleted) : null;
    }
    if (!edited || !graph.nodes.some((node) => node.id === edited.id)) return null;
    return {
      ...graph,
      nodes: graph.nodes.map((node) =>
        node.id === edited.id ? { ...node, ...edited, links: node.links } : node,
      ),
    };
  };
  update<TaggedGraph | MemoryGraph>(prefix, (data) => {
    if ("graph" in data) {
      const next = change(data.graph);
      return next ? { graph: next, etag: data.etag } : data;
    }
    return change(data) ?? data; // the chat card's small pictures
  });
  const into = shelf;
  if (!into) return;
  for (const key of await into.keys("graphs")) {
    if (!key.startsWith(prefix)) continue;
    const cold = (await into.get("graphs", key)) as
      | { text: string; etag: string | null; at: number }
      | undefined;
    if (!cold) continue;
    try {
      const next = change(expandGraph(JSON.parse(cold.text)));
      if (next) await into.put("graphs", key, { ...cold, text: compactGraph(next) });
    } catch {
      await into.remove("graphs", key);
    }
  }
}

/** The most memories the flat map draws in a small picture (Home's card and the chat's Memory
 * card without WebGL: an even sample, see sampleGraph). In 3D they draw the whole bank. */
export const PREVIEW_MAX = 2500;

const samples = new WeakMap<MemoryGraph, MemoryGraph>();
/** Which memory of the whole graph each sampled one is (a sample's index -> the graph's). */
const pickedOf = new WeakMap<MemoryGraph, Int32Array>();
/** The last sample with kept memories per graph and size (the chat card asks for the same one on
 * every render and every event). */
const keptSamples = new WeakMap<MemoryGraph, Map<number, { key: string; sample: MemoryGraph }>>();

/**
 * At most `max` memories of `graph`, spread evenly over it (every k-th), with the links between
 * them and their places from the whole bank's layout: the flat map of a small picture keeps the
 * bank's shape without laying out 22 000 memories on the main thread. The same graph gives the
 * same sample; with `max` Infinity it is the graph itself.
 *
 * `keep` (the chat's Memory card) adds memories the picture must hold whatever the sample
 * picked: the turn's recall hits and new memories. An id the graph has comes with its links to
 * what is drawn and its place in the whole bank's layout; a memory the graph does not have yet
 * (saved after it was read: pass the memory itself) comes without links, at `placeOf(id)`. They
 * go after the even sample in `keep`'s order, so a longer `keep` only adds memories at the end
 * and nothing drawn moves. Without anything to add it is the plain sample, the same object.
 */
export function sampleGraph(
  graph: MemoryGraph,
  max: number,
  keep: readonly (string | Memory)[] = [],
): MemoryGraph {
  const base = evenSample(graph, max);
  if (!keep.length) return base;
  const drawn = new Set(base.nodes.map((node) => node.id));
  let whole: Map<string, number> | null = null;
  const add: (number | Memory)[] = [];
  const ids: string[] = [];
  for (const entry of keep) {
    const id = typeof entry === "string" ? entry : entry.id;
    if (drawn.has(id)) continue;
    whole ??= new Map(graph.nodes.map((node, i) => [node.id, i]));
    const at = whole.get(id);
    if (at === undefined && typeof entry === "string") continue; // not in the bank as read
    drawn.add(id);
    ids.push(id);
    add.push(at ?? (entry as Memory));
  }
  if (!add.length) return base;
  const count = graph.nodes.length;
  const size = base.nodes.length;
  /** The kept sample's places: the sample's, then each added memory's (once both are known). */
  const placesOf = (edges: readonly GraphEdge[]) => {
    const deep = knownLayout(graph.edges);
    const shallow = knownLayout(base.edges);
    if (!deep || deep.length !== count * 3 || !shallow || shallow.length !== size * 3) return;
    const points = new Float32Array((size + add.length) * 3);
    points.set(shallow);
    add.forEach((entry, k) =>
      points.set(
        typeof entry === "number" ? deep.subarray(entry * 3, entry * 3 + 3) : placeOf(entry.id),
        (size + k) * 3,
      ),
    );
    rememberLayout(edges, points);
  };
  const key = ids.join("\n");
  let bySize = keptSamples.get(graph);
  if (!bySize) keptSamples.set(graph, (bySize = new Map()));
  const last = bySize.get(max);
  if (last?.key === key) {
    if (!knownLayout(last.sample.edges)) placesOf(last.sample.edges);
    return last.sample;
  }

  const where = new Int32Array(count).fill(-1);
  const picked = pickedOf.get(base);
  base.nodes.forEach((_, i) => (where[picked ? picked[i] : i] = i));
  const fresh = new Uint8Array(count);
  add.forEach((entry, k) => {
    if (typeof entry === "number") {
      where[entry] = size + k;
      fresh[entry] = 1;
    }
  });
  const edges: GraphEdge[] = [...base.edges];
  for (const [a, b, weight, bits] of graph.edges) {
    if (!fresh[a] && !fresh[b]) continue; // between sampled memories: already in the sample
    const x = where[a] ?? -1;
    const y = where[b] ?? -1;
    if (x >= 0 && y >= 0 && x !== y) edges.push([x, y, weight, bits]);
  }
  // only link-less memories added (saved after the graph was read): the links are the sample's
  if (edges.length === base.edges.length) sameLinks(base.edges, edges);
  placesOf(edges);
  const sample: MemoryGraph = {
    ...base,
    nodes: [...base.nodes, ...add.map((entry) => (typeof entry === "number" ? graph.nodes[entry] : entry))],
    edges,
  };
  bySize.set(max, { key, sample });
  return sample;
}

/** The plain even sample (memoised per graph). */
function evenSample(graph: MemoryGraph, max: number): MemoryGraph {
  const count = graph.nodes.length;
  if (count <= max) return graph;
  const known = samples.get(graph);
  if (known) {
    // made before the whole layout was known (it is now): give the sample its places too
    const deep = knownLayout(graph.edges);
    const picked = pickedOf.get(known);
    if (deep && deep.length === count * 3 && picked && !knownLayout(known.edges)) {
      rememberLayout(known.edges, pointsOf(deep, picked));
    }
    return known;
  }
  const step = count / max;
  const picked = new Int32Array(max);
  for (let k = 0; k < max; k++) picked[k] = Math.floor(k * step);
  const where = new Int32Array(count).fill(-1);
  picked.forEach((from, to) => (where[from] = to));
  const edges: GraphEdge[] = [];
  for (const [a, b, weight, bits] of graph.edges) {
    const x = where[a] ?? -1;
    const y = where[b] ?? -1;
    if (x >= 0 && y >= 0) edges.push([x, y, weight, bits]);
  }
  const deep = knownLayout(graph.edges);
  if (deep && deep.length === count * 3) rememberLayout(edges, pointsOf(deep, picked));
  const sample = { ...graph, nodes: Array.from(picked, (i) => graph.nodes[i]), edges };
  samples.set(graph, sample);
  pickedOf.set(sample, picked);
  return sample;
}

function pointsOf(deep: Float32Array, picked: Int32Array): Float32Array {
  const points = new Float32Array(picked.length * 3);
  picked.forEach((from, to) => points.set(deep.subarray(from * 3, from * 3 + 3), to * 3));
  return points;
}
