// The main window shows what Gary writes, so of PC control it may read and never decide.
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const read = (path: string) => readFileSync(new URL(`../../src-tauri/${path}`, import.meta.url), "utf8");
const of = (name: string) => {
  const file = JSON.parse(read(`capabilities/${name}.json`)) as { windows: string[]; permissions: unknown[] };
  return { windows: file.windows, pc: file.permissions.filter((p) => typeof p === "string" && p.startsWith("allow-pc-")) };
};

it("gives the main window nothing that changes what Gary may do", () => {
  expect(of("default")).toEqual({ windows: ["main"], pc: ["allow-pc-node", "allow-pc-mode", "allow-pc-open"] });
  expect(of("pc").windows).toEqual(["pc"]);
  expect(of("pc").pc).toContain("allow-pc-set-mode");
});

it("checks the window again in every command that decides", () => {
  const source = read("src/pc.rs");
  const commands = [...source.matchAll(/#\[tauri::command\]\s*pub (?:async )?fn (pc_\w+)[\s\S]*?\n}\n/g)];
  const unchecked = commands.filter(([body]) => !body.includes("only_pc(&window)?")).map(([, name]) => name);
  expect(commands.map(([, name]) => name)).toContain("pc_set_mode");
  expect(unchecked).toEqual(["pc_node", "pc_mode", "pc_open"]);
});
