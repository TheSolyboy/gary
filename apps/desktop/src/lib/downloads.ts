/**
 * Downloads and how far each is. They live here and not in the button, so one goes on (and its
 * ring with it) when the chat is left and opened again, and a second press starts no second one.
 *
 * In the desktop app the file is written to Downloads piece by piece. A browser can only do that
 * through its "save as" window (Chrome and Edge, on https or localhost), used for big files; a
 * smaller one is read into the page and then saved as before. A big file in a browser without
 * that window is left to the browser's own download, which shows its own progress.
 */

import { useSyncExternalStore } from "react";
import type { GaryClient } from "./api";
import { saveFile } from "./saveFile";
import { isTauri } from "./settings";

export interface Download {
  phase: "loading" | "done" | "error" | "handed";
  /** Bytes so far, and of how many (0: not known). */
  received: number;
  total: number;
  /** Done: where it went (""), or why it failed. */
  message: string;
}

/** The job of one download: what became of it. */
export type Job = (
  progress: (received: number, total: number) => void,
  signal: AbortSignal,
) => Promise<{ saved: string } | "handed" | "cancelled">;

export const DONE_MS = 1600;
/** In a browser, above this a file is not read into the page just to show how far it is. */
export const IN_PAGE_MAX = 50 * 1024 * 1024;
/** How much is gathered before it is written: a call per network packet would be slow. */
const WRITE_SIZE = 1024 * 1024;

const all = new Map<string, Download>();
const stops = new Map<string, AbortController>();
const listeners = new Set<() => void>();
const set = (key: string, next: Download | null) => {
  if (next) all.set(key, next);
  else all.delete(key);
  for (const listener of listeners) listener();
};
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

export const useDownload = (key: string): Download | null => useSyncExternalStore(subscribe, () => all.get(key) ?? null);

export async function startDownload(key: string, job: Job): Promise<void> {
  const phase = all.get(key)?.phase;
  if (phase === "loading" || phase === "handed") return;
  const stop = new AbortController();
  stops.set(key, stop);
  set(key, { phase: "loading", received: 0, total: 0, message: "" });
  const mine = () => stops.get(key) === stop;
  const later = (ms: number) => setTimeout(() => mine() && set(key, null), ms);
  try {
    const outcome = await job((received, total) => {
      if (mine() && !stop.signal.aborted) set(key, { phase: "loading", received, total, message: "" });
    }, stop.signal);
    if (!mine()) return;
    if (outcome === "cancelled" || (stop.signal.aborted && outcome === "handed")) return set(key, null);
    if (outcome === "handed") set(key, { phase: "handed", received: 0, total: 0, message: "" });
    else set(key, { ...all.get(key)!, phase: "done", message: outcome.saved });
    later(DONE_MS);
  } catch (error) {
    if (!mine()) return;
    if (stop.signal.aborted) return set(key, null);
    set(key, { phase: "error", received: 0, total: 0, message: (error as Error)?.message ?? String(error) });
  }
}

export function cancelDownload(key: string): void {
  stops.get(key)?.abort();
  stops.delete(key);
  set(key, null);
}

/** Read a response piece by piece into `write`, telling how far it is. Throws when it ends short. */
export async function pour(
  response: Response,
  size: number,
  progress: (received: number, total: number) => void,
  signal: AbortSignal,
  write: (chunk: Uint8Array<ArrayBuffer>) => Promise<void> | void,
): Promise<void> {
  const header = Number(response.headers.get("content-length")) || 0;
  const total = header || size;
  if (!response.body) throw new Error("This download cannot be read here.");
  const reader = response.body.getReader();
  const stopped = () => void reader.cancel().catch(() => {});
  signal.addEventListener("abort", stopped);
  let held: Uint8Array[] = [];
  let holding = 0;
  let received = 0;
  const flush = async () => {
    if (!holding) return;
    const joined = new Uint8Array(holding);
    let at = 0;
    for (const chunk of held) {
      joined.set(chunk, at);
      at += chunk.length;
    }
    held = [];
    holding = 0;
    await write(joined);
  };
  try {
    progress(0, total);
    for (;;) {
      const { done, value } = await reader.read().catch(() => {
        throw new Error("The connection broke off.");
      });
      if (signal.aborted) throw new DOMException("Cancelled", "AbortError");
      if (done) break;
      held.push(value);
      holding += value.length;
      received += value.length;
      if (holding >= WRITE_SIZE) await flush();
      progress(received, total);
    }
    await flush();
    if (header && received < header) throw new Error("The connection broke off.");
  } finally {
    signal.removeEventListener("abort", stopped);
    stopped();
  }
}

/** The desktop app: into a `.part` file in Downloads, which gets its name when it is whole. */
async function toDownloads(
  name: string,
  response: Response,
  size: number,
  progress: (received: number, total: number) => void,
  signal: AbortSignal,
): Promise<{ saved: string }> {
  const { invoke } = await import("@tauri-apps/api/core");
  const id = await invoke<number>("save_begin", { name: encodeURIComponent(name) });
  try {
    await pour(response, size, progress, signal, (chunk) =>
      invoke("save_chunk", chunk, { headers: { "x-save-id": String(id) } }),
    );
    return { saved: await invoke<string>("save_end", { id }) };
  } catch (error) {
    await invoke("save_abort", { id }).catch(() => {});
    throw typeof error === "string" ? new Error(error) : error;
  }
}

interface Writable {
  write(data: Uint8Array): Promise<void>;
  close(): Promise<void>;
  abort(): Promise<void>;
}
type SavePicker = (options: { suggestedName: string }) => Promise<{ createWritable(): Promise<Writable> }>;

/** Download a file of a chat. `kept`: it is in this window already. `url`: the daemon's own
 * address of it, for the browser's download (the web UI only). */
export function attachmentJob({
  client,
  sessionId,
  file,
  kept,
  url,
}: {
  client: GaryClient;
  sessionId: string;
  file: { id: string; name: string; size: number; media_type?: string };
  kept?: Blob;
  url: string | null;
}): Job {
  return async (progress, signal) => {
    if (kept) return { saved: (await saveFile(kept, file.name)) ?? "" };
    const get = () => client.attachmentResponse(sessionId, file.id, signal);
    if (isTauri()) return toDownloads(file.name, await get(), file.size, progress, signal);
    if (url && file.size > IN_PAGE_MAX) {
      const picker = (window as { showSaveFilePicker?: SavePicker }).showSaveFilePicker;
      if (!picker) {
        const link = document.createElement("a");
        link.href = url;
        link.download = file.name;
        document.body.appendChild(link);
        link.click();
        link.remove();
        return "handed";
      }
      let handle;
      try {
        handle = await picker({ suggestedName: file.name }); // first: it needs the tap itself
      } catch (error) {
        if ((error as Error).name === "AbortError") return "cancelled";
        throw error;
      }
      const out = await handle.createWritable();
      try {
        await pour(await get(), file.size, progress, signal, (chunk) => out.write(chunk));
        await out.close();
      } catch (error) {
        await out.abort().catch(() => {});
        throw error;
      }
      return { saved: "" };
    }
    const pieces: Uint8Array<ArrayBuffer>[] = [];
    await pour(await get(), file.size, progress, signal, (chunk) => void pieces.push(chunk));
    await saveFile(new Blob(pieces, { type: file.media_type || "application/octet-stream" }), file.name);
    return { saved: "" };
  };
}
