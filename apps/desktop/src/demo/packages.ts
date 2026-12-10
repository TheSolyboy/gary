/**
 * Two of the website's example themes as packages (examples/folio and examples/blueprint in the
 * gary-site repo), each theme as the daemon checked it and its files in demo/public/themes/.
 * Written by a script from those folders; change them there.
 */

import type { Listed } from "./themes";

export const PACKAGES: { folder: string; rev: string; files: Record<string, string>; listed: Listed }[] = [
  {
    "folder": "folio",
    "rev": "b6f5b452efca39f4",
    "files": {
      "theme.css": "text/css"
    },
    "listed": {
      "id": "gary-themes/folio",
      "repo": "gary-themes/folio",
      "path": "",
      "sha": "f0110f0110f0110f0110f0110f0110f0110f0110",
      "url": "https://github.com/gary-themes/folio",
      "name": "Folio",
      "author": "TheSolyboy",
      "description": "Warm paper, a calm serif voice, one column and a quiet sidebar. A full layout theme.",
      "version": "1.0",
      "theme": {
        "gary_theme": 2,
        "name": "Folio",
        "author": "TheSolyboy",
        "description": "Warm paper, a calm serif voice, one column and a quiet sidebar. A full layout theme.",
        "version": "1.0",
        "scheme": "light",
        "colors": {
          "bg": "#faf9f5",
          "accent": "#c96442",
          "accent2": "#a9502f",
          "text": "#1f1e1d",
          "muted": "#6f6d66",
          "dim": "#9a978e",
          "ok": "#3d7a4f",
          "wait": "#6b5cc4",
          "err": "#b8432f",
          "link": "#2f62c4",
          "panel": "#ffffff",
          "glow": "#e7c3ae"
        },
        "fonts": {
          "sans": "system",
          "mono": "system",
          "display": "sans"
        },
        "glass": {
          "opacity": 1.0,
          "blur": 0.0
        },
        "radius": {
          "control": 8.0,
          "card": 14.0
        },
        "pixels": {
          "glow": 0.0
        },
        "background": {
          "image": "",
          "fit": "cover",
          "dim": 0.0,
          "blur": 0
        },
        "layout": {
          "messages": "bubbles",
          "density": "roomy"
        },
        "buttons": {
          "style": "solid",
          "shape": "round"
        },
        "css": "theme.css",
        "assets": []
      },
      "installs": 142,
      "created_at": "2026-12-09T12:00:00Z",
      "updated_at": "2026-12-09T12:00:00Z",
      "has_css": true
    }
  },
  {
    "folder": "blueprint",
    "rev": "32a857f1a0ae8d70",
    "files": {
      "theme.css": "text/css",
      "sheet.webp": "image/webp"
    },
    "listed": {
      "id": "gary-themes/blueprint",
      "repo": "gary-themes/blueprint",
      "path": "",
      "sha": "b1e9b1e9b1e9b1e9b1e9b1e9b1e9b1e9b1e9b1e9",
      "url": "https://github.com/gary-themes/blueprint",
      "name": "Blueprint",
      "author": "TheSolyboy",
      "description": "Cobalt drafting paper, white line, a red pencil. Square, monospace and compact.",
      "version": "1.0",
      "theme": {
        "gary_theme": 2,
        "name": "Blueprint",
        "author": "TheSolyboy",
        "description": "Cobalt drafting paper, white line, a red pencil. Square, monospace and compact.",
        "version": "1.0",
        "scheme": "dark",
        "colors": {
          "bg": "#0c2a5b",
          "accent": "#ff6b6b",
          "accent2": "#ffb0a8",
          "text": "#eef5ff",
          "muted": "#a9bfe3",
          "dim": "#7590bf",
          "ok": "#7ef0b0",
          "wait": "#c9b2ff",
          "err": "#ffb36b",
          "link": "#9fe6ff",
          "panel": "#0f3672",
          "glow": "#3f6fb8"
        },
        "fonts": {
          "sans": "mono",
          "mono": "system",
          "display": "mono"
        },
        "glass": {
          "opacity": 0.55,
          "blur": 0.0
        },
        "radius": {
          "control": 0.0,
          "card": 0.0
        },
        "pixels": {
          "glow": 0.0
        },
        "background": {
          "image": "sheet.webp",
          "fit": "cover",
          "dim": 0.15,
          "blur": 0.0
        },
        "layout": {
          "messages": "plain",
          "density": "compact"
        },
        "buttons": {
          "style": "outline",
          "shape": "square"
        },
        "css": "theme.css",
        "assets": [
          "sheet.webp"
        ]
      },
      "installs": 57,
      "created_at": "2026-12-09T12:00:00Z",
      "updated_at": "2026-12-09T12:00:00Z",
      "has_css": true
    }
  }
] as unknown as { folder: string; rev: string; files: Record<string, string>; listed: Listed }[];
