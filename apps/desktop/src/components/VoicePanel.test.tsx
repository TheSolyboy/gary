// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { ChildRow } from "../lib/transcript";
import type { WaitingApproval, Who } from "../lib/voiceWho";
import { VoicePanel } from "./VoicePanel";

afterEach(cleanup);
beforeAll(() => {
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext;
  Element.prototype.scrollIntoView = vi.fn();
});

const CHAT = "claude/claude-opus-5-5";
const fast: Who = { model: "claude/claude-haiku-5-5", own: true, effort: "low", readOnly: true, known: true };
const kid: ChildRow = {
  id: "kid1",
  name: "tidy",
  goal: "delete /tmp/old and report",
  model: CHAT,
  doing: "terminal rm -rf /tmp/old",
  state: "running",
};

function panel(more: { who?: Who; helpers?: ChildRow[]; approval?: WaitingApproval | null } = {}) {
  const onAnswer = vi.fn();
  render(
    <VoicePanel
      approval={more.approval ?? null}
      onAnswer={onAnswer}
      onSettings={() => {}}
      usage={null}
      who={more.who ?? fast}
      helpers={more.helpers ?? []}
      chatModel={CHAT}
    />,
  );
  return { onAnswer };
}

describe("the voice panel says who talks", () => {
  it("names the voice model and that it may only read", () => {
    panel();
    expect(screen.getByTestId("voice-model").textContent).toBe("Haiku 5.5, low effort");
    expect(screen.getByTestId("voice-who").textContent).toContain("is talking");
    const mode = screen.getByTestId("voice-mode");
    expect(mode.textContent).toBe("Reads only");
    expect(mode.getAttribute("title")).toContain("subagent on Opus 5.5");
  });

  it("says when the chat's own model talks", () => {
    panel({ who: { model: CHAT, own: false, effort: null, readOnly: true, known: true } });
    expect(screen.getByTestId("voice-model").textContent).toBe("Opus 5.5");
    expect(screen.getByTestId("voice-who").textContent).toContain("the chat's own model");
  });

  it("says reading only is off", () => {
    panel({ who: { ...fast, readOnly: false } });
    expect(screen.getByTestId("voice-mode").textContent).toBe("May change things");
    expect(screen.getByTestId("voice-mode").getAttribute("data-read-only")).toBe("false");
  });

  it("on a Gary below API 28 shows the model and claims nothing about reading", () => {
    panel({ who: { model: CHAT, own: false, effort: null, readOnly: false, known: false } });
    expect(screen.getByTestId("voice-model").textContent).toBe("Opus 5.5");
    expect(screen.queryByTestId("voice-mode")).toBeNull();
  });

  it("shows nothing about a model when none is known", () => {
    panel({ who: { model: "", own: false, effort: null, readOnly: false, known: false } });
    expect(screen.queryByTestId("voice-who")).toBeNull();
  });
});

describe("the voice panel while a subagent works for it", () => {
  it("says so, on which model, what for and what it does now", () => {
    panel({ helpers: [kid] });
    const row = screen.getByTestId("voice-helper");
    expect(row.textContent).toContain("A subagent is working");
    expect(row.textContent).toContain("on Opus 5.5");
    expect(row.textContent).toContain("delete /tmp/old and report");
    expect(screen.getByTestId("voice-helper-doing").textContent).toBe("terminal rm -rf /tmp/old");
  });

  it("brings the transcript's own row for it into view", () => {
    const row = document.createElement("div");
    row.setAttribute("data-child", "kid1");
    row.scrollIntoView = vi.fn();
    document.body.append(row);
    panel({ helpers: [kid] });
    fireEvent.click(screen.getByTestId("voice-helper-show"));
    expect(row.scrollIntoView).toHaveBeenCalled();
    row.remove();
  });

  it("shows nothing when none works", () => {
    panel();
    expect(screen.queryByTestId("voice-helpers")).toBeNull();
  });
});

describe("an approval in the voice panel", () => {
  const own: WaitingApproval = { id: "c2", name: "terminal", summary: "git push", reason: "pushes", from: null };

  it("is the voice model's own call, answered by its id", () => {
    const { onAnswer } = panel({ approval: own });
    const card = screen.getByTestId("voice-approval");
    expect(card.textContent).toContain("Approve this command?");
    expect(card.textContent).toContain("git push");
    fireEvent.click(screen.getByTestId("voice-deny"));
    expect(onAnswer).toHaveBeenCalledWith("c2", false);
  });

  it("is a subagent's, and says whose", () => {
    const { onAnswer } = panel({
      approval: { id: "ap9", name: "terminal", summary: "rm -rf /tmp/old", reason: "deletes files", from: "tidy" },
    });
    expect(screen.getByTestId("voice-approval").textContent).toContain("Approve this command from tidy?");
    fireEvent.click(screen.getByTestId("voice-deny"));
    expect(onAnswer).toHaveBeenCalledWith("ap9", false);
  });
});
