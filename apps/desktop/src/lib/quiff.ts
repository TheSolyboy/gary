/**
 * Quiff, Gary's mascot: which state a turn puts it in, and which frame shows when. The same rules
 * as `gary/quiff.py` in the terminal; the pixels come from `quiffData.ts`, which
 * `scripts/mascot.py` writes from `docs/design/mascot/quiff.json`.
 */

import { QUIFF, QUIFF_PALETTE, type QuiffAnim } from "./quiffData";
import type { Transcript } from "./transcript";

export type QuiffState =
  | "idle"
  | "thinking"
  | "writing"
  | "working"
  | "command"
  | "reading"
  | "memory"
  | "waiting"
  | "done"
  | "error"
  | "sleeping"
  // the jump from the composer into the transcript: never a turn's state
  | "crouch"
  | "air"
  | "land";
export type QuiffSize = "full" | "compact";

export const QUIFF_STATES: QuiffState[] = [
  "idle",
  "thinking",
  "writing",
  "working",
  "command",
  "reading",
  "memory",
  "waiting",
  "done",
  "error",
  "sleeping",
];

/** The jump, as in `gary/quiff.py` MOVES: crouch, then air, then land, each a one-shot into the
 * next. Kept out of QUIFF_STATES so a turn's box (and every still Quiff) stays the size it was. */
export const QUIFF_MOVES: QuiffState[] = ["crouch", "air", "land"];

/** A state shows at least this long, so a tool that takes milliseconds is still seen. */
export const DWELL_MS = 600;

/** What the state is called next to Quiff. */
export const QUIFF_LABEL: Record<QuiffState, string> = {
  idle: "idle",
  thinking: "thinking",
  writing: "writing",
  working: "working",
  command: "running a command",
  reading: "reading",
  memory: "remembering",
  waiting: "waiting for you",
  done: "done",
  error: "something went wrong",
  sleeping: "sleeping",
  crouch: "jumping",
  air: "jumping",
  land: "jumping",
};

const COMMAND_TOOLS = new Set(["terminal", "process", "pc_run"]);
const READ_TOOLS = new Set([
  "read_file",
  "search_files",
  "web_fetch",
  "web_search",
  "skill_view",
  "skills_list",
  "session_search",
  "mcp_describe",
]);

/** The state a tool call puts Quiff in. */
export function toolState(name: string): QuiffState {
  if (COMMAND_TOOLS.has(name)) return "command";
  if (name === "artifact") return "writing"; // a page, a document or a file for the owner
  if (name.startsWith("memory_")) return "memory";
  if (READ_TOOLS.has(name) || name.startsWith("web_") || name.startsWith("browser")) return "reading";
  return "working";
}

/**
 * The state of a running turn, read from the transcript the events built: waiting while an
 * approval is open, the newest running tool's state, writing while text streams, and thinking
 * otherwise. `memory` says recall runs before the answer, so a turn starts there.
 */
export function turnState(t: Transcript, memory = false): QuiffState {
  if (!t.running) return "idle";
  const last = t.items[t.items.length - 1];
  for (let i = t.items.length - 1; i >= 0; i--) {
    const item = t.items[i];
    if (item.kind === "user") break;
    if (item.kind === "question" && (item.state === "pending" || item.state === "sending")) return "waiting";
    if (item.kind !== "tools") continue;
    if (item.tools.some((row) => row.status === "waiting")) return "waiting";
    if (item.tools.some((row) => row.children?.some((c) => c.approval?.state === "pending"))) return "waiting";
  }
  if (last?.kind === "tools") {
    const running = [...last.tools].reverse().find((row) => row.status === "running");
    return running ? toolState(running.name) : "thinking";
  }
  if (last?.kind === "text") return "writing";
  if (last?.kind === "artifact") return last.status === "writing" || last.status === "running" ? "writing" : "thinking";
  if (last?.kind === "user") return memory ? "memory" : "thinking";
  return "thinking";
}

/** How many tool calls the transcript has, and the newest one's name. A call that starts and
 * ends between two renders is only seen this way. */
export function toolTally(t: Transcript): { count: number; newest: string | null } {
  let count = 0;
  let newest: string | null = null;
  for (const item of t.items) {
    if (item.kind !== "tools") continue;
    count += item.tools.length;
    if (item.tools.length) newest = item.tools[item.tools.length - 1].name;
  }
  return { count, newest };
}

/** How a finished turn ended: an error notice after the last message means it went wrong. */
export function endState(t: Transcript): QuiffState {
  for (let i = t.items.length - 1; i >= 0; i--) {
    const item = t.items[i];
    if (item.kind === "user") break;
    if (item.kind === "notice") return item.tone === "error" ? "error" : "done";
  }
  return "done";
}

export function anim(size: QuiffSize, state: QuiffState): QuiffAnim {
  return QUIFF[size][state];
}

/** The frame `elapsed` ms after the state began; null once a one-shot is over. */
/**
 * A rest between rounds of a loop, in ms, holding the first frame: idle breathes and blinks now
 * and then instead of all the time, so a Gary with nothing to do looks calm, not busy.
 */
export const REST_MS: Partial<Record<QuiffState, number>> = { idle: 2600 };

export function frameAt(a: QuiffAnim, elapsed: number, rest = 0): number | null {
  const t = Math.max(elapsed, 0);
  if (a.loop) {
    const round = a.ms * a.frames.length;
    const inRound = rest > 0 ? t % (round + rest) : t % round;
    if (inRound >= round) return 0;
    return Math.floor(inRound / a.ms) % a.frames.length;
  }
  const step = Math.floor(t / a.ms);
  return step < a.frames.length ? step : null;
}

/** The pixel box every state of a size is drawn in: left, top, width, height, relative to the
 * idle body's corner. Drawing every state in it keeps the body still when the state changes. */
export function quiffBox(size: QuiffSize, states: QuiffState[] = QUIFF_STATES): [number, number, number, number] {
  const anims = states.map((s) => QUIFF[size][s]);
  const left = Math.min(...anims.map((a) => 0 - a.anchor[0]));
  const top = Math.min(...anims.map((a) => 0 - a.anchor[1]));
  const right = Math.max(...anims.map((a) => a.frames[0][0].length - a.anchor[0]));
  const bottom = Math.max(...anims.map((a) => a.frames[0].length - a.anchor[1]));
  return [left, top, right - left, bottom - top];
}

/**
 * The state on screen and since when, given the state asked for. A new state waits until the
 * one showing has had DWELL_MS (waiting never waits); a one-shot that is over becomes its next.
 */
export interface Showing {
  state: QuiffState;
  since: number;
  /** The next state, once the one showing has had its time. */
  pending: QuiffState | null;
  /** What was asked for after that, while `pending` still waited (it shows after). */
  next?: QuiffState | null;
}

export function ask(showing: Showing, wanted: QuiffState, now: number): Showing {
  if (wanted === "waiting") return { state: wanted, since: now, pending: null, next: null };
  if (!showing.pending) {
    if (wanted === showing.state) return showing;
    if (now - showing.since >= DWELL_MS) return { state: wanted, since: now, pending: null, next: null };
    return { ...showing, pending: wanted, next: null };
  }
  // a state already waits its turn (a tool that took a few milliseconds): it still shows, and
  // whatever is asked for now comes after it
  if (wanted === showing.pending) return showing.next ? { ...showing, next: null } : showing;
  return showing.next === wanted ? showing : { ...showing, next: wanted };
}

/** Move time on: a pending state whose turn has come, and a one-shot that has ended. */
export function settle(showing: Showing, size: QuiffSize, now: number): Showing {
  let s = showing;
  while (s.pending && now - s.since >= DWELL_MS) {
    const after = s.next && s.next !== s.pending ? s.next : null;
    s = { state: s.pending, since: s.since + DWELL_MS, pending: after, next: null };
  }
  let a = QUIFF[size][s.state];
  while (frameAt(a, now - s.since) === null) {
    s = { state: (a.next ?? "idle") as QuiffState, since: s.since + a.ms * a.frames.length, pending: s.pending, next: s.next };
    a = QUIFF[size][s.state];
  }
  return s;
}

/** When the picture next changes, in ms from now. */
export function nextChange(showing: Showing, size: QuiffSize, now: number): number {
  const a = QUIFF[size][showing.state];
  const elapsed = now - showing.since;
  let wait = a.ms - (elapsed % a.ms);
  const rest = REST_MS[showing.state] ?? 0;
  if (a.loop && rest > 0) {
    const round = a.ms * a.frames.length;
    const inRound = elapsed % (round + rest);
    wait = inRound >= round ? round + rest - inRound : a.ms - (inRound % a.ms);
  }
  if (showing.pending) wait = Math.min(wait, showing.since + DWELL_MS - now);
  return Math.max(wait, 10);
}

/** Draw one frame onto a 2D context at whole-pixel scale, placed in the size's box. */
export function drawFrame(
  ctx: CanvasRenderingContext2D,
  size: QuiffSize,
  state: QuiffState,
  index: number,
  scale: number,
  palette: Record<string, string>,
  box: [number, number, number, number],
): void {
  const a = QUIFF[size][state];
  const frame = a.frames[index % a.frames.length];
  const [left, top] = box;
  const ox = -left - a.anchor[0];
  const oy = -top - a.anchor[1];
  ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  for (let y = 0; y < frame.length; y++) {
    const row = frame[y];
    let x = 0;
    while (x < row.length) {
      const ch = row[x];
      let end = x + 1;
      while (end < row.length && row[end] === ch) end++;
      const colour = palette[ch];
      if (colour) {
        ctx.fillStyle = colour;
        ctx.fillRect((ox + x) * scale, (oy + y) * scale, (end - x) * scale, scale);
      }
      x = end;
    }
  }
}

// --- Quiff in an agent's colour ------------------------------------------------------------------

/** Gary's own orange: Gary stays the Quiff he always was. */
export const GARY_COLOUR = "#f2902b";

function hsl(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16);
  const r = ((n >> 16) & 255) / 255;
  const g = ((n >> 8) & 255) / 255;
  const b = (n & 255) / 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, s, l];
}

function hex([h, s, l]: [number, number, number]): string {
  const k = (n: number) => (n + h / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = (n: number) => l - a * Math.max(-1, Math.min(k(n) - 3, 9 - k(n), 1));
  return `#${[f(0), f(8), f(4)]
    .map((x) => Math.round(Math.max(0, Math.min(1, x)) * 255).toString(16).padStart(2, "0"))
    .join("")}`.toUpperCase();
}

/**
 * Quiff's palette for an agent: the body (O) is the agent's colour, the light shade (L) the same
 * hue a little lighter, the eyes (K) and the grey props (G) never change. A colour too dark to
 * read on Gary's dark ground is lifted. Gary's own orange gives the palette Quiff always had.
 */
export function agentPalette(colour: string | null | undefined): Record<string, string> {
  if (!colour || !/^#[0-9a-f]{6}$/i.test(colour) || colour.toLowerCase() === GARY_COLOUR) {
    return QUIFF_PALETTE;
  }
  const [h, s, l] = hsl(colour);
  const body: [number, number, number] = [h, s, Math.max(l, 0.42)];
  const light: [number, number, number] = [h, Math.min(1, s + 0.06), Math.min(0.88, body[2] + 0.14)];
  return { ...QUIFF_PALETTE, O: hex(body), L: hex(light) };
}
