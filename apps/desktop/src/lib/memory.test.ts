import { describe, expect, it } from "vitest";
import {
  canChange,
  changesOf,
  kindLabel,
  memoryDate,
  parseEntities,
  sessionOfTags,
  splitFact,
} from "./memory";

describe("memory helpers", () => {
  it("splits Hindsight's notes off the fact", () => {
    expect(splitFact("Ola keeps a bike. | When: every April | Involving: Ola")).toEqual({
      fact: "Ola keeps a bike.",
      notes: [
        { label: "When", value: "every April" },
        { label: "Involving", value: "Ola" },
      ],
    });
    expect(splitFact("a | b")).toEqual({ fact: "a | b", notes: [] });
  });

  it("only lets facts be changed, not observations", () => {
    expect(canChange({ fact_type: "world" })).toBe(true);
    expect(canChange({ fact_type: "experience" })).toBe(true);
    expect(canChange({ fact_type: "observation" })).toBe(false);
    expect(kindLabel(null)).toBe("memory");
  });

  it("reads entities, sessions and dates", () => {
    expect(parseEntities(" Ola, , Bergen,Ola ")).toEqual(["Ola", "Bergen"]);
    expect(sessionOfTags(["x", "session:abc123"])).toBe("abc123");
    expect(sessionOfTags([])).toBeNull();
    expect(
      memoryDate({ date: "2026-11-23T10:00:00+00:00", mentioned_at: null, occurred_start: null }),
    ).toBe("23 Nov 2026");
    expect(memoryDate({ date: null, mentioned_at: null, occurred_start: null })).toBe("");
  });

  it("sends only what changed", () => {
    const memory = { text: "Ola keeps a bike.", fact_type: "world", entities: ["Ola"] };
    expect(
      changesOf(memory, { text: " Ola keeps a bike. ", fact_type: "world", entities: "Ola" }),
    ).toBeNull();
    expect(
      changesOf(memory, { text: "Ola keeps two bikes.", fact_type: "world", entities: "Ola" }),
    ).toEqual({
      text: "Ola keeps two bikes.",
    });
    expect(
      changesOf(memory, { text: "", fact_type: "experience", entities: "Ola, Bergen" }),
    ).toEqual({
      fact_type: "experience",
      entities: ["Ola", "Bergen"],
    });
  });
});
