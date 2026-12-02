/**
 * Files for a message, before they are sent: what kind each is, whether it may go (the same
 * limits gary serve checks), and how big it is in words.
 */

export type AttachKind = "image" | "pdf" | "text" | "video" | "file";

export const MAX_FILE_BYTES = 20 * 1024 * 1024;
export const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
/** A phone video goes as it is (the server keeps it for the model's tools). */
export const MAX_VIDEO_BYTES = 95 * 1024 * 1024;
export const MAX_FILES = 10;

const IMAGE_TYPES = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);
const IMAGE_EXT = /\.(png|jpe?g|gif|webp)$/i;
const TEXT_EXT =
  /\.(txt|md|markdown|rst|csv|tsv|json|jsonl|ya?ml|toml|ini|cfg|conf|log|xml|html?|css|scss|m?js|cjs|tsx?|jsx|py|rb|go|rs|java|kt|swift|c|h|cc|cpp|hpp|cs|php|sh|bash|zsh|ps1|sql|graphql|proto|lua|dart|vue|svelte|tf|hcl)$/i;

export function attachKind(name: string, type: string): AttachKind {
  if (IMAGE_TYPES.has(type) || IMAGE_EXT.test(name)) return "image";
  if (type === "application/pdf" || /\.pdf$/i.test(name)) return "pdf";
  if (type.startsWith("video/") || /\.(mp4|m4v|mov|webm|mkv|avi|3gp)$/i.test(name)) return "video";
  if (type.startsWith("text/") || type === "application/json" || TEXT_EXT.test(name)) return "text";
  return "file";
}

/** Why a file cannot go, or null when it can. `count` is how many are already there. */
export function refuse(file: { name: string; size: number; type: string }, count: number): string | null {
  if (count >= MAX_FILES) return `At most ${MAX_FILES} files per message.`;
  if (file.size === 0) return `${file.name} is empty.`;
  if (attachKind(file.name, file.type) === "video") {
    if (file.size > MAX_VIDEO_BYTES) return `${file.name} is ${size(file.size)}; videos can be at most 95 MB.`;
  } else if (file.size > MAX_FILE_BYTES) {
    return `${file.name} is ${size(file.size)}; files can be at most 20 MB.`;
  }
  if (attachKind(file.name, file.type) === "image" && file.size > MAX_IMAGE_BYTES) {
    return `${file.name} is ${size(file.size)}; images can be at most 5 MB.`;
  }
  return null;
}

export function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} kB`;
  const mb = bytes / (1024 * 1024);
  return `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
}

/** A name for a pasted image, which has none of its own. */
export function pastedName(type: string, now = new Date()): string {
  const ext = type.split("/")[1]?.replace("jpeg", "jpg") || "png";
  const stamp = now.toISOString().slice(0, 19).replace(/[-:]/g, "").replace("T", "-");
  return `pasted-${stamp}.${ext}`;
}
