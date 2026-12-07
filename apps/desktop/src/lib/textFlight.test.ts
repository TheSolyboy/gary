import { describe, expect, it } from "vitest";
import { FLIGHT_MS, JITTER, SCATTER, SPREAD, flightPoint, litCells, targetOf, thin, travel, warmth } from "./textFlight";

/** A picture `width` by `height` with the given rectangles (x, y, w, h) fully covered. */
function drawn(width: number, height: number, boxes: [number, number, number, number][]): Uint8Array {
  const alpha = new Uint8Array(width * height);
  for (const [x, y, w, h] of boxes) for (let j = y; j < y + h; j++) for (let i = x; i < x + w; i++) alpha[j * width + i] = 255;
  return alpha;
}

describe("the text flight", () => {
  it("reads a picture of text as lit cells, in reading order", () => {
    // two lines of 10 px: a block on the right of the first, one on the left of the second
    const alpha = drawn(20, 20, [[12, 2, 4, 4], [2, 12, 4, 4]]);
    const cells = litCells(alpha, 20, 20, 2, 10);
    expect(cells).toHaveLength(8);
    // the first line comes first, though its block is further right
    expect(cells.slice(0, 4).every((c) => c.y < 10 && c.x >= 12)).toBe(true);
    expect(cells.slice(4).every((c) => c.y >= 10 && c.x < 6)).toBe(true);
    // within a line: left to right
    expect(cells[0].x).toBeLessThanOrEqual(cells[3].x);
    // a cell needs a third of its pixels covered: one pixel of four is not enough, two are
    expect(litCells(drawn(4, 4, [[0, 0, 1, 1]]), 4, 4, 2, 4)).toHaveLength(0);
    expect(litCells(drawn(4, 4, [[0, 0, 2, 1]]), 4, 4, 2, 4)).toHaveLength(1);
    expect(litCells(new Uint8Array(0), 0, 0, 2, 10)).toEqual([]);
  });

  it("sends each pixel to the same place in the new text", () => {
    expect(targetOf(0, 10, 10)).toBe(0);
    expect(targetOf(9, 10, 10)).toBe(9);
    // fewer or more cells to land on: still the same part of the text, never outside it
    expect(targetOf(0, 10, 5)).toBe(0);
    expect(targetOf(9, 10, 5)).toBe(4);
    expect(targetOf(9, 10, 40)).toBe(38);
    for (let i = 1; i < 50; i++) expect(targetOf(i, 50, 17)).toBeGreaterThanOrEqual(targetOf(i - 1, 50, 17));
    expect(targetOf(0, 0, 5)).toBe(-1);
    expect(targetOf(0, 5, 0)).toBe(-1);
  });

  it("lets the pixels go in reading order and lands them all", () => {
    const count = 200;
    for (let i = 0; i < count; i++) {
      expect(travel(0, i, count)).toBe(0);
      expect(travel(1, i, count)).toBe(1);
    }
    // part of the way through, the first pixels have come further than the last
    expect(travel(0.4, 0, count)).toBeGreaterThan(travel(0.4, count - 1, count));
    expect(travel(SPREAD * 0.5, count - 1, count)).toBe(0);
    // it never goes backwards, and never jumps: at 60 frames a second a pixel moves at most an eighth of its way
    const step = 1000 / 60 / FLIGHT_MS;
    for (const i of [0, 57, 199]) {
      let before = 0;
      for (let p = 0; p <= 1.0001; p += step) {
        const now = travel(Math.min(1, p), i, count);
        expect(now).toBeGreaterThanOrEqual(before);
        expect(now - before).toBeLessThan(0.14);
        before = now;
      }
    }
    expect(SPREAD + JITTER).toBeLessThan(0.6);
  });

  it("flies from the typed text to the message, straying only on the way", () => {
    const from = { x: 100, y: 500 };
    const to = { x: 300, y: 120 };
    for (const i of [0, 1, 99]) {
      expect(flightPoint(from, to, 0, i)).toEqual(from);
      const landed = flightPoint(from, to, 1, i);
      expect(landed.x).toBeCloseTo(to.x, 6);
      expect(landed.y).toBeCloseTo(to.y, 6);
      const mid = flightPoint(from, to, 0.5, i);
      expect(Math.abs(mid.x - 200)).toBeLessThanOrEqual(SCATTER);
      expect(Math.abs(mid.y - 310)).toBeLessThanOrEqual(SCATTER / 2);
    }
    // warm in the air, the text's own colour at both ends
    expect(warmth(0)).toBe(0);
    expect(warmth(1)).toBeCloseTo(0, 6);
    expect(warmth(0.5)).toBe(1);
  });

  it("never puts more pixels in the air than it may", () => {
    const many = Array.from({ length: 1000 }, (_, i) => i);
    const few = thin(many, 100);
    expect(few).toHaveLength(100);
    expect(few[0]).toBe(0);
    for (let i = 1; i < few.length; i++) expect(few[i]).toBeGreaterThan(few[i - 1]);
    expect(thin(many, 5000)).toBe(many);
  });
});
