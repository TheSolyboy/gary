/**
 * What the message box knows about the text in it: where its links are (they are drawn blue),
 * and what the menu under "/" lists (the app's own commands and the installed skills).
 */

export interface Span {
  start: number;
  end: number;
}

const LINK = /\b(?:https?:\/\/|www\.)[^\s<>"']+/gi;
// what ends a sentence after a link, not the link
const TRAILING = /[.,;:!?'"»”]+$/;

/** Where the links in a text are. A full stop, a comma or a closing bracket right after a link
 * is not part of it (a bracket that has its opening one inside the link is). */
export function linkSpans(text: string): Span[] {
  const spans: Span[] = [];
  for (const match of text.matchAll(LINK)) {
    let link = match[0];
    for (;;) {
      const before = link;
      link = link.replace(TRAILING, "");
      for (const [open, close] of ["()", "[]", "{}"]) {
        if (link.endsWith(close) && link.split(close).length > link.split(open).length) link = link.slice(0, -1);
      }
      if (link === before) break;
    }
    // "www." alone, or "https://" with nothing after it, is not a link yet
    if (!/^https?:\/\/[^\s.]/i.test(link) && !/^www\.[^\s.]+\.[^\s.]/i.test(link)) continue;
    spans.push({ start: match.index, end: match.index + link.length });
  }
  return spans;
}

/** A text cut where its links are: the pieces in order, each marked link or not. */
export function linkPieces(text: string): { text: string; link: boolean }[] {
  const pieces: { text: string; link: boolean }[] = [];
  let at = 0;
  for (const span of linkSpans(text)) {
    if (span.start > at) pieces.push({ text: text.slice(at, span.start), link: false });
    pieces.push({ text: text.slice(span.start, span.end), link: true });
    at = span.end;
  }
  if (at < text.length) pieces.push({ text: text.slice(at), link: false });
  return pieces;
}

/** One row of the menu under "/". */
export interface SlashRow {
  /** Without the slash. */
  name: string;
  about: string;
  kind: "command" | "skill";
}

/** What is typed after the slash while the first word of the message is "/…" and nothing
 * follows it yet; null when the menu has nothing to do. */
export function slashQuery(text: string): string | null {
  const found = /^\/([^\s/]*)$/.exec(text);
  return found ? found[1].toLowerCase() : null;
}

/** The rows that fit what is typed: names that start with it first, then names that hold it,
 * then descriptions that do. Commands come before skills in each group. */
export function slashRows(query: string, commands: SlashRow[], skills: SlashRow[]): SlashRow[] {
  const all = [...commands, ...skills];
  if (!query) return all;
  const starts = all.filter((row) => row.name.toLowerCase().startsWith(query));
  const holds = all.filter((row) => !starts.includes(row) && row.name.toLowerCase().includes(query));
  const about = all.filter(
    (row) => !starts.includes(row) && !holds.includes(row) && row.about.toLowerCase().includes(query),
  );
  return [...starts, ...holds, ...about];
}
