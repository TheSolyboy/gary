// @vitest-environment jsdom
import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { GaryBlock, LiveQuiff, QuestionCard, stepAsk, type TurnQuiffState } from "./Transcript";
import { avatarElement, liveQuiff } from "./MemoryFlow";
import { waitingIn } from "./Guard";
import type { Item, Transcript } from "../lib/transcript";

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

describe("what a next step asks in Gary's card", () => {
  it("shows the message the step sends, not its label", () => {
    const ask = stepAsk({ label: "Explain this", prompt: "Push the fix to main.", action: "" });
    expect(ask.title).toBe("Send this message to Gary?");
    expect(ask.lines).toEqual(["Push the fix to main."]);
    expect(ask.hold).toBeFalsy();
  });

  it("says that the quality gate runs, and what goes with it", () => {
    const ask = stepAsk({ label: "Check it", prompt: "the parser change", action: "quality_gate" });
    expect(ask.title).toBe("Run the quality gate?");
    expect(ask.lines[0]).toBe("the parser change");
    expect(ask.lines[1]).toMatch(/tests, review, build, smoke test/);
    expect(stepAsk({ label: "Check", prompt: "", action: "quality_gate" }).lines[0]).toBe("(no extra words)");
  });
});

describe("Gary's question in the protected zone", () => {
  const question = { kind: "question", key: "k1", id: "q1", question: "Push it?", choices: ["Yes", "No"], state: "pending" } as Item;

  it("waits like an approval does, until it is answered", () => {
    const t = { items: [question] } as Transcript;
    expect(waitingIn(t).map((w) => w.kind)).toEqual(["question"]);
    const done = { items: [{ ...question, state: "answered", answer: "No" } as Item] } as Transcript;
    expect(waitingIn(done)).toEqual([]);
  });

  it("answers only where the control may answer, and says why when it may not", () => {
    const given: (string | null)[] = [];
    let why: string | null = "something covers the card";
    const { getAllByTestId, getByTestId, queryByTestId } = render(
      <QuestionCard item={question as Extract<Item, { kind: "question" }>} onQuestion={(_, answer) => given.push(answer)} accept={() => why} />,
    );
    fireEvent.click(getAllByTestId("question-choice")[0]);
    fireEvent.click(getByTestId("question-skip"));
    expect(given).toEqual([]);
    expect(getByTestId("question-refused").textContent).toBe("Not taken: something covers the card.");
    why = null;
    fireEvent.click(getAllByTestId("question-choice")[1]);
    fireEvent.click(getByTestId("question-skip"));
    expect(given).toEqual(["No", null]);
    expect(queryByTestId("question-refused")).toBeNull();
  });

  it("answers at once where there is no zone (no stylesheet)", () => {
    const given: (string | null)[] = [];
    const { getAllByTestId } = render(
      <QuestionCard item={question as Extract<Item, { kind: "question" }>} onQuestion={(_, answer) => given.push(answer)} />,
    );
    getAllByTestId("question-choice")[0].click();
    expect(given).toEqual(["Yes"]);
  });
});

describe("the header over an answer", () => {
  it("names the model that wrote it, and who went on when a second one did", () => {
    const { getByTestId, queryByTestId, rerender } = render(
      <GaryBlock items={[text("a", "Hei.")]} label="Haiku 5.5" by={null} />,
    );
    expect(getByTestId("answer-model").textContent).toBe("Haiku 5.5");
    expect(queryByTestId("answered-by")).toBeNull();
    rerender(<GaryBlock items={[text("a", "Hei.")]} label="Haiku 5.5" by="claude/claude-sonnet-5-5" />);
    expect(getByTestId("answered-by").textContent).toBe("answered by Sonnet 5.5");
  });

  it("keeps the fallback row's own note when the chat says nothing of who wrote it", () => {
    const fell = { kind: "fallback", key: "f", model: "a/b", fallback: "claude/claude-sonnet-5-5", reason: "529" } as Item;
    const { getByTestId } = render(<GaryBlock items={[fell, text("a", "Hei.")]} label="Opus 5.5" />);
    expect(getByTestId("answered-by").textContent).toBe("answered by Sonnet 5.5");
  });
});
