import { describe, expect, it } from "vitest";
import type { SessionSummary } from "./api";
import { FORK_RUNNING, FORK_UNANSWERED, forkOffer } from "./fork";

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
