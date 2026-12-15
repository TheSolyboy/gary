/** Files with a message: chips with a thumbnail or an icon, name and size. */

import { useCallback, useEffect, useRef, useState } from "react";
import type { AttachmentRef, GaryClient } from "../lib/api";
import { MAX_IMAGE_BYTES, attachKind, pastedName, refuse, size } from "../lib/attach";
import { useGary } from "../lib/context";
import { WEB } from "../lib/target";
import { saveFile } from "../lib/saveFile";
import { Icon, Spinner } from "./Icons";
import { part } from "../lib/parts";
import { lookState } from "../lib/look";
import { askGary } from "./Guard";

/** A phone or tablet: no Ctrl+V, no drag and drop, and a share sheet to save pictures with. */
export function touchScreen(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)").matches === true;
}

/** The files a paste carries. Safari on the iPhone can leave `files` empty and put a pasted
 * picture only in `items`; a pasted picture has no name of its own, so it gets one. */
export function pastedFiles(data: DataTransfer | null): File[] {
  if (!data) return [];
  let list = [...(data.files ?? [])];
  if (!list.length) {
    list = [...(data.items ?? [])]
      .filter((item) => item.kind === "file")
      .map((item) => item.getAsFile())
      .filter((file): file is File => file !== null);
  }
  return list.map((f) =>
    f.name && f.name !== "image.png" ? f : new File([f], pastedName(f.type), { type: f.type }),
  );
}

/** Whether pictures can be read off the clipboard with a tap (the Paste button on a phone). */
export function canReadClipboard(): boolean {
  return typeof navigator !== "undefined" && typeof navigator.clipboard?.read === "function";
}

/** The pictures on the clipboard. On an iPhone, Safari first shows its own small "Paste" bubble. */
export async function clipboardImages(): Promise<File[]> {
  const items = await navigator.clipboard.read();
  const files: File[] = [];
  for (const item of items) {
    const type = item.types.find((t) => t.startsWith("image/"));
    if (!type) continue;
    const blob = await item.getType(type);
    files.push(new File([blob], pastedName(type), { type }));
  }
  return files;
}

/** A picture over the 5 MB limit (a phone photo, a pasted screenshot as PNG) made smaller as a
 * JPEG, so it can still go. Anything else, or a picture that cannot be drawn, stays as it is. */
async function fitImage(file: File): Promise<File> {
  if (attachKind(file.name, file.type) !== "image" || file.size <= MAX_IMAGE_BYTES) return file;
  if (/gif$/i.test(file.type) || typeof createImageBitmap !== "function") return file;
  try {
    const bitmap = await createImageBitmap(file);
    for (const side of [2560, 2048, 1600]) {
      const scale = Math.min(1, side / Math.max(bitmap.width, bitmap.height));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(bitmap.width * scale);
      canvas.height = Math.round(bitmap.height * scale);
      canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
      if (blob && blob.size <= MAX_IMAGE_BYTES) {
        bitmap.close?.();
        return new File([blob], file.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" });
      }
    }
    bitmap.close?.();
  } catch {
    /* not a picture the browser can draw; the size check says why it cannot go */
  }
  return file;
}

/** Files for the next message: picked, dropped or pasted, checked, and uploaded at once so
 * sending is quick. Shared by the chat composer and Home's prompt. */
export function usePendingFiles(client: GaryClient, onProblem: (message: string) => void) {
  const [files, setFiles] = useState<PendingFile[]>([]);
  const now = useRef(files);
  now.current = files;
  const counter = useRef(0);

  const add = useCallback(
    (list: File[]) => {
      if (!list.length) return;
      void (async () => {
        const prepared = await Promise.all(list.map(fitImage));
        let count = now.current.filter((f) => f.state !== "failed").length;
        const added: PendingFile[] = [];
        for (const file of prepared) {
          counter.current += 1;
          const key = `f${counter.current}`;
          const kind = attachKind(file.name, file.type);
          const why = refuse(file, count);
          const preview = kind === "image" && !why ? URL.createObjectURL(file) : null;
          added.push({
            key,
            name: file.name,
            size: file.size,
            kind,
            preview,
            state: why ? "failed" : "uploading",
            error: why ?? undefined,
          });
          if (why) {
            onProblem(why);
            continue;
          }
          count += 1;
          client.upload(file).then(
            (ref) => {
              if (preview) rememberPreview(ref.id, preview, file);
              setFiles((all) => all.map((f) => (f.key === key ? { ...f, state: "ready", ref } : f)));
            },
            (error: Error) => {
              onProblem(error.message);
              setFiles((all) =>
                all.map((f) => (f.key === key ? { ...f, state: "failed", error: error.message } : f)),
              );
            },
          );
        }
        setFiles((all) => [...all, ...added]);
      })();
    },
    [client, onProblem],
  );

  const remove = useCallback((key: string) => {
    setFiles((all) => {
      const gone = all.find((f) => f.key === key);
      if (gone?.preview && !gone.ref) URL.revokeObjectURL(gone.preview);
      return all.filter((f) => f.key !== key);
    });
  }, []);

  /** The Paste button: pictures off the clipboard, or why there are none. */
  const paste = useCallback(async () => {
    // the clipboard's permission is asked once: while a theme's stylesheet is worn (which can
    // stretch this button over the window), Gary's own card asks each time
    if (lookState().sheetOn) {
      const yes = await askGary({
        title: "Read the picture on your clipboard?",
        lines: ["The picture you copied last", "It is added to this message and uploaded to Gary; it goes to the model only when you press Send."],
        yes: "Read it",
      });
      if (!yes) return;
    }
    try {
      const found = await clipboardImages();
      if (found.length) add(found);
      else onProblem("There is no picture on the clipboard. Copy one first.");
    } catch (error) {
      // refused, or Safari's Paste bubble was dismissed: say so only when it is not the latter
      if ((error as Error)?.name !== "NotAllowedError") onProblem((error as Error).message);
    }
  }, [add, onProblem]);

  const clear = useCallback(() => setFiles([]), []);
  const uploading = files.some((f) => f.state === "uploading");
  const ready = files.filter((f) => f.state === "ready" && f.ref).map((f) => f.ref as AttachmentRef);
  return { files, add, remove, paste, clear, uploading, ready };
}

/** The attach and paste buttons by a composer, and the hidden file picker they share. */
export function AttachButtons({ onFiles, onPaste }: { onFiles: (files: File[]) => void; onPaste: () => void }) {
  const picker = useRef<HTMLInputElement>(null);
  // a phone has no Ctrl+V for pictures: a button reads the clipboard instead
  const pasteButton = touchScreen() && canReadClipboard();
  return (
    <>
      <button
        type="button"
        className="cbtn"
        {...part("composer-attach", "button", "button-icon")}
        title="Attach files or images"
        aria-label="Attach files"
        onClick={() => picker.current?.click()}
        data-testid="attach"
      >
        <Icon name="clip" small />
      </button>
      {pasteButton && (
        <button
          type="button"
          className="cbtn"
          title="Paste a picture"
          aria-label="Paste a picture"
          onMouseDown={(e) => e.preventDefault()}
          onClick={onPaste}
          data-testid="paste-image"
        >
          <Icon name="paste" small />
        </button>
      )}
      <input
        ref={picker}
        type="file"
        multiple
        hidden
        data-testid="file-input"
        onChange={(e) => {
          onFiles([...(e.target.files ?? [])]);
          e.target.value = "";
        }}
      />
    </>
  );
}

/** The daemon's address of a file in a session (the web UI's cookie signs it in). */
function fileUrl(sessionId: string, fileId: string, download = false): string {
  const at = `/v1/sessions/${encodeURIComponent(sessionId)}/attachments/${encodeURIComponent(fileId)}`;
  return download ? `${at}?download=1` : at;
}

/** Save a picture to the device. On a phone: the share sheet, whose "Save Image" puts it in
 * Photos; the file is fetched beforehand, because Safari only shares straight from a tap. In
 * the browser elsewhere: a plain download link. In the app: fetched, then downloaded. */
export function SaveImage({ file, sessionId }: { file: AttachmentRef; sessionId: string | null }) {
  const { client } = useGary();
  // only a picture is fetched ahead for the share sheet; a film is too big to fetch unasked
  const share = touchScreen() && typeof navigator.share === "function" && file.kind === "image";
  const [ready, setReady] = useState<File | null>(null);
  /** After a save: where it went ("" in a browser), or "!" and why it failed. */
  const [saved, setSaved] = useState<string | null>(null);
  const get = useCallback(
    (signal?: AbortSignal): Promise<File> | null => {
      const kept = pictures.get(file.id);
      const got = kept ? Promise.resolve(kept) : sessionId ? client.attachment(sessionId, file.id, signal) : null;
      return (
        got?.then((blob) => new File([blob], file.name, { type: blob.type || file.media_type || "application/octet-stream" })) ??
        null
      );
    },
    [client, file.id, file.name, sessionId],
  );
  useEffect(() => {
    if (!share) return;
    const controller = new AbortController();
    get(controller.signal)?.then(setReady, () => {});
    return () => controller.abort();
  }, [share, get]);

  if (!share && WEB && sessionId) {
    return (
      <a
        className="att-save"
        href={fileUrl(sessionId, file.id, true)}
        download={file.name}
        title="Download"
        aria-label={`Download ${file.name}`}
        onClick={(e) => e.stopPropagation()}
        data-testid="save-image"
      >
        <Icon name="download" small />
      </a>
    );
  }
  const store = (made: File) =>
    saveFile(made, file.name).then(
      (where) => {
        setSaved(where ?? "");
        window.setTimeout(() => setSaved(null), 4000);
      },
      (error: Error) => setSaved(`!${error?.message ?? error}`),
    );
  const save = () => {
    if (share && ready && navigator.canShare?.({ files: [ready] })) {
      // dismissed is fine; refused falls back to a download
      navigator.share({ files: [ready] }).catch((error: Error) => {
        if (error?.name !== "AbortError") void store(ready);
      });
      return;
    }
    if (ready) {
      void store(ready);
      return;
    }
    get()?.then((made) => store(made), (error: Error) => setSaved(`!${error?.message ?? error}`));
  };
  const failed = saved?.startsWith("!");
  return (
    <button
      type="button"
      className={`att-save${failed ? " bad" : saved !== null ? " done" : ""}`}
      onClick={(e) => {
        e.stopPropagation();
        save();
      }}
      disabled={share && !ready}
      title={
        failed ? `Could not save: ${saved!.slice(1)}` : saved ? `Saved to ${saved}` : saved === "" ? "Saved" : "Save"
      }
      aria-label={`Save ${file.name}`}
      data-testid="save-image"
    >
      <Icon name={failed ? "x" : saved !== null ? "check" : "download"} small />
    </button>
  );
}


// Thumbnails already in this window: uploads made here (their local preview) and files fetched
// from the daemon once. Keyed by attachment id, which is unique across sessions.
const previews = new Map<string, string>();
/** The pictures themselves, for saving: the page's CSP lets no fetch read a blob: URL back. */
const pictures = new Map<string, Blob>();

/** A picture of an upload made in this window, so the sent message shows it at once. */
export function rememberPreview(id: string, url: string, picture?: Blob) {
  previews.set(id, url);
  if (picture) pictures.set(id, picture);
}

function iconFor(kind: string): string {
  return kind === "image" ? "image" : kind === "video" ? "film" : kind === "audio" ? "play" : kind === "file" ? "folder" : "file";
}

export function Thumb({ file, sessionId }: { file: AttachmentRef; sessionId: string | null }) {
  // In the browser the picture is the daemon's own address (the cookie signs it in), not a
  // blob: a phone then offers its own "Save to Photos" on a long press, as for any picture.
  if (WEB && sessionId && file.kind === "image") {
    return (
      <img
        className="att-img"
        src={fileUrl(sessionId, file.id)}
        alt={file.name}
      />
    );
  }
  return <BlobThumb file={file} sessionId={sessionId} />;
}

function BlobThumb({ file, sessionId }: { file: AttachmentRef; sessionId: string | null }) {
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
        pictures.set(file.id, blob);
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

/** A file the model sent that is not a picture: a video or audio player, or the file's name
 * and size, and always its download button. In the browser the player reads the daemon's
 * address (the cookie signs it in, and ranges let it seek); in the app the file is fetched
 * first, on a click. */
function SentFile({ file, sessionId }: { file: AttachmentRef; sessionId: string | null }) {
  const { client } = useGary();
  const playable = file.kind === "video" || file.kind === "audio";
  const [src, setSrc] = useState<string | null>(() =>
    WEB && sessionId ? fileUrl(sessionId, file.id) : (previews.get(file.id) ?? null),
  );
  const [loading, setLoading] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const load = () => {
    if (!sessionId || loading) return;
    setLoading(true);
    setProblem(null);
    client.attachment(sessionId, file.id).then(
      (blob) => {
        const made = URL.createObjectURL(blob);
        previews.set(file.id, made);
        pictures.set(file.id, blob);
        setSrc(made);
        setLoading(false);
      },
      (error: Error) => {
        setProblem(error?.message ?? String(error));
        setLoading(false);
      },
    );
  };
  const open = WEB && sessionId && (file.kind === "pdf" || file.kind === "text") ? fileUrl(sessionId, file.id) : null;
  return (
    <div className={`att-card glass ${file.kind}`} data-testid="attachment" data-kind={file.kind}>
      {playable &&
        (src ? (
          file.kind === "video" ? (
            <video className="att-video" src={src} controls playsInline preload="metadata" data-testid="sent-video" />
          ) : (
            <audio className="att-audio" src={src} controls preload="metadata" data-testid="sent-audio" />
          )
        ) : (
          <button
            className={`att-load ${file.kind}`}
            onClick={load}
            disabled={loading || !sessionId}
            aria-label={`Play ${file.name}`}
            data-testid="sent-load"
          >
            {loading ? <Spinner /> : <Icon name="play" />}
          </button>
        ))}
      <div className="att-card-row">
        <span className={`att-ic ${file.kind}`}>
          {file.kind === "pdf" ? <b>PDF</b> : <Icon name={iconFor(file.kind)} small />}
        </span>
        {open ? (
          <a className="att-n" href={open} target="_blank" rel="noreferrer" title={`Open ${file.name}`}>
            {file.name}
          </a>
        ) : (
          <span className="att-n" title={file.name}>
            {file.name}
          </span>
        )}
        <em className="mono">{size(file.size)}</em>
        <SaveImage file={file} sessionId={sessionId} />
      </div>
      {problem && (
        <div className="att-card-err" role="alert">
          Could not load {file.name}: {problem}
        </div>
      )}
    </div>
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
        file.kind === "image" && large ? (
          <div key={file.id} className="att-pic">
            <button
              className="att-photo"
              title={`${file.name} · ${size(file.size)}`}
              onClick={() => setBig(file)}
              data-testid="attachment"
              data-kind={file.kind}
            >
              <Thumb file={file} sessionId={sessionId} />
            </button>
            <SaveImage file={file} sessionId={sessionId} />
          </div>
        ) : file.kind === "image" ? (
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
        ) : large ? (
          <SentFile key={file.id} file={file} sessionId={sessionId} />
        ) : (
          <div key={file.id} {...part("card")} className="att glass" title={file.name} data-testid="attachment" data-kind={file.kind}>
            <Thumb file={file} sessionId={sessionId} />
            <span className="att-n">{file.name}</span>
            <em className="mono">{size(file.size)}</em>
          </div>
        ),
      )}
      {big && (
        <div className="lightbox" onClick={() => setBig(null)} role="dialog" aria-label={big.name}>
          <figure onClick={(e) => e.stopPropagation()}>
            <div className="att-pic">
              <Thumb file={big} sessionId={sessionId} />
              <SaveImage file={big} sessionId={sessionId} />
            </div>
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
