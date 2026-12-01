/**
 * Artifacts in the app: what the transcript card, the side panel, the Artifacts page and its
 * viewer share. Pure functions here (Vitest); the components are in components/Artifact.tsx.
 *
 * An html or svg artifact is never put into the app's own document. It is shown in an iframe
 * whose `src` is the daemon's `/raw` route: a document of its own, served with a sandbox CSP and
 * no network, in a sandbox without allow-same-origin (an opaque origin). A `srcdoc` iframe would
 * inherit the app's CSP (no inline scripts), so an artifact's own script would never run.
 */

import type { ArtifactSummary } from "./api";
import { WEB } from "./target";

/** The iframe's sandbox. Never allow-same-origin: artifact code must not reach the app. */
export const SANDBOX = "allow-scripts allow-popups allow-forms";

export const KIND_LABEL: Record<string, string> = {
  html: "html",
  svg: "svg",
  markdown: "markdown",
  code: "code",
};

export function kindIcon(kind: string): string {
  if (kind === "html") return "page";
  if (kind === "svg") return "shape";
  if (kind === "markdown") return "doc";
  if (kind === "code") return "code";
  return "artifact";
}

/** The chip's text: the language for code, else the kind. */
export function kindChip(kind: string, language = ""): string {
  return kind === "code" && language ? language : KIND_LABEL[kind] ?? kind;
}

/** Is it shown in a frame (a page or a picture), or as text? */
export function framed(kind: string): boolean {
  return kind === "html" || kind === "svg";
}

/** Code as a fenced block for the Markdown component (its highlighting and language chip),
 * with a fence longer than any run of backticks inside. */
export function fenced(content: string, language: string): string {
  const longest = Math.max(2, ...[...content.matchAll(/`+/g)].map((m) => m[0].length));
  const fence = "`".repeat(longest + 1);
  return `${fence}${language}\n${content.replace(/\n$/, "")}\n${fence}`;
}

const LANGUAGE_EXT: Record<string, string> = {
  python: "py",
  javascript: "js",
  typescript: "ts",
  tsx: "tsx",
  jsx: "jsx",
  bash: "sh",
  shell: "sh",
  sh: "sh",
  rust: "rs",
  go: "go",
  swift: "swift",
  json: "json",
  yaml: "yaml",
  toml: "toml",
  css: "css",
  sql: "sql",
  c: "c",
  cpp: "cpp",
  java: "java",
  kotlin: "kt",
  ruby: "rb",
  php: "php",
  lua: "lua",
};

/** The file a download is saved as (gary/artifacts.py `file_name`, the same rules). */
export function fileName(title: string, kind: string, language = ""): string {
  const stem =
    title
      .replace(/[^A-Za-z0-9._-]+/g, "-")
      .replace(/^[-.]+|[-.]+$/g, "")
      .slice(0, 80) || "artifact";
  const ext =
    kind === "code" ? (LANGUAGE_EXT[language.toLowerCase()] ?? "txt") : ({ html: "html", svg: "svg", markdown: "md" }[kind] ?? "txt");
  return `${stem}.${ext}`;
}

export function mimeType(kind: string): string {
  if (kind === "html") return "text/html";
  if (kind === "svg") return "image/svg+xml";
  if (kind === "markdown") return "text/markdown";
  return "text/plain";
}

/** Pinned first (newest pin first), then the rest by when they last changed. */
export function splitPinned<T extends Pick<ArtifactSummary, "pinned" | "pinned_at" | "updated_at">>(
  items: T[],
): { pinned: T[]; rest: T[] } {
  const pinned = items.filter((a) => a.pinned).sort((a, b) => (b.pinned_at ?? 0) - (a.pinned_at ?? 0));
  const rest = items.filter((a) => !a.pinned).sort((a, b) => b.updated_at - a.updated_at);
  return { pinned, rest };
}

/** The version before and after `shown` (null at either end). */
export function stepVersion(shown: number, newest: number): { prev: number | null; next: number | null } {
  return { prev: shown > 1 ? shown - 1 : null, next: shown < newest ? shown + 1 : null };
}

/** The panel's width in the chat: a share of the window, kept between sensible bounds. */
export const PANEL = { min: 0.28, max: 0.7, start: 0.45 };

export function clampShare(share: number): number {
  if (!Number.isFinite(share)) return PANEL.start;
  return Math.min(PANEL.max, Math.max(PANEL.min, share));
}

/** The share a drag of the divider to `x` gives, in a chat area from `left` to `right`. */
export function shareAt(x: number, left: number, right: number): number {
  const width = right - left;
  if (width <= 0) return PANEL.start;
  return clampShare((right - x) / width);
}

/** The cache keys the artifact screens read through (lib/cache.ts), to forget after a change. */
export const ARTIFACTS_KEY = "artifacts:";

/** Open a URL outside the app: a new tab in the web UI, the browser from the desktop app. */
export async function openOutside(url: string): Promise<void> {
  if (WEB) {
    window.open(url, "_blank", "noopener,noreferrer");
    return;
  }
  try {
    const { openUrl } = await import("@tauri-apps/plugin-opener");
    await openUrl(url);
  } catch {
    // the dev server in a browser has no Tauri: a new tab does the same
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

/** Save text as a file through the browser engine (a link with `download`). */
export function download(text: string, name: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: `${type};charset=utf-8` }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 2000);
}
