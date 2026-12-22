// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { inFront } from "./front";
import { markLabel, markOf, unseen, type Mark } from "./marks";
import { splitMade } from "./strings";
import { parseRoute, routeHash, routeOf } from "./context";

// Finished, not seen yet (API 39): the one mark at the left of a chat's row, in every list.

describe("the mark of a chat", () => {
  it("shows the first state that holds", () => {
    const all = { waiting_on: "approval", running: true, unread: true, unread_error: true, job: "backup" };
    expect(markOf(all)).toBe("waits");
    expect(markOf({ ...all, waiting_on: null })).toBe("run");
    expect(markOf({ ...all, waiting_on: null, running: false })).toBe("error");
    expect(markOf({ ...all, waiting_on: null, running: false, unread_error: false })).toBe("new");
    expect(markOf({ job: "backup" })).toBe("job");
    expect(markOf({ title: "A chat" })).toBe("");
    // a job's chat has the same green mark as any other
    expect(markOf({ job: "backup", unread: true })).toBe("new");
  });

  it("is not unseen while the chat is on screen, but still works or waits", () => {
    expect(markOf({ unread: true }, true)).toBe("");
    expect(markOf({ unread: true, running: true }, true)).toBe("run");
    expect(markOf({ waiting_on: "question" }, true)).toBe("waits");
  });

  it("never says it by colour alone", () => {
    const marks: Mark[] = ["waits", "run", "error", "new"];
    const labels = marks.map((mark) => markLabel(mark, "question"));
    expect(new Set(labels).size).toBe(4);
    expect(labels.every(Boolean)).toBe(true);
    expect(markLabel("waits", "approval")).not.toBe(markLabel("waits", "question"));
    expect(marks.filter(unseen)).toEqual(["error", "new"]);
  });
});

describe("the window in front", () => {
  afterEach(() => vi.restoreAllMocks());
  const window = (visible: DocumentVisibilityState, focus: boolean) => {
    vi.spyOn(document, "visibilityState", "get").mockReturnValue(visible);
    vi.spyOn(document, "hasFocus").mockReturnValue(focus);
  };
  it("is on screen and in use: a window behind another has not been seen", () => {
    window("visible", true);
    expect(inFront()).toBe(true);
    window("visible", false);
    expect(inFront()).toBe(false);
    window("hidden", true);
    expect(inFront()).toBe(false);
  });
});

describe("an orchestrator and its sessions (API 40)", () => {
  it("have addresses of their own, a session beside its orchestrator", () => {
    expect(parseRoute("#/orchestrators")).toEqual({ name: "orchestrators", id: null, session: null });
    expect(parseRoute("#/orchestrators/m/s%201")).toEqual({ name: "orchestrators", id: "m", session: "s 1" });
    expect(routeHash({ name: "orchestrators" })).toBe("#/orchestrators");
    expect(routeHash({ name: "orchestrators", id: "m", session: null })).toBe("#/orchestrators/m");
    expect(routeHash({ name: "orchestrators", id: "m", session: "s 1" })).toBe("#/orchestrators/m/s%201");
  });

  it("open there from a search, a push or an old link; every other session is a chat", () => {
    const main = { id: "m", orchestrator: true, made_by: "owner", orchestrator_ref: null };
    expect(routeOf(main)).toEqual({ name: "orchestrators", id: "m" });
    const made = { id: "s", made_by: "orchestrator", orchestrator_ref: { id: "m", name: "Garden" } };
    expect(routeOf(made)).toEqual({ name: "orchestrators", id: "m", session: "s" });
    expect(routeOf({ id: "c", orchestrator: false, made_by: "owner", orchestrator_ref: null })).toEqual({ name: "chat", id: "c" });
  });
});

describe("Gary's sessions and his one page (API 38 and 39)", () => {
  it("are a group of their own, the last active first", () => {
    const rows = [
      { id: "a", updated_at: 1, made_by: "owner" },
      { id: "b", updated_at: 2, made_by: "orchestrator" },
      { id: "c", updated_at: 3, made_by: "orchestrator" },
      { id: "d", updated_at: 4 }, // an older Gary says nothing
    ];
    const { own, made } = splitMade(rows);
    expect(own.map((r) => r.id)).toEqual(["a", "d"]);
    expect(made.map((r) => r.id)).toEqual(["c", "b"]);
  });

  it("has a route, with one of his sessions or without", () => {
    expect(parseRoute("#/gary")).toEqual({ name: "gary", id: null });
    expect(parseRoute("#/gary/s1")).toEqual({ name: "gary", id: "s1" });
    expect(routeHash({ name: "gary", id: "s 1" })).toBe("#/gary/s%201");
    expect(routeHash({ name: "gary" })).toBe("#/gary");
    expect(routeOf({ id: "m", orchestrator: true, made_by: "owner" })).toEqual({ name: "gary" });
    expect(routeOf({ id: "m", orchestrator: true })).toEqual({ name: "chat", id: "m" }); // API 37
    expect(routeOf({ id: "s", made_by: "orchestrator" })).toEqual({ name: "chat", id: "s" });
  });
});
