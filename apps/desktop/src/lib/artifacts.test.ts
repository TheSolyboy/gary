import { describe, expect, it } from "vitest";
import type { ArtifactSummary, StoredMessage, WireEvent } from "./api";
import {
  PANEL,
  SANDBOX,
  clampShare,
  fenced,
  fileName,
  framed,
  kindChip,
  kindIcon,
  shareAt,
  splitPinned,
  stepVersion,
} from "./artifacts";
import { turnState } from "./quiff";
import { applyEvent, artifactExcerpt, emptyTranscript, fromMessages, startTurn, type ArtifactItem, type Transcript } from "./transcript";

function feed(t: Transcript, events: Omit<WireEvent, "seq">[]): Transcript {
  let seq = t.seq;
  for (const event of events) t = applyEvent(t, { ...event, seq: ++seq } as WireEvent);
  return t;
}

const card = (t: Transcript) => t.items.find((i): i is ArtifactItem => i.kind === "artifact");

describe("artifact cards in a live turn", () => {
  it("shows writing while the content streams, then what was made", () => {
    let t = startTurn(emptyTranscript(), "make a timer");
    t = feed(t, [{ type: "tool_writing", id: "c1", name: "artifact" }]);
    expect(card(t)).toMatchObject({ status: "writing", callId: "c1", title: "" });
    expect(turnState(t)).toBe("writing");
    t = feed(t, [{ type: "tool_started", id: "c1", name: "artifact", summary: "create html: Pomodoro" }]);
    expect(card(t)).toMatchObject({ status: "running", title: "Pomodoro", artifactKind: "html", action: "create" });
    t = feed(t, [
      {
        type: "tool_finished",
        id: "c1",
        name: "artifact",
        is_error: false,
        seconds: 0.1,
        preview: "Created artifact art-1a2b v1",
        artifact: { id: "art-1a2b", version: 1, title: "Pomodoro", kind: "html", language: "", excerpt: "25:00 Start" },
      },
    ]);
    expect(card(t)).toMatchObject({ status: "ok", id: "art-1a2b", version: 1, excerpt: "25:00 Start" });
    // a card, never a plain tool row as well
    expect(t.items.some((i) => i.kind === "tools")).toBe(false);
  });

  it("list and read stay tool rows, and the early card goes", () => {
    let t = startTurn(emptyTranscript(), "find it");
    t = feed(t, [
      { type: "tool_writing", id: "c1", name: "artifact" },
      { type: "tool_started", id: "c1", name: "artifact", summary: "read art-1" },
    ]);
    expect(card(t)).toBeUndefined();
    expect(t.items.find((i) => i.kind === "tools")).toMatchObject({ tools: [{ name: "artifact", summary: "read art-1" }] });
  });

  it("an update without tool_writing gets its card, a failure says why", () => {
    let t = startTurn(emptyTranscript(), "change it");
    t = feed(t, [
      { type: "tool_started", id: "c2", name: "artifact", summary: "update art-9 (2 edits)" },
      { type: "tool_finished", id: "c2", name: "artifact", is_error: true, seconds: 0, preview: "Edit 1: 'old' was not found." },
    ]);
    expect(card(t)).toMatchObject({ action: "update", id: "art-9", status: "error", error: "Edit 1: 'old' was not found." });
  });

  it("a trust check's approval on an artifact call gets a row to answer in", () => {
    let t = startTurn(emptyTranscript(), "x");
    t = feed(t, [
      { type: "tool_started", id: "c3", name: "artifact", summary: "create svg: Logo" },
      { type: "approval_needed", id: "c3", name: "artifact", summary: "create svg: Logo", reason: "trust" },
    ]);
    expect(card(t)?.status).toBe("running");
    expect(t.items.find((i) => i.kind === "tools")).toMatchObject({ tools: [{ id: "c3", status: "waiting" }] });
  });
});

describe("artifact cards from stored messages", () => {
  it("rebuilds create and update cards with their ids and versions", () => {
    const messages: StoredMessage[] = [
      { id: 1, role: "user", content: "make a doc", created_at: 1 },
      {
        id: 2,
        role: "assistant",
        content: [
          { type: "tool_use", id: "c1", name: "artifact", input: { action: "create", title: "Plan", kind: "markdown", content: "# Plan\n\n- **one**" } },
          { type: "tool_use", id: "c2", name: "artifact", input: { action: "list" }, summary: "list" },
        ],
        created_at: 2,
      },
      {
        id: 3,
        role: "user",
        content: [
          { type: "tool_result", tool_use_id: "c1", content: 'Created artifact art-77aa v1: "Plan" (markdown, 17 B). The owner sees it' },
          { type: "tool_result", tool_use_id: "c2", content: "- art-77aa v1" },
        ],
        created_at: 3,
      },
      {
        id: 4,
        role: "assistant",
        content: [{ type: "tool_use", id: "c3", name: "artifact", input: { action: "update", id: "art-77aa", edits: [{ old: "one", new: "two" }] } }],
        created_at: 4,
      },
      {
        id: 5,
        role: "user",
        content: [{ type: "tool_result", tool_use_id: "c3", content: 'Updated artifact art-77aa v2: "Plan" (markdown, 17 B).' }],
        created_at: 5,
      },
    ] as unknown as StoredMessage[];
    const t = fromMessages(messages);
    const cards = t.items.filter((i): i is ArtifactItem => i.kind === "artifact");
    expect(cards.map((c) => [c.action, c.id, c.version, c.status])).toEqual([
      ["create", "art-77aa", 1, "ok"],
      ["update", "art-77aa", 2, "ok"],
    ]);
    expect(cards[0].excerpt).toBe("Plan one");
    expect(t.items.find((i) => i.kind === "tools")).toMatchObject({ tools: [{ name: "artifact" }] });
  });
});

describe("artifact helpers", () => {
  it("never lets the frame share the app's origin", () => {
    expect(SANDBOX).not.toContain("allow-same-origin");
    expect(SANDBOX.split(" ").sort()).toEqual(["allow-forms", "allow-popups", "allow-scripts"]);
  });

  it("names kinds, icons and files like the server", () => {
    expect(kindChip("code", "python")).toBe("python");
    expect(kindChip("svg")).toBe("svg");
    expect(kindIcon("html")).toBe("page");
    expect(framed("svg") && framed("html") && !framed("markdown")).toBe(true);
    expect(fileName("Pomodoro timer!", "html")).toBe("Pomodoro-timer.html");
    expect(fileName("fetch", "code", "python")).toBe("fetch.py");
    expect(fileName("x", "code", "brainfuck")).toBe("x.txt");
    expect(artifactExcerpt("html", "<style>x{}</style><h1>Hi</h1><p>there &nbsp; you</p>")).toBe("Hi there you");
  });

  it("fences code with more backticks than it holds", () => {
    expect(fenced("a\n", "py")).toBe("```py\na\n```");
    expect(fenced("x ```` y", "md")).toBe("`````md\nx ```` y\n`````");
  });

  it("puts pinned ones first and steps through versions", () => {
    const a = (id: string, pinned: boolean, at: number) =>
      ({ id, pinned, pinned_at: pinned ? at : null, updated_at: at }) as unknown as ArtifactSummary;
    const { pinned, rest } = splitPinned([a("x", false, 1), a("y", true, 2), a("z", false, 3), a("w", true, 4)]);
    expect(pinned.map((p) => p.id)).toEqual(["w", "y"]);
    expect(rest.map((p) => p.id)).toEqual(["z", "x"]);
    expect(stepVersion(1, 3)).toEqual({ prev: null, next: 2 });
    expect(stepVersion(3, 3)).toEqual({ prev: 2, next: null });
  });

  it("keeps the panel between its bounds while dragging", () => {
    expect(clampShare(0.1)).toBe(PANEL.min);
    expect(clampShare(0.9)).toBe(PANEL.max);
    expect(clampShare(Number.NaN)).toBe(PANEL.start);
    expect(shareAt(600, 200, 1200)).toBeCloseTo(0.6);
    expect(shareAt(100, 200, 1200)).toBe(PANEL.max);
  });
});
