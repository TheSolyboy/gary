import { describe, expect, it, vi } from "vitest";
import { ApiError, GaryClient, normalizeUrl, type Fetch } from "./api";

function json(status: number, data: unknown): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function sse(events: string): Response {
  return new Response(events, { status: 200, headers: { "content-type": "text/event-stream" } });
}

function client(handler: (url: string, init: RequestInit) => Response | Promise<Response>) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
    handler(String(input), init ?? {}),
  );
  return {
    api: new GaryClient({ url: "127.0.0.1:7517/", token: " secret " }, fetch as Fetch),
    fetch,
  };
}

describe("normalizeUrl", () => {
  it("adds http and drops trailing slashes", () => {
    expect(normalizeUrl("127.0.0.1:7317")).toBe("http://127.0.0.1:7317");
    expect(normalizeUrl("https://gary.example/api/")).toBe("https://gary.example/api");
  });
  it("refuses what is not an http address", () => {
    expect(() => normalizeUrl("")).toThrow(ApiError);
    expect(() => normalizeUrl("ftp://x")).toThrow(/http/);
  });
});

describe("GaryClient", () => {
  it("sends the token, and only where it is needed", async () => {
    const { api, fetch } = client((url) =>
      url.endsWith("/v1/health")
        ? json(200, { status: "ok", version: "0.1.0", api: 2 })
        : json(200, { version: "0.1.0" }),
    );
    const { health } = await api.check();
    expect(health.version).toBe("0.1.0");
    const [healthCall, statusCall] = fetch.mock.calls;
    expect(healthCall[0]).toBe("http://127.0.0.1:7517/v1/health");
    expect((healthCall[1]?.headers as Record<string, string>).Authorization).toBeUndefined();
    expect((statusCall[1]?.headers as Record<string, string>).Authorization).toBe("Bearer secret");
  });

  it("tells down, wrong token and wrong version apart", async () => {
    const down = client(() => {
      throw new TypeError("Failed to fetch");
    }).api;
    await expect(down.check()).rejects.toMatchObject({ kind: "down" });

    const wrong = client((url) =>
      url.endsWith("/v1/health")
        ? json(200, { status: "ok", version: "0.1.0", api: 2 })
        : json(401, { error: "missing or wrong token" }),
    ).api;
    await expect(wrong.check()).rejects.toMatchObject({ kind: "unauthorized" });

    const old = client(() => json(200, { status: "ok", version: "0.0.9" })).api;
    await expect(old.check()).rejects.toMatchObject({ kind: "version" });

    const stranger = client(() => new Response("<html>", { status: 200 })).api;
    await expect(stranger.health()).rejects.toMatchObject({ kind: "down" });
  });

  it("passes the server's own error text on", async () => {
    const { api } = client(() => json(409, { error: "a turn is already running in this session" }));
    await expect(api.interrupt("x")).rejects.toMatchObject({
      kind: "http",
      status: 409,
      message: "a turn is already running in this session",
    });
  });

  it("streams a turn as numbered events", async () => {
    const { api, fetch } = client(() =>
      sse(
        'id: 1\nevent: text_delta\ndata: {"type": "text_delta", "text": "Hi"}\n\n' +
          'id: 2\nevent: stream_end\ndata: {"type": "stream_end"}\n\n',
      ),
    );
    const events = [];
    for await (const event of api.turn("abc", "hello")) events.push(event);
    expect(events).toEqual([
      { type: "text_delta", text: "Hi", seq: 1 },
      { type: "stream_end", seq: 2 },
    ]);
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("http://127.0.0.1:7517/v1/sessions/abc/turns");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({ text: "hello" });
  });

  it("attaches from a given event number", async () => {
    const { api, fetch } = client(() => sse(""));
    for await (const _ of api.attach("s 1", 41)) void _;
    expect(fetch.mock.calls[0][0]).toBe("http://127.0.0.1:7517/v1/sessions/s%201/events?after=41");
  });

  it("answers approvals", async () => {
    const { api, fetch } = client(() => json(200, { ok: true }));
    await api.answer("s", "toolu_1", false);
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("http://127.0.0.1:7517/v1/sessions/s/approvals/toolu_1");
    expect(JSON.parse(String(init?.body))).toEqual({ approved: false });
  });
});

describe("the phase B routes", () => {
  it("edits jobs, reads skills and changes memories on the right paths", async () => {
    const calls: [string, string, unknown][] = [];
    const { api } = client((url, init) => {
      calls.push([
        init.method ?? "GET",
        url.replace("http://127.0.0.1:7517", ""),
        init.body ? JSON.parse(String(init.body)) : undefined,
      ]);
      return json(200, {});
    });
    await api.createJob({ name: "n", schedule: "0 7 * * *", prompt: "p", model: null, cwd: "" });
    await api.updateJob("j/1", { enabled: false });
    await api.deleteJob("j1");
    await api.jobRuns("j1");
    await api.runJob("j1");
    await api.skill("gary agent");
    await api.memoryGraph({ type: "world", q: " bike ", session: "s1", limit: 300 }, false);
    await api.memories({ q: "x" }, 50);
    await api.editMemory("m 1", { text: "new" });
    await api.deleteMemory("m1");
    expect(calls).toEqual([
      ["POST", "/v1/jobs", { name: "n", schedule: "0 7 * * *", prompt: "p", model: null, cwd: "" }],
      ["PATCH", "/v1/jobs/j%2F1", { enabled: false }],
      ["DELETE", "/v1/jobs/j1", undefined],
      ["GET", "/v1/jobs/j1/runs", undefined],
      ["POST", "/v1/jobs/j1/run", undefined],
      ["GET", "/v1/skills/gary%20agent", undefined],
      ["GET", "/v1/memory/graph?type=world&q=bike&session=s1&limit=300&links=0", undefined],
      ["GET", "/v1/memory/memories?q=x&offset=50", undefined],
      ["PATCH", "/v1/memory/memories/m%201", { text: "new" }],
      ["DELETE", "/v1/memory/memories/m1", undefined],
    ]);
  });

  it("passes the server's reason on when an edit is refused", async () => {
    const { api } = client(() =>
      json(404, { error: "No such memory. It is gone, or it is an observation" }),
    );
    await expect(api.deleteMemory("x")).rejects.toMatchObject({
      kind: "http",
      status: 404,
      message: expect.stringContaining("observation"),
    });
  });
});

describe("a turn from a next-step button (API 20)", () => {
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
    for await (const event of api.turn("s 1", step.prompt, undefined, [], step)) seen.push(event);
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

  it("leaves out an empty action; a typed message has no label", async () => {
    const { api, fetch } = client(() => new Response(JSON.stringify({ error: "label must be text" }), { status: 400 }));
    const run = async () => {
      for await (const _ of api.turn("s", "deploy it", undefined, [], { label: "Deploy", prompt: "deploy it", action: "" })) void _;
    };
    await expect(run()).rejects.toThrow(ApiError);
    await expect(run()).rejects.toThrow("label must be text");
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body))).toEqual({ text: "deploy it", label: "Deploy" });
    const typed = async () => {
      for await (const _ of api.turn("s", "hello", undefined, ["up1"])) void _;
    };
    await expect(typed()).rejects.toThrow(ApiError);
    expect(JSON.parse(String(fetch.mock.calls.at(-1)?.[1]?.body))).toEqual({ text: "hello", attachments: ["up1"] });
  });
});
