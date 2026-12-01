import { describe, expect, it } from "vitest";
import type { StoredMessage, WireEvent } from "./api";
import { turnState } from "./quiff";
import {
  answerApproval,
  answerQuestion,
  answerText,
  applyEvent,
  beforeRunningTurn,
  emptyTranscript,
  fromMessages,
  groupSummary,
  questionFailed,
  startTurn,
  waitsForUser,
  type Item,
  type Transcript,
} from "./transcript";

let seq = 0;
function feed(t: Transcript, ...events: Omit<WireEvent, "seq">[]): Transcript {
  for (const event of events) {
    seq += 1;
    t = applyEvent(t, { ...event, seq } as WireEvent, 1000);
  }
  return t;
}

function tools(t: Transcript) {
  return t.items.filter((i): i is Extract<Item, { kind: "tools" }> => i.kind === "tools");
}

describe("subagents", () => {
  it("draws children under their delegate call, live, with a child's approval", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "split the work");
    t = feed(
      t,
      { type: "tool_started", id: "d1", name: "delegate", summary: "2 tasks: a; b" },
      { type: "subagent_started", call_id: "d1", child_id: "s-a", name: "a", goal: "count", model: "m" },
      { type: "subagent_started", call_id: "d1", child_id: "s-b", name: "b", goal: "read", model: "m" },
      { type: "subagent_update", child_id: "s-a", doing: "terminal ls" },
      { type: "approval_needed", id: "c9", name: "terminal", summary: "rm -rf x", reason: "deletes", child: "b", child_id: "s-b" },
    );
    let row = tools(t)[0].tools[0];
    expect(row.children?.map((c) => [c.name, c.state])).toEqual([
      ["a", "running"],
      ["b", "queued"],
    ]);
    expect(row.children?.[0].doing).toBe("terminal ls");
    expect(row.children?.[1].approval?.state).toBe("pending");
    expect(waitsForUser(t)).toBe(true);
    expect(turnState(t)).toBe("waiting");
    t = answerApproval(t, "c9", true);
    row = tools(t)[0].tools[0];
    expect(row.children?.[1].approval?.state).toBe("approved");
    t = feed(
      t,
      { type: "subagent_finished", child_id: "s-a", state: "done", seconds: 4, steps: 2, error: "" },
      { type: "subagent_finished", child_id: "s-b", state: "timeout", seconds: 9, steps: 5, error: "stopped after 9 s" },
      { type: "tool_finished", id: "d1", name: "delegate", is_error: false, seconds: 9, preview: "## a" },
    );
    row = tools(t)[0].tools[0];
    expect(row.children?.map((c) => c.state)).toEqual(["done", "timeout"]);
    expect(row.children?.[1].error).toBe("stopped after 9 s");
    expect(groupSummary([row])).toBe("Ran subagents once");
  });

  it("an interrupt stops children that still work", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "go");
    t = feed(
      t,
      { type: "tool_started", id: "d1", name: "delegate", summary: "" },
      { type: "subagent_started", call_id: "d1", child_id: "s-a", name: "a", goal: "", model: "m" },
      { type: "interrupted" },
    );
    expect(tools(t)[0].tools[0].children?.[0].state).toBe("stopped");
  });

  it("a stored delegate call gets its children from the session", () => {
    const messages: StoredMessage[] = [
      { role: "user", content: [{ type: "text", text: "go" }] },
      { role: "assistant", content: [{ type: "tool_use", id: "d1", name: "delegate", input: {} }] },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "d1", content: "## a: done" }] },
    ];
    const t = fromMessages(messages, [
      { id: "s-a", title: "Subagent: a", parent_call: "d1", run_state: "done", model: "m" },
      { id: "s-x", title: "Subagent: x", parent_call: "other", run_state: "done", model: "m" },
    ]);
    expect(tools(t)[0].tools[0].children?.map((c) => [c.id, c.name, c.state])).toEqual([["s-a", "a", "done"]]);
  });
});

describe("questions", () => {
  it("a question waits, is answered, and the tool row is not drawn", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "paint");
    t = feed(
      t,
      { type: "tool_started", id: "q1", name: "clarify", summary: "Which?" },
      { type: "clarify_needed", id: "q1", question: "Which?", choices: ["red", "blue"] },
    );
    expect(tools(t)).toHaveLength(0);
    const q = () => t.items.find((i) => i.kind === "question") as Extract<Item, { kind: "question" }>;
    expect(q().state).toBe("pending");
    expect(turnState(t)).toBe("waiting");
    t = answerQuestion(t, "q1", "blue");
    expect(q().state).toBe("sending");
    t = questionFailed(t, "q1");
    expect(q().state).toBe("pending");
    t = answerQuestion(t, "q1", null);
    expect(q().answer).toBe("left to Gary");
    t = feed(t, { type: "tool_finished", id: "q1", name: "clarify", is_error: false, seconds: 3, preview: "The user answered: blue" });
    expect(q().state).toBe("answered");
    expect(q().answer).toBe("blue");
    expect(waitsForUser(t)).toBe(false);
  });

  it("a stored question shows its answer", () => {
    const t = fromMessages([
      { role: "user", content: [{ type: "text", text: "paint" }] },
      { role: "assistant", content: [{ type: "tool_use", id: "q1", name: "clarify", input: { question: "Which?", choices: ["red"] } }] },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "q1", content: "Nobody can answer now; decide yourself and say what you assumed." }] },
    ]);
    const q = t.items.find((i) => i.kind === "question") as Extract<Item, { kind: "question" }>;
    expect(q.state).toBe("answered");
    expect(q.answer).toBe("left to Gary");
    expect(answerText("The user answered: two\nlines")).toBe("two\nlines");
  });
});

describe("background processes and skills", () => {
  const NOTE = "[Gary note] Background process p2 (`npm run dev`) ended with exit code 1. Its last output:\nboom";

  it("a notify turn's message is a note, not something the user said", () => {
    const messages: StoredMessage[] = [
      { role: "user", content: [{ type: "text", text: `${NOTE}\n\nThis note comes from Gary, not from the user. Act on it.` }] },
      { role: "assistant", content: [{ type: "text", text: "It crashed." }] },
    ];
    const t = fromMessages(messages);
    expect(t.items.map((i) => i.kind)).toEqual(["process", "text"]);
    const note = t.items[0] as Extract<Item, { kind: "process" }>;
    expect(note.processId).toBe("p2");
    expect(note.exitCode).toBe(1);
    // following that turn again draws the note once
    let live = { ...fromMessages(beforeRunningTurn(messages.slice(0, 1))), running: true };
    live = feed(live, { type: "process_note", process_id: "p2", command: "npm run dev", exit_code: 1, tail: "boom" });
    expect(live.items.filter((i) => i.kind === "process")).toHaveLength(1);
  });

  it("a note after tool results is drawn as a note, and does not start a turn", () => {
    const messages: StoredMessage[] = [
      { role: "user", content: [{ type: "text", text: "build" }] },
      { role: "assistant", content: [{ type: "tool_use", id: "c1", name: "terminal", input: {} }] },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "c1", content: "ok" }, { type: "text", text: NOTE }] },
    ];
    const t = fromMessages(messages);
    expect(t.items.filter((i) => i.kind === "user")).toHaveLength(1);
    expect(t.items.filter((i) => i.kind === "process")).toHaveLength(1);
    expect(beforeRunningTurn(messages)).toHaveLength(1);
  });

  it("process notes and skills arrive live", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "x");
    t = feed(
      t,
      { type: "process_note", process_id: "p1", command: "make", exit_code: null, tail: "" },
      { type: "skill_changed", name: "deploy", action: "create", file: "SKILL.md" },
    );
    const kinds = t.items.map((i) => i.kind);
    expect(kinds).toEqual(["user", "process", "skill"]);
    expect((t.items[1] as Extract<Item, { kind: "process" }>).text).toContain("was stopped");
  });
});
