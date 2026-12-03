/**
 * The shapes API 20 adds for review after build and next steps as buttons: the meta a stored
 * message carries, the two config sections, and a turn started by a tapped step.
 *
 * They live here rather than in api.ts because the iPhone app bundles api.ts into its memory
 * stage (apps/ios/Gary/Resources/memory-stage.html) and checks that file against its sources;
 * this phase leaves the iPhone app alone. When it is rebuilt, these can move into api.ts and
 * stepTurn can become a `step` argument of GaryClient.turn.
 */

import type { ConfigState, GaryClient, StoredMessage, WireEvent } from "./api";

/** One finding of a review round (review_finished, and stored). */
export interface ReviewFinding {
  severity: string;
  file: string;
  line: number;
  problem: string;
  fix: string;
}

/** A next step the model offered with the suggest tool, shown as a button. */
export interface NextStep {
  label: string;
  prompt: string;
  /** "quality_gate": the daemon sends its fixed gate prompt with `prompt` appended. */
  action: string;
}

/** `label`: a next-step button the owner tapped (the content holds its prompt). `auto:
 * "review"`: a review's automatic fix message, Gary's words and not the owner's. `reviews` and
 * `suggestions`: drawn after the message. */
export interface MessageMeta {
  label?: string;
  auto?: string;
  round?: number;
  findings?: number;
  reviews?: {
    round: number;
    verdict: string;
    findings: ReviewFinding[];
    error?: string;
    files?: string[];
    fixing?: boolean;
  }[];
  suggestions?: NextStep[];
}

export type MetaMessage = StoredMessage & { meta?: MessageMeta };

/** GET /v1/config with review after build and next steps (API 20; older Gary leaves them out). */
export type StepsConfigState = ConfigState & {
  review?: { enabled: boolean; max_rounds: number; model: string };
  suggestions?: { enabled: boolean };
};

type Raw = {
  send(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<Response>;
  events(response: Response): AsyncGenerator<WireEvent>;
};

/** Start a turn from a tapped step and read its events, like GaryClient.turn: the step's prompt
 * is the text, its label is what the chat shows, and its action is expanded by the daemon. */
export async function* stepTurn(
  client: GaryClient,
  id: string,
  step: NextStep,
  signal?: AbortSignal,
): AsyncGenerator<WireEvent> {
  // GaryClient's own request and stream reading, so auth, errors and SSE stay the same
  const raw = client as unknown as Raw;
  const body = { text: step.prompt, label: step.label, ...(step.action ? { action: step.action } : {}) };
  const response = await raw.send.call(client, "POST", `/v1/sessions/${encodeURIComponent(id)}/turns`, body, signal);
  yield* raw.events.call(client, response);
}
