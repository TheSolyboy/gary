/**
 * How a theme is named on screen. A theme is a stranger's work, and its name must never read as
 * Gary's own look (docs/themes.md, "A theme is always shown as a theme"): the app calls its own
 * look `OWN_LOOK`, plain and without an id, and shows every theme by `themeLabel`, its name in
 * quotes with the id it has on this Gary. (Not in theme.ts: the iPhone's memory picture is built
 * from that file.)
 */

/** What the app calls Gary's own look, in its own words. */
export const OWN_LOOK = "Gary's own look";

/** A theme's name as it may be printed: no quotes, brackets, control or direction characters. */
const printable = (text: string) =>
  text
    .replace(/[\u0000-\u001f\u007f-\u009f­​-‏‪-‮⁠-⁯﻿]/g, "")
    .replace(/["“”()]/g, "'")
    .trim();

/** A theme's name, in quotes: always a theme's, never Gary's own look. */
export function themeName(name: string | null | undefined): string {
  const text = printable(name ?? "");
  return text ? `“${text}”` : "a theme";
}

/** A theme as a theme: its name in quotes and the id it has on this Gary (the repo it came from). */
export function themeLabel(name: string | null | undefined, id: string): string {
  return `${themeName(name)} (${printable(id)})`;
}
