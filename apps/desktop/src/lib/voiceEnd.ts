/**
 * When a spoken message has ended, from the microphone's level frame by frame.
 *
 * Every number that decides it is in `ENDING`, the one place to tune it (the phone's VoiceEnd.swift
 * and the daemon's gary/voice/ending.py are the same detector; tests/voice_ending_cases.json holds
 * frames and the events all three must give). A frame is speech when it is clearly over the room's
 * noise floor. The floor follows the room and is never below the quietest level of the last
 * `roomMs`, nor below a level that has held steady for `steadyMs`, so a fan, a car or a phone whose
 * gain rose stops counting as speech even while a message goes on. Inside a message a frame also
 * counts only when it is within `voiceRangeDb` of his own voice in that message, so music or a TV
 * well under his voice does not hold the message open, and a weak sound breaks a quiet spell only
 * when it lasts `burstMs`. A message ends after `endMs` with no speech. One with too little speech
 * in it (a cough, a click), or whose loudest part was never clearly over the room as it is at its
 * end (the room got louder and nobody spoke), is dropped, not sent.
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
  floorMaxDb: -22,
  /** How fast the floor rises towards a louder room, per second (a share of the gap). */
  floorRise: 0.35,
  /** The first this-many ms after the microphone opens only listen to the room. */
  warmMs: 300,
  /** The floor is never below the quietest level of this long... */
  roomMs: 2000,
  /** ...nor below a level that has held this long within `steadyDb` (a fan, a hum: speech is
   * never that even). */
  steadyMs: 1000,
  steadyDb: 8,
  /** In a message, a frame this far under his voice is not his speech (music, a TV). */
  voiceRangeDb: 18,
  /** In a message, a weaker sound breaks a quiet spell only after this much of it in a row. */
  burstMs: 100,
  /** His voice's level rises towards a louder frame this fast, and falls this many dB a second. */
  voiceRiseMs: 150,
  voiceFallDb: 3,
  /** A message's recording starts this long before its start was noticed. */
  leadMs: 600,
} as const;

export type Ending = { readonly [K in keyof typeof ENDING]: number };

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

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));

export class EndOfSpeech {
  floor: number;
  /** Speech has started (a message is being said). */
  speaking = false;
  /** Milliseconds of speech heard since the start. */
  voicedMs = 0;
  /** Milliseconds since the last speech, in a message. */
  quietMs = 0;
  /** Milliseconds since the start. */
  lengthMs = 0;
  /** His voice's level in this message (-100 before it is known), and its highest. */
  voice = -100;
  loudest = -100;
  private run = 0;
  private runTop = -100;
  private burst = 0;
  private warm = 0;
  private warmSum = 0;
  /** The last frames, oldest first, as [dB, ms]. */
  private room: [number, number][] = [];
  private roomMs = 0;

  constructor(private readonly tune: Ending = ENDING) {
    this.floor = tune.floorDb;
  }

  /** One frame of `ms` milliseconds at `db`. Says when a message starts, ends, or is dropped. */
  feed(db: number, ms: number): EndEvent {
    const t = this.tune;
    this.remember(db, ms);
    if (this.warm < t.warmMs) {
      // the room: the floor is the average of the first frames
      this.warm += ms;
      this.warmSum += db * ms;
      this.floor = clamp(this.warmSum / this.warm, t.floorMinDb, t.floorMaxDb);
      return null;
    }
    const over = this.speaking ? t.overFloorDb - t.holdDb : t.overFloorDb;
    let voiced = db > t.quietestDb && db > this.floor + over;
    if (this.speaking && db <= this.voice - t.voiceRangeDb) voiced = false;
    if (!voiced) this.follow(db, ms);
    // the room as it is now: never below its quietest level of the last roomMs, nor below a
    // level that has held steady for steadyMs
    const room = this.span(t.roomMs);
    if (room) this.floor = Math.max(this.floor, clamp(room[0], t.floorMinDb, t.floorMaxDb));
    const steady = this.span(t.steadyMs);
    if (steady && steady[1] - steady[0] <= t.steadyDb) {
      this.floor = Math.max(this.floor, clamp(steady[0], t.floorMinDb, t.floorMaxDb));
    }
    if (!this.speaking) {
      if (voiced) {
        this.run += ms;
        this.runTop = Math.max(this.runTop, db);
      } else {
        this.run = 0;
        this.runTop = -100;
      }
      if (this.run >= t.startMs) {
        this.speaking = true;
        this.voicedMs = this.run;
        this.quietMs = 0;
        this.lengthMs = this.run;
        this.voice = this.loudest = this.runTop;
        this.burst = this.run;
        return "start";
      }
      return null;
    }
    this.lengthMs += ms;
    if (voiced) {
      this.voicedMs += ms;
      this.burst += ms;
      // his voice breaks a quiet spell at once; a weaker sound (a beat under it, a click) only
      // when it goes on for a moment
      const strong = db > this.voice - t.voiceRangeDb / 2;
      this.quietMs = strong || this.burst >= t.burstMs ? 0 : this.quietMs + ms;
      if (this.voice <= -100) this.voice = db;
      else if (db > this.voice) this.voice += (db - this.voice) * Math.min(1, ms / t.voiceRiseMs);
      else this.voice = Math.max(db, this.voice - (t.voiceFallDb * ms) / 1000);
      this.loudest = Math.max(this.loudest, this.voice);
    } else {
      this.burst = 0;
      this.quietMs += ms;
    }
    if (this.quietMs >= t.endMs || this.lengthMs >= t.longestMs) {
      const heard = this.voicedMs >= t.leastSpeechMs;
      const clear = this.loudest > this.floor + t.overFloorDb - t.holdDb;
      this.reset();
      return heard && clear ? "end" : "drop";
    }
    return null;
  }

  /** He is already talking (he talked over Gary): a message has started. */
  begin(): void {
    const t = this.tune;
    this.speaking = true;
    this.voicedMs = t.startMs;
    this.quietMs = 0;
    this.lengthMs = t.startMs;
    this.voice = this.loudest = -100; // learnt from his next frames
    this.run = 0;
    this.burst = t.startMs;
    this.warm = t.warmMs;
  }

  /** Whether what was heard so far is enough to send (push to talk ends on release). */
  enough(): boolean {
    return this.voicedMs >= this.tune.leastSpeechMs;
  }

  /** Forget the message (the floor is kept: it is the room). */
  reset(): void {
    this.speaking = false;
    this.voicedMs = 0;
    this.quietMs = 0;
    this.lengthMs = 0;
    this.voice = -100;
    this.loudest = -100;
    this.run = 0;
    this.runTop = -100;
    this.burst = 0;
  }

  private remember(db: number, ms: number): void {
    this.room.push([db, ms]);
    this.roomMs += ms;
    const keep = Math.max(this.tune.roomMs, this.tune.steadyMs);
    while (this.room.length > 1 && this.roomMs - this.room[0][1] >= keep) this.roomMs -= this.room.shift()![1];
  }

  /** The quietest and loudest of the newest frames that make up `ms`, or null while fewer than
   * that were heard. */
  private span(ms: number): [number, number] | null {
    let low = 100;
    let high = -200;
    let seen = 0;
    for (let i = this.room.length - 1; i >= 0; i--) {
      const [db, length] = this.room[i];
      low = Math.min(low, db);
      high = Math.max(high, db);
      seen += length;
      if (seen >= ms) return [low, high];
    }
    return null;
  }

  /** The floor drops to a quieter frame at once and creeps up towards a louder room. */
  private follow(db: number, ms: number): void {
    const t = this.tune;
    const level = clamp(db, t.floorMinDb, t.floorMaxDb);
    if (level < this.floor) this.floor = level;
    else this.floor += (level - this.floor) * Math.min(1, (t.floorRise * ms) / 1000);
  }
}

/** Talking over Gary (Settings > Voice, off by default). */
export const TALK_OVER = {
  /** His voice in the microphone must be this many dB above the echo of Gary's... */
  overEchoDb: 9,
  /** ...for this long in all, within `windowMs`, to stop Gary. */
  needMs: 320,
  windowMs: 600,
  /** Gary's first this-many ms of each answer only teach how loud his echo is. */
  learnMs: 900,
  /** Gary counts as audible above this level. */
  audibleDb: -50,
} as const;

/**
 * Whether someone is talking over Gary, from the microphone's level and the level of what Gary
 * is playing, frame by frame. What comes out of the speakers comes back into the microphone (less
 * with the browser's echo cancellation): the first moments of each answer teach how much louder
 * or quieter that echo is than the playing (`gap`), and only sound clearly above that echo, or
 * speech in his pauses, counts. A steady room does not count either (the same floor as end of
 * speech).
 */
export class TalkOver {
  /** The mic's level minus the playing's while only the echo is heard (dB), learned. */
  gap = -40;
  private learnt = 0;
  private heard: number[] = [];
  private readonly floor: EndOfSpeech;

  constructor(
    floor: EndOfSpeech,
    private readonly tune = TALK_OVER,
  ) {
    this.floor = floor;
  }

  /** A new answer starts playing: learn its echo again. */
  reset(): void {
    this.learnt = 0;
    this.gap = -40;
    this.heard = [];
  }

  /** One frame: true when he is talking over Gary. */
  feed(micDb: number, garyDb: number, ms: number): boolean {
    const t = this.tune;
    const audible = garyDb > t.audibleDb;
    if (this.learnt < t.learnMs) {
      // the loudest echo seen while Gary is audible (he is not expected to talk at once)
      if (audible) {
        this.gap = Math.max(this.gap, micDb - garyDb);
        this.learnt += ms;
      }
      return false;
    }
    const room = this.floor.floor + ENDING.overFloorDb;
    const echo = audible ? garyDb + this.gap + t.overEchoDb : -Infinity;
    const voiced = micDb > ENDING.quietestDb && micDb > room && micDb > echo;
    this.heard.push(voiced ? ms : 0, ms);
    // keep `windowMs` of frames
    let span = 0;
    for (let i = this.heard.length - 1; i >= 1; i -= 2) span += this.heard[i];
    while (span > t.windowMs && this.heard.length > 2) span -= this.heard.splice(0, 2)[1];
    let voicedMs = 0;
    for (let i = 0; i < this.heard.length; i += 2) voicedMs += this.heard[i];
    return voicedMs >= t.needMs;
  }
}
