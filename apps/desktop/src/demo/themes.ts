/**
 * Themes in the demo: Gary's own and some of the website's example themes in the marketplace,
 * installed and chosen in this tab only (like everything else the visitor changes). Nothing is
 * downloaded from elsewhere: the themes are here as the daemon would have checked them, and the
 * two packages (a stylesheet and pictures, packages.ts) have their files in the demo's own folder
 * (demo/public/themes/), handed out as GET /v1/themes/asset would.
 *
 * `?theme=<name>` in the demo's address (the website's "Try it" on a card) installs that example
 * and makes it the one worn, in this tab.
 */

import { DEFAULT_THEME, type ThemeEntry, type ThemeList } from "../lib/theme";
import type { MarketTheme } from "../lib/api";
import { PACKAGES } from "./packages";

export type Listed = Omit<MarketTheme, "installed" | "update">;

const MARKET: Listed[] = [
  {
    "id": "gary-themes/paper",
    "repo": "gary-themes/paper",
    "path": "",
    "sha": "1111111111111111111111111111111111111111",
    "url": "https://github.com/gary-themes/paper",
    "name": "Paper",
    "author": "TheSolyboy",
    "description": "A light theme: warm paper, ink text, a burnt orange accent.",
    "version": "1.0",
    "theme": {
      "gary_theme": 1,
      "name": "Paper",
      "author": "TheSolyboy",
      "description": "A light theme: warm paper, ink text, a burnt orange accent.",
      "version": "1.0",
      "scheme": "light",
      "colors": {
        "bg": "#f4efe6",
        "accent": "#b4541a",
        "accent2": "#873f14",
        "text": "#2a211b",
        "muted": "#7b736c",
        "dim": "#9f9891",
        "ok": "#1f8f4d",
        "wait": "#5b45c9",
        "err": "#c8321e",
        "link": "#1f6fd0",
        "panel": "#e0dad2",
        "glow": "#c47b4d"
      },
      "fonts": {
        "sans": "jakarta",
        "mono": "geist",
        "display": "doto"
      },
      "glass": {
        "opacity": 0.7,
        "blur": 12.0
      },
      "radius": {
        "control": 8.0,
        "card": 12.0
      },
      "pixels": {
        "glow": 0.5
      }
    },
    "installs": 37,
    "created_at": "2026-11-01T12:00:00Z",
    "updated_at": "2026-11-01T12:00:00Z"
  },
  {
    "id": "gary-themes/terminal",
    "repo": "gary-themes/terminal",
    "path": "",
    "sha": "2222222222222222222222222222222222222222",
    "url": "https://github.com/gary-themes/terminal",
    "name": "Terminal",
    "author": "TheSolyboy",
    "description": "Green on black, monospace everywhere, no rounded corners, no blur.",
    "version": "1.0",
    "theme": {
      "gary_theme": 1,
      "name": "Terminal",
      "author": "TheSolyboy",
      "description": "Green on black, monospace everywhere, no rounded corners, no blur.",
      "version": "1.0",
      "scheme": "dark",
      "colors": {
        "bg": "#020a03",
        "accent": "#33ff66",
        "accent2": "#66ff8c",
        "text": "#c8f7d2",
        "muted": "#6fae7f",
        "dim": "#3f6b4a",
        "ok": "#5bd68a",
        "wait": "#8f78f0",
        "err": "#ff7a66",
        "link": "#7dffb0",
        "panel": "#0a1f0e",
        "glow": "#0f7a2a"
      },
      "fonts": {
        "sans": "mono",
        "mono": "geist",
        "display": "mono"
      },
      "glass": {
        "opacity": 0.85,
        "blur": 0.0
      },
      "radius": {
        "control": 0.0,
        "card": 0.0
      },
      "pixels": {
        "glow": 0.8
      }
    },
    "installs": 28,
    "created_at": "2026-11-02T12:00:00Z",
    "updated_at": "2026-11-02T12:00:00Z"
  },
  {
    "id": "gary-themes/violet-hour",
    "repo": "gary-themes/violet-hour",
    "path": "",
    "sha": "3333333333333333333333333333333333333333",
    "url": "https://github.com/gary-themes/violet-hour",
    "name": "Violet Hour",
    "author": "TheSolyboy",
    "description": "Dusk purple with soft, round corners and a lot of blur.",
    "version": "1.0",
    "theme": {
      "gary_theme": 1,
      "name": "Violet Hour",
      "author": "TheSolyboy",
      "description": "Dusk purple with soft, round corners and a lot of blur.",
      "version": "1.0",
      "scheme": "dark",
      "colors": {
        "bg": "#0f0a1a",
        "accent": "#a78bfa",
        "accent2": "#c9b8ff",
        "text": "#ece7f8",
        "muted": "#948f9f",
        "dim": "#6c6777",
        "ok": "#5bd68a",
        "wait": "#f0a8d8",
        "err": "#ff7a66",
        "link": "#6cb1ff",
        "panel": "#2a1d47",
        "glow": "#6d4bd1"
      },
      "fonts": {
        "sans": "jakarta",
        "mono": "geist",
        "display": "doto"
      },
      "glass": {
        "opacity": 0.5,
        "blur": 34.0
      },
      "radius": {
        "control": 16.0,
        "card": 24.0
      },
      "pixels": {
        "glow": 1.0
      }
    },
    "installs": 65,
    "created_at": "2026-11-03T12:00:00Z",
    "updated_at": "2026-11-03T12:00:00Z"
  },
  ...PACKAGES.map((p) => p.listed),
] as Listed[];

const installed = new Map<string, ThemeEntry>();
let active = "gary";

export function themeList(): ThemeList {
  const own: ThemeEntry = { id: "gary", source: "builtin", theme: DEFAULT_THEME };
  return { active, schema: 2, themes: [own, ...installed.values()] };
}

export function chooseTheme(id: string): ThemeList | null {
  if (id !== "gary" && !installed.has(id)) return null;
  active = id;
  return themeList();
}

export function installTheme(id: string): { theme: ThemeEntry } | null {
  const listed = MARKET.find((t) => t.id === id);
  if (!listed) return null;
  const entry: ThemeEntry = {
    id,
    source: "market",
    theme: listed.theme,
    repo: listed.repo,
    path: listed.path,
    sha: listed.sha,
    installed_at: new Date().toISOString(),
    ...(PACKAGES.find((p) => p.listed.id === id) ? { rev: PACKAGES.find((p) => p.listed.id === id)!.rev } : {}),
  };
  installed.set(id, entry);
  return { theme: entry };
}

export function removeTheme(id: string): (ThemeList & { deleted: boolean }) | null {
  if (!installed.delete(id)) return null;
  if (active === id) active = "gary";
  return { ...themeList(), deleted: true };
}

export function market(q: string, sort: string): { themes: MarketTheme[]; total: number } {
  const words = q.trim().toLowerCase();
  let found = MARKET.filter((t) => !words || `${t.name} ${t.author} ${t.description}`.toLowerCase().includes(words));
  if (sort === "top") found = [...found].sort((a, b) => b.installs - a.installs);
  const themes = found.map((t) => ({ ...t, installed: installed.has(t.id), update: false }));
  return { themes, total: themes.length };
}

/** A file of an installed package: where it is in the demo's folder and its type, or null. */
export function assetOf(id: string, name: string): { path: string; type: string } | null {
  const pkg = PACKAGES.find((p) => p.listed.id === id);
  if (!pkg || !installed.has(id) || !Object.prototype.hasOwnProperty.call(pkg.files, name)) return null;
  return { path: `themes/${pkg.folder}/${name}`, type: pkg.files[name] };
}

/** `?theme=<name>`: the example of that name installed and worn in this tab. */
export function startWith(name: string | null): void {
  if (!name || !/^[a-z0-9-]{1,40}$/.test(name)) return;
  const listed = MARKET.find((t) => t.id === `gary-themes/${name}`);
  if (!listed) return;
  installTheme(listed.id);
  chooseTheme(listed.id);
}
