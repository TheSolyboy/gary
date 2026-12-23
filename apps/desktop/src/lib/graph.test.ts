import { describe, expect, it } from "vitest";
import type { GraphEdge, Memory, MemoryGraph } from "./api";
import {
  RECENCY_FLOOR,
  RECENCY_WINDOW_DAYS,
  typeColours,
  unknownColour,
  freshness,
  memoryColour,
  between,
  closest,
  constellation,
  dotColour,
  dotRadius,
  layout,
  linkTypesOf,
  linksByType,
  pan,
  sameGraph,
  shares,
  strongest,
  toScreen,
  toWorld,
  zoomAt,
  ZOOM_MAX,
  ZOOM_MIN,
} from "./graph";

function memory(id: string, links: Partial<Memory["links"]> = {}): Memory {
  return {
    id,
    text: `memory ${id}`,
    fact_type: "world",
    date: null,
    mentioned_at: null,
    occurred_start: null,
    entities: [],
    tags: [],
    proof_count: 1,
    context: null,
    document_id: null,
    links: { semantic: 0, temporal: 0, entity: 0, causal: 0, ...links },
  };
}

describe("layout", () => {
  it("puts every memory inside the unit circle, the same way every time", () => {
    const edges: GraphEdge[] = [];
    for (let i = 0; i < 59; i++) edges.push([i, i + 1, 0.8, 1]);
    for (let i = 0; i < 30; i++) edges.push([i, (i * 7) % 60, 0.5, 4]);
    const valid = edges.filter(([a, b]) => a !== b);
    const first = layout(60, valid);
    const again = layout(60, valid);
    expect(first).toHaveLength(60);
    expect(first).toEqual(again);
    const far = Math.max(...first.map(([x, y]) => Math.hypot(x, y)));
    expect(far).toBeCloseTo(1, 5);
    // no two memories on top of each other
    const close = first.filter((p, i) =>
      first.some((q, j) => j !== i && Math.hypot(p[0] - q[0], p[1] - q[1]) < 1e-4),
    );
    expect(close).toHaveLength(0);
  });

  it("pulls linked memories closer than unlinked ones", () => {
    const edges: GraphEdge[] = [[0, 1, 1, 7]];
    const points = layout(40, edges);
    const linked = Math.hypot(points[0][0] - points[1][0], points[0][1] - points[1][1]);
    const average =
      points
        .slice(2)
        .reduce((sum, p) => sum + Math.hypot(points[0][0] - p[0], points[0][1] - p[1]), 0) / 38;
    expect(linked).toBeLessThan(average);
  });

  it("handles none and one", () => {
    expect(layout(0, [])).toEqual([]);
    expect(layout(1, [])).toEqual([[0, 0]]);
  });
});

describe("links", () => {
  it("keeps each memory's strongest links once", () => {
    const edges: GraphEdge[] = [
      [0, 1, 0.9, 1],
      [0, 2, 0.2, 1],
      [0, 3, 0.5, 1 | 4],
      [1, 2, 0.1, 2],
    ];
    expect(strongest(4, edges, 1)).toEqual([0, 1, 2]);
    expect(strongest(4, edges, 3)).toEqual([0, 1, 2, 3]);
    // picked once per link list (every picture of a bank asks), each caller gets its own copy
    const first = strongest(4, edges, 1);
    first.push(99);
    expect(strongest(4, edges, 1)).toEqual([0, 1, 2]);
  });

  it("reads the link types from their bits", () => {
    expect(linkTypesOf(1 | 4)).toEqual(["semantic", "entity"]);
    expect(linkTypesOf(8)).toEqual(["causal"]);
  });

  it("groups a memory's links by type, strongest first", () => {
    const graph: MemoryGraph = {
      bank: "test",
      total: 3,
      nodes: [memory("a", { semantic: 2, entity: 1 }), memory("b"), memory("c")],
      edges: [
        [0, 1, 0.3, 1],
        [0, 2, 0.9, 1 | 4],
        [2, 2, 1, 1],
      ],
    };
    const scene = constellation(graph);
    expect(scene.graph.edges).toHaveLength(2); // the loop is dropped
    expect(linksByType(scene, 0)).toEqual({
      semantic: [2, 1],
      temporal: [],
      entity: [2],
      causal: [],
    });
    expect(scene.index.get("c")).toBe(2);
    expect(scene.counts).toEqual([3, 0, 0]);
  });
});

describe("looks", () => {
  it("makes linked memories bigger and brighter", () => {
    expect(dotRadius(1, 1)).toBeGreaterThan(dotRadius(0, 1));
    expect(dotRadius(0.5, 0.3)).toBeLessThan(dotRadius(0.5, 1));
    expect(dotRadius(0.5, 1, 4)).toBeGreaterThan(dotRadius(0.5, 1, 1));
    const dim = dotColour(0);
    const bright = dotColour(1);
    expect(bright).toEqual([255, 179, 92]);
    expect(dim[0] + dim[1] + dim[2]).toBeLessThan(bright[0] + bright[1] + bright[2]);
  });

  it("shares go from 0 for the least linked to 1 for the most", () => {
    expect(shares([2, 2, 6])).toEqual([0, 0, 1]);
    expect(shares([0, 1, 4])[1]).toBeCloseTo(0.5);
    expect(shares([])).toEqual([]);
  });
});

describe("camera", () => {
  const w = 800;
  const h = 500;
  it("maps world and screen both ways", () => {
    const camera = { x: 0.2, y: -0.1, zoom: 2.5 };
    const screen = toScreen(camera, [0.4, 0.3], w, h);
    const back = toWorld(camera, screen, w, h);
    expect(back[0]).toBeCloseTo(0.4);
    expect(back[1]).toBeCloseTo(0.3);
    expect(toScreen({ x: 0, y: 0, zoom: 1 }, [0, 0], w, h)).toEqual([400, 250]);
  });

  it("zooms around the pointer and stays within limits", () => {
    const camera = { x: 0, y: 0, zoom: 1 };
    const at: [number, number] = [600, 120];
    const under = toWorld(camera, at, w, h);
    const zoomed = zoomAt(camera, 3, at, w, h);
    const still = toWorld(zoomed, at, w, h);
    expect(still[0]).toBeCloseTo(under[0]);
    expect(still[1]).toBeCloseTo(under[1]);
    expect(zoomAt(camera, 1000, at, w, h).zoom).toBe(ZOOM_MAX);
    expect(zoomAt(camera, 0.0001, at, w, h).zoom).toBe(ZOOM_MIN);
  });

  it("pans with the pointer", () => {
    const camera = { x: 0, y: 0, zoom: 1 };
    const moved = pan(camera, 100, 0, w, h);
    expect(toScreen(moved, [0, 0], w, h)[0]).toBeCloseTo(500);
  });

  it("glides between two cameras", () => {
    const a = { x: 0, y: 0, zoom: 1 };
    const b = { x: 1, y: -1, zoom: 4 };
    expect(between(a, b, 0)).toEqual(a);
    expect(between(a, b, 1)).toEqual(b);
    const mid = between(a, b, 0.5);
    expect(mid.zoom).toBeGreaterThan(1);
    expect(mid.zoom).toBeLessThan(4);
  });

  it("finds the dot under the pointer", () => {
    const points: [number, number][] = [
      [10, 10],
      [50, 50],
      [52, 49],
    ];
    expect(closest(points, [51, 49], 5)).toBe(2);
    expect(closest(points, [200, 200], 5)).toBe(-1);
  });
});


describe("memory colours: hue by type, colour lost with age", () => {
  const DAY = 86_400_000;
  const now = Date.parse("2026-11-26T12:00:00Z");
  const hsv = ([r, g, b]: number[]) => {
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    return { s: max ? (max - min) / max : 0, v: max / 255 };
  };

  it("freshness follows the reranker's linear decay: 1 new, 0.1 floor after a year", () => {
    expect(RECENCY_WINDOW_DAYS).toBe(365);
    expect(RECENCY_FLOOR).toBe(0.1);
    expect(freshness(now, now)).toBe(1);
    expect(freshness(now + 5 * DAY, now)).toBe(1); // dated in the future: never penalised
    expect(freshness(now - 182.5 * DAY, now)).toBeCloseTo(0.5, 5);
    expect(freshness(now - 365 * DAY, now)).toBeCloseTo(RECENCY_FLOOR, 5);
    expect(freshness(now - 3000 * DAY, now)).toBe(RECENCY_FLOOR);
    expect(freshness(null, now)).toBe(0.5);
  });

  it("a new memory has its type's full colour; types differ", () => {
    for (const [type, rgb] of Object.entries(typeColours())) {
      expect(memoryColour(type, 1)).toEqual(rgb);
    }
    expect(memoryColour("opinion", 1)).toEqual(unknownColour());
    expect(memoryColour(null, 1)).toEqual(unknownColour());
    const [o, w, t] = ["experience", "world", "observation"].map((k) => memoryColour(k, 1));
    expect(o).not.toEqual(w);
    expect(w).not.toEqual(t);
    // the teal is the only one with more green and blue than red
    expect(t[1]).toBeGreaterThan(t[0]);
    expect(o[0]).toBeGreaterThan(o[2]);
  });

  it("an old memory keeps half its saturation and half its brightness, so its type still shows", () => {
    for (const type of ["experience", "world", "observation"]) {
      const fresh = hsv(memoryColour(type, 1));
      const old = hsv(memoryColour(type, RECENCY_FLOOR));
      expect(old.s / fresh.s).toBeCloseTo(0.5, 1);
      expect(old.v / fresh.v).toBeCloseTo(0.5, 1);
      // and it stays visible on the dark background
      expect(Math.max(...memoryColour(type, RECENCY_FLOOR))).toBeGreaterThan(80);
    }
  });

  it("loses colour step by step as it gets older, and keeps its hue", () => {
    const ages = [0, 30, 120, 240, 365, 900].map((d) => freshness(now - d * DAY, now));
    for (const type of ["experience", "observation"]) {
      const sats = ages.map((f) => hsv(memoryColour(type, f)).s);
      for (let i = 1; i < sats.length; i++) expect(sats[i]).toBeLessThanOrEqual(sats[i - 1] + 1e-9);
    }
    const oldTeal = memoryColour("observation", 0.1);
    expect(oldTeal[1]).toBeGreaterThan(oldTeal[0]); // still teal, only greyer
    const oldOrange = memoryColour("experience", 0.1);
    expect(oldOrange[0]).toBeGreaterThan(oldOrange[2]); // still orange, a grey-brown
  });
});

describe("cached graphs", () => {
  const graph = (): MemoryGraph => ({
    bank: "b",
    total: 3,
    nodes: [memory("a", { semantic: 2 }), memory("b", { semantic: 1 }), memory("c", { entity: 1 })],
    edges: [
      [0, 1, 0.5, 1],
      [1, 2, 0.4, 4],
    ],
  });

  it("sameGraph: equal answers match, any change in memories or links does not", () => {
    const a = graph();
    expect(sameGraph(a, graph())).toBe(true);
    expect(sameGraph(a, null)).toBe(false);
    const worded = graph();
    worded.nodes[1] = { ...worded.nodes[1], text: "changed" };
    expect(sameGraph(a, worded)).toBe(false);
    const more = graph();
    more.total = 4;
    expect(sameGraph(a, more)).toBe(false);
    const relinked = graph();
    relinked.edges[1] = [1, 2, 0.9, 4];
    expect(sameGraph(a, relinked)).toBe(false);
  });

  it("the same graph (or one with an edited memory merged in) is laid out once", () => {
    const g = graph();
    const first = constellation(g);
    const again = constellation(g);
    expect(again.points3).toBe(first.points3);
    expect(again.points).toBe(first.points);
    const edited = constellation({ ...g, nodes: g.nodes.map((n) => (n.id === "b" ? { ...n, text: "new" } : n)) });
    expect(edited.points3).toBe(first.points3);
    // another answer with equal content is another list: laid out afresh
    expect(constellation(graph()).points3).not.toBe(first.points3);
  });
});
