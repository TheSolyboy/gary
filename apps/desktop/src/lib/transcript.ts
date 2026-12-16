/**
 * The chat transcript as the app draws it, built from stored messages and from live turn events.
 * Pure functions, so the whole flow (stream, approval, interrupt, reconnect) can be tested
 * without a screen.
 */

import type {
  AttachmentRef,
  ContentBlock,
  MessageMeta,
  NextStep,
  ReviewFinding,
  StoredMessage,
  TodoItem,
  WireEvent,
} from "./api";
import { JOB_PREFIX, NOTE_PREFIX, RECALL_PREFIX, SUMMARY_PREFIX } from "./strings";
import type { ChildSession } from "./api";

export type ToolStatus = "running" | "waiting" | "ok" | "error" | "denied" | "stopped";
export type ApprovalState = "pending" | "sending" | "approved" | "denied";

export interface ToolRow {
  id: string;
  name: string;
  summary: string;
  status: ToolStatus;
  seconds?: number;
  preview?: string;
  /** Present while, and after, the tool waited for the user. `trustReason`: why the trust
   * check asked ("You didn't name this recipient"), when it was the check that asked. */
  approval?: { reason: string; state: ApprovalState; trustReason?: string };
  /** The trust check let this call run, because of these words of the owner's. */
  trust?: TrustNote;
  /** When the row started, by the app's clock, for the running timer. */
  startedAt?: number;
  /** A delegate call's subagents, live while they work. */
  children?: ChildRow[];
}

/** What the trust check decided for a call that ran (tool_finished.trust). */
export interface TrustNote {
  decision: string;
  quotes: { message_id: number; quote: string }[];
  ms: number;
}

export type ChildState = "queued" | "running" | "done" | "failed" | "timeout" | "stopped";

/** One subagent under its delegate call. */
export interface ChildRow {
  /** The child's own session. */
  id: string;
  name: string;
  goal: string;
  model: string;
  /** What it does now: its current tool call, or writing. */
  doing: string;
  state: ChildState | string;
  seconds?: number;
  startedAt?: number;
  error?: string;
  /** An approval the child waits for: it is answered through the parent's session. */
  approval?: { id: string; name: string; summary: string; reason: string; state: ApprovalState };
}

export type QuestionState = "pending" | "sending" | "answered" | "stopped";

export type Item =
  | {
      kind: "user";
      key: string;
      text: string;
      attachments?: AttachmentRef[];
      /** Auto (API 34): where the owner sent this message for once ("to Opus 5.5", "kept fast"). */
      route?: "smart" | "fast";
      /** Auto: "Ask the smart model instead" (`text` is its label): a small row, not his words. */
      again?: boolean;
    }
  /** Auto: the fast model gave the message to the smart one. `handing` until the daemon says it
   * is done. `smart` is "" when the transcript does not know which model took over. */
  | { kind: "handover"; key: string; smart: string; reason: string; state: "handing" | "done" }
  /** Auto: the turn went straight to the smart model, and why (the chat is too long for the fast
   * one, or the message has a picture or PDF it cannot read). Live only. */
  | { kind: "routed"; key: string; smart: string; reason: string }
  | { kind: "text"; key: string; text: string }
  | { kind: "tools"; key: string; tools: ToolRow[] }
  | { kind: "recall"; key: string; ms: number; results: number; outcome: string; score?: number | null }
  | { kind: "compacted"; key: string; before: number; after: number; summarized: boolean }
  | { kind: "summary"; key: string; text: string }
  /** Files the model sent to the chat (send_file): an image shows big. */
  | { kind: "sent"; key: string; files: AttachmentRef[] }
  | { kind: "notice"; key: string; tone: "error" | "muted"; text: string }
  /** A model request failed and is tried again: one row per turn, updated with each try. */
  | {
      kind: "retry";
      key: string;
      seconds: number;
      attempt: number;
      attempts: number;
      model: string;
      reason: string;
      /** The turn went on (or ended) after the last try. */
      done?: boolean;
    }
  /** The model kept failing, so a fallback model answers the rest of the turn. */
  | { kind: "fallback"; key: string; model: string; fallback: string; reason: string }
  /** Project instructions (AGENTS.md, CLAUDE.md) read into the session. */
  | { kind: "project"; key: string; files: string[]; where: string }
  /** The model's task list (the todo tool): one checklist per turn, updated in place. */
  | { kind: "todo"; key: string; items: TodoItem[] }
  /** A question the model asked (clarify), and the answer once there is one. */
  | {
      kind: "question";
      key: string;
      id: string;
      question: string;
      choices: string[];
      state: QuestionState;
      answer?: string;
    }
  /** A scheduled job ran in this chat (its Inbox chat): the run's line, and what the model was
   * given (the job's instructions, its script's output, the prompt) to open. */
  | { kind: "job"; key: string; line: string; detail: string }
  /** A background process ended, and Gary told the model. */
  | { kind: "process"; key: string; processId: string; text: string; exitCode: number | null; tail?: string }
  /** The model saved a skill (skill_manage). */
  | { kind: "skill"; key: string; name: string; action: string; file: string }
  /** The server needs a value the model must never see (a security code, the Vault's
   * passphrase). The value goes straight to the server; the transcript only says it was given. */
  | {
      kind: "secret";
      key: string;
      id: string;
      secret: string;
      prompt: string;
      item: string;
      origin: string;
      state: "pending" | "sending" | "entered" | "cancelled" | "timeout";
    }
  /** Gary's computer is in use in this turn: the chat shows its live view. */
  | { kind: "computer"; key: string; url: string; ownerControl: boolean }
  /** Review after build: a separate reviewer checked the code the turn changed. */
  | ReviewItem
  /** Next steps the model offered (suggest), as buttons under the last answer only. */
  | { kind: "steps"; key: string; steps: NextStep[] }
  /** The artifact tool made or changed an artifact: a card that opens it (create and update;
   * list and read stay tool rows). `writing` while the model writes the content. */
  | ArtifactItem;

export interface ArtifactItem {
  kind: "artifact";
  key: string;
  /** The tool call. */
  callId: string;
  action: "create" | "update" | "";
  status: "writing" | "running" | "ok" | "error";
  title: string;
  artifactKind: string;
  language: string;
  /** Known once it is made (an update knows it from the start). */
  id?: string;
  version?: number;
  excerpt?: string;
  error?: string;
}

/** One review round: `checking` while the reviewer works, then its verdict (pass, fix, or
 * error when the review itself failed; stopped when the turn was stopped). */
export interface ReviewItem {
  kind: "review";
  key: string;
  round: number;
  verdict: "checking" | "pass" | "fix" | "error" | "stopped" | string;
  files: string[];
  findings: ReviewFinding[];
  error: string;
  /** Gary runs an automatic turn now to fix the blocker and should findings. */
  fixing: boolean;
}

export const SEVERITIES = ["blocker", "should", "nit"] as const;

/** Findings by severity, blockers first; empty groups left out. */
export function findingGroups(findings: ReviewFinding[]): { severity: string; findings: ReviewFinding[] }[] {
  const known = new Set<string>(SEVERITIES);
  const order = [...SEVERITIES, ...new Set(findings.map((f) => f.severity).filter((s) => !known.has(s)))];
  return order
    .map((severity) => ({ severity, findings: findings.filter((f) => f.severity === severity) }))
    .filter((group) => group.findings.length);
}

/** Where a finding is: file:line, or the file, or nothing. */
export function findingPlace(finding: ReviewFinding): string {
  if (finding.file && finding.line) return `${finding.file}:${finding.line}`;
  return finding.file || "";
}

function findings(raw: unknown): ReviewFinding[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((f): f is Record<string, unknown> => !!f && typeof f === "object")
    .map((f) => ({
      severity: String(f.severity ?? "should"),
      file: String(f.file ?? ""),
      line: Number(f.line ?? 0) || 0,
      problem: String(f.problem ?? ""),
      fix: String(f.fix ?? ""),
    }))
    .filter((f) => f.problem);
}

function nextSteps(raw: unknown): NextStep[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((s): s is Record<string, unknown> => !!s && typeof s === "object")
    .map((s) => ({ label: String(s.label ?? ""), prompt: String(s.prompt ?? ""), action: String(s.action ?? "") }))
    .filter((s) => s.label && s.prompt)
    .slice(0, 3);
}

function reviewItem(t: Transcript, raw: Record<string, unknown>, verdict?: string): ReviewItem {
  return {
    kind: "review",
    key: key(t),
    round: Number(raw.round ?? 1) || 1,
    verdict: verdict ?? String(raw.verdict ?? "error"),
    files: Array.isArray(raw.files) ? raw.files.map(String) : [],
    findings: findings(raw.findings),
    error: String(raw.error ?? ""),
    fixing: Boolean(raw.fixing),
  };
}

/** What is drawn after a stored message: its review rounds, and on the last message the next
 * steps offered with it. */
function afterMessage(t: Transcript, meta: MessageMeta | undefined, last: boolean): void {
  if (!meta) return;
  for (const raw of Array.isArray(meta.reviews) ? meta.reviews : []) {
    if (raw && typeof raw === "object") t.items.push(reviewItem(t, raw as unknown as Record<string, unknown>));
  }
  const steps = last ? nextSteps(meta.suggestions) : [];
  if (steps.length) t.items.push({ kind: "steps", key: key(t), steps });
}

export const ARTIFACT_TOOL = "artifact";

/** The todo tool is drawn as its checklist, not as a tool row. */
export const TODO_TOOL = "todo";
/** The tool that puts a file from disk in the chat (gary/tools/send_file.py). */
export const SEND_FILE_TOOL = "send_file";

/** The files a send_file result carries: the attachment blocks inside its content. */
function sentFiles(content: unknown): AttachmentRef[] {
  if (!Array.isArray(content)) return [];
  return content.filter(
    (part): part is AttachmentRef =>
      !!part && typeof part === "object" && (part as { type?: string }).type === "attachment",
  );
}

/** And clarify as its question. */
export const CLARIFY_TOOL = "clarify";
export const DELEGATE_TOOL = "delegate";
/** Auto's tool: the fast model calls it to give a message to the smart one. Drawn as one line. */
export const HAND_OVER_TOOL = "hand_over";

/** The model's words for an answer, as the clarify tool hands it back. */
export function answerText(result: string): string {
  const match = /^The user answered: ([\s\S]*)$/.exec(result.trim());
  if (match) return match[1];
  return "left to Gary";
}

/** A note about a background process: its id and its first line. */
function processNote(text: string): { processId: string; text: string; exitCode: number | null } {
  const first = text.slice(NOTE_PREFIX.length).split("\n")[0].replace(/ Its last output:$/, "");
  const id = /Background process (\S+)/.exec(first)?.[1] ?? "";
  const code = /exit code (-?\d+)/.exec(first)?.[1];
  return { processId: id, text: first, exitCode: code === undefined ? null : Number(code) };
}

/** A user message that is only notes from Gary (the start of a notify turn). */
function noteTexts(text: string): string[] {
  return text
    .split(/\n\n(?=\[Gary note\] )/)
    .filter((part) => part.startsWith(NOTE_PREFIX))
    .map((part) => part.split("\n\nThis note comes from Gary")[0]);
}

function todoItems(raw: unknown): TodoItem[] | null {
  if (!Array.isArray(raw)) return null;
  const items: TodoItem[] = [];
  for (const entry of raw) {
    if (!entry || typeof entry !== "object") return null;
    const { content, status } = entry as Record<string, unknown>;
    if (typeof content !== "string" || !content.trim()) return null;
    items.push({ content, status: typeof status === "string" ? status : "pending" });
  }
  return items;
}

/** Put the newest task list in the turn's checklist, or start one at the end. */
function setTodos(t: Transcript, items: TodoItem[]): void {
  for (let i = t.items.length - 1; i >= 0; i--) {
    const item = t.items[i];
    if (item.kind === "user") break;
    if (item.kind === "todo") {
      item.items = items;
      return;
    }
  }
  t.items.push({ kind: "todo", key: key(t), items });
}

/** The model that answered a block when a fallback took over, or null. */
export function answeredBy(items: Item[]): string | null {
  let model: string | null = null;
  for (const item of items) if (item.kind === "fallback") model = item.fallback;
  return model;
}

/** What a model step writes: its words and its calls (the other items are Gary's own). */
const WRITTEN = new Set<Item["kind"]>(["text", "tools", "artifact", "question", "todo"]);

/** Note which model wrote the items from `from` on (API 30). Nothing is noted when the daemon
 * did not say, so the header then names the chat's model as it always did. */
function stamp(t: Transcript, from: number, model: string | null | undefined): void {
  if (!model) return;
  let next: Record<string, string> | null = null;
  for (let i = from; i < t.items.length; i++) {
    const item = t.items[i];
    if (!WRITTEN.has(item.kind) || t.models[item.key]) continue;
    next ??= { ...t.models };
    next[item.key] = model;
  }
  if (next) t.models = next;
}

/** The models that wrote the items of one answer, in order, each once. */
export function writers(t: Pick<Transcript, "models">, items: Item[]): string[] {
  const out: string[] = [];
  for (const item of items) {
    const model = t.models[item.key];
    if (model && !out.includes(model)) out.push(model);
  }
  return out;
}

/** The model that wrote last in an answer, or null when none is noted (Auto: fast or smart). */
export function lastWriter(t: Pick<Transcript, "models">, items: Item[]): string | null {
  const wrote = writers(t, items);
  return wrote[wrote.length - 1] ?? null;
}

/**
 * The words after "Gary" over an answer: the model that wrote it (the chat's own when the daemon
 * did not say), and while it streams "now", with the model first when it is not the chat's.
 */
export function answerLabel(
  writer: string | null,
  chat: string,
  live: boolean,
  name: (m: string) => string,
  /** Auto: the model is named while it writes too, since it may be either of two. */
  always = false,
): string {
  if (live) return writer && (writer !== chat || always) ? `${name(writer)} · now` : "now";
  const model = writer ?? chat;
  return model ? name(model) : "";
}

/**
 * What the header over an answer names: the model that wrote it (the chat's own when the daemon
 * did not say), and, when a second one wrote on, the last of them or the fallback the turn went
 * over to ("answered by"). Null for a model means "the chat's".
 */
export function answerModels(
  t: Pick<Transcript, "models">,
  items: Item[],
): { model: string | null; by: string | null } {
  const wrote = writers(t, items);
  const model = wrote[0] ?? null;
  const last = wrote.length > 1 ? wrote[wrote.length - 1] : null;
  const fell = answeredBy(items);
  return { model, by: last ?? (fell && fell !== model ? fell : null) };
}

/**
 * In an Auto chat an answer the fast model handed over is headed with the model that wrote its
 * words (the smart one), not "fast, answered by smart": its hand-over line says the rest.
 */
export function autoAnswerModels(
  t: Pick<Transcript, "models">,
  items: Item[],
  auto: boolean,
): { model: string | null; by: string | null } {
  if (auto && items.some((i) => i.kind === "handover" && i.state === "done")) {
    return { model: lastWriter(t, items), by: null };
  }
  return answerModels(t, items);
}

/** Done steps and all steps of a task list. */
export function todoProgress(items: TodoItem[]): { done: number; total: number } {
  return { done: items.filter((i) => i.status === "completed").length, total: items.length };
}

export interface Transcript {
  items: Item[];
  /** A turn is streaming into this transcript. */
  running: boolean;
  /** The number of the last event applied, for attaching again with /events?after=N. */
  seq: number;
  /** Tokens the last model request was sent: the context in use. */
  contextTokens: number | null;
  /** Tokens used by the requests seen live in this transcript. */
  turnTokens: number;
  nextKey: number;
  /** The model that wrote each text, tool call and question, by item key (API 30: from
   * `step_started` live and `meta.model` in history). */
  models: Record<string, string>;
  /** The model of the step that is running (step_started). */
  step: string | null;
  /** Auto (API 34): the fast and the smart model of the running turn (the `auto` event). */
  auto: { fast: string; smart: string } | null;
}

export function emptyTranscript(): Transcript {
  return {
    items: [],
    running: false,
    seq: 0,
    contextTokens: null,
    turnTokens: 0,
    nextKey: 0,
    models: {},
    step: null,
    auto: null,
  };
}

function key(t: Transcript): string {
  t.nextKey += 1;
  return `k${t.nextKey}`;
}

function blocks(content: StoredMessage["content"]): ContentBlock[] {
  return typeof content === "string" ? [{ type: "text", text: content }] : content;
}

function resultText(content: unknown): string {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    return content
      .map((part) => (part && typeof part === "object" && "text" in part ? String(part.text) : ""))
      .join("\n");
  }
  return "";
}

function preview(text: string): string {
  const line = text.split("\n").find((l) => l.trim()) ?? "";
  return line.replace(/^\s*\d+\t/, "").trim().slice(0, 160);
}

/** The transcript of a stored session. `children` are its subagents' sessions (from the
 * session detail), drawn under the delegate call that made them. */
export function fromMessages(messages: StoredMessage[], children: ChildSession[] = []): Transcript {
  const t = emptyTranscript();
  const rows = new Map<string, ToolRow>();
  const cards = new Map<string, ArtifactItem>();
  const questions = new Map<string, Extract<Item, { kind: "question" }>>();
  const handovers = new Map<string, Extract<Item, { kind: "handover" }>>();
  // the hand-overs that wait to learn which model took over: the next answer's
  let waiting: Extract<Item, { kind: "handover" }>[] = [];
  messages.forEach((message, index) => {
    const before = t.items.length;
    if (message.role === "assistant" && message.meta?.model && waiting.length) {
      for (const item of waiting) item.smart = message.meta.model;
      waiting = [];
    }
    fromMessage(message);
    if (message.role === "assistant") stamp(t, before, message.meta?.model);
    afterMessage(t, message.meta, index === messages.length - 1);
  });
  return t;

  function fromMessage(message: StoredMessage): void {
    const parts = blocks(message.content);
    if (message.role === "user" && parts[0]?.type === "text" && parts[0].text?.startsWith(JOB_PREFIX)) {
      // a job's run: one row, not words he wrote
      const texts = parts.filter((part) => part.type === "text" && part.text).map((part) => part.text ?? "");
      t.items.push({
        kind: "job",
        key: key(t),
        line: texts[0].slice(JOB_PREFIX.length).split("\n")[0],
        detail: texts.slice(1).join("\n\n"),
      });
      return;
    }
    if (message.role === "user") {
      const texts: string[] = [];
      const files: AttachmentRef[] = [];
      const after: Item[] = []; // what send_file put in the chat, drawn after its tool row
      let recalled: number | null = null;
      for (const part of parts) {
        if (part.type === "tool_result" && part.tool_use_id) {
          const row = rows.get(part.tool_use_id);
          const question = questions.get(part.tool_use_id);
          const card = cards.get(part.tool_use_id);
          const handed = handovers.get(part.tool_use_id);
          if (handed) {
            // a refused hand-over ("Not handed over: ...", the owner kept it fast) is no line
            const text = resultText(part.content);
            if (part.is_error || text.startsWith("Not handed over")) {
              t.items = t.items.filter((i) => i !== handed);
              waiting = waiting.filter((i) => i !== handed);
            }
          } else if (card) {
            finishCard(card, resultText(part.content), Boolean(part.is_error));
          } else if (row) {
            const text = resultText(part.content);
            row.status = part.is_error ? (/denied|refused/i.test(text) ? "denied" : "error") : "ok";
            row.preview = preview(text);
            if (row.name === SEND_FILE_TOOL && !part.is_error) {
              const sent = sentFiles(part.content);
              if (sent.length) after.push({ kind: "sent", key: key(t), files: sent });
            }
          } else if (question) {
            question.state = "answered";
            question.answer = answerText(resultText(part.content));
          }
        } else if (part.type === "text" && part.text?.startsWith(RECALL_PREFIX)) {
          // what recall added to the message: a recall row, not words the user wrote
          recalled = part.text.split("\n").filter((line) => line.startsWith("- ")).length;
        } else if (part.type === "text" && part.text?.startsWith(NOTE_PREFIX)) {
          for (const note of noteTexts(part.text)) t.items.push({ kind: "process", key: key(t), ...processNote(note) });
        } else if (part.type === "text" && part.text) {
          texts.push(part.text);
        } else if (part.type === "attachment" && part.id) {
          files.push(part as unknown as AttachmentRef);
        }
      }
      // a tapped next step shows the label the owner chose, not the prompt behind it
      const text = message.meta?.label ?? texts.join("\n\n");
      if (message.meta?.auto) {
        // a review's fix message is Gary's, not the owner's: the review card above says it
      } else if (text.startsWith(SUMMARY_PREFIX)) {
        t.items.push({ kind: "summary", key: key(t), text: text.slice(SUMMARY_PREFIX.length) });
      } else if (text || files.length) {
        const route = message.meta?.route;
        t.items.push({
          kind: "user",
          key: key(t),
          text,
          ...(files.length ? { attachments: files } : {}),
          ...(route === "smart" || route === "fast" ? { route } : {}),
          ...(message.meta?.again ? { again: true } : {}),
        });
      }
      // "/name" loaded a skill before this message: the same row the live turn showed
      for (const name of Array.isArray(message.meta?.skills) ? message.meta.skills : []) {
        t.items.push({ kind: "skill", key: key(t), name: String(name), action: "loaded", file: "" });
      }
      if (recalled !== null) t.items.push({ kind: "recall", key: key(t), ms: -1, results: recalled, outcome: "ok" });
      t.items.push(...after);
      return;
    }
    for (const part of parts) {
      if (part.type === "text" && part.text?.trim()) {
        appendText(t, part.text, true);
      } else if (part.type === "tool_use" && part.name === TODO_TOOL) {
        const items = todoItems((part.input as Record<string, unknown> | undefined)?.todos);
        if (items) setTodos(t, items);
      } else if (part.type === "tool_use" && part.name === HAND_OVER_TOOL && part.id) {
        const input = (part.input ?? {}) as Record<string, unknown>;
        const item: Extract<Item, { kind: "handover" }> = {
          kind: "handover",
          key: key(t),
          smart: "",
          reason: String(part.summary || input.reason || ""),
          state: "done",
        };
        handovers.set(part.id, item);
        waiting.push(item);
        t.items.push(item);
      } else if (part.type === "tool_use" && part.name === CLARIFY_TOOL && part.id) {
        const input = (part.input ?? {}) as Record<string, unknown>;
        const item: Extract<Item, { kind: "question" }> = {
          kind: "question",
          key: key(t),
          id: part.id,
          question: String(input.question ?? ""),
          choices: Array.isArray(input.choices) ? input.choices.map(String) : [],
          state: "stopped",
        };
        questions.set(part.id, item);
        t.items.push(item);
      } else if (part.type === "tool_use" && part.name === ARTIFACT_TOOL && part.id && makesArtifact(part.input)) {
        const card = cardFromInput(t, part.id, part.input as Record<string, unknown>);
        card.status = "ok";
        cards.set(part.id, card);
        t.items.push(card);
      } else if (part.type === "tool_use" && part.id) {
        const row: ToolRow = {
          id: part.id,
          name: part.name ?? "tool",
          summary: part.summary ?? "",
          status: "ok",
        };
        if (part.name === DELEGATE_TOOL) {
          const mine = children.filter((c) => c.parent_call === part.id);
          if (mine.length) row.children = mine.map(childFromSession);
        }
        rows.set(part.id, row);
        toolGroup(t).tools.push(row);
      }
    }
  }
}

/** An artifact call that makes a card: create and update (list and read are tool rows). */
function makesArtifact(input: unknown): boolean {
  const action = (input as Record<string, unknown> | undefined)?.action;
  return action === "create" || action === "update";
}

function cardFromInput(t: Transcript, callId: string, input: Record<string, unknown>): ArtifactItem {
  const action = input.action === "update" ? "update" : "create";
  const content = typeof input.content === "string" ? input.content : "";
  return {
    kind: "artifact",
    key: key(t),
    callId,
    action,
    status: "running",
    title: String(input.title ?? ""),
    artifactKind: String(input.kind ?? ""),
    language: String(input.language ?? ""),
    ...(action === "update" && input.id ? { id: String(input.id) } : {}),
    ...(content ? { excerpt: artifactExcerpt(String(input.kind ?? ""), content) } : {}),
  };
}

/** The tool's answer to a create or update ("Created artifact art-1a2b v3: \"Title\" (html, …)"). */
function finishCard(card: ArtifactItem, text: string, isError: boolean): void {
  if (isError) {
    card.status = "error";
    card.error = preview(text);
    return;
  }
  card.status = "ok";
  const made = /artifact (art-[0-9a-f]+) v(\d+): "(.*)" \(([a-z]+)/.exec(text);
  if (made) {
    card.id = made[1];
    card.version = Number(made[2]);
    card.title = made[3];
    card.artifactKind = made[4];
  }
}

/** Card facts from a call's summary while it runs ("create html: Title", "update art-1 (rewrite)"). */
function cardFromSummary(card: ArtifactItem, summary: string): void {
  const create = /^create (\S*): (.*)$/.exec(summary);
  if (create) {
    card.action = "create";
    if (create[1] && !card.artifactKind) {
      card.artifactKind = ["html", "svg", "markdown"].includes(create[1]) ? create[1] : "code";
      if (card.artifactKind === "code") card.language = create[1];
    }
    card.title = create[2];
    return;
  }
  const update = /^update (\S+)/.exec(summary);
  if (update) {
    card.action = "update";
    card.id = update[1];
  }
}

/** A short line of what an artifact holds (gary/artifacts.py `excerpt`, the same rules). */
export function artifactExcerpt(kind: string, content: string, limit = 160): string {
  let text = content;
  if (kind === "html" || kind === "svg") {
    text = text.replace(/<(script|style|head)\b[\s\S]*?<\/\1\s*>/gi, " ");
    text = text.replace(/<[^>]+>/g, " ").replace(/&nbsp;/g, " ");
  } else if (kind === "markdown") {
    text = text.replace(/^\s{0,3}(#{1,6}|[-*+>]|\d+\.)\s+/gm, "").replace(/[*_`]+/g, "");
  }
  text = text.split(/\s+/).filter(Boolean).join(" ");
  return text.length <= limit ? text : `${text.slice(0, limit - 1).trimEnd()}…`;
}

function findCard(t: Transcript, callId: string): ArtifactItem | undefined {
  for (let i = t.items.length - 1; i >= 0; i--) {
    const item = t.items[i];
    if (item.kind === "artifact" && item.callId === callId) return item;
  }
  return undefined;
}

function childFromSession(child: ChildSession): ChildRow {
  const name = child.title.replace(/^Subagent: /, "");
  return {
    id: child.id,
    name,
    goal: "",
    model: child.model,
    doing: "",
    state: child.run_state ?? "done",
  };
}

function appendText(t: Transcript, text: string, separate = false): void {
  const last = t.items[t.items.length - 1];
  if (last?.kind === "text") {
    last.text += separate ? `\n\n${text}` : text;
  } else {
    t.items.push({ kind: "text", key: key(t), text });
  }
}

function toolGroup(t: Transcript): Extract<Item, { kind: "tools" }> {
  const last = t.items[t.items.length - 1];
  if (last?.kind === "tools") return last;
  const group: Extract<Item, { kind: "tools" }> = { kind: "tools", key: key(t), tools: [] };
  t.items.push(group);
  return group;
}

function findRow(t: Transcript, id: string): ToolRow | undefined {
  for (let i = t.items.length - 1; i >= 0; i--) {
    const item = t.items[i];
    if (item.kind === "tools") {
      const row = item.tools.find((r) => r.id === id);
      if (row) return row;
    }
  }
  return undefined;
}

function findChild(t: Transcript, id: string): ChildRow | undefined {
  for (let i = t.items.length - 1; i >= 0; i--) {
    const item = t.items[i];
    if (item.kind !== "tools") continue;
    for (const row of item.tools) {
      const child = row.children?.find((c) => c.id === id);
      if (child) return child;
    }
  }
  return undefined;
}

/** The subagent whose approval this is (its id is the child's tool call). */
function findChildApproval(t: Transcript, approvalId: string): ChildRow | undefined {
  for (const item of t.items) {
    if (item.kind !== "tools") continue;
    for (const row of item.tools) {
      const child = row.children?.find((c) => c.approval?.id === approvalId);
      if (child) return child;
    }
  }
  return undefined;
}

function findQuestion(t: Transcript, id: string): Extract<Item, { kind: "question" }> | undefined {
  for (let i = t.items.length - 1; i >= 0; i--) {
    const item = t.items[i];
    if (item.kind === "question" && item.id === id) return item;
  }
  return undefined;
}

/** Copy deep enough that React sees every changed item as new. */
function clone(t: Transcript): Transcript {
  return {
    ...t,
    items: t.items.map((item) =>
      item.kind === "tools"
        ? {
            ...item,
            tools: item.tools.map((r) => ({
              ...r,
              approval: r.approval && { ...r.approval },
              children: r.children?.map((c) => ({ ...c, approval: c.approval && { ...c.approval } })),
            })),
          }
        : item.kind === "todo"
          ? { ...item, items: item.items.map((i) => ({ ...i })) }
          : { ...item },
    ),
  };
}

/** The user sent a message: show it at once, before the server has answered. */
export function startTurn(
  previous: Transcript,
  text: string,
  attachments: AttachmentRef[] = [],
  /** Auto: where the owner sent this message ("again": "Ask the smart model instead", `text` its label). */
  route?: "smart" | "fast" | "again",
): Transcript {
  const t = clone(previous);
  // the next-step buttons go once a new message is sent
  t.items = t.items.filter((item) => item.kind !== "steps");
  t.items.push({
    kind: "user",
    key: key(t),
    text,
    ...(attachments.length ? { attachments } : {}),
    ...(route === "smart" || route === "fast" ? { route } : {}),
    ...(route === "again" ? { again: true } : {}),
  });
  t.running = true;
  t.seq = 0;
  t.step = null;
  t.auto = null;
  return t;
}

/** One event from the stream. Events at or below the last applied number are ignored, so a
 * stream attached again from an earlier point does not draw anything twice. */
export function applyEvent(previous: Transcript, event: WireEvent, now = Date.now()): Transcript {
  if (event.seq && event.seq <= previous.seq) return previous;
  const t = clone(previous);
  if (event.seq) t.seq = event.seq;
  if (event.type !== "retrying") {
    for (const item of t.items) if (item.kind === "retry" && !item.done) item.done = true;
  }
  const before = t.items.length;
  switch (event.type) {
    case "step_started":
      t.step = typeof event.model === "string" && event.model ? event.model : null;
      break;
    case "auto": {
      // the start of an Auto turn (API 34): the models it runs on, and when it went straight to
      // the smart one for a reason the owner did not give, why
      t.auto = { fast: String(event.fast ?? ""), smart: String(event.smart ?? "") };
      const why = String(event.reason ?? "");
      if (event.route === "smart" && (why === "long" || why === "media")) {
        t.items.push({ kind: "routed", key: key(t), smart: t.auto.smart, reason: why });
      }
      break;
    }
    case "handed_over": {
      // the fast model gave the turn to the smart one: the line its tool call began is done
      const smart = String(event.smart ?? "");
      const reason = String(event.reason ?? "");
      const open = [...t.items]
        .reverse()
        .find((i): i is Extract<Item, { kind: "handover" }> => i.kind === "handover" && i.state === "handing");
      if (open) {
        open.state = "done";
        open.smart = smart || open.smart;
        open.reason = reason || open.reason;
      } else {
        t.items.push({ kind: "handover", key: key(t), smart, reason, state: "done" });
      }
      break;
    }
    case "text_delta":
      appendText(t, String(event.text ?? ""));
      break;
    case "tool_writing": {
      // only the artifact tool says so early: its card shows "writing…" while the content streams
      if (event.name !== ARTIFACT_TOOL || findCard(t, String(event.id))) break;
      t.items.push({
        kind: "artifact",
        key: key(t),
        callId: String(event.id),
        action: "",
        status: "writing",
        title: "",
        artifactKind: "",
        language: "",
      });
      break;
    }
    case "tool_started":
      if (event.name === TODO_TOOL || event.name === CLARIFY_TOOL) break; // drawn as themselves
      if (event.name === HAND_OVER_TOOL) {
        // one line, not a tool row; a refusal ("Not handed over") takes it away again
        t.items.push({
          kind: "handover",
          key: key(t),
          smart: t.auto?.smart ?? "",
          reason: String(event.summary ?? ""),
          state: "handing",
        });
        break;
      }
      if (event.name === ARTIFACT_TOOL) {
        const summary = String(event.summary ?? "");
        const card = findCard(t, String(event.id));
        if (/^(create|update) /.test(summary)) {
          const item: ArtifactItem = card ?? {
            kind: "artifact",
            key: key(t),
            callId: String(event.id),
            action: "",
            status: "running",
            title: "",
            artifactKind: "",
            language: "",
          };
          item.status = "running";
          cardFromSummary(item, summary);
          if (!card) t.items.push(item);
          break;
        }
        // list or read: a tool row like any other, and no card
        if (card) t.items = t.items.filter((i) => i !== card);
      }
      toolGroup(t).tools.push({
        id: String(event.id),
        name: String(event.name ?? "tool"),
        summary: String(event.summary ?? ""),
        status: "running",
        startedAt: now,
      });
      break;
    case "approval_needed": {
      if (event.child_id) {
        const child = findChild(t, String(event.child_id));
        if (child) {
          child.approval = {
            id: String(event.id),
            name: String(event.name ?? ""),
            summary: String(event.summary ?? ""),
            reason: String(event.reason ?? ""),
            state: "pending",
          };
          child.doing = "waiting for approval";
        }
        break;
      }
      let row = findRow(t, String(event.id));
      if (!row && findCard(t, String(event.id))) {
        // an artifact call the trust check asks about: the approval needs a row to sit in
        row = { id: String(event.id), name: ARTIFACT_TOOL, summary: String(event.summary ?? ""), status: "waiting", startedAt: now };
        toolGroup(t).tools.push(row);
      }
      if (row) {
        row.status = "waiting";
        row.approval = { reason: String(event.reason ?? ""), state: "pending" };
        if (event.trust_reason) row.approval.trustReason = String(event.trust_reason);
      }
      break;
    }
    case "secret_needed":
      t.items.push({
        kind: "secret",
        key: key(t),
        id: String(event.id),
        secret: String(event.kind ?? ""),
        prompt: String(event.prompt ?? ""),
        item: String(event.item ?? ""),
        origin: String(event.origin ?? ""),
        state: "pending",
      });
      break;
    case "secret_done": {
      const card = t.items.find(
        (i): i is Extract<Item, { kind: "secret" }> => i.kind === "secret" && i.id === String(event.id),
      );
      const outcome = String(event.outcome ?? "entered");
      if (card) card.state = outcome === "timeout" || outcome === "cancelled" ? outcome : "entered";
      break;
    }
    case "computer_state": {
      const panel = t.items.find((i): i is Extract<Item, { kind: "computer" }> => i.kind === "computer");
      if (panel) {
        panel.url = String(event.url ?? "");
        panel.ownerControl = Boolean(event.owner_control);
      } else {
        t.items.push({
          kind: "computer",
          key: key(t),
          url: String(event.url ?? ""),
          ownerControl: Boolean(event.owner_control),
        });
      }
      break;
    }
    case "clarify_needed":
      t.items.push({
        kind: "question",
        key: key(t),
        id: String(event.id),
        question: String(event.question ?? ""),
        choices: Array.isArray(event.choices) ? event.choices.map(String) : [],
        state: "pending",
      });
      break;
    case "subagent_started": {
      const row = findRow(t, String(event.call_id));
      if (row) {
        row.children = [
          ...(row.children ?? []),
          {
            id: String(event.child_id),
            name: String(event.name ?? ""),
            goal: String(event.goal ?? ""),
            model: String(event.model ?? ""),
            doing: "",
            state: "queued",
            startedAt: now,
          },
        ];
      }
      break;
    }
    case "subagent_update": {
      const child = findChild(t, String(event.child_id));
      if (child) {
        if (child.state === "queued") {
          child.state = "running";
          child.startedAt = now;
        }
        child.doing = String(event.doing ?? "");
        if (child.approval?.state === "pending" || child.approval?.state === "sending") {
          // the child moved on: someone answered its approval (here or in another app)
          if (event.doing !== "waiting for approval") child.approval.state = "approved";
        }
      }
      break;
    }
    case "subagent_finished": {
      const child = findChild(t, String(event.child_id));
      if (child) {
        child.state = String(event.state ?? "done");
        child.seconds = Number(event.seconds ?? 0);
        child.error = event.error ? String(event.error) : undefined;
        if (child.approval?.state === "pending") child.approval.state = "denied";
      }
      break;
    }
    case "skill_loaded":
      t.items.push({ kind: "skill", key: key(t), name: String(event.name ?? ""), action: "loaded", file: "" });
      break;
    case "skill_changed":
      t.items.push({
        kind: "skill",
        key: key(t),
        name: String(event.name ?? ""),
        action: String(event.action ?? ""),
        file: String(event.file ?? ""),
      });
      break;
    case "process_note": {
      const id = String(event.process_id ?? "");
      // the stored note of a turn being followed again may be drawn already
      let drawn = false;
      for (let i = t.items.length - 1; i >= 0; i--) {
        const item = t.items[i];
        if (item.kind === "user") break;
        if (item.kind === "process" && item.processId === id) drawn = true;
      }
      if (drawn) break;
      const code = event.exit_code === null || event.exit_code === undefined ? null : Number(event.exit_code);
      t.items.push({
        kind: "process",
        key: key(t),
        processId: id,
        text:
          code === null
            ? `Background process ${id} (\`${String(event.command ?? "")}\`) was stopped.`
            : `Background process ${id} (\`${String(event.command ?? "")}\`) ended with exit code ${code}.`,
        exitCode: code,
        tail: String(event.tail ?? ""),
      });
      break;
    }
    case "tool_finished": {
      if (event.name === HAND_OVER_TOOL) {
        if (event.is_error) t.items = t.items.filter((i) => !(i.kind === "handover" && i.state === "handing"));
        break;
      }
      const card = event.name === ARTIFACT_TOOL ? findCard(t, String(event.id)) : undefined;
      if (card) {
        const made = event.artifact as Record<string, unknown> | undefined;
        if (made && typeof made === "object" && !event.is_error) {
          card.status = "ok";
          card.id = String(made.id ?? card.id ?? "");
          card.version = Number(made.version ?? 0) || undefined;
          card.title = String(made.title ?? card.title);
          card.artifactKind = String(made.kind ?? card.artifactKind);
          card.language = String(made.language ?? card.language);
          if (typeof made.excerpt === "string") card.excerpt = made.excerpt;
        } else {
          finishCard(card, String(event.preview ?? ""), Boolean(event.is_error));
        }
      }
      if (event.name === CLARIFY_TOOL) {
        const question = findQuestion(t, String(event.id));
        if (question) {
          question.state = "answered";
          question.answer = answerText(String(event.preview ?? ""));
        }
        if (!event.is_error) break;
      }
      const row = findRow(t, String(event.id));
      if (row) {
        const denied = row.approval?.state === "denied";
        row.status = denied ? "denied" : event.is_error ? "error" : "ok";
        if (row.approval && row.approval.state !== "denied") row.approval.state = "approved";
        row.seconds = Number(event.seconds ?? 0);
        row.preview = preview(String(event.preview ?? ""));
        const trust = trustNote(event.trust);
        if (trust) row.trust = trust;
      }
      const sent = Array.isArray(event.sent) ? (event.sent as unknown as AttachmentRef[]) : [];
      if (sent.length) t.items.push({ kind: "sent", key: key(t), files: sent });
      break;
    }
    case "step_usage": {
      const input = Number(event.input_tokens ?? 0);
      const read = Number(event.cache_read_tokens ?? 0);
      const write = Number(event.cache_write_tokens ?? 0);
      const output = Number(event.output_tokens ?? 0);
      t.contextTokens = input + read + write + output;
      t.turnTokens += input + read + write + output;
      break;
    }
    case "memory_recalled": {
      // a turn joined while it runs: its message, read from history, already has the row
      const last = t.items[t.items.length - 1];
      if (last?.kind === "recall" && last.ms === -1) t.items.pop();
      t.items.push({
        kind: "recall",
        key: key(t),
        ms: Number(event.ms ?? 0),
        results: Number(event.results ?? 0),
        outcome: event.skipped ? "skipped" : String(event.outcome ?? "ok"),
        score: typeof event.score === "number" ? event.score : null,
      });
      break;
    }
    case "context_compacted":
      t.items.push({
        kind: "compacted",
        key: key(t),
        before: Number(event.tokens_before ?? 0),
        after: Number(event.tokens_after ?? 0),
        summarized: Boolean(event.summarized),
      });
      // why the compaction could not make enough room, when it could not (API 32)
      if (typeof event.notice === "string" && event.notice) {
        t.items.push({ kind: "notice", key: key(t), tone: "muted", text: event.notice });
      }
      break;
    case "retrying": {
      const last = t.items[t.items.length - 1];
      const retry = {
        seconds: Number(event.seconds ?? 0),
        attempt: Number(event.attempt ?? 1),
        attempts: Number(event.attempts ?? 1),
        model: String(event.model ?? ""),
        reason: String(event.reason ?? ""),
      };
      if (last?.kind === "retry" && !last.done) Object.assign(last, retry);
      else t.items.push({ kind: "retry", key: key(t), ...retry });
      break;
    }
    case "model_fallback":
      t.items.push({
        kind: "fallback",
        key: key(t),
        model: String(event.model ?? ""),
        fallback: String(event.fallback ?? ""),
        reason: String(event.reason ?? ""),
      });
      break;
    case "project_context":
      t.items.push({
        kind: "project",
        key: key(t),
        files: Array.isArray(event.files) ? event.files.map(String) : [],
        where: String(event.where ?? "system"),
      });
      break;
    case "todo_updated": {
      const items = todoItems(event.items);
      if (items) setTodos(t, items);
      break;
    }
    case "review_started":
      t.items.push(reviewItem(t, event as unknown as Record<string, unknown>, "checking"));
      break;
    case "review_finished": {
      const round = Number(event.round ?? 1) || 1;
      const done = reviewItem(t, event as unknown as Record<string, unknown>);
      const card = [...t.items]
        .reverse()
        .find((i): i is ReviewItem => i.kind === "review" && i.round === round && i.verdict === "checking");
      if (card) Object.assign(card, { ...done, key: card.key, files: card.files });
      else t.items.push(done);
      break;
    }
    case "suggestions": {
      const steps = nextSteps(event.steps);
      t.items = t.items.filter((item) => item.kind !== "steps");
      if (steps.length) t.items.push({ kind: "steps", key: key(t), steps });
      break;
    }
    case "turn_done": {
      const reason = String(event.stop_reason ?? "end_turn");
      if (reason !== "end_turn" && reason !== "tool_use") {
        const detail = event.detail ? `: ${String(event.detail)}` : "";
        t.items.push({ kind: "notice", key: key(t), tone: "muted", text: `Stopped (${reason})${detail}` });
      }
      break;
    }
    case "turn_error":
      t.items.push({ kind: "notice", key: key(t), tone: "error", text: String(event.message ?? "") });
      break;
    case "interrupted":
      stopRunning(t);
      t.items.push({ kind: "notice", key: key(t), tone: "muted", text: "Interrupted." });
      t.running = false;
      break;
    case "stream_end":
      stopRunning(t);
      t.running = false;
      t.step = null;
      break;
  }
  stamp(t, before, t.step);
  return t;
}

function stopRunning(t: Transcript): void {
  for (const item of t.items) {
    if (item.kind === "review" && item.verdict === "checking") item.verdict = "stopped";
    if (item.kind === "question" && (item.state === "pending" || item.state === "sending")) {
      item.state = "stopped";
    }
    if (item.kind !== "tools") continue;
    for (const row of item.tools) {
      if (row.status === "running" || row.status === "waiting") row.status = "stopped";
      for (const child of row.children ?? []) {
        if (child.state === "running" || child.state === "queued") child.state = "stopped";
        if (child.approval?.state === "pending") child.approval.state = "denied";
      }
    }
  }
}

/** The user pressed Approve or Deny; the request is on its way. */
export function answerApproval(previous: Transcript, id: string, approved: boolean): Transcript {
  const t = clone(previous);
  const row = findRow(t, id);
  if (row?.approval) {
    row.approval.state = approved ? "approved" : "denied";
    if (row.status === "waiting") row.status = approved ? "running" : "denied";
  }
  const child = findChildApproval(t, id);
  if (child?.approval) {
    child.approval.state = approved ? "approved" : "denied";
    child.doing = approved ? `${child.approval.name} ${child.approval.summary}` : "denied";
  }
  return t;
}

/** The answer did not reach the server: ask again. */
export function approvalFailed(previous: Transcript, id: string): Transcript {
  const t = clone(previous);
  const row = findRow(t, id);
  if (row?.approval) {
    row.approval.state = "pending";
    row.status = "waiting";
  }
  const child = findChildApproval(t, id);
  if (child?.approval) child.approval.state = "pending";
  return t;
}

/** The user answered a question; the answer is on its way. */
export function answerQuestion(previous: Transcript, id: string, answer: string | null): Transcript {
  const t = clone(previous);
  const question = findQuestion(t, id);
  if (question) {
    question.state = "sending";
    question.answer = answer === null || !answer.trim() ? "left to Gary" : answer;
  }
  return t;
}

/** The answer did not reach the server (or someone answered first). */
export function questionFailed(previous: Transcript, id: string, gone = false): Transcript {
  const t = clone(previous);
  const question = findQuestion(t, id);
  if (question) {
    question.state = gone ? "answered" : "pending";
    if (!gone) question.answer = undefined;
  }
  return t;
}

/** Something waits for the user: an approval (also a subagent's) or a question. */
export function waitsForUser(t: Transcript): boolean {
  for (const item of t.items) {
    if (item.kind === "question" && (item.state === "pending" || item.state === "sending")) return true;
    if (item.kind !== "tools") continue;
    for (const row of item.tools) {
      if (row.status === "waiting") return true;
      if (row.children?.some((c) => c.approval?.state === "pending")) return true;
    }
  }
  return false;
}

export function pendingApprovals(t: Transcript): ToolRow[] {
  const out: ToolRow[] = [];
  for (const item of t.items) {
    if (item.kind === "tools") {
      for (const row of item.tools) if (row.approval?.state === "pending") out.push(row);
    }
  }
  return out;
}

// --- a run of tool calls, shown as one group ----------------------------------------------------

type Kind = { one: string; many: string; doing: string };

/** What a tool call did, in words: past tense for the summary, the -ing form while it runs. */
const KINDS: Record<string, Kind> = {
  command: { one: "ran 1 command", many: "ran {n} commands", doing: "running" },
  read: { one: "read 1 file", many: "read {n} files", doing: "reading" },
  write: { one: "wrote 1 file", many: "wrote {n} files", doing: "writing" },
  edit: { one: "edited 1 file", many: "edited {n} files", doing: "editing" },
  search: { one: "searched files once", many: "searched files {n} times", doing: "searching" },
  web: { one: "searched the web once", many: "searched the web {n} times", doing: "searching the web" },
  fetch: { one: "fetched 1 page", many: "fetched {n} pages", doing: "fetching" },
  skill: { one: "loaded 1 skill", many: "loaded {n} skills", doing: "loading a skill" },
  memory: { one: "used memory once", many: "used memory {n} times", doing: "using memory" },
  mcp: { one: "called 1 MCP tool", many: "called {n} MCP tools", doing: "calling MCP" },
  subagent: { one: "ran subagents once", many: "ran subagents {n} times", doing: "subagents at work" },
  learn: { one: "saved 1 lesson", many: "saved {n} lessons", doing: "saving a lesson" },
  other: { one: "used 1 tool", many: "used {n} tools", doing: "working" },
};

const KIND_ORDER = ["subagent", "command", "read", "edit", "write", "search", "web", "fetch", "skill", "learn", "memory", "mcp", "other"];

export function toolKind(name: string): string {
  if (name === "terminal" || name === "process") return "command";
  if (name === "read_file") return "read";
  if (name === "write_file") return "write";
  if (name === "patch_file") return "edit";
  if (name === "search_files" || name === "session_search") return "search";
  if (name === "web_search") return "web";
  if (name === "web_fetch") return "fetch";
  if (name === "skill_view" || name === "skills_list" || name === "skill_manage") return "skill";
  if (name === DELEGATE_TOOL) return "subagent";
  if (name === "learn") return "learn";
  if (name.startsWith("memory_")) return "memory";
  if (name === "mcp_call" || name === "mcp_describe") return "mcp";
  return "other";
}

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** One line for a run of tool calls: "Ran 3 commands, read 2 files". */
export function groupSummary(rows: ToolRow[]): string {
  const counts = new Map<string, number>();
  for (const row of rows) {
    const kind = toolKind(row.name);
    counts.set(kind, (counts.get(kind) ?? 0) + 1);
  }
  const parts = KIND_ORDER.filter((k) => counts.has(k)).map((k) => {
    const n = counts.get(k)!;
    return n === 1 ? KINDS[k].one : KINDS[k].many.replace("{n}", String(n));
  });
  return capital(parts.join(", "));
}

/** What the running call is doing, for the live group line ("running", "reading"). */
export function groupDoing(rows: ToolRow[]): string | null {
  const active = [...rows].reverse().find((r) => r.status === "running" || r.status === "waiting");
  if (!active) return null;
  if (active.status === "waiting") return "waiting for approval";
  return KINDS[toolKind(active.name)].doing;
}

/** A failed call: still shown when its group is folded. */
export function failed(row: ToolRow): boolean {
  return row.status === "error" || row.status === "denied";
}

/**
 * The rows a group shows. Open: all of them. Folded: only what must not hide, which is a call
 * that runs or waits (its approval buttons), and a call that failed.
 */
export function visibleRows(rows: ToolRow[], open: boolean): ToolRow[] {
  if (open || rows.length < GROUP_FROM) return rows;
  return rows.filter((r) => r.status === "running" || r.status === "waiting" || failed(r) || r.approval?.state === "pending");
}

/** A run of this many calls or more is shown as one group; fewer stay plain rows. */
export const GROUP_FROM = 2;

/** How many calls of each tool, the busiest first. MCP tools count under their server. */
export function toolCounts(t: Transcript): [string, number][] {
  const counts = new Map<string, number>();
  for (const item of t.items) {
    if (item.kind !== "tools") continue;
    for (const row of item.tools) {
      const name = row.name === "mcp_call" ? row.summary.split(/[./ ]/)[0] || row.name : row.name;
      counts.set(name, (counts.get(name) ?? 0) + 1);
    }
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

/**
 * Split a stored transcript where the running turn begins, so the live events of that turn
 * (replayed from the start with /events?after=0) are not drawn twice: keep everything up to and
 * including the last message the user typed, and let the replay draw the rest.
 */
export function beforeRunningTurn<M extends StoredMessage>(messages: M[]): M[] {
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = messages[i];
    if (message.role !== "user") continue;
    const parts = blocks(message.content);
    // tool results with a note about a process appended are part of the turn, not its start
    if (parts.some((b) => b.type === "tool_result")) continue;
    // and so is a review's automatic fix message: the turn began with the owner's message
    if (message.meta?.auto) continue;
    const typed = parts.some((b) => (b.type === "text" && b.text) || b.type === "attachment");
    if (typed) return messages.slice(0, i + 1);
  }
  return messages;
}

/** The trust check's note on a tool_finished event, when it is a well-formed one. */
export function trustNote(raw: unknown): TrustNote | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const value = raw as Record<string, unknown>;
  if (value.decision !== "allow") return undefined;
  const quotes = Array.isArray(value.quotes)
    ? value.quotes
        .filter((q): q is Record<string, unknown> => !!q && typeof q === "object")
        .map((q) => ({ message_id: Number(q.message_id ?? 0), quote: String(q.quote ?? "") }))
        .filter((q) => q.quote)
    : [];
  return { decision: "allow", quotes, ms: Number(value.ms ?? 0) };
}

/** The tooltip of a checked call: the owner's own words that allowed it. */
export function trustTooltip(note: TrustNote): string {
  if (!note.quotes.length) return "The trust check found your words for this.";
  return `Because you said: ${note.quotes.map((q) => `'${q.quote}'`).join(", ")}`;
}

/** The owner sent (or cancelled) a secret: the card shows it is on its way, never the value. */
export function giveSecret(previous: Transcript, id: string, cancelled: boolean): Transcript {
  const t = structuredClone(previous) as Transcript;
  const card = t.items.find((i): i is Extract<Item, { kind: "secret" }> => i.kind === "secret" && i.id === id);
  if (card) card.state = cancelled ? "cancelled" : "sending";
  return t;
}
