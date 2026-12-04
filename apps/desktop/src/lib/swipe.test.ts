// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, useRef, useState } from "react";
import { act, cleanup, render } from "@testing-library/react";
import { SWIPE_MIN, drawerProgress, swipeAxis, swipeBlocked, swipeResult, useDrawerSwipe } from "./swipe";

describe("swipeAxis", () => {
  it("waits inside the slop", () => {
    expect(swipeAxis(0, 0)).toBe("none");
    expect(swipeAxis(6, -7)).toBe("none");
  });
  it("calls a mostly sideways move x and a mostly vertical one y", () => {
    expect(swipeAxis(14, 3)).toBe("x");
    expect(swipeAxis(-14, 9)).toBe("x");
    expect(swipeAxis(4, 20)).toBe("y");
    expect(swipeAxis(12, -12)).toBe("y"); // a tie is a scroll
  });
});

describe("swipeResult", () => {
  it("opens on a right swipe of at least the minimum", () => {
    expect(swipeResult(SWIPE_MIN, 0, false)).toBe(true);
    expect(swipeResult(120, 30, false)).toBe(true);
    expect(swipeResult(SWIPE_MIN - 1, 0, false)).toBe(false);
  });
  it("shuts on a left swipe of at least the minimum", () => {
    expect(swipeResult(-SWIPE_MIN, 0, true)).toBe(false);
    expect(swipeResult(-30, 0, true)).toBe(true);
  });
  it("ignores swipes that went more down than across", () => {
    expect(swipeResult(80, 90, false)).toBe(false);
    expect(swipeResult(-80, -120, true)).toBe(true);
  });
  it("does nothing for the wrong direction", () => {
    expect(swipeResult(-200, 0, false)).toBe(false);
    expect(swipeResult(200, 0, true)).toBe(true);
  });
});

describe("drawerProgress", () => {
  it("follows the finger and stays within 0 and 1", () => {
    expect(drawerProgress(0, false, 300)).toBe(0);
    expect(drawerProgress(150, false, 300)).toBe(0.5);
    expect(drawerProgress(900, false, 300)).toBe(1);
    expect(drawerProgress(-60, false, 300)).toBe(0);
    expect(drawerProgress(-75, true, 300)).toBe(0.75);
    expect(drawerProgress(40, true, 300)).toBe(1);
    expect(drawerProgress(10, true, 0)).toBe(1);
  });
});

function sized(el: HTMLElement, scrollWidth: number, clientWidth: number) {
  Object.defineProperty(el, "scrollWidth", { configurable: true, value: scrollWidth });
  Object.defineProperty(el, "clientWidth", { configurable: true, value: clientWidth });
}

describe("swipeBlocked", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });
  it("leaves plain text to the swipe", () => {
    document.body.innerHTML = `<div id="root"><p><span id="t">hi</span></p></div>`;
    const root = document.getElementById("root")!;
    expect(swipeBlocked(document.getElementById("t"), root)).toBe(false);
    expect(swipeBlocked(null, root)).toBe(false);
  });
  it("blocks fields and opted-out elements", () => {
    document.body.innerHTML = `<div id="root"><textarea id="a"></textarea><input id="b"><div data-noswipe><i id="c"></i></div><div contenteditable="true"><b id="d"></b></div></div>`;
    const root = document.getElementById("root")!;
    for (const id of ["a", "b", "c", "d"]) expect(swipeBlocked(document.getElementById(id), root)).toBe(true);
  });
  it("blocks inside a block that scrolls sideways, not one that fits", () => {
    document.body.innerHTML = `<div id="root"><pre id="wide" style="overflow-x:auto"><code id="w">x</code></pre><pre id="fits" style="overflow-x:auto"><code id="f">x</code></pre><div id="clip" style="overflow-x:hidden"><i id="h"></i></div></div>`;
    const root = document.getElementById("root")!;
    sized(document.getElementById("wide")!, 900, 300);
    sized(document.getElementById("fits")!, 300, 300);
    sized(document.getElementById("clip")!, 900, 300);
    expect(swipeBlocked(document.getElementById("w"), root)).toBe(true);
    expect(swipeBlocked(document.getElementById("f"), root)).toBe(false);
    expect(swipeBlocked(document.getElementById("h"), root)).toBe(false);
  });
  it("does not look past the root", () => {
    document.body.innerHTML = `<div id="outer" style="overflow-x:auto"><div id="root"><i id="t"></i></div></div>`;
    sized(document.getElementById("outer")!, 900, 300);
    expect(swipeBlocked(document.getElementById("t"), document.getElementById("root")!)).toBe(false);
  });
});

describe("useDrawerSwipe", () => {
  let narrow = true;
  beforeEach(() => {
    narrow = true;
    window.matchMedia = vi.fn().mockImplementation(() => ({ matches: narrow })) as unknown as typeof window.matchMedia;
  });
  afterEach(cleanup);

  let opened: boolean[] = [];
  function Harness({ start = false }: { start?: boolean }) {
    const ref = useRef<HTMLDivElement>(null);
    const [open, setOpen] = useState(start);
    useDrawerSwipe(ref, open, (next) => {
      opened.push(next);
      setOpen(next);
    });
    return createElement(
      "div",
      { ref, "data-testid": "grid", "data-open": String(open) },
      createElement("aside", { className: "spane" }),
      createElement("p", { "data-testid": "text" }, "hello"),
      createElement("textarea", { "data-testid": "box" }),
    );
  }

  const touch = (el: Element, type: string, x: number, y: number) => {
    const event = new Event(type, { bubbles: true, cancelable: true }) as Event & { touches: unknown[] };
    Object.defineProperty(event, "touches", {
      value: type === "touchend" ? [] : [{ clientX: x, clientY: y }],
    });
    act(() => {
      el.dispatchEvent(event);
    });
    return event;
  };
  const swipe = (el: Element, points: [number, number][]) => {
    touch(el, "touchstart", ...points[0]);
    const moves = points.slice(1).map((p) => touch(el, "touchmove", ...p));
    touch(el, "touchend", 0, 0);
    return moves;
  };

  it("opens on a right swipe and shuts on a left one, following the finger", () => {
    opened = [];
    const { getByTestId } = render(createElement(Harness));
    const grid = getByTestId("grid");
    const text = getByTestId("text");
    touch(text, "touchstart", 40, 300);
    const move = touch(text, "touchmove", 140, 305);
    expect(move.defaultPrevented).toBe(true);
    expect(grid.classList.contains("drawer-drag")).toBe(true);
    expect(grid.style.getPropertyValue("--drawer-p")).not.toBe("");
    touch(text, "touchend", 0, 0);
    expect(grid.classList.contains("drawer-drag")).toBe(false);
    expect(grid.dataset.open).toBe("true");
    swipe(text, [
      [300, 300],
      [280, 302],
      [200, 310],
    ]);
    expect(grid.dataset.open).toBe("false");
    expect(opened).toEqual([true, false]);
  });

  it("leaves vertical scrolls, short swipes, fields and wide windows alone", () => {
    opened = [];
    const { getByTestId } = render(createElement(Harness));
    const text = getByTestId("text");
    const [scroll] = swipe(text, [
      [40, 300],
      [50, 380],
      [200, 390],
    ]);
    expect(scroll.defaultPrevented).toBe(false);
    swipe(text, [
      [40, 300],
      [70, 302],
    ]);
    swipe(getByTestId("box"), [
      [40, 300],
      [200, 300],
    ]);
    narrow = false;
    swipe(text, [
      [40, 300],
      [200, 300],
    ]);
    expect(opened).toEqual([]);
    expect(getByTestId("grid").dataset.open).toBe("false");
  });

  it("ignores a right swipe when the list is already open", () => {
    opened = [];
    const { getByTestId } = render(createElement(Harness, { start: true }));
    swipe(getByTestId("text"), [
      [40, 300],
      [200, 300],
    ]);
    expect(opened).toEqual([]);
  });
});
