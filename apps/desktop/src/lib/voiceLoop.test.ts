import { describe, expect, it } from "vitest";
import { OFF, VOICE_WORDS, hears, listens, phaseLabel, step, type VoiceEvent, type VoiceState } from "./voiceLoop";

function run(...events: VoiceEvent[]): VoiceState {
  return events.reduce(step, OFF);
}

const OPEN: VoiceEvent[] = [{ type: "open" }, { type: "mic-ready" }];
/** Open, hear him, send it: a turn is running. */
const ASKED: VoiceEvent[] = [
  ...OPEN,
  { type: "speech-start" },
  { type: "speech-end" },
  { type: "heard", text: "What is in the backup folder?" },
];

describe("the voice loop", () => {
  it("goes round: listening, hearing, sending, thinking, speaking, listening", () => {
    let s = run({ type: "open" });
    expect(s.phase).toBe("opening");
    s = step(s, { type: "mic-ready" });
    expect(s.phase).toBe("listening");
    expect(listens(s.phase)).toBe(true);
    s = step(s, { type: "speech-start" });
    expect(s.phase).toBe("hearing");
    s = step(s, { type: "speech-end" });
    expect(s.phase).toBe("sending");
    expect(listens(s.phase)).toBe(false);
    s = step(s, { type: "heard", text: "  Hello Gary  " });
    expect(s).toMatchObject({ phase: "thinking", heard: "Hello Gary", turnDone: false });
    s = step(s, { type: "say", text: "Hello." });
    expect(s).toMatchObject({ phase: "speaking", saying: "Hello." });
    s = step(s, { type: "say", text: "How can I help?" });
    expect(s.saying).toBe("How can I help?");
    // everything queued so far was said, but the turn still runs: thinking again
    s = step(s, { type: "said" });
    expect(s.phase).toBe("thinking");
    s = step(s, { type: "say", text: "More." });
    s = step(s, { type: "turn-ended" });
    expect(s.phase).toBe("speaking"); // still saying the last of it
    s = step(s, { type: "said" });
    expect(s).toMatchObject({ phase: "listening", saying: "", heard: "Hello Gary" });
  });

  it("a turn that ends while its last words are still on their way says them before it listens", () => {
    // voice, third round, cause 2: a short answer's only clip was asked for (or still being
    // fetched) when the turn ended in thinking, and the loop went straight to listening, so the
    // clip then played over an open microphone
    let s = run(...ASKED, { type: "turn-ended", speaking: true });
    expect(s).toMatchObject({ phase: "speaking", turnDone: true });
    expect(listens(s.phase)).toBe(false);
    s = step(s, { type: "say", text: "Hi there." });
    expect(s.phase).toBe("speaking");
    s = step(s, { type: "said" });
    expect(s.phase).toBe("listening");
    // the clip failed instead: listening, with the note
    const failed = step(run(...ASKED, { type: "turn-ended", speaking: true }), { type: "speech-failed", message: "" });
    expect(failed.phase).toBe("listening");
    // muted (he interrupted): nothing more is said, listening at once
    const muted = run(...ASKED, { type: "interrupt" }, { type: "turn-ended", speaking: true });
    expect(muted.phase).toBe("listening");
  });

  it("an answer with nothing to say goes straight back to listening when the turn ends", () => {
    const s = run(...ASKED, { type: "turn-ended" });
    expect(s.phase).toBe("listening");
  });

  it("a short noise is dropped and listening goes on", () => {
    const s = run(...OPEN, { type: "speech-start" }, { type: "speech-dropped" });
    expect(s.phase).toBe("listening");
  });

  it("speech not understood says so and listens again", () => {
    const s = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "heard", text: "  " });
    expect(s.phase).toBe("listening");
    expect(s.note).toEqual({ kind: "not-understood", message: VOICE_WORDS.notUnderstood });
    // the next words clear the note
    expect(step(step(step(s, { type: "speech-start" }), { type: "speech-end" }), { type: "heard", text: "Hi" }).note).toBeNull();
  });

  it("push to talk: hold records, release sends, or drops when nothing was said", () => {
    let s = run(...OPEN, { type: "hold" });
    expect(s).toMatchObject({ phase: "hearing", holding: true });
    // end of speech does not end a held recording
    expect(step(s, { type: "speech-end" }).phase).toBe("hearing");
    expect(step(s, { type: "speech-dropped" }).phase).toBe("hearing");
    s = step(s, { type: "release", enough: true });
    expect(s).toMatchObject({ phase: "sending", holding: false });
    expect(run(...OPEN, { type: "hold" }, { type: "release", enough: false }).phase).toBe("listening");
    // a release without a hold changes nothing
    expect(run(...OPEN, { type: "release", enough: true }).phase).toBe("listening");
    // holding is only possible with the microphone open
    expect(run(...ASKED, { type: "hold" }).phase).toBe("thinking");
  });

  it("interrupting stops Gary talking at once and listens, and the rest of that answer is not spoken", () => {
    let s = run(...ASKED, { type: "say", text: "A long answer." });
    s = step(s, { type: "interrupt" });
    expect(s).toMatchObject({ phase: "listening", saying: "", muted: true });
    expect(step(s, { type: "say", text: "More of it." }).phase).toBe("listening");
    // interrupting while thinking also listens
    expect(run(...ASKED, { type: "interrupt" }).phase).toBe("listening");
    // and does nothing while listening
    expect(run(...OPEN, { type: "interrupt" }).phase).toBe("listening");
    // the next message is spoken again
    s = step(step(step(s, { type: "speech-start" }), { type: "speech-end" }), { type: "heard", text: "Go on" });
    expect(step(s, { type: "say", text: "Sure." })).toMatchObject({ phase: "speaking", muted: false });
  });

  it("pauses for an approval, says one line, and goes on when it is answered", () => {
    let s = run(...ASKED, { type: "say", text: "Deleting it now." }, { type: "approval" });
    expect(s).toMatchObject({ phase: "waiting", note: { kind: "approval" } });
    expect(listens(s.phase)).toBe(false);
    s = step(s, { type: "say", text: VOICE_WORDS.approvalLine });
    expect(s).toMatchObject({ phase: "waiting", saying: VOICE_WORDS.approvalLine });
    // nothing he says is heard while waiting
    expect(step(s, { type: "speech-start" }).phase).toBe("waiting");
    expect(step(s, { type: "hold" }).phase).toBe("waiting");
    s = step(s, { type: "said" });
    expect(s).toMatchObject({ phase: "waiting", saying: "" });
    s = step(s, { type: "approved" });
    expect(s).toMatchObject({ phase: "thinking", note: null });
    s = step(s, { type: "say", text: "Done." });
    expect(s.phase).toBe("speaking");
  });

  it("an approval answered after the turn already ended goes back to listening", () => {
    const s = run(...ASKED, { type: "approval" }, { type: "turn-ended" });
    expect(s.phase).toBe("listening");
    expect(run(...ASKED, { type: "approval" }, { type: "say", text: "x" }, { type: "turn-ended" }, { type: "approved" }).phase).toBe("listening");
  });

  it("a question is read out and his next words answer it", () => {
    let s = run(...ASKED, { type: "question", id: "q1" }, { type: "say", text: "Tea or coffee?" });
    expect(s).toMatchObject({ phase: "speaking", question: "q1" });
    // the turn waits for the answer, so it has not ended, but listening starts
    s = step(s, { type: "said" });
    expect(s.phase).toBe("listening");
    expect(phaseLabel(s)).toBe("Listening for your answer");
    s = step(step(step(s, { type: "speech-start" }), { type: "speech-end" }), { type: "heard", text: "Coffee" });
    expect(s).toMatchObject({ phase: "thinking", question: null, heard: "Coffee" });
  });

  it("each failure is a state he can read", () => {
    for (const kind of ["insecure", "unsupported", "mic-refused", "no-mic"] as const) {
      const s = run({ type: "open" }, { type: "mic-failed", kind, message: "words" });
      expect(s).toMatchObject({ phase: "failed", failure: { kind, message: "words" } });
      expect(phaseLabel(s)).toBe("Voice stopped");
    }
    // the key refused, no credits, voice off: the daemon's 409 words
    const key = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "hearing-failed", status: 409, message: "ElevenLabs did not accept the API key." });
    expect(key.failure).toEqual({ kind: "voice", message: "ElevenLabs did not accept the API key." });
    // the daemon could not be reached
    const down = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "hearing-failed", status: null, message: "Gary does not answer." });
    expect(down.failure?.kind).toBe("connection");
    // a provider hiccup: say so and listen again
    const busy = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "hearing-failed", status: 429, message: "Busy." });
    expect(busy).toMatchObject({ phase: "listening", note: { kind: "hearing-failed", message: "Busy." } });
    // the connection lost at any point
    expect(run(...ASKED, { type: "say", text: "x" }, { type: "lost", message: VOICE_WORDS.lost })).toMatchObject({
      phase: "failed",
      failure: { kind: "connection" },
      saying: "",
    });
  });

  it("the provider down mid-sentence: says nothing more, the text is on screen, keeps listening", () => {
    let s = run(...ASKED, { type: "say", text: "First." }, { type: "speech-failed", message: "" });
    expect(s).toMatchObject({ phase: "thinking", muted: true, note: { kind: "speech-failed", message: VOICE_WORDS.speechFailed } });
    expect(step(s, { type: "say", text: "Second." }).phase).toBe("thinking");
    s = step(s, { type: "turn-ended" });
    expect(s.phase).toBe("listening");
    // after the turn already ended
    expect(run(...ASKED, { type: "say", text: "x" }, { type: "turn-ended" }, { type: "speech-failed", message: "down" }).phase).toBe("listening");
  });

  it("opening again after a failure starts afresh, and closing is off from anywhere", () => {
    const failed = run({ type: "open" }, { type: "mic-failed", kind: "no-mic", message: "x" });
    expect(step(failed, { type: "open" })).toMatchObject({ phase: "opening", failure: null });
    for (const events of [OPEN, ASKED, [...ASKED, { type: "approval" } as VoiceEvent]]) {
      expect(step(run(...events), { type: "close" })).toEqual(OFF);
    }
    // nothing moves while off
    expect(run({ type: "mic-ready" }, { type: "say", text: "x" }, { type: "approval" })).toEqual(OFF);
  });

  it("events that do not belong to a phase change nothing", () => {
    const listening = run(...OPEN);
    for (const event of [{ type: "speech-end" }, { type: "said" }, { type: "approved" }, { type: "heard", text: "x" }] as VoiceEvent[]) {
      expect(step(listening, event).phase).toBe("listening");
    }
    expect(step(run({ type: "open" }), { type: "approval" }).phase).toBe("opening");
    expect(step(run(...OPEN), { type: "mic-ready" }).phase).toBe("listening");
  });

  it("has a short label for every phase", () => {
    expect(phaseLabel(run(...OPEN, { type: "hold" }))).toBe("Recording while you hold");
    expect(phaseLabel(run(...ASKED))).toBe("Thinking");
    expect(phaseLabel(run(...ASKED, { type: "say", text: "x" }))).toBe("Speaking");
    expect(phaseLabel(run(...ASKED, { type: "approval" }))).toBe("Waiting for your approval");
    expect(phaseLabel(OFF)).toBe("");
  });
});

/**
 * Voice round four, from the phone's trace: the microphone stays open while a clip is turned into
 * text. The same cases are in the phone's VoiceLoopTests.swift.
 */
describe("hearing him while a clip is on its way", () => {
  it("the trace: a faint sound is sent, he starts his sentence meanwhile, the faint sound's empty text costs nothing", () => {
    let s = run(...OPEN, { type: "speech-start" }, { type: "speech-end" });
    expect(s).toMatchObject({ phase: "sending", clips: 1 });
    // 14497: he is talking while the faint sound is on its way
    s = step(s, { type: "speech-start" });
    expect(s.phase).toBe("hearing");
    // the faint sound had no words: nothing is said about it, he is still heard
    s = step(s, { type: "heard", text: "" });
    expect(s).toMatchObject({ phase: "hearing", clips: 0, held: "", note: null });
    s = step(s, { type: "speech-end" });
    expect(s).toMatchObject({ phase: "sending", clips: 1 });
    s = step(s, { type: "heard", text: "What is the weather in Haugesund right now?" });
    expect(s).toMatchObject({ phase: "thinking", heard: "What is the weather in Haugesund right now?", clips: 0, held: "" });
  });

  it("a sentence that starts while the one before is being sent goes with it, as one message", () => {
    let s = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "speech-start" });
    s = step(s, { type: "heard", text: "Wake me at half past six" });
    // he is still talking: the first part waits for the rest
    expect(s).toMatchObject({ phase: "hearing", held: "Wake me at half past six" });
    s = step(s, { type: "speech-end" });
    s = step(s, { type: "heard", text: "tomorrow." });
    expect(s).toMatchObject({ phase: "thinking", heard: "Wake me at half past six tomorrow." });
  });

  it("two clips on their way at once: the message goes when the last is back", () => {
    let s = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "speech-start" }, { type: "speech-end" });
    expect(s).toMatchObject({ phase: "sending", clips: 2 });
    s = step(s, { type: "heard", text: "Turn the light" });
    expect(s).toMatchObject({ phase: "sending", clips: 1, held: "Turn the light" });
    s = step(s, { type: "heard", text: "up." });
    expect(s).toMatchObject({ phase: "thinking", heard: "Turn the light up." });
  });

  it("a clip with no words and nothing after it says so and listens", () => {
    let s = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "heard", text: "" });
    expect(s).toMatchObject({ phase: "listening", note: { kind: "not-understood" } });
  });

  it("a cough while a clip is on its way is dropped, and the clip still goes", () => {
    let s = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "speech-start" }, { type: "speech-dropped" });
    expect(s).toMatchObject({ phase: "sending", clips: 1 });
    s = step(s, { type: "heard", text: "Hello?" });
    expect(s).toMatchObject({ phase: "thinking", heard: "Hello?" });
  });

  it("a tap while hearing sends what was heard so far", () => {
    let s = run(...OPEN, { type: "speech-start" }, { type: "send-now" });
    expect(s).toMatchObject({ phase: "sending", clips: 1 });
    // not while holding (letting go sends), and not when nobody talks
    expect(run(...OPEN, { type: "send-now" }).phase).toBe("listening");
    expect(run(...OPEN, { type: "hold" }, { type: "send-now" })).toMatchObject({ phase: "hearing", holding: true });
  });

  it("push to talk works while a clip is on its way", () => {
    let s = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "hold" });
    expect(s).toMatchObject({ phase: "hearing", holding: true, clips: 1 });
    s = step(s, { type: "release", enough: false });
    expect(s).toMatchObject({ phase: "sending", clips: 1 });
  });

  it("a clip that could not be heard while he talks on: a note, and what he says on is heard", () => {
    let s = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "speech-start" });
    s = step(s, { type: "hearing-failed", status: 502, message: "ElevenLabs is down." });
    expect(s).toMatchObject({ phase: "hearing", clips: 0, note: { kind: "hearing-failed" } });
    // voice switched off meanwhile stops voice mode whatever
    s = run(...OPEN, { type: "speech-start" }, { type: "speech-end" }, { type: "speech-start" });
    s = step(s, { type: "hearing-failed", status: 409, message: "Voice is off." });
    expect(s).toMatchObject({ phase: "failed", clips: 0 });
  });

  it("the microphone is heard in sending too, and nowhere else but listening and hearing", () => {
    for (const phase of ["listening", "hearing", "sending"] as const) expect(hears(phase)).toBe(true);
    for (const phase of ["off", "opening", "thinking", "speaking", "waiting", "failed"] as const) expect(hears(phase)).toBe(false);
  });
});
