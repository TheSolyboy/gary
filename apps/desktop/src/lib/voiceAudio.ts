/**
 * Voice mode's sound: the microphone (its level, its spectrum, and recordings cut from its sound
 * kept without gaps) and the speaker
 * (Gary's answer played as it streams, with its level and spectrum too, for the visualizer).
 *
 * Playing: where the webview has Media Source for audio/mpeg (Chromium, WebView2, WKWebView on
 * macOS, WebKitGTK), the bytes of each sentence go into one audio element as they arrive, so a
 * sentence starts before its clip is complete. Elsewhere (Safari on an iPhone before Managed
 * Media Source) each sentence is played when its clip has arrived, decoded by Web Audio. Both go
 * through one analyser. Everything starts inside the tap that opened voice mode (`unlock`), so
 * browsers that block sound until a gesture let it play.
 */

import { Capture } from "./voiceCapture";
import { ENDING, dbOf, rmsOf } from "./voiceEnd";

/** The visualizer's view of a sound: its level (eased, and as it is this instant) and its
 * spectrum, each 0..1. */
export interface Sound {
  level: number;
  instant: number;
  bands: Float32Array;
}

export const BANDS = 40;
/** The voice's range, for the bands (log spaced). */
const LOW_HZ = 90;
const HIGH_HZ = 7000;

export function silence(): Sound {
  return { level: 0, instant: 0, bands: new Float32Array(BANDS) };
}

/** 0..1 for a level in dB: -54 dB and below (a quiet room) is 0, -14 dB and above 1. */
export function levelOf(db: number): number {
  return Math.max(0, Math.min(1, (db + 54) / 40));
}

type Ctx = AudioContext;
let shared: Ctx | null = null;

function audioContext(): Ctx {
  if (!shared || shared.state === "closed") {
    const Make = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    shared = new Make();
  }
  return shared;
}

/** Reads an analyser into a Sound, smoothed so it moves like a voice, not like noise. */
class Listener {
  readonly sound = silence();
  private readonly time: Float32Array<ArrayBuffer>;
  private readonly freq: Uint8Array<ArrayBuffer>;
  private readonly edges: number[];
  /** The loudest band lately, falling slowly: the spectrum is shown against it. */
  private peak = 0.4;

  constructor(readonly analyser: AnalyserNode) {
    analyser.fftSize = 1024;
    analyser.smoothingTimeConstant = 0.55;
    analyser.minDecibels = -90;
    analyser.maxDecibels = -20;
    this.time = new Float32Array(analyser.fftSize);
    this.freq = new Uint8Array(analyser.frequencyBinCount);
    const hzPerBin = analyser.context.sampleRate / analyser.fftSize;
    this.edges = Array.from({ length: BANDS + 1 }, (_, i) =>
      Math.max(1, Math.round((LOW_HZ * (HIGH_HZ / LOW_HZ) ** (i / BANDS)) / hzPerBin)),
    );
  }

  /** The level in dB right now (for end of speech). */
  db(): number {
    this.analyser.getFloatTimeDomainData(this.time);
    return dbOf(rmsOf(this.time));
  }

  /** Update `sound` from the analyser: the level rises at once and falls over about 150 ms;
   * the spectrum is shaped against its recent loudest band (so a loud voice does not fill every
   * band), and only shows as far as there is a level (a quiet room draws nothing). */
  read(db = this.db()): Sound {
    const level = levelOf(db);
    const s = this.sound;
    s.instant = level;
    s.level = level > s.level ? level : s.level * 0.82 + level * 0.18;
    this.analyser.getByteFrequencyData(this.freq);
    const raw = new Array<number>(BANDS);
    let loudest = 0;
    for (let b = 0; b < BANDS; b++) {
      let peak = 0;
      for (let i = this.edges[b]; i < Math.max(this.edges[b + 1], this.edges[b] + 1); i++) peak = Math.max(peak, this.freq[i] ?? 0);
      // the bytes span -90..-20 dB; below about -62 dB is the room
      raw[b] = Math.max(0, (peak / 255 - 0.4) / 0.6);
      loudest = Math.max(loudest, raw[b]);
    }
    this.peak = Math.max(loudest, this.peak * 0.995, 0.25);
    const gate = Math.min(1, s.level * 2.2);
    for (let b = 0; b < BANDS; b++) {
      const v = Math.min(1, (raw[b] / this.peak) ** 1.3) * gate;
      s.bands[b] = v > s.bands[b] ? v : s.bands[b] * 0.8 + v * 0.2;
    }
    return s;
  }

  fade(): Sound {
    const s = this.sound;
    s.level *= 0.85;
    s.instant = 0;
    for (let b = 0; b < BANDS; b++) s.bands[b] *= 0.85;
    return s;
  }
}

export type MicProblem = "insecure" | "unsupported" | "mic-refused" | "no-mic";

export class MicError extends Error {
  constructor(
    readonly kind: MicProblem,
    message: string,
  ) {
    super(message);
  }
}

/** Whether this browser can hear the microphone's samples (Web Audio, in every browser voice mode
 * runs in). */
function canCapture(): boolean {
  const Ctx = typeof window !== "undefined" ? (window.AudioContext ?? (window as unknown as { webkitAudioContext?: unknown }).webkitAudioContext) : undefined;
  return Boolean(Ctx) && typeof (Ctx as typeof AudioContext).prototype.createScriptProcessor === "function";
}

/**
 * The open microphone. One per voice mode. Its samples are kept without gaps from the moment it
 * opens (lib/voiceCapture.ts), and a recording is cut from them per message, starting `leadMs`
 * before it was asked for: nothing he says is lost while an earlier clip is on its way.
 */
export class Mic {
  private readonly listener: Listener;
  private readonly capture: Capture;
  private readonly processor: ScriptProcessorNode;
  private readonly sink: GainNode;

  private constructor(
    readonly stream: MediaStream,
    private readonly source: MediaStreamAudioSourceNode,
  ) {
    const ctx = source.context;
    this.listener = new Listener(ctx.createAnalyser());
    source.connect(this.listener.analyser);
    this.capture = new Capture(ctx.sampleRate, ENDING.leadMs);
    // the samples themselves (a ScriptProcessor runs in every webview; it only plays into a
    // silent node, which Chromium needs before it calls it)
    this.processor = ctx.createScriptProcessor(2048, 1, 1);
    this.processor.onaudioprocess = (event) => this.capture.push(event.inputBuffer.getChannelData(0));
    this.sink = ctx.createGain();
    this.sink.gain.value = 0;
    source.connect(this.processor);
    this.processor.connect(this.sink);
    this.sink.connect(ctx.destination);
  }

  /** Open the microphone, inside the tap that asked for it. */
  static async open(): Promise<Mic> {
    if (typeof window !== "undefined" && !window.isSecureContext) {
      throw new MicError("insecure", "");
    }
    if (!navigator.mediaDevices?.getUserMedia || !canCapture()) {
      throw new MicError("unsupported", "");
    }
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (error) {
      const name = (error as Error)?.name ?? "";
      if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") {
        throw new MicError("mic-refused", (error as Error).message);
      }
      if (name === "NotSupportedError") throw new MicError("unsupported", (error as Error).message);
      throw new MicError("no-mic", (error as Error)?.message ?? "");
    }
    const ctx = audioContext();
    if (ctx.state === "suspended") void ctx.resume();
    return new Mic(stream, ctx.createMediaStreamSource(stream));
  }

  db(): number {
    return this.listener.db();
  }

  read(db?: number): Sound {
    return this.listener.read(db);
  }

  fade(): Sound {
    return this.listener.fade();
  }

  /** Start a new recording, with the moment before now in it (any recording before is thrown
   * away). */
  record(): void {
    this.capture.begin();
  }

  get recording(): boolean {
    return this.capture.recording;
  }

  /** End the recording and hand it over (a 16 kHz WAV), or null when nothing was recorded. */
  async finish(): Promise<Blob | null> {
    const file = this.capture.finish();
    return file ? new Blob([file as BlobPart], { type: "audio/wav" }) : null;
  }

  /** End the recording and throw it away. */
  drop(): void {
    this.capture.drop();
  }

  close(): void {
    this.drop();
    this.processor.onaudioprocess = null;
    this.source.disconnect();
    this.processor.disconnect();
    this.sink.disconnect();
    for (const track of this.stream.getTracks()) track.stop();
  }
}

/** Something to say: the text, and how to get its audio (a streamed response). */
export interface Clip {
  text: string;
  fetch: (signal: AbortSignal) => Promise<Response>;
}

export interface SpeakerEvents {
  /** A clip started playing (its text is what is heard now). */
  onClip: (text: string) => void;
  /** Everything queued has been played. */
  onIdle: () => void;
  /** A clip could not be had or played. The rest of the queue is dropped. */
  onFailed: (message: string) => void;
}

/** Whether this webview can play a growing mp3 stream (Media Source). */
export function canStream(): boolean {
  const MS = (window as unknown as { ManagedMediaSource?: typeof MediaSource }).ManagedMediaSource ?? window.MediaSource;
  return Boolean(MS?.isTypeSupported?.("audio/mpeg"));
}

/**
 * Plays clips one after another. `say` queues a clip; its audio is fetched at once (one fetch at
 * a time, ahead of the playing), and played as soon as the one before it has ended.
 */
export class Speaker {
  private readonly ctx: Ctx;
  private readonly listener: Listener;
  private readonly audio: HTMLAudioElement;
  private readonly streaming: boolean;
  private queue: Clip[] = [];
  private stop = new AbortController();
  private busy = false;
  /** Media Source: the clips' start times in the element, for the captions. */
  private marks: { at: number; text: string }[] = [];
  private media: MediaSource | null = null;
  private buffer: SourceBuffer | null = null;
  /** Web Audio fallback: when the last scheduled clip ends, in the context's time. */
  private until = 0;
  private playing: AudioBufferSourceNode[] = [];
  private watch = 0;
  /** Clips handed to `say`, and how many of them have started playing. */
  private given = 0;
  private started = 0;

  constructor(private readonly events: SpeakerEvents) {
    this.ctx = audioContext();
    this.listener = new Listener(this.ctx.createAnalyser());
    this.listener.analyser.connect(this.ctx.destination);
    this.audio = new Audio();
    this.audio.preload = "auto";
    this.streaming = canStream();
    if (this.streaming) {
      // the element plays through the analyser, so the visualizer follows Gary's voice
      this.ctx.createMediaElementSource(this.audio).connect(this.listener.analyser);
    }
  }

  /** Inside the tap that opened voice mode: let sound play from now on. */
  unlock(): void {
    if (this.ctx.state === "suspended") void this.ctx.resume();
    // a tiny silent clip played inside the gesture lets the element play later (iPhone Safari)
    const buffer = this.ctx.createBuffer(1, 1, this.ctx.sampleRate);
    const source = this.ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(this.ctx.destination);
    source.start();
    if (this.streaming) {
      this.audio.muted = true;
      this.audio.play().catch(() => undefined);
      this.audio.pause();
      this.audio.muted = false;
    }
  }

  say(clip: Clip): void {
    this.given++;
    this.queue.push(clip);
    if (!this.busy) void this.pump();
  }

  /** Clips given that have not started playing yet. */
  get pending(): number {
    return this.given - this.started;
  }

  /** Whether anything is queued or playing. */
  get active(): boolean {
    return this.busy || this.queue.length > 0 || this.sounding();
  }

  sound(): Sound {
    return this.sounding() ? this.listener.read() : this.listener.fade();
  }

  /** The level of what plays now, in dB (-100 when nothing does). */
  db(): number {
    return this.sounding() ? this.listener.db() : -100;
  }

  /** Stop at once: what plays and what is queued. */
  hush(): void {
    this.stop.abort();
    this.stop = new AbortController();
    this.queue = [];
    this.busy = false;
    this.marks = [];
    this.given = this.started = 0;
    window.clearInterval(this.watch);
    this.watch = 0;
    if (this.streaming) {
      this.audio.pause();
      this.audio.removeAttribute("src");
      this.audio.load();
      if (this.media?.readyState === "open") {
        try {
          this.media.endOfStream();
        } catch {
          /* already ended */
        }
      }
      this.media = null;
      this.buffer = null;
    }
    for (const node of this.playing) {
      try {
        node.stop();
      } catch {
        /* not started */
      }
    }
    this.playing = [];
    this.until = 0;
  }

  close(): void {
    this.hush();
    this.listener.analyser.disconnect();
  }

  private sounding(): boolean {
    if (this.streaming) return !this.audio.paused && !this.audio.ended && this.ahead() > 0.02;
    return this.ctx.currentTime < this.until;
  }

  /** Seconds of audio buffered ahead of where the element plays. */
  private ahead(): number {
    const b = this.audio.buffered;
    return b.length ? b.end(b.length - 1) - this.audio.currentTime : 0;
  }

  private async pump(): Promise<void> {
    this.busy = true;
    const signal = this.stop.signal;
    this.keepWatch();
    while (this.queue.length && !signal.aborted) {
      const clip = this.queue.shift()!;
      try {
        if (this.streaming) await this.stream(clip, signal);
        else await this.decode(clip, signal);
      } catch (error) {
        if (signal.aborted) return;
        this.hush();
        this.events.onFailed((error as Error)?.message ?? "");
        return;
      }
    }
    if (!signal.aborted) this.busy = false;
  }

  /** Media Source: append the clip's bytes to the element's buffer as they come. */
  private async stream(clip: Clip, signal: AbortSignal): Promise<void> {
    const buffer = await this.sourceBuffer();
    const response = await clip.fetch(signal);
    if (!response.body) throw new Error("no audio");
    const at = buffer.buffered.length ? buffer.buffered.end(buffer.buffered.length - 1) : 0;
    this.marks.push({ at, text: clip.text });
    const reader = response.body.getReader();
    for (;;) {
      const { done, value } = await reader.read();
      if (signal.aborted) {
        void reader.cancel();
        return;
      }
      if (done) break;
      if (value?.length) {
        await append(buffer, value);
        if (this.audio.paused && !signal.aborted) {
          this.audio.play().catch((error: Error) => this.events.onFailed(error.message));
        }
      }
    }
  }

  private async sourceBuffer(): Promise<SourceBuffer> {
    if (this.buffer && this.media?.readyState === "open") return this.buffer;
    const MS = (window as unknown as { ManagedMediaSource?: typeof MediaSource }).ManagedMediaSource ?? window.MediaSource;
    const media = new MS();
    this.media = media;
    // Managed Media Source plays only with remote playback off
    (this.audio as HTMLAudioElement & { disableRemotePlayback?: boolean }).disableRemotePlayback = true;
    this.audio.src = URL.createObjectURL(media);
    await new Promise<void>((resolve) => media.addEventListener("sourceopen", () => resolve(), { once: true }));
    URL.revokeObjectURL(this.audio.src);
    const buffer = media.addSourceBuffer("audio/mpeg");
    buffer.mode = "sequence";
    this.buffer = buffer;
    return buffer;
  }

  /** Web Audio: the whole clip, decoded, played after the one before it. */
  private async decode(clip: Clip, signal: AbortSignal): Promise<void> {
    const response = await clip.fetch(signal);
    const data = await response.arrayBuffer();
    if (signal.aborted) return;
    const audio = await this.ctx.decodeAudioData(data);
    if (signal.aborted) return;
    const node = this.ctx.createBufferSource();
    node.buffer = audio;
    node.connect(this.listener.analyser);
    const start = Math.max(this.ctx.currentTime + 0.02, this.until);
    node.start(start);
    this.until = start + audio.duration;
    this.playing.push(node);
    node.onended = () => {
      this.playing = this.playing.filter((n) => n !== node);
    };
    this.marks.push({ at: start, text: clip.text });
  }

  /** Tell which clip is heard now, and when everything has been played. */
  private keepWatch(): void {
    if (this.watch) return;
    this.watch = window.setInterval(() => {
      const now = this.streaming ? this.audio.currentTime : this.ctx.currentTime;
      // a clip has started when the playing reaches its mark
      while (this.marks.length && this.marks[0].at <= now + 0.05 && this.sounding()) {
        const mark = this.marks.shift()!;
        this.started++;
        this.events.onClip(mark.text);
      }
      if (!this.busy && !this.queue.length && !this.sounding()) {
        // what was fetched is all played (a clip too short to be seen playing counts as played)
        this.started = this.given;
        this.marks = [];
        window.clearInterval(this.watch);
        this.watch = 0;
        if (this.streaming) this.audio.pause();
        this.events.onIdle();
      }
    }, 60);
  }
}

let previewing: AudioBufferSourceNode | null = null;

/** Play one short clip (a voice's preview in Settings), stopping the one before. Resolves when
 * it has ended. */
export async function playClip(response: Response): Promise<void> {
  const ctx = audioContext();
  if (ctx.state === "suspended") await ctx.resume();
  const audio = await ctx.decodeAudioData(await response.arrayBuffer());
  try {
    previewing?.stop();
  } catch {
    /* it had ended */
  }
  const node = ctx.createBufferSource();
  node.buffer = audio;
  node.connect(ctx.destination);
  previewing = node;
  await new Promise<void>((resolve) => {
    node.onended = () => resolve();
    node.start();
  });
}

function append(buffer: SourceBuffer, bytes: Uint8Array): Promise<void> {
  return new Promise((resolve, reject) => {
    const done = () => {
      buffer.removeEventListener("updateend", done);
      buffer.removeEventListener("error", failed);
      resolve();
    };
    const failed = () => {
      buffer.removeEventListener("updateend", done);
      buffer.removeEventListener("error", failed);
      reject(new Error("the audio could not be played"));
    };
    const go = () => {
      buffer.addEventListener("updateend", done);
      buffer.addEventListener("error", failed);
      buffer.appendBuffer(bytes as BufferSource);
    };
    if (buffer.updating) buffer.addEventListener("updateend", go, { once: true });
    else go();
  });
}
