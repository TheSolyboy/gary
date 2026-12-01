import { describe, expect, it } from "vitest";
import type { Fetch } from "./api";
import { CSRF_HEADER, WebAuthError, currentSession, signIn, webFetch } from "./web";

type Call = { url: string; init: RequestInit };

function fake(answer: (call: Call) => Response): { fetch: Fetch; calls: Call[] } {
  const calls: Call[] = [];
  const fetch: Fetch = async (input, init) => {
    const call = { url: String(input), init: init ?? {} };
    calls.push(call);
    return answer(call);
  };
  return { fetch, calls };
}

const json = (status: number, data: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });

describe("signing in", () => {
  it("sends the token once and keeps only the CSRF value", async () => {
    const { fetch, calls } = fake(() => json(200, { csrf: "c1", expires: 99 }));
    const session = await signIn("  tok  ", fetch);
    expect(session).toEqual({ csrf: "c1", expires: 99 });
    expect(calls[0].url).toBe("/v1/web/login");
    expect(calls[0].init.method).toBe("POST");
    expect(calls[0].init.credentials).toBe("same-origin");
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ token: "tok" });
  });

  it("says why it failed", async () => {
    const wrong = fake(() => json(401, { error: "That token is not right." }));
    await expect(signIn("x", wrong.fetch)).rejects.toMatchObject({
      kind: "wrong",
      message: "That token is not right.",
    });
    const limited = fake(() =>
      json(429, { error: "Too many wrong tokens. Try again in 42 seconds." }, { "retry-after": "42" }),
    );
    await expect(signIn("x", limited.fetch)).rejects.toMatchObject({ kind: "limited", retry: 42 });
    const off = fake(() => json(404, { error: "off" }));
    await expect(signIn("x", off.fetch)).rejects.toMatchObject({ kind: "off" });
    const down: Fetch = async () => {
      throw new TypeError("network");
    };
    await expect(signIn("x", down)).rejects.toBeInstanceOf(WebAuthError);
    await expect(signIn("   ", down)).rejects.toMatchObject({ kind: "wrong" });
  });

  it("knows whether the browser is signed in", async () => {
    expect(await currentSession(fake(() => json(200, { signed_in: false })).fetch)).toBeNull();
    const signed = { signed_in: true, csrf: "c", expires: 1 };
    expect(await currentSession(fake(() => json(200, signed)).fetch)).toEqual({
      csrf: "c",
      expires: 1,
    });
  });
});

describe("requests from the web UI", () => {
  it("adds the CSRF value only where something changes, and never a bearer token", async () => {
    const { fetch, calls } = fake(() => json(200, {}));
    const wrapped = webFetch("c1", () => {}, fetch);
    await wrapped("/v1/status", { headers: { Authorization: "Bearer x" } });
    await wrapped("/v1/jobs/a", { method: "PATCH", headers: { "Content-Type": "application/json" } });
    await wrapped("/v1/memory/memories/a", { method: "delete" });
    const header = (i: number, name: string) => new Headers(calls[i].init.headers).get(name);
    expect(header(0, CSRF_HEADER)).toBeNull();
    expect(header(0, "Authorization")).toBeNull();
    expect(header(1, CSRF_HEADER)).toBe("c1");
    expect(header(1, "Content-Type")).toBe("application/json");
    expect(header(2, CSRF_HEADER)).toBe("c1");
    expect(calls.every((call) => call.init.credentials === "same-origin")).toBe(true);
  });

  it("notices when the session has ended", async () => {
    let expired = 0;
    const wrapped = webFetch("c1", () => expired++, fake(() => json(401, {})).fetch);
    const response = await wrapped("/v1/status", {});
    expect(response.status).toBe(401);
    expect(expired).toBe(1);
  });
});
