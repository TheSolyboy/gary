/**
 * Where a memory goes in the 3D cloud when its place in the whole bank is not known yet (the
 * chat's Memory card: a memory saved after the graph was read). Kept apart from memoryFlow.ts so
 * graphStore.ts can use it without the two importing each other.
 */

/** A small stable hash of a string into 0..1 for `salt`. */
export function hash01(text: string, salt = 0): number {
  let h = 2166136261 ^ salt;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  h ^= h >>> 13;
  h = Math.imul(h, 0x5bd1e995);
  h ^= h >>> 15;
  return (h >>> 0) / 4294967296;
}

/**
 * Where a memory that the drawn graph did not have goes in the 3D cloud: inside the unit ball,
 * by its id, so the same memory always lands on the same spot. Its real links are not known
 * here, so its place says nothing about them (the Memory screen lays it out by its links).
 */
export function placeOf(id: string): [number, number, number] {
  const u = hash01(id, 1) * 2 - 1;
  const angle = hash01(id, 2) * Math.PI * 2;
  const radius = 0.3 + 0.5 * hash01(id, 3);
  const ring = Math.sqrt(1 - u * u);
  return [radius * ring * Math.cos(angle), radius * u, radius * ring * Math.sin(angle)];
}
