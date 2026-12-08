import { describe, expect, it } from "vitest";
import { linkPieces, linkSpans, slashQuery, slashRows, type SlashRow } from "./compose";

const links = (text: string) => linkSpans(text).map((s) => text.slice(s.start, s.end));

describe("links in the message box", () => {
  it("finds typed and pasted links", () => {
    expect(links("se https://example.com/a?b=1#c og http://localhost:7391/x")).toEqual([
      "https://example.com/a?b=1#c",
      "http://localhost:7391/x",
    ]);
    expect(links("www.example.com er nede")).toEqual(["www.example.com"]);
    expect(links("første linje\nhttps://example.com\nsiste")).toEqual(["https://example.com"]);
  });

  it("leaves the sentence's own marks outside the link", () => {
    expect(links("Les https://example.com/docs.")).toEqual(["https://example.com/docs"]);
    expect(links("(se https://example.com/a), ok?")).toEqual(["https://example.com/a"]);
    expect(links("https://en.wikipedia.org/wiki/Gary_(given_name)!")).toEqual([
      "https://en.wikipedia.org/wiki/Gary_(given_name)",
    ]);
  });

  it("does not call a half-typed address a link", () => {
    expect(links("https://")).toEqual([]);
    expect(links("www.")).toEqual([]);
    expect(links("www.example")).toEqual([]);
    expect(links("ingen lenker her, bare tekst.no/sti")).toEqual([]);
  });

  it("cuts the text into pieces that add up to it", () => {
    const text = "a https://example.com b";
    const pieces = linkPieces(text);
    expect(pieces).toEqual([
      { text: "a ", link: false },
      { text: "https://example.com", link: true },
      { text: " b", link: false },
    ]);
    expect(pieces.map((p) => p.text).join("")).toBe(text);
    expect(linkPieces("")).toEqual([]);
  });
});

describe("the menu under /", () => {
  const commands: SlashRow[] = [
    { name: "new", about: "Start a new chat", kind: "command" },
    { name: "compress", about: "Compact the chat now", kind: "command" },
  ];
  const skills: SlashRow[] = [
    { name: "graphify", about: "Turn notes into a graph", kind: "skill" },
    { name: "weekly-review", about: "Sunday review of the week", kind: "skill" },
    { name: "notes", about: "Take notes, new ones too", kind: "skill" },
  ];
  const names = (query: string) => slashRows(query, commands, skills).map((r) => r.name);

  it("opens while the first word is being typed, and only then", () => {
    expect(slashQuery("/")).toBe("");
    expect(slashQuery("/Gra")).toBe("gra");
    expect(slashQuery("/graphify ")).toBeNull();
    expect(slashQuery("/etc/hosts")).toBeNull();
    expect(slashQuery("hei /gra")).toBeNull();
    expect(slashQuery("")).toBeNull();
  });

  it("lists everything for a bare slash, commands first", () => {
    expect(names("")).toEqual(["new", "compress", "graphify", "weekly-review", "notes"]);
  });

  it("filters as you type: the start of a name, then inside it, then the description", () => {
    expect(names("gra")).toEqual(["graphify"]);
    expect(names("n")).toEqual(["new", "notes", "compress", "graphify", "weekly-review"]);
    expect(names("no")).toEqual(["notes", "compress", "graphify"]);
    expect(names("review")).toEqual(["weekly-review"]);
    expect(names("new")).toEqual(["new", "notes"]);
    expect(names("zzz")).toEqual([]);
  });
});
