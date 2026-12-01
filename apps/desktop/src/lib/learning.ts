/** Words for the Learning screen: what a log entry did, what it changed, and whether it can be undone. */

import type { DreamRun, Lesson, LogEntry } from "./api";

const ACTIONS: Record<string, string> = {
  lesson_added: "Added lesson",
  lesson_changed: "Changed lesson",
  lesson_merged: "Merged lessons",
  lesson_retired: "Retired lesson",
  lesson_restored: "Brought back lesson",
  skill_created: "Created the skill",
  skill_patched: "Patched the skill",
  skill_file: "Wrote",
  memory_changed: "Changed memory",
  memory_merged: "Merged memories",
  memory_deleted: "Deleted memory",
  undo: "Undid entry",
};

export function entryTitle(entry: LogEntry): string {
  const verb = ACTIONS[entry.action] ?? entry.action.replace(/_/g, " ");
  return `${verb} ${entry.target}`.trim();
}

export const SOURCE_LABEL: Record<LogEntry["source"], string> = {
  live: "live",
  dreaming: "dream",
  you: "you",
};

type Side = { id?: number | string; text?: string | null; status?: string; state?: string };

export interface Change {
  before: string[];
  after: string[];
}

function lines(value: unknown, field: "status" | "state"): string[] {
  const items = Array.isArray(value)
    ? (value as Side[])
    : value && typeof value === "object" && Array.isArray((value as { items?: unknown }).items)
      ? ((value as { items: Side[] }).items)
      : [];
  return items.map((item) => {
    const mark = item[field] && item[field] !== "active" && item[field] !== "valid" ? ` (${item[field]})` : "";
    return `${item.text ?? ""}${mark}`;
  });
}

/** Lines that are in ``after`` and not in ``before``, and the other way round, for a file. */
export function fileChange(before: string | null, after: string | null): Change {
  const old = (before ?? "").split("\n");
  const now = (after ?? "").split("\n");
  const kept = new Set(old);
  const had = new Set(now);
  return {
    before: old.filter((line) => line.trim() && !had.has(line)).slice(0, 6),
    after: now.filter((line) => line.trim() && !kept.has(line)).slice(0, 6),
  };
}

/** Lessons before and after: a lesson whose text stayed the same shows once, with its new
 * status (retired, brought back), so only what changed is struck through. */
function lessonChange(before: unknown, after: unknown): Change {
  const old = new Map<unknown, Side>(((before as Side[] | null) ?? []).map((item) => [item.id, item]));
  const out: Change = { before: [], after: [] };
  for (const item of (after as Side[] | null) ?? []) {
    const was = old.get(item.id);
    const mark = item.status && item.status !== "active" ? ` (${item.status})` : "";
    if (was && was.text === item.text) {
      if (was.status !== item.status) out.after.push(`${item.text ?? ""}${mark}`);
      continue;
    }
    if (was) out.before.push(was.text ?? "");
    out.after.push(`${item.text ?? ""}${mark}`);
  }
  return out;
}

/** What an entry changed, as before and after lines (empty when there is nothing to show). */
export function entryChange(entry: LogEntry): Change {
  if (entry.action.startsWith("lesson_")) return lessonChange(entry.before, entry.after);
  if (entry.action.startsWith("memory_")) {
    return { before: lines(entry.before, "state"), after: lines(entry.after, "state") };
  }
  if (entry.action.startsWith("skill_")) {
    const content = (side: unknown) =>
      side && typeof side === "object" ? ((side as { content?: string | null }).content ?? null) : null;
    return fileChange(content(entry.before), content(entry.after));
  }
  return { before: [], after: [] };
}

export interface UndoState {
  can: boolean;
  label: string;
  note: string | null;
}

export function undoState(entry: LogEntry): UndoState {
  if (entry.undone_at) return { can: false, label: "Undone", note: null };
  if (entry.action === "undo") return { can: false, label: "", note: null };
  if (entry.undo === "no") return { can: false, label: "Cannot be undone", note: null };
  return {
    can: true,
    label: "Undo",
    note: entry.undo === "partial" ? (entry.undo_note ?? "Undo may not bring everything back.") : null,
  };
}

export function lessonMeta(lesson: Lesson): string {
  const used = `used ${lesson.times_used}`;
  const shown = `shown in ${lesson.times_shown} ${lesson.times_shown === 1 ? "session" : "sessions"}`;
  return `${used} · ${shown}`;
}

/** The rules that go into a new session's prompt, and how much of the cap they use. */
export function capLine(lessons: Lesson[], cap: { rules: number; chars: number }): string {
  const chosen = lessons.filter((lesson) => lesson.in_prompt);
  const chars = chosen.reduce((sum, lesson) => sum + lesson.text.length + 3, 0);
  return `${chosen.length} of ${cap.rules} rules, ${chars} of ${cap.chars} characters`;
}

export function dreamLine(dream: DreamRun, changes: number): string {
  switch (dream.status) {
    case "running":
      return `Dreaming now: reading ${dream.sessions} ${dream.sessions === 1 ? "session" : "sessions"}`;
    case "skipped":
      return "Nothing new to dream about";
    case "failed":
      return `Stopped early${dream.error ? `: ${dream.error}` : ""}`;
    default: {
      const read = `Read ${dream.sessions} ${dream.sessions === 1 ? "session" : "sessions"}`;
      const made = `${changes} ${changes === 1 ? "change" : "changes"}`;
      const budget = dream.status === "partial" ? " (stopped at its budget)" : "";
      return `${read}, ${made}${budget}`;
    }
  }
}

/** "03:30" as the person's clock shows it today. */
export function clockTime(timestamp: number): string {
  return new Date(timestamp * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
