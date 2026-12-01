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
