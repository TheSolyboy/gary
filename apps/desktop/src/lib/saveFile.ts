/**
 * Save a file to the user's machine. In the desktop app the shell writes it to the Downloads
 * folder (`save_download`): WKWebView on macOS and WebKitGTK on Linux ignore a download link, so
 * a link alone saved nothing there. In a browser it is a plain download link.
 */

import { isTauri } from "./settings";

/** Saves `file` as `name`. Returns where the desktop app put it, or null in a browser. */
export async function saveFile(file: Blob, name: string): Promise<string | null> {
  if (isTauri()) {
    const { invoke } = await import("@tauri-apps/api/core");
    const bytes = new Uint8Array(await file.arrayBuffer());
    return await invoke<string>("save_download", bytes, {
      headers: { "x-file-name": encodeURIComponent(name) },
    });
  }
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 2000);
  return null;
}
