import { describe, expect, it } from "vitest";
import type { StoredMessage } from "./api";
import { applyEvent, fromMessages, subagentsNote } from "./transcript";
import { workingChildren } from "./voiceWho";

// Delegation in the background (API 35, docs/design/agentic.md): the delegate turn that brings
// the reports, and the cards of a chat whose subagents work while no turn runs.

const CHAT: StoredMessage[] = [
  { role: "user", content: [{ type: "text", text: "look at A and B" }] },
  {
    role: "assistant",
    content: [
      { type: "tool_use", id: "d1", name: "delegate", input: { tasks: [{ goal: "A" }, { goal: "B" }] } },
    ],
  },
  {
    role: "user",
    content: [{ type: "tool_result", tool_use_id: "d1", content: "Started 2 subagent(s) in the background: alpha, beta." }],
  },
  { role: "assistant", content: [{ type: "text", text: "Handed both off." }] },
];
const KIDS = [
  { id: "c1", title: "Subagent: alpha", parent_call: "d1", run_state: "running", model: "fake/fake-1" },
  { id: "c2", title: "Subagent: beta", parent_call: "d1", run_state: "queued", model: "fake/fake-1" },
];

describe("subagents working in the background", () => {
  it("are working cards after the turn that delegated has ended", () => {
    const t = fromMessages(CHAT, KIDS);
    expect(workingChildren(t).map((c) => c.state)).toEqual(["running", "queued"]);
  });

  it("stay live when the turn whose call started them ends", () => {
    let t = fromMessages(CHAT.slice(0, 1));
    t = { ...t, running: true };
    t = applyEvent(t, { type: "tool_started", seq: 1, id: "d1", name: "delegate", summary: "1 task: alpha" });
    t = applyEvent(t, { type: "subagent_started", seq: 2, call_id: "d1", child_id: "c1", name: "alpha", goal: "A", model: "m" });
    t = applyEvent(t, { type: "tool_finished", seq: 3, id: "d1", name: "delegate", is_error: false, seconds: 0, preview: "Started 1" });
    t = applyEvent(t, { type: "text_delta", seq: 4, text: "Handed it off." });
    t = applyEvent(t, { type: "stream_end", seq: 5 });
    expect(t.running).toBe(false);
    expect(workingChildren(t).map((c) => c.id)).toEqual(["c1"]);
  });

  it("a call that waited for its children still stops them when its turn is stopped", () => {
    let t = fromMessages(CHAT.slice(0, 1));
    t = applyEvent(t, { type: "tool_started", seq: 1, id: "d1", name: "delegate", summary: "1 task: alpha" });
    t = applyEvent(t, { type: "subagent_started", seq: 2, call_id: "d1", child_id: "c1", name: "alpha", goal: "A", model: "m" });
    t = applyEvent(t, { type: "interrupted", seq: 3 });
    expect(workingChildren(t)).toEqual([]);
  });

  it("follow the chat's watch while no turn runs: progress, then the end", () => {
    let t = fromMessages(CHAT, KIDS);
    t = applyEvent(t, { type: "subagent_update", seq: 0, child_id: "c2", doing: "read_file notes.md" });
    expect(workingChildren(t).find((c) => c.id === "c2")).toMatchObject({ state: "running", doing: "read_file notes.md" });
    t = applyEvent(t, { type: "subagent_finished", seq: 0, child_id: "c1", state: "stopped", seconds: 3, steps: 1 });
    t = applyEvent(t, { type: "subagent_finished", seq: 0, child_id: "c2", state: "done", seconds: 4, steps: 2 });
    expect(workingChildren(t)).toEqual([]);
  });

  it("a delegate turn starts with a note that names them, once", () => {
    const event = {
      type: "subagents_reported",
      seq: 1,
      call_id: "d1",
      children: [
        { child_id: "c1", name: "alpha", state: "stopped" },
        { child_id: "c2", name: "beta", state: "done" },
      ],
      interrupted: false,
    };
    const text = "The subagents you delegated to are done: alpha (stopped), beta (done).";
    expect(subagentsNote(event)).toBe(text);
    let t = fromMessages(CHAT, KIDS);
    t = applyEvent(t, event);
    t = applyEvent(t, event); // followed again: not drawn twice
    const notes = t.items.filter((i) => i.kind === "process");
    expect(notes).toHaveLength(1);
    expect(notes[0]).toMatchObject({ text });
  });

  it("the stored note of a delegate turn reads the same as the live one", () => {
    const stored: StoredMessage[] = [
      ...CHAT,
      {
        role: "user",
        content: [
          {
            type: "text",
            text: "[Gary note] The subagents you delegated to are done: alpha (stopped), beta (done).\n\n## alpha: was stopped in 3 s, 1 requests\n[no report]\n\nThis note comes from Gary, not from the user. Report it.",
          },
        ],
      },
    ];
    const notes = fromMessages(stored, KIDS).items.filter((i) => i.kind === "process");
    expect(notes.map((n) => (n.kind === "process" ? n.text : ""))).toEqual([
      "The subagents you delegated to are done: alpha (stopped), beta (done).",
    ]);
  });

  it("a restart that cut them off says so", () => {
    const text = subagentsNote({ type: "subagents_reported", seq: 1, children: [{ name: "longjob", state: "stopped" }], interrupted: true });
    expect(text).toBe("Gary restarted while subagents you delegated to were working: longjob. Their work was cut off and they are gone.");
  });
});
