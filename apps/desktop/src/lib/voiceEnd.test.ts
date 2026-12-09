import { describe, expect, it } from "vitest";
import { ENDING, EndOfSpeech, dbOf, rmsOf, type EndEvent } from "./voiceEnd";

const FRAME = 20;

/** A level sequence: [dB, milliseconds] parts, as 20 ms frames. */
function levels(...parts: [number, number][]): number[] {
  return parts.flatMap(([db, ms]) => Array.from({ length: Math.round(ms / FRAME) }, () => db));
}

/** Words: loud syllables with short dips between them, `ms` long in all. */
function words(ms: number, loud = -22, dip = -40): number[] {
  const out: number[] = [];
  for (let t = 0; t < ms; t += FRAME) out.push(t % 240 < 180 ? loud : dip);
  return out;
}

/** Feed a sequence; the events with the time (ms) they came at. */
function run(sequence: number[], detector = new EndOfSpeech()): [EndEvent, number][] {
  const out: [EndEvent, number][] = [];
  sequence.forEach((db, i) => {
    const event = detector.feed(db, FRAME);
    if (event) out.push([event, (i + 1) * FRAME]);
  });
  return out;
}

describe("when a spoken message ends", () => {
  it("starts on speech and ends a little over a second after it stops", () => {
    const events = run([...levels([-70, 500]), ...words(1500), ...levels([-70, 3000])]);
    expect(events.map((e) => e[0])).toEqual(["start", "end"]);
    expect(events[0][1]).toBeLessThan(500 + 200);
    // ends ENDING.endMs after the last speech, not later
    const lastSpeech = 500 + 1500 - 60;
    expect(events[1][1] - lastSpeech).toBeGreaterThanOrEqual(ENDING.endMs);
    expect(events[1][1] - lastSpeech).toBeLessThanOrEqual(ENDING.endMs + 120);
  });

  it("does not cut a speaker off at a pause between sentences", () => {
    const events = run([
      ...levels([-70, 300]),
      ...words(1200),
      ...levels([-70, 700]), // a breath between sentences
      ...words(900),
      ...levels([-70, 850]), // a longer think
      ...words(600),
      ...levels([-70, 2000]),
    ]);
    expect(events.map((e) => e[0])).toEqual(["start", "end"]);
    expect(events[1][1]).toBeGreaterThan(300 + 1200 + 700 + 900 + 850 + 600);
  });

  it("drops a recording with no speech in it: silence never starts a message", () => {
    expect(run(levels([-100, 10_000]))).toEqual([]);
    expect(run(levels([-70, 10_000]))).toEqual([]);
  });

  it("a click starts nothing, and a cough is dropped, not sent", () => {
    expect(run([...levels([-70, 500]), ...levels([-15, 60]), ...levels([-70, 2000])])).toEqual([]);
    const cough = run([...levels([-70, 500]), ...levels([-15, 200]), ...levels([-70, 2000])]);
    expect(cough.map((e) => e[0])).toEqual(["start", "drop"]);
  });

  it("follows a noisy room: a steady fan is not speech, a voice over it is", () => {
    const fan = levels([-38, 6000]);
    const detector = new EndOfSpeech();
    expect(run(fan, detector)).toEqual([]);
    expect(detector.floor).toBeGreaterThan(-42);
    const events = run([...words(1500, -12, -30), ...levels([-38, 2500])], detector);
    expect(events.map((e) => e[0])).toEqual(["start", "end"]);
  });

  it("ends a message that goes on and on at the longest length", () => {
    const events = run([...levels([-70, 400]), ...words(ENDING.longestMs + 2000)]);
    expect(events[1]).toEqual(["end", 400 + ENDING.longestMs]);
  });

  it("push to talk: says whether enough was heard", () => {
    const detector = new EndOfSpeech();
    run(levels([-70, 400], [-20, 140]), detector);
    expect(detector.speaking).toBe(true);
    expect(detector.enough()).toBe(false);
    run(levels([-20, 400]), detector);
    expect(detector.enough()).toBe(true);
    detector.reset();
    expect(detector.enough()).toBe(false);
  });

  it("listens to the room for a moment before anything can start", () => {
    const detector = new EndOfSpeech();
    expect(run(levels([-20, ENDING.warmMs]), detector)).toEqual([]);
    expect(detector.floor).toBe(ENDING.floorMaxDb);
  });

  it("measures levels", () => {
    expect(dbOf(1)).toBe(0);
    expect(dbOf(0)).toBe(-100);
    expect(Math.round(dbOf(0.1))).toBe(-20);
    expect(rmsOf([1, -1, 1, -1])).toBe(1);
    expect(rmsOf([])).toBe(0);
  });
});
