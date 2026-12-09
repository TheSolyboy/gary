import { afterEach, describe, expect, it, vi } from "vitest";
import { parseRoute, routeHash, type Route } from "./context";

const EVERY: Route[] = [
  { name: "home" },
  { name: "chat", id: "abc" },
  { name: "chat", id: "a b" },
  { name: "chat", id: null },
  { name: "chat", id: null, agent: "seneca" },
  { name: "jobs" },
  { name: "skills" },
  { name: "learning" },
  { name: "memory", session: null },
  { name: "memory", session: "s 1" },
  { name: "settings" },
  { name: "settings", section: "features" },
];

describe("routes", () => {
  it("round-trips every screen", () => {
    for (const route of EVERY) {
      expect(parseRoute(routeHash(route))).toEqual(route.name === "home" ? { name: "home" } : route);
    }
  });

  it("opens a new chat with an agent, from Home's tiles", () => {
    expect(routeHash({ name: "chat", id: null, agent: "seneca" })).toBe("#/chat/@seneca");
    expect(parseRoute("#/chat/@seneca")).toEqual({ name: "chat", id: null, agent: "seneca" });
  });

  it("opens an old web link to a read-only session as its chat", () => {
    expect(parseRoute("#/sessions/abc")).toEqual({ name: "chat", id: "abc" });
    expect(parseRoute("#/sessions")).toEqual({ name: "chat", id: null });
  });

  it("opens one page of Settings", () => {
    expect(routeHash({ name: "settings", section: "memory" })).toBe("#/settings/memory");
    expect(parseRoute("#/settings/memory")).toEqual({ name: "settings", section: "memory" });
    expect(parseRoute("#/settings")).toEqual({ name: "settings" });
  });

  it("goes Home for anything it does not know", () => {
    for (const hash of ["", "#/", "#/nothing", "#/%E0%A4%A"]) {
      expect(parseRoute(hash), hash).toEqual({ name: "home" });
    }
  });
});

describe("the web UI", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it("reaches chat the same way the app does", async () => {
    vi.stubEnv("MODE", "web");
    vi.resetModules();
    const { WEB } = await import("./target");
    expect(WEB).toBe(true);
    const { places } = await import("../components/Shell");
    const context = await import("./context");
    // the rail and the bottom bar name the same screens as the app, Chat second
    expect(places().map((place) => place.label)).toEqual([
      "Home",
      "Chat",
      "Jobs",
      "Skills",
      "Learning",
      "Memory",
      "Artifacts",
      "Vault",
      "Computer",
      "Themes",
      "Settings",
    ]);
    // a Gary below API 24 has no themes: no Themes in the rail, the bottom bar or Ctrl K
    expect(places(23).map((place) => place.label)).not.toContain("Themes");
    expect(context.parseRoute("#/themes")).toEqual({ name: "themes" });
    expect(context.routeHash({ name: "themes" })).toBe("#/themes");
    expect(context.parseRoute("#/vault").name).toBe("vault");
    expect(context.parseRoute("#/artifacts")).toEqual({ name: "artifacts" });
    expect(context.parseRoute("#/artifacts/art-1a2b")).toEqual({ name: "artifacts", id: "art-1a2b" });
    expect(context.routeHash({ name: "artifacts", id: "art-1a2b" })).toBe("#/artifacts/art-1a2b");
    expect(context.routeHash({ name: "vault" })).toBe("#/vault");
    expect(places()[1].route.name).toBe("chat");
    for (const hash of ["#/chat", "#/chat/abc", "#/sessions/abc", "#/chat/@seneca"]) {
      expect(context.parseRoute(hash).name, hash).toBe("chat");
    }
  });
});
