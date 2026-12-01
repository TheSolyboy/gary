/**
 * The desktop app updates itself.
 *
 * Builds are signed in CI and published as GitHub releases (https://github.com/TheSolyboy/gary/releases), with
 * `latest.json` in Tauri's static update format next to the installers. The app checks a
 * few seconds after it starts and every six hours, never blocking anything. When a newer version
 * is there it shows a banner; nothing is downloaded until the user says **Update now**. **Later**
 * hides the banner until a newer version shows up or the app starts again.
 *
 * The state machine (`reduce`) is plain data so it can be tested without Tauri; `Updater` runs
 * it against a `Backend`, which is the updater plugin in the real app (`tauriBackend`).
 */

export const DOWNLOAD_PAGE = "https://github.com/TheSolyboy/gary/releases/latest";
export const CHECK_EVERY_MS = 6 * 60 * 60 * 1000;
/** How long after start the first check waits, so the UI has painted and settled. */
export const FIRST_CHECK_MS = 4000;

/**
 * How this copy was installed. An AppImage, the Windows installers and the macOS app replace
 * themselves; a .deb (or any package the system manages) can't, so it only gets a link.
 */
export type InstallKind = "appimage" | "linux-package" | "windows" | "windows-msi" | "macos" | "unknown";

export function canSelfUpdate(kind: InstallKind): boolean {
  return kind === "appimage" || kind === "windows" || kind === "macos";
}

export interface UpdateInfo {
  version: string;
  /** The first line of the release notes, if there are any. */
  note: string;
  date?: string;
}

export interface Progress {
  got: number;
  total: number | null;
}

export type Phase =
  | "idle" // not checked yet
  | "checking"
  | "current" // up to date
  | "available"
  | "downloading"
  | "installing"
  | "restarting"
  | "error";

export interface UpdateState {
  phase: Phase;
  /** The newest version the server offers, once a check found one. */
  update: UpdateInfo | null;
  progress: Progress | null;
  /** Plain words for the last failure. */
  error: string | null;
  /** Whether the last failure was the check or the install. */
  failed: "check" | "install" | null;
  /** When the last check finished (ms since the epoch), whatever its result. */
  lastCheck: number | null;
  /** The version the user said **Later** to: no banner for it this run. */
  later: string | null;
}

export const initialState: UpdateState = {
  phase: "idle",
  update: null,
  progress: null,
  error: null,
  failed: null,
  lastCheck: null,
  later: null,
};

export type UpdateEvent =
  | { type: "check" }
  | { type: "none"; at: number }
  | { type: "found"; update: UpdateInfo; at: number }
  | { type: "check-failed"; error: string; at: number }
  | { type: "later" }
  | { type: "download"; total: number | null }
  | { type: "chunk"; bytes: number }
  | { type: "installing" }
  | { type: "restarting" }
  | { type: "install-failed"; error: string };

const BUSY: Phase[] = ["downloading", "installing", "restarting"];

export function busy(state: UpdateState): boolean {
  return BUSY.includes(state.phase);
}

export function reduce(state: UpdateState, event: UpdateEvent): UpdateState {
  switch (event.type) {
    case "check":
      // A check never interrupts an update that is running.
      if (busy(state)) return state;
      return { ...state, phase: "checking", error: null, failed: null };
    case "none":
      if (busy(state)) return state;
      return { ...state, phase: "current", update: null, lastCheck: event.at, error: null };
    case "found":
      if (busy(state)) return state;
      return {
        ...state,
        phase: "available",
        update: event.update,
        lastCheck: event.at,
        error: null,
        failed: null,
        // A newer version than the one put off shows again.
        later: state.later === event.update.version ? state.later : null,
      };
    case "check-failed":
      if (busy(state)) return state;
      // A failed check keeps an update it already knows about.
      return {
        ...state,
        phase: state.update ? "available" : "error",
        error: event.error,
        failed: "check",
        lastCheck: event.at,
      };
    case "later":
      if (!state.update || busy(state)) return state;
      return { ...state, later: state.update.version, phase: "available", error: null, failed: null };
    case "download":
      if (!state.update) return state;
      return {
        ...state,
        phase: "downloading",
        progress: { got: 0, total: event.total && event.total > 0 ? event.total : null },
        error: null,
        failed: null,
      };
    case "chunk":
      if (state.phase !== "downloading" || !state.progress) return state;
      return { ...state, progress: { ...state.progress, got: state.progress.got + event.bytes } };
    case "installing":
      return { ...state, phase: "installing" };
    case "restarting":
      return { ...state, phase: "restarting" };
    case "install-failed":
      return { ...state, phase: "error", error: event.error, failed: "install", progress: null };
  }
}

/** Whether the banner shows: an update is there, or one is being installed, unless put off. */
export function bannerVisible(state: UpdateState): boolean {
  if (!state.update) return false;
  if (busy(state)) return true;
  if (state.phase === "error" && state.failed === "install") return true;
  return state.phase === "available" && state.later !== state.update.version;
}

/** 0..1, or null while the size is unknown. */
export function fraction(progress: Progress | null): number | null {
  if (!progress || !progress.total) return null;
  return Math.max(0, Math.min(1, progress.got / progress.total));
}

export function megabytes(bytes: number): string {
  return (bytes / 1048576).toFixed(1);
}

/** The first non-empty line of release notes, without markdown list or heading marks. */
export function firstLine(notes: string | undefined | null): string {
  for (const raw of (notes ?? "").split(/\r?\n/)) {
    const line = raw.replace(/^\s*(#+|[-*•]|\d+[.)])\s*/, "").trim();
    if (line) return line.length > 140 ? `${line.slice(0, 139)}…` : line;
  }
  return "";
}

/** Turns what the updater plugin throws into a sentence for people. */
export function plainError(error: unknown): string {
  const text = (error instanceof Error ? error.message : String(error ?? "")).trim();
  const low = text.toLowerCase();
  if (/signature|minisign|public key|pubkey/.test(low)) {
    return "The update's signature didn't match Gary's key, so it was not installed.";
  }
  if (/timed? ?out|timeout/.test(low)) {
    return "The update server took too long to answer. Try again later.";
  }
  if (/dns|resolve|connect|network|unreachable|offline|error sending request|tcp|tls|certificate/.test(low)) {
    return "Couldn't reach the update server (GitHub). Check the internet connection.";
  }
  if (/status code|404|403|500|502|503|http/.test(low)) {
    return "The update server answered with an error. Try again later.";
  }
  if (/could not fetch a valid release json|release json|json|parse|deserializ/.test(low)) {
    return "The update server sent something Gary couldn't read. Try again later.";
  }
  if (/permission|access is denied|read-only|eacces|os error 13/.test(low)) {
    return "Gary isn't allowed to replace its own files here. Download the new version instead.";
  }
  if (/not supported|unsupported|appimage/.test(low)) {
    return "This copy of Gary can't update itself. Download the new version instead.";
  }
  return text ? `The update failed: ${text}` : "The update failed for an unknown reason.";
}

/** "just now", "5 minutes ago", "3 hours ago", or the date. */
export function ago(at: number, now: number): string {
  const s = Math.max(0, Math.round((now - at) / 1000));
  if (s < 45) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} minute${m === 1 ? "" : "s"} ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} hour${h === 1 ? "" : "s"} ago`;
  return new Date(at).toLocaleDateString();
}

// ---- running it -----------------------------------------------------------------------------

export interface PendingUpdate {
  version: string;
  body?: string;
  date?: string;
  downloadAndInstall(onEvent: (event: DownloadEvent) => void): Promise<void>;
  close?(): Promise<void>;
}

export type DownloadEvent =
  | { event: "Started"; data: { contentLength?: number } }
  | { event: "Progress"; data: { chunkLength: number } }
  | { event: "Finished" };

export interface Backend {
  currentVersion(): Promise<string>;
  installKind(): Promise<InstallKind>;
  check(): Promise<PendingUpdate | null>;
  relaunch(): Promise<void>;
  openDownloadPage(): Promise<void>;
}

type Listener = (state: UpdateState) => void;

/** Runs the state machine against a backend; the React side subscribes to it. */
export class Updater {
  state: UpdateState = initialState;
  private pending: PendingUpdate | null = null;
  private listeners = new Set<Listener>();
  private checking: Promise<void> | null = null;

  constructor(
    private backend: Backend,
    private now: () => number = Date.now,
  ) {}

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  private send(event: UpdateEvent) {
    const next = reduce(this.state, event);
    if (next === this.state) return;
    this.state = next;
    for (const listener of this.listeners) listener(next);
  }

  /** Asks the server. A check while one runs waits for that one instead of starting another. */
  check(): Promise<void> {
    if (busy(this.state)) return Promise.resolve();
    this.checking ??= this.runCheck().finally(() => {
      this.checking = null;
    });
    return this.checking;
  }

  private async runCheck() {
    this.send({ type: "check" });
    try {
      const update = await this.backend.check();
      const old = this.pending;
      this.pending = update;
      if (old && old !== update) void old.close?.().catch(() => undefined);
      if (!update) {
        this.send({ type: "none", at: this.now() });
        return;
      }
      this.send({
        type: "found",
        update: { version: update.version, note: firstLine(update.body), date: update.date },
        at: this.now(),
      });
    } catch (error) {
      this.send({ type: "check-failed", error: plainError(error), at: this.now() });
    }
  }

  later() {
    this.send({ type: "later" });
  }

  /** Downloads, installs and restarts. On Windows the installer closes the app itself. */
  async install() {
    const update = this.pending;
    if (!update || busy(this.state)) return;
    this.send({ type: "download", total: null });
    try {
      await update.downloadAndInstall((event) => {
        if (event.event === "Started") this.send({ type: "download", total: event.data.contentLength ?? null });
        else if (event.event === "Progress") this.send({ type: "chunk", bytes: event.data.chunkLength });
        else this.send({ type: "installing" });
      });
      this.send({ type: "installing" });
      this.send({ type: "restarting" });
      await this.backend.relaunch();
    } catch (error) {
      this.send({ type: "install-failed", error: plainError(error) });
    }
  }
}

/** Checks soon after start and then every `every` ms; returns a stop function. */
export function schedule(
  updater: Pick<Updater, "check">,
  timers: { setTimeout: typeof setTimeout; setInterval: typeof setInterval; clearTimeout: typeof clearTimeout; clearInterval: typeof clearInterval } = globalThis,
  first = FIRST_CHECK_MS,
  every = CHECK_EVERY_MS,
): () => void {
  const start = timers.setTimeout(() => void updater.check(), first);
  const repeat = timers.setInterval(() => void updater.check(), every);
  return () => {
    timers.clearTimeout(start);
    timers.clearInterval(repeat);
  };
}

/** The updater plugin, loaded on first use (only the Tauri build ever calls this). */
export function tauriBackend(): Backend {
  return {
    async currentVersion() {
      const { getVersion } = await import("@tauri-apps/api/app");
      return getVersion();
    },
    async installKind() {
      const { invoke } = await import("@tauri-apps/api/core");
      try {
        return (await invoke<InstallKind>("update_kind")) ?? "unknown";
      } catch {
        return "unknown";
      }
    },
    async check() {
      const { check } = await import("@tauri-apps/plugin-updater");
      return (await check({ timeout: 30_000 })) as PendingUpdate | null;
    },
    async relaunch() {
      const { relaunch } = await import("@tauri-apps/plugin-process");
      await relaunch();
    },
    async openDownloadPage() {
      const { openUrl } = await import("@tauri-apps/plugin-opener");
      await openUrl(DOWNLOAD_PAGE);
    },
  };
}
