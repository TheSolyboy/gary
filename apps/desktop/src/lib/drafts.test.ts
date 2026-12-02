// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from "vitest";
import { draftKey, loadDraft, saveDraft } from "./drafts";

describe("drafts", () => {
  beforeEach(() => localStorage.clear());

  it("keeps a draft per chat, and one per agent for a new chat", () => {
    saveDraft(draftKey("s1"), "half a thought");
    saveDraft(draftKey(null, "seneca"), "for seneca");
    expect(loadDraft(draftKey("s1"))).toBe("half a thought");
    expect(loadDraft(draftKey("s2"))).toBe("");
    expect(loadDraft(draftKey(null, "seneca"))).toBe("for seneca");
    expect(loadDraft(draftKey(null))).toBe("");
  });

  it("forgets a draft that is emptied", () => {
    saveDraft("s1", "text");
    saveDraft("s1", "   ");
    expect(loadDraft("s1")).toBe("");
    expect(localStorage.length).toBe(0);
  });
});
