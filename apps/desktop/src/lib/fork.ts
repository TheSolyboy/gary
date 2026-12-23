/** Forking a chat from its menu in the list of chats (docs/design/fork.md): the whole chat, from
 * its last answer, into a new chat (API 34; `answered` on a listed chat from API 35). */
import { FORK_API, type SessionSummary } from "./api";

/** Why Fork is there but cannot be pressed: a turn runs (the daemon answers 409), or there is no
 * answer to fork from yet. Shown under the item and as its tooltip. */
export const FORK_RUNNING = "A turn is running. Fork when it ends.";
export const FORK_UNANSWERED = "No answer to fork from yet.";

export type ForkOffer = { why: string | null };

/** What a chat's menu offers for Fork: nothing against a daemon without forks and for a session
 * the daemon will not fork (a subagent's or a dream's: 400), else the item, with the reason it is
 * disabled when it is. A daemon before 35 does not say `answered`: Fork is offered and the
 * daemon's own refusal is shown if there is nothing to fork from. */
export function forkOffer(session: SessionSummary, api: number): ForkOffer | null {
  if (api < FORK_API) return null;
  if (session.parent_id || (session.kind && session.kind !== "job")) return null;
  if (session.running) return { why: FORK_RUNNING };
  if (session.answered === false) return { why: FORK_UNANSWERED };
  return { why: null };
}

/** A chat and the forks made from it, which stand under it in the list (API 42). */
export interface Family<T> {
  head: T;
  /** The oldest first, so a row stays where it is while one works in them. */
  forks: T[];
  pinned: boolean;
  /** The newest in it: the family stands where that one would. */
  updated_at: number;
}

type Listed = Pick<SessionSummary, "id" | "updated_at"> &
  Partial<Pick<SessionSummary, "fork_of" | "pinned" | "created_at">>;

/** Chats with their forks under them. A fork stands by itself when its original is not in the
 * list, or when it was pinned and the original was not. */
export function families<T extends Listed>(sessions: T[]): Family<T>[] {
  const byId = new Map(sessions.map((s) => [s.id, s]));
  const headOf = (s: T) => {
    const head = s.fork_of && s.fork_of !== s.id ? byId.get(s.fork_of) : undefined;
    return head && !(s.pinned && !head.pinned) ? head : undefined;
  };
  const under = new Map<string, T[]>();
  for (const s of sessions) {
    const head = headOf(s);
    if (head) under.set(head.id, [...(under.get(head.id) ?? []), s]);
  }
  return sessions
    .filter((s) => !headOf(s))
    .map((head) => {
      const forks = (under.get(head.id) ?? []).sort((a, b) => (a.created_at ?? 0) - (b.created_at ?? 0));
      return {
        head,
        forks,
        pinned: Boolean(head.pinned),
        updated_at: Math.max(head.updated_at, ...forks.map((f) => f.updated_at)),
      };
    });
}

const FOLDED = "gary.forks.folded";

/** The chats whose forks are folded away, on this device. */
export function readFolded(): Set<string> {
  try {
    const kept = JSON.parse(localStorage.getItem(FOLDED) ?? "[]") as unknown;
    return new Set(Array.isArray(kept) ? kept.filter((id): id is string => typeof id === "string") : []);
  } catch {
    return new Set();
  }
}

export function keepFolded(folded: Set<string>): void {
  try {
    localStorage.setItem(FOLDED, JSON.stringify([...folded].slice(-200)));
  } catch {
    // private mode: open again next time
  }
}
