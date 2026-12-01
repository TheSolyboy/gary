import { describe, expect, it } from "vitest";
import type { MemoryGraph } from "./api";
import { constellation, rememberLayout } from "./graph";
import { linkScores } from "./clusters";
import { PREVIEW_MAX, sampleGraph } from "./graphStore";
import {
  clampTo,
  curve,
  flowScene,
  indexesOf,
  lineText,
  linesOf,
  overlap,
  phaseAfter,
  phaseText,
  placeOf,
  recallOf,
  savedOf,
  withMemories,
} from "./memoryFlow";

const node = (id: string, text = id) => ({
  id,
  text,
  fact_type: "world",
  date: null,
  mentioned_at: null,
  occurred_start: null,
  entities: [],
  tags: [],
  proof_count: null,
  context: null,
  document_id: null,
  links: { semantic: 1, temporal: 0, entity: 0, causal: 0 },
});

const graph: MemoryGraph = {
  bank: "gary",
  total: 3,
  nodes: [node("a"), node("b"), node("c")],
  edges: [
    [0, 1, 0.8, 1],
    [1, 2, 0.5, 1],
  ],
};

describe("recallOf", () => {
  it("reads the automatic recall with its memories", () => {
    const recall = recallOf({
      seq: 3,
      type: "memory_recalled",
      ms: 420,
      results: 2,
      outcome: "ok",
      bank: "gary",
      ids: ["b", "x"],
      memories: [
        { id: "b", text: "Benny runs on Anthropic", kind: "world", when: "2026-11-20" },
        { id: "x", text: "Not in the cloud", kind: "experience", when: null },
        { text: "no id, so nothing to point at" },
      ],
      tokens: 61,
    });
    expect(recall).toMatchObject({ source: "auto", bank: "gary", tokens: 61, outcome: "ok" });
    expect(recall?.memories.map((m) => m.id)).toEqual(["b", "x"]);
  });

  it("reads a memory_recall call's memories, and nothing from other tools", () => {
    const tool = recallOf({
      seq: 9,
      type: "tool_finished",
      id: "t1",
      name: "memory_recall",
      is_error: false,
      seconds: 1.2,
      preview: "- a",
      memory: { bank: "gary", ids: ["a"], memories: [{ id: "a", text: "A", kind: "world", when: null }], tokens: 7 },
    });
    expect(tool).toMatchObject({ source: "tool", callId: "t1", tokens: 7 });
    expect(recallOf({ seq: 1, type: "tool_finished", id: "t2", name: "terminal", is_error: false })).toBeNull();
    // an older daemon says nothing about what it found
    expect(recallOf({ seq: 1, type: "tool_finished", id: "t3", name: "memory_recall", is_error: false })).toBeNull();
    const old = recallOf({ seq: 1, type: "memory_recalled", ms: 3, results: 4, outcome: "ok" });
    expect(old?.memories).toEqual([]);
    // it still says how many it found; there is just nothing to fly from
    expect(phaseText(phaseAfter(old!), "gary")).toBe("4 hits");
  });

  it("says no hits, or how recall failed, without dots", () => {
    expect(phaseText(phaseAfter({ source: "auto", bank: "", memories: [], tokens: 0, outcome: "ok", results: 0 }), "")).toBe("no hits");
    expect(phaseText(phaseAfter({ source: "auto", bank: "", memories: [], tokens: 0, outcome: "timeout", results: 0 }), "")).toBe(
      "too late",
    );
    expect(phaseText({ kind: "hits", count: 4 }, "gary")).toBe("4 hits");
    expect(phaseText({ kind: "on" }, "gary")).toBe("on · gary");
    expect(phaseText({ kind: "searching" }, "gary")).toBe("searching…");
  });
});

describe("savedOf", () => {
  it("reads the save state and the watch event alike", () => {
    const memory = { id: "n1", text: "New fact", kind: "world", when: null };
    expect(savedOf({ enabled: true, saving: 0, saves: 2, bank: "gary", saved: [memory] })).toEqual({
      saves: 2,
      bank: "gary",
      memories: [memory],
    });
    expect(savedOf({ seq: 4, type: "memory_saved", saves: 3, bank: "gary", memories: [memory] })?.saves).toBe(3);
    expect(savedOf({ enabled: true, saving: 1 })).toBeNull();
  });
});

describe("withMemories", () => {
  it("adds missing memories at the end without moving the others", () => {
    const scene = constellation(graph);
    const before = scene.points3.slice();
    const grown = withMemories(scene, [
      { id: "b", text: "B", kind: "world", when: null },
      { id: "z", text: "Z", kind: "world", when: null },
      { id: "z", text: "Z again", kind: "world", when: null },
    ]);
    expect(grown.graph.nodes.map((n) => n.id)).toEqual(["a", "b", "c", "z"]);
    expect(Array.from(grown.points3.slice(0, 9))).toEqual(Array.from(before));
    expect(Array.from(grown.points3.slice(9))).toEqual(placeOf("z").map((v) => Math.fround(v)));
    expect(grown.index.get("z")).toBe(3);
    expect(grown.neighbours[3]).toEqual([]);
    expect(grown.points).toHaveLength(4);
    expect(indexesOf(grown, ["z", "a", "missing"])).toEqual([3, 0]);
  });

  it("gives the same scene back when every memory is there", () => {
    const scene = constellation(graph);
    expect(withMemories(scene, [{ id: "a", text: "A", kind: null, when: null }])).toBe(scene);
  });

  it("places a memory by its id, inside the cloud", () => {
    const [x, y, z] = placeOf("abc");
    expect(placeOf("abc")).toEqual([x, y, z]);
    expect(Math.hypot(x, y, z)).toBeLessThanOrEqual(0.81);
    expect(placeOf("abd")).not.toEqual([x, y, z]);
  });
});

describe("the dots' geometry", () => {
  it("starts at one end and lands on the other", () => {
    const a = { x: 10, y: 200 };
    const b = { x: 300, y: 40 };
    expect(curve(a, b, 50, -100, 0)).toEqual(a);
    expect(curve(a, b, 50, -100, 1)).toEqual(b);
    const mid = curve(a, b, 0, -100, 0.5);
    expect(mid.y).toBeLessThan(120); // it arcs above the straight line
  });

  it("keeps a landing spot on screen: the transcript's edge nearest a row that scrolled away", () => {
    const feed = { left: 100, top: 50, right: 700, bottom: 650 };
    expect(clampTo({ x: 130, y: -400 }, feed, 10)).toEqual({ x: 130, y: 60 });
    expect(clampTo({ x: 300, y: 300 }, feed)).toEqual({ x: 300, y: 300 });
    expect(overlap(feed, { left: 0, top: 0, right: 120, bottom: 60 })).toEqual({ left: 100, top: 50, right: 120, bottom: 60 });
    expect(overlap(feed, { left: 800, top: 0, right: 900, bottom: 60 })).toBeNull();
  });

  it("lists memories that would look the same on the card once", () => {
    const m = (id: string, text: string) => ({ id, text, kind: "world", when: null });
    const benny = "Benny in Garagebook runs on the user's own Anthropic key";
    const lines = linesOf(
      [
        m("1", "Icon is navy | When: x"),
        m("2", "Icon is navy"),
        m("3", `${benny} first.`),
        m("4", `${benny} first and falls back to OpenRouter.`),
        m("5", "C"),
        m("6", "D"),
        m("7", "E"),
      ],
      "recall",
    );
    expect(lines.map((l) => l.id)).toEqual(["1", "3", "5", "6"]);
  });

  it("shows one line of a memory", () => {
    expect(lineText("Benny uses Anthropic first | When: 2026-11-20 | Involving: Alex")).toBe("Benny uses Anthropic first");
  });
});

describe("flowScene: Home's card and the chat card draw the whole bank like the Memory page", () => {
  /** A bank bigger than the flat map's sample, laid out (the worker's answer stands in). */
  function bigBank(count = PREVIEW_MAX + 500): MemoryGraph {
    const nodes = Array.from({ length: count }, (_, i) => node("w" + i));
    const edges: MemoryGraph["edges"] = [];
    for (let i = 1; i < count; i++) edges.push([i - 1, i, 0.5, 1]);
    const big: MemoryGraph = { bank: "gary", total: count, nodes, edges };
    const places = new Float32Array(count * 3);
    for (let i = 0; i < places.length; i++) places[i] = ((i * 7919) % 1000) / 1000 - 0.5;
    rememberLayout(big.edges, places);
    return big;
  }
  const hit = (id: string) => ({ id, text: id, kind: "world", when: null });

  it("is the Memory page's own scene of the whole bank until a memory the graph lacks comes", () => {
    const big = bigBank();
    const scene = flowScene(big, [])!;
    expect(scene).toBe(constellation(big));
    expect(scene.graph.nodes).toHaveLength(big.nodes.length);
    // hits the bank has are drawn already: still the same scene, at their own indexes
    expect(flowScene(big, [hit("w0"), hit("w2900")])).toBe(scene);
    expect(indexesOf(scene, ["w0", "w2900"])).toEqual([0, 2900]);
    expect(flowScene(null, [])).toBeNull();
  });

  it("adds a memory saved after the graph was read at the end, link-less, and only grows", () => {
    const big = bigBank();
    const count = big.nodes.length;
    const first = flowScene(big, [hit("w5"), hit("saved-now")])!;
    const second = flowScene(big, [hit("w5"), hit("saved-now"), hit("w7"), hit("saved-later")])!;
    expect(first.graph.nodes).toHaveLength(count + 1);
    expect(second.graph.nodes.slice(0, first.graph.nodes.length).map((n) => n.id)).toEqual(
      first.graph.nodes.map((n) => n.id),
    );
    expect([...second.points3.slice(0, count * 3)]).toEqual([...constellation(big).points3]);
    const [saved, later] = indexesOf(second, ["saved-now", "saved-later"]);
    expect([saved, later]).toEqual([count, count + 1]);
    expect([...second.points3.slice(saved * 3, saved * 3 + 3)]).toEqual([...new Float32Array(placeOf("saved-now"))]);
    expect(second.neighbours[saved]).toEqual([]);
    // the same list again is the same scene (the hook asks on every render and every event)
    expect(flowScene(big, [hit("w5"), hit("saved-now"), hit("w7"), hit("saved-later")])).toBe(second);
  });

  it("does not score the whole bank's links again when a new memory comes", () => {
    const big = bigBank();
    const scores = linkScores(big.nodes.length, big.edges);
    const grown = flowScene(big, [hit("saved-now")])!;
    expect(grown.graph.edges).not.toBe(big.edges);
    expect(linkScores(grown.graph.nodes.length, grown.graph.edges)).toBe(scores);
  });

  it("draws an even sample for the flat map, with every hit kept at its place in the bank", () => {
    const big = bigBank();
    const whole = constellation(big).points3;
    expect(flowScene(big, [], PREVIEW_MAX)).toBe(constellation(sampleGraph(big, PREVIEW_MAX)));
    const sampled = new Set(sampleGraph(big, PREVIEW_MAX).nodes.map((n) => n.id));
    const missing = big.nodes.map((n) => n.id).filter((id) => !sampled.has(id)).slice(0, 3);
    expect(missing).toHaveLength(3);
    const scene = flowScene(big, [hit("w0"), ...missing.map(hit)], PREVIEW_MAX)!;
    const indexes = indexesOf(scene, ["w0", ...missing]);
    expect(indexes[0]).toBe(0); // already drawn: its own index
    expect(indexes.slice(1)).toEqual([PREVIEW_MAX, PREVIEW_MAX + 1, PREVIEW_MAX + 2]);
    for (const [k, id] of missing.entries()) {
      const at = big.nodes.findIndex((n) => n.id === id);
      expect([...scene.points3.slice(indexes[k + 1] * 3, indexes[k + 1] * 3 + 3)]).toEqual([
        ...whole.slice(at * 3, at * 3 + 3),
      ]);
    }
    // the 3D scene and the flat one of the same list are kept apart (both asked on one render)
    const forced = [hit("w0"), ...missing.map(hit), hit("saved-now")];
    const deep = flowScene(big, forced)!;
    const flat = flowScene(big, forced, PREVIEW_MAX)!;
    expect(flowScene(big, forced)).toBe(deep);
    expect(flowScene(big, forced, PREVIEW_MAX)).toBe(flat);
    expect(deep.graph.nodes).toHaveLength(big.nodes.length + 1);
    expect(flat.graph.nodes).toHaveLength(PREVIEW_MAX + 4);
  });
});
