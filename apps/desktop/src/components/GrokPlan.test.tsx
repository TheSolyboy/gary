// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { onGrok, xaiLink, type GrokState } from "../lib/grok";

const request = vi.fn();
const client = { request };
const openOutside = vi.fn();
vi.mock("../lib/context", () => ({ useGary: () => ({ client }) }));
vi.mock("../lib/artifacts", () => ({ openOutside }));
const { GrokPlan } = await import("./GrokPlan");

const idle = { state: "idle", url: null, code: null, error: null } as const;
const OUT: GrokState = { installed: true, install: "curl x", signed_in: false, enabled: false, login: idle };
const WAITING: GrokState = {
  ...OUT,
  login: { state: "waiting", url: "https://accounts.x.ai/oauth2/device?user_code=AB12-CD34", code: "AB12-CD34", error: null },
};
const IN: GrokState = { ...OUT, signed_in: true, enabled: true };

const change = vi.fn();
const onModels = vi.fn();
beforeEach(() => {
  for (const mock of [request, change, onModels, openOutside]) mock.mockReset();
  change.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

it("shows the link and the code, and notices when the owner has said yes", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  request.mockResolvedValueOnce(OUT).mockResolvedValueOnce(WAITING).mockResolvedValue(IN);
  render(<GrokPlan change={change} onModels={onModels} />);
  fireEvent.click(await screen.findByTestId("grok-sign-in"));
  expect((await screen.findByTestId("grok-code")).textContent).toContain("AB12-CD34");
  expect(request).toHaveBeenLastCalledWith("POST", "/v1/grok/login");
  fireEvent.click(screen.getByText("Open xAI"));
  expect(openOutside).toHaveBeenCalledWith(WAITING.login.url);
  await vi.advanceTimersByTimeAsync(2100);
  await waitFor(() => expect(screen.queryByTestId("grok-code")).toBeNull());
  expect(screen.getByTestId("grok-switch").textContent).toBe("Turn off");
  await waitFor(() => expect(onModels).toHaveBeenCalledTimes(1));
});

it("switches off, signs out, and says what went wrong", async () => {
  request.mockResolvedValue(IN);
  render(<GrokPlan change={change} onModels={onModels} />);
  fireEvent.click(await screen.findByTestId("grok-switch"));
  await waitFor(() => expect(change).toHaveBeenCalledWith({ grok_subscription: false }));
  await waitFor(() => expect((screen.getByText("Sign out") as HTMLButtonElement).disabled).toBe(false));
  request.mockRejectedValueOnce(new Error("no"));
  fireEvent.click(screen.getByText("Sign out"));
  await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("no"));
});

it("says how to install the command, and offers no sign-in without it", async () => {
  request.mockResolvedValue({ ...OUT, installed: false });
  render(<GrokPlan change={change} onModels={onModels} />);
  expect(await screen.findByText("curl x")).toBeTruthy();
  expect(screen.queryByTestId("grok-sign-in")).toBeNull();
});

it("opens xAI's own pages only", () => {
  expect(xaiLink("https://accounts.x.ai/device")).toBeTruthy();
  for (const url of ["https://x.ai.evil.com/", "http://x.ai/", "javascript:alert(1)", "https://notx.ai/", null])
    expect(xaiLink(url)).toBeNull();
  expect(onGrok("grok/grok-4.6")).toBe(true);
  expect(onGrok("openrouter/x-ai/grok-4.6")).toBe(false);
});
