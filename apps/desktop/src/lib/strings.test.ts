import { describe, expect, it } from "vitest";
import { agentToolsNote, groupSessions, isJobSession, resetsIn, sessionGroup, splitInbox } from "./strings";

describe("resetsIn", () => {
  const now = Date.parse("2026-11-24T18:00:00Z");
  it("says when a plan window starts over, the short way", () => {
    expect(resetsIn("2026-11-24T18:04:00Z", now)).toBe("resets in 4 min");
    expect(resetsIn("2026-11-24T20:05:00Z", now)).toBe("resets in 2 h 5 min");
    expect(resetsIn("2026-11-24T21:00:00Z", now)).toBe("resets in 3 h");
    expect(resetsIn("2026-11-28T08:00:00Z", now)).toMatch(
      /^resets \w{3} \d\d:\d\d$/,
    );
  });
  it("says nothing when it does not know, or the time is past", () => {
    expect(resetsIn(null, now)).toBe("");
    expect(resetsIn("not a time", now)).toBe("");
    expect(resetsIn("2026-11-24T17:00:00Z", now)).toBe("");
  });
});

describe("sessions grouped by time", () => {
  // Wednesday 25 November 2026, 17:00 local time
  const now = new Date(2026, 10, 25, 17, 0).getTime();
  const at = (y: number, m: number, d: number, h = 12) =>
    new Date(y, m, d, h).getTime() / 1000;

  it("puts each time in its group, weeks from Monday", () => {
    expect(sessionGroup(at(2026, 10, 25, 0), now)).toBe("Today");
    expect(sessionGroup(at(2026, 10, 24, 23), now)).toBe("Yesterday");
    expect(sessionGroup(at(2026, 10, 23, 1), now)).toBe("Earlier this week"); // Monday
    expect(sessionGroup(at(2026, 10, 22, 23), now)).toBe("Last week"); // Sunday before
    expect(sessionGroup(at(2026, 10, 16, 1), now)).toBe("Last week"); // Monday before
    expect(sessionGroup(at(2026, 10, 15), now)).toBe("Earlier this month");
    expect(sessionGroup(at(2026, 9, 31), now)).toBe("Older");
  });

  it("on a Monday, yesterday is not also this week", () => {
    const monday = new Date(2026, 10, 23, 9).getTime();
    expect(sessionGroup(at(2026, 10, 22), monday)).toBe("Yesterday");
    expect(sessionGroup(at(2026, 10, 21), monday)).toBe("Last week");
  });

  it("cuts a newest-first list into runs", () => {
    const list = [
      at(2026, 10, 25),
      at(2026, 10, 25, 9),
      at(2026, 10, 24),
      at(2026, 10, 10),
    ].map((t, i) => ({
      id: String(i),
      updated_at: t,
    }));
    const runs = groupSessions(list, now);
    expect(runs.map((r) => [r.group, r.sessions.map((s) => s.id)])).toEqual([
      ["Today", ["0", "1"]],
      ["Yesterday", ["2"]],
      ["Earlier this month", ["3"]],
    ]);
  });

  it("puts pinned sessions in their own group on top, then the rest by time", () => {
    const at = (y: number, m: number, d: number, h = 12) => new Date(y, m, d, h).getTime() / 1000;
    const now = new Date(2026, 10, 25, 18).getTime();
    const list = [
      { id: "p-old", updated_at: at(2026, 8, 1), pinned: true },
      { id: "p-new", updated_at: at(2026, 10, 25, 9), pinned: true },
      { id: "today", updated_at: at(2026, 10, 25, 10) },
      { id: "yesterday", updated_at: at(2026, 10, 24) },
      { id: "older", updated_at: at(2026, 7, 2), pinned: false },
    ];
    const runs = groupSessions(list, now);
    expect(runs.map((r) => [r.group, r.sessions.map((s) => s.id)])).toEqual([
      ["Pinned", ["p-old", "p-new"]],
      ["Today", ["today"]],
      ["Yesterday", ["yesterday"]],
      ["Older", ["older"]],
    ]);
    // nothing pinned: no Pinned group
    expect(groupSessions(list.slice(2), now)[0].group).toBe("Today");
  });
});

describe("the Inbox", () => {
  it("splits job chats from chats, the newest delivery first", () => {
    const sessions = [
      { id: "a", updated_at: 50 },
      { id: "j1", job: "camelot", delivered_at: 10, updated_at: 90 },
      { id: "j2", job: "watchdog", delivered_at: 40, updated_at: 40 },
      { id: "b", updated_at: 30, job: null },
    ];
    const { chats, inbox } = splitInbox(sessions);
    expect(chats.map((s) => s.id)).toEqual(["a", "b"]);
    expect(inbox.map((s) => s.id)).toEqual(["j2", "j1"]);
  });
  it("knows a job's chat, old and new", () => {
    expect(isJobSession("Jobb: Rapport")).toBe(true);
    expect(isJobSession("camelot-varsler", "camelot-varsler")).toBe(true);
    expect(isJobSession("hello", null)).toBe(false);
  });
});

describe("agentToolsNote", () => {
  it("says nothing for an agent with every tool", () => {
    expect(agentToolsNote({ tools: null, local_tools: [] }).short).toBe("");
    expect(agentToolsNote({}).short).toBe("");
  });
  it("counts a limited agent's tools and its own, and lists them for the tooltip", () => {
    const note = agentToolsNote({
      tools: ["memory_*", "web_search"],
      local_tools: [{ name: "lys", kind: "http", target: "http://127.0.0.1:8643/lights" }],
    });
    expect(note.short).toBe("only 2 tools + 1 of its own");
    expect(note.full).toBe(
      "Only: memory_*, web_search\nIts own: lys (http://127.0.0.1:8643/lights)",
    );
  });
});
