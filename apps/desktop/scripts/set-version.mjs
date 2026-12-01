// Stamps one version into every place the desktop app keeps it: tauri.conf.json (what the app
// and its updater report), Cargo.toml and package.json. CI runs it before building, with
// 0.1.<run number>, so every build is newer than the last; the repo itself stays at 0.1.0.
//
//   node scripts/set-version.mjs 0.1.42

import { readFileSync, writeFileSync } from "node:fs";

const version = process.argv[2] ?? "";
if (!/^\d+\.\d+\.\d+$/.test(version)) {
  console.error(`usage: set-version.mjs <major.minor.patch>, got "${version}"`);
  process.exit(2);
}

const here = (path) => new URL(`../${path}`, import.meta.url);

for (const path of ["src-tauri/tauri.conf.json", "package.json"]) {
  const data = JSON.parse(readFileSync(here(path), "utf8"));
  data.version = version;
  writeFileSync(here(path), `${JSON.stringify(data, null, 2)}\n`);
}

const cargo = readFileSync(here("src-tauri/Cargo.toml"), "utf8");
// Only the package's own version: the first `version = ` line, inside [package].
const stamped = cargo.replace(/^(\[package\][^[]*?^version\s*=\s*)"[^"]*"/ms, `$1"${version}"`);
if (stamped === cargo && !cargo.includes(`version = "${version}"`)) {
  console.error("set-version: no version in [package] of Cargo.toml");
  process.exit(1);
}
writeFileSync(here("src-tauri/Cargo.toml"), stamped);
console.log(`desktop version ${version}`);
