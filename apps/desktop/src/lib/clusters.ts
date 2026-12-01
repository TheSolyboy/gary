/**
 * Where memories go, in two or three dimensions: the shape of the cloud comes from which
 * memories belong together, not from a pull to the middle, so a bank looks like a few lumps
 * of related memories with threads between them instead of one round ball.
 *
 * 1. Backbone: a bank links almost everything to everything (a shared entity like the user's
 *    name is enough), so each memory keeps only its few links to memories that share most of
 *    its neighbours. Those links are what hold a topic together.
 * 2. Groups: Louvain community detection on the backbone.
 * 3. Group layout (`placeGroups`): each group a ball as big as its members need, families of
 *    groups (Louvain on the links between groups) started together, linked groups pulled side
 *    by side, all pushed apart. Small groups with no link out (and memories with no link at
 *    all) are islands spread evenly through the volume, never parked on a surface.
 * 4. Layout: each memory starts in a small ball at its group's spot, then linked memories pull
 *    together (hard inside a group, softly across groups), every memory pushes its near
 *    neighbours away, and only a faint pull to the middle keeps loose groups from drifting off.
 *
 * Everything is deterministic: the same bank always gets the same picture. Mirrored in Python
 * in gary/cli/constellation.py for the terminal's /memory-view; change both together.
 */

import type { GraphEdge } from "./api";

/** Part of every kept layout's key: a change to the layout makes kept ones stale. */
export const LAYOUT_VERSION = 3;
/** Links per memory in the backbone. */
export const BACKBONE = 5;
const ITERATIONS = 80;
const BIG = 300;
const COLD = 0.02;
const GRAVITY = 0.03;
/** How hard a link inside a group pulls, and one across groups (3D has room to spread groups
 * further; flat, loose groups would scatter into crumbs). */
const PULL_IN = 0.35;
const PULL_ACROSS = { 2: 0.22, 3: 0.08 } as const;
const REACH = 2.5;
const GOLDEN = Math.PI * (3 - Math.sqrt(5));

function bitsOf(mask: number): number {
  let count = 0;
  for (let m = mask; m; m &= m - 1) count++;
  return count;
}

function valid(edge: GraphEdge, count: number): boolean {
  const [a, b] = edge;
  return a !== b && a >= 0 && b >= 0 && a < count && b < count;
}

const scoreCache = new WeakMap<readonly GraphEdge[], Float64Array>();

/**
 * How much each link says the two memories belong together: its strength times the share of
 * neighbours they have in common (Jaccard), so a link between two memories in the same topic
 * beats one that only exists because both mention the same person. Cached per edge list.
 */
export function linkScores(count: number, edges: readonly GraphEdge[]): Float64Array {
  const cached = scoreCache.get(edges);
  if (cached && cached.length === edges.length) return cached;
  // each memory's neighbours, once each, sorted (a bitset per memory was 60 MB for a whole bank)
  const lists: number[][] = Array.from({ length: count }, () => []);
  for (const edge of edges) {
    if (!valid(edge, count)) continue;
    lists[edge[0]].push(edge[1]);
    lists[edge[1]].push(edge[0]);
  }
  const near: Int32Array[] = lists.map((list) => {
    list.sort((x, y) => x - y);
    let n = 0;
    for (let k = 0; k < list.length; k++) if (k === 0 || list[k] !== list[k - 1]) list[n++] = list[k];
    return Int32Array.from(list.slice(0, n));
  });
  const out = new Float64Array(edges.length);
  edges.forEach((edge, index) => {
    if (!valid(edge, count)) return;
    const [a, b, weight, mask] = edge;
    const x = near[a];
    const y = near[b];
    let shared = 0;
    for (let i = 0, j = 0; i < x.length && j < y.length; ) {
      if (x[i] === y[j]) {
        shared++;
        i++;
        j++;
      } else if (x[i] < y[j]) i++;
      else j++;
    }
    const union = x.length + y.length - shared;
    out[index] = (weight + 0.25 * bitsOf(mask)) * ((shared + 1) / (union + 1));
  });
  scoreCache.set(edges, out);
  return out;
}

/** `to` holds the very links of `from`, in the same order (a picture of the whole bank with
 * memories added that have no links yet): it reuses the scores worked out for `from` instead of
 * scoring 40 000 links again. */
export function sameLinks(from: readonly GraphEdge[], to: readonly GraphEdge[]): void {
  const known = scoreCache.get(from);
  if (known && known.length === to.length && from.length === to.length) scoreCache.set(to, known);
}

/** The indexes of each memory's `perNode` best links (by `linkScores`), once each, sorted. */
export function backbone(count: number, edges: readonly GraphEdge[], perNode = BACKBONE): number[] {
  const score = linkScores(count, edges);
  const mine: number[][] = Array.from({ length: count }, () => []);
  edges.forEach((edge, index) => {
    if (!valid(edge, count)) return;
    mine[edge[0]].push(index);
    mine[edge[1]].push(index);
  });
  const keep = new Set<number>();
  for (const own of mine) {
    own.sort((i, j) => score[j] - score[i] || i - j);
    for (const index of own.slice(0, perNode)) keep.add(index);
  }
  return [...keep].sort((a, b) => a - b);
}

/**
 * Louvain community detection on weighted links `[a, b, weight]`: move each memory to the
 * neighbouring group that raises modularity most, merge the groups into single nodes, repeat
 * until nothing moves. Returns a group number per memory, the biggest group first.
 */
export function communities(count: number, links: readonly [number, number, number][]): number[] {
  let part = Array.from({ length: count }, (_, i) => i);
  let nodes = count;
  let adj: Map<number, number>[] = Array.from({ length: nodes }, () => new Map());
  let inner = new Float64Array(nodes);
  for (const [a, b, w] of links) {
    if (a === b) continue;
    adj[a].set(b, (adj[a].get(b) ?? 0) + w);
    adj[b].set(a, (adj[b].get(a) ?? 0) + w);
  }
  for (let level = 0; level < 12; level++) {
    const degree = new Float64Array(nodes);
    let total = 0;
    for (let i = 0; i < nodes; i++) {
      let d = 2 * inner[i];
      for (const w of adj[i].values()) d += w;
      degree[i] = d;
      total += d;
    }
    if (total <= 0) break;
    const group = Array.from({ length: nodes }, (_, i) => i);
    const sum = Float64Array.from(degree);
    let movedAny = false;
    for (let pass = 0; pass < 20; pass++) {
      let moved = false;
      for (let i = 0; i < nodes; i++) {
        const own = group[i];
        const towards = new Map<number, number>();
        for (const [j, w] of adj[i]) towards.set(group[j], (towards.get(group[j]) ?? 0) + w);
        sum[own] -= degree[i];
        let best = own;
        let bestGain = (towards.get(own) ?? 0) - (sum[own] * degree[i]) / total;
        for (const [g, w] of [...towards].sort((x, y) => x[0] - y[0])) {
          const gain = w - (sum[g] * degree[i]) / total;
          if (gain > bestGain + 1e-12) {
            best = g;
            bestGain = gain;
          }
        }
        sum[best] += degree[i];
        if (best !== own) {
          group[i] = best;
          moved = true;
          movedAny = true;
        }
      }
      if (!moved) break;
    }
    if (!movedAny) break;
    const ids = new Map<number, number>();
    for (const g of group) if (!ids.has(g)) ids.set(g, ids.size);
    const next = group.map((g) => ids.get(g) as number);
    part = part.map((p) => next[p]);
    if (ids.size === nodes) break;
    const adj2: Map<number, number>[] = Array.from({ length: ids.size }, () => new Map());
    const inner2 = new Float64Array(ids.size);
    for (let i = 0; i < nodes; i++) {
      inner2[next[i]] += inner[i];
      for (const [j, w] of adj[i]) {
        if (next[i] === next[j]) inner2[next[i]] += w / 2;
        else adj2[next[i]].set(next[j], (adj2[next[i]].get(next[j]) ?? 0) + w);
      }
    }
    adj = adj2;
    inner = inner2;
    nodes = ids.size;
  }
  // number the groups by size, biggest first, ties by their lowest memory
  const members = new Map<number, number[]>();
  part.forEach((g, i) => {
    const list = members.get(g);
    if (list) list.push(i);
    else members.set(g, [i]);
  });
  const order = [...members.values()].sort((x, y) => y.length - x.length || x[0] - y[0]);
  const out = new Array<number>(count);
  order.forEach((list, rank) => {
    for (const i of list) out[i] = rank;
  });
  return out;
}

/** The 13 neighbouring grid cells (plus the cell itself) a pair is counted from once. */
const NEAR: [number, number, number][] = [[0, 0, 0]];
for (let x = -1; x <= 1; x++)
  for (let y = -1; y <= 1; y++)
    for (let z = -1; z <= 1; z++) {
      const first = x !== 0 ? x : y !== 0 ? y : z;
      if (first > 0) NEAR.push([x, y, z]);
    }

function frac(x: number): number {
  return x - Math.floor(x);
}

/** How many groups the group layout places at most; smaller ones go next to their best link. */
const MAX_PLACED = 1500;
/** How many neighbouring groups each group is pulled towards in the group layout. */
const GROUP_LINKS = 3;
/** Room between groups, as a share of their radii (flat, wide gaps make an even polka-dot disc). */
const GAPS = { 2: 1.4, 3: 2.2 } as const;
/** Groups up to this size with no link to another group are islands: they go inside the cloud. */
const ISLAND = 24;
/** How hard a group pulls a neighbour of its own family, and one of another family. */
const FAMILY_IN = 0.5;
const FAMILY_ACROSS = 0.05;
/** The faint pull to the middle in the group layout. */
const GROUP_GRAVITY = 0.002;
/** The largest first step of a memory: groups start where the group layout put them. */
const FIRST_STEP = 1.5;

// Roberts' R-sequences: evenly spread points with no pattern a viewer picks out (golden-angle
// spirals show as a spiral on a flat map)
const R2 = [0.7548776662466927, 0.5698402909980532];
const R3 = [0.8191725133961645, 0.6710436067037893, 0.5497004779019703];

/** A spot `j` of `n` spread evenly through a ball (a disc in 2D) of radius `reach`. */
function spotInBall(j: number, n: number, reach: number, dim: 2 | 3, out: Float64Array, at: number): void {
  const seq = dim === 3 ? R3 : R2;
  const u = frac(0.5 + (j + 1) * seq[0]) * (1 - 0.5 / n) + 0.5 / n;
  const r = reach * (dim === 3 ? Math.cbrt(u) : Math.sqrt(u));
  const a = 2 * Math.PI * frac(0.5 + (j + 1) * seq[1]);
  if (dim === 3) {
    const y = 1 - 2 * frac(0.5 + (j + 1) * seq[2]);
    const ring = Math.sqrt(Math.max(1 - y * y, 0));
    out[at] = r * ring * Math.cos(a);
    out[at + 1] = r * y;
    out[at + 2] = r * ring * Math.sin(a);
  } else {
    out[at] = r * Math.cos(a);
    out[at + 1] = r * Math.sin(a);
    out[at + 2] = 0;
  }
}

/**
 * Where each group's middle goes: a small force layout of the groups themselves, each a ball as
 * big as its members need, every group pulled towards the few groups it shares most links with,
 * all pushed apart so they don't overlap, and a faint pull to the middle. Families of groups
 * start grown out from the biggest, side by side, so the cloud's outline is irregular. So topics that share
 * memories sit side by side and the cloud has lumps and threads instead of a shell. Islands
 * (small groups, single memories included, with no link to another group) are not laid out:
 * they get spots spread evenly through the cloud's volume, never on its surface.
 */
export function placeGroups(
  groups: number[][],
  group: readonly number[],
  links: readonly [number, number, number][],
  dim: 2 | 3,
): Float64Array {
  const k = groups.length;
  const centre = new Float64Array(k * 3);
  const between: Map<number, number>[] = Array.from({ length: k }, () => new Map());
  for (const [a, b, w] of links) {
    const ga = group[a];
    const gb = group[b];
    if (ga === gb) continue;
    between[ga].set(gb, (between[ga].get(gb) ?? 0) + w);
    between[gb].set(ga, (between[gb].get(ga) ?? 0) + w);
  }
  const island = groups.map((members, g) => members.length <= ISLAND && between[g].size === 0);
  const root = dim === 3 ? Math.cbrt : Math.sqrt;
  const GAP = GAPS[dim];
  const size = groups.map((members) => root(members.length) * 0.9 + 0.4);
  // laid out: the biggest MAX_PLACED groups that are not islands (groups come biggest first),
  // or the biggest group alone when every group is an island
  const placed: number[] = [];
  for (let g = 0; g < k && placed.length < MAX_PLACED; g++) if (!island[g]) placed.push(g);
  if (!placed.length) {
    placed.push(0);
    island[0] = false;
  }
  const slot = new Int32Array(k).fill(-1);
  placed.forEach((g, i) => (slot[g] = i));
  const m = placed.length;
  let volume = 0;
  for (const g of placed) volume += Math.pow(size[g] * GAP, dim);
  const room = Math.pow(volume, 1 / dim) * 1.6;

  // each group pulls only its GROUP_LINKS closest neighbours (links between them relative to
  // their sizes): pulling every linked pair collapses a well-linked bank into one ball
  const pullOf = new Map<number, number>();
  placed.forEach((g, i) => {
    const near = [...between[g]]
      .filter(([h]) => slot[h] >= 0)
      .map(([h, w]) => [h, w / Math.sqrt(groups[g].length * groups[h].length)] as [number, number])
      .sort((x, y) => y[1] - x[1] || x[0] - y[0])
      .slice(0, GROUP_LINKS);
    for (const [h, w] of near) {
      const j = slot[h];
      const key = Math.min(i, j) * m + Math.max(i, j);
      pullOf.set(key, Math.max(pullOf.get(key) ?? 0, w));
    }
  });
  let strongest = 0;
  const pull: [number, number, number][] = [];
  for (const [key, w] of pullOf) {
    pull.push([Math.floor(key / m), key % m, w]);
    strongest = Math.max(strongest, w);
  }

  // groups of groups (Louvain again, on the pulls): a family starts together and pulls hard
  // inside, softly across, so the cloud is lumpy at two scales instead of one even ball of balls
  const family = communities(m, pull);
  const families: number[][] = [];
  family.forEach((f, i) => (families[f] ??= []).push(i));
  // families grow out from the biggest one: each next family (the one sharing most links with
  // those already down, else the biggest left) settles against the family it shares most with,
  // in the first free direction. Seeding them through a ball made the whole cloud a ball, and
  // seeding groups by rank on a sphere put all the biggest on top (a bright head).
  const famRadius: number[] = families.map((members) => {
    let fv = 0;
    for (const i of members) fv += Math.pow(size[placed[i]] * GAP, dim);
    return Math.pow(fv, 1 / dim) * 0.8;
  });
  const famLinks: Map<number, number>[] = families.map(() => new Map());
  for (const [i, j, w] of pull) {
    const fi = family[i];
    const fj = family[j];
    if (fi === fj) continue;
    famLinks[fi].set(fj, (famLinks[fi].get(fj) ?? 0) + w);
    famLinks[fj].set(fi, (famLinks[fj].get(fi) ?? 0) + w);
  }
  const famAt = new Float64Array(families.length * 3);
  const down: number[] = [];
  const isDown = new Uint8Array(families.length);
  const toward = new Float64Array(families.length);
  const dir = new Float64Array(3);
  for (let step = 0; step < families.length; step++) {
    let f = -1;
    for (let g = 0; g < families.length; g++) {
      if (isDown[g]) continue;
      if (f < 0 || toward[g] > toward[f] + 1e-12) f = g;
    }
    let parent = -1;
    let best = 0;
    for (const [h, w] of famLinks[f]) if (isDown[h] && w > best) [parent, best] = [h, w];
    if (parent < 0 && down.length) parent = down[0];
    if (parent >= 0) {
      let placedOk = false;
      for (let attempt = 0; attempt < 48 && !placedOk; attempt++) {
        spotInBall(step * 48 + attempt, 1, 1, dim, dir, 0);
        const length = Math.hypot(dir[0], dir[1], dir[2]) || 1;
        const reachOut = (famRadius[f] + famRadius[parent]) * (1.05 + Math.floor(attempt / 16) * 0.3);
        for (let a = 0; a < 3; a++) famAt[f * 3 + a] = famAt[parent * 3 + a] + (dir[a] / length) * reachOut;
        placedOk = down.every(
          (h) =>
            Math.hypot(famAt[f * 3] - famAt[h * 3], famAt[f * 3 + 1] - famAt[h * 3 + 1], famAt[f * 3 + 2] - famAt[h * 3 + 2]) >=
            famRadius[f] + famRadius[h],
        );
      }
    }
    isDown[f] = 1;
    down.push(f);
    for (const [h, w] of famLinks[f]) toward[h] += w;
  }
  const p = new Float64Array(m * 3);
  families.forEach((members, f) => {
    members.forEach((i, j) => {
      spotInBall(j, members.length, members.length === 1 ? 0 : famRadius[f], dim, p, i * 3);
      p[i * 3] += famAt[f * 3];
      p[i * 3 + 1] += famAt[f * 3 + 1];
      p[i * 3 + 2] += famAt[f * 3 + 2];
    });
  });

  const steps = 160;
  let heat = Math.max(room * 0.1, 0.5);
  const cool = Math.pow(0.02 / heat, 1 / (steps - 1));
  const d = new Float64Array(m * 3);
  for (let s = 0; s < steps && m > 1; s++) {
    d.fill(0);
    for (let i = 0; i < m; i++) {
      const ri = size[placed[i]];
      for (let j = i + 1; j < m; j++) {
        const vx = p[i * 3] - p[j * 3];
        const vy = p[i * 3 + 1] - p[j * 3 + 1];
        const vz = p[i * 3 + 2] - p[j * 3 + 2];
        const d2 = Math.max(vx * vx + vy * vy + vz * vz, 1e-4);
        const want = (ri + size[placed[j]]) * GAP + 1;
        // apart: strong while they overlap, weak once they have the room they need
        const force = ((want * want) / (d2 * Math.sqrt(d2))) * (d2 < want * want ? 1 : 0.25);
        d[i * 3] += vx * force;
        d[i * 3 + 1] += vy * force;
        d[i * 3 + 2] += vz * force;
        d[j * 3] -= vx * force;
        d[j * 3 + 1] -= vy * force;
        d[j * 3 + 2] -= vz * force;
      }
    }
    for (const [i, j, w] of pull) {
      const vx = p[i * 3] - p[j * 3];
      const vy = p[i * 3 + 1] - p[j * 3 + 1];
      const vz = p[i * 3 + 2] - p[j * 3 + 2];
      const dist = Math.sqrt(vx * vx + vy * vy + vz * vz) || 1e-3;
      const want = (size[placed[i]] + size[placed[j]]) * GAP + 1;
      const force =
        (Math.max(dist - want, 0) / dist) *
        (family[i] === family[j] ? FAMILY_IN : FAMILY_ACROSS) *
        Math.sqrt(w / (strongest || 1));
      d[i * 3] -= vx * force;
      d[i * 3 + 1] -= vy * force;
      d[i * 3 + 2] -= vz * force;
      d[j * 3] += vx * force;
      d[j * 3 + 1] += vy * force;
      d[j * 3 + 2] += vz * force;
    }
    for (let i = 0; i < m; i++) {
      let mx = d[i * 3] - p[i * 3] * GROUP_GRAVITY;
      let my = d[i * 3 + 1] - p[i * 3 + 1] * GROUP_GRAVITY;
      let mz = dim === 3 ? d[i * 3 + 2] - p[i * 3 + 2] * GROUP_GRAVITY : 0;
      const length = Math.sqrt(mx * mx + my * my + mz * mz);
      if (length > heat) {
        mx = (mx / length) * heat;
        my = (my / length) * heat;
        mz = (mz / length) * heat;
      }
      p[i * 3] += mx;
      p[i * 3 + 1] += my;
      p[i * 3 + 2] += mz;
    }
    heat *= cool;
  }
  placed.forEach((g, i) => {
    centre[g * 3] = p[i * 3];
    centre[g * 3 + 1] = p[i * 3 + 1];
    centre[g * 3 + 2] = p[i * 3 + 2];
  });

  // groups past MAX_PLACED: beside the laid-out group they share most links with, else islands
  for (let g = 0; g < k; g++) {
    if (island[g] || slot[g] >= 0) continue;
    let best = -1;
    let bestW = 0;
    for (const [h, w] of between[g]) if (slot[h] >= 0 && w > bestW) [best, bestW] = [h, w];
    if (best < 0) {
      island[g] = true;
      continue;
    }
    const a = g * GOLDEN;
    const r = (size[best] + size[g]) * GAP;
    centre[g * 3] = centre[best * 3] + r * Math.cos(a);
    centre[g * 3 + 1] = centre[best * 3 + 1] + r * Math.sin(a);
    centre[g * 3 + 2] = dim === 3 ? centre[best * 3 + 2] + r * Math.cos(a * 1.7) * 0.5 : 0;
  }

  // islands: through the volume the laid-out groups fill (most of them reach this far)
  const far: number[] = [];
  let cx = 0;
  let cy = 0;
  let cz = 0;
  let total = 0;
  for (const g of placed) {
    const n = groups[g].length;
    cx += centre[g * 3] * n;
    cy += centre[g * 3 + 1] * n;
    cz += centre[g * 3 + 2] * n;
    total += n;
  }
  cx /= total;
  cy /= total;
  cz /= total;
  for (const g of placed) far.push(Math.hypot(centre[g * 3] - cx, centre[g * 3 + 1] - cy, centre[g * 3 + 2] - cz));
  far.sort((x, y) => x - y);
  const reach = Math.max(far[Math.floor(far.length * 0.8)] ?? 0, size[placed[0]]);
  const islands: number[] = [];
  for (let g = 0; g < k; g++) if (island[g]) islands.push(g);
  islands.forEach((g, j) => {
    spotInBall(j, islands.length, reach, dim, centre, g * 3);
    centre[g * 3] += cx;
    centre[g * 3 + 1] += cy;
    centre[g * 3 + 2] += dim === 3 ? cz : 0;
  });
  return centre;
}

export interface ClusterLayout {
  /** x, y, z per memory (z is 0 in two dimensions), not yet scaled. */
  pos: Float64Array;
  /** The group of each memory, 0 the biggest. */
  group: number[];
}

/**
 * Positions for `count` memories in `dim` (2 or 3) dimensions: each memory in a small ball
 * around its group's spot (`placeGroups`), then Fruchterman-Reingold over the backbone with
 * ideal distance 1 and small steps, so the groups keep the places the group layout gave them.
 */
export function clusterLayout(
  count: number,
  edges: readonly GraphEdge[],
  dim: 2 | 3,
  iterations?: number,
): ClusterLayout {
  const pos = new Float64Array(count * 3);
  if (count <= 1) return { pos, group: new Array<number>(count).fill(0) };
  const score = linkScores(count, edges);
  const kept = backbone(count, edges);
  const links = kept.map((i) => [edges[i][0], edges[i][1], score[i]] as [number, number, number]);
  const group = communities(count, links);
  const groups: number[][] = [];
  group.forEach((g, i) => (groups[g] ??= []).push(i));

  const spread = dim === 3 ? Math.cbrt(count) * 2.4 : Math.sqrt(count) * 0.9;
  const centre = placeGroups(groups, group, links, dim);
  groups.forEach((members, g) => {
    const sx = centre[g * 3];
    const sy = centre[g * 3 + 1];
    const sz = centre[g * 3 + 2];
    const n = members.length;
    members.forEach((index, j) => {
      const a = j * GOLDEN;
      if (dim === 3) {
        const radius = Math.cbrt(j + 0.5) * 0.6;
        const y = 1 - (2 * (j + 0.5)) / n;
        const ring = Math.sqrt(Math.max(1 - y * y, 0));
        pos[index * 3] = sx + radius * ring * Math.cos(a);
        pos[index * 3 + 1] = sy + radius * y;
        pos[index * 3 + 2] = sz + radius * ring * Math.sin(a);
      } else {
        const radius = Math.sqrt(j + 0.5) * 0.6;
        pos[index * 3] = sx + radius * Math.cos(a);
        pos[index * 3 + 1] = sy + radius * Math.sin(a);
      }
    });
  });

  let top = 0;
  for (const [, , w] of links) top = Math.max(top, w);
  const springs = links.map(
    ([a, b, w]) =>
      [a, b, Math.sqrt(w / (top || 1)) * (group[a] === group[b] ? PULL_IN : PULL_ACROSS[dim])] as [
        number,
        number,
        number,
      ],
  );

  const reach2 = REACH * REACH;
  const d = new Float64Array(count * 3);
  const cellOf = new Int32Array(count * 3);
  const key = (x: number, y: number, z: number) => ((x + 512) * 1024 + (y + 512)) * 1024 + (z + 512);
  const share = Math.min(Math.sqrt(BIG / count), 1);
  const steps = iterations ?? Math.max(Math.floor(ITERATIONS * share), 24);
  let heat = Math.max(Math.min(spread * 0.3, FIRST_STEP), 0.5);
  const cool = Math.pow(COLD / heat, 1 / Math.max(steps - 1, 1));
  for (let s = 0; s < steps; s++) {
    d.fill(0);
    const grid = new Map<number, number[]>();
    for (let i = 0; i < count; i++) {
      const cx = Math.floor(pos[i * 3] / REACH);
      const cy = Math.floor(pos[i * 3 + 1] / REACH);
      const cz = Math.floor(pos[i * 3 + 2] / REACH);
      cellOf[i * 3] = cx;
      cellOf[i * 3 + 1] = cy;
      cellOf[i * 3 + 2] = cz;
      const cell = grid.get(key(cx, cy, cz));
      if (cell) cell.push(i);
      else grid.set(key(cx, cy, cz), [i]);
    }
    for (const members of grid.values()) {
      const first = members[0];
      const gx = cellOf[first * 3];
      const gy = cellOf[first * 3 + 1];
      const gz = cellOf[first * 3 + 2];
      for (const [ox, oy, oz] of NEAR) {
        const same = ox === 0 && oy === 0 && oz === 0;
        const others = same ? members : grid.get(key(gx + ox, gy + oy, gz + oz));
        if (!others) continue;
        for (let ai = 0; ai < members.length; ai++) {
          const a = members[ai];
          const ax = pos[a * 3];
          const ay = pos[a * 3 + 1];
          const az = pos[a * 3 + 2];
          for (let bi = same ? ai + 1 : 0; bi < others.length; bi++) {
            const b = others[bi];
            let vx = ax - pos[b * 3];
            let vy = ay - pos[b * 3 + 1];
            let vz = az - pos[b * 3 + 2];
            let d2 = vx * vx + vy * vy + vz * vz;
            if (d2 >= reach2) continue;
            if (d2 < 1e-6) {
              // on top of each other: part them the same way every time
              vx = 0.01 * (1 + (a % 7));
              vy = 0.01 * (1 + (b % 5));
              vz = dim === 3 ? 0.01 * (1 + ((a + b) % 3)) : 0;
              d2 = 1e-4;
            }
            const force = 1 / d2;
            d[a * 3] += vx * force;
            d[a * 3 + 1] += vy * force;
            d[a * 3 + 2] += vz * force;
            d[b * 3] -= vx * force;
            d[b * 3 + 1] -= vy * force;
            d[b * 3 + 2] -= vz * force;
          }
        }
      }
    }
    for (const [a, b, weight] of springs) {
      const vx = pos[a * 3] - pos[b * 3];
      const vy = pos[a * 3 + 1] - pos[b * 3 + 1];
      const vz = pos[a * 3 + 2] - pos[b * 3 + 2];
      const force = Math.sqrt(vx * vx + vy * vy + vz * vz) * weight;
      d[a * 3] -= vx * force;
      d[a * 3 + 1] -= vy * force;
      d[a * 3 + 2] -= vz * force;
      d[b * 3] += vx * force;
      d[b * 3 + 1] += vy * force;
      d[b * 3 + 2] += vz * force;
    }
    for (let i = 0; i < count; i++) {
      let mx = d[i * 3] - pos[i * 3] * GRAVITY;
      let my = d[i * 3 + 1] - pos[i * 3 + 1] * GRAVITY;
      let mz = dim === 3 ? d[i * 3 + 2] - pos[i * 3 + 2] * GRAVITY : 0;
      const length = Math.sqrt(mx * mx + my * my + mz * mz);
      if (length > heat) {
        mx = (mx / length) * heat;
        my = (my / length) * heat;
        mz = (mz / length) * heat;
      }
      pos[i * 3] += mx;
      pos[i * 3 + 1] += my;
      pos[i * 3 + 2] += mz;
    }
    heat *= cool;
  }
  return { pos, group };
}
