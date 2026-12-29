// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { providerLabel } from "../lib/strings";

const models = vi.fn();
vi.mock("../lib/context", () => ({ useGary: () => ({ client: { models } }) }));

import { ModelPicker, RunsOn, forgetModels } from "./Pickers";

const ANSWER = {
  providers: [
    { name: "anthropic", access: "key", models: ["claude-sonnet-5-6"] },
    { name: "claude", access: "subscription", models: ["claude-sonnet-5-6"] },
  ],
  efforts: [],
  default_effort: null,
};

beforeEach(() => {
  forgetModels();
  models.mockReset().mockResolvedValue(ANSWER);
});
afterEach(cleanup);

describe("who runs a model, and how it is paid for", () => {
  it("is on the button of a setting", async () => {
    render(<ModelPicker model="claude/claude-sonnet-5-6" onPick={() => {}} />);
    await waitFor(() => expect(screen.getByTestId("model-picker").textContent).toBe("Sonnet 5.6Claude · Subscription"));
  });

  it("heads each provider in the list, and the pick keeps the provider", async () => {
    const pick = vi.fn();
    render(<ModelPicker model="claude/claude-sonnet-5-6" onPick={pick} compact />);
    expect(screen.getByTestId("model-picker").textContent).toBe("Sonnet 5.6");
    expect(models).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("model-picker"));
    const heads = (await screen.findAllByRole("heading")).map((h) => h.textContent);
    expect(heads).toEqual(["Anthropic · API key", "Claude · Subscription"]);
    fireEvent.click(screen.getAllByText("claude-sonnet-5-6")[0]);
    expect(pick).toHaveBeenCalledWith("anthropic/claude-sonnet-5-6");
  });

  it("is not shown for a choice that is no model, and never guessed", async () => {
    models.mockRejectedValue(new Error("down"));
    render(<ModelPicker model="chat" choices={[{ value: "chat", label: "Same as the chat" }]} onPick={() => {}} testId="a" />);
    expect(screen.getByTestId("a").textContent).toBe("Same as the chat");
    render(<ModelPicker model="claude/claude-sonnet-5-6" onPick={() => {}} testId="b" />);
    await waitFor(() => expect(models).toHaveBeenCalled());
    expect(screen.getByTestId("b").textContent).toBe("Sonnet 5.6Claude");
    expect(providerLabel("openai", "something-new")).toBe("OpenAI");
  });
});

it("is named beside a fallback model too", async () => {
  render(<RunsOn model="anthropic/claude-sonnet-5-6" />);
  await waitFor(() => expect(screen.getByText("Anthropic · API key")).toBeTruthy());
});
