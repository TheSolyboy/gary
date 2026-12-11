import { describe, expect, it } from "vitest";
import type { VoiceSettings, WireEvent } from "./api";
import { applyEvent, emptyTranscript, startTurn, type Transcript } from "./transcript";
import { firstApproval, goalLine, voiceModelChoices, whoLine, whoTalks, workingChildren } from "./voiceWho";

const base: VoiceSettings = {
  enabled: true,
  ready: true,
  provider: "elevenlabs",
  voice: "",
  tts_model: "eleven_flash_v2_5",
  stt_model: "scribe_v3",
  language: "",
};
const CHAT = "claude/claude-opus-5-5";

describe("who talks in voice mode, API 29", () => {
  const fast = { claude: "claude/claude-haiku-5-5" };

  it("with nothing chosen is the fast model of the chat's provider, at low effort", () => {
    const who = whoTalks({ ...base, model: "", effort: "", read_only: true, trace: true, fast }, 29, CHAT);
    expect(who).toEqual({ model: "claude/claude-haiku-5-5", own: true, effort: "low", readOnly: true, known: true, choice: "auto" });
    expect(whoLine(who)).toBe("Haiku 5.5, low effort");
    // an effort he set goes with it
    expect(whoTalks({ ...base, model: "", effort: "high", read_only: true, fast }, 29, CHAT).effort).toBe("high");
  });

  it("a chat on a provider without a fast model talks on its own", () => {
    const who = whoTalks({ ...base, model: "", effort: "", read_only: true, fast }, 29, "lokal/big-1");
    expect(who).toMatchObject({ model: "lokal/big-1", own: false, effort: null, choice: "auto" });
  });

  it('"chat" is the chat\'s own model and effort; a model picked is that model', () => {
    expect(whoTalks({ ...base, model: "chat", effort: "", read_only: true, fast }, 29, CHAT)).toMatchObject({
      model: CHAT,
      own: false,
      choice: "chat",
    });
    expect(whoTalks({ ...base, model: "claude/claude-sonnet-5-5", effort: "", read_only: true, fast }, 29, CHAT)).toMatchObject({
      model: "claude/claude-sonnet-5-5",
      own: true,
      choice: "set",
    });
  });

  it("on API 28 an empty model is still the chat's own", () => {
    expect(whoTalks({ ...base, model: "", effort: "", read_only: true, fast }, 28, CHAT).model).toBe(CHAT);
  });

  it("the picker's own choices say what Automatic picks", () => {
    const [auto, same] = voiceModelChoices("claude/claude-haiku-5-5");
    expect(auto).toMatchObject({ value: "", label: "Automatic", hint: "a fast model, Haiku 5.5 here" });
    expect(same).toMatchObject({ value: "chat", label: "Same as the chat" });
    expect(voiceModelChoices()[0].hint).toBe("a fast model of the chat's provider");
  });
});

describe("who talks in voice mode", () => {
  it("is the voice model when one is set, with its effort", () => {
    const who = whoTalks({ ...base, model: "claude/claude-haiku-5-5", effort: "low", read_only: true }, 28, CHAT);
    expect(who).toEqual({ model: "claude/claude-haiku-5-5", own: true, effort: "low", readOnly: true, known: true, choice: "set" });
    expect(whoLine(who)).toBe("Haiku 5.5, low effort");
  });

  it("is the chat's own model when the setting is empty", () => {
    const who = whoTalks({ ...base, model: "", effort: "", read_only: true }, 28, CHAT);
    expect(who).toMatchObject({ model: CHAT, own: false, effort: null, readOnly: true, known: true });
    expect(whoLine(who)).toBe("Opus 5.5");
  });

  it("an effort alone changes nothing about the model, and the line says only the model", () => {
    const who = whoTalks({ ...base, model: "", effort: "low", read_only: true }, 28, CHAT);
    expect(who.model).toBe(CHAT);
    expect(whoLine(who)).toBe("Opus 5.5");
  });

  it("read_only off is shown as off; on is the default for anything but false", () => {
    expect(whoTalks({ ...base, model: "", effort: "", read_only: false }, 28, CHAT).readOnly).toBe(false);
    expect(whoTalks({ ...base, model: "", effort: "", read_only: true }, 28, CHAT).readOnly).toBe(true);
  });

  it("a Gary below API 28 has no such settings: the chat's model, nothing is claimed about reading", () => {
    // the API level says so, or the fields are missing
    for (const [settings, api] of [
      [base, 27],
      [base, 28],
      [{ ...base, model: "x/y", effort: "low", read_only: true }, 27],
      [undefined, 28],
    ] as const) {
      const who = whoTalks(settings, api, CHAT);
      expect(who).toEqual({ model: CHAT, own: false, effort: null, readOnly: false, known: false, choice: "chat" });
    }
  });
});

let seq = 0;
const ev = (type: string, fields: Record<string, unknown> = {}): WireEvent => ({ type, seq: ++seq, ...fields });
const run = (t: Transcript, events: WireEvent[]) => events.reduce((acc, e) => applyEvent(acc, e, 1000), t);

/** A spoken turn that handed a job over: the delegate row with one subagent under it. */
function handedOver(): Transcript {
  return run(startTurn(emptyTranscript(), "tidy the folder"), [
    ev("tool_started", { id: "c1", name: "delegate", summary: "1 task" }),
    ev("subagent_started", { call_id: "c1", child_id: "kid1", name: "tidy", goal: "delete /tmp/old\nand report", model: CHAT }),
    ev("subagent_update", { child_id: "kid1", doing: "terminal rm -rf /tmp/old" }),
  ]);
}

describe("a subagent working for the voice model", () => {
  it("is listed while it is queued or running, with what it does", () => {
    const t = handedOver();
    const kids = workingChildren(t);
    expect(kids.map((k) => [k.id, k.state, k.doing, k.model])).toEqual([["kid1", "running", "terminal rm -rf /tmp/old", CHAT]]);
  });

  it("is gone from the list when it has finished", () => {
    const t = run(handedOver(), [ev("subagent_finished", { child_id: "kid1", state: "done", seconds: 4 })]);
    expect(workingChildren(t)).toEqual([]);
  });

  it("nothing is listed in a turn that handed nothing over", () => {
    expect(workingChildren(startTurn(emptyTranscript(), "hello"))).toEqual([]);
  });

  it("a goal is cut to one short line", () => {
    expect(goalLine("delete /tmp/old\nand   report")).toBe("delete /tmp/old and report");
    const long = goalLine("x".repeat(300), 40);
    expect(long).toHaveLength(40);
    expect(long.endsWith("…")).toBe(true);
  });
});

describe("the approval the voice panel shows", () => {
  it("is a subagent's, with its name, and is answered by the approval's own id", () => {
    const t = run(handedOver(), [
      ev("approval_needed", { id: "ap9", child_id: "kid1", name: "terminal", summary: "rm -rf /tmp/old", reason: "deletes files" }),
    ]);
    expect(firstApproval(t)).toEqual({
      id: "ap9",
      name: "terminal",
      summary: "rm -rf /tmp/old",
      reason: "deletes files",
      from: "tidy",
    });
  });

  it("is the turn's own call before a subagent's, with the trust check's words", () => {
    const t = run(handedOver(), [
      ev("approval_needed", { id: "ap9", child_id: "kid1", name: "terminal", summary: "rm -rf /tmp/old", reason: "deletes files" }),
      ev("tool_started", { id: "c2", name: "terminal", summary: "git push" }),
      ev("approval_needed", { id: "c2", reason: "pushes", trust_reason: "you did not name the remote" }),
    ]);
    expect(firstApproval(t)).toMatchObject({ id: "c2", from: null, reason: "pushes", trustReason: "you did not name the remote" });
  });

  it("is none when nothing waits, or when it was answered", () => {
    expect(firstApproval(handedOver())).toBeNull();
    const asked = run(handedOver(), [ev("approval_needed", { id: "ap9", child_id: "kid1", name: "terminal", summary: "x", reason: "y" })]);
    const answered = run(asked, [ev("subagent_update", { child_id: "kid1", doing: "terminal x" })]);
    expect(firstApproval(answered)).toBeNull();
  });
});
