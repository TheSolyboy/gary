/**
 * Voice mode: talk with Gary hands free, turn after turn, in the open chat.
 *
 * The loop's states are lib/voiceLoop.ts; this module does what they ask. While listening the
 * microphone is open and lib/voiceEnd.ts says when he has finished; the recording goes to
 * POST /v1/voice/transcribe and his words are sent as his message with `voice: true`. While the
 * turn streams, lib/voiceSpeech.ts hands out each finished sentence and it is read aloud through
 * POST /v1/voice/speak, so speech starts long before the answer is complete. An approval stops
 * everything until it is answered on screen; a question is read out and his next words answer it.
 *
 * One voice mode for the whole app (`voice`), so Home can start it and the chat it opens carries
 * on. The chat attaches itself (`attach`) and tells it what the transcript looks like (`follow`).
 */

import { useSyncExternalStore } from "react";
import { ApiError, type GaryClient, type VoiceSettings } from "./api";
import { VoiceTrace, traceOn } from "./voiceTrace";
import { cacheKey, peek } from "./cache";
import { EndOfSpeech, ENDING, TalkOver } from "./voiceEnd";
import { getPref } from "./prefs";
import { Mic, MicError, Speaker, silence, type Sound } from "./voiceAudio";
import { OFF, VOICE_WORDS, listens, step, type Failure, type VoiceEvent, type VoiceState } from "./voiceLoop";
import { Sentences, answerSoFar, nextChunk, speakable, textClosed } from "./voiceSpeech";
import { pendingApprovals, type Transcript } from "./transcript";

/** What the chat lets voice mode do. */
export interface VoiceHost {
  client: GaryClient;
  /** Send his words as his message, spoken (`voice: true`), with the language they were heard in
   * (a short code, or ""). False when it could not be sent. */
  send: (text: string, language?: string) => Promise<boolean>;
  /** Answer a question (clarify) with his words, as a typed answer would be. */
  answer: (questionId: string, text: string) => Promise<void> | void;
  /** Stop the running turn. */
  interrupt: () => Promise<void> | void;
}

/** How often the microphone's level is read for end of speech. */
const FRAME_MS = 30;
/** A recording with nothing said in it is started again after this long, so it stays small. */
const FRESH_MS = 30_000;
/** Below this share of the period's characters left, voice mode says so quietly. */
export const LOW_CREDITS = 0.1;

const MIC_WORDS: Record<Failure, string> = {
  insecure: VOICE_WORDS.insecure,
  unsupported: VOICE_WORDS.unsupported,
  "mic-refused": VOICE_WORDS.micRefused,
  "no-mic": VOICE_WORDS.noMic,
  voice: "",
  connection: VOICE_WORDS.lost,
};

export class VoiceMode {
  state: VoiceState = OFF;
  private readonly listeners = new Set<() => void>();
  private host: VoiceHost | null = null;
  private mic: Mic | null = null;
  private speaker: Speaker | null = null;
  private ending = new EndOfSpeech();
  private talkOver = new TalkOver(this.ending);
  private timer = 0;
  /** While Gary speaks, with "interrupt by talking" on: listening for him talking over. */
  private overTimer = 0;
  private lastFrame = 0;
  private recordingSince = 0;
  private heldVoicedMs = 0;
  // the answer being spoken
  private sentences = new Sentences();
  private waiting: string[] = [];
  private spokeFirst = false;
  private running = false;
  /** His message was sent and its turn has not shown up in the transcript yet. */
  private awaitingTurn = false;
  private approvalSaid = false;
  private asked = new Set<string>();
  private sound: Sound = silence();
  private sending: AbortController | null = null;
  /** The language his last words were heard in: the answer is spoken in it. */
  private language = "";
  /** What the loop does, for its Gary (lib/voiceTrace.ts). */
  readonly trace = new VoiceTrace();

  /** Open voice mode, inside the tap that asked for it (sound and the microphone need it). */
  open(host: VoiceHost): void {
    this.close();
    this.host = host;
    this.language = "";
    this.trace.start(host.client, traceOn(peek<VoiceSettings>(voiceKey(host.client))));
    this.trace.add("open", { secure: window.isSecureContext, barge_in: getPref("bargeIn") });
    this.dispatch({ type: "open" });
    this.speaker = new Speaker({
      onClip: (text) => {
        this.trace.add("clip", { chars: text.length });
        this.dispatch({ type: "say", text });
        this.feed();
      },
      onIdle: () => {
        this.trace.add("played");
        this.idle();
      },
      // the provider failed mid-answer: the text is on screen, nothing more is said
      onFailed: (message) => {
        this.trace.add("clip_failed", { error: message });
        this.dispatch({ type: "speech-failed", message: "" });
      },
    });
    this.speaker.unlock();
    Mic.open().then(
      (mic) => {
        if (this.state.phase !== "opening") {
          mic.close();
          return;
        }
        this.mic = mic;
        this.ending = new EndOfSpeech();
        this.talkOver = new TalkOver(this.ending);
        this.dispatch({ type: "mic-ready" });
      },
      (error: unknown) => {
        const kind: Failure = error instanceof MicError ? error.kind : "no-mic";
        this.trace.add("mic_failed", { failure: kind, error: (error as Error)?.name ?? "" });
        this.dispatch({ type: "mic-failed", kind, message: MIC_WORDS[kind] });
      },
    );
  }

  /** Leave voice mode: the microphone closes, speech stops; the chat stays as it is. */
  close(): void {
    window.clearInterval(this.timer);
    window.clearInterval(this.overTimer);
    this.timer = 0;
    this.overTimer = 0;
    this.sending?.abort();
    this.mic?.close();
    this.mic = null;
    this.speaker?.close();
    this.speaker = null;
    this.waiting = [];
    if (this.state.phase !== "off") {
      this.dispatch({ type: "close" });
      this.trace.add("close");
    }
    this.trace.stop();
  }

  get on(): boolean {
    return this.state.phase !== "off";
  }

  /** The chat on screen now (it changes when a new chat gets its session). */
  attach(host: VoiceHost | null): void {
    if (host) this.host = host;
  }

  /** The connection to the daemon is gone. */
  lost(): void {
    if (!this.on || this.state.phase === "failed") return;
    this.speaker?.hush();
    this.waiting = [];
    this.trace.add("lost");
    this.dispatch({ type: "lost", message: VOICE_WORDS.lost });
  }

  /** Try again after a failure (inside a tap). */
  retry(): void {
    const host = this.host;
    if (host) this.open(host);
  }

  /** Stop Gary talking at once (and the turn, if it still runs) and listen. */
  interrupt(): void {
    const { phase } = this.state;
    if (phase !== "speaking" && phase !== "thinking") return;
    this.trace.add("interrupt", { running: this.running });
    this.speaker?.hush();
    this.waiting = [];
    if (this.running) void this.host?.interrupt();
    this.dispatch({ type: "interrupt" });
  }

  /** Push to talk: held (Space, or a long press on the visualizer). */
  hold(): void {
    if (this.state.phase === "speaking" || this.state.phase === "thinking") this.interrupt();
    if (!listens(this.state.phase)) return;
    this.heldVoicedMs = 0;
    if (!this.mic?.recording) this.startRecording();
    this.dispatch({ type: "hold" });
  }

  release(): void {
    if (!this.state.holding) return;
    const enough = this.heldVoicedMs >= ENDING.leastSpeechMs;
    this.dispatch({ type: "release", enough });
    if (enough) void this.sendRecording();
    else this.startRecording();
  }

  /** The sound to draw now: his voice while listening, Gary's while speaking. */
  sample(): Sound {
    const { phase } = this.state;
    if (listens(phase) && this.mic) {
      this.sound = this.mic.read();
    } else if (this.speaker && (phase === "speaking" || phase === "waiting")) {
      this.sound = this.speaker.sound();
    } else {
      const s = this.sound;
      s.level *= 0.85;
      s.instant = 0;
      for (let i = 0; i < s.bands.length; i++) s.bands[i] *= 0.85;
    }
    return this.sound;
  }

  /** What the chat's transcript is now: the answer to speak, approvals, questions, the end. */
  follow(t: Transcript): void {
    const { phase } = this.state;
    const wasRunning = this.running;
    this.running = t.running;
    if (phase === "off" || phase === "failed" || phase === "opening") return;
    // his message is on its way: until its turn shows, the transcript is the one before it
    if (this.awaitingTurn) {
      if (!t.running) return;
      this.awaitingTurn = false;
      this.trace.add("turn_started");
      this.dispatch({ type: "turn-started" });
    } else if (!wasRunning && t.running) {
      this.trace.add("turn_started");
      this.dispatch({ type: "turn-started" });
    }
    // an approval: say what was said before it, then one line, and wait for it on screen
    if (t.running && pendingApprovals(t).length + childApprovals(t) > 0) {
      if (this.state.phase !== "waiting") {
        // what the model said before the call ("I will hand that to a helper.") plays out and is
        // not cut off; what is yet to be said is not dropped either, the approval line follows it
        if (phase === "thinking" || phase === "speaking") this.speakSoFar(t);
        this.stopListening();
        this.dispatch({ type: "approval" });
      }
      if (!this.approvalSaid) {
        this.approvalSaid = true;
        this.queue([VOICE_WORDS.approvalLine], true);
      }
      return;
    }
    if (this.state.phase === "waiting") {
      this.approvalSaid = false;
      this.dispatch({ type: "approved" });
    }
    const now = this.state.phase;
    if (now === "thinking" || now === "speaking") {
      this.speakSoFar(t);
      // a question, with or without choices: read it out, his next words answer it
      const question = openQuestion(t);
      if (question && !this.asked.has(question.id)) {
        this.asked.add(question.id);
        this.dispatch({ type: "question", id: question.id });
        this.queue([questionLine(question.question, question.choices)], true);
      }
    }
    if (wasRunning && !t.running) {
      // what is still queued or playing is said before he is listened to again
      const speaking = this.waiting.length > 0 || Boolean(this.speaker?.active);
      this.trace.add("turn_ended", { speaking, queued: this.waiting.length });
      this.dispatch({ type: "turn-ended", speaking });
    }
  }

  /**
   * What is new of the answer, said. While the model still writes, a sentence waits for its end;
   * when a tool call came after the text (a hand-over to a subagent, say) the text is complete,
   * a last piece without a full stop included, and is said at once, not when the call is over.
   */
  private speakSoFar(t: Transcript): void {
    if (this.state.muted) return;
    const text = answerSoFar(t.items);
    this.queue(t.running && !textClosed(t.items) ? this.sentences.push(text) : this.sentences.end(text));
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  get = (): VoiceState => this.state;

  // --- inside ---------------------------------------------------------------------------------

  private dispatch(event: VoiceEvent): void {
    const before = this.state;
    const after = step(before, event);
    if (after === before) return;
    this.state = after;
    if (after.phase !== before.phase) {
      const failed = after.failure && after.failure !== before.failure ? after.failure : null;
      this.trace.add("phase", {
        from: before.phase,
        to: after.phase,
        reason: event.type,
        ...(failed ? { failure: failed.kind, error: failed.message } : {}),
      });
    }
    if (listens(after.phase) && !listens(before.phase)) this.startListening();
    if (!listens(after.phase) && listens(before.phase)) this.stopListening(after.phase !== "sending");
    if (after.phase === "speaking" && before.phase !== "speaking") this.watchTalkOver();
    if (after.phase !== "speaking" && this.overTimer) {
      window.clearInterval(this.overTimer);
      this.overTimer = 0;
    }
    if (event.type === "heard" && after.phase === "thinking" && !before.question) {
      // a new message: its answer begins (an answer to a question goes on in the same turn)
      this.sentences = new Sentences();
      this.waiting = [];
      this.spokeFirst = false;
      this.approvalSaid = false;
      this.awaitingTurn = true;
      this.talkOver.reset();
    }
    for (const listener of this.listeners) listener();
  }

  /** Pieces to say, sent to the speaker as requests: the first alone, then what piled up. */
  private queue(pieces: string[], always = false): void {
    const words = pieces.map((p) => p.trim()).filter(Boolean);
    if (!words.length || !this.speaker || !this.host) return;
    if (this.state.muted && !always) return;
    this.waiting.push(...words);
    this.dispatch({ type: "say", text: this.state.saying || this.waiting[0] });
    this.feed();
  }

  /** One request ahead of what plays: what piles up meanwhile goes in the next one, together. */
  private feed(): boolean {
    const speaker = this.speaker;
    const host = this.host;
    if (!speaker || !host || speaker.pending > 0) return false;
    const chunk = nextChunk(this.waiting, !this.spokeFirst);
    if (!chunk) return false;
    this.waiting.splice(0, chunk.used);
    this.spokeFirst = true;
    const client = host.client;
    const language = this.language;
    const chars = chunk.text.length;
    this.trace.add("speak_asked", { chars, queued: this.waiting.length });
    speaker.say({
      text: chunk.text,
      fetch: async (signal) => {
        const began = performance.now();
        try {
          const answer = await client.speak(chunk.text, signal, undefined, language);
          this.trace.add("speak", { ms: performance.now() - began, chars, status: answer.status, language });
          return answer;
        } catch (error) {
          this.trace.add("speak", { ms: performance.now() - began, chars, error: (error as Error).message });
          throw error;
        }
      },
    });
    return true;
  }

  private idle(): void {
    if (this.feed()) return;
    this.dispatch({ type: "said" });
  }

  /** "Interrupt by talking": while Gary speaks, his voice over Gary's stops Gary and is heard. */
  private watchTalkOver(): void {
    if (!getPref("bargeIn") || !this.mic || this.overTimer) return;
    let last = performance.now();
    this.overTimer = window.setInterval(() => {
      const mic = this.mic;
      const speaker = this.speaker;
      if (!mic || !speaker || this.state.phase !== "speaking") return;
      const now = performance.now();
      const ms = Math.min(200, now - last);
      last = now;
      if (!this.talkOver.feed(mic.db(), speaker.db(), ms)) return;
      this.interrupt();
      // he is talking already: the message has begun
      this.ending.begin();
      this.dispatch({ type: "speech-start" });
    }, FRAME_MS);
  }

  private startListening(): void {
    if (!this.mic) return;
    this.speaker?.hush();
    this.ending.reset();
    this.startRecording();
    window.clearInterval(this.timer);
    this.lastFrame = performance.now();
    this.timer = window.setInterval(() => this.frame(), FRAME_MS);
  }

  private stopListening(drop = true): void {
    window.clearInterval(this.timer);
    this.timer = 0;
    if (drop) this.mic?.drop();
  }

  private startRecording(): void {
    this.mic?.record();
    this.recordingSince = performance.now();
  }

  private frame(): void {
    const mic = this.mic;
    if (!mic || !listens(this.state.phase)) return;
    const now = performance.now();
    const ms = Math.min(200, now - this.lastFrame);
    this.lastFrame = now;
    const db = mic.db();
    if (this.state.holding) {
      if (db > ENDING.quietestDb && db > this.ending.floor + ENDING.overFloorDb - ENDING.holdDb) this.heldVoicedMs += ms;
      return;
    }
    const event = this.ending.feed(db, ms);
    if (event) this.trace.add(`speech_${event}`, { db, floor: this.ending.floor });
    if (event === "start") this.dispatch({ type: "speech-start" });
    else if (event === "drop") {
      this.dispatch({ type: "speech-dropped" });
      this.startRecording();
    } else if (event === "end") {
      this.dispatch({ type: "speech-end" });
      void this.sendRecording();
    } else if (this.state.phase === "listening" && now - this.recordingSince > FRESH_MS) {
      this.startRecording();
    }
  }

  /** The recording, as text, sent as his message (or his answer to the question). */
  private async sendRecording(): Promise<void> {
    const mic = this.mic;
    const host = this.host;
    if (!mic || !host) return;
    const audio = await mic.finish();
    if (this.state.phase !== "sending") return;
    if (!audio) {
      this.dispatch({ type: "heard", text: "" });
      return;
    }
    const question = this.state.question;
    this.sending = new AbortController();
    let text: string;
    const began = performance.now();
    const type = (audio.type || "").split(";")[0];
    try {
      const heard = await host.client.transcribe(audio, this.sending.signal);
      text = heard.text;
      // the answer is spoken in the language he was heard in (one he set in Settings wins there)
      if (heard.language) this.language = heard.language;
      this.trace.add("transcribe", { ms: performance.now() - began, bytes: audio.size, type, chars: text.length, language: heard.language });
    } catch (error) {
      if (this.state.phase !== "sending") return;
      const api = error instanceof ApiError ? error : null;
      if (api?.kind === "aborted") return;
      const status = api?.kind === "down" ? null : (api?.status ?? 0);
      this.trace.add("transcribe", { ms: performance.now() - began, bytes: audio.size, type, status, error: (error as Error).message });
      this.dispatch({ type: "hearing-failed", status, message: (error as Error).message });
      return;
    }
    if (this.state.phase !== "sending") return;
    const said = speakable(text) ? text.trim() : "";
    this.dispatch({ type: "heard", text: said });
    if (!said) return;
    const sent = performance.now();
    if (question) {
      await host.answer(question, said);
    } else if (!(await host.send(said, this.language))) {
      this.trace.add("send", { ok: false, ms: performance.now() - sent });
      // it could not be sent (the chat shows why): listen again
      this.awaitingTurn = false;
      this.dispatch({ type: "turn-ended" });
    } else {
      this.trace.add("send", { ok: true, ms: performance.now() - sent });
    }
  }
}

function childApprovals(t: Transcript): number {
  let n = 0;
  for (const item of t.items) {
    if (item.kind !== "tools") continue;
    for (const row of item.tools) n += row.children?.filter((c) => c.approval?.state === "pending").length ?? 0;
  }
  return n;
}

function openQuestion(t: Transcript): { id: string; question: string; choices: string[] } | null {
  for (let i = t.items.length - 1; i >= 0; i--) {
    const item = t.items[i];
    if (item.kind === "user") return null;
    if (item.kind === "question" && item.state === "pending") return item;
  }
  return null;
}

/** A question read out: "Tea or coffee? Tea, or Coffee." */
export function questionLine(question: string, choices: string[]): string {
  const q = speakable(question);
  if (!choices.length) return q;
  const said = choices.map(speakable).filter(Boolean);
  if (said.length < 2) return `${q} ${said.join("")}`.trim();
  return `${q} ${said.slice(0, -1).join(", ")}, or ${said[said.length - 1]}.`;
}

export const voice = new VoiceMode();

/** The voice settings as last read (Chat and Settings keep them fresh). */
export function voiceKey(client: GaryClient): string {
  return cacheKey(client, "voice");
}

/**
 * Why voice mode cannot open right now, in one line, or null when it can. A feature that is
 * off says so; it does not hide.
 */
export function voiceBlocked(settings: VoiceSettings | null | undefined): string | null {
  if (typeof window !== "undefined" && !window.isSecureContext) return VOICE_WORDS.insecure;
  if (!settings) return "Gary has not said yet whether voice is on. Try again in a moment.";
  if (!settings.enabled) return "Voice is off. Turn it on in Settings > Voice.";
  if (!settings.ready) return "Voice needs an ElevenLabs key. Add it in Settings > Voice.";
  return null;
}

let asked = false;
export const VOICE_EVENT = "gary:voice";

/**
 * Voice mode asked for from outside a chat's mic button (Home, the command palette): opened at
 * once inside the tap when the settings say it can, and the chat that opens next takes over
 * (`takeVoiceRequest`), or explains why not.
 */
export function requestVoice(client: GaryClient): void {
  asked = true;
  if (!voice.on && !voiceBlocked(peek<VoiceSettings>(voiceKey(client)))) {
    voice.open({ client, send: async () => false, answer: () => undefined, interrupt: () => undefined });
  }
  window.dispatchEvent(new Event(VOICE_EVENT));
}

export function takeVoiceRequest(): boolean {
  const was = asked;
  asked = false;
  return was;
}

/** Voice mode's state, for React. */
export function useVoice(): VoiceState {
  return useSyncExternalStore(voice.subscribe, voice.get, () => OFF);
}
