/** The connected Gary, shared by every screen, and the hash router. */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { ReactNode } from "react";
import { GaryClient, type AttachmentRef, type Connection, type Fetch, type Health, type Status } from "./api";
import { thisPc } from "./pcs";
import { WEB } from "./target";

export interface GaryState {
  client: GaryClient;
  connection: Connection;
  health: Health;
  status: Status | null;
  /** False while the daemon does not answer; the app keeps trying. */
  online: boolean;
  /** The web UI: signed in with a cookie instead of a saved token. */
  web: boolean;
  refreshStatus: () => Promise<void>;
  /** Bumped when something changed that lists should show (a session started, a turn ended). */
  version: number;
  touch: () => void;
  disconnect: () => void;
}

const GaryContext = createContext<GaryState | null>(null);

export function useGary(): GaryState {
  const state = useContext(GaryContext);
  if (!state) throw new Error("useGary outside GaryProvider");
  return state;
}

export function GaryProvider({
  connection,
  health,
  status: first,
  onDisconnect,
  fetchImpl,
  children,
}: {
  connection: Connection;
  health: Health;
  status: Status | null;
  onDisconnect: () => void;
  /** How requests are made; the web UI adds its CSRF header and notices a lost session. */
  fetchImpl?: Fetch;
  children: ReactNode;
}) {
  const client = useMemo(() => {
    const made = new GaryClient(connection, fetchImpl);
    if (!WEB) made.writtenOn = thisPc;
    return made;
  }, [connection, fetchImpl]);
  const [status, setStatus] = useState<Status | null>(first);
  const [online, setOnline] = useState(true);
  const [version, setVersion] = useState(0);
  const timer = useRef<number | undefined>(undefined);

  const refreshStatus = useCallback(async () => {
    try {
      setStatus(await client.status());
      setOnline(true);
    } catch {
      setOnline(false);
    }
  }, [client]);

  useEffect(() => {
    // Ask often while the daemon is away, so the app notices quickly when it is back.
    const tick = async () => {
      await refreshStatus();
      timer.current = window.setTimeout(tick, online ? 10_000 : 3_000);
    };
    timer.current = window.setTimeout(tick, online ? 10_000 : 3_000);
    return () => window.clearTimeout(timer.current);
  }, [refreshStatus, online]);

  const touch = useCallback(() => setVersion((v) => v + 1), []);

  const value = useMemo<GaryState>(
    () => ({
      client,
      connection,
      health,
      status,
      online,
      web: WEB,
      refreshStatus,
      version,
      touch,
      disconnect: onDisconnect,
    }),
    [client, connection, health, status, online, refreshStatus, version, touch, onDisconnect],
  );
  return <GaryContext.Provider value={value}>{children}</GaryContext.Provider>;
}

// --- routing -----------------------------------------------------------------------------------

/** The screens, the same in the app and the web UI. `#/sessions/<id>` (the web UI's read-only
 * view before it had chat) still opens that session's chat. */
export type Route =
  | { name: "home" }
  /** An orchestrator (`#/orchestrators/<id>`; without an id the one opened last), or one of its
   * sessions beside it (`#/orchestrators/<id>/<session>`). */
  | { name: "orchestrators"; id?: string | null; session?: string | null }
  /** Below API 40, Gary's own page (the one orchestrator), or one of his sessions opened from it
   * (`#/gary/<id>`). A newer Gary sends such a link on to the orchestrator it means. */
  | { name: "gary"; id?: string | null }
  | { name: "chat"; id: string | null; /** A new chat with this agent (`#/chat/@<agent>`). */ agent?: string }
  | { name: "jobs" }
  | { name: "skills" }
  | { name: "learning" }
  | { name: "vault" }
  | { name: "computer" }
  | { name: "themes" }
  /** The Artifacts page, or one artifact's full page (`#/artifacts/<id>`). */
  | { name: "artifacts"; id?: string | null }
  | { name: "memory"; session?: string | null }
  | { name: "settings"; /** One page of Settings (`#/settings/<section>`); unset: the first. */ section?: string };

export function parseRoute(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(safeDecode);
  switch (parts[0]) {
    case "orchestrators":
      return { name: "orchestrators", id: parts[1] ?? null, session: parts[2] ?? null };
    case "gary":
      return { name: "gary", id: parts[1] ?? null };
    case "chat":
    case "sessions":
      if (parts[1]?.startsWith("@")) return { name: "chat", id: null, agent: parts[1].slice(1) };
      return { name: "chat", id: parts[1] ?? null };
    case "memory":
      return { name: "memory", session: parts[1] ?? null };
    case "artifacts":
      return parts[1] ? { name: "artifacts", id: parts[1] } : { name: "artifacts" };
    case "settings":
      return parts[1] ? { name: "settings", section: parts[1] } : { name: "settings" };
    case "jobs":
    case "skills":
    case "learning":
    case "vault":
    case "computer":
    case "themes":
      return { name: parts[0] };
    default:
      return { name: "home" };
  }
}

/** Where a session opens from a list. An orchestrator has a page of its own, and from API 40 (every
 * session says whose it is) its sessions open there, beside it. API 38 and 39 (every session says
 * who made it) have Gary's one page. */
export function routeOf(session: {
  id: string;
  orchestrator?: boolean;
  made_by?: string;
  orchestrator_ref?: { id: string } | null;
}): Route {
  if (session.orchestrator_ref) return { name: "orchestrators", id: session.orchestrator_ref.id, session: session.id };
  if (session.orchestrator && session.orchestrator_ref !== undefined) return { name: "orchestrators", id: session.id };
  return session.orchestrator && session.made_by ? { name: "gary" } : { name: "chat", id: session.id };
}

function safeDecode(part: string): string {
  try {
    return decodeURIComponent(part);
  } catch {
    return part;
  }
}

export function routeHash(route: Route): string {
  if (route.name === "chat") {
    if (route.id) return `#/chat/${encodeURIComponent(route.id)}`;
    if (route.agent) return `#/chat/@${encodeURIComponent(route.agent)}`;
    return "#/chat";
  }
  if (route.name === "orchestrators") {
    const path = [route.id, route.id && route.session].filter(Boolean).map((id) => `/${encodeURIComponent(id as string)}`);
    return `#/orchestrators${path.join("")}`;
  }
  if (route.name === "gary") return route.id ? `#/gary/${encodeURIComponent(route.id)}` : "#/gary";
  if (route.name === "memory" && route.session) {
    return `#/memory/${encodeURIComponent(route.session)}`;
  }
  if (route.name === "artifacts" && route.id) {
    return `#/artifacts/${encodeURIComponent(route.id)}`;
  }
  if (route.name === "settings" && route.section) {
    return `#/settings/${encodeURIComponent(route.section)}`;
  }
  return route.name === "home" ? "#/" : `#/${route.name}`;
}

/** The route in the address bar; an old `#/sessions/...` link is rewritten to the chat it
 * names, without adding a step to the history. */
function readRoute(): Route {
  const route = parseRoute(window.location.hash);
  if (/^#\/?sessions/.test(window.location.hash)) {
    window.history.replaceState(null, "", routeHash(route));
  }
  return route;
}

export function useRoute(): [Route, (route: Route) => void] {
  const [route, setRoute] = useState(readRoute);
  useEffect(() => {
    const changed = () => setRoute(readRoute());
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);
  const go = useCallback((next: Route) => {
    window.location.hash = routeHash(next);
  }, []);
  return [route, go];
}

/** Text typed on Home, handed to the chat it opens so the chat can send it. */
export interface Handoff {
  text: string;
  /** Uploaded files that go with the first message. */
  attachments?: AttachmentRef[];
  /** The message was spoken in voice mode (sent with `voice: true`). */
  voice?: boolean;
  /** The language it was heard in (API 29). */
  language?: string;
}

let handoff: ({ sessionId: string } & Handoff) | null = null;

export function handOff(sessionId: string, message: Handoff): void {
  handoff = { sessionId, ...message };
}

export function takeHandoff(sessionId: string): Handoff | null {
  if (handoff?.sessionId !== sessionId) return null;
  const { text, attachments, voice, language } = handoff;
  handoff = null;
  return { text, attachments, voice, language };
}

/** The chat session opened last, for the Memory screen's "this session" filter. */
const LAST_CHAT = "gary.lastChat";

export function rememberChat(sessionId: string): void {
  try {
    sessionStorage.setItem(LAST_CHAT, sessionId);
  } catch {
    /* storage can be off; the filter then has no session to offer */
  }
}

/** A deleted session is no longer the chat to go back to. */
export function forgetChat(sessionId: string): void {
  try {
    if (sessionStorage.getItem(LAST_CHAT) === sessionId) sessionStorage.removeItem(LAST_CHAT);
  } catch {
    /* nothing kept, nothing to forget */
  }
}

export function lastChat(): string | null {
  try {
    return sessionStorage.getItem(LAST_CHAT);
  } catch {
    return null;
  }
}

/** Settings, on one section's page (`#/settings/<section>`). */
export function openSettings(go: (route: Route) => void, section: string): void {
  go({ name: "settings", section });
}
