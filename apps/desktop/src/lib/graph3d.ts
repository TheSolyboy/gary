/**
 * The maths behind the Memory screen's 3D view: the layout in three dimensions (clusters.ts,
 * the same as the flat constellation in graph.ts, so the same bank keeps its shape), what each
 * memory looks like (size, colour, how it floats), which state search and filters put it in,
 * how links are picked for the light that travels along them, and whether the 3D view can run
 * at all. Nothing here touches the DOM or three.js, so it is tested with Vitest.
 */

import type { GraphEdge, Memory } from "./api";
import { clusterLayout } from "./clusters";
import { densityOf, freshness, memoryColour, strength, type Constellation } from "./graph";

/**
 * Positions for `count` memories inside the unit ball, centred on (0, 0, 0), as x, y, z
 * triples: related memories in lumps with threads between them (`clusterLayout`), then scaled
 * so 98% of them fit in radius 1. The same bank always gets the same picture.
 */
export function layout3d(
  count: number,
  edges: readonly GraphEdge[],
  iterations?: number,
): Float32Array {
  if (count === 0) return new Float32Array(0);
  if (count === 1) return new Float32Array(3);
  return normalise3(clusterLayout(count, edges, 3, iterations).pos);
}

/**
 * Centred on the middle of the cloud and scaled so that 98% of the memories lie inside radius
 * 1: one stray memory far out should not shrink the whole picture.
 */
export function normalise3(pos: ArrayLike<number>): Float32Array {
  const count = Math.floor(pos.length / 3);
  const out = new Float32Array(count * 3);
  if (!count) return out;
  let cx = 0;
  let cy = 0;
  let cz = 0;
  for (let i = 0; i < count; i++) {
    cx += pos[i * 3];
    cy += pos[i * 3 + 1];
    cz += pos[i * 3 + 2];
  }
  cx /= count;
  cy /= count;
  cz /= count;
  const radii: number[] = [];
  for (let i = 0; i < count; i++) {
    radii.push(Math.hypot(pos[i * 3] - cx, pos[i * 3 + 1] - cy, pos[i * 3 + 2] - cz));
  }
  const sorted = [...radii].sort((a, b) => a - b);
  const far = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.98))] || 1;
  for (let i = 0; i < count; i++) {
    // the few beyond the 98th percentile are pulled in softly, never past 1.15
    const r = radii[i] / far;
    const k = r > 1 ? (1 + 0.15 * Math.tanh((r - 1) / 0.15)) / r : 1;
    out[i * 3] = ((pos[i * 3] - cx) / far) * k;
    out[i * 3 + 1] = ((pos[i * 3 + 1] - cy) / far) * k;
    out[i * 3 + 2] = ((pos[i * 3 + 2] - cz) / far) * k;
  }
  return out;
}

// --- looks ---------------------------------------------------------------------------------------

/** When a memory was saved, in ms since 1970, or null. */
export function savedAt(memory: Pick<Memory, "mentioned_at" | "date">): number | null {
  const raw = memory.mentioned_at || memory.date;
  if (!raw) return null;
  const at = Date.parse(raw);
  return Number.isNaN(at) ? null : at;
}

const DAY = 86_400_000;

/**
 * 0 to 1 per memory: how freshly saved it is. Only the newest few (about 6% of the loaded,
 * at least 3 and at most 40) count, and only if saved in the last 30 days; the newest is 1 and
 * the rest fade with age, so a bank that was imported all at once doesn't light up as a whole.
 */
export function recentness(nodes: readonly Pick<Memory, "mentioned_at" | "date">[], now: number): Float32Array {
  const out = new Float32Array(nodes.length);
  const dated = nodes
    .map((node, index) => ({ index, at: savedAt(node) }))
    .filter((item): item is { index: number; at: number } => item.at !== null && now - item.at < 30 * DAY)
    .sort((a, b) => b.at - a.at || a.index - b.index);
  const keep = Math.min(40, Math.max(3, Math.round(nodes.length * 0.06)));
  dated.slice(0, keep).forEach(({ index, at }, rank) => {
    const age = Math.max(now - at, 0) / DAY;
    const byAge = 1 / (1 + age / 3); // 1 today, 0.5 after three days
    const byRank = 1 - rank / (keep + 1);
    out[index] = Math.max(0.25, Math.min(1, 0.55 * byAge + 0.45 * byRank));
  });
  return out;
}

export interface NodeLook {
  /** World-space diameter of each memory's sprite (core plus glow). */
  size: Float32Array;
  /** Linear RGB 0 to 1, three per memory. */
  colour: Float32Array;
  /** How bright, 0 to 1. */
  bright: Float32Array;
  /** 0..1 per memory: picks its own float (phases and speeds, see `drift`). */
  seed: Float32Array;
  recent: Float32Array;
}

/** A small, stable hash of an index into 0..1, so the stagger looks random but never changes. */
export function jitter(index: number): number {
  let h = (index + 1) * 0x9e3779b1;
  h ^= h >>> 15;
  h = Math.imul(h, 0x85ebca6b);
  h ^= h >>> 13;
  return ((h >>> 0) % 10_000) / 10_000;
}

/**
 * World-space diameter of a memory with this share of links (0..1, the square root of its
 * place between the least and most linked): the most linked are about eight times as wide as the
 * least, and most memories stay small, so the hubs stand out the way they do in a network map.
 */
export function nodeSize(share: number): number {
  const t = Math.min(Math.max(share, 0), 1) ** 2;
  return 0.055 + 0.42 * Math.pow(t, 1.3);
}

/** Sizes, colours and float seeds for every memory: size and brightness from how linked it is,
 * the hue from its type, and how much of that colour it keeps from how old it is. */
export function nodeLook(scene: Constellation, positions: Float32Array, now = Date.now()): NodeLook {
  const count = scene.graph.nodes.length;
  // a handful of memories are drawn larger: there is nothing for them to crowd
  const density = Math.max(densityOf(count), 0.42) * Math.min(1.6, Math.max(1, Math.pow(200 / Math.max(count, 1), 0.3)));
  const size = new Float32Array(count);
  const colour = new Float32Array(count * 3);
  const bright = new Float32Array(count);
  const seed = new Float32Array(count);
  const recent = recentness(scene.graph.nodes, now);
  for (let i = 0; i < count; i++) {
    const share = scene.share[i] ?? 0;
    size[i] = nodeSize(share) * density;
    const node = scene.graph.nodes[i];
    const [r, g, b] = memoryColour(node?.fact_type, freshness(node ? savedAt(node) : null, now), true);
    colour[i * 3] = r / 255;
    colour[i * 3 + 1] = g / 255;
    colour[i * 3 + 2] = b / 255;
    bright[i] = 0.4 + 0.6 * share;
    seed[i] = driftSeed(i);
  }
  void positions;
  return { size, colour, bright, seed, recent };
}

/** Side of the cells memories are counted in, in the cloud's own measure (its radius is 1). */
const CROWD_CELL = 0.12;
/** This many in one place still shine in full. */
const CROWD_FREE = 6;

/**
 * How much light each memory gives when the whole cloud is in view, 0..1: less where many lie in
 * the same place. Their light is added up, and in the middle of a big topic it added up to a white
 * patch without a trace of the colours that say what is in it.
 */
export function crowdLight(positions: Float32Array): Float32Array {
  const count = Math.floor(positions.length / 3);
  const cell = (i: number) => {
    const [x, y, z] = [0, 1, 2].map((axis) => Math.floor(positions[i * 3 + axis] / CROWD_CELL) + 512);
    return (x * 1024 + y) * 1024 + z;
  };
  const cells = new Map<number, number>();
  for (let i = 0; i < count; i++) cells.set(cell(i), (cells.get(cell(i)) ?? 0) + 1);
  const out = new Float32Array(count);
  for (let i = 0; i < count; i++) {
    const here = cells.get(cell(i)) ?? 1;
    out[i] = Math.max(0.05, Math.pow(CROWD_FREE / Math.max(CROWD_FREE, here), 0.8));
  }
  return out;
}

// --- how big a memory is drawn --------------------------------------------------------------------
//
// Far out a memory is a small light, its size what perspective makes it. Closer in it must not
// swell into a blurred ball: its dot grows with the square root of the zoom from CORE_KNEE on,
// and from SOLID_FROM it is drawn as a crisp disc, so what a closer look buys is room between the
// memories and words beside them, not bigger light.

/** The dot's radius as a share of the sprite's world diameter (`nodeSize`). */
export const CORE_SHARE = 0.0775;
/** Radius in CSS pixels where the dot stops growing as fast as the zoom, and the power after. */
export const CORE_KNEE = 2.6;
export const CORE_POWER = 0.52;
export const CORE_MAX = 17;
/** Radius (CSS pixels) from which a memory begins to be a disc, and where it is one. */
export const SOLID_FROM = 1.5;
export const SOLID_AT = 2.5;

/** The dot's radius in CSS pixels for a sprite `raw` CSS pixels wide. */
export function coreRadius(raw: number): number {
  const r = raw * CORE_SHARE;
  return r <= CORE_KNEE ? r : Math.min(CORE_MAX, CORE_KNEE * Math.pow(r / CORE_KNEE, CORE_POWER));
}

/** The same in GLSL. */
export const CORE_GLSL = /* glsl */ `
float coreRadius(float raw) {
  float r = raw * ${CORE_SHARE.toFixed(4)};
  return r <= ${CORE_KNEE.toFixed(2)} ? r : min(${CORE_MAX.toFixed(1)}, ${CORE_KNEE.toFixed(2)} * pow(r / ${CORE_KNEE.toFixed(2)}, ${CORE_POWER.toFixed(2)}));
}
float solidness(float r) { return smoothstep(${SOLID_FROM.toFixed(2)}, ${SOLID_AT.toFixed(2)}, r); }`;

const smooth = (a: number, b: number, x: number) => {
  const t = Math.min(Math.max((x - a) / (b - a), 0), 1);
  return t * t * (3 - 2 * t);
};

/** What depth does to a memory: `near`..`far` is where it fades into the dark, `floor` what is
 * left of it there, `lens` how close to the camera it goes away instead of filling the screen. */
export interface Depth {
  near: number;
  far: number;
  floor: number;
  lens: number;
}

/**
 * The depth of the picture for a camera `centre` away from the cloud's middle and `target` away
 * from what it looks at (`home`: the distance that shows everything). From outside, the cloud's
 * far side fades. Close in, the range follows the zoom: only what is about as near as the thing
 * looked at is bright, and the thousands of memories behind it sink back. With one fixed range
 * they all shone through at full strength.
 */
export function depthOf(centre: number, target: number, home: number): Depth {
  const out = smooth(0.14, 0.85, target / Math.max(home, 0.01));
  const mixed = (a: number, b: number) => a + (b - a) * out;
  return {
    near: Math.max(0.02, mixed(target * 1.2, centre - 0.55)),
    far: mixed(target * 2.5 + 0.12, centre + 1.25),
    floor: mixed(0.08, 0.16),
    lens: Math.min(0.6, Math.max(0.05, target * 0.45)),
  };
}

/** How much of a memory `dist` from the camera is left, 0..1 (as the shaders work it out). */
export function visibility(depth: Depth, dist: number): number {
  const fog = 1 - smooth(depth.near, depth.far, dist);
  return (depth.floor + (1 - depth.floor) * fog) * smooth(depth.lens * 0.3, depth.lens, dist);
}

// --- what search, filters and deletes do to each memory ------------------------------------------

export const NORMAL = 0;
export const MATCH = 1;
export const DIMMED = 2;
export const HIDDEN = 3;

/** One state per memory: normal, a search match, dimmed by a search, or hidden (deleted). */
export function nodeStates(
  count: number,
  matched: ReadonlySet<number> | null,
  hidden: ReadonlySet<number>,
): Float32Array {
  const out = new Float32Array(count);
  for (let i = 0; i < count; i++) {
    if (hidden.has(i)) out[i] = HIDDEN;
    else if (matched) out[i] = matched.has(i) ? MATCH : DIMMED;
    else out[i] = NORMAL;
  }
  return out;
}

// --- links and the light along them ---------------------------------------------------------------

/** Links drawn per memory in 3D: the depth lets a few more through than the flat picture. */
export function linksPerMemory3d(count: number): number {
  return count <= 300 ? 4 : count <= 800 ? 3 : 2;
}

/**
 * A picker for the links light travels along: stronger links more often. `random` gives 0..1.
 * Returns -1 when there is nothing to pick.
 */
export function linkPicker(edges: readonly GraphEdge[], indexes: readonly number[]) {
  const weights: number[] = [];
  let total = 0;
  for (const index of indexes) {
    total += strength(edges[index]);
    weights.push(total);
  }
  return (random: number): number => {
    if (!indexes.length) return -1;
    const at = random * total;
    let lo = 0;
    let hi = weights.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (weights[mid] < at) lo = mid + 1;
      else hi = mid;
    }
    return indexes[lo];
  };
}

// --- the small pictures (Home's card, the chat's Memory card) ---------------------------------
//
// They draw the whole bank, like the Memory page, so they look like it scaled down: every lump
// keeps all its memories and so its light. (An even sample of 2,500 thinned every lump ninefold,
// and the card showed a faint haze crossed by long links.) What changes with the size is only
// what a smaller canvas needs to give the same light per area.

/** The least a memory is drawn in a small picture, in CSS pixels: smaller ones become soft dots
 * this big with the light they would have had. */
export const PREVIEW_MIN_PX = 2.5;
/** The most links a small picture draws (the whole bank has about two per memory; on a GPU in
 * software they cost more than the memories). */
export const PREVIEW_LINES = 8000;
/** The Memory page's canvas height at 1440x900, in CSS pixels: a small picture's links are
 * dimmed by its height against this, the way they thin out when the page is scaled down. */
export const PAGE_HEIGHT = 780;

/**
 * The links a small picture draws, out of those the Memory page draws (`drawn`, indexes into
 * `edges`): at most `cap`, an even share (every k-th, so lumps and threads keep their mix), and
 * `boost`, how much brighter each must be for the share to give all their light (light =
 * strength times length in the layout).
 */
export function previewLines(
  drawn: readonly number[],
  edges: readonly GraphEdge[],
  positions: Float32Array,
  cap = PREVIEW_LINES,
): { drawn: number[]; boost: number } {
  if (drawn.length <= cap) return { drawn: [...drawn], boost: 1 };
  const light = (index: number) => {
    const [a, b] = edges[index];
    const length = Math.hypot(
      positions[a * 3] - positions[b * 3],
      positions[a * 3 + 1] - positions[b * 3 + 1],
      positions[a * 3 + 2] - positions[b * 3 + 2],
    );
    return strength(edges[index]) * (Number.isFinite(length) ? length : 0);
  };
  const step = drawn.length / cap;
  const kept = Array.from({ length: cap }, (_, k) => drawn[Math.floor(k * step)]);
  let all = 0;
  for (const index of drawn) all += light(index);
  let part = 0;
  for (const index of kept) part += light(index);
  return { drawn: kept, boost: part > 0 ? all / part : 1 };
}

/** How bright a small picture's links are against the page's: thinner by its height (a line is
 * one pixel wide at any size), times `boost` (previewLines), at most twice the page's. */
export function previewLineGain(height: number, boost: number): number {
  return Math.min(2, Math.min(1, Math.max(height, 1) / PAGE_HEIGHT) * boost);
}

/** How many sparks may travel at once, and how many new ones a second, for this many links. */
export function sparkBudget(links: number, motion: boolean): { slots: number; perSecond: number } {
  if (!motion || links === 0) return { slots: 0, perSecond: 0 };
  return { slots: 160, perSecond: Math.min(9, 1.5 + links / 120) };
}

// --- the camera --------------------------------------------------------------------------------

export const FOV = 50;

/** How far away the camera must be for a ball of radius `radius` to fit, with some margin. */
export function fitDistance(radius: number, aspect: number, fov = FOV): number {
  const vertical = (fov * Math.PI) / 360;
  const horizontal = Math.atan(Math.tan(vertical) * aspect);
  const half = Math.min(vertical, horizontal);
  return (radius / Math.sin(half)) * 1.04;
}

/**
 * How far away the camera must be for this cloud to fill the free part of the view, turned any
 * way round its upright axis (it turns by itself): `tanV` and `tanH` are the tangents of half the
 * free height and width. A ball around everything left most of a wide window empty, since a bank
 * is rarely as tall as it is wide.
 */
export function homeDistanceOf(positions: Float32Array, tanV: number, tanH: number, tilt = HOME_TILT): number {
  const count = Math.floor(positions.length / 3);
  if (!count) return 1.08 / Math.sin(Math.atan(Math.min(tanV, tanH)));
  const need: number[] = [];
  for (let i = 0; i < count; i++) {
    const across = Math.hypot(positions[i * 3], positions[i * 3 + 2]);
    const up = Math.abs(positions[i * 3 + 1]);
    // at its nearest to the camera a memory is `across` closer; it is widest a quarter turn later
    const wide = across / tanH + across * 0.25;
    const tall = (up * Math.cos(tilt) + across * Math.sin(tilt)) / tanV + across * 0.35;
    need.push(Math.max(wide, tall));
  }
  need.sort((a, b) => a - b);
  const at = need[Math.min(count - 1, Math.floor(count * 0.985))];
  return Math.min(Math.max(at * 1.12, 1.1), 1.08 / Math.sin(Math.atan(Math.min(tanV, tanH))) * 1.04);
}
/** How far above the cloud's middle the camera looks from, at home (radians). */
export const HOME_TILT = Math.atan2(0.32, Math.hypot(0.18, 1));

/**
 * How far from a memory the camera stops so that the memories it is linked to are in the picture
 * too: `needs` is, for each of them, the distance from which it is just inside the view. Most
 * (four in five) fit, with room for their words; one at the other end of the cloud does not push
 * the camera back out.
 */
export function neighbourDistance(needs: readonly number[], furthest: number): number {
  if (!needs.length) return furthest * 0.6;
  const sorted = [...needs].sort((a, b) => a - b);
  const reach = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.8))];
  return Math.min(furthest, Math.max(0.24, reach * 1.45));
}

/**
 * How close the camera goes to a memory it flies to: near enough to pick out its neighbours,
 * far enough to keep them on the screen; a little nearer in a crowded cloud.
 */
export function focusDistance(count: number): number {
  return Math.max(0.7, Math.min(1.3, 1.25 * Math.pow(300 / Math.max(count, 1), 1 / 6)));
}

/** Ease in and out, for camera flights. */
export function easeInOut(t: number): number {
  const k = Math.min(Math.max(t, 0), 1);
  return k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
}

/**
 * The memory under the pointer among projected points (x, y in pixels, z in -1..1 depth,
 * r the drawn radius in pixels): the closest to the pointer within its radius plus `slack`,
 * nearer the camera on a tie. Points with r <= 0 are skipped.
 */
export function pick3d(
  projected: Float32Array,
  x: number,
  y: number,
  slack: number,
  skip?: (index: number) => boolean,
  /** How visible each memory is, 0..1: one that has faded into the dark gives way. */
  visible?: ArrayLike<number>,
): number {
  let best = -1;
  let bestScore = Infinity;
  const count = Math.floor(projected.length / 4);
  for (let i = 0; i < count; i++) {
    const r = projected[i * 4 + 3];
    if (r <= 0 || skip?.(i)) continue;
    const dx = projected[i * 4] - x;
    const dy = projected[i * 4 + 1] - y;
    const reach = r + slack;
    const d2 = dx * dx + dy * dy;
    if (d2 > reach * reach) continue;
    // distance first; the depth breaks near-ties so the front memory wins
    const faded = visible ? 1 - Math.min(1, visible[i] * 1.6) : 0;
    const score = Math.sqrt(d2) / reach + projected[i * 4 + 2] * 0.15 + faded * 1.5;
    if (score < bestScore) {
      bestScore = score;
      best = i;
    }
  }
  return best;
}

// --- 3D or flat ----------------------------------------------------------------------------------

export type ViewKind = "3d" | "flat";

/**
 * Which picture to show: 3D when WebGL works, unless the person chose the flat one. `reason`
 * explains a flat picture the person did not choose.
 */
export function chooseView(
  webgl: boolean,
  preference: ViewKind | null,
  failed = false,
): { kind: ViewKind; reason: string | null } {
  if (failed) {
    return { kind: "flat", reason: "The 3D view stopped working here, so this is the flat map." };
  }
  if (!webgl) {
    return {
      kind: "flat",
      reason: "This window has no WebGL, so the memory is shown as a flat map instead of in 3D.",
    };
  }
  return { kind: preference ?? "3d", reason: null };
}

/** Whether WebGL works, tried on a throwaway canvas from `make` (document.createElement). */
export function hasWebGL(make: () => { getContext(kind: string, options?: unknown): unknown }): boolean {
  try {
    const canvas = make();
    const options = { failIfMajorPerformanceCaveat: false };
    const gl = (canvas.getContext("webgl2", options) ?? canvas.getContext("webgl", options)) as {
      getExtension?: (name: string) => { loseContext?: () => void } | null;
    } | null;
    if (!gl) return false;
    gl.getExtension?.("WEBGL_lose_context")?.loseContext?.();
    return true;
  } catch {
    return false;
  }
}

// --- the float -----------------------------------------------------------------------------------

/**
 * Every memory floats a little around its place, like dust in still air: per axis two sines
 * with the memory's own phases and speeds (periods 6 to 14 s), so no two move together and no
 * wave runs across the cloud. The same sums run on the GPU (`DRIFT_GLSL`) for the points and
 * both ends of every link, and here for picking, rings, sparks and the chat's flying dots, so
 * nothing comes loose from its memory. Size and brightness never change.
 */
export const DRIFT = {
  /** Slowest and fastest angular speeds: periods of 14 s and 6 s. */
  slow: (2 * Math.PI) / 14,
  fast: (2 * Math.PI) / 6,
  /** Weights of the two sines per axis; they add up to 1, so `amplitude` is the furthest. */
  first: 0.65,
  second: 0.35,
  /** Multipliers that spread one seed into speeds (w) and phases (p) per axis. */
  w1: [12.9898, 78.233, 37.719],
  w2: [93.989, 67.345, 24.123],
  p1: [43.758, 21.317, 59.113],
  p2: [17.231, 88.917, 31.457],
} as const;

const fract = (x: number) => x - Math.floor(x);

/** The float seed of memory `index`: 0..1, stable, and unrelated to where it sits. */
export function driftSeed(index: number): number {
  return jitter(index * 7 + 3);
}

/** How far memory `seed` has floated from its place at `time` seconds: x, y, z added to `out`
 * at `at` (or written into a new array). `amplitude` 0 keeps it still (Motion Reduced). */
export function drift(
  seed: number,
  time: number,
  amplitude: number,
  out: Float32Array | number[] = [0, 0, 0],
  at = 0,
): Float32Array | number[] {
  if (amplitude === 0) return out;
  const span = DRIFT.fast - DRIFT.slow;
  for (let axis = 0; axis < 3; axis++) {
    const w1 = DRIFT.slow + span * fract(seed * DRIFT.w1[axis]);
    const w2 = DRIFT.slow + span * fract(seed * DRIFT.w2[axis]);
    const p1 = 2 * Math.PI * fract(seed * DRIFT.p1[axis]);
    const p2 = 2 * Math.PI * fract(seed * DRIFT.p2[axis]);
    out[at + axis] +=
      amplitude * (DRIFT.first * Math.sin(time * w1 + p1) + DRIFT.second * Math.sin(time * w2 + p2));
  }
  return out;
}

const vec3 = (v: readonly number[]) => `vec3(${v.map((n) => n.toFixed(4)).join(", ")})`;

/** The same float in GLSL: `drift(seed)` uses the uniforms uTime, uMotion and uDrift. */
export const DRIFT_GLSL = /* glsl */ `
uniform float uDrift;
vec3 drift(float s) {
  vec3 w1 = ${DRIFT.slow.toFixed(6)} + ${(DRIFT.fast - DRIFT.slow).toFixed(6)} * fract(s * ${vec3(DRIFT.w1)});
  vec3 w2 = ${DRIFT.slow.toFixed(6)} + ${(DRIFT.fast - DRIFT.slow).toFixed(6)} * fract(s * ${vec3(DRIFT.w2)});
  vec3 p1 = 6.2831853 * fract(s * ${vec3(DRIFT.p1)});
  vec3 p2 = 6.2831853 * fract(s * ${vec3(DRIFT.p2)});
  return uMotion * uDrift * (${DRIFT.first.toFixed(2)} * sin(uTime * w1 + p1) + ${DRIFT.second.toFixed(2)} * sin(uTime * w2 + p2));
}`;

/**
 * How far memories float: a fifth of the typical distance from a memory to its nearest
 * neighbour (the median over up to 300 of them), so a lump stays a lump. 0 without memories.
 */
export function driftAmplitude(positions: Float32Array, share = 0.2): number {
  const count = Math.floor(positions.length / 3);
  if (count < 2) return 0;
  // the same layout (a kept graph opened again) never measures twice: for a whole bank this is
  // 300 x 22 000 distances
  const known = amplitudes.get(positions);
  if (known && known.share === share) return known.value;
  const value = measureAmplitude(positions, count, share);
  amplitudes.set(positions, { share, value });
  return value;
}

const amplitudes = new WeakMap<Float32Array, { share: number; value: number }>();

function measureAmplitude(positions: Float32Array, count: number, share: number): number {
  const step = Math.max(1, Math.floor(count / 300));
  const nearest: number[] = [];
  for (let i = 0; i < count; i += step) {
    let best = Infinity;
    for (let j = 0; j < count; j++) {
      if (j === i) continue;
      const dx = positions[i * 3] - positions[j * 3];
      const dy = positions[i * 3 + 1] - positions[j * 3 + 1];
      const dz = positions[i * 3 + 2] - positions[j * 3 + 2];
      const d = dx * dx + dy * dy + dz * dz;
      if (d > 0 && d < best) best = d;
    }
    if (best < Infinity) nearest.push(Math.sqrt(best));
  }
  if (!nearest.length) return 0;
  nearest.sort((a, b) => a - b);
  const median = nearest[Math.floor(nearest.length / 2)];
  // never so little it can't be seen, never so much a cluster smears
  return Math.min(0.03, Math.max(0.004, median * share));
}
