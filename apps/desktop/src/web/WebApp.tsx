/**
 * The web UI: the desktop app's screens, chat included, served by gary serve under `/`. It signs
 * in with a session cookie (see lib/web) instead of the Connect screen, talks to the server that
 * handed out the page, and goes back to the sign-in page whenever the server no longer knows the
 * session.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, GaryClient, type Connection, type Health, type Status } from "../lib/api";
import { clearCache } from "../lib/cache";
import { GaryProvider } from "../lib/context";
import { currentSession, pageOrigin, signOut, webFetch, type WebSession } from "../lib/web";
import { Screens } from "../Screens";
import { Login } from "./Login";
import { part } from "../lib/parts";

type State =
  | { phase: "loading" }
  | { phase: "login"; reason: string | null }
  | { phase: "problem"; message: string }
  | { phase: "ready"; session: WebSession; health: Health; status: Status | null };

const CONNECTION: Connection = { url: pageOrigin(), token: "" };

export function WebApp() {
  const [state, setState] = useState<State>({ phase: "loading" });

  const expired = useCallback(() => {
    // signed out by time: what was kept of the session's data goes with it
    clearCache();
    setState((prev) =>
      prev.phase === "ready"
        ? { phase: "login", reason: "The session has ended. Sign in again." }
        : prev,
    );
  }, []);

  const enter = useCallback(
    async (session: WebSession) => {
      const client = new GaryClient(CONNECTION, webFetch(session.csrf, () => {}));
      try {
        const { health, status } = await client.check(AbortSignal.timeout(8000));
        setState({ phase: "ready", session, health, status });
      } catch (error) {
        if (error instanceof ApiError && error.kind === "unauthorized") {
          setState({ phase: "login", reason: null });
        } else {
          setState({ phase: "problem", message: (error as Error).message });
        }
      }
    },
    [],
  );

  useEffect(() => {
    (async () => {
      try {
        const session = await currentSession();
        if (session) await enter(session);
        else setState({ phase: "login", reason: null });
      } catch (error) {
        setState({ phase: "problem", message: (error as Error).message });
      }
    })();
  }, [enter]);

  const leave = useCallback(async () => {
    clearCache();
    await signOut();
    setState({ phase: "login", reason: "Signed out." });
  }, []);

  if (state.phase === "loading") return <div className="connect" />;
  if (state.phase === "login") {
    return <Login reason={state.reason} onSignedIn={(session) => void enter(session)} />;
  }
  if (state.phase === "problem") {
    return (
      <div className="connect">
        <div {...part("card")} className="card glass" data-testid="web-problem">
          <h1>Gary is not answering</h1>
          <div className="banner err">{state.message}</div>
          <div className="btns">
            <button {...part("button", "button-primary")} className="gen" onClick={() => window.location.reload()}>
              Try again
            </button>
          </div>
        </div>
      </div>
    );
  }
  return <Ready state={state} onExpired={expired} onSignOut={leave} />;
}

function Ready({
  state,
  onExpired,
  onSignOut,
}: {
  state: Extract<State, { phase: "ready" }>;
  onExpired: () => void;
  onSignOut: () => void;
}) {
  const fetchImpl = useMemo(() => webFetch(state.session.csrf, onExpired), [state.session.csrf, onExpired]);
  return (
    <GaryProvider
      connection={CONNECTION}
      health={state.health}
      status={state.status}
      onDisconnect={onSignOut}
      fetchImpl={fetchImpl}
    >
      <Screens expires={state.session.expires} />
    </GaryProvider>
  );
}
