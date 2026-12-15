"""Write the tables the Swift and TypeScript copies of `passes_for_gary` read.

The rule lives in gary/themes/schema.py. The phone (Swift) and the web UI (TypeScript) have no
`unicodedata`, so what that module reads from Python's Unicode data is written out here, once:

- LOOKALIKES: the letters of other alphabets, digits and signs that stand in for a Latin letter,
- LATIN: the other letters whose Unicode name says which Latin letter they are (a stroke, a hook,
  a small capital), as far as they survive NFKD,
- FOLDS: the characters whose case folding is not their lower case (sharp s, final sigma, the
  Cherokee letters, ...), as far as they survive NFKD,
- SCRIPT_NAMES and SCRIPTS: the alphabet of every letter that survives NFKD (schema.py
  `_script`, the first word of its Unicode name), as ranges of code points, for the rule that a
  name is written in one alphabet.

    python scripts/gen_theme_name_tables.py          # write both files
    python scripts/gen_theme_name_tables.py --check  # exit 1 when they are out of date
    python scripts/gen_theme_name_tables.py --confusables confusables.txt
        # exit 1 when schema.py's _CONFUSABLE_GARY is not what that file of Unicode's says

tests/test_theme_names.py runs the check, and the shared cases in tests/data/theme_names.json
are run through all three copies.
"""

from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gary.themes import schema  # noqa: E402

SWIFT = ROOT / "apps/ios/GaryKit/Sources/GaryKit/ThemeNameTables.swift"
TS = ROOT / "apps/desktop/src/lib/themeNameTables.ts"


def _hex(text: str) -> str:
    return "+".join(f"{ord(c):X}" for c in text)


def _scalars():
    for code in range(0x110000):
        if not 0xD800 <= code < 0xE000:
            yield chr(code)


def tables() -> dict[str, str]:
    """Each table as text: `code:value` pairs (hex), separated by commas, in code order."""
    lookalikes = {ch: letter for ch, letter in schema._LOOKALIKES.items()}
    latin: dict[str, str] = {}
    folds: dict[str, str] = {}
    for ch in _scalars():
        if unicodedata.normalize("NFKD", ch) != ch:
            continue  # the fold never sees it: it is taken apart first
        letter = schema._latin_of(ch)
        if letter and not ch.isascii():
            latin[ch] = letter
        if ch.casefold() != ch.lower():
            folds[ch] = ch.casefold()
    return {
        "LOOKALIKES": ",".join(f"{_hex(k)}:{_hex(v)}" for k, v in sorted(lookalikes.items())),
        "LATIN": ",".join(f"{_hex(k)}:{_hex(v)}" for k, v in sorted(latin.items())),
        "FOLDS": ",".join(f"{_hex(k)}:{_hex(v)}" for k, v in sorted(folds.items())),
    }


def scripts() -> tuple[list[str], str]:
    """The alphabets' names, and `start-end:index` ranges (hex) of the letters of each."""
    names: list[str] = []
    ranges: list[list[int]] = []
    for ch in _scalars():
        if unicodedata.normalize("NFKD", ch) != ch:
            continue  # the rule never sees it: it is taken apart first
        script = schema._script(ch)
        if not script:
            continue
        if script not in names:
            names.append(script)
        index, code = names.index(script), ord(ch)
        if ranges and ranges[-1][2] == index and ranges[-1][1] == code - 1:
            ranges[-1][1] = code
        else:
            ranges.append([code, code, index])
    text = ",".join(f"{a:X}:{i}" if a == b else f"{a:X}-{b:X}:{i}" for a, b, i in ranges)
    return names, text


def confusables(path: Path) -> str:
    """What schema.py's _CONFUSABLE_GARY must be, from Unicode's confusables.txt: every character
    whose prototype is one of g a r y (either case) that NFKD leaves as it is and the fold does not
    already read as that letter, and that character's other case."""
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        source, target = (
            "".join(chr(int(code, 16)) for code in part.split()) for part in line.split(";")[:2]
        )
        if len(source) != 1 or len(target) != 1 or target.lower() not in "gary":
            continue
        if not target.isascii() or unicodedata.normalize("NFKD", source) != source:
            continue
        found[source] = target.lower()
    # read by the fold as it is without the list: what it already gets right needs no entry
    listed = {chr(int(pair.split(":")[0], 16)) for pair in schema._CONFUSABLE_GARY.split()}
    saved = {ch: schema._LOOKALIKES.pop(ch) for ch in listed if ch in schema._LOOKALIKES}
    try:

        def reads(ch: str, letter: str) -> bool:
            return schema._fold(f"x{ch}x")[1:-1] == letter

        wanted = {ch: letter for ch, letter in found.items() if not reads(ch, letter)}
        for ch, letter in list(wanted.items()):
            for other in {ch.lower(), ch.upper(), ch.casefold()}:
                if len(other) == 1 and other != ch and other not in wanted:
                    stable = unicodedata.normalize("NFKD", other) == other
                    if stable and not reads(other, letter):
                        wanted[other] = letter
    finally:
        schema._LOOKALIKES.update(saved)
    return " ".join(f"{ord(ch):04X}:{letter}" for ch, letter in sorted(wanted.items()))


def _wrap(text: str, indent: str, width: int = 96) -> list[str]:
    lines: list[str] = []
    line = ""
    for part in text.split(","):
        piece = part + ","
        if line and len(indent) + len(line) + len(piece) > width:
            lines.append(line)
            line = ""
        line += piece
    if line:
        lines.append(line)
    lines[-1] = lines[-1].removesuffix(",")
    return lines


def header(comment: str) -> str:
    return (
        f"{comment} Generated by scripts/gen_theme_name_tables.py from gary/themes/schema.py "
        f"(Unicode {unicodedata.unidata_version}). Do not edit.\n"
    )


def swift() -> str:
    out = [header("//"), "\n"]
    out.append(
        "/// What schema.py reads from Python's Unicode data, for `passesForGary`.\n"
        "/// Each table is `code:value` pairs in hex (a value may be several codes joined by +).\n"
        "enum ThemeNameTables {\n"
    )
    for name, text in tables().items():
        out.append(f"    static let {name.lower()} =\n")
        lines = _wrap(text, "        ")
        for i, line in enumerate(lines):
            end = "\n" if i == len(lines) - 1 else " +\n"
            out.append(f'        "{line}"{end}')
        out.append("\n")
    names, ranges = scripts()
    out.append("    /// The alphabets, by the first word of their letters' Unicode names.\n")
    out.append(f'    static let scriptNames = "{",".join(names)}"\n\n')
    out.append(
        "    /// `start-end:index` (hex start and end) of the letters of each alphabet; one long\n"
    )
    out.append("    /// literal, its line breaks dropped when it is read.\n")
    out.append('    static let scripts = """\n')
    for line in _wrap(ranges, "        "):
        out.append(f"        {line}\n")
    out.append('        """\n')
    out.append("}\n")
    return "".join(out)


def ts() -> str:
    out = [header("//"), "\n"]
    out.append(
        "/** What schema.py reads from Python's Unicode data, for `passesForGary`.\n"
        " * Each table is `code:value` pairs in hex (several codes joined by +). */\n"
    )
    for name, text in tables().items():
        out.append(f"export const {name} =\n")
        lines = _wrap(text, "  ")
        for i, line in enumerate(lines):
            end = ";\n" if i == len(lines) - 1 else " +\n"
            out.append(f'  "{line}"{end}')
        out.append("\n")
    names, ranges = scripts()
    out.append("/** The alphabets, by the first word of their letters' Unicode names. */\n")
    out.append(f'export const SCRIPT_NAMES = "{",".join(names)}";\n\n')
    out.append("/** `start-end:index` (hex start and end) of the letters of each alphabet. */\n")
    out.append("export const SCRIPTS =\n")
    lines = _wrap(ranges, "  ")
    for i, line in enumerate(lines):
        end = ";\n" if i == len(lines) - 1 else " +\n"
        out.append(f'  "{line}"{end}')
    return "".join(out).rstrip("\n") + "\n"


def stale() -> list[Path]:
    wanted = ((SWIFT, swift()), (TS, ts()))
    return [path for path, text in wanted if not path.exists() or path.read_text() != text]


def main(argv: list[str]) -> int:
    if "--confusables" in argv:
        wanted = confusables(Path(argv[argv.index("--confusables") + 1]))
        have = " ".join(schema._CONFUSABLE_GARY.split())
        if wanted != have:
            print(f"schema.py _CONFUSABLE_GARY should be:\n{wanted}")
            return 1
        return 0
    if "--check" in argv:
        bad = stale()
        for path in bad:
            print(f"out of date: {path.relative_to(ROOT)}")
        return 1 if bad else 0
    SWIFT.write_text(swift())
    TS.write_text(ts())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
