/**
 * Names that pass for Gary: gary/themes/schema.py `passes_for_gary` in TypeScript. A theme's name
 * or author that, once case, accents, spacing, punctuation, invisible characters and the
 * look-alike letters of other alphabets are folded away, contains "gary" or is only the words of
 * the built-in look ("default", "original", "official", ...) is refused, and so is one whose
 * letters mix alphabets (Latin with Chinese, Japanese or Korean is the one mix allowed). The rule is the daemon's;
 * this copy keeps a theme the daemon was never asked about (or an older daemon let through) from
 * showing under such a name. Both are run through the same cases (tests/data/theme_names.json).
 * What Python reads from `unicodedata` is in themeNameTables.ts (scripts/gen_theme_name_tables.py).
 */
import { FOLDS, LATIN, LOOKALIKES, SCRIPTS, SCRIPT_NAMES } from "./themeNameTables";

const parse = (text: string) => {
  const table = new Map<number, string>();
  for (const pair of text.split(",")) {
    const [key, value] = pair.split(":");
    table.set(
      parseInt(key, 16),
      value
        .split("+")
        .map((code) => String.fromCodePoint(parseInt(code, 16)))
        .join(""),
    );
  }
  return table;
};

/** The alphabet of each letter (schema.py `_script`): sorted ranges, found by halving. */
const scriptNames = SCRIPT_NAMES.split(",");
const scriptRanges = SCRIPTS.replace(/\s+/g, "")
  .split(",")
  .map((item) => {
    const [span, index] = item.split(":");
    const [start, end = start] = span.split("-");
    return [parseInt(start, 16), parseInt(end, 16), Number(index)] as const;
  });

/** The alphabet a letter is from (LATIN, CYRILLIC, CJK for Chinese, Japanese and Korean, ...),
 * or "" for what is not a letter. */
export function scriptOf(code: number): string {
  let low = 0;
  let high = scriptRanges.length - 1;
  while (low <= high) {
    const mid = (low + high) >> 1;
    const [start, end, index] = scriptRanges[mid];
    if (code < start) high = mid - 1;
    else if (code > end) low = mid + 1;
    else return scriptNames[index];
  }
  return "";
}

/** Why a text mixes alphabets as a look-alike does, or "" (schema.py `_mixed`). */
function mixed(text: string): string {
  const scripts: string[] = [];
  for (const ch of text.normalize("NFKD")) {
    const script = scriptOf(ch.codePointAt(0) as number);
    if (script && !scripts.includes(script)) scripts.push(script);
  }
  if (scripts.length <= 1 || (scripts.length === 2 && scripts.includes("LATIN") && scripts.includes("CJK"))) return "";
  const title = (name: string) => name.charAt(0) + name.slice(1).toLowerCase();
  return `it mixes the letters of ${scripts.slice(0, 2).map(title).join(" and ")} (a look-alike hides that way); write it in one alphabet`;
}

const lookalikes = parse(LOOKALIKES);
const latin = parse(LATIN);
const folds = parse(FOLDS);

/** Letters and signs that draw nothing. */
const INVISIBLE = new Set([0x3164, 0xffa0, 0x115f, 0x1160, 0x2800]);
const OWN_WORDS = ["default", "builtin", "built", "original", "official", "standard", "system", "stock", "factory", "own"];
const FILLER_WORDS = ["look", "theme", "the", "a", "of", "in"];
const ALL_WORDS = [...OWN_WORDS, ...FILLER_WORDS];

const dropped = /^[\p{M}\p{C}\p{Z}]$/u;
/** Modifier letters and signs left over once decomposed (the ring of ẚ). */
const modifier = /^[\p{Lm}\p{Sk}]$/u;
const alnum = /^[\p{L}\p{N}]$/u;

/** The skeleton of a name (schema.py `_fold`). `one` is the letter a "1" stands for. */
export function foldName(text: string, one = "l"): string {
  let out = "";
  for (const ch of text.normalize("NFKD")) {
    const code = ch.codePointAt(0) as number;
    if (ch === "1") {
      out += one;
    } else if (INVISIBLE.has(code) || dropped.test(ch)) {
      continue;
    } else if (lookalikes.has(code)) {
      out += lookalikes.get(code);
    } else if (modifier.test(ch)) {
      continue;
    } else {
      for (const part of folds.get(code) ?? ch.toLowerCase()) {
        const letter = lookalikes.get(part.codePointAt(0) as number) || latin.get(code) || latin.get(part.codePointAt(0) as number);
        out += letter || (alnum.test(part) ? part : "");
      }
    }
  }
  return out.toLowerCase();
}

/** Whether `text` is made only of the words of the built-in look and filler words (one run of them). */
function onlyWords(text: string): boolean {
  const reach = [true];
  for (let i = 1; i <= text.length; i++) {
    reach[i] = ALL_WORDS.some((word) => i >= word.length && reach[i - word.length] && text.slice(i - word.length, i) === word);
  }
  return text.length > 0 && reach[text.length];
}

/** Why `text` (a theme's name or author) passes itself off as Gary or as the built-in look, or "". */
export function passesForGary(text: string): string {
  for (const one of ["l", "i"]) {
    const folded = foldName(text, one);
    if (folded.includes("gary")) return 'it contains "Gary" (in any case, spacing, accents or look-alike letters)';
    if (onlyWords(folded) && OWN_WORDS.some((word) => folded.includes(word))) {
      return "it only names the built-in look (default, built-in, original, official, ...)";
    }
  }
  return mixed(text);
}

/** The sentence for a theme whose name or author is refused, or null when both are fine: what the
 * app shows where the daemon's `problem` would be (GaryKit `themeNameProblem` on the phone). */
export function themeNameProblem(name: unknown, author: unknown): string | null {
  for (const [what, text] of [
    ["name", name],
    ["author", author],
  ] as const) {
    const why = typeof text === "string" ? passesForGary(text) : "";
    if (why) return `The ${what} may not pass for Gary or his own look: ${why}.`;
  }
  return null;
}

/** What a theme is called where its own name may not be shown. */
export const REFUSED_THEME_NAME = "A theme with a hidden name";
