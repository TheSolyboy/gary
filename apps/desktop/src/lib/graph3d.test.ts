import { describe, expect, it } from "vitest";
import type { GraphEdge, Memory } from "./api";
import { constellation } from "./graph";
import {
  CORE_GLSL,
  CORE_KNEE,
  CORE_MAX,
  CORE_POWER,
  CORE_SHARE,
  coreRadius,
  crowdLight,
  depthOf,
  homeDistanceOf,
  neighbourDistance,
  visibility,
  DIMMED,
  HIDDEN,
  MATCH,
  NORMAL,
  chooseView,
  easeInOut,
  fitDistance,
  focusDistance,
  hasWebGL,
  DRIFT,
  DRIFT_GLSL,
  drift,
  driftAmplitude,
  driftSeed,
  jitter,
  layout3d,
  linkPicker,
  nodeLook,
  nodeStates,
  normalise3,
  PAGE_HEIGHT,
  PREVIEW_LINES,
  pick3d,
  previewLineGain,
  previewLines,
  recentness,
  sparkBudget,
} from "./graph3d";

function memory(id: string, links = 0, at: string | null = null): Memory {
  return {
    id,
    text: `memory ${id}`,
    fact_type: "world",
    date: at,
    mentioned_at: at,
    occurred_start: null,
    entities: [],
    tags: [],
    proof_count: null,
    context: null,
    document_id: null,
    links: { semantic: links, temporal: 0, entity: 0, causal: 0 },
  };
}

/** A ring of `count` memories, each linked to the next, plus a few chords. */
function ring(count: number): GraphEdge[] {
  const edges: GraphEdge[] = [];
  for (let i = 0; i < count; i++) edges.push([i, (i + 1) % count, 0.9, 1]);
  for (let i = 0; i < count; i += 7) edges.push([i, (i + count / 2) | 0, 0.4, 4]);
  return edges;
}

const dist = (p: Float32Array, a: number, b: number) =>
  Math.hypot(p[a * 3] - p[b * 3], p[a * 3 + 1] - p[b * 3 + 1], p[a * 3 + 2] - p[b * 3 + 2]);

describe("layout3d", () => {
  it("handles empty and single banks", () => {
    expect(layout3d(0, []).length).toBe(0);
    expect([...layout3d(1, [])]).toEqual([0, 0, 0]);
  });

  it("puts every memory inside a ball around the middle, in all three dimensions", () => {
    const points = layout3d(120, ring(120));
    expect(points.length).toBe(360);
    let cx = 0;
    let cy = 0;
    let cz = 0;
    const spread = [0, 0, 0];
    for (let i = 0; i < 120; i++) {
      const r = Math.hypot(points[i * 3], points[i * 3 + 1], points[i * 3 + 2]);
      expect(r).toBeLessThanOrEqual(1.151);
      cx += points[i * 3];
      cy += points[i * 3 + 1];
      cz += points[i * 3 + 2];
      for (let k = 0; k < 3; k++) spread[k] += Math.abs(points[i * 3 + k]);
    }
    expect(Math.abs(cx / 120)).toBeLessThan(0.02);
    expect(Math.abs(cy / 120)).toBeLessThan(0.02);
    expect(Math.abs(cz / 120)).toBeLessThan(0.02);
    // lumpy, not a flat disc: every axis carries a fair share of the spread
    const most = Math.max(...spread);
    for (const s of spread) expect(s / most).toBeGreaterThan(0.45);
  });

  it("keeps linked memories closer than the average pair", () => {
    const count = 60;
    const edges: GraphEdge[] = [[0, 1, 1, 15]];
    for (let i = 2; i < count; i++) edges.push([i, (i % 9) + 2, 0.3, 1]);
    const points = layout3d(count, edges);
    let sum = 0;
    for (let i = 2; i < count; i++) sum += dist(points, 0, i);
    expect(dist(points, 0, 1)).toBeLessThan(sum / (count - 2));
  });

  it("is the same picture every time", () => {
    const a = layout3d(80, ring(80));
    const b = layout3d(80, ring(80));
    expect([...a]).toEqual([...b]);
  });

  it("ignores broken links", () => {
    const points = layout3d(5, [
      [0, 9, 1, 1],
      [-1, 2, 1, 1],
      [3, 3, 1, 1],
    ]);
    expect(points.every(Number.isFinite)).toBe(true);
  });

  it("lays out 2000 memories in reasonable time", () => {
    const started = performance.now();
    const points = layout3d(2000, ring(2000));
    const took = performance.now() - started;
    expect(points.every(Number.isFinite)).toBe(true);
    expect(took).toBeLessThan(4000);
  });
});

describe("normalise3", () => {
  it("centres and pulls a stray memory in softly", () => {
    const pos = [0, 0, 0, 1, 0, 0, -1, 0, 0, 0, 1, 0, 0, -1, 0, 0, 0, 50];
    const out = normalise3(pos);
    for (let i = 0; i < 6; i++) {
      expect(Math.hypot(out[i * 3], out[i * 3 + 1], out[i * 3 + 2])).toBeLessThanOrEqual(1.151);
    }
  });
});

describe("the scene", () => {
  it("works out the 3D layout only when asked, once", () => {
    const graph = {
      bank: "b",
      total: 3,
      nodes: [memory("a", 2), memory("b", 1), memory("c", 1)],
      edges: [
        [0, 1, 1, 1],
        [0, 2, 0.5, 2],
      ] as GraphEdge[],
    };
    const scene = constellation(graph);
    const first = scene.points3;
    expect(first.length).toBe(9);
    expect(scene.points3).toBe(first);
  });
});

describe("recentness", () => {
  const now = Date.parse("2026-11-24T12:00:00Z");
  it("lights only the newest few, and only from the last 30 days", () => {
    const nodes = [
      memory("old", 0, "2026-09-01T00:00:00Z"),
      ...Array.from({ length: 60 }, (_, i) =>
        memory(`m${i}`, 0, new Date(now - (i + 1) * 3_600_000).toISOString()),
      ),
      memory("none", 0, null),
    ];
    const r = recentness(nodes, now);
    expect(r[0]).toBe(0); // older than 30 days
    expect(r[nodes.length - 1]).toBe(0); // no date
    const lit = [...r].filter((v) => v > 0).length;
    expect(lit).toBe(4); // 6% of 62, rounded
    expect(r[1]).toBeGreaterThan(r[4]); // the newest is brightest
    expect(r[1]).toBeLessThanOrEqual(1);
  });
  it("lights at least three in a small bank", () => {
    const nodes = Array.from({ length: 5 }, (_, i) =>
      memory(`m${i}`, 0, new Date(now - i * DAY).toISOString()),
    );
    expect([...recentness(nodes, now)].filter((v) => v > 0).length).toBe(3);
  });
});

const DAY = 86_400_000;

describe("nodeLook", () => {
  it("makes better-linked memories bigger and brighter, in Gary's oranges", () => {
    const nodes = [memory("a", 0), memory("b", 5), memory("c", 40)];
    const scene = constellation({ bank: "b", total: 3, nodes, edges: [] });
    const look = nodeLook(scene, new Float32Array(9), Date.parse("2026-11-24T00:00:00Z"));
    expect(look.size[2]).toBeGreaterThan(look.size[1]);
    expect(look.size[1]).toBeGreaterThan(look.size[0]);
    expect(look.bright[2]).toBeGreaterThan(look.bright[0]);
    for (let i = 0; i < 3; i++) {
      const [r, g, b] = [look.colour[i * 3], look.colour[i * 3 + 1], look.colour[i * 3 + 2]];
      // warm: red over green over blue, never blue or violet
      expect(r).toBeGreaterThan(g);
      expect(g).toBeGreaterThan(b);
    }
  });
  it("colours by type and fades the old ones", () => {
    const now = Date.parse("2026-11-24T00:00:00Z");
    const make = (id: string, type: string, daysAgo: number) => ({
      ...memory(id, 3, new Date(now - daysAgo * DAY).toISOString()),
      fact_type: type,
    });
    const nodes = [make("e", "experience", 0), make("o", "observation", 0), make("old", "experience", 400)];
    const scene = constellation({ bank: "b", total: 3, nodes, edges: [] });
    const look = nodeLook(scene, new Float32Array(9), now);
    const rgb = (i: number) => [0, 1, 2].map((c) => Math.round(look.colour[i * 3 + c] * 255));
    expect(rgb(0)).toEqual([242, 144, 43]);
    expect(rgb(1)).toEqual([95, 191, 174]);
    // the old experience is dimmer and greyer than the new one
    const [r, , b] = rgb(2);
    expect(r).toBeLessThan(200);
    expect(r - b).toBeLessThan(242 - 43);
  });
  it("gives every memory its own float seed, unrelated to where it sits", () => {
    const nodes = Array.from({ length: 20 }, (_, i) => memory(`m${i}`, i));
    const scene = constellation({ bank: "b", total: 20, nodes, edges: [] });
    const look = nodeLook(scene, scene.points3);
    expect(new Set([...look.seed].map((p) => p.toFixed(3))).size).toBeGreaterThan(15);
    expect([...look.seed].every((s, i) => s === Math.fround(driftSeed(i)))).toBe(true);
  });
  it("jitter is stable and in 0..1", () => {
    expect(jitter(7)).toBe(jitter(7));
    for (let i = 0; i < 100; i++) {
      expect(jitter(i)).toBeGreaterThanOrEqual(0);
      expect(jitter(i)).toBeLessThan(1);
    }
  });
});

describe("nodeStates", () => {
  it("is normal without a search, and hides deleted memories", () => {
    expect([...nodeStates(3, null, new Set([1]))]).toEqual([NORMAL, HIDDEN, NORMAL]);
  });
  it("lights matches and dims the rest while searching", () => {
    expect([...nodeStates(4, new Set([0, 2]), new Set([2]))]).toEqual([MATCH, DIMMED, HIDDEN, DIMMED]);
  });
});

describe("links and sparks", () => {
  it("picks stronger links more often", () => {
    const edges: GraphEdge[] = [
      [0, 1, 0.1, 1],
      [1, 2, 2, 15],
    ];
    const pick = linkPicker(edges, [0, 1]);
    let strong = 0;
    for (let i = 0; i < 1000; i++) if (pick(i / 1000) === 1) strong++;
    expect(strong).toBeGreaterThan(800);
    expect(linkPicker(edges, [])(0.5)).toBe(-1);
  });
  it("sends no sparks when motion is reduced", () => {
    expect(sparkBudget(500, false)).toEqual({ slots: 0, perSecond: 0 });
    expect(sparkBudget(500, true).perSecond).toBeGreaterThan(0);
    expect(sparkBudget(100_000, true).perSecond).toBeLessThanOrEqual(9);
  });
});

describe("camera", () => {
  it("backs off far enough to fit the ball, more in a tall window", () => {
    const wide = fitDistance(1, 16 / 9);
    const tall = fitDistance(1, 9 / 16);
    expect(wide).toBeGreaterThan(2);
    expect(tall).toBeGreaterThan(wide);
  });
  it("flies closer in a crowded cloud", () => {
    expect(focusDistance(2000)).toBeLessThan(focusDistance(50));
  });
  it("eases in and out", () => {
    expect(easeInOut(0)).toBe(0);
    expect(easeInOut(1)).toBe(1);
    expect(easeInOut(0.5)).toBeCloseTo(0.5);
    expect(easeInOut(2)).toBe(1);
  });
});

describe("what a closer look does", () => {
  it("a dot grows with the zoom while small, then slower, and never past the most", () => {
    expect(coreRadius(10)).toBeCloseTo(0.775, 5);
    let before = 0;
    for (let raw = 1; raw < 4000; raw *= 1.3) {
      const r = coreRadius(raw);
      expect(r).toBeGreaterThanOrEqual(before);
      expect(r).toBeLessThanOrEqual(CORE_MAX);
      before = r;
    }
    // eight times nearer is well under eight times as large
    expect(coreRadius(480) / coreRadius(60)).toBeLessThan(3.2);
  });
  it("the GLSL twin uses the same numbers", () => {
    for (const n of [CORE_SHARE.toFixed(4), CORE_KNEE.toFixed(2), CORE_POWER.toFixed(2), CORE_MAX.toFixed(1)]) {
      expect(CORE_GLSL).toContain(n);
    }
  });
  it("from outside the far side fades; inside, only what is about as near as what is looked at shines", () => {
    const outside = depthOf(2.6, 2.6, 2.6);
    expect(visibility(outside, 1.7)).toBeGreaterThan(0.95);
    expect(visibility(outside, 3.6)).toBeLessThan(0.35);
    const inside = depthOf(0.4, 0.4, 2.6);
    expect(visibility(inside, 0.4)).toBeGreaterThan(0.95);
    expect(visibility(inside, 1.3)).toBeLessThan(0.08);
    // right at the lens it goes away instead of filling the picture
    expect(visibility(inside, 0.03)).toBeLessThan(0.05);
  });
  it("the depth changes evenly on the way in", () => {
    let before = depthOf(2.6, 2.6, 2.6);
    for (let d = 2.6; d > 0.1; d *= 0.97) {
      const now = depthOf(d, d, 2.6);
      expect(Math.abs(now.far - before.far)).toBeLessThan(0.2);
      before = now;
    }
  });
  it("frames a memory with most of its neighbours, never further out than asked", () => {
    expect(neighbourDistance([], 1)).toBeCloseTo(0.6);
    expect(neighbourDistance([0.1, 0.2, 0.3, 0.3, 9], 5)).toBeLessThan(5.01);
    expect(neighbourDistance([0.1, 0.2, 0.3, 0.3, 0.3, 9], 5)).toBeCloseTo(0.3 * 1.45);
    expect(neighbourDistance([0.01], 1)).toBe(0.24);
  });
  it("a flat, wide cloud is seen from nearer than a ball, and all of it fits", () => {
    const wide = new Float32Array([1, 0, 0, -1, 0, 0, 0, 0.1, 1, 0, -0.1, -1]);
    const tan = Math.tan((50 * Math.PI) / 360);
    const near = homeDistanceOf(wide, tan, tan * 1.6);
    expect(near).toBeLessThan(fitDistance(1.08, 1.6));
    expect(1 / near).toBeLessThan(tan * 1.6);
    expect(homeDistanceOf(new Float32Array(0), tan, tan)).toBeGreaterThan(1);
  });
  it("memories piled in one place give less light each, one alone all of it", () => {
    const pile = new Float32Array(3 * 401);
    for (let i = 0; i < 400; i++) pile.set([0.01, 0.01, 0.01], i * 3);
    pile.set([0.8, 0.8, 0], 1200);
    const light = crowdLight(pile);
    expect(light[400]).toBe(1);
    expect(light[0]).toBeLessThan(0.15);
    expect(light[0]).toBeGreaterThan(0);
  });
});

describe("pick3d", () => {
  // x, y, depth (-1 near .. 1 far), radius
  const projected = new Float32Array([100, 100, 0.5, 6, 104, 100, -0.5, 6, 300, 300, 0, 0]);
  it("finds the memory under the pointer, the front one on a tie", () => {
    expect(pick3d(projected, 102, 100, 4)).toBe(1);
    expect(pick3d(projected, 97, 100, 2)).toBe(0);
  });
  it("prefers one that can be seen to one lost in the dark in front of it", () => {
    const two = new Float32Array([10, 10, 0.1, 5, 13, 10, 0.9, 5]);
    expect(pick3d(two, 10, 10, 6)).toBe(0);
    expect(pick3d(two, 10, 10, 6, undefined, [0.05, 1])).toBe(1);
  });
  it("misses empty space and hidden memories", () => {
    expect(pick3d(projected, 200, 200, 4)).toBe(-1);
    expect(pick3d(projected, 300, 300, 4)).toBe(-1); // radius 0: hidden
    expect(pick3d(projected, 103, 100, 4, (i) => i === 1)).toBe(0);
  });
});

describe("choosing 3D or the flat map", () => {
  it("is 3D when WebGL works, unless the flat map was chosen", () => {
    expect(chooseView(true, null)).toEqual({ kind: "3d", reason: null });
    expect(chooseView(true, "flat")).toEqual({ kind: "flat", reason: null });
  });
  it("falls back to the flat map, with a reason, without WebGL or after a failure", () => {
    const none = chooseView(false, "3d");
    expect(none.kind).toBe("flat");
    expect(none.reason).toMatch(/WebGL/);
    expect(chooseView(true, "3d", true).kind).toBe("flat");
    expect(chooseView(true, "3d", true).reason).toMatch(/stopped working/);
  });
  it("detects WebGL on a throwaway canvas", () => {
    let lost = false;
    const gl = { getExtension: () => ({ loseContext: () => (lost = true) }) };
    expect(hasWebGL(() => ({ getContext: (kind: string) => (kind === "webgl" ? gl : null) }))).toBe(true);
    expect(lost).toBe(true);
    expect(hasWebGL(() => ({ getContext: () => null }))).toBe(false);
    expect(
      hasWebGL(() => ({
        getContext: () => {
          throw new Error("blocked");
        },
      })),
    ).toBe(false);
  });
});

describe("drift", () => {
  const seeds = Array.from({ length: 200 }, (_, i) => driftSeed(i));
  const at = (seed: number, t: number) => drift(seed, t, 1) as number[];

  it("stays within the amplitude and moves every axis", () => {
    for (const seed of seeds.slice(0, 40)) {
      for (let t = 0; t < 30; t += 0.7) {
        for (const v of at(seed, t)) expect(Math.abs(v)).toBeLessThanOrEqual(1 + 1e-9);
      }
      const a = at(seed, 0);
      const b = at(seed, 2);
      expect(Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])).toBeGreaterThan(0);
    }
  });

  it("is slow: periods of 6 to 14 seconds, so a frame moves it a hair", () => {
    expect((2 * Math.PI) / DRIFT.fast).toBeCloseTo(6, 6);
    expect((2 * Math.PI) / DRIFT.slow).toBeCloseTo(14, 6);
    // the fastest any axis can go is (first * fast + second * fast) per second
    for (const seed of seeds) {
      const a = at(seed, 10);
      const b = at(seed, 10 + 1 / 60);
      for (let axis = 0; axis < 3; axis++) expect(Math.abs(a[axis] - b[axis])).toBeLessThanOrEqual(DRIFT.fast / 60 + 1e-9);
    }
  });

  it("no two memories move together and no wave runs across the cloud", () => {
    // the x offsets of all memories at one moment are spread out, not one shared value
    const xs = seeds.map((seed) => at(seed, 5)[0]);
    const mean = xs.reduce((a, b) => a + b, 0) / xs.length;
    expect(Math.abs(mean)).toBeLessThan(0.15);
    const spread = Math.sqrt(xs.reduce((a, b) => a + (b - mean) ** 2, 0) / xs.length);
    expect(spread).toBeGreaterThan(0.3);
    // and the cloud's average offset stays near zero over time: it floats, it does not sway
    for (let t = 0; t < 20; t += 1.3) {
      const avg = seeds.reduce((sum, seed) => sum + at(seed, t)[1], 0) / seeds.length;
      expect(Math.abs(avg)).toBeLessThan(0.15);
    }
  });

  it("amplitude 0 keeps it still, and it adds into an array at an offset", () => {
    expect(drift(0.3, 12, 0)).toEqual([0, 0, 0]);
    const out = new Float32Array([9, 1, 1, 1]);
    drift(0.3, 12, 0.5, out, 1);
    expect(out[0]).toBe(9);
    const alone = drift(0.3, 12, 0.5) as number[];
    for (let axis = 0; axis < 3; axis++) expect(out[axis + 1]).toBeCloseTo(1 + alone[axis], 5);
  });

  it("the GLSL twin uses the same numbers", () => {
    for (const k of [...DRIFT.w1, ...DRIFT.w2, ...DRIFT.p1, ...DRIFT.p2]) {
      expect(DRIFT_GLSL).toContain(k.toFixed(4));
    }
    expect(DRIFT_GLSL).toContain("vec3 drift(float s)");
    expect(DRIFT_GLSL).toContain("uMotion * uDrift");
  });

  it("floats a fifth of the typical gap between neighbours, within bounds", () => {
    // a 10 x 10 x 10 grid 0.05 apart: every nearest neighbour is 0.05 away
    const grid = new Float32Array(3000);
    let k = 0;
    for (let x = 0; x < 10; x++)
      for (let y = 0; y < 10; y++) for (let z = 0; z < 10; z++) grid.set([x * 0.05, y * 0.05, z * 0.05], 3 * k++);
    expect(driftAmplitude(grid)).toBeCloseTo(0.01, 6);
    expect(driftAmplitude(new Float32Array(3))).toBe(0);
    // crowded or sparse, it stays between 0.004 and 0.03
    expect(driftAmplitude(grid.map((v) => v * 0.01))).toBe(0.004);
    expect(driftAmplitude(grid.map((v) => v * 100))).toBe(0.03);
  });
});

describe("the small pictures' links", () => {
  /** `count` links in a row along x, link k from x = k to x = k + 1 + (k % 3), strength 1. */
  function row(count: number) {
    const edges: GraphEdge[] = [];
    const positions = new Float32Array(count * 2 * 3);
    for (let k = 0; k < count; k++) {
      edges.push([2 * k, 2 * k + 1, 1, 1]);
      positions[2 * k * 3] = k;
      positions[(2 * k + 1) * 3] = k + 1 + (k % 3);
    }
    return { edges, positions, drawn: edges.map((_, k) => k) };
  }

  it("keeps them all under the cap, as bright as the page's", () => {
    const { edges, positions, drawn } = row(100);
    expect(previewLines(drawn, edges, positions, 200)).toEqual({ drawn, boost: 1 });
  });

  it("draws an even share over the cap, each brighter by the light the rest gave", () => {
    const { edges, positions, drawn } = row(9000);
    const { drawn: kept, boost } = previewLines(drawn, edges, positions);
    expect(kept).toHaveLength(PREVIEW_LINES);
    expect(new Set(kept).size).toBe(PREVIEW_LINES);
    // every k-th: spread over the whole list, not the first ones
    expect(kept[0]).toBe(0);
    expect(kept.at(-1)!).toBeGreaterThan(8900);
    const light = (k: number) => 1 + (k % 3);
    const all = drawn.reduce((sum, k) => sum + light(k), 0);
    const part = kept.reduce((sum, k) => sum + light(k), 0);
    expect(boost).toBeCloseTo(all / part, 6);
    expect(boost).toBeGreaterThan(1);
  });

  it("thins links by the canvas height against the page's, and never past twice the page", () => {
    expect(previewLineGain(PAGE_HEIGHT, 1)).toBe(1);
    expect(previewLineGain(PAGE_HEIGHT * 2, 1)).toBe(1);
    expect(previewLineGain(PAGE_HEIGHT / 4, 1)).toBeCloseTo(0.25);
    expect(previewLineGain(PAGE_HEIGHT / 4, 5)).toBeCloseTo(1.25);
    expect(previewLineGain(PAGE_HEIGHT, 5)).toBe(2);
  });
});
