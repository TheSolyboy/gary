/** Small helpers for showing memories: labels, dates, Hindsight's annotated text. */

import type { Memory } from "./api";

const KINDS: Record<string, string> = {
  world: "world",
  experience: "experience",
  observation: "observation",
};

export function kindLabel(kind: string | null | undefined): string {
  return (kind && KINDS[kind]) || kind || "memory";
}

/** Observations are made by Hindsight from other memories and cannot be changed by hand. */
export function canChange(memory: Pick<Memory, "fact_type">): boolean {
  return memory.fact_type === "world" || memory.fact_type === "experience";
}

export function oneLine(text: string | null | undefined): string {
  return (text ?? "").replace(/\s+/g, " ").trim();
}

/** When a memory was said or happened: "23 Nov 2026", or "" when it has no date. */
export function memoryDate(
  memory: Pick<Memory, "date" | "mentioned_at" | "occurred_start">,
): string {
  const raw = memory.occurred_start || memory.mentioned_at || memory.date;
  if (!raw) return "";
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return raw.slice(0, 10);
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

/**
 * Hindsight writes what it extracted after the fact itself: "Ola keeps a bike. | When: every
 * April | Involving: Ola". The fact and the notes, apart.
 */
export function splitFact(text: string): {
  fact: string;
  notes: { label: string; value: string }[];
} {
  const parts = text.split(" | ");
  const fact = parts.shift() ?? "";
  const notes: { label: string; value: string }[] = [];
  const rest: string[] = [];
  for (const part of parts) {
    const match = /^([A-Z][A-Za-z ]{1,20}):\s*(.+)$/s.exec(part.trim());
    if (match) notes.push({ label: match[1], value: match[2].trim() });
    else rest.push(part);
  }
  return { fact: [fact, ...rest].join(" | ").trim(), notes };
}

/** "a, b,  c" -> ["a", "b", "c"], without empty names or doubles. */
export function parseEntities(raw: string): string[] {
  return [
    ...new Set(
      raw
        .split(",")
        .map((name) => name.trim())
        .filter(Boolean),
    ),
  ];
}

/** The session id in a "session:<id>" tag, the way Gary tags saved turns. */
export function sessionOfTags(tags: readonly string[]): string | null {
  const tag = tags.find((t) => t.startsWith("session:"));
  return tag ? tag.slice("session:".length) : null;
}

/** What changed between a memory and an edit of it, or null when nothing did. */
export function changesOf(
  memory: Pick<Memory, "text" | "fact_type" | "entities">,
  edit: { text: string; fact_type: string; entities: string },
): { text?: string; fact_type?: "world" | "experience"; entities?: string[] } | null {
  const out: { text?: string; fact_type?: "world" | "experience"; entities?: string[] } = {};
  const text = edit.text.trim();
  if (text && text !== memory.text.trim()) out.text = text;
  if (
    edit.fact_type !== memory.fact_type &&
    (edit.fact_type === "world" || edit.fact_type === "experience")
  ) {
    out.fact_type = edit.fact_type;
  }
  const entities = parseEntities(edit.entities);
  const before = memory.entities ?? [];
  if (entities.length !== before.length || entities.some((name, i) => name !== before[i])) {
    out.entities = entities;
  }
  return Object.keys(out).length ? out : null;
}
