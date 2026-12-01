import { describe, expect, it } from "vitest";
import { QUIFF } from "./quiffData";
import { quiffBox } from "./quiff";
import {
  arcHeight,
  arcY,
  bodySize,
  CROUCH_MS,
  FADE_MS,
  feetOf,
  FLIGHT_MS,
  flightAt,
  flightMs,
  LAND_MS,
  poseBox,
} from "./quiffJump";

const from = { x: 400, y: 700 }; // the composer's agent picker
const to = { x: 260, y: 220 }; // under the first message

describe("Quiff's jump out of the composer", () => {
  it("crouches in the picker in the compact sprite, flies and lands in the full one", () => {
    const at = (t: number) => flightAt("jump", t, from, to, "compact");
    expect(at(0)).toMatchObject({ size: "compact", state: "crouch", index: 0, at: from });
    expect(at(CROUCH_MS - 1)).toMatchObject({ size: "compact", state: "crouch", index: 1 });
    // take-off: the full sprite at once, not a scaled compact one
    expect(at(CROUCH_MS)).toMatchObject({ size: "full", state: "air", index: 0 });
    expect(at(CROUCH_MS + FLIGHT_MS - 1)).toMatchObject({ size: "full", state: "air", index: 1 });
    expect(at(CROUCH_MS + FLIGHT_MS)).toMatchObject({ size: "full", state: "land", index: 0, at: to, done: false });
    expect(at(CROUCH_MS + FLIGHT_MS + LAND_MS)).toMatchObject({ state: "land", at: to, done: true });
    expect(flightMs("jump")).toBe(750);
  });

  it("flies a parabola that tops out 60 to 90 px over where it lands, then comes down onto it", () => {
    const H = arcHeight("jump", from, to);
    expect(H).toBeGreaterThanOrEqual(60);
    expect(H).toBeLessThanOrEqual(90);
    const path: { x: number; y: number }[] = [];
    for (let t = CROUCH_MS; t < CROUCH_MS + FLIGHT_MS; t += 5) path.push(flightAt("jump", t, from, to, "compact").at);
    const top = Math.min(...path.map((p) => p.y));
    expect(Math.abs(to.y - H - top)).toBeLessThanOrEqual(1);
    // the top comes before the end: the last stretch goes down
    const last = path.slice(-6).map((p) => p.y);
    expect(last[last.length - 1]).toBeGreaterThan(last[0]);
    for (let t = 0; t <= flightMs("jump"); t += 16) {
      const p = flightAt("jump", t, from, to, "compact").at;
      expect(Number.isInteger(p.x) && Number.isInteger(p.y)).toBe(true);
    }
  });

  it("hops lower, full size all the way, from under one answer to under the next message", () => {
    const a = { x: 260, y: 300 };
    const b = { x: 260, y: 420 };
    expect(arcHeight("hop", a, b)).toBeLessThan(arcHeight("jump", a, b));
    expect(flightAt("hop", 0, a, b, "full")).toMatchObject({ size: "full", state: "crouch" });
    // down to the new message: up a little first, over the start
    const ys: number[] = [];
    for (let i = 0; i <= 100; i++) ys.push(arcY(i / 100, a.y, b.y, arcHeight("hop", a, b)));
    expect(Math.min(...ys)).toBeCloseTo(a.y - arcHeight("hop", a, b), 0);
    expect(ys[ys.length - 1]).toBeCloseTo(b.y, 6);
  });

  it("only fades under Reduced motion: out where it stood, in where it goes", () => {
    const out = flightAt("fade", FADE_MS / 2, from, to, "compact", "thinking");
    expect(out).toMatchObject({ size: "compact", state: "idle", at: from });
    expect(out.opacity).toBeCloseTo(0.5);
    const into = flightAt("fade", FADE_MS * 1.5, from, to, "compact", "thinking");
    expect(into).toMatchObject({ size: "full", state: "thinking", index: 0, at: to });
    expect(into.opacity).toBeCloseTo(0.5);
    expect(flightAt("fade", FADE_MS * 2, from, to, "compact").done).toBe(true);
    // never anything but whole frames and the two places
    for (let t = 0; t <= FADE_MS * 2; t += 10) {
      const f = flightAt("fade", t, from, to, "compact");
      expect([from, to]).toContainEqual(f.at);
    }
  });

  it("puts the feet of every pose on the same point, so the body never slides", () => {
    const point = { x: 101, y: 202 };
    for (const size of ["full", "compact"] as const) {
      const [w, h] = bodySize(size);
      for (const state of ["idle", "crouch", "air", "land"] as const) {
        const box = poseBox(size, state, point, 2);
        const [ax, ay] = QUIFF[size][state].anchor;
        // the idle body's corner, from the pose's canvas corner and its anchor
        expect(box.left + ax * 2 + w).toBe(Math.round(point.x - w) + w);
        expect(box.top + ay * 2 + h * 2).toBe(point.y);
      }
    }
  });

  it("reads the feet from a Quiff on screen: the idle body's bottom centre in its box", () => {
    const box = quiffBox("full");
    const [w, h] = bodySize("full");
    const rect = { left: 10, top: 20, width: box[2] * 2, height: box[3] * 2 };
    expect(feetOf(rect, "full", box, 2)).toEqual({ x: 10 + (-box[0] + w / 2) * 2, y: 20 + (-box[1] + h) * 2 });
  });
});
