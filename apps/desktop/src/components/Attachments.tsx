/** Files with a message: chips with a thumbnail or an icon, name and size. */

import { useEffect, useState } from "react";
import type { AttachmentRef } from "../lib/api";
import { size } from "../lib/attach";
import { useGary } from "../lib/context";
import { Icon, Spinner } from "./Icons";

// Thumbnails already in this window: uploads made here (their local preview) and files fetched
// from the daemon once. Keyed by attachment id, which is unique across sessions.
const previews = new Map<string, string>();

/** A picture of an upload made in this window, so the sent message shows it at once. */
export function rememberPreview(id: string, url: string) {
  previews.set(id, url);
}

function iconFor(kind: string): string {
  return kind === "image" ? "image" : kind === "file" ? "folder" : "file";
}

export function Thumb({ file, sessionId }: { file: AttachmentRef; sessionId: string | null }) {
  const { client } = useGary();
  const [url, setUrl] = useState<string | null>(() => previews.get(file.id) ?? null);
  useEffect(() => {
    if (url || file.kind !== "image" || !sessionId) return;
    const controller = new AbortController();
    client
      .attachment(sessionId, file.id, controller.signal)
      .then((blob) => {
        const made = URL.createObjectURL(blob);
        previews.set(file.id, made);
        setUrl(made);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [client, file.id, file.kind, sessionId, url]);
  if (file.kind === "image" && url) return <img className="att-img" src={url} alt="" draggable={false} />;
  return (
    <span className={`att-ic ${file.kind}`}>
      {file.kind === "pdf" ? <b>PDF</b> : <Icon name={iconFor(file.kind)} small />}
    </span>
  );
}

/** The files of a sent message. An image opens big on a click. */
export function Attachments({
  files,
  sessionId,
  big: large = false,
}: {
  files: AttachmentRef[];
  sessionId: string | null;
  /** Files the model sent: images at full width of the answer, not as thumbnails. */
  big?: boolean;
}) {
  const [big, setBig] = useState<AttachmentRef | null>(null);
  useEffect(() => {
    if (!big) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setBig(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [big]);
  return (
    <div className={large ? "atts from-gary" : "atts sent"} data-testid="message-attachments">
      {files.map((file) =>
        file.kind === "image" ? (
          <button
            key={file.id}
            className="att-photo"
            title={`${file.name} · ${size(file.size)}`}
            onClick={() => setBig(file)}
            data-testid="attachment"
            data-kind={file.kind}
          >
            <Thumb file={file} sessionId={sessionId} />
          </button>
        ) : (
          <div key={file.id} className="att glass" title={file.name} data-testid="attachment" data-kind={file.kind}>
            <Thumb file={file} sessionId={sessionId} />
            <span className="att-n">{file.name}</span>
            <em className="mono">{size(file.size)}</em>
          </div>
        ),
      )}
      {big && (
        <div className="lightbox" onClick={() => setBig(null)} role="dialog" aria-label={big.name}>
          <figure onClick={(e) => e.stopPropagation()}>
            <Thumb file={big} sessionId={sessionId} />
            <figcaption>
              {big.name} <em className="mono">{size(big.size)}</em>
            </figcaption>
          </figure>
        </div>
      )}
    </div>
  );
}

export interface PendingFile {
  key: string;
  name: string;
  size: number;
  kind: string;
  preview: string | null;
  state: "uploading" | "ready" | "failed";
  error?: string;
  ref?: AttachmentRef;
}

/** Files waiting in the composer: removable until the message goes. */
export function PendingFiles({ files, onRemove }: { files: PendingFile[]; onRemove: (key: string) => void }) {
  if (!files.length) return null;
  return (
    <div className="atts pending" data-testid="pending-attachments">
      {files.map((file) => (
        <div
          key={file.key}
          className={`att glass${file.state === "failed" ? " bad" : ""}`}
          title={file.error ?? file.name}
          data-testid="pending-attachment"
          data-state={file.state}
        >
          {file.preview ? (
            <img className="att-img" src={file.preview} alt="" draggable={false} />
          ) : (
            <span className={`att-ic ${file.kind}`}>
              {file.kind === "pdf" ? <b>PDF</b> : <Icon name={iconFor(file.kind)} small />}
            </span>
          )}
          <span className="att-n">{file.name}</span>
          {file.state === "uploading" ? (
            <Spinner />
          ) : (
            <em className="mono">{file.state === "failed" ? "failed" : size(file.size)}</em>
          )}
          <button className="att-x" onClick={() => onRemove(file.key)} aria-label={`Remove ${file.name}`}>
            <Icon name="x" small />
          </button>
        </div>
      ))}
    </div>
  );
}
