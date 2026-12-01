/**
 * A parser for server-sent events, fed with text as it arrives.
 *
 * EventSource cannot send an Authorization header, so the app reads the stream with fetch and
 * parses it here. Chunks can end anywhere: in the middle of a line, a field, or a CRLF.
 */

export interface SSEMessage {
  id?: string;
  event: string;
  data: string;
}

export class SSEParser {
  private buffer = "";
  private id: string | undefined;
  private event = "";
  private data: string[] = [];

  push(chunk: string): SSEMessage[] {
    this.buffer += chunk;
    // A trailing CR may be the first half of a CRLF; wait for the next chunk to know.
    let held = "";
    if (this.buffer.endsWith("\r")) {
      held = "\r";
      this.buffer = this.buffer.slice(0, -1);
    }
    const lines = this.buffer.replace(/\r\n?/g, "\n").split("\n");
    this.buffer = (lines.pop() ?? "") + held;
    const out: SSEMessage[] = [];
    for (const line of lines) {
      const message = this.line(line);
      if (message) out.push(message);
    }
    return out;
  }

  /** Whatever is left when the stream ends; a last event without its blank line counts. */
  end(): SSEMessage[] {
    const out = this.push("\n\n");
    this.buffer = "";
    return out;
  }

  private line(line: string): SSEMessage | null {
    if (line === "") {
      if (this.data.length === 0) {
        this.event = "";
        return null;
      }
      const message: SSEMessage = {
        event: this.event || "message",
        data: this.data.join("\n"),
      };
      if (this.id !== undefined) message.id = this.id;
      this.event = "";
      this.data = [];
      return message;
    }
    if (line.startsWith(":")) return null; // a comment: the server's keep-alive
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "data") this.data.push(value);
    else if (field === "event") this.event = value;
    else if (field === "id" && !value.includes("\0")) this.id = value;
    return null;
  }
}

/** Every message in a byte stream, in order, until it ends. */
export async function* readSSE(body: ReadableStream<Uint8Array>): AsyncGenerator<SSEMessage> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const parser = new SSEParser();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      yield* parser.push(decoder.decode(value, { stream: true }));
    }
    yield* parser.push(decoder.decode());
    yield* parser.end();
  } finally {
    reader.releaseLock();
  }
}
