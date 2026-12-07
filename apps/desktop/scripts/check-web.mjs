// After `vite build --mode web`: prove the web UI holds no updater and no pairing code, and that
// it has the chat; copy the font licences next to the fonts, and say how big it is. Fails the
// build if an app-only part got in or the chat went missing.

import { copyFileSync, mkdirSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../../../gary/web/static/", import.meta.url));
const assets = join(root, "assets");

// Words only the desktop app shows.
const APP_ONLY = [
  // The self-update card and Settings card: the web UI is updated with gary serve.
  "Check for updates",
  "Update now",
  // The iPhone app's pairing code holds the token, which the web UI never has.
  "Show pairing code",
];
// Words the chat shows: the web UI is the app in a browser, chat included.
const CHAT = ["New chat", "Shift+Enter for a new line", "Drop to attach", "Compact now"];

let bytes = 0;
const found = [];
const seen = new Set();
for (const name of readdirSync(assets)) {
  const path = join(assets, name);
  bytes += statSync(path).size;
  if (!name.endsWith(".js")) continue;
  const code = readFileSync(path, "utf8");
  for (const words of APP_ONLY) if (code.includes(words)) found.push(`${name}: "${words}"`);
  for (const words of CHAT) if (code.includes(words)) seen.add(words);
}
if (found.length) {
  console.error(`The web UI has app-only words in it (updates, pairing):\n  ${found.join("\n  ")}`);
  process.exit(1);
}
const missing = CHAT.filter((words) => !seen.has(words));
if (missing.length) {
  console.error(`The web UI has no chat: missing ${missing.map((w) => `"${w}"`).join(", ")}`);
  process.exit(1);
}

const licences = fileURLToPath(new URL("../licenses/", import.meta.url));
mkdirSync(join(root, "licenses"), { recursive: true });
for (const name of readdirSync(licences)) copyFileSync(join(licences, name), join(root, "licenses", name));

console.log(`web UI: ${readdirSync(assets).length} files, ${(bytes / 1024).toFixed(0)} kB, with chat, no updater`);
