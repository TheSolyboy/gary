/**
 * Self-updates in the desktop app: one `Updater` for the whole app, started after the first
 * paint, and a hook for the banner and Settings. The web UI never mounts this.
 */

import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { isTauri } from "./settings";
import { initialState, schedule, tauriBackend, Updater, type Backend, type InstallKind, type UpdateState } from "./updater";

interface Updates {
  state: UpdateState;
  /** The running app's version, once known. */
  version: string | null;
  kind: InstallKind;
  /** False outside the Tauri app (dev server, tests): there is nothing to update. */
  enabled: boolean;
  check(): void;
  install(): void;
  later(): void;
  openDownloadPage(): void;
}

const disabled: Updates = {
  state: initialState,
  version: null,
  kind: "unknown",
  enabled: false,
  check: () => undefined,
  install: () => undefined,
  later: () => undefined,
  openDownloadPage: () => undefined,
};

const UpdatesContext = createContext<Updates>(disabled);

export function useUpdates(): Updates {
  return useContext(UpdatesContext);
}

export function UpdateProvider({ children, backend }: { children: ReactNode; backend?: Backend }) {
  const real = useMemo(() => backend ?? (isTauri() ? tauriBackend() : null), [backend]);
  const updater = useMemo(() => (real ? new Updater(real) : null), [real]);
  const [state, setState] = useState<UpdateState>(initialState);
  const [version, setVersion] = useState<string | null>(null);
  const [kind, setKind] = useState<InstallKind>("unknown");

  useEffect(() => {
    if (!updater || !real) return;
    const off = updater.subscribe(setState);
    void real.currentVersion().then(setVersion, () => undefined);
    void real.installKind().then(setKind, () => undefined);
    // The first check waits a few seconds so it never competes with the first paint.
    const stop = schedule(updater);
    return () => {
      off();
      stop();
    };
  }, [updater, real]);

  const value = useMemo<Updates>(() => {
    if (!updater || !real) return disabled;
    return {
      state,
      version,
      kind,
      enabled: true,
      check: () => void updater.check(),
      install: () => void updater.install(),
      later: () => updater.later(),
      openDownloadPage: () => void real.openDownloadPage().catch(() => undefined),
    };
  }, [updater, real, state, version, kind]);

  return <UpdatesContext.Provider value={value}>{children}</UpdatesContext.Provider>;
}
