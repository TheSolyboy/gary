import { describe, expect, it } from "vitest";
import type { DreamRun, Lesson, LogEntry } from "./api";
import { capLine, dreamLine, entryChange, entryTitle, fileChange, undoState } from "./learning";

function entry(over: Partial<LogEntry>): LogEntry {
  return {
    id: 1,
    at: 0,
    agent: "gary",
    source: "live",
    action: "lesson_added",
    target: "#3",
    before: null,
    after: [{ id: 3, text: "Dates are DD.MM.YYYY.", status: "active" }],
    session_id: "s1",
    session_title: "Notes",
    session_kind: null,
    dream_id: null,
    note: "",
    undo: "yes",
    undone_at: null,
    undone_by: null,
    ...over,
  };
}

describe("the learning log in words", () => {
  it("says what an entry did", () => {
    expect(entryTitle(entry({}))).toBe("Added lesson #3");
    expect(entryTitle(entry({ action: "lesson_merged", target: "#2, #5" }))).toBe("Merged lessons #2, #5");
    expect(entryTitle(entry({ action: "skill_patched", target: "deploy-docs" }))).toBe(
      "Patched the skill deploy-docs",
    );
    expect(entryTitle(entry({ action: "undo", target: "12" }))).toBe("Undid entry 12");
  });

  it("shows before and after for lessons, memories and skill files", () => {
    expect(entryChange(entry({}))).toEqual({ before: [], after: ["Dates are DD.MM.YYYY."] });
    const merged = entryChange(
      entry({
        action: "lesson_merged",
        before: [
          { id: 2, text: "A", status: "active" },
          { id: 5, text: "B", status: "active" },
        ],
        after: [
          { id: 2, text: "A and B", status: "active" },
          { id: 5, text: "B", status: "retired" },
        ],
      }),
    );
    expect(merged).toEqual({ before: ["A"], after: ["A and B", "B (retired)"] });
    const retired = entryChange(
      entry({
        action: "lesson_retired",
        before: [{ id: 2, text: "A", status: "active" }],
        after: [{ id: 2, text: "A", status: "retired" }],
      }),
    );
    expect(retired).toEqual({ before: [], after: ["A (retired)"] });
    const memory = entryChange(
      entry({
        action: "memory_deleted",
        before: { bank: "gary", items: [{ id: "m1", text: "Lives in Oslo", state: "valid" }] },
        after: { bank: "gary", items: [{ id: "m1", text: "Lives in Oslo", state: "invalidated" }] },
      }),
    );
    expect(memory).toEqual({ before: ["Lives in Oslo"], after: ["Lives in Oslo (invalidated)"] });
    expect(fileChange("a\nb\nc", "a\nB\nc\nd")).toEqual({ before: ["b"], after: ["B", "d"] });
  });

  it("says when an entry can be undone and when only partly", () => {
    expect(undoState(entry({}))).toEqual({ can: true, label: "Undo", note: null });
    expect(undoState(entry({ undone_at: 5 })).can).toBe(false);
    expect(undoState(entry({ action: "undo", undo: "no" })).label).toBe("");
    const partial = undoState(entry({ undo: "partial", undo_note: "Facts come back from the archive." }));
    expect(partial).toEqual({ can: true, label: "Undo", note: "Facts come back from the archive." });
  });

  it("says how full the prompt is and how a dream went", () => {
    const lesson = (text: string, in_prompt: boolean) => ({ text, in_prompt }) as Lesson;
    expect(capLine([lesson("abc", true), lesson("de", false)], { rules: 12, chars: 2000 })).toBe(
      "1 of 12 rules, 6 of 2000 characters",
    );
    const dream = { status: "done", sessions: 4, error: null } as DreamRun;
    expect(dreamLine(dream, 3)).toBe("Read 4 sessions, 3 changes");
    expect(dreamLine({ ...dream, status: "partial" }, 1)).toBe(
      "Read 4 sessions, 1 change (stopped at its budget)",
    );
    expect(dreamLine({ ...dream, status: "skipped" }, 0)).toBe("Nothing new to dream about");
  });
});
