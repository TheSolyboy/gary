// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { DRAIN_MS, HOLD_MS } from "../lib/pixel";
import { resetMotionForTests } from "../lib/motion";
import { HoldButton } from "./HoldButton";

beforeAll(() => {
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext;
});
beforeEach(() => {
  // timers, animation frames and performance.now all follow the fake clock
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

const pass = (ms: number) => act(() => void vi.advanceTimersByTime(ms));
const button = () => screen.getByTestId("approve");
const progress = () => Number(button().dataset.progress);

describe("HoldButton", () => {
  it("a click does not approve", () => {
    const done = vi.fn();
    render(<HoldButton onDone={done} testId="approve" />);
    fireEvent.pointerDown(button(), { button: 0 });
    pass(60);
    fireEvent.pointerUp(button());
    fireEvent.click(button(), { detail: 1 });
    pass(DRAIN_MS + 100);
    expect(done).not.toHaveBeenCalled();
    expect(progress()).toBe(0);
    expect(button().textContent).toBe("Hold to approve");
  });

  it("fills while held and approves when the bar is full", () => {
    const done = vi.fn();
    render(<HoldButton onDone={done} testId="approve" />);
    fireEvent.pointerDown(button(), { button: 0 });
    pass(HOLD_MS / 2);
    expect(progress()).toBeGreaterThan(0.4);
    expect(progress()).toBeLessThan(0.6);
    expect(done).not.toHaveBeenCalled();
    expect(button().querySelectorAll('.segs i[data-l="3"]').length).toBeGreaterThan(0);
    pass(HOLD_MS / 2 + 50);
    expect(done).toHaveBeenCalledTimes(1);
    expect(button().textContent).toBe("Approved");
    // letting go afterwards, or holding again, sends nothing more
    fireEvent.pointerUp(button());
    fireEvent.pointerDown(button(), { button: 0 });
    pass(HOLD_MS + 100);
    expect(done).toHaveBeenCalledTimes(1);
  });

  it("empties when let go early, and a new hold starts from there", () => {
    const done = vi.fn();
    render(<HoldButton onDone={done} testId="approve" />);
    fireEvent.pointerDown(button(), { button: 0 });
    pass(HOLD_MS * 0.8);
    fireEvent.pointerUp(button());
    pass(DRAIN_MS + 50);
    expect(progress()).toBe(0);
    expect(done).not.toHaveBeenCalled();
  });

  it("the keyboard holds too: Space or Enter, and a short press does nothing", () => {
    const done = vi.fn();
    render(<HoldButton onDone={done} testId="approve" />);
    fireEvent.keyDown(button(), { key: " " });
    pass(100);
    fireEvent.keyUp(button(), { key: " " });
    // the click a browser sends after Space
    fireEvent.click(button(), { detail: 0 });
    pass(DRAIN_MS + 50);
    expect(done).not.toHaveBeenCalled();
    pass(500);
    fireEvent.keyDown(button(), { key: "Enter" });
    // key repeat does not restart or speed up the hold
    fireEvent.keyDown(button(), { key: "Enter", repeat: true });
    pass(HOLD_MS + 50);
    expect(done).toHaveBeenCalledTimes(1);
  });

  it("losing focus lets go", () => {
    const done = vi.fn();
    render(<HoldButton onDone={done} testId="approve" />);
    fireEvent.keyDown(button(), { key: " " });
    pass(HOLD_MS / 2);
    fireEvent.blur(button());
    pass(HOLD_MS);
    expect(done).not.toHaveBeenCalled();
    expect(progress()).toBe(0);
  });

  it("a screen reader's activation (a click with no press before it) approves at once", () => {
    const done = vi.fn();
    render(<HoldButton onDone={done} testId="approve" />);
    pass(1000);
    fireEvent.click(button(), { detail: 0 });
    expect(done).toHaveBeenCalledTimes(1);
    expect(button().textContent).toBe("Approved");
  });

  it("with motion on, the answer follows the confirmation by a moment", () => {
    localStorage.setItem("gary.motion", "full");
    resetMotionForTests();
    const done = vi.fn();
    render(<HoldButton onDone={done} testId="approve" />);
    fireEvent.pointerDown(button(), { button: 0 });
    pass(HOLD_MS + 40);
    expect(button().textContent).toBe("Approved");
    pass(400);
    expect(done).toHaveBeenCalledTimes(1);
  });

  it("the right mouse button does not hold", () => {
    const done = vi.fn();
    render(<HoldButton onDone={done} testId="approve" />);
    fireEvent.pointerDown(button(), { button: 2 });
    pass(HOLD_MS + 100);
    expect(done).not.toHaveBeenCalled();
  });
});
