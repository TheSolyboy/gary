// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from "vitest";
import type { SessionSummary } from "./api";
import { FORK_RUNNING, FORK_UNANSWERED, families, forkOffer, keepFolded, readFolded } from "./fork";
import { groupSessions } from "./strings";

const CHAT: SessionSummary = {
  id: "s1",
  profile: "default",
  title: "Backups",
  model: "fake/fake-1",
  cwd: "",
  created_at: 1,
  updated_at: 2,
  effort: null,
  running: false,
  answered: true,
};

describe("Fork in a chat's menu", () => {
  it("is offered for a chat Gary has answered in, and for a job's chat", () => {
    expect(forkOffer(CHAT, 35)).toEqual({ why: null });
    expect(forkOffer({ ...CHAT, kind: "job", job: "j1" }, 35)).toEqual({ why: null });
  });

  it("is disabled, with the reason, while a turn runs and before any answer", () => {
    expect(forkOffer({ ...CHAT, running: true }, 35)).toEqual({ why: FORK_RUNNING });
    expect(forkOffer({ ...CHAT, answered: false }, 35)).toEqual({ why: FORK_UNANSWERED });
    expect(forkOffer({ ...CHAT, running: true, answered: false }, 35)).toEqual({ why: FORK_RUNNING });
  });

  it("is not there for a session the daemon will not fork, nor on a daemon without forks", () => {
    expect(forkOffer({ ...CHAT, parent_id: "s0" }, 35)).toBeNull();
    expect(forkOffer({ ...CHAT, kind: "dream" }, 35)).toBeNull();
    expect(forkOffer(CHAT, 33)).toBeNull();
  });

  it("is offered against a daemon that does not say whether Gary has answered (34)", () => {
    const { answered: _, ...older } = CHAT;
    expect(forkOffer(older, 34)).toEqual({ why: null });
  });
});

describe("a chat with its forks", () => {
  const at = (id: string, updated_at: number, more: Partial<SessionSummary> = {}) => ({ ...CHAT, id, updated_at, created_at: updated_at, ...more });
  const shape = (list: SessionSummary[]) => families(list).map((f) => [f.head.id, ...f.forks.map((s) => s.id)]);

  it("has them under it, the oldest first, and stands where the newest of them would", () => {
    const list = [at("b", 90, { fork_of: "root" }), at("other", 50), at("a", 40, { fork_of: "root" }), at("root", 10)];
    expect(shape(list)).toEqual([["other"], ["root", "a", "b"]]);
    const now = new Date(2026, 11, 23, 12).getTime();
    const day = 86_400;
    const today = groupSessions(
      families([at("new", now / 1000 - 60, { fork_of: "old" }), at("mid", now / 1000 - day), at("old", now / 1000 - 9 * day)]),
      now,
    );
    expect(today.map((g) => [g.group, ...g.sessions.map((f) => f.head.id)])).toEqual([
      ["Today", "old"],
      ["Yesterday", "mid"],
    ]);
  });

  it("goes along when it is pinned; a fork pinned by itself, or without its original, stands alone", () => {
    expect(shape([at("root", 1, { pinned: true }), at("a", 2, { fork_of: "root" })])).toEqual([["root", "a"]]);
    expect(shape([at("a", 2, { fork_of: "root", pinned: true }), at("root", 1)])).toEqual([["a"], ["root"]]);
    expect(shape([at("a", 2, { fork_of: "gone" }), at("b", 1, { fork_of: null })])).toEqual([["a"], ["b"]]);
  });

  beforeEach(() => localStorage.clear());
  it("stays folded on this device", () => {
    expect(readFolded().size).toBe(0);
    keepFolded(new Set(["root"]));
    expect([...readFolded()]).toEqual(["root"]);
    localStorage.setItem("gary.forks.folded", "{broken");
    expect(readFolded().size).toBe(0);
  });
});
