import { describe, expect, it } from "vitest";
import type { ComputerStep } from "./api";
import { stepText, swipeScroll, toScreen } from "../screens/Computer";

describe("the Computer screen", () => {
  it("maps a click on the shown picture to the computer's own screen", () => {
    expect(toScreen(320, 200, { width: 640, height: 400 }, [1280, 800])).toEqual([640, 400]);
    expect(toScreen(0, 0, { width: 0, height: 0 }, [1280, 800])).toEqual([0, 0]);
  });

  it("turns a swipe on the picture into a scroll on the real screen", () => {
    // a finger moving up 100 px on a picture half the real height scrolls down 200
    expect(swipeScroll(-100, 400, 800)).toBe(200);
    expect(swipeScroll(50, 400, 800)).toBe(-100);
    expect(swipeScroll(10, 0, 800)).toBe(-8000);
  });

  it("says each step in one line, never a value", () => {
    const step = (action: Record<string, unknown>): ComputerStep => ({
      id: 1,
      ts: 0,
      session_id: null,
      action,
      decision: "free",
      url: "",
      before: false,
      after: false,
    });
    expect(stepText(step({ action: "open", url: "https://x.example" }))).toBe("open https://x.example");
    expect(stepText(step({ action: "fill_card", item: "Visa" }))).toBe("fill card from 'Visa'");
    expect(stepText(step({ action: "type", chars: 12 }))).toBe("type 12 characters");
    expect(stepText(step({ action: "click", target: { name: "Pay 450 NOK" } }))).toBe("click Pay 450 NOK");
  });
});
