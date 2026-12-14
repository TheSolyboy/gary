import { describe, expect, it } from "vitest";
import { CAPTURE_RATE, Capture, wav } from "./voiceCapture";

/** `seconds` of a constant `value` at 48 kHz. */
const level = (seconds: number, value: number) => new Float32Array(Math.round(seconds * 48_000)).fill(value);

/** The samples of a WAV this module wrote. */
function samples(file: Uint8Array): number[] {
  const view = new DataView(file.buffer, file.byteOffset, file.byteLength);
  const out: number[] = [];
  for (let at = 44; at < file.length; at += 2) out.push(view.getInt16(at, true) / 32767);
  return out;
}

describe("the microphone's sound, kept without gaps", () => {
  it("writes a 16 kHz mono WAV", () => {
    const file = wav(Int16Array.from([0, 32767, -32767]), CAPTURE_RATE);
    const view = new DataView(file.buffer);
    expect(new TextDecoder().decode(file.slice(0, 4))).toBe("RIFF");
    expect(new TextDecoder().decode(file.slice(8, 16))).toBe("WAVEfmt ");
    expect(view.getUint32(24, true)).toBe(16_000);
    expect(view.getUint16(22, true)).toBe(1);
    expect(view.getUint32(40, true)).toBe(6);
    expect(file.length).toBe(50);
  });

  it("nothing is recorded before a message starts", () => {
    const capture = new Capture(48_000, 600);
    capture.push(level(2, 0.1));
    expect(capture.recording).toBe(false);
    expect(capture.finish()).toBeNull();
  });

  it("a message carries the moment just before its start was noticed", () => {
    const capture = new Capture(48_000, 600);
    capture.push(level(2, 0.1)); // the room
    capture.push(level(0.3, 0.5)); // his first syllable, before the start is noticed
    capture.begin();
    capture.push(level(1, 0.5));
    const heard = samples(capture.finish()!);
    // 0.6 s of lead (0.3 s of room, 0.3 s of his first syllable) and the second after it
    expect(heard.length).toBe(Math.round(1.6 * CAPTURE_RATE));
    expect(heard[0]).toBeCloseTo(0.1, 3);
    expect(heard[Math.round(0.3 * CAPTURE_RATE) + 1]).toBeCloseTo(0.5, 3);
    expect(heard[heard.length - 1]).toBeCloseTo(0.5, 3);
  });

  it("is kept at 16 kHz from any microphone rate", () => {
    for (const rate of [48_000, 44_100, 16_000, 8_000]) {
      const capture = new Capture(rate, 0);
      capture.begin();
      for (let i = 0; i < 10; i++) capture.push(new Float32Array(rate / 10).fill(0.25));
      const heard = samples(capture.finish()!);
      expect(Math.abs(heard.length - CAPTURE_RATE), `${rate}`).toBeLessThanOrEqual(1);
      expect(heard.every((v) => Math.abs(v - 0.25) < 0.001)).toBe(true);
    }
  });

  it("one message after another: each is its own recording, the sound between them is the next one's lead", () => {
    const capture = new Capture(48_000, 600);
    capture.begin();
    capture.push(level(1, 0.2));
    const first = samples(capture.finish()!);
    capture.push(level(0.5, 0.4)); // he goes on while the first is on its way
    capture.begin();
    capture.push(level(1, 0.4));
    const second = samples(capture.finish()!);
    expect(first.length).toBe(CAPTURE_RATE);
    // the lead holds what came after the first ended: 0.1 s of it, then the 0.5 s he said
    expect(second.length).toBe(Math.round(1.6 * CAPTURE_RATE));
    expect(second[0]).toBeCloseTo(0.2, 3);
    expect(second[Math.round(0.1 * CAPTURE_RATE) + 1]).toBeCloseTo(0.4, 3);
  });

  it("drop throws the recording away and the lead goes on", () => {
    const capture = new Capture(48_000, 600);
    capture.begin();
    capture.push(level(1, 0.3));
    capture.drop();
    expect(capture.recording).toBe(false);
    expect(capture.finish()).toBeNull();
    capture.begin();
    expect(samples(capture.finish()!).length).toBe(Math.round(0.6 * CAPTURE_RATE));
  });
});
