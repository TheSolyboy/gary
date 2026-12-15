/**
 * Names that pass for Gary: gary/themes/schema.py `passes_for_gary` in TypeScript. A theme's name
 * or author that, once case, accents, spacing, punctuation, invisible characters and the
 * look-alike letters of other alphabets are folded away, contains "gary" or is only the words of
 * the built-in look ("default", "original", "official", ...) is refused. The rule is the daemon's;
 * this copy keeps a theme the daemon was never asked about (or an older daemon let through) from
 * showing under such a name. Both are run through the same cases (tests/data/theme_names.json).
 * What Python reads from `unicodedata` is in themeNameTables.ts (scripts/gen_theme_name_tables.py).
 */
import { FOLDS, LATIN, LOOKALIKES } from "./themeNameTables";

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

const lookalikes = parse(LOOKALIKES);
const latin = parse(LATIN);
const folds = parse(FOLDS);

/** Letters and signs that draw nothing. */
const INVISIBLE = new Set([0x3164, 0xffa0, 0x115f, 0x1160, 0x2800]);
const OWN_WORDS = ["default", "builtin", "built", "original", "official", "standard", "system", "stock", "factory", "own"];
const FILLER_WORDS = ["look", "theme", "the", "a", "of", "in"];
const ALL_WORDS = [...OWN_WORDS, ...FILLER_WORDS];

const dropped = /^[\p{M}\p{C}\p{Z}]$/u;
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
  return "";
}
