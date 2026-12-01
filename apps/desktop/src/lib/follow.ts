/**
 * Follow a turn to its end, attaching again with /events?after=N whenever the stream drops.
 *
 * A turn belongs to the daemon, so a dropped connection (network, sleep, the app reloading)
 * loses nothing: the events are kept, and attaching from the last number seen picks up exactly
 * where the stream stopped.
 */

import { ApiError, type WireEvent } from "./api";

export type TurnEnd = "done" | "interrupted" | "lost" | "aborted";

export interface FollowOptions {
  /** Opens the stream again from event number `after`. */
  attach: (after: number) => AsyncIterable<WireEvent>;
  onEvent: (event: WireEvent) => void;
  onReconnecting?: (attempt: number, error: unknown) => void;
  onReconnected?: () => void;
  signal?: AbortSignal;
  /** Milliseconds to wait before attempt n (1-based). */
  delay?: (attempt: number) => number;
  /** Give up after this many attempts in a row without an event. */
  maxAttempts?: number;
  sleep?: (ms: number, signal?: AbortSignal) => Promise<void>;
}

export function backoff(attempt: number): number {
  return Math.min(500 * 2 ** (attempt - 1), 5000);
}

export function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}

/**
 * Read `first` (the stream that started the turn, or an attach) and keep reading until the turn
 * ends. `after` is the last event number already applied.
 */
export async function followTurn(
  first: AsyncIterable<WireEvent>,
  options: FollowOptions,
  after = 0,
): Promise<TurnEnd> {
  const wait = options.sleep ?? sleep;
  const delay = options.delay ?? backoff;
  const maxAttempts = options.maxAttempts ?? 60;
  let stream = first;
  let attempt = 0;
  let seen = after > 0;
  for (;;) {
    try {
      for await (const event of stream) {
        if (attempt > 0) {
          attempt = 0;
          options.onReconnected?.();
        }
        seen = true;
        if (event.seq) after = Math.max(after, event.seq);
        options.onEvent(event);
        if (event.type === "stream_end") return "done";
        if (event.type === "interrupted") return "interrupted";
      }
      throw new ApiError("down", "The stream ended before the turn did.");
    } catch (caught) {
      if (options.signal?.aborted) return "aborted";
      // A stream cut mid-read rejects with the platform's own error (TypeError in browsers).
      const error =
        caught instanceof ApiError
          ? caught
          : new ApiError(
              (caught as Error)?.name === "AbortError" ? "aborted" : "down",
              String((caught as Error)?.message ?? caught),
            );
      if (error.kind === "aborted") return "aborted";
      if (error.kind === "unauthorized" || error.kind === "version") throw error;
      // The turn was never started, or the daemon no longer has it: nothing to attach to.
      if (!seen) throw error;
      if (error.kind === "http" && error.status === 404) return "lost";
      if (error.kind === "http" && error.status !== undefined && error.status < 500) throw error;
      attempt += 1;
      if (attempt > maxAttempts) return "lost";
      options.onReconnecting?.(attempt, error);
      await wait(delay(attempt), options.signal);
      if (options.signal?.aborted) return "aborted";
      stream = options.attach(after);
    }
  }
}
