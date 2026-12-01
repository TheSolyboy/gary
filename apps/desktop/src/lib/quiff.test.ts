import { describe, expect, it } from "vitest";
import type { WireEvent } from "./api";
import {
  DWELL_MS,
  QUIFF_MOVES,
  QUIFF_STATES,
  anim,
  ask,
  endState,
  frameAt,
  REST_MS,
  nextChange,
  quiffBox,
  settle,
  toolState,
  turnState,
  type Showing,
} from "./quiff";
import { QUIFF, QUIFF_PALETTE } from "./quiffData";
import { answerApproval, applyEvent, emptyTranscript, startTurn, type Transcript } from "./transcript";

let seq = 0;
function ev(type: string, fields: Record<string, unknown> = {}): WireEvent {
  seq += 1;
  return { type, seq, ...fields };
}

function apply(t: Transcript, ...events: WireEvent[]): Transcript {
  return events.reduce((acc, e) => applyEvent(acc, e, 1000), t);
}

describe("Quiff's frames", () => {
  it("has every state in both sizes, each with frames of one size and known colours", () => {
    for (const size of ["full", "compact"] as const) {
      expect(Object.keys(QUIFF[size]).sort()).toEqual([...QUIFF_STATES, ...QUIFF_MOVES].sort());
      for (const state of [...QUIFF_STATES, ...QUIFF_MOVES]) {
        const a = QUIFF[size][state];
        const sizes = new Set(a.frames.map((f) => `${f[0].length}x${f.length}`));
        expect(sizes.size).toBe(1);
        for (const frame of a.frames) {
          for (const row of frame) for (const ch of row) expect(ch === "." || ch in QUIFF_PALETTE).toBe(true);
        }
        expect(a.loop).toBe(!(state === "done" || state === "error" || QUIFF_MOVES.includes(state)));
      }
    }
  });

  it("plays loops around and one-shots once", () => {
    const idle = anim("full", "idle");
    expect([0, 449, 450, 1350].map((ms) => frameAt(idle, ms))).toEqual([0, 0, 1, 0]);
    const done = anim("full", "done");
    expect(frameAt(done, done.ms * done.frames.length - 1)).toBe(done.frames.length - 1);
    expect(frameAt(done, done.ms * done.frames.length)).toBeNull();
    expect(done.next).toBe("idle");
  });

  it("idles calmly: one round of its frames, then a rest on the first", () => {
    const idle = anim("full", "idle");
    const round = idle.ms * idle.frames.length;
    const rest = REST_MS.idle ?? 0;
    expect(rest).toBeGreaterThan(1000);
    expect(frameAt(idle, idle.ms, rest)).toBe(1);
    expect(frameAt(idle, round + 10, rest)).toBe(0); // resting
    expect(frameAt(idle, round + rest - 1, rest)).toBe(0);
    expect(frameAt(idle, round + rest + idle.ms, rest)).toBe(1); // the next round
    const s = { state: "idle" as const, since: 0, pending: null };
    expect(nextChange(s, "full", round + 10)).toBe(rest - 10); // sleeps through the rest
  });

  it("draws every state in one box so the body stays put", () => {
    const [left, top, width, height] = quiffBox("compact");
    for (const state of QUIFF_STATES) {
      const a = anim("compact", state);
      expect(-left - a.anchor[0]).toBeGreaterThanOrEqual(0);
      expect(-top - a.anchor[1]).toBeGreaterThanOrEqual(0);
      expect(a.frames[0][0].length - a.anchor[0]).toBeLessThanOrEqual(width + left);
      expect(a.frames[0].length - a.anchor[1]).toBeLessThanOrEqual(height + top);
    }
    expect(quiffBox("full", ["idle"])).toEqual([0, 0, 16, 13]);
  });
});

describe("Quiff's state in a turn", () => {
  it("maps tools to states", () => {
    expect(toolState("terminal")).toBe("command");
    expect(toolState("read_file")).toBe("reading");
    expect(toolState("web_fetch")).toBe("reading");
    expect(toolState("skill_view")).toBe("reading");
    expect(toolState("memory_recall")).toBe("memory");
    expect(toolState("write_file")).toBe("working");
    expect(toolState("mcp_call")).toBe("working");
  });

  it("follows the events of a turn", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "clean up");
    expect(turnState(t, true)).toBe("memory");
    expect(turnState(t, false)).toBe("thinking");
    t = apply(t, ev("memory_recalled", { ms: 30, results: 0, outcome: "ok" }));
    expect(turnState(t, true)).toBe("thinking");
    t = apply(t, ev("text_delta", { text: "Let me look." }));
    expect(turnState(t)).toBe("writing");
    t = apply(t, ev("tool_started", { id: "a", name: "terminal", summary: "ls" }));
    expect(turnState(t)).toBe("command");
    t = apply(t, ev("tool_started", { id: "b", name: "read_file", summary: "x" }));
    expect(turnState(t)).toBe("reading");
    t = apply(t, ev("tool_finished", { id: "b", name: "read_file", is_error: false, seconds: 0.1, preview: "" }));
    expect(turnState(t)).toBe("command");
    t = apply(t, ev("tool_finished", { id: "a", name: "terminal", is_error: false, seconds: 0.1, preview: "" }));
    expect(turnState(t)).toBe("thinking");
    t = apply(
      t,
      ev("tool_started", { id: "c", name: "terminal", summary: "rm -rf x" }),
      ev("approval_needed", { id: "c", name: "terminal", summary: "rm -rf x", reason: "deletes" }),
    );
    expect(turnState(t)).toBe("waiting");
    t = answerApproval(t, "c", true);
    expect(turnState(t)).toBe("command");
    t = apply(t, ev("tool_finished", { id: "c", name: "terminal", is_error: false, seconds: 0.1, preview: "" }));
    t = apply(t, ev("text_delta", { text: "Done." }), ev("turn_done", { stop_reason: "end_turn" }), ev("stream_end"));
    expect(turnState(t)).toBe("idle");
    expect(endState(t)).toBe("done");
  });

  it("ends in error when the turn did", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "hi");
    t = apply(t, ev("turn_error", { message: "boom" }), ev("stream_end"));
    expect(endState(t)).toBe("error");
  });
});

describe("how long a state shows", () => {
  it("lets a state have its time before the next, but never makes waiting wait", () => {
    let s: Showing = { state: "thinking", since: 0, pending: null };
    s = ask(s, "command", 100);
    expect(s).toMatchObject({ state: "thinking", since: 0, pending: "command" });
    expect(nextChange(s, "full", 100)).toBeLessThanOrEqual(DWELL_MS - 100);
    s = settle(s, "full", DWELL_MS + 1);
    expect(s.state).toBe("command");
    expect(ask(s, "waiting", DWELL_MS + 2).state).toBe("waiting");
  });

  it("shows a quick tool even when the turn is back where it was before its time is up", () => {
    let s: Showing = { state: "thinking", since: 0, pending: null };
    s = ask(s, "command", 100); // the command starts...
    s = ask(s, "thinking", 140); // ...and is done 40 ms later
    expect(s.pending).toBe("command");
    expect(settle(s, "full", DWELL_MS + 1).state).toBe("command");
  });

  it("shows a quick tool even when text starts streaming before its turn came", () => {
    let s: Showing = { state: "thinking", since: 0, pending: null };
    s = ask(s, "command", 100);
    s = ask(s, "thinking", 140);
    s = ask(s, "writing", 200);
    expect(s).toMatchObject({ state: "thinking", pending: "command", next: "writing" });
    s = settle(s, "full", DWELL_MS + 1);
    expect(s).toMatchObject({ state: "command", pending: "writing" });
    s = settle(s, "full", 2 * DWELL_MS + 1);
    expect(s.state).toBe("writing");
  });

  it("turns a finished one-shot into idle", () => {
    const done = anim("full", "done");
    const s = settle({ state: "done", since: 0, pending: null }, "full", done.ms * done.frames.length + 5);
    expect(s.state).toBe("idle");
  });
});
