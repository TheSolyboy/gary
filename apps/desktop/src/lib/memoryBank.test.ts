import { describe, expect, it } from "vitest";
import { bankQuery, memoryQuery } from "./api";
import { cacheKey, put } from "./cache";
import { bankToAsk, sharedBank } from "./memoryBank";

const BANKS = [
  { bank: "gary", agents: ["gary", "merlin"], default: true },
  { bank: "seneca", agents: ["seneca"], default: false },
];

describe("memory banks", () => {
  it("asks for another agent's bank, and for nothing when it is Gary's own or gone", () => {
    expect(bankToAsk("seneca", BANKS)).toBe("seneca");
    expect(bankToAsk("gary", BANKS)).toBeNull();
    expect(bankToAsk("removed", BANKS)).toBeNull();
    expect(bankToAsk(null, BANKS)).toBeNull();
    expect(bankToAsk("seneca", null)).toBeNull();
  });
  it("puts the bank on every memory call", () => {
    expect(bankQuery("seneca", "?")).toBe("?bank=seneca");
    expect(bankQuery(null, "&")).toBe("");
    expect(memoryQuery({ bank: "seneca", limit: 5 }).toString()).toBe("bank=seneca&limit=5");
    expect(memoryQuery({ limit: 5 }).toString()).toBe("limit=5");
  });
  it("lets a picture of Gary's own bank by name share the graph of Gary's own", () => {
    const client = { base: "http://shared-bank.test" };
    // nothing read yet: the name as it is (a second copy, but the right bank)
    expect(sharedBank(client, "gary")).toBe("gary");
    put(cacheKey(client, "banks"), BANKS);
    expect(sharedBank(client, "gary")).toBeNull();
    expect(sharedBank(client, "seneca")).toBe("seneca");
    expect(sharedBank(client, null)).toBeNull();
  });
});
