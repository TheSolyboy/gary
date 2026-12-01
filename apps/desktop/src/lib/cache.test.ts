// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  CACHE_VERSION,
  cacheKey,
  cachedCount,
  clearCache,
  dropOtherVersions,
  invalidate,
  onCacheClear,
  peek,
  put,
  setCacheStorage,
  update,
} from "./cache";
import { useCached } from "./hooks";

/** A localStorage stand-in that counts what is written. */
function memoryStorage() {
  const map = new Map<string, string>();
  return {
    map,
    get length() {
      return map.size;
    },
    key: (i: number) => [...map.keys()][i] ?? null,
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => void map.set(k, v),
    removeItem: (k: string) => void map.delete(k),
  };
}

const home = { base: "http://gary.local:7317" };
const work = { base: "http://other:7317" };
let storage = memoryStorage();

beforeEach(() => {
  storage = memoryStorage();
  setCacheStorage(storage);
  clearCache();
});
afterEach(cleanup);

describe("the cache", () => {
  it("keeps an answer per daemon and name", () => {
    put(cacheKey(home, "usage:31"), { total: 5 });
    expect(peek(cacheKey(home, "usage:31"))).toEqual({ total: 5 });
    // another daemon never sees it
    expect(peek(cacheKey(work, "usage:31"))).toBeUndefined();
    expect(peek(cacheKey(home, "usage:7"))).toBeUndefined();
  });

  it("persists only what is asked to, under a versioned key, and reads it back cold", () => {
    put(cacheKey(home, "config"), { model: "claude/x" }, { persist: true });
    put(cacheKey(home, "memory:graph::all::500"), { nodes: [1, 2, 3] });
    const keys = [...storage.map.keys()];
    expect(keys).toEqual([`gary.cache.v${CACHE_VERSION}|${home.base}|config`]);
    // a cold start: memory is empty, storage is not
    const saved = new Map(storage.map);
    clearCache();
    for (const [k, v] of saved) storage.setItem(k, v);
    expect(cachedCount()).toBe(0);
    expect(peek(cacheKey(home, "config"))).toEqual({ model: "claude/x" });
    expect(peek(cacheKey(home, "memory:graph::all::500"))).toBeUndefined();
  });

  it("drops what another version of the app stored", () => {
    storage.setItem("gary.cache.v0|x|config", "{}");
    storage.setItem(`gary.cache.v${CACHE_VERSION}|x|config`, JSON.stringify({ data: 1, at: 0 }));
    storage.setItem("gary.prefs", "{}"); // not the cache's
    dropOtherVersions();
    expect([...storage.map.keys()].sort()).toEqual([`gary.cache.v${CACHE_VERSION}|x|config`, "gary.prefs"]);
  });

  it("never stores a huge answer, and a full storage is not an error", () => {
    put(cacheKey(home, "sessions:30"), "x".repeat(400_000), { persist: true });
    expect(storage.length).toBe(0);
    expect(peek(cacheKey(home, "sessions:30"))).toHaveLength(400_000);
    storage.setItem = () => {
      throw new Error("QuotaExceededError");
    };
    expect(() => put(cacheKey(home, "usage:31"), 1, { persist: true })).not.toThrow();
  });

  it("keeps at most `max` of a group, the newest", () => {
    for (let i = 0; i < 5; i++) put(cacheKey(home, `memory:graph:${i}`), i, { group: "graph", max: 3 });
    expect([0, 1, 2, 3, 4].map((i) => peek(cacheKey(home, `memory:graph:${i}`)))).toEqual([
      undefined,
      undefined,
      2,
      3,
      4,
    ]);
  });

  it("invalidates by prefix, in memory and storage, and changes entries in place", () => {
    put(cacheKey(home, "sessions:30"), 1, { persist: true });
    put(cacheKey(home, "sessions:40:"), 2, { persist: true });
    put(cacheKey(home, "usage:31"), 3, { persist: true });
    invalidate(cacheKey(home, "sessions"));
    expect(peek(cacheKey(home, "sessions:30"))).toBeUndefined();
    expect(peek(cacheKey(home, "sessions:40:"))).toBeUndefined();
    expect(peek(cacheKey(home, "usage:31"))).toBe(3);
    expect(storage.length).toBe(1);
    put(cacheKey(home, "memory:graph:a"), { n: 1 });
    put(cacheKey(home, "memory:graph:b"), { n: 2 });
    update<{ n: number }>(cacheKey(home, "memory:graph:"), (g) => (g.n === 1 ? undefined : { n: 20 }));
    expect(peek(cacheKey(home, "memory:graph:a"))).toBeUndefined();
    expect(peek(cacheKey(home, "memory:graph:b"))).toEqual({ n: 20 });
  });

  it("clears everything on disconnect and tells who keeps lists elsewhere", () => {
    const reset = vi.fn();
    const stop = onCacheClear(reset);
    put(cacheKey(home, "config"), 1, { persist: true });
    put(cacheKey(work, "config"), 2, { persist: true });
    clearCache();
    expect(cachedCount()).toBe(0);
    expect(storage.length).toBe(0);
    expect(reset).toHaveBeenCalledTimes(1);
    stop();
  });
});

describe("useCached", () => {
  it("shows the cached answer at once, then the fresh one, with no loading state between", async () => {
    const key = cacheKey(home, "usage:31");
    put(key, "old");
    let answer!: (value: string) => void;
    const load = vi.fn(() => new Promise<string>((resolve) => (answer = resolve)));
    const { result } = renderHook(() => useCached(key, load, []));
    expect(result.current.data).toBe("old"); // the first render already has it
    expect(load).toHaveBeenCalledTimes(1); // and it refreshes behind it
    await act(async () => answer("new"));
    expect(result.current.data).toBe("new");
    expect(peek(key)).toBe("new");
  });

  it("with nothing cached it starts empty, and a later mount gets the answer at once", async () => {
    const key = cacheKey(home, "jobs");
    const first = renderHook(() => useCached(key, async () => ["job"], []));
    expect(first.result.current.data).toBeNull();
    await waitFor(() => expect(first.result.current.data).toEqual(["job"]));
    first.unmount();
    const second = renderHook(() => useCached(key, () => new Promise<string[]>(() => {}), []));
    expect(second.result.current.data).toEqual(["job"]);
  });

  it("a failed refresh keeps the data and shows no error; with no data the error shows", async () => {
    const key = cacheKey(home, "config");
    put(key, { model: "x" });
    const kept = renderHook(() => useCached(key, () => Promise.reject(new Error("down")), []));
    await act(async () => {});
    expect(kept.result.current.data).toEqual({ model: "x" });
    expect(kept.result.current.error).toBeNull();
    const bare = renderHook(() => useCached(cacheKey(work, "config"), () => Promise.reject(new Error("down")), []));
    await waitFor(() => expect(bare.result.current.error?.message).toBe("down"));
    expect(bare.result.current.data).toBeNull();
  });

  it("loads again when its key is invalidated", async () => {
    const key = cacheKey(home, "sessions:30");
    let n = 0;
    const { result } = renderHook(() => useCached(key, async () => ++n, []));
    await waitFor(() => expect(result.current.data).toBe(1));
    await act(async () => invalidate(cacheKey(home, "sessions")));
    await waitFor(() => expect(result.current.data).toBe(2));
  });

  it("another key shows that key's data, never the last one's, and a late answer is ignored", async () => {
    put(cacheKey(home, "memory:stats:a"), "A");
    put(cacheKey(home, "memory:stats:b"), "B");
    const late: ((v: string) => void)[] = [];
    const { result, rerender } = renderHook(({ bank }) =>
      useCached(cacheKey(home, `memory:stats:${bank}`), () => new Promise<string>((r) => late.push(r)), [bank]),
    { initialProps: { bank: "a" } });
    expect(result.current.data).toBe("A");
    rerender({ bank: "b" });
    expect(result.current.data).toBe("B");
    // bank a's answer arrives after the switch: it must not show under b
    await act(async () => late[0]("A2"));
    expect(result.current.data).toBe("B");
    await act(async () => late[1]("B2"));
    expect(result.current.data).toBe("B2");
    rerender({ bank: "c" });
    expect(result.current.data).toBeNull();
  });

  it("a null key caches nothing", async () => {
    const { result } = renderHook(() => useCached(null, async () => 7, []));
    await waitFor(() => expect(result.current.data).toBe(7));
    expect(cachedCount()).toBe(0);
  });
});
