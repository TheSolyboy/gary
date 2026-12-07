import { describe, expect, it } from "vitest";
import type { ComputerStep } from "./api";
import { addressToUrl, keyCombo, stepText, swipeScroll, tabInitial, tabLabel, toScreen } from "../screens/Computer";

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

  it("opens an address as it is and words as a search", () => {
    expect(addressToUrl("example.org")).toBe("https://example.org");
    expect(addressToUrl("finn.no/bap?q=gpu")).toBe("https://finn.no/bap?q=gpu");
    expect(addressToUrl("https://x.example/a")).toBe("https://x.example/a");
    expect(addressToUrl("about:blank")).toBe("about:blank");
    expect(addressToUrl("brukt rtx 3060")).toBe("https://duckduckgo.com/?q=brukt%20rtx%203060");
    expect(addressToUrl("  ")).toBe("");
  });

  it("names a tab by its title, else its address", () => {
    const t = (title: string, url: string) => ({ id: "1", title, url, active: false });
    expect(tabLabel(t("Finn", "https://finn.no/"))).toBe("Finn");
    expect(tabLabel(t("", "https://finn.no/"))).toBe("finn.no");
    expect(tabLabel(t("about:blank", "about:blank"))).toBe("New tab");
    expect(tabInitial(t("", "https://www.google.com/x"))).toBe("G");
    expect(tabInitial(t("", "about:blank"))).toBe("·");
  });

  it("sends named keys and shortcuts as keys, and leaves text and paste to input", () => {
    const k = (key: string, m: Partial<{ ctrlKey: boolean; metaKey: boolean; altKey: boolean; shiftKey: boolean }> = {}) =>
      keyCombo({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...m });
    expect(k("Enter")).toBe("enter");
    expect(k("Tab", { shiftKey: true })).toBe("shift+tab");
    expect(k("Backspace")).toBe("backspace");
    expect(k("a")).toBeNull();
    expect(k("A", { shiftKey: true })).toBeNull();
    expect(k("a", { metaKey: true })).toBe("ctrl+a"); // Cmd on a Mac is Ctrl there
    expect(k("z", { ctrlKey: true, shiftKey: true })).toBe("ctrl+shift+z");
    expect(k("v", { ctrlKey: true })).toBeNull();
    expect(k("Shift", { shiftKey: true })).toBeNull();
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
