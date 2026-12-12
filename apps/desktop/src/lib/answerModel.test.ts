import { describe, expect, it } from "vitest";
import type { StoredMessage, WireEvent } from "./api";
import { modelLabel } from "./strings";
import {
  answerLabel,
  answerModels,
  applyEvent,
  emptyTranscript,
  fromMessages,
  startTurn,
  type Transcript,
} from "./transcript";

const OPUS = "claude/claude-opus-5-5";
const HAIKU = "claude/claude-haiku-5-5";
const SONNET = "claude/claude-sonnet-5-5";

let seq = 0;
function ev(type: string, fields: Record<string, unknown> = {}): WireEvent {
  seq += 1;
  return { type, seq, ...fields };
}
function apply(t: Transcript, events: WireEvent[]): Transcript {
  return events.reduce((acc, e) => applyEvent(acc, e, 1000), t);
}
const said = (text: string, model?: string): StoredMessage => ({
  role: "assistant",
  content: [{ type: "text", text }],
  ...(model ? { meta: { model } } : {}),
});
const asked = (text: string): StoredMessage => ({ role: "user", content: [{ type: "text", text }] });

/** The header over the last answer of a transcript, for a chat on `chat`. */
function header(t: Transcript, chat: string, live = false): { label: string; by: string | null } {
  const items = t.items.filter((i) => i.kind !== "user");
  const who = answerModels(t, items);
  return { label: answerLabel(who.model, chat, live, modelLabel), by: who.by };
}

describe("the model named over an answer, live", () => {
  it("is the voice model's while a spoken answer streams, in a chat on another model", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "hello?");
    t = apply(t, [ev("step_started", { model: HAIKU }), ev("text_delta", { text: "Hi!" })]);
    expect(header(t, OPUS, true)).toEqual({ label: "Haiku 5.5 · now", by: null });
    t = apply(t, [ev("turn_done", { stop_reason: "end_turn" }), ev("stream_end")]);
    expect(header(t, OPUS)).toEqual({ label: "Haiku 5.5", by: null });
  });

  it("says only now for a typed turn on the chat's own model, as before", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "hi");
    t = apply(t, [ev("step_started", { model: OPUS }), ev("text_delta", { text: "Hi." })]);
    expect(header(t, OPUS, true)).toEqual({ label: "now", by: null });
    t = apply(t, [ev("stream_end")]);
    expect(header(t, OPUS)).toEqual({ label: "Opus 5.5", by: null });
  });

  it("names the model of a step that only calls tools", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "read it");
    t = apply(t, [
      ev("step_started", { model: HAIKU }),
      ev("tool_started", { id: "a", name: "read_file", summary: "a.py" }),
    ]);
    expect(header(t, OPUS, true).label).toBe("Haiku 5.5 · now");
  });

  it("names the fallback that wrote the answer, and the second writer of a turn", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "go");
    t = apply(t, [
      ev("step_started", { model: OPUS }),
      ev("retrying", { seconds: 2, attempt: 1, attempts: 3, model: OPUS, reason: "529" }),
      ev("model_fallback", { model: OPUS, fallback: SONNET, reason: "529" }),
      ev("step_started", { model: SONNET }),
      ev("text_delta", { text: "On the spare." }),
    ]);
    // Opus wrote nothing, so the answer is Sonnet's, once
    expect(header(t, OPUS)).toEqual({ label: "Sonnet 5.5", by: null });
    // a step of the same turn on a third model: the header says who went on
    t = apply(t, [
      ev("tool_started", { id: "a", name: "read_file", summary: "a.py" }),
      ev("step_started", { model: HAIKU }),
      ev("text_delta", { text: "Done." }),
    ]);
    expect(header(t, OPUS)).toEqual({ label: "Sonnet 5.5", by: HAIKU });
  });

  it("leaves a daemon that does not say on the chat's model, as before", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "hi");
    t = apply(t, [ev("text_delta", { text: "Hi." })]);
    expect(header(t, OPUS, true)).toEqual({ label: "now", by: null });
    t = apply(t, [ev("stream_end")]);
    expect(header(t, OPUS)).toEqual({ label: "Opus 5.5", by: null });
    expect(t.models).toEqual({});
  });

  it("does not stamp what a later turn on an older daemon writes with the last turn's model", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "one");
    t = apply(t, [ev("step_started", { model: HAIKU }), ev("text_delta", { text: "A" }), ev("stream_end")]);
    t = startTurn(t, "two");
    t = apply(t, [ev("text_delta", { text: "B" })]);
    expect(Object.values(t.models)).toEqual([HAIKU]);
  });
});

describe("the model named over an answer, from history", () => {
  it("is what wrote each answer: a spoken one, a typed one, one before the chat changed model", () => {
    const t = fromMessages([
      asked("one"),
      said("First, on Opus.", OPUS),
      asked("two (spoken)"),
      said("Second, on Haiku.", HAIKU),
    ]);
    const texts = t.items.filter((i) => i.kind === "text");
    expect(texts.map((i) => t.models[i.key])).toEqual([OPUS, HAIKU]);
    // the chat is on Sonnet now: neither answer is named after it
    expect(answerModels(t, [texts[0]]).model).toBe(OPUS);
    expect(answerModels(t, [texts[1]]).model).toBe(HAIKU);
  });

  it("names every step of a turn that went over to another model", () => {
    const t = fromMessages([
      asked("go"),
      {
        role: "assistant",
        content: [{ type: "tool_use", id: "a", name: "read_file", input: { path: "a.py" } }],
        meta: { model: SONNET },
      },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "a", content: "x" }] },
      said("Done.", HAIKU),
    ]);
    expect(answerModels(t, t.items.filter((i) => i.kind !== "user"))).toEqual({ model: SONNET, by: HAIKU });
  });

  it("is the chat's model for an old chat with no record", () => {
    const t = fromMessages([asked("old"), said("An old answer.")]);
    expect(t.models).toEqual({});
    const items = t.items.filter((i) => i.kind !== "user");
    expect(answerModels(t, items)).toEqual({ model: null, by: null });
    expect(answerLabel(null, OPUS, false, modelLabel)).toBe("Opus 5.5");
    expect(answerLabel(null, "", false, modelLabel)).toBe("");
  });

  it("matches the live look once the turn is stored", () => {
    seq = 0;
    let live = startTurn(emptyTranscript(), "hello?");
    live = apply(live, [ev("step_started", { model: HAIKU }), ev("text_delta", { text: "Hi!" }), ev("stream_end")]);
    const stored = fromMessages([asked("hello?"), said("Hi!", HAIKU)]);
    const of = (t: Transcript) => answerModels(t, t.items.filter((i) => i.kind !== "user"));
    expect(of(stored)).toEqual(of(live));
  });
});
