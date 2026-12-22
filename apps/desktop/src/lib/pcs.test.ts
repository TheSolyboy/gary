import { describe, expect, it } from "vitest";
import { GaryClient } from "./api";
import { pcLine } from "./pcs";
import { applyEvent, emptyTranscript, startTurn, type Transcript } from "./transcript";

const row = (t: Transcript) => {
  const group = t.items.find((item) => item.kind === "tools");
  return group?.kind === "tools" ? group.tools[0] : undefined;
};

describe("a call on a PC", () => {
  it("says which PC asks, until it is answered", () => {
    let t = startTurn(emptyTranscript(), "go");
    t = applyEvent(t, { seq: 1, type: "tool_started", id: "c1", name: "pc_run", summary: "npm test" });
    t = applyEvent(t, { seq: 1, type: "tool_waiting", id: "c1", where: "desk", why: "the command is not on the list" });
    expect(row(t)?.asked).toEqual({ where: "desk", why: "the command is not on the list" });
    t = applyEvent(t, { seq: 1, type: "tool_waiting", id: "c1", where: "", why: "" });
    expect(row(t)?.asked).toBeUndefined();
    t = applyEvent(t, { seq: 1, type: "tool_waiting", id: "c1", where: "desk", why: "x" });
    t = applyEvent(t, { seq: 1, type: "tool_finished", id: "c1", name: "pc_run", is_error: false, seconds: 1, preview: "ok" });
    expect(row(t)?.asked).toBeUndefined();
    expect(row(t)?.status).toBe("ok");
  });
});

describe("a message", () => {
  const sent = async (node: string | null | undefined) => {
    let body: Record<string, unknown> = {};
    const client = new GaryClient({ url: "http://gary.test", token: "t" }, async (_url, init) => {
      body = JSON.parse(String(init?.body));
      return new Response("", { status: 200, headers: { "content-type": "text/event-stream" } });
    });
    if (node !== undefined) client.writtenOn = async () => node;
    for await (const event of client.turn("s1", "hi")) void event;
    return body;
  };

  it("names the PC it was written on, when there is one", async () => {
    expect(await sent("abc")).toEqual({ text: "hi", node: "abc" });
    expect(await sent(null)).toEqual({ text: "hi" });
    expect(await sent(undefined)).toEqual({ text: "hi" });
  });
});

it("a PC in one line", () => {
  const pc = { id: "a", name: "desk", os: "macos", online: true, default: false, paired_at: 0 };
  expect(pcLine(pc)).toBe("macOS, online");
});
