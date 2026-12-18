import { describe, expect, it } from "vitest";
import type { StoredMessage } from "./api";
import { canFork, forkIndex, forkPoint } from "./fork";
import { fromMessages, isAnswer } from "./transcript";

const said = (role: "user" | "assistant", text: string): StoredMessage => ({
  role,
  content: [{ type: "text", text }],
});

// a question, a tool round, the answer; a second question and its answer
const CHAT: StoredMessage[] = [
  said("user", "first question"),
  { role: "assistant", content: [{ type: "tool_use", id: "t1", name: "terminal", input: { command: "ls" } }] },
  { role: "user", content: [{ type: "tool_result", tool_use_id: "t1", content: "a b" }] },
  said("assistant", "first answer"),
  said("user", "second question"),
  said("assistant", "second answer"),
];

describe("forking from an answer", () => {
  it("knows Gary's answers: his messages without a tool call", () => {
    expect(CHAT.map(isAnswer)).toEqual([false, false, false, true, false, true]);
  });

  it("marks the text that ends an answer with its message", () => {
    const texts = fromMessages(CHAT).items.filter((item) => item.kind === "text");
    expect(texts.map((item) => (item.kind === "text" ? item.forkAt : null))).toEqual([3, 5]);
  });

  it("finds the answer of the n-th block of Gary's in what is stored", () => {
    expect(forkIndex(CHAT, 0)).toBe(3);
    expect(forkIndex(CHAT, 1)).toBe(5);
    expect(forkIndex(CHAT, 2)).toBeNull();
  });

  it("offers no fork for a block with no words of Gary's yet", () => {
    const working = fromMessages(CHAT.slice(0, 3)).items;
    expect(canFork(working)).toBe(false);
    expect(forkPoint(working)).toBeNull();
    expect(canFork(fromMessages(CHAT).items)).toBe(true);
  });
});
