/**
 * The recall gate on Settings > Memory: the words and numbers the block shows. The gate itself
 * runs in gary serve (gary/memory/gate.py); this only turns its settings and answers into text.
 */

import type { GateAnswer, GateDecision, GateSettings } from "./api";

/** The threshold slider: scores below the threshold skip the memory search. */
export const GATE_MIN = 0.05;
export const GATE_MAX = 0.8;
export const GATE_STEP = 0.05;

export const GATE_PROVIDERS: { value: string; label: string }[] = [
  { value: "jev", label: "Jev" },
  { value: "laya", label: "Laya (local)" },
  { value: "custom", label: "Custom" },
];

/** The one line under the provider choice. */
export function providerNote(provider: string): string {
  if (provider === "laya") return "Measured worse than Jev on your messages, and needs ~5 GB RAM.";
  if (provider === "custom") return "Any server that answers Jev's /v1/systemone format.";
  return "Jev is a TypeSafe cloud service: each later message and the end of Gary's last answer are sent to it.";
}

/** The label of the key row. */
export function keyLabel(provider: string): string {
  return provider === "jev" ? "Jev key" : "API key";
}

/** The gate can't work until its key is set (Jev only; Laya and custom may run without). */
export function keyMissing(gate: GateSettings): boolean {
  return gate.key_needed && !gate.key_set;
}

/** A score as every row shows it. */
export function scoreText(score: number | null | undefined): string {
  return typeof score === "number" ? score.toFixed(2) : "–";
}

/** The slider's value for a threshold the config may hold outside the slider's range. */
export function sliderValue(threshold: number): number {
  const stepped = Math.round(threshold / GATE_STEP) * GATE_STEP;
  return Math.min(GATE_MAX, Math.max(GATE_MIN, Number(stepped.toFixed(2))));
}

/** What the test box says about one answer. */
export function verdict(answer: GateAnswer): { text: string; tone: "ok" | "idle" | "err" } {
  if (answer.decision === "skipped") return { text: `Would skip (${scoreText(answer.score)})`, tone: "idle" };
  if (answer.decision === "searched")
    return { text: `Would search memory (${scoreText(answer.score)})`, tone: "ok" };
  return { text: `No answer, would search as usual: ${answer.error ?? "unknown"}`, tone: "err" };
}

/** A decision's chip in the recent list. */
export function decisionChip(decision: GateDecision): { text: string; tone: "ok" | "idle" | "err" } {
  if (decision.decision === "skipped") return { text: "Skipped", tone: "idle" };
  if (decision.decision === "searched") return { text: "Searched", tone: "ok" };
  return { text: "Error", tone: "err" };
}
