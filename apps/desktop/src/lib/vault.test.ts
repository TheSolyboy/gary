import { describe, expect, it } from "vitest";
import type { VaultItem } from "./api";
import { filterVault, itemLine } from "../screens/Vault";

function item(overrides: Partial<VaultItem>): VaultItem {
  return {
    id: "x",
    type: "login",
    name: "Shop",
    origin: "https://shop.example.com",
    hint: "an",
    username: "anna@example.com",
    has_totp: false,
    cardholder: "",
    brand: "",
    last4: "",
    expiry: "",
    terminal: "ask",
    note: "",
    created_at: 0,
    updated_at: 0,
    last_used_at: null,
    last_used_session: null,
    ...overrides,
  };
}

describe("the Vault screen", () => {
  it("searches names, websites, usernames and brands, sorted by name", () => {
    const items = [
      item({ id: "1", name: "Zeta", origin: "https://z.example" }),
      item({ id: "2", name: "Alpha", type: "card", origin: "", brand: "Visa", last4: "4242", expiry: "08/29" }),
      item({ id: "3", name: "Mid", type: "secret", origin: "", username: "" }),
    ];
    expect(filterVault(items, "").map((i) => i.name)).toEqual(["Alpha", "Mid", "Zeta"]);
    expect(filterVault(items, "visa").map((i) => i.id)).toEqual(["2"]);
    expect(filterVault(items, "z.example").map((i) => i.id)).toEqual(["1"]);
  });

  it("each row says what it is in one line, never a value", () => {
    expect(itemLine(item({}))).toBe("shop.example.com · anna@example.com");
    expect(itemLine(item({ type: "card", brand: "Visa", last4: "4242", expiry: "08/29" }))).toBe(
      "Visa ·· 4242 · 08/29",
    );
    expect(itemLine(item({ type: "secret", terminal: "never" }))).toBe("secret · terminal: never");
  });
});
