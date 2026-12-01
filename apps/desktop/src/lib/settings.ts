/**
 * Where the app remembers which Gary to talk to.
 *
 * In the desktop app the address and token live in the Tauri store, a file in the app's own data
 * directory (not in the webview's localStorage, which any script on the page can read and which
 * the webview may share). When the UI runs in a plain browser (the Vite dev server and the
 * end-to-end tests) the token only lives for the tab, in sessionStorage.
 */

import type { Connection } from "./api";
import { WEB } from "./target";

export const DEFAULT_URL = "http://127.0.0.1:7317";

export interface ConnectionStore {
  load(): Promise<Connection | null>;
  save(connection: Connection): Promise<void>;
  clear(): Promise<void>;
}

export function isTauri(): boolean {
  return !WEB && typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

export class MemoryConnectionStore implements ConnectionStore {
  constructor(private value: Connection | null = null) {}
  async load() {
    return this.value && { ...this.value };
  }
  async save(connection: Connection) {
    this.value = { ...connection };
  }
  async clear() {
    this.value = null;
  }
}

const URL_KEY = "gary.url";
const TOKEN_KEY = "gary.token";

export class BrowserConnectionStore implements ConnectionStore {
  async load() {
    const url = localStorage.getItem(URL_KEY);
    const token = sessionStorage.getItem(TOKEN_KEY);
    return url && token ? { url, token } : null;
  }
  async save(connection: Connection) {
    localStorage.setItem(URL_KEY, connection.url);
    sessionStorage.setItem(TOKEN_KEY, connection.token);
  }
  async clear() {
    sessionStorage.removeItem(TOKEN_KEY);
  }
}

export class TauriConnectionStore implements ConnectionStore {
  private async store() {
    const { load } = await import("@tauri-apps/plugin-store");
    return load("connection.json", { defaults: {}, autoSave: false });
  }
  async load() {
    const store = await this.store();
    const url = await store.get<string>("url");
    const token = await store.get<string>("token");
    return url && token ? { url, token } : null;
  }
  async save(connection: Connection) {
    const store = await this.store();
    await store.set("url", connection.url);
    await store.set("token", connection.token);
    await store.save();
  }
  async clear() {
    const store = await this.store();
    await store.delete("token");
    await store.save();
  }
}

export function connectionStore(): ConnectionStore {
  return isTauri() ? new TauriConnectionStore() : new BrowserConnectionStore();
}

/** The token and address of a gary serve on this machine, read by the desktop app from
 * ~/.gary (or $GARY_HOME). Null in a browser, or when there is none. */
export async function readLocalGary(): Promise<{ url: string | null; token: string } | null> {
  if (!isTauri()) return null;
  const { invoke } = await import("@tauri-apps/api/core");
  try {
    return await invoke<{ url: string | null; token: string } | null>("local_gary");
  } catch {
    return null;
  }
}
