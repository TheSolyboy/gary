import Foundation

/*
 What voice mode reads aloud of an answer, and in which pieces. A port of the desktop's
 apps/desktop/src/lib/voiceSpeech.ts (and questionLine from voice.ts): the two must not drift.

 The answer streams in as markdown. `Sentences` takes the text as it grows and hands out each
 sentence as soon as it is complete, so the first one can be spoken while the model is still
 writing the rest. Only the answer's words are spoken: a code block or a table becomes one short
 line saying it is on screen, links keep their words and lose the address, and markdown's
 symbols are never read out. The transcript shows the whole answer as usual.

 Offsets are JavaScript's: UTF-16 code units. The text is scanned as an NSString, and the
 regular expressions spell out what JavaScript means by `\s`, `\d`, `\b`, `^` and `$`, because
 ICU's versions of those differ at the edges (ICU's `\d` takes any script's digits, for one).
 */

/// Said instead of a code block or a table (once each per answer).
public enum OnScreen {
    public static let code = "There is code on screen."
    public static let table = "There is a table on screen."
}

/// A sentence longer than this without an end is cut at a comma or a space, so speech starts.
public let longestSentence = 280

/// Words ending in a full stop that do not end a sentence (compared in lower case).
private let abbreviations: Set<String> = [
    "e.g", "i.e", "etc", "vs", "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "no", "nr",
    "approx", "incl", "fig", "ca", "cf", "ft", "min", "max", "dept", "est", "jan", "feb", "mar",
    "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "mon", "tue", "wed", "thu",
    "fri", "sat", "sun", "bl.a", "f.eks", "osv", "dvs", "ca", "kl", "mv", "nb", "pga", "ev",
]

// MARK: - JavaScript's regex words, for ICU

/// The characters JavaScript's `\s` matches (and `trim()` removes), for use inside `[...]`.
private let spaceSet = #"\t\n\u000B\f\r \u00A0\u1680\u2000-\u200A\u2028\u2029\u202F\u205F\u3000\uFEFF"#
/// JavaScript's `\s` and `\S`.
private let space = "[\(spaceSet)]"
private let nonSpace = "[^\(spaceSet)]"
/// JavaScript's `^` and `$` under the `m` flag: the ends of the text, or next to a line break.
/// (ICU's own multiline mode also breaks lines at \u000B, \u000C and \u0085, and not inside \r\n.)
private let startOfLine = #"(?:\A|(?<=[\n\r\u2028\u2029]))"#
private let endOfLine = #"(?=[\n\r\u2028\u2029]|\z)"#
/// JavaScript's `\b` before a word character: no ASCII word character just before.
private let wordStart = "(?<![A-Za-z0-9_])"

/// One compiled pattern. NSRegularExpression is immutable and safe to share between threads.
private struct Pattern: @unchecked Sendable {
    let regex: NSRegularExpression

    init(_ pattern: String) {
        regex = try! NSRegularExpression(pattern: pattern)
    }

    func test(_ text: NSString) -> Bool {
        regex.firstMatch(in: text as String, range: NSRange(location: 0, length: text.length)) != nil
    }

    func firstMatch(_ text: NSString) -> NSTextCheckingResult? {
        regex.firstMatch(in: text as String, range: NSRange(location: 0, length: text.length))
    }

    /// What the first group caught in the first match, or nil when nothing matches.
    func firstGroup(_ text: NSString) -> String? {
        guard let range = firstMatch(text)?.range(at: 1), range.location != NSNotFound else { return nil }
        return slice(text, range.location, NSMaxRange(range)) as String
    }

    /// Every match replaced (JavaScript's `g` flag); `$1` in the template is the first group.
    func replace(_ text: String, _ template: String) -> String {
        regex.stringByReplacingMatches(
            in: text, range: NSRange(location: 0, length: (text as NSString).length), withTemplate: template)
    }
}

private let fence = Pattern(#"\A\#(space){0,3}(```|~~~)"#)
private let tableRow = Pattern(#"\A\#(space){0,3}\|"#)
private let listItem = Pattern(#"\A\#(space){0,6}([-*+]|[0-9]{1,3}[.)])\#(space)+"#)
private let heading = Pattern(#"\A\#(space){0,3}#{1,6}\#(space)+"#)
private let blankLine = Pattern(#"\A\#(space)*\n"#)

// MARK: - UTF-16 helpers

private let newline: UInt16 = 0x0A

/// What JavaScript's `\s` matches, for one code unit.
private func isSpace(_ unit: UInt16) -> Bool {
    switch unit {
    case 0x09...0x0D, 0x20, 0xA0, 0x1680, 0x2000...0x200A, 0x2028, 0x2029, 0x202F, 0x205F, 0x3000,
        0xFEFF:
        return true
    default:
        return false
    }
}

private func isSpaceOrTab(_ unit: UInt16) -> Bool {
    unit == 0x20 || unit == 0x09
}

/**
 JavaScript's `slice(from, to)`, in UTF-16 units. JavaScript can cut an emoji in two (a long
 sentence cut at the longest, with no space to cut at) and keep a lone half; NSString's substring
 traps on that on Linux, and Swift strings cannot hold one. Here a lone half becomes U+FFFD,
 which is one unit too, so every offset stays JavaScript's.
 */
private func slice(_ text: NSString, _ from: Int, _ to: Int? = nil) -> NSString {
    let end = to ?? text.length
    guard end > from else { return "" }
    var units = [UInt16](repeating: 0, count: end - from)
    text.getCharacters(&units, range: NSRange(location: from, length: end - from))
    return NSString(string: String(decoding: units, as: UTF16.self))
}

/// The first "\n" at or after `from`, or -1 (JavaScript's `indexOf("\n", from)`).
private func indexOfNewline(_ text: NSString, from: Int) -> Int {
    var i = max(from, 0)
    while i < text.length {
        if text.character(at: i) == newline { return i }
        i += 1
    }
    return -1
}

/// JavaScript's `lastIndexOf(needle)`: where `needle` last starts in `text`, or -1.
private func lastIndex(of needle: String, in text: NSString) -> Int {
    let found = text.range(of: needle, options: [.literal, .backwards])
    return found.location == NSNotFound ? -1 : found.location
}

/// JavaScript's `trim()`: no `\s` characters at either end.
private func trimmed(_ text: String) -> String {
    let units = Array(text.utf16)
    var start = 0
    var end = units.count
    while start < end && isSpace(units[start]) { start += 1 }
    while end > start && isSpace(units[end - 1]) { end -= 1 }
    if start == 0 && end == units.count { return text }
    return String(decoding: units[start..<end], as: UTF16.self)
}

// MARK: - Sentences

/**
 Feed it the whole answer so far (`push`), as often as it grows; it remembers how far it has
 read. `end()` when the answer is complete gives what is left, a sentence that never ended too.
 */
public final class Sentences {
    private var read = 0
    private var saidCode = false
    private var saidTable = false
    private let codeLine: String
    private let tableLine: String

    /// What is said in place of a code block and a table (in the car: that they are in the chat).
    public init(code: String = OnScreen.code, table: String = OnScreen.table) {
        codeLine = code
        tableLine = table
    }

    public func push(_ text: String) -> [String] {
        take(NSString(string: text), done: false)
    }

    public func end(_ text: String) -> [String] {
        take(NSString(string: text), done: true)
    }

    private func take(_ text: NSString, done: Bool) -> [String] {
        var out: [String] = []
        // the answer was replaced (a retry started over): read the new one from its start
        if text.length < read { read = 0 }
        while let piece = next(text, done: done) {
            if !piece.isEmpty { out.append(piece) }
        }
        return out
    }

    /// The next spoken piece ("" for something skipped), or nil when more text is needed.
    private func next(_ text: NSString, done: Bool) -> String? {
        var at = read
        while at < text.length && isSpace(text.character(at: at)) { at += 1 }
        if at >= text.length {
            if done { read = text.length }
            return nil
        }
        // what begins a line decides how it is read: code, a table, a list item or a heading
        var lineStart = at - 1
        while lineStart >= 0 && text.character(at: lineStart) != newline { lineStart -= 1 }
        lineStart += 1
        var onlyIndent = true
        for i in lineStart..<at where !isSpaceOrTab(text.character(at: i)) { onlyIndent = false }
        if onlyIndent {
            let line = slice(text, lineStart)
            if fence.test(line) { return block(text, start: lineStart, done: done) }
            if tableRow.test(line) { return table(text, start: lineStart, done: done) }
            let end = indexOfNewline(line, from: 0)
            let first = end == -1 ? line : slice(line, 0, end)
            if listItem.test(first) || heading.test(first) {
                if end == -1 && !done { return nil }
                read = end == -1 ? text.length : lineStart + end + 1
                return withStop(speakable(first as String))
            }
        }
        // prose: up to the end of a sentence, a paragraph, or a line before a block
        let rest = slice(text, at)
        guard let cut = sentenceEnd(rest, done: done) else { return nil }
        read = at + cut
        return speakable(slice(rest, 0, cut) as String)
    }

    /// A fenced code block: wait for its closing fence, then say once that code is on screen.
    private func block(_ text: NSString, start: Int, done: Bool) -> String? {
        let from = slice(text, start)
        let opened = fence.firstGroup(from) ?? "```"
        let body = start + indexOfNewline(from, from: 0) + 1
        var close = -1
        if body > start {
            let closing = Pattern(#"\#(startOfLine)\#(space){0,3}\#(opened)\#(space)*\#(endOfLine)"#)
            if let found = closing.firstMatch(slice(text, body)) {
                close = body + found.range.location + found.range.length
            }
        }
        if close == -1 {
            if !done { return nil }
            close = text.length
        }
        read = close
        if saidCode { return "" }
        saidCode = true
        return codeLine
    }

    /// A table: rows until a line that is not one, then once that a table is on screen.
    private func table(_ text: NSString, start: Int, done: Bool) -> String? {
        var at = start
        while true {
            let end = indexOfNewline(text, from: at)
            if end == -1 {
                if !done { return nil }
                at = text.length
                break
            }
            at = end + 1
            // the next line says whether the table goes on: wait for its first character
            var first = at
            while first < text.length && isSpaceOrTab(text.character(at: first)) { first += 1 }
            if first >= text.length {
                if !done { return nil }
                break
            }
            if text.character(at: first) != 0x7C { break }  // "|"
        }
        read = at
        if saidTable { return "" }
        saidTable = true
        return tableLine
    }
}

// MARK: - Where a sentence ends

/**
 Where the first sentence of `text` ends (a UTF-16 offset just past it and the space after), or
 nil when it has not ended yet. A full stop in a number (3.5), an abbreviation (e.g.), an initial
 (J. Smith) or a list's number does not end a sentence; a blank line or a block starting on the
 next line does.
 */
public func sentenceEnd(_ text: String, done: Bool = false) -> Int? {
    sentenceEnd(NSString(string: text), done: done)
}

private func sentenceEnd(_ text: NSString, done: Bool) -> Int? {
    let count = text.length
    var i = 0
    while i < count {
        let c = text.character(at: i)
        if c == newline {
            let after = slice(text, i + 1)
            // a paragraph ends here, or a list, a table or code starts on the next line
            if blankLine.test(after) || fence.test(after) || tableRow.test(after) || listItem.test(after)
                || heading.test(after)
            {
                return i + 1
            }
            if after.length == 0 && !done { return nil }
            i += 1
            continue
        }
        // . ! ? … 。
        guard c == 0x2E || c == 0x21 || c == 0x3F || c == 0x2026 || c == 0x3002 else {
            i += 1
            continue
        }
        // closing quotes and brackets belong to the sentence
        var j = i + 1
        while j < count && closes(text.character(at: j)) { j += 1 }
        if j >= count {
            if done { return count }
            return nil  // the next character decides: "3." may become "3.5"
        }
        if !isSpace(text.character(at: j)) {
            i += 1
            continue
        }
        if c == 0x2E && !ends(before: slice(text, 0, i), after: slice(text, j)) {
            i += 1
            continue
        }
        while j < count && isSpaceOrTab(text.character(at: j)) { j += 1 }
        if j < count && text.character(at: j) == newline { j += 1 }
        return j
    }
    if done { return count }
    if count > longestSentence { return longCut(text) }
    return nil
}

/// What may follow a sentence's last mark and still belong to it: . ! ? … " ' ” ’ ) ] * _
private func closes(_ unit: UInt16) -> Bool {
    switch unit {
    case 0x2E, 0x21, 0x3F, 0x2026, 0x22, 0x27, 0x201D, 0x2019, 0x29, 0x5D, 0x2A, 0x5F:
        return true
    default:
        return false
    }
}

private let lastWord = Pattern(#"([\p{L}\p{N}.]+)\z"#)
private let capitalNext = Pattern(#"\A\#(space)+\p{Lu}"#)
private let lowerNext = Pattern(#"\A\#(space)+\p{Ll}"#)
private let initial = Pattern(#"\A\p{Lu}\z"#)
private let smallNumber = Pattern(#"\A[0-9]{1,3}\z"#)
private let dottedWord = Pattern(#"\p{L}\.\p{L}"#)

/// Whether a full stop after `before` ends the sentence, given what follows it.
private func ends(before: NSString, after: NSString) -> Bool {
    let word = lastWord.firstGroup(before) ?? ""
    let lower = word.lowercased()
    let wordText = NSString(string: word)
    if abbreviations.contains(lower) {
        // "etc." at the end of a sentence followed by a capital is still an end
        return lower == "etc" && capitalNext.test(after)
    }
    if initial.test(wordText) { return false }  // an initial: J. Smith
    // a new sentence starts with a capital, a digit or a quote: "kr. now" goes on
    if lowerNext.test(after) { return false }
    if smallNumber.test(wordText) && onlyIndentBefore(before, wordLength: wordText.length) {
        return false  // "3. " at the start of a line is a list's number
    }
    if dottedWord.test(wordText) { return !lowerNext.test(after) }  // "e.g." styles, unknown ones
    return true
}

/// Whether the line `before` ends on holds only spaces ahead of its last `wordLength` units.
private func onlyIndentBefore(_ before: NSString, wordLength: Int) -> Bool {
    var i = before.length - wordLength - 1
    while i >= 0 {
        let unit = before.character(at: i)
        if unit == newline { return true }
        if !isSpace(unit) { return false }
        i -= 1
    }
    return true
}

/// A very long sentence: cut after the last comma, or else the last space, before the longest.
private func longCut(_ text: NSString) -> Int {
    let head = slice(text, 0, longestSentence)
    let comma = max(lastIndex(of: ", ", in: head), lastIndex(of: "; ", in: head), lastIndex(of: ": ", in: head))
    // longest / 3 is 93.3 in JavaScript; for a whole number "> 93" says the same
    if comma > longestSentence / 3 { return comma + 2 }
    let space = lastIndex(of: " ", in: head)
    return space > 0 ? space + 1 : longestSentence
}

// MARK: - What is left out of speech

private let htmlTag = Pattern(#"<[^>\n]{1,200}>"#)
private let picture = Pattern(#"!\[[^\]\n]*\]\([^)\n]*\)"#)
private let link = Pattern(#"\[([^\]\n]+)\]\((?:[^()\n]|\([^)\n]*\))*\)"#)
private let refLink = Pattern(#"\[([^\]\n]+)\]\[[^\]\n]*\]"#)
private let bareAddress = Pattern(#"\#(wordStart)https?://[^\#(spaceSet))\]]+"#)
private let wwwAddress = Pattern(#"\#(wordStart)www\.[^\#(spaceSet))\]]+"#)
private let quoteMark = Pattern(#"\#(startOfLine)\#(space){0,3}>\#(space)?"#)
private let headingMarks = Pattern(#"\#(startOfLine)\#(space){0,3}#{1,6}\#(space)+"#)
private let listMarker = Pattern(
    #"\#(startOfLine)\#(space){0,6}(?:[-*+]|[0-9]{1,3}[.)])\#(space)+(\[[ xX]\]\#(space)+)?"#)
private let rule = Pattern(#"\#(startOfLine)\#(space){0,3}([-*_])(\#(space)*\1){2,}\#(space)*\#(endOfLine)"#)
private let inlineCode = Pattern(#"`([^`\n]*)`"#)
private let backticks = Pattern(#"`+"#)
private let bold = Pattern(#"(\*\*|__)(?=\#(nonSpace))([\s\S]*?\#(nonSpace))\1"#)
private let italic = Pattern(#"(\A|[\#(spaceSet)(])[*_](?=\#(nonSpace))([^*_\n]*?\#(nonSpace))[*_](?=[\#(spaceSet)).,!?:;]|\z)"#)
private let strike = Pattern(#"~~(?=\#(nonSpace))([\s\S]*?\#(nonSpace))~~"#)
private let stars = Pattern(#"\*+"#)
private let emoji = Pattern(#"[\p{Extended_Pictographic}\x{1F1E6}-\x{1F1FF}\x{FE0F}\x{200D}]"#)
private let spaces = Pattern(#"\#(space)+"#)
private let letterOrDigit = Pattern(#"[\p{L}\p{N}]"#)

/**
 A piece of markdown as words to say: no list markers, heading marks, emphasis, backticks, link
 addresses, pictures, HTML or emoji. "" when nothing speakable is left.
 */
public func speakable(_ markdown: String) -> String {
    var text = markdown
    text = htmlTag.replace(text, " ")  // html tags and <https://...> autolinks
    text = picture.replace(text, " ")  // pictures
    text = link.replace(text, "$1")  // [words](address)
    text = refLink.replace(text, "$1")  // [words][ref]
    text = bareAddress.replace(text, " ")  // a bare address
    text = wwwAddress.replace(text, " ")
    text = quoteMark.replace(text, "")  // quotes
    text = headingMarks.replace(text, "")
    text = listMarker.replace(text, "")  // list markers, task boxes
    text = rule.replace(text, " ")  // a rule
    text = inlineCode.replace(text, "$1")  // inline code keeps its words
    text = backticks.replace(text, "")
    text = bold.replace(text, "$2")  // bold
    text = italic.replace(text, "$1$2")  // italic
    text = strike.replace(text, "$1")
    text = stars.replace(text, "")
    text = emoji.replace(text, "")
    text = trimmed(spaces.replace(text, " "))
    // what is left is only punctuation (a link that was only an address)
    if !letterOrDigit.test(NSString(string: text)) { return "" }
    return text
}

/// A list item or heading is said with a stop after it, so the voice pauses there.
private func withStop(_ words: String) -> String {
    guard let last = words.utf16.last else { return "" }
    switch last {
    case 0x2E, 0x21, 0x3F, 0x2026, 0x3A, 0x3B, 0x2C:  // . ! ? … : ; ,
        return words
    default:
        return words + "."
    }
}

// MARK: - The answer, and pieces per request

/**
 The text of the answer in a turn: what the model wrote after the person's newest message (its
 text items, in order, joined by a blank line). Tool rows, questions and the rest are not spoken.
 */
public func answerSoFar(_ items: [Item]) -> String {
    var start = items.count
    while start > 0 {
        if items[start - 1].isMessage { break }
        start -= 1
    }
    var texts: [String] = []
    for item in items[start...] {
        // a turn Gary keeps quiet in (API 37) is not read out
        if case .text(_, let text) = item, !sayingNothing(text) { texts.append(text) }
    }
    return texts.joined(separator: "\n\n")
}

/// The answer's text so far is complete: after it came something that is not text (a tool call, a
/// question), so the model has finished what it said before it, whatever its last character is.
public func textClosed(_ items: [Item]) -> Bool {
    var after = false
    for item in items.reversed() {
        switch item {
        case .user, .fromMain:
            return false
        case .text:
            return after
        default:
            after = true
        }
    }
    return false
}

/**
 Pieces waiting to be spoken, joined so each request to the provider carries a good amount of
 text: the first alone (so speech starts soon), then whatever has piled up, up to `most`
 characters (UTF-16 code units, as JavaScript counts them).
 */
public func nextChunk(_ waiting: [String], first: Bool, most: Int = 400) -> (text: String, used: Int)? {
    guard let head = waiting.first else { return nil }
    if first { return (head, 1) }
    var text = head
    var length = head.utf16.count
    var used = 1
    while used < waiting.count && length + 1 + waiting[used].utf16.count <= most {
        text += " " + waiting[used]
        length += 1 + waiting[used].utf16.count
        used += 1
    }
    return (text, used)
}

/// A question the model asks, as one line to say: the question, then its choices ("A, B, or C.").
public func questionLine(_ question: String, choices: [String]) -> String {
    let asked = speakable(question)
    if choices.isEmpty { return asked }
    let said = choices.map(speakable).filter { !$0.isEmpty }
    if said.count < 2 { return trimmed("\(asked) \(said.joined())") }
    return "\(asked) \(said.dropLast().joined(separator: ", ")), or \(said[said.count - 1])."
}
