/**
 * What voice mode reads aloud of an answer, and in which pieces.
 *
 * The answer streams in as markdown. `Sentences` takes the text as it grows and hands out each
 * sentence as soon as it is complete, so the first one can be spoken while the model is still
 * writing the rest. Only the answer's words are spoken: a code block or a table becomes one short
 * line saying it is on screen, links keep their words and lose the address, and markdown's
 * symbols are never read out. The transcript shows the whole answer as usual.
 */

import { sayingNothing } from "./transcript";

/** Said instead of a code block or a table (once each per answer). */
export const ON_SCREEN = {
  code: "There is code on screen.",
  table: "There is a table on screen.",
} as const;

/** A sentence longer than this without an end is cut at a comma or a space, so speech starts. */
export const LONGEST = 280;

/** Words ending in a full stop that do not end a sentence (compared in lower case). */
const ABBREVIATIONS = new Set([
  "e.g", "i.e", "etc", "vs", "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "no", "nr",
  "approx", "incl", "fig", "ca", "cf", "ft", "min", "max", "dept", "est", "jan", "feb", "mar",
  "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "mon", "tue", "wed", "thu",
  "fri", "sat", "sun", "bl.a", "f.eks", "osv", "dvs", "ca", "kl", "mv", "nb", "pga", "ev",
]);

const FENCE = /^\s{0,3}(```|~~~)/;
const TABLE_ROW = /^\s{0,3}\|/;
const LIST_ITEM = /^\s{0,6}([-*+]|\d{1,3}[.)])\s+/;
const HEADING = /^\s{0,3}#{1,6}\s+/;

/**
 * Feed it the whole answer so far (`push`), as often as it grows; it remembers how far it has
 * read. `end()` when the answer is complete gives what is left, a sentence that never ended too.
 */
export class Sentences {
  private read = 0;
  private said = { code: false, table: false };

  push(text: string): string[] {
    return this.take(text, false);
  }

  end(text: string): string[] {
    return this.take(text, true);
  }

  private take(text: string, done: boolean): string[] {
    const out: string[] = [];
    // the answer was replaced (a retry started over): read the new one from its start
    if (text.length < this.read) this.read = 0;
    for (;;) {
      const piece = this.next(text, done);
      if (piece === null) break;
      if (piece) out.push(piece);
    }
    return out;
  }

  /** The next spoken piece ("" for something skipped), or null when more text is needed. */
  private next(text: string, done: boolean): string | null {
    let at = this.read;
    while (at < text.length && /\s/.test(text[at])) at++;
    if (at >= text.length) {
      if (done) this.read = text.length;
      return null;
    }
    // what begins a line decides how it is read: code, a table, a list item or a heading
    const lineStart = text.lastIndexOf("\n", at - 1) + 1;
    if (/^[ \t]*$/.test(text.slice(lineStart, at))) {
      const line = text.slice(lineStart);
      if (FENCE.test(line)) return this.block(text, lineStart, done);
      if (TABLE_ROW.test(line)) return this.table(text, lineStart, done);
      const first = line.split("\n", 1)[0];
      if (LIST_ITEM.test(first) || HEADING.test(first)) {
        const end = line.indexOf("\n");
        if (end === -1 && !done) return null;
        this.read = end === -1 ? text.length : lineStart + end + 1;
        return withStop(speakable(first));
      }
    }
    // prose: up to the end of a sentence, a paragraph, or a line before a block
    const rest = text.slice(at);
    const cut = sentenceEnd(rest, done);
    if (cut === null) return null;
    this.read = at + cut;
    return speakable(rest.slice(0, cut));
  }

  /** A fenced code block: wait for its closing fence, then say once that code is on screen. */
  private block(text: string, start: number, done: boolean): string | null {
    const open = text.slice(start).match(FENCE);
    const body = start + text.slice(start).indexOf("\n") + 1;
    let close = -1;
    if (body > start) {
      const fence = new RegExp(`^\\s{0,3}${open![1]}\\s*$`, "m");
      const found = fence.exec(text.slice(body));
      if (found) close = body + found.index + found[0].length;
    }
    if (close === -1) {
      if (!done) return null;
      close = text.length;
    }
    this.read = close;
    if (this.said.code) return "";
    this.said.code = true;
    return ON_SCREEN.code;
  }

  /** A table: rows until a line that is not one, then once that a table is on screen. */
  private table(text: string, start: number, done: boolean): string | null {
    let at = start;
    for (;;) {
      const end = text.indexOf("\n", at);
      if (end === -1) {
        if (!done) return null;
        at = text.length;
        break;
      }
      at = end + 1;
      // the next line says whether the table goes on: wait for its first character
      const next = text.slice(at).replace(/^[ \t]+/, "");
      if (!next) {
        if (!done) return null;
        break;
      }
      if (next[0] !== "|") break;
    }
    this.read = at;
    if (this.said.table) return "";
    this.said.table = true;
    return ON_SCREEN.table;
  }
}

/**
 * Where the first sentence of `text` ends (an index just past it and the space after), or null
 * when it has not ended yet. A full stop in a number (3.5), an abbreviation (e.g.), an initial
 * (J. Smith) or a list's number does not end a sentence; a blank line or a block starting on
 * the next line does.
 */
export function sentenceEnd(text: string, done = false): number | null {
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c === "\n") {
      const after = text.slice(i + 1);
      // a paragraph ends here, or a list, a table or code starts on the next line
      if (/^\s*\n/.test(after) || FENCE.test(after) || TABLE_ROW.test(after) || LIST_ITEM.test(after) || HEADING.test(after)) {
        return i + 1;
      }
      if (!after && !done) return null;
      continue;
    }
    if (c !== "." && c !== "!" && c !== "?" && c !== "…" && c !== "。") continue;
    // closing quotes and brackets belong to the sentence
    let j = i + 1;
    while (j < text.length && /[.!?…"'”’)\]*_]/.test(text[j])) j++;
    if (j >= text.length) {
      if (done) return text.length;
      return null; // the next character decides: "3." may become "3.5"
    }
    if (!/\s/.test(text[j])) continue;
    if (c === "." && !ends(text.slice(0, i), text.slice(j))) continue;
    while (j < text.length && /[ \t]/.test(text[j])) j++;
    if (text[j] === "\n") j++;
    return j;
  }
  if (done) return text.length;
  if (text.length > LONGEST) return longCut(text);
  return null;
}

/** Whether a full stop after `before` ends the sentence, given what follows it. */
function ends(before: string, after: string): boolean {
  const word = /([\p{L}\p{N}.]+)$/u.exec(before)?.[1] ?? "";
  const lower = word.toLowerCase();
  if (ABBREVIATIONS.has(lower)) {
    // "etc." at the end of a sentence followed by a capital is still an end
    return lower === "etc" && /^\s+\p{Lu}/u.test(after);
  }
  if (/^\p{Lu}$/u.test(word)) return false; // an initial: J. Smith
  // a new sentence starts with a capital, a digit or a quote: "kr. now" goes on
  if (/^\s+\p{Ll}/u.test(after)) return false;
  if (/^\d{1,3}$/.test(word) && /^\s*$/.test(before.slice(0, -word.length).split("\n").pop() ?? "")) {
    return false; // "3. " at the start of a line is a list's number
  }
  if (/\p{L}\.\p{L}/u.test(word)) return !/^\s+\p{Ll}/u.test(after); // "e.g." styles, unknown ones
  return true;
}

/** A very long sentence: cut after the last comma, or else the last space, before LONGEST. */
function longCut(text: string): number {
  const head = text.slice(0, LONGEST);
  const comma = Math.max(head.lastIndexOf(", "), head.lastIndexOf("; "), head.lastIndexOf(": "));
  if (comma > LONGEST / 3) return comma + 2;
  const space = head.lastIndexOf(" ");
  return space > 0 ? space + 1 : LONGEST;
}

const EMOJI = /[\p{Extended_Pictographic}\u{1F1E6}-\u{1F1FF}\u{FE0F}\u{200D}]/gu;

/**
 * A piece of markdown as words to say: no list markers, heading marks, emphasis, backticks, link
 * addresses, pictures, HTML or emoji. "" when nothing speakable is left.
 */
export function speakable(markdown: string): string {
  let s = markdown;
  s = s.replace(/<[^>\n]{1,200}>/g, " "); // html tags and <https://...> autolinks
  s = s.replace(/!\[[^\]\n]*\]\([^)\n]*\)/g, " "); // pictures
  s = s.replace(/\[([^\]\n]+)\]\((?:[^()\n]|\([^)\n]*\))*\)/g, "$1"); // [words](address)
  s = s.replace(/\[([^\]\n]+)\]\[[^\]\n]*\]/g, "$1"); // [words][ref]
  s = s.replace(/\bhttps?:\/\/[^\s)\]]+/g, " "); // a bare address
  s = s.replace(/\bwww\.[^\s)\]]+/g, " ");
  s = s.replace(/^\s{0,3}>\s?/gm, ""); // quotes
  s = s.replace(HEADING_ALL, "");
  s = s.replace(/^\s{0,6}(?:[-*+]|\d{1,3}[.)])\s+(\[[ xX]\]\s+)?/gm, ""); // list markers, task boxes
  s = s.replace(/^\s{0,3}([-*_])(\s*\1){2,}\s*$/gm, " "); // a rule
  s = s.replace(/`([^`\n]*)`/g, "$1"); // inline code keeps its words
  s = s.replace(/`+/g, "");
  s = s.replace(/(\*\*|__)(?=\S)([\s\S]*?\S)\1/g, "$2"); // bold
  s = s.replace(/(^|[\s(])[*_](?=\S)([^*_\n]*?\S)[*_](?=[\s).,!?:;]|$)/g, "$1$2"); // italic
  s = s.replace(/~~(?=\S)([\s\S]*?\S)~~/g, "$1");
  s = s.replace(/\*+/g, "");
  s = s.replace(EMOJI, "");
  s = s.replace(/\s+/g, " ").trim();
  // what is left is only punctuation (a link that was only an address)
  if (!/[\p{L}\p{N}]/u.test(s)) return "";
  return s;
}

const HEADING_ALL = /^\s{0,3}#{1,6}\s+/gm;

/** A list item or heading is said with a stop after it, so the voice pauses there. */
function withStop(words: string): string {
  if (!words) return "";
  return /[.!?…:;,]$/.test(words) ? words : `${words}.`;
}

/**
 * The text of the answer in a turn: what the model wrote after the person's newest message (its
 * text items, in order). Tool rows, questions and the rest are not spoken.
 */
export function answerSoFar(items: readonly { kind: string; text?: string }[]): string {
  let start = items.length;
  while (start > 0 && items[start - 1].kind !== "user") start--;
  return items
    .slice(start)
    // a turn Gary keeps quiet in (API 37) is not read out
    .filter((item) => item.kind === "text" && !sayingNothing(item.text ?? ""))
    .map((item) => item.text ?? "")
    .join("\n\n");
}

/**
 * The answer's text so far is complete: after it came something that is not text (a tool call, a
 * question), so the model has finished what it said before it, whatever its last character is.
 */
export function textClosed(items: readonly { kind: string }[]): boolean {
  let after = false;
  for (let i = items.length - 1; i >= 0 && items[i].kind !== "user"; i--) {
    if (items[i].kind === "text") return after;
    after = true;
  }
  return false;
}

/**
 * Pieces waiting to be spoken, joined so each request to the provider carries a good amount of
 * text: the first alone (so speech starts soon), then whatever has piled up, up to `most`
 * characters.
 */
export function nextChunk(waiting: string[], first: boolean, most = 400): { text: string; used: number } | null {
  if (!waiting.length) return null;
  if (first) return { text: waiting[0], used: 1 };
  let text = waiting[0];
  let used = 1;
  while (used < waiting.length && text.length + 1 + waiting[used].length <= most) {
    text += ` ${waiting[used]}`;
    used++;
  }
  return { text, used };
}
