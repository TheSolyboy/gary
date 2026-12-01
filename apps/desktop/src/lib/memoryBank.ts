/**
 * Which memory bank the Memory screen and Home's memory band show. Every agent can have a bank
 * of its own (`bank` on the agent); null is Gary's own. Kept in this app or browser, and shared
 * between the screens, so switching on one switches the other.
 */

import { useEffect, useState, useSyncExternalStore } from "react";
import { ATTACH_API, type GaryClient, type MemoryBank } from "./api";
import { cacheKey, peek, put, watch } from "./cache";

const KEY = "gary.memoryBank";
const listeners = new Set<() => void>();

function read(): string | null {
  try {
    return localStorage.getItem(KEY) || null;
  } catch {
    return null;
  }
}

let current: string | null = read();

export function setMemoryBank(bank: string | null): void {
  current = bank;
  try {
    if (bank) localStorage.setItem(KEY, bank);
    else localStorage.removeItem(KEY);
  } catch {
    /* not kept; it still applies until the page closes */
  }
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The bank chosen, or null for Gary's own. */
export function useMemoryBank(): [string | null, (bank: string | null) => void] {
  const bank = useSyncExternalStore(subscribe, () => current, () => current);
  return [bank, setMemoryBank];
}

/** The bank to ask for: null when it is the default one or not among the banks there are. */
export function bankToAsk(
  chosen: string | null,
  banks: { bank: string; default: boolean }[] | null | undefined,
): string | null {
  if (!chosen || !banks) return null;
  const found = banks.find((b) => b.bank === chosen);
  return found && !found.default ? found.bank : null;
}

/**
 * The bank a picture of an agent's memory asks for: null (Gary's own) when `bank` is the default
 * bank by the banks last read, so the chat's Memory card shares Home's and the Memory page's
 * graph (one download, one layout, one scene) instead of keeping a second copy of the same bank.
 */
export function sharedBank(client: { base: string }, bank: string | null): string | null {
  if (!bank) return null;
  const banks = peek<MemoryBank[]>(cacheKey(client, "banks"));
  return banks?.some((b) => b.default && b.bank === bank) ? null : bank;
}

/**
 * The banks there are and the one to show: `bank` is what to pass to the memory calls (null for
 * Gary's own), `chosen` the bank name in view. An older daemon (no /v1/memory/banks) has one bank.
 */
export function useBanks(
  client: GaryClient,
  api: number,
  enabled = true,
): { banks: MemoryBank[]; bank: string | null; chosen: string | null; choose: (bank: string) => void } {
  const [picked, setPicked] = useMemoryBank();
  // the banks as they were last read (lib/cache.ts), then read again
  const key = cacheKey(client, "banks");
  const [banks, setBanks] = useState<MemoryBank[]>(() =>
    enabled && api >= ATTACH_API ? (peek<MemoryBank[]>(key) ?? []) : [],
  );
  useEffect(() => {
    if (!enabled || api < ATTACH_API) {
      setBanks([]);
      return;
    }
    let cancelled = false;
    const load = () =>
      client.memoryBanks().then(
        (data) => {
          if (cancelled) return;
          put(key, data.banks, { persist: true });
          setBanks(data.banks);
        },
        // a failed refresh keeps the banks already shown
        () => !cancelled && setBanks((old) => (old.length ? old : [])),
      );
    void load();
    const stop = watch(key, () => void load());
    return () => {
      cancelled = true;
      stop();
    };
  }, [client, api, enabled, key]);
  const bank = bankToAsk(picked, banks);
  const chosen = bank ?? banks.find((b) => b.default)?.bank ?? null;
  const choose = (name: string) => {
    const found = banks.find((b) => b.bank === name);
    setPicked(found && !found.default ? name : null);
  };
  return { banks, bank, chosen, choose };
}
