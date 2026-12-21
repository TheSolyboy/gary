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
