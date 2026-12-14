/**
 * The microphone's sound, kept without gaps for as long as voice mode hears him, cut into one
 * recording per message: each starts `leadMs` before its start was noticed (the first syllable
 * is already over by then) and ends when it is finished. Samples come in at the microphone's rate
 * and are kept at 16 kHz, mono, 16 bits (a WAV file: 32 KB a second, what speech to text needs).
 * Pure, so it is tested without a browser; lib/voiceAudio.ts feeds it.
 */

export const CAPTURE_RATE = 16_000;
/** A recording stops growing at this length (end of speech ends a message at 120 s). */
const LONGEST_S = 130;

export class Capture {
  /** The last `leadMs`, kept all the time. */
  private readonly lead: Int16Array;
  private leadAt = 0;
  private leadFilled = 0;
  /** The recording, while there is one. */
  private parts: Int16Array[] | null = null;
  private length = 0;
  /** Resampling: how many input samples make one output sample, and what is left over. */
  private readonly step: number;
  private carry = 0;
  private sum = 0;
  private count = 0;
  private last = 0;

  constructor(
    readonly inputRate: number,
    leadMs: number,
  ) {
    this.lead = new Int16Array(Math.round((leadMs / 1000) * CAPTURE_RATE));
    this.step = inputRate / CAPTURE_RATE;
  }

  /** Samples from the microphone (-1..1, at `inputRate`). */
  push(samples: ArrayLike<number>): void {
    const out: number[] = [];
    // each output sample is the mean of the input samples it covers (a box filter: enough to
    // keep the hiss above 8 kHz out of the voice)
    for (let i = 0; i < samples.length; i++) {
      this.sum += samples[i];
      this.count++;
      this.carry += 1;
      // (a microphone slower than 16 kHz gives each of its samples more than once)
      while (this.carry >= this.step) {
        this.carry -= this.step;
        if (this.count) this.last = this.sum / this.count;
        out.push(this.last);
        this.sum = 0;
        this.count = 0;
      }
    }
    if (!out.length) return;
    const pcm = Int16Array.from(out, (v) => Math.round(Math.max(-1, Math.min(1, v)) * 32767));
    if (this.parts && this.length < LONGEST_S * CAPTURE_RATE) {
      this.parts.push(pcm);
      this.length += pcm.length;
    }
    for (const value of pcm) {
      if (!this.lead.length) break;
      this.lead[this.leadAt] = value;
      this.leadAt = (this.leadAt + 1) % this.lead.length;
      this.leadFilled = Math.min(this.lead.length, this.leadFilled + 1);
    }
  }

  /** A recording starts, with the last `leadMs` before now in it. */
  begin(): void {
    const first = new Int16Array(this.leadFilled);
    const start = (this.leadAt - this.leadFilled + this.lead.length) % Math.max(1, this.lead.length);
    for (let i = 0; i < this.leadFilled; i++) first[i] = this.lead[(start + i) % this.lead.length];
    this.parts = first.length ? [first] : [];
    this.length = first.length;
  }

  get recording(): boolean {
    return this.parts !== null;
  }

  /** The recording so far, in seconds. */
  get seconds(): number {
    return this.length / CAPTURE_RATE;
  }

  /** End the recording and hand it over as a WAV file (null when nothing was recorded). */
  finish(): Uint8Array | null {
    const parts = this.parts;
    this.parts = null;
    if (!parts || !this.length) return null;
    const pcm = new Int16Array(this.length);
    let at = 0;
    for (const part of parts) {
      pcm.set(part.subarray(0, Math.min(part.length, pcm.length - at)), at);
      at += part.length;
      if (at >= pcm.length) break;
    }
    this.length = 0;
    return wav(pcm, CAPTURE_RATE);
  }

  /** End the recording and throw it away. */
  drop(): void {
    this.parts = null;
    this.length = 0;
  }
}

/** 16-bit mono PCM as a WAV file. */
export function wav(pcm: Int16Array, rate: number): Uint8Array {
  const bytes = new Uint8Array(44 + pcm.length * 2);
  const view = new DataView(bytes.buffer);
  const text = (at: number, s: string) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + pcm.length * 2, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, pcm.length * 2, true);
  for (let i = 0; i < pcm.length; i++) view.setInt16(44 + i * 2, pcm[i], true);
  return bytes;
}
