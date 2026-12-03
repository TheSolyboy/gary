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

describe("the review card and the next-step buttons", () => {
  const review: Item = {
    kind: "review",
    key: "r",
    round: 1,
    verdict: "fix",
    files: ["calc.py"],
    findings: [
      { severity: "nit", file: "calc.py", line: 0, problem: "no docstring", fix: "" },
      { severity: "blocker", file: "calc.py", line: 3, problem: "add() subtracts", fix: "use +" },
    ],
    error: "",
    fixing: true,
  };
  const steps: Item = {
    kind: "steps",
    key: "s",
    steps: [{ label: "Run the quality gate", prompt: "calc", action: "quality_gate" }],
  };

  it("shows the verdict as a chip, blockers first with file:line, and no Quiff of its own", () => {
    const { getByTestId } = render(<GaryBlock items={[review]} label="haiku" />);
    const card = getByTestId("review-card");
    expect(getByTestId("review-verdict").textContent).toBe("fix");
    expect(getByTestId("review-verdict").className).toContain("chip run");
    const groups = [...card.querySelectorAll("[data-severity]")].map((g) => g.getAttribute("data-severity"));
    expect(groups).toEqual(["blocker", "nit"]);
    expect(card.querySelector(".review-at")?.textContent).toBe("calc.py:3");
    expect(card.textContent).toContain("Gary fixes the blocker and should findings now.");
    expect(card.querySelector("canvas")).toBeNull();
    expect(card.querySelector('[data-testid="review-open"]')).toBeNull();
  });

  it("says when the last round still found something to fix", () => {
    const { getByTestId } = render(<GaryBlock items={[{ ...review, round: 2, fixing: false } as Item]} label="haiku" />);
    expect(getByTestId("review-open").textContent).toBe("No review rounds left. These findings stay open.");
  });

  it("draws buttons only where a step can be sent, and a tap sends the step", () => {
    const sent: string[] = [];
    const { queryByTestId, rerender, getByTestId } = render(<GaryBlock items={[steps]} label="haiku" />);
    expect(queryByTestId("next-steps")).toBeNull();
    rerender(<GaryBlock items={[steps]} label="haiku" onStep={(step) => sent.push(step.label)} />);
    const button = getByTestId("next-step");
    expect(button.getAttribute("data-action")).toBe("quality_gate");
    button.click();
    expect(sent).toEqual(["Run the quality gate"]);
  });
});
