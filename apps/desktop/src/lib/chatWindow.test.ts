// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { drawnBlocks, FIRST_ITEMS, firstHidden, MOST_ITEMS, useChatWindow } from "./chatWindow";
import type { Item } from "./transcript";

const text = (n: number): Item => ({ kind: "text", key: `t${n}`, text: `answer ${n}` });
const rows = (count: number) => Array.from({ length: count }, (_, n) => text(n));
const made = (n: number): Item => ({ kind: "made", key: `m${n}`, act: "done", session: "s", title: "S", agent: "", text: "" });

describe("what a chat draws when it is opened", () => {
  it("draws all of a short one and the end of a long one", () => {
    expect(firstHidden(rows(12))).toBe(0);
    expect(firstHidden(rows(1000))).toBe(1000 - FIRST_ITEMS);
  });

  it("goes back to a question or a subagent that still waits", () => {
    const items = rows(200);
    items[20] = { kind: "question", key: "q", id: "q", question: "?", choices: [], state: "pending" } as Item;
    expect(firstHidden(items)).toBe(20);
    items[20] = {
      kind: "tools",
      key: "d",
      tools: [{ id: "d", name: "delegate", summary: "", status: "ok", children: [{ id: "c", name: "c", goal: "", model: "", doing: "", state: "running" }] }],
    };
    expect(firstHidden(items)).toBe(20);
  });

  it("cuts inside a long answer, which keeps its key and all its rows", () => {
    const answer = rows(100);
    const blocks = [
      { key: "u1", user: "go", items: [] as Item[] },
      { key: "g-t0", items: answer },
      { key: "u2", user: "and?", items: [] as Item[] },
    ];
    const [first, last] = drawnBlocks(blocks, 71);
    expect([first.key, first.items.length, first.all.length, last.key]).toEqual(["g-t0", 30, 100, "u2"]);
    expect(drawnBlocks(blocks, 0).map((block) => block.key)).toEqual(["u1", "g-t0", "u2"]);
  });

  it("does not cut a run of session cards in two", () => {
    const answer = [text(0), made(1), made(2), made(3), text(4)];
    expect(drawnBlocks([{ key: "g", items: answer }], 3)[0].items.map((item) => item.key)).toEqual(["m1", "m2", "m3", "t4"]);
  });
});

describe("the top of an open chat", () => {
  const view = (stick: boolean) =>
    renderHook(({ items }) => useChatWindow(items, { current: null }, { current: stick }), { initialProps: { items: rows(5) } });

  it("is let go when a turn grows long under a reader at the bottom, and not otherwise", () => {
    const at = view(true);
    at.rerender({ items: rows(MOST_ITEMS) });
    expect(at.result.current.hidden).toBe(0);
    at.rerender({ items: rows(400) });
    expect(at.result.current.hidden).toBe(400 - FIRST_ITEMS);
    const up = view(false);
    up.rerender({ items: rows(400) });
    expect(up.result.current.hidden).toBe(0);
  });

  it("stays once older rows were asked for", () => {
    const stick = { current: true };
    const at = renderHook(({ items }) => useChatWindow(items, { current: null }, stick), { initialProps: { items: rows(5) } });
    at.rerender({ items: [] });
    at.rerender({ items: rows(500) });
    stick.current = false; // he scrolled up, and more was drawn
    act(() => at.result.current.earlier());
    const hidden = at.result.current.hidden;
    stick.current = true; // and went down again
    at.rerender({ items: rows(800) });
    expect(at.result.current.hidden).toBe(hidden);
  });
});
