// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SessionDetail } from "../lib/api";
import { ContextCard } from "./Transcript";

afterEach(cleanup);
beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const compression = { enabled: true, threshold: 0.5, min: 0.2, max: 0.9 };

function session(over: Partial<SessionDetail> = {}): SessionDetail {
  return {
    id: "s1",
    title: "t",
    context_window: 100_000,
    compact_at: 50_000,
    context_tokens: 30_000,
    ...over,
  } as SessionDetail;
}

/** A card whose meter is 240 px wide from x = 100. */
function card(props: Partial<React.ComponentProps<typeof ContextCard>> = {}) {
  const onThreshold = vi.fn(async () => {});
  render(
    <ContextCard
      session={session()}
      tokens={30_000}
      running={false}
      compacting={false}
      compression={compression}
      onThreshold={onThreshold}
      {...props}
    />,
  );
  const meter = screen.getByRole("slider");
  meter.getBoundingClientRect = () => ({ left: 100, width: 240, top: 0, height: 54, right: 340, bottom: 54, x: 100, y: 0, toJSON() {} });
  meter.setPointerCapture = () => {};
  return { meter, onThreshold };
}

const pointer = (_type: string, x: number, pointerType = "mouse") =>
  ({ clientX: x, pointerId: 1, pointerType, button: 0 }) as unknown as PointerEventInit;

describe("the meter as a slider", () => {
  it("is a named slider whose value a screen reader can read", () => {
    const { meter } = card();
    expect(meter.getAttribute("aria-label")).toBe("Compaction threshold");
    expect(meter.getAttribute("aria-valuemin")).toBe("20");
    expect(meter.getAttribute("aria-valuemax")).toBe("90");
    expect(meter.getAttribute("aria-valuenow")).toBe("50");
    expect(meter.getAttribute("aria-valuetext")).toBe("50 percent of the context window");
    expect(meter.tabIndex).toBe(0);
  });

  it("is only a picture without the setting (an older daemon) or a way to save it", () => {
    cleanup();
    render(<ContextCard session={session()} tokens={30_000} running={false} compacting={false} compression={null} />);
    expect(screen.queryByRole("slider")).toBeNull();
    expect(screen.getByRole("img", { name: "Context 30% full" })).toBeTruthy();
    cleanup();
    render(<ContextCard session={session()} tokens={30_000} running={false} compacting={false} compression={compression} />);
    expect(screen.queryByRole("slider")).toBeNull();
  });
});

describe("a mouse", () => {
  it("moves the mark where it presses, shows the percentage and keeps it when let go", async () => {
    const { meter, onThreshold } = card();
    fireEvent.pointerDown(meter, pointer("down", 100 + 240 * 0.35));
    expect(meter.getAttribute("aria-valuenow")).toBe("35");
    expect(screen.getByTestId("compact-handle").textContent).toBe("35%");
    expect(meter.className).toContain("active");
    expect(screen.getByTestId("compact-at").textContent).toBe("compacts at 35%");
    expect(onThreshold).not.toHaveBeenCalled(); // nothing is saved while it is down
    fireEvent.pointerMove(meter, pointer("move", 100 + 240 * 0.41));
    expect(meter.getAttribute("aria-valuenow")).toBe("41");
    await act(async () => {
      fireEvent.pointerUp(meter, pointer("up", 100 + 240 * 0.41));
    });
    expect(onThreshold).toHaveBeenCalledTimes(1);
    expect(onThreshold).toHaveBeenCalledWith(0.41);
  });

  it("holds the mark within the bounds, also for a drag far outside the meter", async () => {
    const { meter, onThreshold } = card();
    fireEvent.pointerDown(meter, pointer("down", 150));
    fireEvent.pointerMove(meter, pointer("move", -4000));
    expect(meter.getAttribute("aria-valuenow")).toBe("20");
    fireEvent.pointerMove(meter, pointer("move", 9000));
    expect(meter.getAttribute("aria-valuenow")).toBe("90");
    await act(async () => {
      fireEvent.pointerUp(meter, pointer("up", 9000));
    });
    expect(onThreshold).toHaveBeenCalledWith(0.9);
  });

  it("saves nothing when the mark ends where it was", async () => {
    const { meter, onThreshold } = card();
    fireEvent.pointerDown(meter, pointer("down", 100 + 240 * 0.35));
    await act(async () => {
      fireEvent.pointerUp(meter, pointer("up", 100 + 240 * 0.5));
    });
    expect(onThreshold).not.toHaveBeenCalled();
    expect(meter.getAttribute("aria-valuenow")).toBe("50");
  });

  it("ignores the right button", () => {
    const { meter } = card();
    fireEvent.pointerDown(meter, { ...pointer("down", 150), button: 2 } as PointerEventInit);
    expect(meter.getAttribute("aria-valuenow")).toBe("50");
  });
});

describe("a finger", () => {
  it("moves nothing until it moves sideways, so a scroll that starts on the meter changes nothing", async () => {
    const { meter, onThreshold } = card();
    fireEvent.pointerDown(meter, pointer("down", 150, "touch"));
    expect(meter.getAttribute("aria-valuenow")).toBe("50");
    fireEvent.pointerCancel(meter, pointer("cancel", 150, "touch")); // the browser took it to scroll
    expect(onThreshold).not.toHaveBeenCalled();
    expect(meter.getAttribute("aria-valuenow")).toBe("50");
  });

  it("drags the mark with the percentage showing, and keeps it when lifted", async () => {
    const { meter, onThreshold } = card();
    fireEvent.pointerDown(meter, pointer("down", 150, "touch"));
    fireEvent.pointerMove(meter, pointer("move", 100 + 240 * 0.3, "touch"));
    expect(meter.getAttribute("aria-valuenow")).toBe("30");
    expect(meter.className).toContain("active");
    await act(async () => {
      fireEvent.pointerUp(meter, pointer("up", 100 + 240 * 0.3, "touch"));
    });
    expect(onThreshold).toHaveBeenCalledWith(0.3);
  });

  it("sets the mark with a tap", async () => {
    const { meter, onThreshold } = card();
    fireEvent.pointerDown(meter, pointer("down", 100 + 240 * 0.7, "touch"));
    await act(async () => {
      fireEvent.pointerUp(meter, pointer("up", 100 + 240 * 0.7, "touch"));
    });
    expect(onThreshold).toHaveBeenCalledWith(0.7);
  });
});

describe("the keyboard", () => {
  it("moves one point with an arrow, ten with Shift, and saves once when the keys pause", async () => {
    const { meter, onThreshold } = card();
    fireEvent.keyDown(meter, { key: "ArrowRight" });
    fireEvent.keyDown(meter, { key: "ArrowRight" });
    fireEvent.keyDown(meter, { key: "ArrowRight", shiftKey: true });
    expect(meter.getAttribute("aria-valuenow")).toBe("62");
    expect(screen.getByTestId("compact-handle").textContent).toBe("62%");
    expect(onThreshold).not.toHaveBeenCalled();
    await act(async () => {
      vi.advanceTimersByTime(400);
    });
    expect(onThreshold).toHaveBeenCalledTimes(1);
    expect(onThreshold).toHaveBeenCalledWith(0.62);
  });

  it("goes to the ends with Home and End, and stops there", async () => {
    const { meter, onThreshold } = card();
    fireEvent.keyDown(meter, { key: "Home" });
    expect(meter.getAttribute("aria-valuenow")).toBe("20");
    fireEvent.keyDown(meter, { key: "ArrowLeft" });
    expect(meter.getAttribute("aria-valuenow")).toBe("20");
    fireEvent.keyDown(meter, { key: "End" });
    expect(meter.getAttribute("aria-valuenow")).toBe("90");
    await act(async () => {
      vi.advanceTimersByTime(400);
    });
    expect(onThreshold).toHaveBeenCalledTimes(1);
    expect(onThreshold).toHaveBeenCalledWith(0.9);
  });

  it("keeps the level when focus leaves before the pause is over", async () => {
    const { meter, onThreshold } = card();
    fireEvent.keyDown(meter, { key: "PageDown" });
    fireEvent.blur(meter);
    await act(async () => {});
    expect(onThreshold).toHaveBeenCalledWith(0.4);
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });
    expect(onThreshold).toHaveBeenCalledTimes(1);
  });

  it("leaves other keys, and keys with a modifier, alone", () => {
    const { meter } = card();
    fireEvent.keyDown(meter, { key: "a" });
    fireEvent.keyDown(meter, { key: "ArrowRight", ctrlKey: true });
    expect(meter.getAttribute("aria-valuenow")).toBe("50");
  });
});

describe("a chat that is past the mark", () => {
  it("says so, and that nothing is compacted until the next message", () => {
    card({ session: session({ compact_due: true, compact_at: 20_000 }), tokens: 30_000 });
    const note = screen.getByTestId("over-the-mark");
    expect(note.textContent).toBe("Over the mark. This chat is compacted with your next message.");
    expect(note.getAttribute("role")).toBe("status");
  });
  it("says nothing when the daemon says the next message does not compact it", () => {
    card({ session: session({ compact_due: false, compact_at: 20_000 }), tokens: 30_000 });
    expect(screen.queryByTestId("over-the-mark")).toBeNull();
  });
  it("says it live while the mark is dragged below what the chat uses", () => {
    const { meter } = card({ session: session({ compact_due: false }), tokens: 30_000 });
    expect(screen.queryByTestId("over-the-mark")).toBeNull();
    fireEvent.pointerDown(meter, pointer("down", 100 + 240 * 0.25));
    expect(screen.getByTestId("over-the-mark")).toBeTruthy();
    fireEvent.pointerMove(meter, pointer("move", 100 + 240 * 0.45));
    expect(screen.queryByTestId("over-the-mark")).toBeNull();
  });
  it("says another thing while a turn runs, and nothing while it is being compacted", () => {
    card({ session: session({ compact_due: true, compact_at: 20_000 }), running: true });
    expect(screen.getByTestId("over-the-mark").textContent).toContain("next step");
    cleanup();
    card({ session: session({ compact_due: true, compact_at: 20_000 }), compacting: true });
    expect(screen.queryByTestId("over-the-mark")).toBeNull();
  });
  it("says compaction is off instead, when it is", () => {
    card({ compression: { ...compression, enabled: false }, session: session({ compact_at: 20_000 }) });
    expect(screen.getByTestId("compaction-off").textContent).toBe("Compaction is off in the config.");
    expect(screen.queryByTestId("over-the-mark")).toBeNull();
  });
});

describe("the Compact button", () => {
  it("shows a spinner and cannot be pressed while its chat is being compacted", () => {
    card({ compacting: true, onCompact: () => {} });
    const button = screen.getByTestId("compact") as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(button.textContent).toContain("Compacting");
    expect(button.getAttribute("aria-busy")).toBe("true");
  });
  it("is plain in a chat that is not", () => {
    card({ onCompact: () => {} });
    const button = screen.getByTestId("compact") as HTMLButtonElement;
    expect(button.disabled).toBe(false);
    expect(button.textContent).toContain("Compact now");
  });
});
