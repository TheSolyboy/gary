import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GaryClient, type Fetch, type MemoryGraph } from "./api";
import { invalidate, setCacheStorage } from "./cache";
import { knownLayout } from "./graph";
import { placeOf } from "./place";
import {
  OLD_GRAPH_LIMIT,
  changeKept,
  compactGraph,
  expandGraph,
  graphName,
  hotGraph,
  loadGraph,
  prepareLayout,
  sampleGraph,
  setGraphShelf,
  withoutMemory,
  type Shelf,
  type ShelfName,
  type TaggedGraph,
} from "./graphStore";

/** IndexedDB's stand-in: two maps. */
function mapShelf(): Shelf & { stores: Record<ShelfName, Map<string, unknown>> } {
  const stores = { graphs: new Map<string, unknown>(), layouts: new Map<string, unknown>() };
  return {
    stores,
    get: async (store, key) => stores[store].get(key),
    put: async (store, key, value) => void stores[store].set(key, value),
    keys: async (store) => [...stores[store].keys()],
    remove: async (store, key) => void stores[store].delete(key),
    clear: async () => {
      stores.graphs.clear();
      stores.layouts.clear();
    },
  };
}

const COMPACT = {
  bank: "gary",
  total: 3,
  shape: "compact",
  fields: ["id", "fact_type", "saved", "text", "semantic", "temporal", "entity", "causal"],
  nodes: [
    ["a", "world", 1795860000, "Ola keeps his bike in Bergen", 1, 0, 1, 0],
    ["b", "observation", null, "Ola likes bikes", 1, 0, 0, 0],
    ["c", "experience", 1795860100, "Gary fixed the build", 0, 0, 1, 0],
  ],
  edges: [
    [0, 1, 0.5, 1],
    [0, 2, 0.3, 4],
  ],
};

/** A new copy of the compact answer, as JSON.parse makes one (layouts are kept by the link
 * list itself). */
const fresh = () => JSON.parse(JSON.stringify(COMPACT)) as typeof COMPACT;

/** A Gary that answers the graph with an ETag and 304, counting what it sends. */
function gary(options: { api?: number; base?: string } = {}) {
  let etag = '"v1-compact"';
  let body = JSON.stringify(COMPACT);
  const asked: { url: string; tag: string | null; status: number }[] = [];
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const tag = (init?.headers as Record<string, string> | undefined)?.["If-None-Match"] ?? null;
    if (!url.includes("shape=compact")) {
      // an older Gary: the full shape, no tag
      asked.push({ url, tag, status: 200 });
      return new Response(JSON.stringify(expandGraph(fresh())), { status: 200 });
    }
    const status = tag === etag ? 304 : 200;
    asked.push({ url, tag, status });
    return new Response(status === 304 ? null : body, { status, headers: { etag } });
  });
  const client = new GaryClient({ url: options.base ?? "127.0.0.1:7517", token: "t" }, fetch as Fetch);
  return {
    client,
    asked,
    change(next: typeof COMPACT, tag: string) {
      body = JSON.stringify(next);
      etag = tag;
    },
  };
}

const ALL = { bank: null, limit: "all" as const };

async function run(client: GaryClient, api = 13) {
  const shown: { tagged: TaggedGraph; fresh: boolean }[] = [];
  await loadGraph(client, api, ALL, (tagged, fresh) => shown.push({ tagged, fresh }), new AbortController().signal);
  return shown;
}

/** What memory holds goes (a restart of the app), IndexedDB stays. */
function restart(client: GaryClient) {
  invalidate(`${client.base}|memory:graph:`, { refetch: false });
}

let shelf: ReturnType<typeof mapShelf>;
beforeEach(() => {
  setCacheStorage(null);
  invalidate("", { refetch: false }); // nothing in memory from the test before
  shelf = mapShelf();
  setGraphShelf(shelf);
});
afterEach(() => setGraphShelf(null));

describe("expandGraph / compactGraph", () => {
  it("turns the compact rows into memories and back", () => {
    const graph = expandGraph(fresh());
    expect(graph.nodes).toHaveLength(3);
    expect(graph.nodes[0]).toMatchObject({
      id: "a",
      fact_type: "world",
      text: "Ola keeps his bike in Bergen",
      short: true,
      links: { semantic: 1, temporal: 0, entity: 1, causal: 0 },
    });
    expect(graph.nodes[0].mentioned_at).toBe(new Date(1795860000 * 1000).toISOString());
    expect(graph.nodes[1].date).toBeNull();
    expect(JSON.parse(compactGraph(graph))).toEqual(fresh());
  });
  it("leaves a full answer as it is", () => {
    const full = expandGraph(fresh());
    expect(expandGraph(full)).toBe(full);
  });
});

describe("loadGraph", () => {
  it("asks for every memory, keeps it, and paints the next start from IndexedDB with a 304", async () => {
    const { client, asked } = gary();
    const first = await run(client);
    expect(first.map((s) => s.fresh)).toEqual([true]);
    expect(first[0].tagged.graph.nodes).toHaveLength(3);
    expect(asked[0].url).toContain("limit=all");
    expect(asked[0].tag).toBeNull();
    expect(hotGraph(client, ALL)?.etag).toBe('"v1-compact"');
    // kept in IndexedDB, as the text Gary sent, with its tag; the layout by that tag
    await vi.waitFor(() => expect(shelf.stores.layouts.size).toBe(1));
    const kept = shelf.stores.graphs.get(`${client.base}|${graphName(ALL)}`) as { etag: string };
    expect(kept.etag).toBe('"v1-compact"');

    restart(client);
    expect(hotGraph(client, ALL)).toBeNull();
    const second = await run(client);
    // painted from what was kept, Gary said nothing changed, nothing else is shown
    expect(second.map((s) => s.fresh)).toEqual([false]);
    expect(asked[1]).toMatchObject({ tag: '"v1-compact"', status: 304 });
    expect(knownLayout(second[0].tagged.graph.edges)).toHaveLength(9);
  });

  it("shows what was kept first, then Gary's changed answer", async () => {
    const { client, change } = gary();
    await run(client);
    change({ ...fresh(), total: 4, nodes: [...fresh().nodes, ["d", "world", 1, "New", 0, 0, 0, 0]] }, '"v2-compact"');
    const shown = await run(client);
    expect(shown.map((s) => [s.fresh, s.tagged.graph.nodes.length])).toEqual([
      [false, 3],
      [true, 4],
    ]);
    expect(hotGraph(client, ALL)?.etag).toBe('"v2-compact"');
  });

  it("asks an older Gary the old question: the newest 5000, no tag", async () => {
    const { client, asked } = gary();
    const shown = await run(client, 12);
    expect(shown).toHaveLength(1);
    expect(asked[0].url).toContain(`limit=${OLD_GRAPH_LIMIT}`);
    expect(asked[0].url).not.toContain("shape=compact");
    expect(asked[0].tag).toBeNull();
    expect(shelf.stores.graphs.size).toBe(0);
  });

  it("keeps each daemon's graphs apart", async () => {
    const one = gary({ base: "127.0.0.1:7517" });
    const two = gary({ base: "127.0.0.1:7518" });
    await run(one.client);
    expect(hotGraph(two.client, ALL)).toBeNull();
    await run(two.client);
    expect(shelf.stores.graphs.size).toBe(2);
  });

  it("keeps the kept picture when the refresh fails", async () => {
    const { client } = gary();
    await run(client);
    const broken = new GaryClient({ url: "127.0.0.1:7517", token: "t" }, (async () => {
      throw new Error("down");
    }) as unknown as Fetch);
    const shown: TaggedGraph[] = [];
    await expect(
      loadGraph(broken, 13, ALL, (tagged) => shown.push(tagged), new AbortController().signal),
    ).rejects.toThrow();
    expect(shown).toHaveLength(1);
  });
});

describe("layouts", () => {
  it("are worked out once and then known, or read back by tag", async () => {
    const tagged = { graph: expandGraph(fresh()), etag: '"x"' };
    const client = { base: "http://g" };
    expect(await prepareLayout(client, tagged)).toBe("worked");
    expect(await prepareLayout(client, tagged)).toBe("known");
    await vi.waitFor(() => expect(shelf.stores.layouts.size).toBe(1));
    // the same answer parsed again (a new start): read back, not worked out
    expect(await prepareLayout(client, { graph: expandGraph(fresh()), etag: '"x"' })).toBe("kept");
  });
});

describe("changes made here", () => {
  it("withoutMemory drops one memory, renumbers the links and carries the layout over", async () => {
    const graph = expandGraph(fresh());
    await prepareLayout({ base: "http://g" }, { graph, etag: null });
    const before = knownLayout(graph.edges)!;
    const after = withoutMemory(graph, "b");
    expect(after.nodes.map((n) => n.id)).toEqual(["a", "c"]);
    expect(after.edges).toEqual([[0, 1, 0.3, 4]]);
    expect(after.total).toBe(2);
    expect([...knownLayout(after.edges)!]).toEqual([...before.slice(0, 3), ...before.slice(6, 9)]);
  });

  it("an edit or a delete reaches every kept graph, in memory and in IndexedDB", async () => {
    const { client } = gary();
    await run(client);
    const name = `${client.base}|${graphName(ALL)}`;
    const edited = { ...expandGraph(fresh()).nodes[0], text: "Ola keeps his bike in Oslo", short: false };
    await changeKept(client, edited, null);
    expect(hotGraph(client, ALL)?.graph.nodes[0].text).toBe("Ola keeps his bike in Oslo");
    const cold = (shelf.stores.graphs.get(name) as { text: string }).text;
    expect((expandGraph(JSON.parse(cold)) as MemoryGraph).nodes[0].text).toBe("Ola keeps his bike in Oslo");
    // the tag stays: Gary dropped its own copy, so the next ask brings the real answer
    expect(hotGraph(client, ALL)?.etag).toBe('"v1-compact"');

    await changeKept(client, null, "c");
    expect(hotGraph(client, ALL)?.graph.nodes.map((n) => n.id)).toEqual(["a", "b"]);
    const colder = (shelf.stores.graphs.get(name) as { text: string }).text;
    expect(expandGraph(JSON.parse(colder)).nodes).toHaveLength(2);
  });
});

describe("sampleGraph", () => {
  it("keeps an even share of the memories, their links and their places", async () => {
    const nodes = Array.from({ length: 10 }, (_, i) => ["m" + i, "world", null, "x", 0, 0, 0, 0]);
    const edges = [
      [0, 2, 1, 1],
      [2, 4, 1, 1],
      [1, 3, 1, 1],
    ];
    const graph = expandGraph({ ...fresh(), total: 10, nodes, edges });
    await prepareLayout({ base: "http://g" }, { graph, etag: null });
    const sample = sampleGraph(graph, 5);
    expect(sample.nodes.map((n) => n.id)).toEqual(["m0", "m2", "m4", "m6", "m8"]);
    expect(sample.edges).toEqual([
      [0, 1, 1, 1],
      [1, 2, 1, 1],
    ]);
    const all = knownLayout(graph.edges)!;
    expect([...knownLayout(sample.edges)!.slice(3, 6)]).toEqual([...all.slice(6, 9)]);
    expect(sampleGraph(graph, 5)).toBe(sample);
    expect(sampleGraph(graph, 50)).toBe(graph);
  });

  /** A bank of 20 memories in two linked runs, laid out like the whole bank is. */
  async function bank20() {
    const nodes = Array.from({ length: 20 }, (_, i) => ["k" + i, "world", null, "x" + i, 0, 0, 0, 0]);
    const edges = [
      [1, 3, 0.9, 1],
      [3, 0, 0.5, 1],
      [5, 7, 0.4, 2],
      [1, 5, 0.3, 1],
      [11, 13, 0.2, 1],
    ];
    const graph = expandGraph({ ...fresh(), total: 20, nodes, edges });
    await prepareLayout({ base: "http://g" }, { graph, etag: null });
    return graph;
  }

  it("keeps forced memories at the end, with their links and their places in the whole bank", async () => {
    const graph = await bank20();
    const plain = sampleGraph(graph, 5); // k0 k4 k8 k12 k16
    expect(plain.nodes.map((n) => n.id)).toEqual(["k0", "k4", "k8", "k12", "k16"]);
    const kept = sampleGraph(graph, 5, ["k3", "k4", "k1", "nope"]);
    // the sample as it was, then the kept ones it lacked, in the order asked; unknown ids skipped
    expect(kept.nodes.map((n) => n.id)).toEqual(["k0", "k4", "k8", "k12", "k16", "k3", "k1"]);
    // their links to what is drawn (k3-k0, k1-k3); k1-k5 has no end drawn
    expect(kept.edges).toEqual(
      expect.arrayContaining([
        [6, 5, 0.9, 1],
        [5, 0, 0.5, 1],
      ]),
    );
    expect(kept.edges).toHaveLength(plain.edges.length + 2);
    const all = knownLayout(graph.edges)!;
    const places = knownLayout(kept.edges)!;
    expect(places).toHaveLength(7 * 3);
    // the sample keeps its places, and each kept memory sits where the whole bank has it
    expect([...places.slice(0, 15)]).toEqual([...knownLayout(plain.edges)!]);
    expect([...places.slice(15, 18)]).toEqual([...all.slice(3 * 3, 3 * 3 + 3)]);
    expect([...places.slice(18, 21)]).toEqual([...all.slice(1 * 3, 1 * 3 + 3)]);
  });

  it("only adds: a longer keep list keeps every index, and the same list is the same sample", async () => {
    const graph = await bank20();
    const first = sampleGraph(graph, 5, ["k3"]);
    expect(sampleGraph(graph, 5, ["k3"])).toBe(first);
    const more = sampleGraph(graph, 5, ["k3", "k9"]);
    expect(more.nodes.slice(0, first.nodes.length)).toEqual(first.nodes);
    expect(more.nodes.at(-1)?.id).toBe("k9");
    // memories the sample already has add nothing: Home's sample itself
    expect(sampleGraph(graph, 5, ["k0", "k8"])).toBe(sampleGraph(graph, 5));
  });

  it("leaves plain calls as they were: the same sample, before and after kept ones", async () => {
    const graph = await bank20();
    const plain = sampleGraph(graph, 5);
    sampleGraph(graph, 5, ["k3"]);
    expect(sampleGraph(graph, 5)).toBe(plain);
    expect(sampleGraph(graph, 5, [])).toBe(plain);
    expect(plain.nodes).toHaveLength(5);
  });

  it("adds a memory the graph does not have yet without links, at its own spot", async () => {
    const graph = await bank20();
    const saved = { ...graph.nodes[0], id: "new-1", text: "just saved" };
    const kept = sampleGraph(graph, 5, ["k3", saved]);
    expect(kept.nodes.map((n) => n.id).slice(-2)).toEqual(["k3", "new-1"]);
    expect(kept.edges.some(([a, b]) => a === 6 || b === 6)).toBe(false);
    expect([...knownLayout(kept.edges)!.slice(18, 21)]).toEqual([...new Float32Array(placeOf("new-1"))]);
    // a small bank (all of it drawn) takes it too
    const small = expandGraph(fresh());
    await prepareLayout({ base: "http://g" }, { graph: small, etag: null });
    expect(sampleGraph(small, 5, [saved]).nodes.map((n) => n.id)).toEqual(["a", "b", "c", "new-1"]);
  });

  it("gives a sample made before the whole layout was known its places once it is", async () => {
    const nodes = Array.from({ length: 10 }, (_, i) => ["late" + i, "world", null, "x", 0, 0, 0, 0]);
    const graph = expandGraph({ ...fresh(), total: 10, nodes, edges: [[0, 2, 1, 1]] });
    const early = sampleGraph(graph, 5);
    expect(knownLayout(early.edges)).toBeUndefined();
    await prepareLayout({ base: "http://g" }, { graph, etag: null });
    expect(sampleGraph(graph, 5)).toBe(early);
    expect([...knownLayout(early.edges)!.slice(3, 6)]).toEqual([...knownLayout(graph.edges)!.slice(6, 9)]);
  });
});
