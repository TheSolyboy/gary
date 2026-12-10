import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { PARTS, part } from "./parts";

const SRC = join(import.meta.dirname, "..");
const DOCS = readFileSync(join(SRC, "../../../docs/themes.md"), "utf8");

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "demo" ? [] : sources(path);
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

/** Every part name the app writes: part("a", "b") calls, and the screen-* names of the Shell. */
function namesInApp(): Set<string> {
  const names = new Set<string>();
  for (const file of sources(SRC)) {
    const text = readFileSync(file, "utf8");
    for (const call of text.matchAll(/\bpart\(((?:\s*"[a-z-]+"\s*,?)+)\)/g)) {
      for (const name of call[1].matchAll(/"([a-z-]+)"/g)) names.add(name[1]);
    }
    for (const attr of text.matchAll(/data-part="([^"]*)"/g)) attr[1].split(/\s+/).forEach((n) => n && names.add(n));
  }
  // <main data-part={`screen screen-${route.name}`}>: one per route the Shell can show
  const shell = readFileSync(join(SRC, "components/Shell.tsx"), "utf8");
  expect(shell).toContain("data-part={`screen screen-${route.name}`}");
  names.add("screen");
  const routes = readFileSync(join(SRC, "lib/context.tsx"), "utf8");
  const shown = [...routes.matchAll(/name: "([a-z]+)"/g)].map((m) => m[1]);
  for (const route of new Set(shown)) names.add(`screen-${route}`);
  return names;
}

/** The names in the table of docs/themes.md, between its markers. */
function namesInDocs(): string[] {
  const start = DOCS.indexOf("<!-- parts:start -->");
  const end = DOCS.indexOf("<!-- parts:end -->");
  expect(start).toBeGreaterThan(0);
  expect(end).toBeGreaterThan(start);
  return [...DOCS.slice(start, end).matchAll(/^\| `([a-z-]+)` \|/gm)].map((m) => m[1]);
}

describe("named parts", () => {
  it("the table in docs/themes.md is the list in the app, in its order", () => {
    expect(namesInDocs()).toEqual(Object.keys(PARTS));
  });

  it("every name the app writes is on the list, and every name on the list is written", () => {
    const used = namesInApp();
    const listed = new Set(Object.keys(PARTS));
    expect([...used].filter((n) => !listed.has(n))).toEqual([]);
    expect([...listed].filter((n) => !used.has(n))).toEqual([]);
  });

  it("part() writes the names as one attribute, separated by spaces", () => {
    expect(part("message", "message-user")).toEqual({ "data-part": "message message-user" });
  });
});
