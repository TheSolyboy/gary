import { describe, expect, it } from "vitest";
import { readSSE, SSEParser } from "./sse";

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

describe("SSEParser", () => {
  it("reads what gary serve sends", () => {
    const parser = new SSEParser();
    const out = parser.push(
      'id: 1\nevent: text_delta\ndata: {"type": "text_delta", "text": "Hi"}\n\n' +
        ": keep-alive\n\n" +
        'id: 2\nevent: stream_end\ndata: {"type": "stream_end"}\n\n',
    );
    expect(out).toEqual([
      { id: "1", event: "text_delta", data: '{"type": "text_delta", "text": "Hi"}' },
      { id: "2", event: "stream_end", data: '{"type": "stream_end"}' },
    ]);
  });

  it("puts events together across any chunk boundary, CRLF included", () => {
    const text = "id: 7\r\nevent: x\r\ndata: one\r\ndata: two\r\n\r\nid: 8\rdata: three\r\r";
    for (let cut = 1; cut < text.length; cut++) {
      const parser = new SSEParser();
      const out = [
        ...parser.push(text.slice(0, cut)),
        ...parser.push(text.slice(cut)),
        ...parser.end(),
      ];
      expect(out, `cut at ${cut}`).toEqual([
        { id: "7", event: "x", data: "one\ntwo" },
        { id: "8", event: "message", data: "three" },
      ]);
    }
  });

  it("keeps the last id and ignores comments and unknown fields", () => {
    const parser = new SSEParser();
    expect(parser.push(": hi\nretry: 10\nfoo\n\n")).toEqual([]);
    expect(parser.push("id: 3\n\ndata: a\n\n")).toEqual([{ id: "3", event: "message", data: "a" }]);
  });

  it("hands over a last event that lost its blank line", () => {
    const parser = new SSEParser();
    expect(parser.push("data: tail")).toEqual([]);
    expect(parser.end()).toEqual([{ event: "message", data: "tail" }]);
  });
});

describe("readSSE", () => {
  it("decodes UTF-8 split between chunks", async () => {
    const bytes = new TextEncoder().encode("data: blåbær\n\n");
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, 9));
        controller.enqueue(bytes.slice(9));
        controller.close();
      },
    });
    const out = [];
    for await (const message of readSSE(stream)) out.push(message);
    expect(out).toEqual([{ event: "message", data: "blåbær" }]);
  });

  it("yields events as they come", async () => {
    const out = [];
    for await (const m of readSSE(streamOf(["data: 1\n\nda", "ta: 2\n\n"]))) out.push(m.data);
    expect(out).toEqual(["1", "2"]);
  });
});
