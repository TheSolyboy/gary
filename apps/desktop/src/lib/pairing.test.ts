import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { onlyHere, pairingLink, pairingMatrix } from "./pairing";

describe("the pairing code", () => {
  it("is the link the iPhone app reads", () => {
    expect(pairingLink({ url: " https://gary.example.com ", token: "abc+/=123" })).toBe(
      "gary://connect?url=https%3A%2F%2Fgary.example.com&token=abc%2B%2F%3D123",
    );
  });

  it("is a square QR code with the three finder squares", () => {
    const matrix = pairingMatrix(pairingLink({ url: "https://gary.example.com", token: "x".repeat(43) }));
    const size = matrix.length;
    expect(size).toBeGreaterThanOrEqual(21);
    expect((size - 17) % 4).toBe(0);
    expect(matrix.every((row) => row.length === size)).toBe(true);
    // a finder square: dark ring of 7, light ring of 5, dark core of 3
    for (const [top, left] of [
      [0, 0],
      [0, size - 7],
      [size - 7, 0],
    ]) {
      expect(matrix[top][left]).toBe(true);
      expect(matrix[top + 6][left + 6]).toBe(true);
      expect(matrix[top + 1][left + 1]).toBe(false);
      expect(matrix[top + 3][left + 3]).toBe(true);
    }
  });

  it("knows an address the phone cannot reach", () => {
    expect(onlyHere("http://127.0.0.1:7317")).toBe(true);
    expect(onlyHere("http://localhost:7317")).toBe(true);
    expect(onlyHere("https://gary.example.com")).toBe(false);
    expect(onlyHere("http://192.168.1.20:7317")).toBe(false);
  });
});

describe("the desktop app only makes the pairing code", () => {
  // The iPhone app asks before it connects to what a gary:// link names (apps/ios, "Connecting from
  // outside"). The desktop app has no link handler: no URL scheme, no deep-link plugin. Whoever adds
  // one must ask first as well, and change this test with it.
  const read = (path: string) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

  it("registers no URL scheme and has no deep-link plugin", () => {
    for (const file of ["src-tauri/Cargo.toml", "src-tauri/tauri.conf.json", "src-tauri/capabilities/default.json"]) {
      expect(read(file), file).not.toMatch(/deep-link|deeplink|deep_link/i);
    }
    expect(read("src-tauri/tauri.conf.json")).not.toMatch(/CFBundleURL|"schemes"|x-scheme-handler/);
    expect(read("src-tauri/src/lib.rs")).not.toMatch(/on_open_url|deep_link/);
  });

  it("never reads a connection from the address bar", () => {
    for (const file of ["src/lib/web.ts", "src/lib/context.tsx", "src/screens/ConnectionForm.tsx", "src/screens/Connect.tsx"]) {
      expect(read(file), file).not.toMatch(/searchParams|URLSearchParams|location\.search/);
    }
  });
});
