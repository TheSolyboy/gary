import { afterEach, describe, expect, it, vi } from "vitest";

// the microphone and the speaker are the browser's: stood in, and counted
const opened = vi.hoisted(() => ({ mic: 0 }));
vi.mock("./voiceAudio", () => ({
  Mic: {
    open: () => {
      opened.mic++;
      return new Promise(() => undefined);
    },
  },
  MicError: class extends Error {},
  Speaker: class {
    unlock() {}
    close() {}
  },
  silence: () => ({}),
}));

// voice mode keeps its timers on the window
vi.stubGlobal("window", globalThis);

import type { GaryClient } from "./api";
import { listenGate, voice, type VoiceHost } from "./voice";

const host = (): VoiceHost => ({
  client: { base: "http://gary.test", token: "t" } as unknown as GaryClient,
  send: async () => true,
  answer: () => undefined,
  interrupt: () => undefined,
});

afterEach(() => {
  voice.close();
  listenGate(null);
  opened.mic = 0;
});

describe("voice mode asks before the microphone goes on, where a tap may not be meant (Earshot)", () => {
  it("opens nothing while Gary's card asks, and nothing at all on a no", async () => {
    let answer: (yes: boolean) => void = () => undefined;
    let asked = 0;
    listenGate({ needed: () => true, ask: () => ((asked++), new Promise((resolve) => (answer = resolve))) });
    voice.open(host());
    voice.open(host()); // a second tap while asking asks nothing more
    expect(asked).toBe(1);
    expect(voice.on).toBe(false);
    expect(opened.mic).toBe(0);
    answer(false);
    await Promise.resolve();
    await Promise.resolve();
    expect(voice.on).toBe(false);
    expect(opened.mic).toBe(0);
  });

  it("asks nothing when it is not needed (no stylesheet): the tap opens it, as before", () => {
    let asked = 0;
    listenGate({ needed: () => false, ask: async () => ((asked++), true) });
    voice.open(host());
    expect(asked).toBe(0);
    expect(voice.on).toBe(true);
    expect(opened.mic).toBe(1);
  });

  it("opens on a yes, and a close while asking opens nothing later", async () => {
    let answer: (yes: boolean) => void = () => undefined;
    listenGate({ needed: () => true, ask: () => new Promise((resolve) => (answer = resolve)) });
    voice.open(host());
    voice.close();
    answer(true);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(voice.on).toBe(false);
    voice.open(host());
    answer(true);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(voice.on).toBe(true);
    expect(opened.mic).toBe(1);
  });
});
