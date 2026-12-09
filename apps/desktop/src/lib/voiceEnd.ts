/**
 * When a spoken message has ended, from the microphone's level frame by frame.
 *
 * Every number that decides it is in `ENDING`, the one place to tune it: a pause between words
 * or sentences must not end the recording, and the recording must not wait long after the
 * person is done. The level is compared with a noise floor that follows the room (it falls at
 * once to a quieter level and rises slowly), so a fan or a street does not count as speech.
 * A recording with too little speech in it (a cough, a click, a door) is dropped, not sent.
 */

export const ENDING = {
  /** A frame is speech when it is this many dB over the noise floor... */
  overFloorDb: 13,
  /** ...and louder than this at all. */
  quietestDb: -52,
  /** Once speaking, a frame still counts as speech this many dB lower (hysteresis). */
  holdDb: 5,
  /** This much speech in a row starts a message. */
  startMs: 120,
  /** This much quiet after speech ends it. Pauses between sentences are about 0.3 to 0.8 s. */
  endMs: 1100,
  /** A message with less speech than this in all is dropped. */
  leastSpeechMs: 300,
  /** A message ends at this length whatever. */
  longestMs: 120_000,
  /** The floor before anything is heard, and the range it may move in. */
  floorDb: -60,
  floorMinDb: -75,
  floorMaxDb: -28,
  /** How fast the floor rises towards a louder room, per second (a share of the gap). */
  floorRise: 0.35,
  /** The first this-many ms after the microphone opens only listen to the room. */
  warmMs: 300,
} as const;

export type Ending = typeof ENDING;

/** dB full scale of an RMS level (0..1); silence is -100. */
export function dbOf(rms: number): number {
  return rms > 1e-5 ? 20 * Math.log10(rms) : -100;
}

/** The RMS level (0..1) of samples in -1..1. */
export function rmsOf(samples: ArrayLike<number>): number {
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return samples.length ? Math.sqrt(sum / samples.length) : 0;
}

export type EndEvent = "start" | "end" | "drop" | null;

export class EndOfSpeech {
  floor: number;
  /** Speech has started (a message is being said). */
  speaking = false;
  /** Milliseconds of speech heard since the start. */
  voicedMs = 0;
  private run = 0;
  private quiet = 0;
  private length = 0;
  private warm = 0;
  private warmSum = 0;

  constructor(private readonly tune: Ending = ENDING) {
    this.floor = tune.floorDb;
  }

  /** One frame of `ms` milliseconds at `db`. Says when a message starts, ends, or is dropped. */
  feed(db: number, ms: number): EndEvent {
    const t = this.tune;
    if (this.warm < t.warmMs) {
      // the room: the floor is the average of the first frames
      this.warm += ms;
      this.warmSum += db * ms;
      this.floor = Math.max(t.floorMinDb, Math.min(t.floorMaxDb, this.warmSum / this.warm));
      return null;
    }
    const over = this.speaking ? t.overFloorDb - t.holdDb : t.overFloorDb;
    const voiced = db > t.quietestDb && db > this.floor + over;
    if (!voiced) this.follow(db, ms);
    if (!this.speaking) {
      this.run = voiced ? this.run + ms : 0;
      if (this.run >= t.startMs) {
        this.speaking = true;
        this.voicedMs = this.run;
        this.quiet = 0;
        this.length = this.run;
        return "start";
      }
      return null;
    }
    this.length += ms;
    if (voiced) {
      this.voicedMs += ms;
      this.quiet = 0;
    } else {
      this.quiet += ms;
    }
    if (this.quiet >= t.endMs || this.length >= t.longestMs) {
      const enough = this.voicedMs >= t.leastSpeechMs;
      this.reset();
      return enough ? "end" : "drop";
    }
    return null;
  }

  /** Whether what was heard so far is enough to send (push to talk ends on release). */
  enough(): boolean {
    return this.voicedMs >= this.tune.leastSpeechMs;
  }

  /** Forget the message (the floor is kept: it is the room). */
  reset(): void {
    this.speaking = false;
    this.voicedMs = 0;
    this.run = 0;
    this.quiet = 0;
    this.length = 0;
  }

  /** The floor drops to a quieter frame at once and creeps up towards a louder room. */
  private follow(db: number, ms: number): void {
    const t = this.tune;
    const level = Math.max(t.floorMinDb, Math.min(t.floorMaxDb, db));
    if (level < this.floor) this.floor = level;
    else this.floor += (level - this.floor) * Math.min(1, (t.floorRise * ms) / 1000);
  }
}
