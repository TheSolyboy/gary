/**
 * Themes in the app: the installed ones and the active one from Gary (GET /v1/themes, API 24),
 * read through the stale-while-revalidate cache (lib/cache.ts) and worn as Gary says
 * (lib/theme.ts). The list is read again when the app opens, when the Themes screen opens and
 * when the window comes back to the front, so a theme chosen in another window or on another
 * device shows up then; there is no polling. A daemon below API 24 is never asked: the app
 * keeps the theme it last wore, or the default.
 */

import { useEffect, useSyncExternalStore } from "react";
import { THEMES_API, type GaryClient } from "./api";
import { cacheKey, invalidate, put } from "./cache";
import { useGary } from "./context";
import { useCached, type Cached } from "./hooks";
import { activeTheme, followList, onThemeChange, themeStamp, type ThemeList } from "./theme";

export function themesKey(client: { base: string }): string {
  return cacheKey(client, "themes");
}

/** Whether this Gary has themes at all. */
export function hasThemes(api: number | undefined): boolean {
  return (api ?? 1) >= THEMES_API;
}

/** The installed themes, from the cache at once and then from Gary. Null data below API 24. */
export function useThemeList(): Cached<ThemeList> {
  const { client, health } = useGary();
  const on = hasThemes(health.api);
  return useCached(on ? themesKey(client) : null, () => client.themes(), [client, on], undefined, { persist: true });
}

/** Wear what Gary says, from the first answer on. Mounted once, by the Shell. */
export function useThemeSync(): void {
  const { reload, data } = useThemeList();
  useEffect(() => {
    if (data) followList(data);
  }, [data]);
  // back to the front: ask again (another window or device may have chosen another theme)
  useEffect(() => {
    const again = () => {
      if (document.visibilityState === "visible") void reload();
    };
    document.addEventListener("visibilitychange", again);
    window.addEventListener("focus", again);
    return () => {
      document.removeEventListener("visibilitychange", again);
      window.removeEventListener("focus", again);
    };
  }, [reload]);
}

/** A list Gary answered with after a change: wear it (a preview ends), keep it, and tell the
 * other readers. */
export function tookList(client: GaryClient, list: ThemeList): void {
  put(themesKey(client), list, { persist: true });
  followList(list, true);
  invalidate(themesKey(client));
}

/** What the app wears now, and the theme being previewed (re-renders when either changes). */
export function useWorn(): ReturnType<typeof activeTheme> {
  useSyncExternalStore(onThemeChange, themeStamp, () => 0);
  return activeTheme();
}
