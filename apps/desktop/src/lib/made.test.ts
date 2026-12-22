// @vitest-environment jsdom
import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { GaryClient, StoredMessage } from "./api";
import { cacheKey, invalidate } from "./cache";
import { madeSummary, panelOf, useMade } from "./made";
import { applyEvent, emptyTranscript, fromMessages, type Item } from "./transcript";

// Gary's own page (API 38 and 39): the cards of what he sent and what came back, live and stored
// alike, his words in a session he made, and the panel.

const ID = "20261222-101500-a1b2";
const cards = (items: Item[]) =>
  items.filter((i) => i.kind === "made").map(({ kind: _kind, key: _key, callId: _call, status: _status, ...rest }) => rest);
const STARTED = `Started the session "Fix the backup" (${ID}) with Percival. Its turn runs now; its answer comes back here as a note when the turn ends. Do not wait for it.`;
const REPORT = {
  session: ID,
  title: "Fix the backup",
  agent: "Percival",
  kind: "ended",
  state: "done",
  by: "orchestrator",
  text: "Works again.",
};
const note = (meta?: StoredMessage["meta"]): StoredMessage => ({
  role: "user",
  content: [{ type: "text", text: "[Gary note] Your sessions reported: Fix the backup (it finished)\n\n## Fix the backup" }],
  ...(meta ? { meta } : {}),
});

describe("the cards of his sessions", () => {
  it("are the same live and stored", () => {
    const started = { act: "started", session: ID, title: "Fix the backup", agent: "percival", text: "Find out why." };
    const stored = fromMessages([
      {
        role: "assistant",
        content: [
          {
            type: "tool_use",
            id: "s1",
            name: "sessions",
            input: { action: "start", agent: "percival", title: "Fix the backup", message: "Find out why." },
          },
        ],
      },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "s1", content: STARTED }] },
      note({ sessions_reported: [REPORT] }),
    ]);
    const back = { act: "done", session: ID, title: "Fix the backup", agent: "Percival", text: "Works again." };
    expect(cards(stored.items)).toEqual([started, back]);
    expect(stored.items.map((i) => i.kind)).toEqual(["made", "made"]); // no note row beside the card

    let live = { ...emptyTranscript(), running: true };
    live = applyEvent(live, {
      type: "tool_started",
      seq: 1,
      id: "s1",
      name: "sessions",
      summary: 'start "Fix the backup" (percival): Find out why.',
    });
    expect(live.items[0]).toMatchObject({ kind: "made", session: "", status: "running" });
    live = applyEvent(live, { type: "tool_finished", seq: 2, id: "s1", name: "sessions", preview: STARTED.slice(0, 200) });
    live = applyEvent(live, { type: "text_delta", seq: 3, text: "On it." });
    live = applyEvent(live, { type: "sessions_reported", seq: 4, sessions: [REPORT] });
    expect(cards(live.items)).toEqual([started, back]);
  });

  it("are not drawn twice when a running turn is followed after its message is read", () => {
    let t = fromMessages([note({ sessions_reported: [REPORT] })]);
    t = applyEvent(t, { type: "sessions_reported", seq: 1, sessions: [REPORT] });
    expect(cards(t.items)).toHaveLength(1);
    t = applyEvent(t, { type: "text_delta", seq: 2, text: "The backup works." });
    t = applyEvent(t, { type: "sessions_reported", seq: 3, sessions: [{ ...REPORT, kind: "waits", state: "waits" }] });
    expect(cards(t.items).map((c) => c.act)).toEqual(["done", "waits"]);
  });

  it("of a turn stored before API 39 are the note it was", () => {
    expect(fromMessages([note()]).items.map((i) => i.kind)).toEqual(["process"]);
  });

  it("a message to a session is a card, reading or stopping one is a tool row, and so is a refusal", () => {
    const call = (id: string, input: object): StoredMessage => ({
      role: "assistant",
      content: [{ type: "tool_use", id, name: "sessions", input, summary: "x" }],
    });
    const result = (id: string, content: string, is_error = false): StoredMessage => ({
      role: "user",
      content: [{ type: "tool_result", tool_use_id: id, content, is_error }],
    });
    const t = fromMessages([
      call("a", { action: "send", session: ID, message: "And\nonce more" }),
      result("a", `Queued for "Say "hi" (now)" (${ID}): a turn runs there now`),
      call("b", { action: "read", session: ID }),
      result("b", "It is idle."),
      call("c", { action: "start", title: "Nine", message: "go" }),
      result("c", "8 of your sessions work already.", true),
    ]);
    expect(t.items.map((i) => i.kind)).toEqual(["made", "tools", "tools"]);
    expect(t.items[0]).toMatchObject({ act: "asked", session: ID, title: 'Say "hi" (now)', text: "And once more" });
    expect(t.items[2]).toMatchObject({ tools: [{ status: "error", preview: "8 of your sessions work already." }] });
  });
});

describe("a session he made", () => {
  it("says who wrote each message, live and stored", () => {
    const stored = fromMessages([
      { role: "user", content: [{ type: "text", text: "Fix it." }], meta: { from: "orchestrator" } },
      { role: "assistant", content: [{ type: "text", text: "Fixed." }] },
      { role: "user", content: [{ type: "text", text: "Thanks" }] },
    ]);
    expect(stored.items.map((i) => (i.kind === "user" ? (i.from ?? "you") : i.kind))).toEqual(["orchestrator", "text", "you"]);

    let live = fromMessages([{ role: "user", content: [{ type: "text", text: "Fix it." }], meta: { from: "orchestrator" } }]);
    live = applyEvent(live, { type: "from_orchestrator", seq: 1, name: "Gary", text: "Fix it." });
    expect(live.items).toHaveLength(1); // the stored message is there already
    live = applyEvent(live, { type: "text_delta", seq: 2, text: "Fixed." });
    live = applyEvent(live, { type: "from_orchestrator", seq: 3, name: "Gary", text: "Fix it." });
    expect(live.items.map((i) => i.kind)).toEqual(["user", "text", "user"]);
  });
});

const row = { id: ID, title: "x", agent: "gary", state: "idle", waiting_on: null, status: "", last_activity: 1, queued: 0 } as const;

describe("the panel", () => {
  it("is taken whole or not at all", () => {
    expect(panelOf({ waiting: [], working: [], idle: [row], type: "orchestrator_sessions" })?.idle).toHaveLength(1);
    expect(panelOf({ waiting: [] })).toBeNull();
    expect(panelOf(undefined)).toBeNull();
  });
  it("is counted in words", () => {
    expect(madeSummary({ waiting: [row], working: [], idle: [] })).toEqual({ waits: "1 session waits on you", works: "" });
    expect(madeSummary({ waiting: [row, row], working: [row], idle: [] })).toEqual({
      waits: "2 sessions wait on you",
      works: "1 working",
    });
  });
});

describe("asking for the panel", () => {
  it("is done once for everyone on screen, and not again by the cards", async () => {
    let asked = 0;
    const client = {
      base: "http://gary.test",
      sessions: async () => (asked++, { sessions: [{ id: "main", orchestrator: true, title: "Gary" }] }),
      madeSessions: async () => ({ waiting: [], working: [], idle: [row] }),
    } as unknown as GaryClient;
    const rail = renderHook(() => useMade(client, 39, 60_000));
    const bar = renderHook(() => useMade(client, 39, 60_000));
    await waitFor(() => expect(rail.result.current.loaded).toBe(true));
    expect(bar.result.current.idle).toHaveLength(1);
    expect(bar.result.current.main?.id).toBe("main");
    const cards = [1, 2, 3].map(() => renderHook(() => useMade(client, 39, 0)));
    expect(cards.every((c) => c.result.current.loaded)).toBe(true);
    expect(asked).toBe(1);
    // a chat was seen: every list of sessions is asked again
    act(() => invalidate(cacheKey(client, "sessions")));
    await waitFor(() => expect(asked).toBeGreaterThan(1));
    // an older Gary has no page, and is not asked
    const old = renderHook(() => useMade({ ...client, base: "http://old.test" } as GaryClient, 37, 60_000));
    expect(old.result.current.hidden).toBe(true);
  });
});
