import Foundation

// --- names that pass for Gary --------------------------------------------------------------------
//
// gary/themes/schema.py `passes_for_gary` in Swift (and apps/desktop/src/lib/themeNames.ts in
// TypeScript). A theme's name or author that, once case, accents, spacing, punctuation, invisible
// characters and the look-alike letters of other alphabets are folded away, contains "gary" or is
// only the words of the built-in look ("default", "original", "official", ...) is refused, and so
// is one whose letters mix alphabets (Latin with Chinese, Japanese or Korean is the one mix). The
// daemon applies the rule when it installs a theme; the phone applies it to every theme it shows,
// so a theme the daemon was never asked about (or an older daemon let through) never shows under
// such a name. Both are run through the same cases (tests/data/theme_names.json, read by
// GaryTests/ThemeNamesTests.swift). What Python reads from `unicodedata` is in ThemeNameTables.swift.

private func parseTable(_ text: String) -> [UInt32: [Unicode.Scalar]] {
    var table: [UInt32: [Unicode.Scalar]] = [:]
    for pair in text.split(separator: ",") {
        let sides = pair.split(separator: ":")
        guard sides.count == 2, let key = UInt32(sides[0], radix: 16) else { continue }
        table[key] = sides[1].split(separator: "+").compactMap { UInt32($0, radix: 16).flatMap(Unicode.Scalar.init) }
    }
    return table
}

/// The alphabet of each letter (schema.py `_script`): sorted ranges of code points.
private let scriptNames = ThemeNameTables.scriptNames.split(separator: ",").map(String.init)
private let scriptRanges: [(start: UInt32, end: UInt32, index: Int)] = ThemeNameTables.scripts
    .split(whereSeparator: { $0 == "," || $0 == "\n" || $0 == " " })
    .compactMap { item in
        let sides = item.split(separator: ":")
        guard sides.count == 2, let index = Int(sides[1]) else { return nil }
        let span = sides[0].split(separator: "-")
        guard let start = UInt32(span[0], radix: 16) else { return nil }
        let end = span.count > 1 ? UInt32(span[1], radix: 16) ?? start : start
        return (start, end, index)
    }

/// The alphabet a letter is from (LATIN, CYRILLIC, CJK for Chinese, Japanese and Korean, ...), or
/// "" for what is not a letter.
public func themeNameScript(_ code: UInt32) -> String {
    var low = 0
    var high = scriptRanges.count - 1
    while low <= high {
        let mid = (low + high) / 2
        let range = scriptRanges[mid]
        if code < range.start {
            high = mid - 1
        } else if code > range.end {
            low = mid + 1
        } else {
            return scriptNames[range.index]
        }
    }
    return ""
}

/// Why a text mixes alphabets as a look-alike does, or "" (schema.py `_mixed`): its letters must
/// all be of one alphabet, or Latin with Chinese, Japanese or Korean.
private func mixedAlphabets(_ text: String) -> String {
    var scripts: [String] = []
    for scalar in text.decomposedStringWithCompatibilityMapping.unicodeScalars {
        let script = themeNameScript(scalar.value)
        if !script.isEmpty && !scripts.contains(script) { scripts.append(script) }
    }
    if scripts.count <= 1 || Set(scripts) == ["LATIN", "CJK"] { return "" }
    let shown = scripts.prefix(2).map { String($0.prefix(1)) + $0.dropFirst().lowercased() }.joined(separator: " and ")
    return "it mixes the letters of \(shown) (a look-alike hides that way); write it in one alphabet"
}

private let lookalikes = parseTable(ThemeNameTables.lookalikes)
private let latinNames = parseTable(ThemeNameTables.latin)
private let caseFolds = parseTable(ThemeNameTables.folds)

/// Letters and signs that draw nothing.
private let invisible: Set<UInt32> = [0x3164, 0xFFA0, 0x115F, 0x1160, 0x2800]
private let ownWords = [
    "default", "builtin", "built", "original", "official", "standard", "system", "stock", "factory", "own",
]
private let fillerWords = ["look", "theme", "the", "a", "of", "in"]

/// A mark, a control or format character, a separator or a code nothing is assigned to: dropped.
private func isDropped(_ scalar: Unicode.Scalar) -> Bool {
    switch scalar.properties.generalCategory {
    case .nonspacingMark, .spacingMark, .enclosingMark, .control, .format, .surrogate, .privateUse, .unassigned,
        .spaceSeparator, .lineSeparator, .paragraphSeparator:
        return true
    default:
        return false
    }
}

/// A modifier letter or sign, left over once decomposed (the ring of ẚ): dropped.
private func isModifier(_ scalar: Unicode.Scalar) -> Bool {
    switch scalar.properties.generalCategory {
    case .modifierLetter, .modifierSymbol: return true
    default: return false
    }
}

/// Python's str.isalnum(): a letter, or anything with a numeric value.
private func isLetterOrNumber(_ scalar: Unicode.Scalar) -> Bool {
    switch scalar.properties.generalCategory {
    case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter:
        return true
    default:
        return scalar.properties.numericType != nil
    }
}

/// The skeleton of a name (schema.py `_fold`): what is left once case, accents, spacing,
/// punctuation, invisible characters and the look-alikes of other alphabets are folded away.
/// `one` is the letter a "1" stands for.
public func foldThemeName(_ text: String, one: Character = "l") -> String {
    var out = String.UnicodeScalarView()
    for scalar in text.decomposedStringWithCompatibilityMapping.unicodeScalars {
        let code = scalar.value
        if scalar == "1" {
            out.append(contentsOf: String(one).unicodeScalars)
        } else if invisible.contains(code) || isDropped(scalar) {
            continue
        } else if let letter = lookalikes[code] {
            out.append(contentsOf: letter)
        } else if isModifier(scalar) {
            continue
        } else {
            let folded = caseFolds[code] ?? Array(scalar.properties.lowercaseMapping.unicodeScalars)
            for part in folded {
                if let letter = lookalikes[part.value] ?? latinNames[code] ?? latinNames[part.value] {
                    out.append(contentsOf: letter)
                } else if isLetterOrNumber(part) {
                    out.append(part)
                }
            }
        }
    }
    return String(out).lowercased()
}

/// Whether `text` is nothing but the words of the built-in look and filler words, one after the
/// other (schema.py `_ONLY_OWN_WORDS`).
private func onlyOwnWords(_ text: String) -> Bool {
    let letters = Array(text.unicodeScalars)
    guard !letters.isEmpty else { return false }
    let words = (ownWords + fillerWords).map { Array($0.unicodeScalars) }
    var reach = [Bool](repeating: false, count: letters.count + 1)
    reach[0] = true
    for end in 1...letters.count {
        for word in words where end >= word.count && reach[end - word.count] {
            if Array(letters[(end - word.count)..<end]) == word {
                reach[end] = true
                break
            }
        }
    }
    return reach[letters.count]
}

/// Why `text` (a theme's name or author) passes itself off as Gary or as the built-in look, or ""
/// when it does not. The words are the daemon's.
public func passesForGary(_ text: String) -> String {
    for one: Character in ["l", "i"] {
        let folded = foldThemeName(text, one: one)
        if folded.contains("gary") {
            return "it contains \"Gary\" (in any case, spacing, accents or look-alike letters)"
        }
        if onlyOwnWords(folded), ownWords.contains(where: { folded.contains($0) }) {
            return "it only names the built-in look (default, built-in, original, official, ...)"
        }
    }
    return mixedAlphabets(text)
}

/// The sentence for a theme whose name or author is refused, or nil when both are fine: what the
/// phone shows where the daemon's `problem` would be.
public func themeNameProblem(name: String, author: String) -> String? {
    for (what, text) in [("name", name), ("author", author)] {
        let why = passesForGary(text)
        if !why.isEmpty { return "The \(what) may not pass for Gary or his own look: \(why)." }
    }
    return nil
}

// --- a theme is always shown as a theme -----------------------------------------------------------
//
// The desktop's lib/themeLabel.ts: Gary's own look is named by the app, plain and without an id,
// and every theme by its name in quotes (with its id where there is room, and its author in
// quotes), so no name, whatever its letters, reads as Gary's own look.

/// What the app calls Gary's own look, in its own words.
public let ownLookName = "Gary's own look"

/// A theme's name or author as it may be printed: no quotes or brackets (they become '), no
/// control, direction or invisible characters.
public func printableThemeText(_ text: String) -> String {
    var out = String.UnicodeScalarView()
    for scalar in text.unicodeScalars {
        let v = scalar.value
        let hidden = v <= 0x1F || (0x7F...0x9F).contains(v) || v == 0xAD || (0x200B...0x200F).contains(v)
            || (0x202A...0x202E).contains(v) || (0x2060...0x206F).contains(v) || v == 0xFEFF
        if hidden { continue }
        if "\"“”()".unicodeScalars.contains(scalar) {
            out.append("'")
        } else {
            out.append(scalar)
        }
    }
    return String(out).trimmingCharacters(in: .whitespaces)
}

/// A theme's name in quotes, always a theme's, never Gary's own look: “Dusk”, or "a theme" when
/// nothing printable is left.
public func quotedThemeName(_ name: String?) -> String {
    let text = printableThemeText(name ?? "")
    return text.isEmpty ? "a theme" : "“\(text)”"
}

/// A theme as a theme: its name in quotes and the id it has on this Gary, “Dusk” (someone/dusk).
public func themeLabel(name: String?, id: String) -> String {
    "\(quotedThemeName(name)) (\(printableThemeText(id)))"
}
