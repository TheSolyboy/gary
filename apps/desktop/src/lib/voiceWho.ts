/**
 * Who talks in voice mode and what they may do (API 28): the voice model when Settings > Voice
 * has one, else the chat's own, and whether a spoken turn may only read. A Gary below API 28
 * knows neither: a spoken turn is a typed turn on the chat's model.
 */

import { VOICE_MODEL_API, type VoiceSettings } from "./api";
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
}

export function whoTalks(settings: VoiceSettings | null | undefined, api: number, chatModel: string): Who {
  if (api < VOICE_MODEL_API || !settings || !("read_only" in settings)) {
    return { model: chatModel, own: false, effort: null, readOnly: false, known: false };
  }
  const own = settings.model || "";
  return {
    model: own || chatModel,
    own: Boolean(own),
    effort: settings.effort || null,
    // on unless the setting says it is off
    readOnly: settings.read_only !== false,
    known: true,
  };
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
