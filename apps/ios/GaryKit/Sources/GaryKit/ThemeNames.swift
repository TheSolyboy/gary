import Foundation

// --- names that pass for Gary --------------------------------------------------------------------
//
// gary/themes/schema.py `passes_for_gary` in Swift (and apps/desktop/src/lib/themeNames.ts in
// TypeScript). A theme's name or author that, once case, accents, spacing, punctuation, invisible
// characters and the look-alike letters of other alphabets are folded away, contains "gary" or is
// only the words of the built-in look ("default", "original", "official", ...) is refused. The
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
    return ""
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
