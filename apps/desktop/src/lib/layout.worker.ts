/// <reference lib="webworker" />
/**
 * The 3D layout (clusters.ts via layout3d) of a whole bank off the main thread: 22 000 memories
 * take about a second, which would freeze the window. Gets `{ id, count, edges }`, answers
 * `{ id, points }` with the positions (transferred, not copied).
 */
import type { GraphEdge } from "./api";
import { layout3d } from "./graph3d";

self.onmessage = (event: MessageEvent<{ id: number; count: number; edges: GraphEdge[] }>) => {
  const { id, count, edges } = event.data;
  const points = layout3d(count, edges);
  (self as unknown as Worker).postMessage({ id, points }, [points.buffer]);
};
