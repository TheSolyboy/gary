import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { ENDING, EndOfSpeech, TALK_OVER, TalkOver, dbOf, rmsOf, type EndEvent } from "./voiceEnd";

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

/**
 * The cases the desktop, the phone and the daemon's replay script share (tests/voice_ending_cases
 * .json, written by scripts/voice_ending_cases.py from the phone's trace of voice round four):
 * each must give exactly the events the Python detector gave, and each message must end soon
 * after he stopped talking.
 */
interface SharedCase {
  name: string;
  what: string;
  stops: number[];
  most_after: number;
  frames: number[];
  events: [string, number][];
}
const shared: { frame_ms: number; ending: Record<string, number>; cases: SharedCase[] } = JSON.parse(
  readFileSync(new URL("../../../../tests/voice_ending_cases.json", import.meta.url), "utf8"),
);

describe("the shared cases (desktop, phone and the replay script give the same events)", () => {
  it("has the same settings", () => {
    const camel = (key: string) => key.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase());
    const settings = Object.fromEntries(Object.entries(shared.ending).map(([k, v]) => [camel(k), v]));
    expect({ ...ENDING }).toEqual(settings);
  });

  for (const c of shared.cases) {
    it(`${c.name}: ${c.what}`, () => {
      const detector = new EndOfSpeech();
      const events: [string, number][] = [];
      c.frames.forEach((db, i) => {
        const event = detector.feed(db, shared.frame_ms);
        if (event) events.push([event, (i + 1) * shared.frame_ms]);
      });
      // each message he said ended, soon after he stopped
      const ends = events.filter(([e]) => e === "end").map(([, at]) => at);
      expect(ends.length, JSON.stringify(events)).toBe(c.stops.length);
      c.stops.forEach((stop, i) => {
        expect(ends[i]).toBeGreaterThanOrEqual(stop);
        expect(ends[i] - stop).toBeLessThanOrEqual(c.most_after);
      });
      expect(events).toEqual(c.events);
    });
  }
});

describe("talking over Gary", () => {
  /** Gary's playing level: words with pauses. */
  const gary = (i: number) => (i % 30 < 22 ? -24 + 4 * Math.sin(i * 0.7) : -80);
  const room = () => {
    const floor = new EndOfSpeech();
    for (let i = 0; i < 20; i++) floor.feed(-62, FRAME);
    return floor;
  };
  /** The echo: what Gary plays, `coupling` dB quieter, a frame late, with a little jitter. */
  const echo = (i: number, coupling: number) => Math.max(-62, gary(i - 1) - coupling + 2 * Math.sin(i * 1.9));

  it("does not trigger on Gary's own voice coming back from the speakers", () => {
    for (const coupling of [30, 18, 10, 6]) {
      const over = new TalkOver(room());
      let fired = 0;
      for (let i = 0; i < 1500; i++) if (over.feed(echo(i, coupling), gary(i), FRAME)) fired++;
      expect(fired, `echo ${coupling} dB below the playing`).toBe(0);
    }
  });

  it("does not trigger when the echo grows a little after it was learnt (the volume turned up)", () => {
    const over = new TalkOver(room());
    let fired = 0;
    for (let i = 0; i < 1500; i++) if (over.feed(echo(i, i < 100 ? 16 : 11), gary(i), FRAME)) fired++;
    expect(fired).toBe(0);
  });

  it("triggers soon when he talks over Gary, louder than the echo", () => {
    const over = new TalkOver(room());
    let at = -1;
    for (let i = 0; i < 600; i++) {
      const him = i >= 200 && i % 12 < 10 ? -14 : -80;
      if (over.feed(Math.max(echo(i, 16), him), gary(i), FRAME) && at < 0) at = i;
    }
    expect(at).toBeGreaterThanOrEqual(200);
    expect((at - 200) * FRAME).toBeLessThanOrEqual(500);
  });

  it("triggers on speech in a pause between Gary's sentences", () => {
    const over = new TalkOver(room());
    let at = -1;
    for (let i = 0; i < 600; i++) {
      const between = i >= 300 && i < 350; // Gary is quiet for a second
      const playing = between ? -80 : gary(i);
      const him = between ? -30 : -80;
      if (over.feed(Math.max(between ? -62 : echo(i, 16), him), playing, FRAME) && at < 0) at = i;
    }
    expect(at).toBeGreaterThan(300);
    expect((at - 300) * FRAME).toBeLessThanOrEqual(500);
  });

  it("learns nothing and says nothing during the first moments of an answer", () => {
    const over = new TalkOver(room());
    for (let i = 0; i < Math.round(TALK_OVER.learnMs / FRAME); i++) expect(over.feed(-10, gary(i), FRAME)).toBe(false);
  });
});
