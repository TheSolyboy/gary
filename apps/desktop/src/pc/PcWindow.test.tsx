// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { resetMotionForTests } from "../lib/motion";
import { PcWindow } from "./PcWindow";
import { howLabel, minutesLeft, type Question, type Shell, type View } from "./model";

beforeAll(() => {
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext;
});
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "requestAnimationFrame", "cancelAnimationFrame", "performance"] });
  localStorage.setItem("gary.motion", "reduced");
  resetMotionForTests();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  localStorage.clear();
  resetMotionForTests();
});

const VIEW: View = {
  link: { state: "online" },
  on: true,
  server: "http://gary.test",
  name: "desk",
  mode: "ask",
  rules: { folders: [{ path: "/code", write: false }], commands: ["git status"], remote_answers: false },
  questions: [],
  running: [],
  log: [],
  gary: "http://gary.test",
  system: "linux",
  computer: null,
  tray: true,
};
const QUESTION: Question = {
  id: "q1",
  tool: "pc_run",
  what: "npm test",
  folder: "/code",
  content: null,
  bytes: null,
  replaces: false,
  why: "the command is not on the list",
  chat: "Fix it",
  remember: { command: "npm test" },
  here: false,
  until: Math.floor(Date.now() / 1000) + 600,
};

function fake(view: Partial<View>) {
  const none = () => Promise.resolve();
  return {
    view: vi.fn(() => Promise.resolve({ ...VIEW, ...view })),
    pair: vi.fn(none),
    unpair: vi.fn(none),
    on: vi.fn(none),
    rules: vi.fn(none),
    mode: vi.fn(none),
    answer: vi.fn(none),
    stop: vi.fn(none),
    pickFolder: vi.fn(() => Promise.resolve<string | null>("/papers")),
    listen: vi.fn(() => Promise.resolve(() => {})),
  } satisfies Shell;
}

async function open(view: Partial<View> = {}) {
  const shell = fake(view);
  render(<PcWindow shell={shell} />);
  await settle();
  return shell;
}
const settle = () => act(async () => void (await vi.advanceTimersByTimeAsync(0)));
const pass = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

describe("the window of PC control", () => {
  it("allows only after a hold, and not in the first moment", async () => {
    const shell = await open({ questions: [QUESTION] });
    const allow = screen.getByTestId("allow");
    fireEvent.pointerDown(allow, { button: 0, pointerId: 1 });
    await pass(2000);
    fireEvent.pointerUp(allow, { pointerId: 1 });
    expect(shell.answer).not.toHaveBeenCalled();
    fireEvent.click(allow, { detail: 1 });
    expect(shell.answer).not.toHaveBeenCalled();
    fireEvent.pointerDown(allow, { button: 0, pointerId: 1 });
    await pass(2000);
    expect(shell.answer).toHaveBeenCalledWith("q1", true, false);
  });

  it("says no with one click, and never with always", async () => {
    const shell = await open({ questions: [QUESTION] });
    fireEvent.click(screen.getByText("Always allow this exact command"));
    fireEvent.click(screen.getByText("No"));
    expect(shell.answer).not.toHaveBeenCalled();
    await pass(1000);
    fireEvent.click(screen.getByText("No"));
    expect(shell.answer).toHaveBeenCalledWith("q1", false, false);
  });

  it("shows what Gary wrote as text", async () => {
    await open({ questions: [{ ...QUESTION, what: "<img src=x onerror=alert(1)>", chat: "<b>x</b>" }] });
    expect(document.querySelector("img, b")).toBeNull();
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeTruthy();
  });

  it("changes the rules", async () => {
    const shell = await open();
    fireEvent.click(screen.getByLabelText("write too"));
    expect(shell.rules).toHaveBeenLastCalledWith({ ...VIEW.rules, folders: [{ path: "/code", write: true }] });
    fireEvent.click(screen.getByText("Add a folder"));
    await settle();
    expect(shell.rules).toHaveBeenLastCalledWith({
      ...VIEW.rules,
      folders: [
        { path: "/code", write: false },
        { path: "/papers", write: false },
      ],
    });
    fireEvent.click(screen.getByRole("switch", { name: "Answers from your other apps" }));
    expect(shell.rules).toHaveBeenLastCalledWith({ ...VIEW.rules, remote_answers: true });
    fireEvent.click(screen.getByLabelText("Remove git status"));
    expect(shell.rules).toHaveBeenLastCalledWith({ ...VIEW.rules, commands: [] });
  });

  it("goes to Auto and back with one choice", async () => {
    const shell = await open();
    fireEvent.click(screen.getByRole("radio", { name: /^Auto/ }));
    expect(shell.mode).toHaveBeenLastCalledWith("auto");
    cleanup();
    const auto = await open({ mode: "auto" });
    expect((screen.getByRole("radio", { name: /^Auto/ }) as HTMLInputElement).checked).toBe(true);
    expect(screen.queryByTestId("skipped")).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: /^Ask/ }));
    expect(auto.mode).toHaveBeenLastCalledWith("ask");
  });

  it("skips permissions only after a warning and a hold", async () => {
    const shell = await open();
    const skip = () => screen.getByRole("radio", { name: /^Dangerously/ });
    fireEvent.click(skip());
    expect(screen.getByTestId("skip-warning")).toBeTruthy();
    fireEvent.click(screen.getByTestId("skip"), { detail: 1 });
    await pass(2000);
    expect(shell.mode).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Cancel"));
    expect(screen.queryByTestId("skip-warning")).toBeNull();
    fireEvent.click(skip());
    fireEvent.pointerDown(screen.getByTestId("skip"), { button: 0, pointerId: 1 });
    await pass(2000);
    expect(shell.mode).toHaveBeenCalledTimes(1);
    expect(shell.mode).toHaveBeenCalledWith("skip");
  });

  it("says so for as long as they are skipped", async () => {
    const shell = await open({ mode: "skip" });
    expect(screen.getByTestId("skipped").textContent).toContain("Permissions are skipped");
    expect(screen.queryByTestId("skip-warning")).toBeNull();
    fireEvent.click(screen.getByText("Go back to asking"));
    expect(shell.mode).toHaveBeenLastCalledWith("ask");
  });

  it("has no mode to choose before it is paired", async () => {
    await open({ link: { state: "unpaired" }, on: false });
    expect(screen.queryByTestId("mode")).toBeNull();
  });

  it("pairs with the Gary the app is connected to and shows the code", async () => {
    const shell = await open({ link: { state: "unpaired" }, on: false });
    expect(screen.getAllByText("http://gary.test")).toHaveLength(1);
    fireEvent.click(screen.getByText("Pair this PC"));
    expect(shell.pair).toHaveBeenCalledWith("Linux PC");
    cleanup();
    const named = await open({ link: { state: "unpaired" }, on: false, computer: "DESKTOP-1" });
    fireEvent.click(screen.getByText("Pair this PC"));
    expect(named.pair).toHaveBeenCalledWith("DESKTOP-1");
    cleanup();
    await open({ link: { state: "pairing", code: "012345" } });
    expect(screen.getByTestId("code").textContent).toBe("012 345");
  });

  it("shows an error from the shell", async () => {
    const shell = await open();
    shell.rules.mockRejectedValueOnce("Only a plain command can be on the list");
    fireEvent.click(screen.getByLabelText("Remove git status"));
    await settle();
    expect(screen.getByRole("alert").textContent).toContain("Only a plain command");
  });
});

describe("labels", () => {
  it("says how a call went", () => {
    const entry = { at: 0, chat: "", tool: "pc_run", what: "x", how: "list", failed: false };
    expect(howLabel(entry)).toBe("on the list");
    expect(howLabel({ ...entry, how: "yes", failed: true })).toBe("you said yes, failed");
    expect(howLabel({ ...entry, how: "no", failed: true })).toBe("you said no");
    expect(minutesLeft(130, 10_000)).toBe("2 min left");
    expect(minutesLeft(5, 10_000)).toBe("0 s left");
  });
});
