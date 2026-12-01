import { describe, expect, it } from "vitest";
import type { GraphEdge } from "./api";
import { backbone, clusterLayout, communities, linkScores } from "./clusters";
import { layout3d, nodeSize } from "./graph3d";

/** `groups` cliques of `size` memories, every memory also linked to memory 0 by an entity. */
function cliques(groups: number, size: number): GraphEdge[] {
  const edges: GraphEdge[] = [];
  for (let g = 0; g < groups; g++)
    for (let i = 0; i < size; i++)
      for (let j = i + 1; j < size; j++) edges.push([g * size + i, g * size + j, 1, 1]);
  for (let i = 1; i < groups * size; i++) if (i % size !== 0) edges.push([0, i, 1, 4]);
  return edges;
}

const centre = (pos: ArrayLike<number>, members: number[]) =>
  [0, 1, 2].map((k) => members.reduce((s, i) => s + pos[i * 3 + k], 0) / members.length);

describe("clusters", () => {
  it("scores links inside a topic above links through a shared entity", () => {
    const edges = cliques(3, 8);
    const score = linkScores(24, edges);
    const inside = edges.findIndex(([a, b]) => a === 9 && b === 10);
    const through = edges.findIndex(([a, b]) => a === 0 && b === 9);
    expect(score[inside]).toBeGreaterThan(score[through]);
    // the backbone keeps the topic links
    expect(backbone(24, edges, 3)).toContain(inside);
  });

  it("finds the groups", () => {
    const edges = cliques(3, 8);
    const kept = backbone(24, edges);
    const group = communities(
      24,
      kept.map((i) => [edges[i][0], edges[i][1], 1]),
    );
    expect(new Set(group).size).toBe(3);
    for (let g = 0; g < 3; g++) {
      const own = group.slice(g * 8 + 1, g * 8 + 8);
      expect(new Set(own).size).toBe(1);
    }
  });

  it("lays the groups out as separate lumps, not one ball", () => {
    const edges = cliques(4, 15);
    const pos = layout3d(60, edges);
    const lumps = [0, 1, 2, 3].map((g) => Array.from({ length: 14 }, (_, i) => g * 15 + 1 + i));
    const centres = lumps.map((m) => centre(pos, m));
    const spreadOf = (m: number[], c: number[]) =>
      m.reduce((s, i) => s + Math.hypot(pos[i * 3] - c[0], pos[i * 3 + 1] - c[1], pos[i * 3 + 2] - c[2]), 0) /
      m.length;
    for (let a = 0; a < 4; a++)
      for (let b = a + 1; b < 4; b++) {
        const apart = Math.hypot(...centres[a].map((v, k) => v - centres[b][k]));
        expect(apart).toBeGreaterThan(spreadOf(lumps[a], centres[a]) + spreadOf(lumps[b], centres[b]));
      }
  });

  it("works in two dimensions with z left at 0", () => {
    const { pos } = clusterLayout(30, cliques(3, 10), 2);
    for (let i = 0; i < 30; i++) expect(pos[i * 3 + 2]).toBe(0);
    expect([...pos].every(Number.isFinite)).toBe(true);
  });

  it("puts memories with no link inside the cloud, not on a shell around it", () => {
    // 8 topics of 25 memories, plus 120 memories and 20 pairs that link to nothing else
    const edges: GraphEdge[] = [];
    for (let g = 0; g < 8; g++)
      for (let i = 0; i < 25; i++) {
        edges.push([g * 25 + i, g * 25 + ((i + 1) % 25), 0.9, 1]);
        edges.push([g * 25 + i, g * 25 + ((i + 7) % 25), 0.8, 1]);
        if (i === 0) edges.push([g * 25, ((g + 1) % 8) * 25 + 3, 0.5, 1]);
      }
    for (let p = 0; p < 20; p++) edges.push([320 + 2 * p, 321 + 2 * p, 0.9, 1]);
    const count = 360;
    for (const dim of [2, 3] as const) {
      const { pos } = clusterLayout(count, edges, dim);
      const linked = Array.from({ length: 200 }, (_, i) => i);
      const c = centre(pos, linked);
      const r = (i: number) => Math.hypot(pos[i * 3] - c[0], pos[i * 3 + 1] - c[1], pos[i * 3 + 2] - c[2]);
      const reach = linked.map(r).sort((a, b) => a - b)[Math.floor(200 * 0.95)];
      const loose = Array.from({ length: 160 }, (_, i) => 200 + i).map(r);
      // spread through the volume: most inside the topics' reach, a good share in its inner half
      expect(loose.filter((x) => x <= reach * 1.1).length / loose.length).toBeGreaterThan(0.8);
      expect(loose.filter((x) => x <= reach * 0.6).length / loose.length).toBeGreaterThan(0.15);
      expect([...pos].every(Number.isFinite)).toBe(true);
    }
  });

  it("keeps the biggest topics apart instead of piling them on one side", () => {
    // groups of falling size, all chained: the biggest five must not share one side of the cloud
    const sizes = [60, 50, 40, 30, 25, 20, 15, 12, 10, 8];
    const edges: GraphEdge[] = [];
    const starts: number[] = [];
    let at = 0;
    sizes.forEach((n, g) => {
      starts.push(at);
      for (let i = 0; i < n; i++) {
        edges.push([at + i, at + ((i + 1) % n), 0.9, 1]);
        edges.push([at + i, at + ((i + 3) % n), 0.8, 1]);
      }
      if (g > 0) edges.push([starts[g - 1], at, 0.4, 1]);
      at += n;
    });
    const { pos } = clusterLayout(at, edges, 3);
    const all = centre(pos, Array.from({ length: at }, (_, i) => i));
    const big = centre(
      pos,
      starts.slice(0, 5).flatMap((s, g) => Array.from({ length: sizes[g] }, (_, i) => s + i)),
    );
    const radius = Math.max(
      ...Array.from({ length: at }, (_, i) => Math.hypot(pos[i * 3] - all[0], pos[i * 3 + 1] - all[1], pos[i * 3 + 2] - all[2])),
    );
    expect(Math.hypot(big[0] - all[0], big[1] - all[1], big[2] - all[2])).toBeLessThan(radius * 0.35);
  });

  it("gives the same picture every time", () => {
    const edges = cliques(5, 12);
    expect([...clusterLayout(60, edges, 3).pos]).toEqual([...clusterLayout(60, edges, 3).pos]);
  });
});

describe("nodeSize", () => {
  it("keeps most memories small and makes the most linked several times wider", () => {
    expect(nodeSize(1) / nodeSize(0)).toBeGreaterThan(5);
    // a memory halfway (share 0.7, the square root of 0.5) is still closer to small than big
    expect(nodeSize(0.7)).toBeLessThan((nodeSize(0) + nodeSize(1)) / 2);
  });
});
