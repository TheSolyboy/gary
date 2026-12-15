import { type RefObject, useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { peek, put, watch, type PutOptions } from "./cache";
import { onThemeChange, themeStamp } from "./theme";

/** A number that changes whenever the theme does: put it in a canvas effect's dependencies so
 * the canvas draws again in the new colours (lib/theme.ts). */
export function useThemeStamp(): number {
  return useSyncExternalStore(onThemeChange, themeStamp, () => 0);
}

/** Whether a media query matches now, and again when it changes (a window resized, a phone
 * turned). Without matchMedia (tests) it does not match. */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (notify) => {
      const list = window.matchMedia?.(query);
      list?.addEventListener("change", notify);
      return () => list?.removeEventListener("change", notify);
    },
    () => window.matchMedia?.(query).matches ?? false,
    () => false,
  );
}

/** Load something from Gary, again when `deps` change, and every `every` ms if given. */
export function useLoad<T>(
  load: () => Promise<T>,
  deps: unknown[],
  every?: number,
): { data: T | null; error: Error | null; reload: () => Promise<void> } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const loader = useRef(load);
  loader.current = load;
  const alive = useRef(true);

  const reload = useCallback(async () => {
    try {
      const value = await loader.current();
      if (!alive.current) return;
      setData(value);
      setError(null);
    } catch (caught) {
      if (alive.current) setError(caught as Error);
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void reload();
    let timer: number | undefined;
    if (every) timer = window.setInterval(() => void reload(), every);
    return () => {
      alive.current = false;
      if (timer) window.clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, reload };
}

export interface Cached<T> {
  data: T | null;
  /** Only when there is nothing to show: a failed refresh keeps the last data and no error. */
  error: Error | null;
  reload: () => Promise<void>;
}

/**
 * `useLoad` with a memory (lib/cache.ts): on mount it shows what was last loaded for `key` at
 * once, then loads afresh in the background and swaps the answer in, without a loading state
 * in between. A failed refresh keeps the old data. When `key` is invalidated (after a change
 * Gary's owner made himself), it loads again. A null `key` caches nothing.
 *
 * `key` comes from `cacheKey(client, name)`, so another daemon never sees this one's data.
 */
export function useCached<T>(
  key: string | null,
  load: () => Promise<T>,
  deps: unknown[],
  every?: number,
  options: PutOptions = {},
): Cached<T> {
  const [state, setState] = useState<{ key: string | null; data: T | null; error: Error | null }>(() => ({
    key,
    data: key === null ? null : (peek<T>(key) ?? null),
    error: null,
  }));
  // another key (another bank, another filter): show its cached data, never the last key's
  let current = state;
  if (state.key !== key) {
    current = { key, data: key === null ? null : (peek<T>(key) ?? null), error: null };
    setState(current);
  }
  const loader = useRef(load);
  loader.current = load;
  const latest = useRef(key);
  latest.current = key;
  const keep = useRef(options);
  keep.current = options;
  const alive = useRef(true);

  const reload = useCallback(async () => {
    const asked = latest.current;
    try {
      const value = await loader.current();
      if (!alive.current || latest.current !== asked) return;
      if (asked !== null) put(asked, value, keep.current);
      setState({ key: asked, data: value, error: null });
    } catch (caught) {
      if (!alive.current || latest.current !== asked) return;
      setState((old) => (old.key === asked ? { ...old, error: caught as Error } : old));
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void reload();
    let timer: number | undefined;
    if (every) timer = window.setInterval(() => void reload(), every);
    const stop = key === null ? undefined : watch(key, () => void reload());
    return () => {
      alive.current = false;
      if (timer) window.clearInterval(timer);
      stop?.();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, ...deps]);

  return { data: current.data, error: current.data === null ? current.error : null, reload };
}

/** Re-render every `ms` while `on`, for running timers. */
export function useTicker(on: boolean, ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const timer = window.setInterval(() => setNow(Date.now()), ms);
    return () => window.clearInterval(timer);
  }, [on, ms]);
  return now;
}

/** Close a popover on a click outside it or on Escape. */
export function useDismiss(
  open: boolean,
  close: () => void,
  also?: RefObject<HTMLElement | null>,
) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onClick = (event: MouseEvent) => {
      const target = event.target as Node;
      if (also?.current?.contains(target)) return; // inside a popover drawn in a portal
      if (ref.current && !ref.current.contains(target)) close();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, close, also]);
  return ref;
}

/** Grow a textarea with its text, up to its CSS max-height. */
export function autoGrow(element: HTMLTextAreaElement | null) {
  if (!element) return;
  element.style.height = "auto";
  element.style.height = `${element.scrollHeight}px`;
}
