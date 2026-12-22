/**
 * The mark at the left of a chat's row (docs/design/orchestrator.md, "Finished, not seen yet"):
 * one state, the first that holds, the same in every list. Never by colour alone: each has a
 * label for a screen reader and a tooltip.
 */

import { isJobSession } from "./strings";

export type Mark = "waits" | "run" | "error" | "new" | "job" | "";

export interface Marked {
  title?: string;
  job?: string | null;
  running?: boolean;
  /** API 39. */
  waiting_on?: string | null;
  unread?: boolean;
  unread_error?: boolean;
}

/** `seen`: the chat is on screen in the window in front, so nothing in it is unseen (the list may
 * have been loaded before the daemon was told). */
export function markOf(session: Marked, seen = false): Mark {
  if (session.waiting_on) return "waits";
  if (session.running) return "run";
  if (session.unread && !seen) return session.unread_error ? "error" : "new";
  return isJobSession(session.title ?? "", session.job) ? "job" : "";
}

export function markLabel(mark: Mark, waitingOn?: string | null): string | undefined {
  if (mark === "waits") return waitingOn === "approval" ? "waits for your approval" : "waits for your answer";
  if (mark === "run") return "working";
  if (mark === "error") return "ended with an error, not seen yet";
  if (mark === "new") return "finished, not seen yet";
  return undefined;
}

/** Whether a row stands out as something to look at: its title is stronger. */
export const unseen = (mark: Mark) => mark === "new" || mark === "error";
