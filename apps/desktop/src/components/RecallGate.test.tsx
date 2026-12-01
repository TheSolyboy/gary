// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { GateAnswer, GateDecision, GateSettings } from "../lib/api";
import { RecallGateBlock } from "../screens/Settings";

afterEach(cleanup);
beforeAll(() => {
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext;
});

const settings = (more: Partial<GateSettings> = {}): GateSettings => ({
  enabled: false,
  provider: "jev",
  url: "",
  model: "",
  threshold: 0.3,
  first_message: false,
  timeout_ms: 1000,
  api_key_env: "JEV_API_KEY",
  key_set: true,
  key_needed: true,
  default_urls: { jev: "https://api.typesafe.ai/v1/systemone", laya: "http://127.0.0.1:8311/v1/systemone", custom: "" },
  default_models: { jev: "jev-latest", laya: "multilingual", custom: "jev-latest" },
  ...more,
});

const decisions: GateDecision[] = [
  { id: 2, ts: 1764500000, session_id: "s1", session_title: "Server", excerpt: "ja gjør det", decision: "skipped", score: 0.08, ms: 190, provider: "jev", error: null },
  { id: 1, ts: 1764499000, session_id: null, session_title: null, excerpt: "og NAS-en?", decision: "searched", score: 0.81, ms: 220, provider: "jev", error: null },
];

function block(gate: GateSettings) {
  const change = vi.fn(async (_changes: Record<string, unknown>) => {});
  const secret = vi.fn(async (_name: string, _value: string | null) => {});
  const test = vi.fn(
    async (_message: string): Promise<GateAnswer> => ({ decision: "skipped", score: 0.08, ms: 201, provider: "jev", error: null }),
  );
  const load = vi.fn(async () => ({ gate, decisions }));
  render(<RecallGateBlock gate={gate} change={change} secret={secret} cacheId={null} load={load} test={test} />);
  return { change, secret, test, load };
}

describe("Settings > Memory > Recall gate", () => {
  it("one switch, the provider, the key, the slider and the recent decisions", async () => {
    const { change } = block(settings());
    expect(screen.getByTestId("gate-enabled").getAttribute("aria-checked")).toBe("false");
    expect(screen.getByTestId("gate-provider-note").textContent).toContain("TypeSafe cloud service");
    expect(screen.getByTestId("secret-JEV_API_KEY").textContent).toContain("set");
    expect(screen.getByTestId("gate-threshold-value").textContent).toBe("0.30");
    expect(screen.queryByTestId("gate-key-missing")).toBeNull();
    fireEvent.click(screen.getByTestId("gate-enabled"));
    expect(change).toHaveBeenCalledWith({ memory: { gate: { enabled: true } } });
    const rows = await screen.findAllByTestId("gate-log-row");
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain("ja gjør det");
    expect(rows[0].textContent).toContain("Skipped");
    expect(rows[0].getAttribute("href")).toBe("#/chat/s1"); // opens its chat
    expect(rows[1].tagName).toBe("DIV"); // a deleted chat has nothing to open
  });

  it("a missing key says so and keeps the switch off", () => {
    const { change } = block(settings({ key_set: false }));
    expect(screen.getByTestId("gate-key-missing").textContent).toBe("Add your Jev key to turn this on.");
    const toggle = screen.getByTestId("gate-enabled") as HTMLButtonElement;
    expect(toggle.disabled).toBe(true);
    fireEvent.click(toggle);
    expect(change).not.toHaveBeenCalled();
  });

  it("Laya: no key row, and the note says it measured worse", () => {
    block(settings({ provider: "laya", key_needed: false, key_set: false }));
    expect(screen.queryByTestId("secret-JEV_API_KEY")).toBeNull();
    expect(screen.queryByTestId("gate-key-missing")).toBeNull();
    expect(screen.getByTestId("gate-provider-note").textContent).toBe(
      "Measured worse than Jev on your messages, and needs ~5 GB RAM.",
    );
  });

  it("picking a provider and the first-message switch are one change each", () => {
    const { change } = block(settings());
    fireEvent.click(screen.getByText("Laya (local)"));
    expect(change).toHaveBeenCalledWith({ memory: { gate: { provider: "laya" } } });
    fireEvent.click(screen.getByTestId("gate-first"));
    expect(change).toHaveBeenCalledWith({ memory: { gate: { first_message: true } } });
  });

  it("the slider sends its value once it rests", async () => {
    vi.useFakeTimers();
    try {
      const { change } = block(settings());
      const slider = screen.getByTestId("gate-threshold");
      fireEvent.change(slider, { target: { value: "0.35" } });
      fireEvent.change(slider, { target: { value: "0.4" } });
      expect(screen.getByTestId("gate-threshold-value").textContent).toBe("0.40");
      expect(change).not.toHaveBeenCalled();
      await act(async () => {
        vi.advanceTimersByTime(500);
      });
      expect(change).toHaveBeenCalledTimes(1);
      expect(change).toHaveBeenCalledWith({ memory: { gate: { threshold: 0.4 } } });
    } finally {
      vi.useRealTimers();
    }
  });

  it("the test box shows what the gate would do", async () => {
    const { test } = block(settings());
    fireEvent.change(screen.getByTestId("gate-test-input"), { target: { value: "ok do it" } });
    fireEvent.click(screen.getByTestId("gate-test"));
    await waitFor(() => expect(screen.getByTestId("gate-verdict").textContent).toContain("Would skip (0.08)"));
    expect(test).toHaveBeenCalledWith("ok do it");
  });

  it("Advanced keeps the URL, model and timeout, prefilled per provider", () => {
    const { change } = block(settings());
    const url = screen.getByLabelText("Gate URL") as HTMLInputElement;
    expect(url.placeholder).toBe("https://api.typesafe.ai/v1/systemone");
    expect((screen.getByLabelText("Gate model") as HTMLInputElement).placeholder).toBe("jev-latest");
    fireEvent.change(screen.getByLabelText("Gate timeout in milliseconds"), { target: { value: "800" } });
    fireEvent.submit(url.closest("form")!);
    expect(change).toHaveBeenCalledWith({ memory: { gate: { url: "", model: "", timeout_ms: 800 } } });
  });
});
