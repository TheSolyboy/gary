/**
 * How requests reach gary serve.
 *
 * In the desktop app they go through Tauri's HTTP plugin, so the request is made by the app,
 * not by the webview: WKWebView on macOS can refuse a plain http:// daemon on another machine as
 * mixed content, and no webview's CORS rules apply. The plugin streams the response body, so
 * server-sent events still arrive as they are sent. In a plain browser (the dev server and the
 * end-to-end tests) the page's own fetch is used, and gary serve answers CORS for those origins.
 */

import type { Fetch } from "./api";
import { WEB } from "./target";

function inTauri(): boolean {
  return !WEB && typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

let plugin: Promise<Fetch> | null = null;

/** The HTTP plugin's fetch, loaded on first use. */
export const tauriFetch: Fetch = async (input, init) => {
  plugin ??= import("@tauri-apps/plugin-http").then((module) => module.fetch as Fetch);
  return (await plugin)(input, init ? { ...init } : init);
};

const browserFetch: Fetch = (input, init) => globalThis.fetch(input, init);

export function defaultFetch(): Fetch {
  return inTauri() ? tauriFetch : browserFetch;
}

/** Which transport is in use, for Settings. */
export function transportName(): string {
  return inTauri() ? "Tauri HTTP plugin" : "browser fetch";
}
