/**
 * Auto (docs/design/auto.md): a fast model answers each message of an Auto chat and hands the
 * ones it should not answer itself to the smart model. The pieces the screens share: whether a
 * daemon has it, the words the apps use, the slash commands, and the sums of the usage view.
 */

import { AUTO_API, type AutoModels, type AutoRoute, type AutoUsage } from "./api";
import { modelLabel } from "./strings";

/** What a model picker passes (and the daemon takes) for "Auto". */
export const AUTO = "auto";

/** Whether this daemon has Auto. Below that the apps show no trace of it. */
export function hasAuto(api: number | undefined): boolean {
  return (api ?? 1) >= AUTO_API;
}

/** Auto cannot be picked when there is no fast model to go with the smart one. */
export function autoReady(auto: AutoModels | undefined): boolean {
  return Boolean(auto?.fast);
}

/** The line under "Auto" in a picker: who answers, and who gets what is hard. */
export function autoLine(auto: AutoModels | undefined): string {
  if (!auto) return "";
  if (!auto.fast) return "No fast model found. Choose one in Settings > Auto.";
  return `${modelLabel(auto.fast)} answers, hands hard messages to ${modelLabel(auto.smart)}`;
}

/**
 * What Settings > Auto says about the mode. It may promise only what docs/evals.md ("Auto",
 * Verdict) measured: the fast model's own judgement, on Haiku 5.5 and Opus 5.5, in a set of 23
 * messages run once. Not "the smart model's quality on every hard message".
 */
export const AUTO_MEASURED =
  "The fast model answers, and hands what it judges hard to the smart model. In Gary's tests it handed " +
  "over 2 of 3 hard messages and none of the easy ones, and Auto's answers were right as often as the " +
  "smart model's. Use /smart, or the switch, when one matters.";

/** What the test was, so nobody reads the line above as more than it is. */
export const AUTO_MEASURED_ON =
  "Measured with Haiku 5.5 as the fast model and Opus 5.5 as the smart one, on 23 messages run once. " +
  "Other models are not measured.";

/** The line in the transcript where the fast model gave a message to the smart one. */
export function handoverText(smart: string, reason: string, done = true): string {
  const who = smart ? modelLabel(smart) : "the smart model";
  const why = reason.trim();
  if (!done) return `Handing over to ${who}${why ? `: ${why}` : ""}`;
  return `Handed to ${who}${why ? `: ${why}` : ""}`;
}

/** Why a turn went straight to the smart model without the fast one being asked (`auto` event
 * `reason`); the owner's own overrule and "ask again" have their own marks. */
export function routedText(reason: string, smart: string): string {
  const who = smart ? modelLabel(smart) : "the smart model";
  if (reason === "long") return `Sent straight to ${who}: the chat is too long for the fast model.`;
  if (reason === "media") return `Sent straight to ${who}: the fast model cannot read the picture or PDF.`;
  return "";
}

/** The small mark on a message the owner overruled ("to Opus 5.5", "kept fast"). */
export function routeMark(route: string | undefined, smart: string): string {
  if (route === "smart") return smart ? `to ${modelLabel(smart)}` : "to the smart model";
  if (route === "fast") return "kept fast";
  return "";
}

/** The label of the button under a fast answer, and what the daemon stores it as. */
export const ASK_SMART = "Ask the smart model instead";

/** The composer's switch for one message. Back to Auto after sending. */
export type Pick = "auto" | AutoRoute;
export const PICKS: { value: "auto" | "smart" | "fast"; label: string; hint: string }[] = [
  { value: "auto", label: "Auto", hint: "The fast model decides" },
  { value: "smart", label: "Smart", hint: "The smart model answers this message" },
  { value: "fast", label: "Fast", hint: "The fast model answers this message itself" },
];

/**
 * "/smart message", "/fast message" and a bare "/smart" at the start of what was typed, as the
 * daemon reads them. A bare "/smart" asks the smart model about the last message (route
 * "again"); a bare "/fast" is left to the daemon, which says what to write. Null: not one.
 */
export function slashRoute(raw: string): { route: AutoRoute; text: string } | null {
  const match = /^\/(smart|fast)(?:\s+([\s\S]*))?$/i.exec(raw.trim());
  if (!match) return null;
  const word = match[1].toLowerCase();
  const text = (match[2] ?? "").trim();
  if (word === "smart") return text ? { route: "smart", text } : { route: "again", text: "" };
  return text ? { route: "fast", text } : null;
}

/** The commands the "/" menu adds in an Auto chat. */
export const AUTO_COMMANDS = [
  { name: "smart", about: "The smart model answers this message", kind: "command" as const },
  { name: "fast", about: "The fast model answers this message itself", kind: "command" as const },
];

/**
 * A fast answer: the last model that wrote in the answer is not the chat's own model, which in an
 * Auto chat is the smart one. An answer with no model noted (a chat from before API 30) is the
 * smart model's. `writers` are the models that wrote its items, in order.
 */
export function fastAnswered(writers: string[], chat: string): boolean {
  const last = writers[writers.length - 1];
  return Boolean(last && chat && last !== chat);
}

/** "fast" or "smart", for the chip beside the model that wrote an answer in an Auto chat. */
export function roleOf(writer: string | null, chat: string): "fast" | "smart" | null {
  if (!writer || !chat) return null;
  return writer === chat ? "smart" : "fast";
}

// --- the usage view ----------------------------------------------------------------------------

/** What an AutoTokens adds up to: everything the model was sent and wrote, cache reads apart. */
export function tokenTotal(t: {
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
}): number {
  return t.input_tokens + t.output_tokens + t.cache_read_tokens + t.cache_write_tokens;
}

export interface AutoSplit {
  turns: number;
  /** Messages the fast model answered itself, the smart model never saw: what Auto saved. */
  fast: number;
  handed: number;
  smart: number;
  /** The share of messages the fast model answered alone, 0 to 1. */
  share: number;
  fastTokens: number;
  smartTokens: number;
  /** The fast model's tokens in turns that went to the smart model anyway: what deciding cost. */
  decidingTokens: number;
  medianMs: AutoUsage["median_ms"];
}

/** The numbers the Usage screen draws, from the daemon's `auto` for one window. */
export function autoSplit(usage: AutoUsage): AutoSplit {
  const fast = usage.routes.fast ?? 0;
  const handed = usage.routes.handed ?? 0;
  const smart = usage.routes.smart ?? 0;
  const turns = usage.turns || fast + handed + smart;
  return {
    turns,
    fast,
    handed,
    smart,
    share: turns ? fast / turns : 0,
    fastTokens: tokenTotal(usage.fast),
    smartTokens: tokenTotal(usage.smart),
    decidingTokens: tokenTotal(usage.handover_cost),
    medianMs: usage.median_ms,
  };
}

/** Why turns started on the smart model, in words, biggest first. */
const WHY: Record<string, string> = {
  owner: "overruled by you",
  again: "asked again",
  long: "chat too long for the fast model",
  media: "picture or PDF",
  review: "review fix",
  error: "fast model failing",
};

export function reasonsText(reasons: Record<string, number>): string {
  return Object.entries(reasons)
    .filter(([why, n]) => n > 0 && why !== "auto")
    .sort((a, b) => b[1] - a[1])
    .map(([why, n]) => `${n} ${WHY[why] ?? why}`)
    .join(", ");
}
