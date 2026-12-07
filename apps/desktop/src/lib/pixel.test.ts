import { describe, expect, it } from "vitest";
import {
  BAYER,
  DRAIN_MS,
  HOLD_MS,
  WAVE_BAND,
  WINDOW_GLOW,
  calmFactor,
  GLOW_RAMP,
  colourBytes,
  ditherFade,
  ditherLevel,
  paintGlow,
  glowAt,
  glowGrid,
  glowGridAt,
  hash,
  holdStep,
  segmentCount,
  segmentLevels,
  sweepLit,
  threshold,
  waveCell,
} from "./pixel";

describe("ordered dither", () => {
  it("has sixteen thresholds, each once, inside 0..1", () => {
    expect(BAYER).toHaveLength(16);
    expect(new Set(BAYER).size).toBe(16);
    expect(Math.min(...BAYER)).toBeGreaterThan(0);
    expect(Math.max(...BAYER)).toBeLessThan(1);
  });

  it("repeats every four cells", () => {
    expect(threshold(1, 2)).toBe(threshold(5, 6));
    expect(threshold(0, 0)).toBe(0.5 / 16);
  });

  it("lights more cells as the field grows, and none at zero", () => {
    const lit = (value: number) => {
      let n = 0;
      for (let y = 0; y < 16; y++)
        for (let x = 0; x < 16; x++) if (ditherLevel(value, x, y, 0, 4, 0) >= 0) n++;
      return n;
    };
    expect(lit(0)).toBe(0);
    expect(lit(0.25)).toBe(64);
    expect(lit(0.5)).toBe(128);
    expect(lit(1)).toBe(256);
  });

  it("picks a lighter step for a stronger field and stays inside the ramp", () => {
    expect(ditherLevel(0.2, 0, 0, 0, 4, 0)).toBe(0);
    expect(ditherLevel(0.99, 0, 0, 0, 4, 0)).toBe(3);
    expect(ditherLevel(5, 0, 0, 0, 4, 0)).toBe(3);
  });

  it("hash is stable and inside 0..1", () => {
    expect(hash(3, 4, 5)).toBe(hash(3, 4, 5));
    for (let i = 0; i < 50; i++) {
      const h = hash(i, i * 7, i * 13);
      expect(h).toBeGreaterThanOrEqual(0);
      expect(h).toBeLessThanOrEqual(1);
    }
  });
});

describe("the glow", () => {
  it("is strongest near a light and nothing far outside them", () => {
    const near = glowAt(WINDOW_GLOW, 0.58, 0.05, 0);
    const far = glowAt([[0.5, 0.5, 0.1, 0.1, 1]], 0.9, 0.9, 0);
    expect(near).toBeGreaterThan(0.2);
    expect(far).toBe(0);
  });

  it("keeps out of a calm rectangle and comes back a feather away", () => {
    const calm = [{ left: 100, top: 100, right: 300, bottom: 200 }];
    expect(calmFactor(150, 150, calm, 80)).toBe(0);
    expect(calmFactor(300, 150, calm, 80)).toBe(0);
    expect(calmFactor(340, 150, calm, 80)).toBeCloseTo(0.5);
    expect(calmFactor(380, 150, calm, 80)).toBe(1);
    expect(calmFactor(900, 900, calm, 80)).toBe(1);
    expect(calmFactor(5, 5, [], 80)).toBe(1);
  });

  it("the grid gives the same glow as the plain formula, and keeps only lit cells", () => {
    const grid = glowGrid(WINDOW_GLOW, 40, 25, 0.75);
    expect(grid.cells.length).toBeGreaterThan(0);
    expect(grid.cells.length).toBeLessThan(40 * 25);
    for (const t of [0, 3, 17.4])
      for (let i = 0; i < grid.cells.length; i += 7) {
        const x = grid.cells[i] % 40;
        const y = Math.floor(grid.cells[i] / 40);
        expect(glowGridAt(grid, i, t, 2)).toBeCloseTo(glowAt(WINDOW_GLOW, x / 40, y / 25, t, 0.75, 2), 4);
      }
  });

  it("the grid leaves out what a calm area takes", () => {
    const all = glowGrid(WINDOW_GLOW, 40, 25, 0.75);
    const none = glowGrid(WINDOW_GLOW, 40, 25, 0.75, () => 0);
    const half = glowGrid(WINDOW_GLOW, 40, 25, 0.75, (x) => (x < 20 ? 0 : 1));
    expect(none.cells.length).toBe(0);
    expect(half.cells.length).toBeLessThan(all.cells.length);
    expect([...half.cells].every((at) => at % 40 >= 20)).toBe(true);
  });

  it("a cell fades in above its threshold instead of popping", () => {
    expect(ditherFade(0.3, 0.5)).toBe(0);
    expect(ditherFade(0.5, 0.5)).toBe(0);
    expect(ditherFade(0.56, 0.5)).toBeCloseTo(0.5);
    expect(ditherFade(0.62, 0.5)).toBe(1);
    expect(ditherFade(0.9, 0.5)).toBe(1);
    // more light never makes a cell dimmer
    let before = 0;
    for (let v = 0.4; v < 0.8; v += 0.01) {
      const now = ditherFade(v, 0.5);
      expect(now).toBeGreaterThanOrEqual(before);
      before = now;
    }
  });

  it("paints only kept cells, and a thirtieth of a second later almost the same picture", () => {
    const ramp = GLOW_RAMP.map(colourBytes);
    const grid = glowGrid(WINDOW_GLOW, 60, 40, 0.75);
    const a = new Uint8ClampedArray(60 * 40 * 4);
    const b = new Uint8ClampedArray(60 * 40 * 4);
    paintGlow(grid, a, 3, ramp);
    paintGlow(grid, b, 3 + 1 / 30, ramp);
    const kept = new Set(grid.cells);
    let lit = 0;
    let biggestStep = 0;
    for (let i = 0; i < 60 * 40; i++) {
      if (a[i * 4 + 3]) {
        lit++;
        expect(kept.has(i)).toBe(true);
      }
      biggestStep = Math.max(biggestStep, Math.abs(a[i * 4 + 3] - b[i * 4 + 3]));
    }
    expect(lit).toBeGreaterThan(100);
    // no cell goes from dark to fully lit between two frames: that is what looked like a low frame rate
    expect(biggestStep).toBeLessThan(60);
    // and over a few seconds the picture does move
    paintGlow(grid, b, 6, ramp);
    expect(a.some((v, i) => v !== b[i])).toBe(true);
  });

  it("reads the ramp's colours as bytes", () => {
    expect(colourBytes("#c9701f")).toEqual([201, 112, 31, 255]);
    expect(colourBytes("rgba(120,52,14,.4)")).toEqual([120, 52, 14, 102]);
    expect(() => colourBytes("orange")).toThrow();
  });

  it("scales with the gain", () => {
    const a = glowAt(WINDOW_GLOW, 0.5, 0.2, 1, 1);
    const b = glowAt(WINDOW_GLOW, 0.5, 0.2, 1, 0.5);
    expect(b).toBeCloseTo(a / 2);
  });
});

describe("hold to approve", () => {
  it("fills in HOLD_MS while held", () => {
    let p = 0;
    for (let t = 0; t < HOLD_MS - 16; t += 16) p = holdStep(p, true, 16);
    expect(p).toBeLessThan(1);
    p = holdStep(p, true, 32);
    expect(p).toBe(1);
  });

  it("empties faster than it fills when let go, and stops at zero", () => {
    let p = 0.5;
    p = holdStep(p, false, DRAIN_MS / 2);
    expect(p).toBe(0);
    expect(holdStep(0, false, 100)).toBe(0);
  });

  it("segments go through three levels as the fill passes", () => {
    expect(segmentLevels(0, 4)).toEqual([0, 0, 0, 0]);
    expect(segmentLevels(0.1, 4)).toEqual([1, 0, 0, 0]);
    expect(segmentLevels(0.2, 4)).toEqual([2, 0, 0, 0]);
    expect(segmentLevels(0.25, 4)).toEqual([3, 0, 0, 0]);
    expect(segmentLevels(0.6, 4)).toEqual([3, 3, 1, 0]);
    expect(segmentLevels(1, 4)).toEqual([3, 3, 3, 3]);
    expect(segmentLevels(2, 4)).toEqual([3, 3, 3, 3]);
  });

  it("a wider bar has more segments, within limits", () => {
    expect(segmentCount(40)).toBe(8);
    expect(segmentCount(180)).toBe(20);
    expect(segmentCount(2000)).toBe(40);
  });
});

describe("the page wave", () => {
  it("is nothing ahead of the front and nothing behind the wave", () => {
    expect(waveCell(0.5, 0.3, 0.03).alpha).toBe(0);
    expect(waveCell(0.5, 0.5, 0.03).alpha).toBe(0);
    expect(waveCell(0.5, 0.5 + WAVE_BAND, 0.03).alpha).toBe(0);
    expect(waveCell(0.5, 2, 0.03).alpha).toBe(0);
  });

  it("is solid at its crest whatever the cell's threshold, so the cut under it is never seen", () => {
    for (const cellThreshold of [0.03, 0.5, 0.97])
      for (const off of [-0.08, 0, 0.08])
        expect(waveCell(0.5, 0.5 + WAVE_BAND * (0.5 + off), cellThreshold).alpha).toBe(1);
  });

  it("both edges are dithered: cells with a low threshold are lit, those with a high one are not", () => {
    for (const depth of [0.12, 0.88]) {
      const front = 0.5 + WAVE_BAND * depth;
      expect(waveCell(0.5, front, 0.03).alpha).toBe(1);
      expect(waveCell(0.5, front, 0.9).alpha).toBe(0);
      expect(waveCell(0.5, front, 0.03).depth).toBeCloseTo(depth);
    }
  });
});

describe("the sweep", () => {
  it("is dense at its head, thinner beside it and empty beyond the band", () => {
    const lit = (offset: number) => {
      let n = 0;
      for (let y = 0; y < 4; y++) for (let x = 0; x < 4; x++) if (sweepLit(x, y, x + offset, 12)) n++;
      return n;
    };
    expect(lit(0)).toBeGreaterThanOrEqual(15);
    expect(lit(6)).toBeLessThan(lit(0));
    expect(lit(6)).toBeGreaterThan(0);
    expect(lit(20)).toBe(0);
  });
});
