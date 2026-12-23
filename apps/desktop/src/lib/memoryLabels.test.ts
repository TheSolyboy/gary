import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { crosses, labelRect, labelText, mostLabels, placeLabels, type LabelWish, type Rect } from "./memoryLabels";

const VIEW: Rect = { left: 0, top: 0, right: 800, bottom: 600 };
const wish = (index: number, x: number, y: number, more: Partial<LabelWish> = {}): LabelWish => ({
  index,
  x,
  y,
  r: 6,
  score: 1,
  width: 120,
  height: 32,
  ...more,
});
const room = (more = {}) => ({ view: VIEW, taken: [], dots: [], ...more });
const boxOf = (w: LabelWish, side: Parameters<typeof labelRect>[5], gap: number) => labelRect(w.x, w.y, w.r, w.width, w.height, side, gap);
const apart = (a: Rect, b: Rect) => a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top;

describe("labelText", () => {
  it("leaves the engine's notes out and cuts at a word", () => {
    expect(labelText({ text: "Nora has a bike. | When: in April | Involving: Nora" })).toBe("Nora has a bike.");
    const cut = labelText({ text: "The restore test from November failed because the key was missing" });
    expect(cut.length).toBeLessThanOrEqual(50);
    expect(cut).toBe("The restore test from November failed because the…");
  });
  it("never ends in a comma or a space before the dots, and copes with one endless word", () => {
    expect(labelText({ text: "one two three, four" }, 15)).toBe("one two three…");
    expect(labelText({ text: "x".repeat(200) }, 20)).toHaveLength(20);
    expect(labelText({ text: "" })).toBe("");
  });
});

describe("placeLabels", () => {
  it("puts words to the right, and to the left where the right is full", () => {
    expect(placeLabels([wish(0, 100, 100)], room(), 9)).toEqual([{ index: 0, side: "right", gap: 7 }]);
    expect(placeLabels([wish(0, 780, 100)], room(), 9)).toEqual([{ index: 0, side: "left", gap: 7 }]);
  });
  it("never lets words overlap, cover a dot, or lie under what is over the picture", () => {
    const wishes = Array.from({ length: 60 }, (_, i) => wish(i, 60 + (i % 10) * 70, 60 + Math.floor(i / 10) * 80, { score: 60 - i }));
    const taken: Rect[] = [{ left: 0, top: 0, right: 190, bottom: 130 }];
    const dots = wishes.map(({ index, x, y, r }) => ({ index, x, y, r }));
    const placed = placeLabels(wishes, room({ taken, dots }), 60);
    expect(placed.length).toBeGreaterThan(3);
    const boxes = placed.map((p) => ({ index: p.index, box: boxOf(wishes[p.index], p.side, p.gap) }));
    boxes.forEach(({ index, box }, k) => {
      for (const other of boxes.slice(k + 1)) expect(apart(box, other.box)).toBe(true);
      expect(apart(box, taken[0])).toBe(true);
      for (const d of dots) {
        if (d.index === index) continue;
        expect(apart(box, { left: d.x - d.r, right: d.x + d.r, top: d.y - d.r, bottom: d.y + d.r })).toBe(true);
      }
    });
  });
  it("stands further out, with room for a line back, when the dot is in the middle of its topic", () => {
    const ring = Array.from({ length: 8 }, (_, i) => ({
      index: i + 1, x: 400 + 24 * Math.cos((i * Math.PI) / 4 + Math.PI / 8), y: 300 + 24 * Math.sin((i * Math.PI) / 4 + Math.PI / 8), r: 4,
    }));
    const [spot] = placeLabels([wish(0, 400, 300)], room({ dots: ring }), 9);
    expect(spot.gap).toBeGreaterThan(7);
  });
  it("serves the best first, at most as many as asked, and says nothing twice", () => {
    const wishes = [wish(0, 100, 100), wish(1, 100, 300, { score: 9 }), wish(2, 400, 300, { score: 5 })];
    expect(placeLabels(wishes, room(), 2).map((p) => p.index)).toEqual([1, 2]);
    const same = [wish(0, 100, 100, { text: "a" }), wish(1, 400, 400, { text: "a" })];
    expect(placeLabels(same, room(), 9)).toHaveLength(1);
  });
  it("turns away from a link, goes without words where every side is crossed, and else keeps its side", () => {
    const star = Array.from({ length: 72 }, (_, i): [number, number, number, number] => [
      300, 300, 300 + 400 * Math.cos((i * Math.PI) / 36), 300 + 400 * Math.sin((i * Math.PI) / 36),
    ]);
    expect(placeLabels([wish(0, 300, 300)], room({ lines: star }), 9)).toEqual([]);
    // one link in the way on every side, and nothing else to read: across it is better than nothing
    const cross: [number, number, number, number][] = [[0, 300, 800, 300], [300, 0, 300, 600], [0, 0, 600, 600], [0, 600, 600, 0]];
    expect(placeLabels([wish(0, 300, 300)], room({ lines: cross }), 9)).toHaveLength(1);
    const line: [number, number, number, number] = [300, 300, 700, 300];
    expect(placeLabels([wish(0, 300, 300)], room({ lines: [line] }), 9)[0].side).toBe("left");
    expect(placeLabels([wish(0, 300, 300, { side: "below" })], room(), 9)[0].side).toBe("below");
  });
  it("shows a few on a phone and never a wall", () => {
    expect(mostLabels(390, 400)).toBe(4);
    expect(mostLabels(3000, 2000)).toBe(16);
  });
});

describe("crosses", () => {
  const box: Rect = { left: 10, top: 10, right: 20, bottom: 20 };
  it("knows a line through a box from one beside it", () => {
    expect(crosses([0, 15, 30, 15], box)).toBe(true);
    expect(crosses([15, 0, 15, 30], box)).toBe(true);
    expect(crosses([12, 12, 14, 14], box)).toBe(true);
    expect(crosses([0, 0, 30, 5], box)).toBe(false);
    expect(crosses([0, 25, 30, 25], box)).toBe(false);
  });
});

describe("the iPhone's page", () => {
  it("draws the words with the same rules as the app", () => {
    const at = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
    const css = at("../styles.css");
    const start = css.indexOf("\n.mlabels {") + 1;
    const block = css.slice(start, css.indexOf("\n.mtip {")).trim();
    expect(block).toContain(".mlab.on");
    expect(at("../../../ios/memory-stage/page.html")).toContain(block);
  });
});
