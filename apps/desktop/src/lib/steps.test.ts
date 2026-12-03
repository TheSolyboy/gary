import { describe, expect, it, vi } from "vitest";
import { ApiError, GaryClient, type Fetch } from "./api";
import { stepTurn } from "./steps";

function client(handler: (url: string, init: RequestInit) => Response) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => handler(String(input), init ?? {}));
  return { api: new GaryClient({ url: "127.0.0.1:7517", token: "secret" }, fetch as Fetch), fetch };
}

describe("stepTurn", () => {
  it("posts the prompt with the label and action, and streams the turn like any other", async () => {
    const { api, fetch } = client(
      () =>
        new Response('id: 1\ndata: {"type":"text_delta","text":"ok"}\n\nid: 2\ndata: {"type":"turn_done","stop_reason":"end_turn"}\n\n', {
          status: 200,
          headers: { "content-type": "text/event-stream" },
        }),
    );
    const step = { label: "Run the quality gate", prompt: "the parser", action: "quality_gate" };
    const seen = [];
    for await (const event of stepTurn(api, "s 1", step)) seen.push(event);
    expect(seen.map((e) => [e.type, e.seq])).toEqual([
      ["text_delta", 1],
      ["turn_done", 2],
    ]);
    const [url, init] = fetch.mock.calls[0];
    expect(String(url)).toBe("http://127.0.0.1:7517/v1/sessions/s%201/turns");
    expect(init?.method).toBe("POST");
    expect((init?.headers as Record<string, string>).Authorization).toBe("Bearer secret");
    expect(JSON.parse(String(init?.body))).toEqual({ text: "the parser", label: "Run the quality gate", action: "quality_gate" });
  });

  it("leaves out an empty action, and an error is the client's own", async () => {
    const { api, fetch } = client(() => new Response(JSON.stringify({ error: "label must be text" }), { status: 400 }));
    const run = async () => {
      for await (const _ of stepTurn(api, "s", { label: "Deploy", prompt: "deploy it", action: "" })) void _;
    };
    await expect(run()).rejects.toThrow(ApiError);
    await expect(run()).rejects.toThrow("label must be text");
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body))).toEqual({ text: "deploy it", label: "Deploy" });
  });
});
