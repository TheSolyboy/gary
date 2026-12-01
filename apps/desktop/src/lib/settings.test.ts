// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from "vitest";
import { BrowserConnectionStore, MemoryConnectionStore } from "./settings";
import { ago, compactNumber, duration, modelLabel, recallText, sessionTitle, until } from "./strings";

describe("connection stores", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  it("the browser store keeps the token out of localStorage", async () => {
    const store = new BrowserConnectionStore();
    await store.save({ url: "http://127.0.0.1:7517", token: "secret" });
    expect(JSON.stringify(localStorage)).not.toContain("secret");
    expect(await store.load()).toEqual({ url: "http://127.0.0.1:7517", token: "secret" });
    await store.clear();
    expect(await store.load()).toBeNull();
    expect(localStorage.getItem("gary.url")).toBe("http://127.0.0.1:7517");
  });

  it("the memory store hands out copies", async () => {
    const store = new MemoryConnectionStore();
    expect(await store.load()).toBeNull();
    await store.save({ url: "u", token: "t" });
    const loaded = await store.load();
    loaded!.token = "changed";
    expect((await store.load())!.token).toBe("t");
  });
});

describe("formatting", () => {
  it("numbers, durations and times read like the terminal", () => {
    expect(compactNumber(950)).toBe("950");
    expect(compactNumber(1500)).toBe("1.5 k");
    expect(compactNumber(12_400)).toBe("12 k");
    expect(compactNumber(1_395_336)).toBe("1.4 M");
    expect(duration(0.42)).toBe("0.4s");
    expect(duration(252)).toBe("4m 12s");
    expect(duration(7500)).toBe("2h 5m");
    const now = Date.UTC(2026, 10, 23, 12, 0, 0);
    expect(ago(now / 1000 - 30, now)).toBe("now");
    expect(ago(now / 1000 - 300, now)).toBe("5m");
    expect(ago(now / 1000 - 7200, now)).toBe("2h");
    expect(until(now / 1000 + 600, now)).toBe("in 10m");
  });

  it("model names and titles", () => {
    expect(modelLabel("claude/claude-haiku-5-5")).toBe("Haiku 5.5");
    expect(modelLabel("claude/claude-opus-5")).toBe("Opus 5");
    expect(modelLabel("openrouter/gpt-5.1")).toBe("gpt-5.1");
    expect(sessionTitle("Jobb: Morning report", "x")).toBe("Morning report");
    expect(sessionTitle("", "20261123-181946-d90a")).toBe("Session d90a");
  });

  it("recall rows match the terminal's wording", () => {
    expect(recallText("ok", 5, 320)).toBe("recalled 5 memories · 320 ms");
    expect(recallText("ok", 1, 80)).toBe("recalled 1 memory · 80 ms");
    expect(recallText("ok", 0, 80)).toBe("no memories matched · 80 ms");
    expect(recallText("down", 0, 0)).toBe("memory is not running, answered without it");
  });
});
