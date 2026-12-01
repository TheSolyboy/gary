// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { GaryBlock, LiveQuiff, type TurnQuiffState } from "./Transcript";
import { avatarElement, liveQuiff } from "./MemoryFlow";
import type { Item } from "../lib/transcript";

afterEach(cleanup);
// jsdom has no canvas: Quiff draws nothing, which is all these tests need
beforeAll(() => {
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext;
});

const q: TurnQuiffState = {
  state: "command",
  label: "command",
  running: true,
  seconds: 12,
  onShow: () => {},
  onEnd: () => {},
};
const text = (key: string, body: string): Item => ({ kind: "text", key, text: body }) as Item;

function chat(hidden: boolean) {
  return render(
    <div className="chat">
      <div data-testid="feed">
        <GaryBlock items={[text("a", "An older answer.")]} label="haiku" />
        <GaryBlock
          items={[text("b", "The newest answer.")]}
          label="now"
          live={<LiveQuiff q={q} hidden={hidden} status={<span data-testid="turn-label">running a command · 12s</span>} />}
        />
      </div>
    </div>,
  );
}

describe("the live Quiff in the transcript", () => {
  it("sits under the newest answer's content, whose portrait steps aside; older answers keep theirs", () => {
    const { container, getAllByTestId } = chat(false);
    const answers = container.querySelectorAll(".m.gary");
    const live = answers[1].querySelector('[data-testid="turn-quiff"]');
    expect(live).not.toBeNull();
    expect(live?.getAttribute("data-place")).toBe("transcript");
    // under the content: the last thing in the answer column
    const column = answers[1].querySelector(".gcol");
    expect(column?.lastElementChild?.contains(live as Node)).toBe(true);
    const portraits = getAllByTestId("answer-portrait");
    expect(portraits[0].classList.contains("tq-quiet")).toBe(false);
    expect(portraits[1].classList.contains("tq-quiet")).toBe(true);
    expect(container.querySelectorAll('[data-testid="turn-quiff"]').length).toBe(1);
  });

  it("is what memory's dots aim at, not the newest portrait", () => {
    chat(false);
    expect(liveQuiff()?.getAttribute("data-place")).toBe("transcript");
    expect(avatarElement()).toBe(liveQuiff());
  });

  it("is not counted while it waits hidden for a flight to land", () => {
    const { container } = chat(true);
    expect(container.querySelectorAll('[data-testid="turn-quiff"]').length).toBe(0);
    expect(container.querySelector(".tquiff.tq-hide")).not.toBeNull();
  });
});
