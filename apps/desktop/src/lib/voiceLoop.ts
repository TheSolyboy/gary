/**
 * Voice mode's loop, as states and the events that move between them. Pure: `step` takes the
 * state and an event and gives the next state; lib/voice.ts does what a state asks (opens the
 * microphone while listening, plays what is said, sends what was heard).
 *
 *   opening -> listening -> hearing -> sending -> thinking -> speaking -> listening ...
 *
 * - listening: the microphone is open and nobody talks yet. hearing: he is talking (or holds
 *   the push-to-talk). sending: the recording is being turned into text.
 * - thinking: his words were sent as his message and the turn runs. speaking: Gary's answer is
 *   being read aloud, sentence by sentence as it streams; when it has all been said and the
 *   turn is over, listening again.
 * - waiting: a command waits for an approval on screen. Nothing is listened to until it is
 *   answered; it is never approved by voice.
 * - failed: something he has to fix or retry (no microphone, the key, the connection).
 */

export type Phase =
  | "off"
  | "opening"
  | "listening"
  | "hearing"
  | "sending"
  | "thinking"
  | "speaking"
  | "waiting"
  | "failed";

/** What stops voice mode until he does something. */
export type Failure = "insecure" | "unsupported" | "mic-refused" | "no-mic" | "voice" | "connection";

/** What voice mode says in passing and goes on. */
export type NoteKind = "not-understood" | "speech-failed" | "hearing-failed" | "approval" | "credits";

export interface VoiceState {
  phase: Phase;
  failure: { kind: Failure; message: string } | null;
  note: { kind: NoteKind; message: string } | null;
  /** The last thing he said, as a caption. */
  heard: string;
  /** What Gary says right now, as a caption. */
  saying: string;
  /** The push-to-talk is held. */
  holding: boolean;
  /** A question (clarify) that his next words answer, by its id. */
  question: string | null;
  /** The turn has ended (speaking goes back to listening once everything is said). */
  turnDone: boolean;
  /** This answer is not spoken any more (he interrupted, or speech failed): the text is on screen. */
  muted: boolean;
}

export type VoiceEvent =
  | { type: "open" }
  | { type: "mic-ready" }
  | { type: "mic-failed"; kind: Failure; message: string }
  | { type: "speech-start" }
  | { type: "speech-dropped" }
  | { type: "speech-end" }
  | { type: "hold" }
  | { type: "release"; enough: boolean }
  | { type: "heard"; text: string }
  | { type: "hearing-failed"; status: number | null; message: string }
  | { type: "turn-started" }
  | { type: "say"; text: string }
  | { type: "said" }
  | { type: "speech-failed"; message: string }
  /** `speaking`: words of the answer are still queued or playing (said before listening). */
  | { type: "turn-ended"; speaking?: boolean }
  | { type: "approval" }
  | { type: "approved" }
  | { type: "question"; id: string }
  | { type: "interrupt" }
  | { type: "lost"; message: string }
  | { type: "note"; kind: NoteKind; message: string }
  | { type: "close" };

export const OFF: VoiceState = {
  phase: "off",
  failure: null,
  note: null,
  heard: "",
  saying: "",
  holding: false,
  question: null,
  turnDone: true,
  muted: false,
};

/** Plain words for the notes voice mode makes itself (the daemon's errors come with their own). */
export const VOICE_WORDS = {
  notUnderstood: "I did not catch that. Say it again.",
  speechFailed: "Gary could not be read aloud. The answer is on screen.",
  approval: "Listening again after you answer it.",
  approvalLine: "I need your approval on screen.",
  insecure:
    "This page has no microphone: a browser only allows one on https or on this computer itself. Open Gary on https, or use the desktop app.",
  unsupported: "This browser cannot record sound.",
  micRefused: "The microphone is blocked. Allow it for this page in the browser's site settings, then try again.",
  noMic: "No microphone was found. Plug one in, then try again.",
  lost: "The connection to Gary dropped.",
} as const;

/** The phases where the microphone is open. */
export function listens(phase: Phase): boolean {
  return phase === "listening" || phase === "hearing";
}

export function step(state: VoiceState, event: VoiceEvent): VoiceState {
  const { phase } = state;
  switch (event.type) {
    case "open":
      return { ...OFF, phase: "opening" };
    case "close":
      return OFF;
  }
  if (phase === "off") return state;
  switch (event.type) {
    case "mic-ready":
      return phase === "opening" ? { ...state, phase: "listening" } : state;
    case "mic-failed":
      return { ...state, phase: "failed", failure: { kind: event.kind, message: event.message }, holding: false };
    case "lost":
      return { ...state, phase: "failed", failure: { kind: "connection", message: event.message }, holding: false, saying: "" };
    case "speech-start":
      return phase === "listening" ? { ...state, phase: "hearing" } : state;
    case "speech-dropped":
      return phase === "hearing" && !state.holding ? { ...state, phase: "listening" } : state;
    case "speech-end":
      return phase === "hearing" && !state.holding ? { ...state, phase: "sending" } : state;
    case "hold":
      return listens(phase) ? { ...state, phase: "hearing", holding: true } : state;
    case "release":
      if (!state.holding) return state;
      return { ...state, holding: false, phase: event.enough ? "sending" : "listening" };
    case "heard": {
      if (phase !== "sending") return state;
      const text = event.text.trim();
      if (!text) {
        return { ...state, phase: "listening", note: { kind: "not-understood", message: VOICE_WORDS.notUnderstood } };
      }
      // his words go out as his message (or as the answer to the question): a new answer begins
      return { ...state, phase: "thinking", heard: text, saying: "", note: null, question: null, turnDone: false, muted: false };
    }
    case "hearing-failed": {
      if (phase !== "sending") return state;
      // 409: voice is off, has no key, the key was refused or the credits are spent
      if (event.status === 409) {
        return { ...state, phase: "failed", failure: { kind: "voice", message: event.message } };
      }
      if (event.status === null) {
        return { ...state, phase: "failed", failure: { kind: "connection", message: event.message } };
      }
      return { ...state, phase: "listening", note: { kind: "hearing-failed", message: event.message } };
    }
    case "turn-started":
      return { ...state, turnDone: false };
    case "say":
      if (state.muted || !event.text) return state;
      if (phase === "thinking" || phase === "speaking") return { ...state, phase: "speaking", saying: event.text };
      // the one line about an approval is said while waiting for it
      if (phase === "waiting") return { ...state, saying: event.text };
      return state;
    case "said":
      if (phase === "waiting") return { ...state, saying: "" };
      if (phase !== "speaking") return state;
      return { ...state, saying: "", phase: state.turnDone || state.question ? "listening" : "thinking" };
    case "speech-failed":
      if (phase !== "speaking" && phase !== "thinking") return { ...state, muted: true };
      return {
        ...state,
        muted: true,
        saying: "",
        note: { kind: "speech-failed", message: event.message || VOICE_WORDS.speechFailed },
        phase: state.turnDone ? "listening" : "thinking",
      };
    case "turn-ended":
      if (phase === "thinking" && event.speaking && !state.muted) {
        // the last words are still on their way: they are said first, then he is listened to
        return { ...state, turnDone: true, phase: "speaking" };
      }
      if (phase === "thinking" || (phase === "waiting" && !state.saying)) {
        return { ...state, turnDone: true, phase: "listening", note: state.note?.kind === "approval" ? null : state.note };
      }
      return { ...state, turnDone: true };
    case "approval":
      if (phase === "failed" || phase === "opening") return state;
      return {
        ...state,
        phase: "waiting",
        holding: false,
        note: { kind: "approval", message: VOICE_WORDS.approval },
      };
    case "approved":
      if (phase !== "waiting") return state;
      return {
        ...state,
        phase: state.turnDone ? "listening" : "thinking",
        saying: "",
        note: state.note?.kind === "approval" ? null : state.note,
      };
    case "question":
      // read out (say), then his next words are the answer
      return phase === "failed" ? state : { ...state, question: event.id };
    case "interrupt":
      if (phase === "speaking" || phase === "thinking") {
        return { ...state, phase: "listening", saying: "", muted: true, turnDone: true };
      }
      return state;
    case "note":
      return { ...state, note: { kind: event.kind, message: event.message } };
  }
  return state;
}

/** The words under the visualizer for a state, short. */
export function phaseLabel(state: VoiceState): string {
  switch (state.phase) {
    case "opening":
      return "Opening the microphone";
    case "listening":
      return state.question ? "Listening for your answer" : "Listening";
    case "hearing":
      return state.holding ? "Recording while you hold" : "Hearing you";
    case "sending":
      return "Turning it into text";
    case "thinking":
      return "Thinking";
    case "speaking":
      return "Speaking";
    case "waiting":
      return "Waiting for your approval";
    case "failed":
      return "Voice stopped";
    default:
      return "";
  }
}
