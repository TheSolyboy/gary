import { describe, expect, it, vi } from "vitest";
import {
  ago,
  bannerVisible,
  canSelfUpdate,
  firstLine,
  fraction,
  initialState,
  plainError,
  reduce,
  schedule,
  Updater,
  type Backend,
  type DownloadEvent,
  type PendingUpdate,
  type UpdateState,
} from "./updater";

function pending(version: string, run?: (on: (e: DownloadEvent) => void) => Promise<void>): PendingUpdate {
  return {
    version,
    body: `- Quiff learns a new trick\n\nmore words`,
    date: "2026-11-24T18:00:00Z",
    downloadAndInstall: run ?? (async () => undefined),
    close: vi.fn(async () => undefined),
  };
}

function backend(over: Partial<Backend> = {}): Backend {
  return {
    currentVersion: async () => "0.1.41",
    installKind: async () => "appimage",
    check: async () => null,
    relaunch: vi.fn(async () => undefined),
    openDownloadPage: vi.fn(async () => undefined),
    ...over,
  };
}

const found = (version: string, at = 1): UpdateState =>
  reduce(reduce(initialState, { type: "check" }), { type: "found", update: { version, note: "n" }, at });

describe("the update state machine", () => {
  it("no update: checking, then up to date with the time of the check", () => {
    const checking = reduce(initialState, { type: "check" });
    expect(checking.phase).toBe("checking");
    const done = reduce(checking, { type: "none", at: 42 });
    expect(done.phase).toBe("current");
    expect(done.lastCheck).toBe(42);
    expect(bannerVisible(done)).toBe(false);
  });

  it("update available shows the banner", () => {
    const state = found("0.1.42");
    expect(state.phase).toBe("available");
    expect(state.update?.version).toBe("0.1.42");
    expect(bannerVisible(state)).toBe(true);
  });

  it("later hides it for that version only", () => {
    const later = reduce(found("0.1.42"), { type: "later" });
    expect(bannerVisible(later)).toBe(false);
    expect(later.update?.version).toBe("0.1.42");
    // The same version found again by the 6-hourly check stays hidden...
    const again = reduce(reduce(later, { type: "check" }), {
      type: "found",
      update: { version: "0.1.42", note: "" },
      at: 2,
    });
    expect(bannerVisible(again)).toBe(false);
    // ...a newer one shows.
    const newer = reduce(reduce(again, { type: "check" }), {
      type: "found",
      update: { version: "0.1.43", note: "" },
      at: 3,
    });
    expect(bannerVisible(newer)).toBe(true);
  });

  it("an error in the check is kept in plain words, and keeps a known update", () => {
    const failed = reduce(reduce(initialState, { type: "check" }), {
      type: "check-failed",
      error: "Couldn't reach the update server",
      at: 7,
    });
    expect(failed.phase).toBe("error");
    expect(failed.failed).toBe("check");
    expect(failed.lastCheck).toBe(7);
    expect(bannerVisible(failed)).toBe(false);
    const known = reduce(reduce(found("0.1.42"), { type: "check" }), { type: "check-failed", error: "x", at: 8 });
    expect(known.phase).toBe("available");
    expect(known.error).toBe("x");
    expect(bannerVisible(known)).toBe(true);
  });

  it("progress counts chunks against the size, and a check never interrupts it", () => {
    let state = reduce(found("0.1.42"), { type: "download", total: null });
    expect(state.phase).toBe("downloading");
    expect(fraction(state.progress)).toBeNull();
    state = reduce(state, { type: "download", total: 1000 });
    state = reduce(state, { type: "chunk", bytes: 250 });
    state = reduce(state, { type: "chunk", bytes: 250 });
    expect(fraction(state.progress)).toBe(0.5);
    expect(reduce(state, { type: "check" })).toBe(state);
    expect(reduce(state, { type: "none", at: 1 })).toBe(state);
    expect(reduce(state, { type: "later" })).toBe(state);
    state = reduce(state, { type: "installing" });
    expect(state.phase).toBe("installing");
    expect(bannerVisible(state)).toBe(true);
  });

  it("a failed install stays on the banner with the reason", () => {
    const state = reduce(reduce(found("0.1.42"), { type: "download", total: 10 }), {
      type: "install-failed",
      error: "The update's signature didn't match Gary's key, so it was not installed.",
    });
    expect(state.phase).toBe("error");
    expect(state.failed).toBe("install");
    expect(bannerVisible(state)).toBe(true);
    // Later still puts it away.
    expect(bannerVisible(reduce(state, { type: "later" }))).toBe(false);
  });
});

describe("Updater against a backend", () => {
  it("finds an update, downloads with progress, installs and relaunches", async () => {
    const seen: string[] = [];
    const update = pending("0.1.42", async (on) => {
      on({ event: "Started", data: { contentLength: 300 } });
      on({ event: "Progress", data: { chunkLength: 100 } });
      on({ event: "Progress", data: { chunkLength: 200 } });
      on({ event: "Finished" });
    });
    const b = backend({ check: async () => update });
    const updater = new Updater(b, () => 5);
    updater.subscribe((s) => seen.push(`${s.phase}${s.progress ? `:${s.progress.got}/${s.progress.total}` : ""}`));
    await updater.check();
    expect(updater.state.update).toEqual({ version: "0.1.42", note: "Quiff learns a new trick", date: update.date });
    await updater.install();
    expect(b.relaunch).toHaveBeenCalledOnce();
    expect(seen).toEqual([
      "checking",
      "available",
      "downloading:0/null",
      "downloading:0/300",
      "downloading:100/300",
      "downloading:300/300",
      "installing:300/300",
      "installing:300/300",
      "restarting:300/300",
    ]);
  });

  it("no update", async () => {
    const updater = new Updater(backend(), () => 9);
    await updater.check();
    expect(updater.state.phase).toBe("current");
    expect(updater.state.lastCheck).toBe(9);
  });

  it("two checks at once ask the server once", async () => {
    let calls = 0;
    const updater = new Updater(backend({ check: async () => (calls++, null) }));
    await Promise.all([updater.check(), updater.check()]);
    expect(calls).toBe(1);
  });

  it("a thrown check and a thrown install become plain words", async () => {
    const offline = new Updater(
      backend({ check: async () => Promise.reject(new Error("error sending request for url (https://github.com/TheSolyboy/gary/releases/latest/download/latest.json)")) }),
    );
    await offline.check();
    expect(offline.state.error).toMatch(/Couldn't reach the update server/);

    const bad = new Updater(
      backend({ check: async () => pending("0.1.42", async () => Promise.reject(new Error("signature verification failed"))) }),
    );
    await bad.check();
    await bad.install();
    expect(bad.state.phase).toBe("error");
    expect(bad.state.error).toMatch(/signature/);
  });

  it("schedule checks soon after start and every six hours", () => {
    vi.useFakeTimers();
    const check = vi.fn(async () => undefined);
    const stop = schedule({ check });
    vi.advanceTimersByTime(3999);
    expect(check).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(check).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(6 * 3600 * 1000);
    expect(check).toHaveBeenCalledTimes(2);
    stop();
    vi.advanceTimersByTime(12 * 3600 * 1000);
    expect(check).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });
});

describe("words", () => {
  it("first line of the notes", () => {
    expect(firstLine("\n\n## Gary 0.1.42\n- more")).toBe("Gary 0.1.42");
    expect(firstLine("* fix: x")).toBe("fix: x");
    expect(firstLine(undefined)).toBe("");
    expect(firstLine("a".repeat(200)).length).toBe(140);
  });

  it("errors", () => {
    expect(plainError(new Error("operation timed out"))).toMatch(/took too long/);
    expect(plainError("Could not fetch a valid release JSON from the remote")).toMatch(/couldn't read/);
    expect(plainError(new Error("Permission denied (os error 13)"))).toMatch(/isn't allowed/);
    expect(plainError(new Error("boom"))).toBe("The update failed: boom");
  });

  it("which copies update themselves", () => {
    expect(canSelfUpdate("appimage")).toBe(true);
    expect(canSelfUpdate("windows")).toBe(true);
    expect(canSelfUpdate("macos")).toBe(true);
    expect(canSelfUpdate("linux-package")).toBe(false);
    expect(canSelfUpdate("windows-msi")).toBe(false);
    expect(canSelfUpdate("unknown")).toBe(false);
  });

  it("ago", () => {
    expect(ago(0, 10_000)).toBe("just now");
    expect(ago(0, 60_000)).toBe("1 minute ago");
    expect(ago(0, 3 * 3600_000)).toBe("3 hours ago");
  });
});
