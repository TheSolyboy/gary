/**
 * The pairing code the iPhone app scans (Settings > Connection > Show pairing code): a QR code
 * holding gary://connect?url=...&token=... . The phone reads the same link from its own scanner,
 * from the Camera app (which opens Gary), or pasted. Only the desktop app shows it, never the
 * web UI, because the web UI never holds the token.
 */

import qrcode from "qrcode-generator";
import type { Connection } from "./api";

export function pairingLink(connection: Connection): string {
  return `gary://connect?url=${encodeURIComponent(connection.url.trim())}&token=${encodeURIComponent(
    connection.token.trim(),
  )}`;
}

/** The QR code's modules, row by row: true is dark. Error correction M, size picked to fit. */
export function pairingMatrix(link: string): boolean[][] {
  const code = qrcode(0, "M");
  code.addData(link, "Byte");
  code.make();
  const size = code.getModuleCount();
  return Array.from({ length: size }, (_, row) => Array.from({ length: size }, (_, col) => code.isDark(row, col)));
}

/** An address only this machine can reach, which a phone cannot use. */
export function onlyHere(url: string): boolean {
  try {
    const host = new URL(url).hostname;
    return host === "localhost" || host === "::1" || host === "[::1]" || host.startsWith("127.");
  } catch {
    return false;
  }
}
