/**
 * Signing in to the web UI. The page sends the token once to gary serve, which answers with a
 * session cookie the page cannot read (HttpOnly) and a CSRF value the page keeps in memory and
 * sends with every request that changes something. The token itself is never stored.
 */

import type { Fetch } from "./api";

export const CSRF_HEADER = "X-Gary-CSRF";

export interface WebSession {
  csrf: string;
  /** Unix seconds. */
  expires: number;
}

export type SignInError = "wrong" | "limited" | "off" | "down";

export class WebAuthError extends Error {
  constructor(
    readonly kind: SignInError,
    message: string,
    readonly retry?: number,
  ) {
    super(message);
    this.name = "WebAuthError";
  }
}

const browserFetch: Fetch = (input, init) => globalThis.fetch(input, init);

async function errorText(response: Response, fallback: string): Promise<string> {
  try {
    const data = (await response.json()) as { error?: string };
    return data?.error || fallback;
  } catch {
    return fallback;
  }
}

/** The session this browser has, or null when it is not signed in. */
export async function currentSession(fetchImpl: Fetch = browserFetch): Promise<WebSession | null> {
  let response: Response;
  try {
    response = await fetchImpl("/v1/web/session", {
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new WebAuthError("down", "Gary does not answer.");
  }
  if (response.status === 404) {
    throw new WebAuthError("off", "The web UI is off on this Gary ([serve] web = false).");
  }
  if (!response.ok) throw new WebAuthError("down", await errorText(response, "Gary answered oddly."));
  const data = (await response.json()) as Partial<WebSession> & { signed_in?: boolean };
  return data.signed_in && data.csrf ? { csrf: data.csrf, expires: data.expires ?? 0 } : null;
}

/** Trade the token for a session cookie. */
export async function signIn(token: string, fetchImpl: Fetch = browserFetch): Promise<WebSession> {
  const clean = token.trim();
  if (!clean) throw new WebAuthError("wrong", "Enter the token.");
  let response: Response;
  try {
    response = await fetchImpl("/v1/web/login", {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: clean }),
    });
  } catch {
    throw new WebAuthError("down", "Gary does not answer. Is gary serve running?");
  }
  if (response.ok) return (await response.json()) as WebSession;
  if (response.status === 401) {
    throw new WebAuthError("wrong", await errorText(response, "That token is not right."));
  }
  if (response.status === 429) {
    const retry = Number(response.headers.get("retry-after") ?? "60") || 60;
    throw new WebAuthError(
      "limited",
      await errorText(response, `Too many wrong tokens. Try again in ${retry} seconds.`),
      retry,
    );
  }
  if (response.status === 404) {
    throw new WebAuthError("off", "The web UI is off on this Gary ([serve] web = false).");
  }
  throw new WebAuthError("down", await errorText(response, `Gary answered ${response.status}.`));
}

/** End the session; the server clears the cookie. */
export async function signOut(fetchImpl: Fetch = browserFetch): Promise<void> {
  try {
    await fetchImpl("/v1/web/logout", { method: "POST", credentials: "same-origin" });
  } catch {
    /* the cookie dies with the session on the server anyway */
  }
}

const SAFE = new Set(["GET", "HEAD", "OPTIONS"]);

/**
 * The fetch the web UI's GaryClient uses: same-origin with the cookie, the CSRF value on every
 * request that changes something, and `onExpired` when the server no longer knows the session.
 */
export function webFetch(csrf: string, onExpired: () => void, fetchImpl: Fetch = browserFetch): Fetch {
  return async (input, init) => {
    const method = (init?.method ?? "GET").toUpperCase();
    const headers = new Headers(init?.headers);
    headers.delete("Authorization");
    if (!SAFE.has(method)) headers.set(CSRF_HEADER, csrf);
    const response = await fetchImpl(input, { ...init, headers, credentials: "same-origin" });
    if (response.status === 401) onExpired();
    return response;
  };
}

/** The address the web UI talks to: the server that handed out the page. */
export function pageOrigin(): string {
  return typeof window === "undefined" ? "http://127.0.0.1" : window.location.origin;
}
