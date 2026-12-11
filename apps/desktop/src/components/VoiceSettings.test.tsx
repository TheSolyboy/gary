// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { Models, VoiceSettings } from "../lib/api";
import { GaryProvider } from "../lib/context";
import { VoiceWho } from "../screens/Settings";
import { forgetModels } from "./Pickers";

afterEach(() => {
  cleanup();
  forgetModels();
});
beforeAll(() => {
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext;
});

const models: Models = {
  providers: [
    { name: "claude", access: "subscription", models: ["claude-haiku-5-5", "claude-opus-5-5"] },
    { name: "lokal", access: "api", models: ["voice-fast"] },
  ],
  efforts: ["low", "medium", "high", "xhigh", "max"],
  default_effort: "medium",
};

const voice = (more: Partial<VoiceSettings> = {}): VoiceSettings => ({
  enabled: true,
  ready: true,
  provider: "elevenlabs",
  voice: "",
  tts_model: "eleven_flash_v2_5",
  stt_model: "scribe_v3",
  language: "",
  model: "",
  effort: "",
  read_only: true,
  ...more,
});

function page(settings: VoiceSettings, api = 28) {
  const change = vi.fn(async (_changes: Record<string, unknown>) => {});
  const fetchImpl = vi.fn(async () => new Response(JSON.stringify(models), { status: 200, headers: { "Content-Type": "application/json" } }));
  render(
    <GaryProvider
      connection={{ url: "http://127.0.0.1:1", token: "t" }}
      health={{ status: "ok", version: "test", api }}
      status={null}
      onDisconnect={() => {}}
      fetchImpl={fetchImpl as unknown as typeof fetch}
    >
      <VoiceWho voice={settings} change={change} busy={false} chatModel="claude/claude-opus-5-5" />
    </GaryProvider>,
  );
  return { change, fetchImpl };
}

describe("Settings > Voice > Who answers", () => {
  it("starts with the chat's own model and effort, and reading only", () => {
    page(voice());
    expect(screen.getByTestId("voice-model-picker").textContent).toContain("Same as the chat");
    expect(screen.getByTestId("voice-effort-picker").textContent).toContain("Same as the chat");
    expect(screen.getByTestId("voice-read-only").getAttribute("aria-checked")).toBe("true");
    // one plain line under the switch: what it means, and where harder jobs go
    const line = screen.getByTestId("voice-read-only").closest(".seg-row")!.textContent!;
    expect(line).toContain("can look but not change anything");
    expect(line).toContain("subagent on the chat's model");
  });

  it("shows the voice model and effort it has", () => {
    page(voice({ model: "claude/claude-haiku-5-5", effort: "low" }));
    expect(screen.getByTestId("voice-model-picker").textContent).toContain("Haiku 5.5");
    expect(screen.getByTestId("voice-effort-picker").textContent).toContain("low");
  });

  it("the model list has 'Same as the chat' first, then the providers' models; picking sends them", async () => {
    const { change } = page(voice({ model: "claude/claude-haiku-5-5" }));
    fireEvent.click(screen.getByTestId("voice-model-picker"));
    await screen.findByText("claude-opus-5-5");
    const items = Array.from(document.querySelectorAll(".pop button")).map((b) => b.textContent);
    expect(items[0]).toBe("Same as the chat");
    expect(items).toContain("voice-fast");
    fireEvent.click(screen.getByText("claude-opus-5-5"));
    expect(change).toHaveBeenLastCalledWith({ voice: { model: "claude/claude-opus-5-5" } });

    fireEvent.click(screen.getByTestId("voice-model-picker"));
    fireEvent.click(await screen.findByTestId("voice-model-picker-unset"));
    expect(change).toHaveBeenLastCalledWith({ voice: { model: "" } });
  });

  it("the effort list has 'Same as the chat' first; it sends an empty string for no effort of its own", async () => {
    const { change } = page(voice({ effort: "high" }));
    fireEvent.click(screen.getByTestId("voice-effort-picker"));
    const items = await waitFor(() => {
      const found = Array.from(document.querySelectorAll(".pop button")).map((b) => b.textContent);
      expect(found.length).toBeGreaterThan(2);
      return found;
    });
    expect(items[0]).toBe("Same as the chat");
    // the chosen one carries "current"
    expect(items.slice(1)).toEqual(["low", "medium", "highcurrent", "xhigh", "max"]);
    fireEvent.click(screen.getByTestId("voice-effort-picker-unset"));
    expect(change).toHaveBeenLastCalledWith({ voice: { effort: "" } });
  });

  it("the switch turns reading only off and on", () => {
    const { change } = page(voice());
    fireEvent.click(screen.getByTestId("voice-read-only"));
    expect(change).toHaveBeenLastCalledWith({ voice: { read_only: false } });
  });

  it("with reading only off the switch shows off", () => {
    page(voice({ read_only: false }));
    expect(screen.getByTestId("voice-read-only").getAttribute("aria-checked")).toBe("false");
  });

  it("on a Gary below API 28 it explains instead of showing settings that do nothing", () => {
    const { fetchImpl } = page({ ...voice(), model: undefined, effort: undefined, read_only: undefined }, 27);
    expect(screen.getByTestId("voice-who-old").textContent).toContain("older than API level 28");
    expect(screen.queryByTestId("voice-model-picker")).toBeNull();
    expect(screen.queryByTestId("voice-read-only")).toBeNull();
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("a Gary at API 28 that left the fields out is treated as old too", () => {
    page({ ...voice(), model: undefined, effort: undefined, read_only: undefined }, 28);
    expect(screen.getByTestId("voice-who-old")).toBeTruthy();
  });
});

describe("Settings > Voice > Who answers, API 29", () => {
  const fast = { claude: "claude/claude-haiku-5-5" };

  it("is Automatic by itself, says what it picks for this chat, and keeps Same as the chat a choice", async () => {
    const { change } = page(voice({ model: "", effort: "", trace: true, fast }), 29);
    expect(screen.getByTestId("voice-model-picker").textContent).toContain("Automatic");
    expect(screen.getByTestId("voice-effort-picker").textContent).toContain("Automatic");
    const hint = screen.getByTestId("voice-model-picker").closest(".seg-row")!.textContent!;
    expect(hint).toContain("Haiku 5.5 for Opus 5.5, at low effort");
    fireEvent.click(screen.getByTestId("voice-model-picker"));
    await screen.findByText("claude-opus-5-5");
    const items = Array.from(document.querySelectorAll(".pop button")).map((b) => b.textContent ?? "");
    expect(items[0]).toContain("Automatic");
    expect(items[0]).toContain("Haiku 5.5 here");
    expect(items[1]).toContain("Same as the chat");
    fireEvent.click(screen.getByTestId("voice-model-chat"));
    await waitFor(() => expect(change).toHaveBeenCalledWith({ voice: { model: "chat" } }));
  });

  it("Same as the chat shows as such, and Automatic can be picked back", async () => {
    const { change } = page(voice({ model: "chat", effort: "", trace: true, fast }), 29);
    expect(screen.getByTestId("voice-model-picker").textContent).toContain("Same as the chat");
    expect(screen.getByTestId("voice-model-picker").closest(".seg-row")!.textContent).toContain("as a typed message would");
    fireEvent.click(screen.getByTestId("voice-model-picker"));
    fireEvent.click(await screen.findByTestId("voice-model-auto"));
    await waitFor(() => expect(change).toHaveBeenCalledWith({ voice: { model: "" } }));
  });
});
