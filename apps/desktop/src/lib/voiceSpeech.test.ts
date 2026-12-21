import { describe, expect, it } from "vitest";
import { LONGEST, ON_SCREEN, Sentences, answerSoFar, nextChunk, sentenceEnd, speakable, textClosed } from "./voiceSpeech";

/** Everything spoken for `text` when it arrives `size` characters at a time, as it streams. */
function streamed(text: string, size = 3): string[] {
  const s = new Sentences();
  const out: string[] = [];
  for (let i = size; i < text.length + size; i += size) out.push(...s.push(text.slice(0, i)));
  out.push(...s.end(text));
  return out;
}

/** Everything spoken when the whole answer is there at once. */
function whole(text: string): string[] {
  const s = new Sentences();
  return [...s.push(text), ...s.end(text)];
}

describe("splitting an answer into sentences as it streams", () => {
  it("hands out each sentence as soon as it is complete", () => {
    const s = new Sentences();
    expect(s.push("Hello there")).toEqual([]);
    expect(s.push("Hello there. How")).toEqual(["Hello there."]);
    expect(s.push("Hello there. How are you? I am")).toEqual(["How are you?"]);
    expect(s.end("Hello there. How are you? I am fine")).toEqual(["I am fine"]);
  });

  it("gives the same sentences whatever size the pieces come in", () => {
    const text =
      "The folder holds three things! Most of it is photos, about 4.1 GB. Then there is version 3.5 of the app, e.g. the old build. Mr. Smith said so... Right?";
    const expected = [
      "The folder holds three things!",
      "Most of it is photos, about 4.1 GB.",
      "Then there is version 3.5 of the app, e.g. the old build.",
      "Mr. Smith said so...",
      "Right?",
    ];
    for (const size of [1, 2, 3, 7, 50, 1000]) expect(streamed(text, size)).toEqual(expected);
  });

  it("does not split numbers, abbreviations or initials", () => {
    expect(whole("It costs 3.50 kr. now")).toEqual(["It costs 3.50 kr. now"]);
    expect(whole("Use i.e. this one. Done.")).toEqual(["Use i.e. this one.", "Done."]);
    expect(whole("Ask J. R. Tolkien about it. Then go.")).toEqual(["Ask J. R. Tolkien about it.", "Then go."]);
    expect(whole("Apples, pears etc. Then more.")).toEqual(["Apples, pears etc.", "Then more."]);
    expect(whole("Version 2.0.1 is out. Good.")).toEqual(["Version 2.0.1 is out.", "Good."]);
    expect(whole("Det er bl.a. sant. Ja.")).toEqual(["Det er bl.a. sant.", "Ja."]);
  });

  it("waits for the character after a full stop before deciding", () => {
    const s = new Sentences();
    expect(s.push("Version 3.")).toEqual([]);
    expect(s.push("Version 3.5 is here. ")).toEqual(["Version 3.5 is here."]);
  });

  it("keeps closing quotes and brackets with their sentence", () => {
    expect(whole('He said "stop." Then left. (Really.) Yes.')).toEqual(['He said "stop."', "Then left.", "(Really.)", "Yes."]);
  });

  it("says a code block is on screen instead of reading it, once, and only when it has ended", () => {
    const text = "Run this:\n\n```bash\ndu -sh /srv/backup/*\necho done.\n```\n\nThat prints the sizes. Also:\n```\nls\n```\nDone.";
    expect(streamed(text, 4)).toEqual(["Run this:", ON_SCREEN.code, "That prints the sizes.", "Also:", "Done."]);
    const s = new Sentences();
    expect(s.push("Look:\n\n```py\nprint('a. b. c. ')")).toEqual(["Look:"]);
    expect(s.push("Look:\n\n```py\nprint('a. b. c. ')\n```\n")).toEqual([ON_SCREEN.code]);
  });

  it("a code block that never closes is said at the end", () => {
    expect(whole("Here:\n```\nrm -rf x. y. z.")).toEqual(["Here:", ON_SCREEN.code]);
  });

  it("says a table is on screen, once", () => {
    const text = "Sizes:\n\n| Folder | Size |\n|---|---|\n| photos | 4.1 GB |\n| notes | 96 MB |\n\nThe photos are most of it.";
    expect(streamed(text, 5)).toEqual(["Sizes:", ON_SCREEN.table, "The photos are most of it."]);
    expect(whole("| a |\n|---|\n| 1 |")).toEqual([ON_SCREEN.table]);
  });

  it("reads list items one by one without their markers, with a pause after each", () => {
    const text = "Three things:\n\n- photos, 4.1 GB\n- build-old, 812 MB\n1. **notes**, 96 MB\n2) [x] done\n\nShall I delete it?";
    expect(streamed(text, 2)).toEqual([
      "Three things:",
      "photos, 4.1 GB.",
      "build-old, 812 MB.",
      "notes, 96 MB.",
      "done.",
      "Shall I delete it?",
    ]);
  });

  it("reads a heading as words", () => {
    expect(whole("## The plan\nWe go at nine.")).toEqual(["The plan.", "We go at nine."]);
  });

  it("ends a sentence at a blank line even without a full stop", () => {
    expect(whole("First part\n\nSecond part")).toEqual(["First part", "Second part"]);
  });

  it("cuts a sentence that never ends, so speech can start", () => {
    const long = `${"word, ".repeat(80)}and so on`;
    const s = new Sentences();
    const first = s.push(long);
    expect(first.length).toBeGreaterThan(0);
    expect(first[0].length).toBeLessThanOrEqual(LONGEST);
    expect([...first, ...s.end(long)].join(" ").replace(/\s+/g, " ")).toBe(long.replace(/\s+/g, " ").trim());
    // without commas it cuts at a space
    const words = "a".repeat(10) + " bb".repeat(150);
    const cut = sentenceEnd(words)!;
    expect(cut).toBeLessThanOrEqual(LONGEST);
    expect(words[cut - 1]).toBe(" ");
  });

  it("starts over when the answer is replaced by a shorter one", () => {
    const s = new Sentences();
    expect(s.push("One. Two. ")).toEqual(["One.", "Two."]);
    expect(s.push("Three. ")).toEqual(["Three."]);
  });

  it("speaks nothing for an answer that is only code", () => {
    expect(whole("```\nls\n```")).toEqual([ON_SCREEN.code]);
    expect(whole("")).toEqual([]);
    expect(whole("   \n\n ")).toEqual([]);
  });
});

describe("what is left out of speech", () => {
  it("drops markdown symbols but keeps the words", () => {
    expect(speakable("**Bold** and *italic* and __this__ and `build-old` and ~~gone~~")).toBe(
      "Bold and italic and this and build-old and gone",
    );
    expect(speakable("> a quote")).toBe("a quote");
    expect(speakable("snake_case_name stays")).toBe("snake_case_name stays");
    expect(speakable("2 * 3 = 6")).toBe("2 3 = 6");
  });

  it("keeps a link's words and drops its address", () => {
    expect(speakable("See [the docs](https://example.com/a_(b)) now.")).toBe("See the docs now.");
    expect(speakable("Read https://example.com/x?y=1 today.")).toBe("Read today.");
    expect(speakable("Go to <https://example.com>.")).toBe("Go to .");
    expect(speakable("https://example.com")).toBe("");
    expect(speakable("![a picture](https://x/y.png)")).toBe("");
  });

  it("drops emoji and html", () => {
    expect(speakable("Done 🎉✅ <b>now</b>")).toBe("Done now");
    expect(speakable("👍")).toBe("");
  });

  it("speaks only the text of the answer after the newest message", () => {
    const items = [
      { kind: "user", text: "old" },
      { kind: "text", text: "Old answer." },
      { kind: "user", text: "new" },
      { kind: "text", text: "Looking." },
      { kind: "tools" },
      { kind: "text", text: "Found it." },
    ];
    expect(answerSoFar(items)).toBe("Looking.\n\nFound it.");
    expect(answerSoFar([{ kind: "user", text: "x" }])).toBe("");
    // Gary kept quiet in a turn of its own: nothing to say aloud, also while it is written
    expect(answerSoFar([{ kind: "text", text: "[SIL" }])).toBe("");
    expect(answerSoFar([{ kind: "text", text: "[SILENT]" }])).toBe("");
  });
});

describe("pieces per request", () => {
  it("sends the first piece alone, then what has piled up together", () => {
    expect(nextChunk([], true)).toBeNull();
    expect(nextChunk(["One.", "Two."], true)).toEqual({ text: "One.", used: 1 });
    expect(nextChunk(["One.", "Two.", "Three."], false)).toEqual({ text: "One. Two. Three.", used: 3 });
    expect(nextChunk(["a".repeat(300), "b".repeat(150)], false)).toEqual({ text: "a".repeat(300), used: 1 });
  });
});

describe("the text before a tool call is complete", () => {
  const text = { kind: "text", text: "I will hand that to a helper." };
  const tools = { kind: "tools" };
  const user = { kind: "user", text: "x" };

  it("is closed when a tool call, a question or the like came after the text", () => {
    expect(textClosed([user, text, tools])).toBe(true);
    expect(textClosed([user, text, { kind: "question" }])).toBe(true);
    expect(textClosed([user, { kind: "recall" }, text, tools, tools])).toBe(true);
  });

  it("is open while the text is the last thing, or there is none", () => {
    expect(textClosed([user, text])).toBe(false);
    expect(textClosed([user, text, tools, text])).toBe(false);
    expect(textClosed([user, tools])).toBe(false);
    expect(textClosed([user])).toBe(false);
    expect(textClosed([])).toBe(false);
  });

  it("only looks at the newest message's turn", () => {
    expect(textClosed([text, tools, user, text])).toBe(false);
    expect(textClosed([text, user, tools])).toBe(false);
  });

  it("lets the last sentence out: pushed while open it waits for more text, ended it is said", () => {
    const sentences = new Sentences();
    expect(sentences.push(text.text)).toEqual([]);
    expect(new Sentences().end(text.text)).toEqual(["I will hand that to a helper."]);
    // and what follows later (the outcome) is new text, not said twice
    const again = new Sentences();
    expect(again.end(text.text)).toEqual(["I will hand that to a helper."]);
    expect(again.push(`${text.text}\n\nThe helper is done. The folder is gone.`)).toEqual(["The helper is done."]);
  });
});
