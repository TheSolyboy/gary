/**
 * Who talks in voice mode and what they may do (API 28): the voice model when Settings > Voice
 * has one, else the chat's own, and whether a spoken turn may only read. A Gary below API 28
 * knows neither: a spoken turn is a typed turn on the chat's model. Since API 29 no model chosen
 * means a fast one of the chat's provider (`fast`, at low effort), and "chat" the chat's own.
 */

import { VOICE_MODEL_API, VOICE_THREE_API, type VoiceSettings } from "./api";
import { modelLabel } from "./strings";
import type { ChildRow, Transcript } from "./transcript";

export interface Who {
  /** The model that answers a spoken turn: provider/model. */
  model: string;
  /** It is the voice model, not the chat's. */
  own: boolean;
  /** The voice effort, or null when the chat's effort is used. */
  effort: string | null;
  /** A spoken turn may only read; anything else goes to a subagent on the chat's model. */
  readOnly: boolean;
  /** This Gary has the settings at all (API 28). */
  known: boolean;
  /** What Settings > Voice says (API 29): a fast model by itself, the chat's own, or one picked. */
  choice: "auto" | "chat" | "set";
}

/** The `model` value that means "Same as the chat" (API 29; before it, ""). */
export const SAME_AS_CHAT = "chat";
/** The effort a fast model chosen by itself talks at when none is set. */
export const AUTO_EFFORT = "low";

export function whoTalks(settings: VoiceSettings | null | undefined, api: number, chatModel: string): Who {
  if (api < VOICE_MODEL_API || !settings || !("read_only" in settings)) {
    return { model: chatModel, own: false, effort: null, readOnly: false, known: false, choice: "chat" };
  }
  // on unless the setting says it is off
  const readOnly = settings.read_only !== false;
  const set = settings.model || "";
  const chosenEffort = settings.effort || null;
  if (api >= VOICE_THREE_API && (set === "" || set === SAME_AS_CHAT)) {
    const fast = set === "" ? settings.fast?.[chatModel.split("/")[0]] : undefined;
    if (fast) {
      return { model: fast, own: fast !== chatModel, effort: chosenEffort ?? AUTO_EFFORT, readOnly, known: true, choice: "auto" };
    }
    return { model: chatModel, own: false, effort: chosenEffort, readOnly, known: true, choice: set === "" ? "auto" : "chat" };
  }
  return {
    model: set || chatModel,
    own: Boolean(set),
    effort: chosenEffort,
    readOnly,
    known: true,
    choice: set ? "set" : "chat",
  };
}

/** The choices before the models in a voice model picker (API 29). `fast`: what Automatic picks
 * for this chat, when it is known. */
export function voiceModelChoices(fast?: string): { value: string; label: string; hint?: string; testId: string }[] {
  return [
    {
      value: "",
      label: "Automatic",
      hint: fast ? `a fast model, ${modelLabel(fast)} here` : "a fast model of the chat's provider",
      testId: "voice-model-auto",
    },
    { value: SAME_AS_CHAT, label: "Same as the chat", hint: "the chat's model and effort", testId: "voice-model-chat" },
  ];
}

/** "Haiku 5.5, low effort", or "Opus 5.5" when the chat's own is used. */
export function whoLine(who: Who): string {
  const name = who.model ? modelLabel(who.model) : "Gary";
  return who.own && who.effort ? `${name}, ${who.effort} effort` : name;
}

/** The subagents that work now: the voice panel names them and what they do. */
export function workingChildren(t: Transcript): ChildRow[] {
  const out: ChildRow[] = [];
  for (const item of t.items) {
    if (item.kind !== "tools") continue;
    for (const row of item.tools) {
      for (const child of row.children ?? []) if (child.state === "queued" || child.state === "running") out.push(child);
    }
  }
  return out;
}

/** What one subagent is told to do, as one short line (a goal can be a paragraph). */
export function goalLine(goal: string, max = 90): string {
  const one = goal.replace(/\s+/g, " ").trim();
  return one.length > max ? `${one.slice(0, max - 1).trimEnd()}…` : one;
}

/** An approval that waits, the voice model's own or a subagent's: what the voice panel shows. */
export interface WaitingApproval {
  /** The id to answer through the chat's own session. */
  id: string;
  name: string;
  summary: string;
  reason: string;
  /** Why the trust check asked, when it did. */
  trustReason?: string;
  /** The subagent that asks, or null when it is the voice model's own call. */
  from: string | null;
}

/** The first approval that waits, a call of the turn's own before a subagent's. */
export function firstApproval(t: Transcript): WaitingApproval | null {
  let kidAsks: WaitingApproval | null = null;
  for (const item of t.items) {
    if (item.kind !== "tools") continue;
    for (const row of item.tools) {
      if (row.approval?.state === "pending") {
        return {
          id: row.id,
          name: row.name,
          summary: row.summary,
          reason: row.approval.reason,
          trustReason: row.approval.trustReason,
          from: null,
        };
      }
      for (const kid of row.children ?? []) {
        if (!kidAsks && kid.approval?.state === "pending") {
          kidAsks = { id: kid.approval.id, name: kid.approval.name, summary: kid.approval.summary, reason: kid.approval.reason, from: kid.name };
        }
      }
    }
  }
  return kidAsks;
}
