import { describe, expect, it } from "vitest";
import type { ConfigState } from "./api";
import { FEATURES, blockedBy, whenItApplies } from "./features";

/** GET /v1/config as a Gary at API 12 answers it (trimmed to what Settings reads). */
function config(): ConfigState {
  return {
    model: "claude/claude-haiku-5-5",
    effort: null,
    fallback: [],
    efforts: ["low", "medium", "high", "xhigh", "max"],
    approval: { mode: "ask" },
    memory: {
      enabled: true,
      auto_retain: false,
      bank: "gary",
      running: true,
      gate: {
        enabled: false,
        provider: "jev",
        url: "",
        model: "",
        threshold: 0.3,
        first_message: false,
        timeout_ms: 1000,
        api_key_env: "JEV_API_KEY",
        key_set: false,
        key_needed: true,
        default_urls: { jev: "https://api.typesafe.ai/v1/systemone" },
        default_models: { jev: "jev-latest" },
      },
    },
    learning: { live: true, dream: false, dream_at: "03:30", dream_model: null },
    mcp_servers: [],
    agents: [],
    channels: [
      {
        name: "telegram",
        enabled: false,
        allow: [],
        agent: "gary",
        token: false,
        running: false,
        connected: false,
        bot: null,
        last_error: null,
        last_error_at: null,
      },
      {
        name: "discord",
        enabled: true,
        allow: ["1"],
        agent: "gary",
        token: true,
        running: true,
        connected: true,
        bot: "gary",
        last_error: null,
        last_error_at: null,
      },
    ],
    serve: { web: true, web_running: true },
    ui: { mascot: true },
    trust: {
      enabled: true,
      model: "",
      timeout: 15,
      payment_locked: true,
      approval_mode: "ask",
    },
    security: {
      sandbox: true,
      sandbox_available: true,
      sandbox_active: true,
      protect: [],
      vault: true,
    },
    computer: { enabled: false, idle_minutes: 10, width: 1280, height: 800, docker: true },
    artifacts: { enabled: true },
    review: { enabled: false, max_rounds: 2, model: "" },
    suggestions: { enabled: true },
    orchestrator: { enabled: true, compact_at: 200_000, idle_minutes: 10 },
    appearance: { theme: "gary" },
    themes: { market: "https://gary-agent.space" },
    voice: {
      enabled: false,
      ready: false,
      provider: "elevenlabs",
      voice: "",
      tts_model: "eleven_flash_v2_5",
      stt_model: "scribe_v3",
      language: "",
    },
    secrets: {},
    restart: [],
    path: "/home/x/.gary/config.toml",
  };
}

// The top-level keys PATCH /v1/config takes (gary/configedit.py ConfigEditor.change).
const PATCHABLE = new Set([
  "model",
  "effort",
  "fallback",
  "approval",
  "memory",
  "learning",
  "mcp_servers",
  "agents",
  "channels",
  "claude_subscription",
  "serve",
  "ui",
  "trust",
  "security",
  "computer",
  "artifacts",
  "review",
  "suggestions",
  "orchestrator",
  "appearance",
  "themes",
  "voice",
]);

/** What the daemon would answer after a PATCH: the change merged in (channels by name). */
function apply(state: ConfigState, patch: Record<string, unknown>): ConfigState {
  const next = structuredClone(state) as unknown as Record<string, unknown>;
  for (const [key, value] of Object.entries(patch)) {
    if (key === "channels") {
      for (const [name, change] of Object.entries(value as Record<string, object>)) {
        const found = (next.channels as { name: string }[]).find((c) => c.name === name);
        expect(found, `channel ${name}`).toBeTruthy();
        Object.assign(found!, change);
      }
    } else {
      const current = next[key];
      expect(current, `config has ${key}`).toBeTypeOf("object");
      for (const field of Object.keys(value as object)) {
        expect(current as object, `${key}.${field} is in GET /v1/config`).toHaveProperty(field);
      }
      next[key] = { ...(current as object), ...(value as object) };
    }
  }
  return next as unknown as ConfigState;
}

describe("FEATURES", () => {
  it("every entry reads a real config field and its patch switches that field", () => {
    expect(FEATURES.length).toBeGreaterThanOrEqual(8);
    for (const feature of FEATURES) {
      const state = config();
      const on = feature.read(state);
      expect(typeof on, feature.id).toBe("boolean");
      for (const value of [!on, on] as boolean[]) {
        const patch = feature.patch(value);
        for (const key of Object.keys(patch)) expect(PATCHABLE.has(key), `${feature.id}: ${key}`).toBe(true);
        expect(feature.read(apply(state, patch)), feature.id).toBe(value);
      }
    }
  });

  it("ids are unique, sections and needs point at something real", () => {
    const ids = FEATURES.map((f) => f.id);
    expect(new Set(ids).size).toBe(ids.length);
    const pages = [
      "memory",
      "learning",
      "channels",
      "tools",
      "agents",
      "general",
      "providers",
      "security",
      "voice",
    ];
    for (const feature of FEATURES) {
      if (feature.section) expect(pages, feature.id).toContain(feature.section);
      if (feature.needs) expect(ids, feature.id).toContain(feature.needs);
      // one line under the name (the longest, next steps, is the wording the brief asked for)
      expect(feature.description.length, feature.id).toBeLessThanOrEqual(96);
      expect(feature.description, feature.id).not.toMatch(/[—–]/);
    }
  });

  it("an older Gary leaves out what it cannot say", () => {
    const old = config();
    delete old.serve;
    delete old.ui;
    delete old.learning;
    delete old.trust;
    delete old.security;
    delete old.computer;
    delete old.artifacts;
    delete old.review;
    delete old.suggestions;
    delete old.orchestrator;
    delete old.memory.gate;
    delete old.themes;
    delete old.appearance;
    delete old.voice;
    const shown = FEATURES.filter((f) => f.read(old) !== undefined).map((f) => f.id);
    expect(shown).toEqual(["memory", "auto_retain", "telegram", "discord"]);
  });

  it("saving automatically needs memory, and says when changes apply", () => {
    const auto = FEATURES.find((f) => f.id === "auto_retain")!;
    expect(blockedBy(auto, config())).toBeNull();
    const off = apply(config(), { memory: { enabled: false } });
    expect(blockedBy(auto, off)?.id).toBe("memory");
    expect(whenItApplies({ restart: "serve" })).toBe("takes effect after restart");
    expect(whenItApplies({ restart: "terminal" })).toBe("next time the terminal starts");
    expect(whenItApplies({})).toBeNull();
  });

  it("the recall gate is a row of its own that needs memory and applies at once", () => {
    const gate = FEATURES.find((f) => f.id === "recall_gate")!;
    expect(gate.description).toBe("Skips the memory search when a message doesn't need it.");
    expect(gate.section).toBe("memory");
    expect(gate.restart).toBeUndefined();
    expect(gate.patch(true)).toEqual({ memory: { gate: { enabled: true } } });
    const off = apply(config(), { memory: { enabled: false } });
    expect(blockedBy(gate, off)?.id).toBe("memory");
  });

  it("review after build is off by default and links to Tools; next steps are on and apply at once", () => {
    const review = FEATURES.find((f) => f.id === "review")!;
    expect(review.name).toBe("Review after build");
    expect(review.description).toBe(
      "When Gary changed code, a separate reviewer checks the diff and Gary fixes what it finds.",
    );
    expect(review.detail).toMatch(/extra model calls/);
    expect(review.read(config())).toBe(false);
    expect(review.patch(true)).toEqual({ review: { enabled: true } });
    expect(review.section).toBe("tools");
    expect(review.restart).toBeUndefined();
    const steps = FEATURES.find((f) => f.id === "suggestions")!;
    expect(steps.name).toBe("Next steps as buttons");
    expect(steps.description).toBe(
      "After a task, Gary can offer the next step, like a quality check before production, as a button.",
    );
    expect(steps.read(config())).toBe(true);
    expect(steps.patch(false)).toEqual({ suggestions: { enabled: false } });
    expect(steps.restart).toBeUndefined();
  });
});
