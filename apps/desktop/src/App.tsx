/** Start: find the saved connection, check it, then show the app or the connection screen. */

import { useCallback, useEffect, useState } from "react";
import { UpdateBanner } from "./components/Updates";
import { ApiError, GaryClient, type Connection, type Health, type Status } from "./lib/api";
import { clearCache } from "./lib/cache";
import { GaryProvider } from "./lib/context";
import { connectionStore } from "./lib/settings";
import { UpdateProvider } from "./lib/updates";
import { Screens } from "./Screens";
import { Connect } from "./screens/Connect";

type State =
  | { phase: "loading" }
  | { phase: "connect"; initial: Connection | null; reason: string | null }
  | { phase: "ready"; connection: Connection; health: Health; status: Status | null };

const store = connectionStore();

export function App() {
  // Updates are checked whatever screen shows, even before a server is connected.
  return (
    <UpdateProvider>
      <Main />
      <UpdateBanner />
    </UpdateProvider>
  );
}

function Main() {
  const [state, setState] = useState<State>({ phase: "loading" });

  useEffect(() => {
    (async () => {
      const saved = await store.load().catch(() => null);
      if (!saved) {
        setState({ phase: "connect", initial: null, reason: null });
        return;
      }
      try {
        const { health, status } = await new GaryClient(saved).check(AbortSignal.timeout(8000));
        setState({ phase: "ready", connection: saved, health, status });
      } catch (error) {
        const message = error instanceof ApiError ? error.message : String(error);
        setState({ phase: "connect", initial: saved, reason: message });
      }
    })();
  }, []);

  const connected = useCallback(async (connection: Connection, health: Health, status: Status) => {
    const before = await store.load().catch(() => null);
    // another daemon: nothing the screens kept of the last one may show
    if (!before || before.url !== connection.url || before.token !== connection.token) clearCache();
    await store.save(connection);
    setState({ phase: "ready", connection, health, status });
  }, []);

  const disconnect = useCallback(async () => {
    const current = await store.load().catch(() => null);
    clearCache();
    await store.clear();
    setState({ phase: "connect", initial: current ? { ...current, token: "" } : null, reason: null });
  }, []);

  if (state.phase === "loading") return <div className="connect" />;
  if (state.phase === "connect") {
    return <Connect initial={state.initial} reason={state.reason} onConnected={connected} />;
  }
  return (
    <GaryProvider
      key={`${state.connection.url}|${state.connection.token}`}
      connection={state.connection}
      health={state.health}
      status={state.status}
      onDisconnect={disconnect}
    >
      <Screens onConnected={connected} />
    </GaryProvider>
  );
}
