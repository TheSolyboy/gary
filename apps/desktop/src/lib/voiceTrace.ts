/**
 * Voice mode's trace (API 29): what the loop did, sent to its Gary in small batches so that "it
 * does not work" can be answered from the server. Every phase change with its reason, what was
 * asked of the daemon and how long it took, the microphone's level when it decided someone spoke
 * or stopped, clip timings and errors. Never audio and never words: an event holds numbers, codes
 * and the daemon's own error lines, and the daemon drops keys such as `text` as well.
 *
 * Off when Settings > Voice says so (`trace: false`) or the Gary is older than API 29.
 */

import type { GaryClient, TraceEvent } from "./api";
import { isTauri } from "./settings";

/** Events sent at once when this many have piled up; otherwise every few seconds. */
const BATCH = 40;
const EVERY_MS = 4000;
/** The most a session sends (the daemon keeps a file of at most 256 KB anyway). */
const MOST = 3000;

type Value = string | number | boolean | null;

export class VoiceTrace {
  private id = "";
  private client: GaryClient | null = null;
  private began = 0;
  private events: TraceEvent[] = [];
  private timer = 0;
  private sent = 0;
  private failed = false;

  /** A new voice-mode session: `on` when the daemon keeps traces. */
  start(client: GaryClient, on: boolean): void {
    this.stop();
    this.client = on ? client : null;
    this.id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    this.began = performance.now();
    this.sent = 0;
    this.failed = false;
  }

  get on(): boolean {
    return this.client !== null && !this.failed;
  }

  /** The session's id, as the daemon names its file. */
  get session(): string {
    return this.id;
  }

  add(kind: string, fields: Record<string, Value | undefined> = {}): void {
    if (!this.on || this.sent + this.events.length >= MOST) return;
    const event: TraceEvent = { t: Math.round(performance.now() - this.began), kind };
    for (const [key, value] of Object.entries(fields)) {
      if (value === undefined) continue;
      event[key] = typeof value === "number" ? Math.round(value * 10) / 10 : typeof value === "string" ? value.slice(0, 200) : value;
    }
    this.events.push(event);
    if (this.events.length >= BATCH) this.flush();
    else if (!this.timer) this.timer = window.setTimeout(() => this.flush(), EVERY_MS);
  }

  /** Send what has piled up. A failure stops the trace for this session (it is never retried). */
  flush(): void {
    window.clearTimeout(this.timer);
    this.timer = 0;
    const client = this.client;
    if (!client || !this.events.length) return;
    const batch = this.events;
    this.events = [];
    this.sent += batch.length;
    client.voiceTrace(this.id, isTauri() ? "desktop" : "web", batch).then(
      (answer) => {
        if (answer.off) this.client = null;
      },
      () => {
        this.failed = true;
      },
    );
  }

  /** The session is over: what is left goes now. */
  stop(): void {
    this.flush();
    this.client = null;
  }
}

/** Whether a Gary keeps traces: its voice settings have `trace` (API 29) and it is on. */
export function traceOn(settings: { trace?: boolean } | null | undefined): boolean {
  return settings?.trace === true;
}
