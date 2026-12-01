import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@tauri-apps/plugin-http", () => ({
  fetch: vi.fn(async () => new Response('{"via":"plugin"}', { status: 200 })),
}));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("transport", () => {
  it("uses the page's fetch in a browser", async () => {
    vi.stubGlobal("window", {});
    const browser = vi.fn(async () => new Response('{"via":"browser"}', { status: 200 }));
    vi.stubGlobal("fetch", browser);
    const { defaultFetch, transportName } = await import("./transport");
    const answer = await defaultFetch()("http://x/v1/health");
    expect(await answer.json()).toEqual({ via: "browser" });
    expect(transportName()).toBe("browser fetch");
  });

  it("goes through the Tauri HTTP plugin in the app, and the client uses it", async () => {
    vi.stubGlobal("window", { __TAURI_INTERNALS__: {} });
    const browser = vi.fn();
    vi.stubGlobal("fetch", browser);
    const { defaultFetch, transportName } = await import("./transport");
    const answer = await defaultFetch()("http://x/v1/health", { method: "GET" });
    expect(await answer.json()).toEqual({ via: "plugin" });
    expect(transportName()).toBe("Tauri HTTP plugin");
    const plugin = await import("@tauri-apps/plugin-http");
    const { GaryClient } = await import("./api");
    const status = await new GaryClient({ url: "http://10.0.0.5:7317", token: "t" }).status();
    expect(status).toEqual({ via: "plugin" });
    expect(plugin.fetch).toHaveBeenCalledWith(
      "http://10.0.0.5:7317/v1/status",
      expect.objectContaining({ method: "GET" }),
    );
    expect(browser).not.toHaveBeenCalled();
  });
});
