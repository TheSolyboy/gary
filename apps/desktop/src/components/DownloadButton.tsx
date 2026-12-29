/**
 * The round download button, with what is happening on it: a ring along its edge while it loads
 * (a turning piece of it when the size is not known), a check once the file is saved, and on a
 * failure an arrow going round, with the reason under it: the same button tries again. A press
 * while it loads cancels.
 */

import type { ButtonHTMLAttributes } from "react";
import { cancelDownload, startDownload, useDownload, type Job } from "../lib/downloads";
import { Icon } from "./Icons";

export function DownloadButton({
  id,
  name,
  job,
  idle = "Download",
  label = `${idle} ${name}`,
  className = "att-save",
  ...rest
}: {
  /** What is downloaded: one of these at a time. */
  id: string;
  name: string;
  job: Job;
  idle?: string;
  label?: string;
} & ButtonHTMLAttributes<HTMLButtonElement> & { "data-testid"?: string }) {
  const now = useDownload(id);
  const phase = now?.phase;
  const loading = phase === "loading";
  const busy = loading || phase === "handed";
  const part = loading && now!.total ? Math.min(1, now!.received / now!.total) : null;
  const percent = part === null ? "" : ` ${Math.floor(part * 100)} %`;
  const words =
    phase === "loading"
      ? `Cancel download of ${name}${percent}`
      : phase === "handed"
        ? `The browser is downloading ${name}`
        : phase === "error"
          ? `Try again: ${label}`
          : label;
  const title = loading
    ? `Downloading${percent}. Press to cancel`
    : phase === "handed"
      ? "Your browser is downloading it"
      : phase === "error"
        ? "Try again"
        : phase === "done"
          ? now!.message
            ? `Saved to ${now!.message}`
            : "Saved"
          : idle;
  return (
    <>
      <button
        type="button"
        {...rest}
        className={`${className} dl${phase ? ` ${phase}` : ""}`}
        title={title}
        aria-label={words}
        aria-disabled={phase === "handed" || undefined}
        onClick={(event) => {
          event.stopPropagation();
          // the second click of a double click is no wish to cancel
          if (loading) return void (event.detail < 2 && cancelDownload(id));
          if (!busy) void startDownload(id, job);
        }}
      >
        <Icon name={loading ? "stop" : phase === "error" ? "refresh" : phase === "done" ? "check" : "download"} small />
        {busy && (
          <svg className={`dl-ring${part === null ? " turning" : ""}`} viewBox="0 0 30 30" aria-hidden="true">
            <circle className="dl-track" cx="15" cy="15" r="14" pathLength="100" />
            <circle
              className="dl-arc"
              cx="15"
              cy="15"
              r="14"
              pathLength="100"
              data-testid="download-ring"
              // a little of it at once, before the first byte has come
              strokeDasharray={`${part === null ? 25 : Math.max(3, part * 100)} 100`}
            />
          </svg>
        )}
      </button>
      <span className="dl-said" role="status">
        {loading ? `Downloading ${name}` : phase === "done" ? `${name} saved` : ""}
      </span>
      {phase === "error" && (
        <span className="dl-err" role="alert" data-testid="download-error">
          Download failed: {now!.message.replace(/\.$/, "")}. Press the button to try again.
        </span>
      )}
    </>
  );
}
