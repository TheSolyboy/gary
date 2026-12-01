import { describe, expect, it } from "vitest";
import { groupSkills } from "./Skills";

describe("groupSkills", () => {
  const skills = [
    {
      name: "pdf",
      description: "PDF files",
      path: "/s/productivity/pdf",
      category: "productivity",
    },
    {
      name: "arxiv",
      description: "Search papers",
      path: "/s/research/arxiv",
      category: "research",
    },
    { name: "notes", description: "Plain notes", path: "/s/notes", category: null },
    {
      name: "docx",
      description: "Word files",
      path: "/s/productivity/docx",
      category: "productivity",
    },
  ];
  it("groups by category, loose skills first, sorted by name", () => {
    expect(groupSkills(skills, "").map(([c, l]) => [c, l.map((s) => s.name)])).toEqual([
      ["", ["notes"]],
      ["productivity", ["docx", "pdf"]],
      ["research", ["arxiv"]],
    ]);
  });
  it("filters on name and description", () => {
    expect(groupSkills(skills, "FILES").map(([c, l]) => [c, l.map((s) => s.name)])).toEqual([
      ["productivity", ["docx", "pdf"]],
    ]);
  });
});
