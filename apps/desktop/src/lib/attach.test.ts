import { describe, expect, it } from "vitest";
import { attachKind, MAX_FILES, pastedName, refuse, size } from "./attach";
import { beforeRunningTurn, fromMessages, startTurn, emptyTranscript } from "./transcript";
import type { AttachmentRef } from "./api";

const ref = (id: string, kind: AttachmentRef["kind"] = "image"): AttachmentRef => ({
  type: "attachment",
  id,
  name: `${id}.png`,
  media_type: "image/png",
  size: 1234,
  kind,
});

describe("files for a message", () => {
  it("knows the kind the server will make of a file", () => {
    expect(attachKind("cat.PNG", "")).toBe("image");
    expect(attachKind("x", "image/webp")).toBe("image");
    expect(attachKind("paper.pdf", "application/pdf")).toBe("pdf");
    expect(attachKind("main.py", "")).toBe("text");
    expect(attachKind("data.json", "application/json")).toBe("text");
    expect(attachKind("movie.mp4", "video/mp4")).toBe("video");
  });

  it("refuses what the server would refuse, with a reason", () => {
    expect(refuse({ name: "a.txt", size: 10, type: "text/plain" }, 0)).toBeNull();
    expect(refuse({ name: "a.txt", size: 0, type: "text/plain" }, 0)).toMatch(/empty/);
    expect(refuse({ name: "big.bin", size: 21 * 1024 * 1024, type: "" }, 0)).toMatch(/20 MB/);
    expect(refuse({ name: "big.png", size: 6 * 1024 * 1024, type: "image/png" }, 0)).toMatch(/5 MB/);
    expect(refuse({ name: "a.txt", size: 1, type: "" }, MAX_FILES)).toMatch(/At most/);
  });

  it("says sizes in plain units and names pasted images", () => {
    expect(size(900)).toBe("900 B");
    expect(size(48_213)).toBe("47 kB");
    expect(size(3.4 * 1024 * 1024)).toBe("3.4 MB");
    expect(pastedName("image/jpeg", new Date("2026-11-25T10:20:30Z"))).toBe("pasted-20261125-102030.jpg");
  });

  it("keeps the files of a sent message, live and when the session is opened again", () => {
    const live = startTurn(emptyTranscript(), "", [ref("a1b2c3d4e5f60718")]);
    expect(live.items[0]).toMatchObject({ kind: "user", text: "", attachments: [{ id: "a1b2c3d4e5f60718" }] });
    const stored = fromMessages([
      { role: "user", content: [{ type: "text", text: "look" }, { ...ref("0011223344556677") }] },
      { role: "assistant", content: [{ type: "text", text: "A cat." }] },
      { role: "user", content: [{ ...ref("8899aabbccddeeff", "pdf") }] },
    ]);
    const users = stored.items.filter((i) => i.kind === "user");
    expect(users).toHaveLength(2);
    expect(users[0]).toMatchObject({ text: "look", attachments: [{ id: "0011223344556677" }] });
    expect(users[1]).toMatchObject({ text: "", attachments: [{ kind: "pdf" }] });
    // a turn that started with only a file is still where the running turn begins
    const messages = [
      { role: "user" as const, content: [{ type: "text", text: "hi" }] },
      { role: "user" as const, content: [{ ...ref("8899aabbccddeeff") }] },
      { role: "assistant" as const, content: [{ type: "text", text: "..." }] },
    ];
    expect(beforeRunningTurn(messages)).toHaveLength(2);
  });
});

describe("videos", () => {
  it("lets a phone video through up to 95 MB, and other files up to 20 MB", () => {
    const mb = 1024 * 1024;
    expect(refuse({ name: "IMG_1.MOV", size: 60 * mb, type: "video/quicktime" }, 0)).toBeNull();
    expect(refuse({ name: "long.mp4", size: 96 * mb, type: "video/mp4" }, 0)).toMatch(/videos can be at most 95 MB/);
    expect(refuse({ name: "big.zip", size: 21 * mb, type: "application/zip" }, 0)).toMatch(/at most 20 MB/);
  });
});
