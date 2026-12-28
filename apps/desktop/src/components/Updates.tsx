/** The "update available" banner and the Updates card in Settings (desktop app only). */

import type { QuiffState } from "../lib/quiff";
import { useEffect, useState } from "react";
import { useUpdates } from "../lib/updates";
import { ago, bannerVisible, canSelfUpdate, fraction, megabytes, type UpdateState } from "../lib/updater";
import { SWEEP, pixelSweep } from "../lib/sweep";
import { Icon, Spinner } from "./Icons";
import { Quiff } from "./Quiff";
import { part } from "../lib/parts";

const UPDATE: QuiffState[] = ["waiting", "working", "error"];

function ProgressBar({ state }: { state: UpdateState }) {
  const part = fraction(state.progress);
  const got = state.progress?.got ?? 0;
  const total = state.progress?.total ?? null;
  return (
    <div className="upd-progress" data-testid="update-progress">
      <div
        className={`upd-bar${part === null ? " unknown" : ""}`}
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={part === null ? undefined : Math.round(part * 100)}
      >
        <i style={{ width: part === null ? undefined : `${(part * 100).toFixed(1)}%` }} />
      </div>
      <span className="mono">
        {state.phase === "downloading"
          ? total
            ? `${megabytes(got)} of ${megabytes(total)} MB`
            : `${megabytes(got)} MB`
          : state.phase === "installing"
            ? "Installing…"
            : "Restarting…"}
      </span>
    </div>
  );
}

/** A small card at the bottom right while an update is there, downloading or failed. */
export function UpdateBanner() {
  const { state, kind, install, later, openDownloadPage, enabled } = useUpdates();
  if (!enabled || !bannerVisible(state) || !state.update) return null;
  const { update } = state;
  const working = state.phase === "downloading" || state.phase === "installing" || state.phase === "restarting";
  const self = canSelfUpdate(kind);
  const failed = state.phase === "error" && state.failed === "install";
  return (
    <div
      className="upd-toast glass"
      role="status"
      aria-live="polite"
      data-testid="update-banner"
      ref={(el) => {
        // a pixel sweep once, as the card arrives
        if (!el || el.dataset.swept) return;
        el.dataset.swept = "1";
        pixelSweep(el, SWEEP.dark, 700);
      }}
    >
      <div className="upd-head">
        <Quiff state={failed ? "error" : working ? "working" : "waiting"} size="full" scale={1.5} whole headroom states={UPDATE} />
        <div className="upd-text">
          <b>Gary {update.version} is available</b>
          {update.note && <span className="upd-note">{update.note}</span>}
        </div>
      </div>
      {working && <ProgressBar state={state} />}
      {failed && <div className="upd-err">{state.error}</div>}
      {!self && !working && (
        <div className="upd-note">
          {kind === "windows-msi"
            ? "This copy came from the old .msi and can't update itself. Uninstall Gary, then install the .exe from the download page once; after that it updates itself."
            : "This copy was installed as a package and can't update itself."}
        </div>
      )}
      {!working && (
        <div className="btns">
          <span className="grow" />
          <button type="button" {...part("button")} className="ab" onClick={later} data-testid="update-later">
            Later
          </button>
          {self ? (
            <button type="button" {...part("button", "button-primary")} className="gen" onClick={install} data-testid="update-now">
              <Icon name="down" small />
              {failed ? "Try again" : "Update now"}
            </button>
          ) : (
            <button type="button" {...part("button", "button-primary")} className="gen" onClick={openDownloadPage} data-testid="update-download">
              <Icon name="globe" small />
              Download page
            </button>
          )}
        </div>
      )}
    </div>
  );
}

const KIND_WORDS: Record<string, string> = {
  appimage: "AppImage, updates itself",
  windows: "Windows installer, updates itself",
  macos: "macOS app, updates itself",
  "linux-package": "a system package (.deb), can't update itself",
  "windows-msi": "old .msi install, can't update itself: reinstall once with the .exe",
  unknown: "unknown",
};

/** Settings: the version, the last check and its result, and the button. */
export function UpdatesSection() {
  const { state, version, kind, check, install, openDownloadPage, enabled } = useUpdates();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);
  const self = canSelfUpdate(kind);
  const working = state.phase === "downloading" || state.phase === "installing" || state.phase === "restarting";

  let result: { cls: string; text: string } | null = null;
  if (!enabled) result = { cls: "busy", text: "Updates only work in the installed app." };
  else if (state.phase === "checking") result = { cls: "busy", text: "Checking GitHub for a new version …" };
  else if (state.phase === "current") result = { cls: "ok", text: "You're up to date." };
  else if (state.update && (state.phase === "available" || working || state.failed === "install"))
    result = { cls: "ok", text: `Gary ${state.update.version} is available.` };
  if (state.error) result = { cls: "bad", text: state.error };

  return (
    <section {...part("card")} className="glass" data-testid="settings-updates">
      <h2>Updates</h2>
      <p>
        Gary checks for a new version when it starts and every six hours, and asks before it
        installs one.
      </p>
      <div className="kv">
        <span>This version</span>
        <b className="mono" data-testid="update-version">
          {version ?? "–"}
        </b>
      </div>
      <div className="kv">
        <span>Installed as</span>
        <b>{KIND_WORDS[kind] ?? kind}</b>
      </div>
      <div className="kv">
        <span>Last checked</span>
        <b data-testid="update-last-check">
          {state.lastCheck ? `${new Date(state.lastCheck).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · ${ago(state.lastCheck, now)}` : "not yet"}
        </b>
      </div>
      {result && (
        <div className={`result ${result.cls}`} role="status" data-testid="update-result">
          {state.phase === "checking" ? <Spinner /> : <i className={`${result.cls === "bad" ? "errd" : "okd"} dot`} />}
          <div>{result.text}</div>
        </div>
      )}
      {working && <ProgressBar state={state} />}
      {!self && enabled && kind !== "unknown" && (
        <p className="fine" style={{ marginTop: 10 }}>
          A .deb install is managed by the system, so Gary can't replace it. Get each new version
          from the download page and install it over this one.
        </p>
      )}
      <div className="btns" style={{ marginTop: 14 }}>
        <button
          type="button"
          {...part("button")} className="ab"
          onClick={check}
          disabled={!enabled || state.phase === "checking" || working}
          data-testid="update-check"
        >
          <Icon name="refresh" small />
          Check for updates
        </button>
        <button type="button" {...part("button")} className="ab" onClick={openDownloadPage} disabled={!enabled}>
          <Icon name="globe" small />
          Download page
        </button>
        <span className="grow" />
        {self && state.update && (state.phase === "available" || state.failed) && !working && (
          <button type="button" {...part("button", "button-primary")} className="gen" onClick={install} data-testid="settings-update-now">
            <Icon name="down" small />
            Update to {state.update.version}
          </button>
        )}
      </div>
    </section>
  );
}
