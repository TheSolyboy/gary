import { describe, expect, it } from "vitest";
import type { MemoryBucket } from "./api";
import {
  KIND_ORDER,
  LINK_ORDER,
  allocate,
  bucketLabel,
  cellRow,
  documentRoute,
  documentTitle,
  isoSeconds,
  mergeBuckets,
  parts,
  periodLabel,
  stackCells,
} from "./homeMemory";

const bucket = (time: string, world: number, experience: number, observation: number): MemoryBucket => ({
  time,
  world,
  experience,
  observation,
});

describe("parts", () => {
  it("gives counts, shares and percents that add up to 100", () => {
    // bank gary on 24 Nov: 43 world, 8 experience, 133 observations
    const { total, parts: kinds } = parts({ world: 43, experience: 8, observation: 133 }, KIND_ORDER);
    expect(total).toBe(184);
    expect(kinds.map((p) => p.key)).toEqual(["world", "experience", "observation"]);
    expect(kinds.map((p) => p.percent)).toEqual([24, 4, 72]);
    expect(kinds.reduce((a, p) => a + p.percent, 0)).toBe(100);
    expect(kinds[2].share).toBeCloseTo(133 / 184);
  });

  it("never shows a part that is there as 0 %, and still adds up to 100", () => {
    // links in bank gary: causal is 15 of 3201
    const links = parts({ semantic: 1528, temporal: 494, entity: 1164, causal: 15 }, LINK_ORDER);
    expect(links.parts.map((p) => p.percent)).toEqual([48, 15, 36, 1]);
    const tiny = parts({ semantic: 9997, temporal: 1, entity: 1, causal: 1 }, LINK_ORDER);
    expect(tiny.parts.map((p) => p.percent)).toEqual([97, 1, 1, 1]);
    expect(tiny.parts.reduce((a, p) => a + p.percent, 0)).toBe(100);
  });

  it("is all zeros for an empty bank or a missing answer, and ignores unknown keys", () => {
    expect(parts(undefined, LINK_ORDER)).toEqual({
      total: 0,
      parts: LINK_ORDER.map((key) => ({ key, count: 0, share: 0, percent: 0 })),
    });
    expect(parts({ world: 2, other: 50 }, KIND_ORDER).total).toBe(2);
  });
});

describe("mergeBuckets", () => {
  const days = Array.from({ length: 90 }, (_, i) =>
    bucket(`2026-08-${String(i).padStart(2, "0")}`, i, 1, 0),
  );

  it("keeps short series as they are", () => {
    expect(mergeBuckets(days.slice(0, 7), 30)).toHaveLength(7);
  });

  it("adds neighbours together, grouping from the newest, and loses nothing", () => {
    const merged = mergeBuckets(days, 30);
    expect(merged).toHaveLength(30);
    expect(merged.reduce((a, b) => a + b.world, 0)).toBe(days.reduce((a, b) => a + b.world, 0));
    expect(merged.at(-1)).toEqual({ ...bucket(days[87].time, 87 + 88 + 89, 3, 0) });
    expect(mergeBuckets(days.slice(0, 31), 30)).toHaveLength(16); // 2 a column, the oldest alone
  });
});

describe("stackCells", () => {
  it("is empty for an empty bucket", () => {
    expect(stackCells(bucket("t", 0, 0, 0), 10, 5)).toEqual([null, null, null, null, null]);
  });

  it("is as tall as its share of the biggest bucket, stacked world, experience, observation", () => {
    const cells = stackCells(bucket("t", 43, 8, 133), 184, 10);
    expect(cells.filter(Boolean)).toHaveLength(10);
    expect(cells).toEqual([
      "world",
      "world",
      "experience",
      "observation",
      "observation",
      "observation",
      "observation",
      "observation",
      "observation",
      "observation",
    ]);
    const half = stackCells(bucket("t", 0, 0, 92), 184, 10);
    expect(half).toEqual([...Array(5).fill("observation"), ...Array(5).fill(null)]);
  });

  it("shows a small bucket with one cell, and the biggest kind when there is no room for all", () => {
    expect(stackCells(bucket("t", 1, 0, 0), 1000, 10)).toEqual(["world", ...Array(9).fill(null)]);
    expect(stackCells(bucket("t", 1, 1, 5), 1000, 10)[0]).toBe("observation");
    const two = stackCells(bucket("t", 5, 1, 4), 20, 4);
    expect(two.filter(Boolean)).toEqual(["world", "observation"]);
  });
});

describe("allocate and cellRow", () => {
  it("shares the cells by count, and every count that is there gets one", () => {
    expect(allocate([1528, 494, 1164, 15], 40)).toEqual([19, 6, 14, 1]);
    expect(allocate([1528, 494, 1164, 15], 40).reduce((a, b) => a + b, 0)).toBe(40);
    expect(allocate([0, 0, 0], 10)).toEqual([0, 0, 0]);
    expect(allocate([1, 1, 1], 2)).toEqual([1, 1, 0]);
  });

  it("lays the cells out in key order, then the empty ones", () => {
    expect(cellRow(["a", "b"], [1, 3], 4, 6)).toEqual(["a", "b", "b", "b", null, null]);
  });
});

describe("labels and links", () => {
  it("labels buckets by hour or by day", () => {
    expect(bucketLabel("2026-11-23T00:00:00+00:00", "day")).toBe("23 Nov");
    expect(bucketLabel("2026-11-23T14:00:00Z", "hour")).toMatch(/^\d\d:00$/);
    expect(bucketLabel("nonsense", "day")).toBe("");
    expect(periodLabel("7d")).toBe("last 7 days");
  });

  it("names a document by its Gary session, else by its id", () => {
    expect(documentTitle({ id: "s1", title: "Fix the bike", gary_session: true })).toEqual({
      text: "Fix the bike",
      plain: true,
    });
    expect(documentTitle({ id: "s1", title: null, gary_session: true }).text).toBe("Untitled session");
    expect(documentTitle({ id: "20261120_101745_dfb267", title: null, gary_session: false })).toEqual(
      { text: "20261120_101745_dfb267", plain: false },
    );
  });

  it("opens a Gary session, or Memory filtered to where the document came from", () => {
    const gary = { id: "s1", session: "s1", gary_session: true };
    expect(documentRoute(gary)).toEqual({ name: "chat", id: "s1" });
    const hermes = { id: "h1", session: "h1", gary_session: false };
    expect(documentRoute(hermes)).toEqual({ name: "memory", session: "h1" });
    expect(documentRoute({ id: "x", session: null, gary_session: false })).toEqual({
      name: "memory",
      session: null,
    });
  });

  it("reads ISO times as unix seconds", () => {
    expect(isoSeconds("2026-11-23T19:52:50.105636+00:00")).toBeCloseTo(1795463570.105, 2);
    expect(isoSeconds(null)).toBeNull();
    expect(isoSeconds("x")).toBeNull();
  });
});
