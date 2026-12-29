// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DownloadButton } from "../components/DownloadButton";
import type { GaryClient } from "./api";
import { attachmentJob, pour, type Job } from "./downloads";

const tauri = vi.hoisted(() => ({ on: false, calls: [] as [string, unknown][], fail: "" }));
vi.mock("./settings", () => ({ isTauri: () => tauri.on }));
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (command: string, args: unknown) => {
    tauri.calls.push([command, args]);
    if (command === tauri.fail) throw "No space left on device";
    return command === "save_begin" ? 7 : command === "save_end" ? "/home/me/Downloads/a.bin" : undefined;
  },
}));

afterEach(() => {
  cleanup();
  tauri.on = false;
  tauri.fail = "";
  tauri.calls.length = 0;
});

/** A response whose body the test feeds by hand. */
function fed(headers: Record<string, string> = {}) {
  let body!: ReadableStreamDefaultController<Uint8Array>;
  const response = new Response(new ReadableStream<Uint8Array>({ start: (c) => void (body = c) }), { headers });
  return { response, push: (n: number) => body.enqueue(new Uint8Array(n)), end: () => body.close() };
}
const client = (response: Response) => ({ attachmentResponse: async () => response }) as unknown as GaryClient;
const run = (job: Job, signal = new AbortController().signal) => job(() => {}, signal);
const file = { id: "f", name: "a.bin", size: 3_000_000 };

describe("reading a download", () => {
  it("counts against the header, else the size it was given, else nothing", async () => {
    for (const [headers, size, total] of [[{ "content-length": "10" }, 99, 10], [{}, 10, 10], [{}, 0, 0]] as const) {
      const { response, push, end } = fed(headers);
      const seen: number[][] = [];
      const done = pour(response, size, (r, t) => seen.push([r, t]), new AbortController().signal, () => {});
      push(4);
      push(6);
      end();
      await done;
      expect(seen).toEqual([[0, total], [4, total], [10, total]]);
    }
  });

  it("is an error when it ends short of what was promised", async () => {
    const { response, push, end } = fed({ "content-length": "10" });
    const done = pour(response, 10, () => {}, new AbortController().signal, () => {});
    push(4);
    end();
    await expect(done).rejects.toThrow("broke off");
  });
});

describe("in the desktop app", () => {
  it("writes piece by piece and has the path only at the end", async () => {
    tauri.on = true;
    const { response, push, end } = fed();
    const done = run(attachmentJob({ client: client(response), sessionId: "s", file, url: null }));
    for (let i = 0; i < 30; i++) push(100_000);
    end();
    expect(await done).toEqual({ saved: "/home/me/Downloads/a.bin" });
    const chunks = tauri.calls.filter(([c]) => c === "save_chunk").map(([, a]) => (a as Uint8Array).length);
    expect(chunks.reduce((a, b) => a + b, 0)).toBe(3_000_000);
    expect(Math.max(...chunks)).toBeLessThan(1_200_000);
    expect(tauri.calls.map(([c]) => c).filter((c) => c !== "save_chunk")).toEqual(["save_begin", "save_end"]);
  });

  it("leaves nothing when it is cancelled, or when the disk refuses", async () => {
    tauri.on = true;
    const stop = new AbortController();
    const first = fed();
    const cancelled = run(attachmentJob({ client: client(first.response), sessionId: "s", file, url: null }), stop.signal);
    first.push(10);
    await waitFor(() => expect(tauri.calls[0]?.[0]).toBe("save_begin"));
    stop.abort();
    await expect(cancelled).rejects.toThrow();
    expect(tauri.calls.at(-1)).toEqual(["save_abort", { id: 7 }]);
    tauri.calls.length = 0;
    tauri.fail = "save_chunk";
    const second = fed();
    const refused = run(attachmentJob({ client: client(second.response), sessionId: "s", file, url: null }));
    second.push(10);
    second.end();
    await expect(refused).rejects.toThrow("No space left");
    expect(tauri.calls.at(-1)?.[0]).toBe("save_abort");
  });
});

describe("the button", () => {
  const button = () => screen.getByRole("button");

  it("starts once, shows how far, cancels on a press, and checks only when saved", async () => {
    let starts = 0;
    let progress!: (r: number, t: number) => void;
    let finish!: () => void;
    let signal!: AbortSignal;
    const job: Job = (p, s) => {
      starts++;
      progress = p;
      signal = s;
      return new Promise((resolve) => (finish = () => resolve({ saved: "" })));
    };
    render(<DownloadButton id="one" name="a.bin" job={job} />);
    fireEvent.click(button(), { detail: 1 });
    fireEvent.click(button(), { detail: 2 }); // a double click starts no second one and cancels nothing
    expect(starts).toBe(1);
    expect(screen.getByTestId("download-ring")).toBeTruthy();
    expect(document.querySelector(".dl-ring.turning")).toBeTruthy(); // size not known yet
    act(() => progress(25, 100));
    expect(button().getAttribute("aria-label")).toBe("Cancel download of a.bin 25 %");
    expect(screen.getByTestId("download-ring").getAttribute("stroke-dasharray")).toBe("25 100");
    fireEvent.click(button(), { detail: 1 });
    expect(signal.aborted).toBe(true);
    expect(button().getAttribute("aria-label")).toBe("Download a.bin");
    fireEvent.click(button(), { detail: 1 });
    expect(starts).toBe(2);
    expect(button().className).not.toContain("done");
    await act(async () => finish());
    expect(button().className).toContain("done");
    expect(screen.getByRole("status").textContent).toBe("a.bin saved");
    await waitFor(() => expect(button().className).not.toContain("done"), { timeout: 3000 });
  });

  it("goes back to the arrow when the save window is closed", async () => {
    render(<DownloadButton id="two" name="a.bin" job={async () => "cancelled"} />);
    await act(async () => void fireEvent.click(button()));
    expect(button().getAttribute("aria-label")).toBe("Download a.bin");
    expect(screen.queryByTestId("download-ring")).toBeNull();
  });

  it("says why it failed, and the same button tries again", async () => {
    let tries = 0;
    const job: Job = async () => {
      if (++tries === 1) throw new Error("Gary does not answer.");
      return { saved: "" };
    };
    render(<DownloadButton id="three" name="a.bin" job={job} />);
    await act(async () => void fireEvent.click(button()));
    expect(screen.getByRole("alert").textContent).toBe("Download failed: Gary does not answer. Press the button to try again.");
    await act(async () => void fireEvent.click(button()));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(button().className).toContain("done");
  });
});
