// Writes the update manifest for one desktop release, after CI has built every platform.
//
//   node scripts/latest-json.mjs <assets dir> <version> <notes file> [base url]
//
// <assets dir> holds the release's files (installers and their .sig files). Linux and the Windows
// setup .exe must be there; the Windows .msi and macOS are added when present.
// It writes <assets dir>/latest.json in Tauri's static update format, with every URL under
// <base>/desktop-v<version>/ (the GitHub release the files are uploaded to), and
// <assets dir>/SHA256SUMS over every file. Fails if a platform or a signature is missing.

import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const [dir, version, notesFile, base = "https://github.com/TheSolyboy/gary/releases/download"] = process.argv.slice(2);
if (!dir || !/^\d+\.\d+\.\d+$/.test(version ?? "") || !notesFile) {
  console.error("usage: latest-json.mjs <assets dir> <version> <notes file> [base url]");
  process.exit(2);
}

const files = readdirSync(dir).filter((name) => statSync(join(dir, name)).isFile());

/** The one installer matching `test` that has a signature next to it (null if optional and none). */
function signed(what, test, optional = false) {
  const hits = files.filter((name) => test.test(name) && files.includes(`${name}.sig`));
  if (optional && hits.length === 0) return null;
  if (hits.length !== 1) {
    console.error(`latest-json: expected one signed ${what}, found ${hits.length}: ${hits.join(", ")}`);
    console.error(`files: ${files.join(", ")}`);
    process.exit(1);
  }
  const name = hits[0];
  return {
    signature: readFileSync(join(dir, `${name}.sig`), "utf8").trim(),
    url: `${base.replace(/\/$/, "")}/desktop-v${version}/${encodeURIComponent(name)}`,
  };
}

const appimage = signed("AppImage", /\.AppImage$/);
const nsis = signed("Windows setup exe", /-setup\.exe$/);
const msi = signed("Windows msi", /\.msi$/, true);
const mac = signed("macOS app archive", /\.app\.tar\.gz$/, true);

// The updater looks for "<os>-<arch>-<installer>" first, then "<os>-<arch>". A .deb install is
// not listed: it can't replace itself, and the app sends it to the download page instead.
// Without an .msi, an app installed from an older .msi updates with the setup .exe (the updater
// falls back from "windows-x86_64-msi" to "windows-x86_64").
const platforms = {
  "linux-x86_64": appimage,
  "linux-x86_64-appimage": appimage,
  "windows-x86_64": nsis,
  "windows-x86_64-nsis": nsis,
  ...(msi && { "windows-x86_64-msi": msi }),
  ...(mac && {
    "darwin-aarch64": mac,
    "darwin-x86_64": mac,
    "darwin-aarch64-app": mac,
    "darwin-x86_64-app": mac,
  }),
};

const notes = readFileSync(notesFile, "utf8").trim();
const manifest = { version, notes, pub_date: new Date().toISOString().replace(/\.\d+Z$/, "Z"), platforms };
writeFileSync(join(dir, "latest.json"), `${JSON.stringify(manifest, null, 2)}\n`);

const sums = files
  .concat("latest.json")
  .filter((name) => name !== "SHA256SUMS")
  .filter((name, i, all) => all.indexOf(name) === i)
  .sort()
  .map((name) => `${createHash("sha256").update(readFileSync(join(dir, name))).digest("hex")}  ${name}`);
writeFileSync(join(dir, "SHA256SUMS"), `${sums.join("\n")}\n`);

console.log(`latest.json for ${version}: ${Object.keys(platforms).length} platform keys, ${sums.length} files summed`);
