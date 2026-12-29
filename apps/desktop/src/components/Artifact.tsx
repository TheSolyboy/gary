/**
 * Artifacts on screen: the card in the transcript, the viewer (the chat's side panel and the
 * Artifacts page's full page share it), and the sandboxed frame an html or svg artifact runs in.
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import type { ArtifactDetail, ArtifactSummary } from "../lib/api";
import {
  ARTIFACTS_KEY,
  SANDBOX,
  download,
  fenced,
  fileName,
  framed,
  kindChip,
  kindIcon,
  mimeType,
  openOutside,
  stepVersion,
} from "../lib/artifacts";
import { cacheKey, invalidate } from "../lib/cache";
import { useGary, type Route } from "../lib/context";
import { useCached } from "../lib/hooks";
import { ago } from "../lib/strings";
import type { ArtifactItem } from "../lib/transcript";
import { askGary, type Ask } from "./Guard";
import { DownloadButton } from "./DownloadButton";
import { Icon, Spinner } from "./Icons";
import { Markdown } from "./Markdown";
import { part } from "../lib/parts";

/** The artifact tool's call in the transcript: what it made, and a click opens it. */
export function ArtifactCard({
  item,
  onOpen,
  open = false,
}: {
  item: ArtifactItem;
  onOpen?: (id: string, version?: number) => void;
  /** It is the one the panel shows now. */
  open?: boolean;
}) {
  const writing = item.status === "writing" || item.status === "running";
  const ready = item.status === "ok" && item.id;
  const kind = item.artifactKind;
  const title = item.title || (item.action === "update" ? "Changing an artifact" : "A new artifact");
  const line = writing
    ? item.action === "update"
      ? "writing the new version…"
      : "writing…"
    : item.status === "error"
      ? item.error || "could not be saved"
      : item.excerpt || (item.action === "update" ? "a new version" : "");
  return (
    <button
      className={`art-card glass${open ? " on" : ""}${writing ? " busy" : ""}${item.status === "error" ? " bad" : ""}`}
      onClick={() => ready && onOpen?.(item.id!, item.version)}
      disabled={!ready || !onOpen}
      data-testid="artifact-card"
      data-state={item.status}
      data-artifact={item.id ?? ""}
      title={ready ? "Open it beside the chat" : undefined}
    >
      <span className={`art-kind k-${kind || "x"}`} aria-hidden="true">
        <Icon name={kindIcon(kind)} small />
      </span>
      <span className="art-text">
        <b>{title}</b>
        <span className={`art-line${writing ? " writing" : ""}`} data-testid="artifact-line">
          {line}
        </span>
      </span>
      <span className="art-meta">
        {kind && <i className="chip idle">{kindChip(kind, item.language)}</i>}
        {item.version ? <i className="chip run">v{item.version}</i> : null}
      </span>
    </button>
  );
}

/** What Gary asks before an artifact is deleted, while a theme's stylesheet is worn (Guard.tsx). */
export function deleteAsk(title: string): Ask {
  return { title: "Delete this artifact and every version of it?", lines: [title, "It cannot be brought back."], yes: "Delete", danger: true };
}

/** One html or svg version in its own sandboxed document (the daemon's /raw). */
export function ArtifactFrame({
  src,
  title,
  thumb = false,
}: {
  src: string;
  title: string;
  /** A small picture on the Artifacts page: not interactive. */
  thumb?: boolean;
}) {
  return (
    <iframe
      className={thumb ? "art-thumb-frame" : "art-frame"}
      src={src}
      title={title}
      // never allow-same-origin: the artifact's code must not reach the app, its token or cookie
      sandbox={SANDBOX}
      referrerPolicy="no-referrer"
      loading="lazy"
      tabIndex={thumb ? -1 : undefined}
      aria-hidden={thumb ? true : undefined}
      data-testid={thumb ? "artifact-thumb-frame" : "artifact-frame"}
    />
  );
}

export interface ViewerProps {
  id: string;
  /** The version to show; null: the newest. */
  version: number | null;
  onVersion: (version: number | null) => void;
  go: (route: Route) => void;
  /** The panel beside a chat: a Close button and a link to the full page. */
  onClose?: () => void;
  /** The full page: rename, pin, delete and the link back to the chat. */
  full?: boolean;
  /** Told after a rename, a pin or a delete. */
  onChanged?: (change: "deleted" | "changed") => void;
}

/** One artifact: header with its controls, then the preview or the code. */
export function ArtifactViewer({ id, version, onVersion, go, onClose, full = false, onChanged }: ViewerProps) {
  const { client } = useGary();
  const key = cacheKey(client, `${ARTIFACTS_KEY}one:${id}:${version ?? "newest"}`);
  const loaded = useCached(key, () => client.artifact(id, version), [client, id, version]);
  const [mode, setMode] = useState<"preview" | "code">("preview");
  const [copied, setCopied] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const detail = loaded.data && loaded.data.id === id ? loaded.data : null;

  if (!detail) {
    return (
      <div className="art-view" data-testid="artifact-viewer">
        <div className="art-empty">
          {loaded.error ? (
            <>
              <p className="fine err">{loaded.error.message}</p>
              {onClose && (
                <button {...part("button")} className="ab sm" onClick={onClose}>
                  Close
                </button>
              )}
            </>
          ) : (
            <Spinner />
          )}
        </div>
      </div>
    );
  }

  const textOnly = detail.kind === "code";
  const showCode = textOnly || mode === "code";
  const step = stepVersion(detail.shown, detail.version);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(detail.content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setProblem("The clipboard is not available here.");
    }
  };
  const changed = (change: "deleted" | "changed") => {
    invalidate(cacheKey(client, ARTIFACTS_KEY));
    onChanged?.(change);
  };

  return (
    <div className={`art-view${full ? " full" : ""}`} data-testid="artifact-viewer" data-kind={detail.kind}>
      <header className="art-head">
        <div className="art-row">
          <div className="art-title">
            <span className={`art-kind k-${detail.kind}`} aria-hidden="true">
              <Icon name={kindIcon(detail.kind)} small />
            </span>
            <b title={detail.title} data-testid="artifact-title">
              {detail.title}
            </b>
            <i className="chip idle">{kindChip(detail.kind, detail.language)}</i>
          </div>
          {onClose && (
            <div className="art-tools">
              <ToolButton icon="fit" label="Open full page" onClick={() => go({ name: "artifacts", id: detail.id })} testId="artifact-full" />
              <ToolButton icon="x" label="Close" onClick={onClose} testId="artifact-close" />
            </div>
          )}
        </div>
        <div className="art-row">
          <span className="art-versions" data-testid="artifact-versions">
            <button
              {...part("button", "button-icon")} className="ab icon sm"
              aria-label="Older version"
              title="Older version"
              disabled={step.prev === null}
              onClick={() => step.prev !== null && onVersion(step.prev)}
              data-testid="artifact-prev"
            >
              <Icon name="back" small />
            </button>
            <span className="mono" data-testid="artifact-version">
              v{detail.shown} of {detail.version}
            </span>
            <button
              {...part("button", "button-icon")} className="ab icon sm"
              aria-label="Newer version"
              title="Newer version"
              disabled={step.next === null}
              onClick={() => step.next !== null && onVersion(step.next === detail.version ? null : step.next)}
              data-testid="artifact-next"
            >
              <Icon name="chevron" small />
            </button>
          </span>
          {!textOnly && (
            <span className="seg sm" role="group" aria-label="Show">
              <button className={mode === "preview" ? "on" : ""} onClick={() => setMode("preview")} data-testid="artifact-preview">
                Preview
              </button>
              <button className={mode === "code" ? "on" : ""} onClick={() => setMode("code")} data-testid="artifact-code">
                Code
              </button>
            </span>
          )}
          <span className="art-tools end">
            <ToolButton icon={copied ? "check" : "copy"} label={copied ? "Copied" : "Copy"} onClick={() => void copy()} testId="artifact-copy" />
            <DownloadButton
              id={`artifact:${detail.id}:${detail.shown}`}
              name={fileName(detail.title, detail.kind, detail.language)}
              label="Download"
              className="ab icon sm"
              data-testid="artifact-download"
              job={async () => ({
                saved: (await download(detail.content, fileName(detail.title, detail.kind, detail.language), mimeType(detail.kind))) ?? "",
              })}
            />
            <ToolButton
              icon="external"
              label="Open in a new tab"
              onClick={() => void openOutside(client.artifactUrl(detail, detail.shown))}
              testId="artifact-tab"
            />
          </span>
        </div>
      </header>
      {full && <FullBar detail={detail} go={go} onChanged={changed} onProblem={setProblem} />}
      {problem && (
        <p className="fine err art-problem" role="alert">
          {problem}
        </p>
      )}
      <div className={`art-body${showCode ? " code" : ""} k-${detail.kind}`} data-testid="artifact-body" data-mode={showCode ? "code" : "preview"}>
        {showCode ? (
          <Markdown source={fenced(detail.content, detail.kind === "code" ? detail.language : detail.kind === "svg" ? "xml" : detail.kind)} />
        ) : framed(detail.kind) ? (
          <ArtifactFrame key={`${detail.id}:${detail.shown}`} src={client.artifactUrl(detail, detail.shown, true)} title={detail.title} />
        ) : (
          <div className="art-doc">
            <Markdown source={detail.content} />
          </div>
        )}
      </div>
    </div>
  );
}

function ToolButton({ icon, label, onClick, testId }: { icon: string; label: string; onClick: () => void; testId: string }) {
  return (
    <button {...part("button", "button-icon")} className="ab icon sm" aria-label={label} title={label} onClick={onClick} data-testid={testId}>
      <Icon name={icon} small />
    </button>
  );
}

/** The full page's own row: where it came from, rename, pin and delete (confirmed inline). */
function FullBar({
  detail,
  go,
  onChanged,
  onProblem,
}: {
  detail: ArtifactDetail;
  go: (route: Route) => void;
  onChanged: (change: "deleted" | "changed") => void;
  onProblem: (text: string | null) => void;
}) {
  const { client } = useGary();
  const [naming, setNaming] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const act = async (work: () => Promise<unknown>, change: "deleted" | "changed", ask?: Ask) => {
    setBusy(true);
    onProblem(null);
    try {
      if (ask && !(await askGary(ask))) return;
      await work();
      onChanged(change);
    } catch (error) {
      onProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const rename = () => {
    const title = (naming ?? "").trim();
    if (!title || title === detail.title) return setNaming(null);
    void act(() => client.changeArtifact(detail.id, { title }), "changed").then(() => setNaming(null));
  };
  return (
    <div className="art-bar">
      <span className="mut art-from">
        {detail.session_id && detail.session_title !== null ? (
          <button {...part("button")} className="ab sm" onClick={() => go({ name: "chat", id: detail.session_id })} data-testid="artifact-open-chat">
            <Icon name="chat" small />
            Open chat
          </button>
        ) : (
          <span className="chip idle" data-testid="artifact-chat-gone">
            {detail.session_id ? "chat deleted" : "no chat"}
          </span>
        )}
        <span>
          changed {ago(detail.updated_at)} · {detail.versions} {detail.versions === 1 ? "version" : "versions"}
        </span>
      </span>
      <span className="art-actions">
        {naming !== null ? (
          <span className="art-rename">
            <input
              className="finput"
              value={naming}
              autoFocus
              aria-label="New title"
              onChange={(e) => setNaming(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") rename();
                if (e.key === "Escape") setNaming(null);
              }}
              data-testid="artifact-rename-input"
            />
            <button {...part("button", "button-primary")} className="gen sm" onClick={rename} disabled={busy} data-testid="artifact-rename-save">
              Save
            </button>
          </span>
        ) : (
          <button {...part("button")} className="ab sm" onClick={() => setNaming(detail.title)} data-testid="artifact-rename">
            <Icon name="pen" small />
            Rename
          </button>
        )}
        <button
          {...part("button")} className="ab sm"
          disabled={busy}
          onClick={() => void act(() => client.changeArtifact(detail.id, { pinned: !detail.pinned }), "changed")}
          data-testid="artifact-pin"
        >
          <Icon name="pin" small />
          {detail.pinned ? "Unpin" : "Pin"}
        </button>
        {asking ? (
          <span className="art-confirm" role="alert" data-testid="artifact-delete-confirm">
            Delete it and every version?
            <button {...part("button", "button-danger")} className="ab sm danger solid" disabled={busy} onClick={() => void act(() => client.deleteArtifact(detail.id), "deleted", deleteAsk(detail.title))} data-testid="artifact-delete-yes">
              Delete
            </button>
            <button {...part("button")} className="ab sm" onClick={() => setAsking(false)}>
              Keep
            </button>
          </span>
        ) : (
          <button {...part("button", "button-danger")} className="ab sm danger" onClick={() => setAsking(true)} data-testid="artifact-delete">
            <Icon name="trash" small />
            Delete
          </button>
        )}
      </span>
    </div>
  );
}

/** A card's picture on the Artifacts page: html and svg as a small frame, made only once the
 * card is on screen; markdown and code as their first lines. */
export function ArtifactThumb({ artifact, children }: { artifact: ArtifactSummary; children?: ReactNode }) {
  const { client } = useGary();
  const box = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    if (!framed(artifact.kind) || seen) return;
    const el = box.current;
    if (!el || typeof IntersectionObserver === "undefined") {
      setSeen(true);
      return;
    }
    const watch = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        setSeen(true);
        watch.disconnect();
      }
    }, { rootMargin: "120px" });
    watch.observe(el);
    return () => watch.disconnect();
  }, [artifact.kind, seen]);
  return (
    <div className={`art-thumb k-${artifact.kind}`} ref={box} data-testid="artifact-thumb">
      {framed(artifact.kind) ? (
        seen ? (
          <ArtifactFrame src={client.artifactUrl(artifact, artifact.version, true)} title={artifact.title} thumb />
        ) : null
      ) : (
        <pre className="art-head-lines">{artifact.head ?? artifact.excerpt}</pre>
      )}
      {children}
    </div>
  );
}
