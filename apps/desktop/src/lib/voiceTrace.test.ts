// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { GaryClient, TraceEvent } from "./api";
import { VoiceTrace, traceOn } from "./voiceTrace";

function client(answer: () => Promise<unknown> = async () => ({ kept: 1, dropped: 0 })) {
  const sent: { id: string; who: string; events: TraceEvent[] }[] = [];
  const fake = {
    voiceTrace: vi.fn((id: string, who: string, events: TraceEvent[]) => {
      sent.push({ id, who, events });
      return answer();
    }),
  };
  return { fake: fake as unknown as GaryClient, sent };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("voice mode's trace", () => {
  it("is on only when the daemon says it keeps traces (API 29)", () => {
    expect(traceOn({ trace: true })).toBe(true);
    expect(traceOn({ trace: false })).toBe(false);
    expect(traceOn({})).toBe(false); // an older Gary has no `trace`
    expect(traceOn(null)).toBe(false);
  });

  it("sends small batches of short values, every few seconds or when many piled up", async () => {
    const { fake, sent } = client();
    const trace = new VoiceTrace();
    trace.start(fake, true);
    trace.add("phase", { from: "listening", to: "hearing", reason: "speech-start" });
    trace.add("speech_start", { db: -31.234, floor: -52.06 });
    trace.add("speak", { error: "x".repeat(500), ms: 212.37, skipped: undefined });
    expect(sent).toHaveLength(0);
    vi.advanceTimersByTime(4100);
    expect(sent).toHaveLength(1);
    const [phase, level, speak] = sent[0].events;
    expect(sent[0].who).toBe("web");
    expect(phase).toMatchObject({ kind: "phase", to: "hearing", reason: "speech-start" });
    expect(level).toMatchObject({ db: -31.2, floor: -52.1 });
    expect((speak.error as string).length).toBe(200);
    expect(speak.ms).toBe(212.4);
    expect("skipped" in speak).toBe(false);
    for (let i = 0; i < 40; i++) trace.add("level", { db: -40 });
    expect(sent).toHaveLength(2);
    expect(sent[1].events).toHaveLength(40);
    // one session, one id
    expect(sent[1].id).toBe(sent[0].id);
  });

  it("is off when the daemon says so, sends nothing when not on, and stops after a failure", async () => {
    const off = client(async () => ({ kept: 0, dropped: 0, off: true }));
    const trace = new VoiceTrace();
    trace.start(off.fake, true);
    trace.add("open");
    trace.flush();
    await Promise.resolve();
    await Promise.resolve();
    trace.add("phase");
    trace.flush();
    expect(off.sent).toHaveLength(1);

    const none = client();
    trace.start(none.fake, false);
    trace.add("open");
    trace.stop();
    expect(none.sent).toHaveLength(0);

    const broken = client(async () => {
      throw new Error("down");
    });
    trace.start(broken.fake, true);
    trace.add("open");
    trace.flush();
    await Promise.resolve();
    await Promise.resolve();
    trace.add("phase");
    trace.stop();
    expect(broken.sent).toHaveLength(1);
  });
});
