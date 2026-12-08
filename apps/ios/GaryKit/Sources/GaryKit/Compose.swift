import Foundation

// What a composer knows about the text in it: where its links are (they are drawn blue), and
// what the menu under "/" lists (the app's own commands and the installed skills). A port of
// apps/desktop/src/lib/compose.ts.

/// Where the links in a text are, as UTF-16 ranges (what a text view colours by). A full stop,
/// a comma or a closing bracket right after a link is not part of it (a bracket that has its
/// opening one inside the link is).
public func linkRanges(_ text: String) -> [NSRange] {
    guard
        let pattern = try? NSRegularExpression(
            pattern: "\\b(?:https?://|www\\.)[^\\s<>\"']+", options: [.caseInsensitive])
    else { return [] }
    let whole = text as NSString
    let trailing = ".,;:!?'\"»”"
    let brackets: [(Character, Character)] = [("(", ")"), ("[", "]"), ("{", "}")]
    var found: [NSRange] = []
    for match in pattern.matches(in: text, options: [], range: NSRange(location: 0, length: whole.length)) {
        var link = whole.substring(with: match.range)
        while true {
            let before = link
            while let last = link.last, trailing.contains(last) { link.removeLast() }
            for (open, close) in brackets {
                let closed = link.filter { $0 == close }.count
                let opened = link.filter { $0 == open }.count
                if link.last == close, closed > opened { link.removeLast() }
            }
            if link == before { break }
        }
        // "www." alone, or "https://" with nothing after it, is not a link yet
        let low = link.lowercased()
        var real = false
        if low.hasPrefix("www.") {
            let parts = low.dropFirst(4).split(separator: ".", omittingEmptySubsequences: false)
            real = parts.count >= 2 && !parts[0].isEmpty && !parts[1].isEmpty
        } else {
            let rest = low.hasPrefix("https://") ? low.dropFirst(8) : low.dropFirst(7)
            real = !rest.isEmpty && rest.first != "."
        }
        if real {
            found.append(NSRange(location: match.range.location, length: (link as NSString).length))
        }
    }
    return found
}

/// One row of the menu under "/".
public struct SlashRow: Sendable, Equatable, Identifiable {
    public enum Kind: String, Sendable, Equatable {
        case command, skill
    }

    /// Without the slash.
    public var name: String
    public var about: String
    public var kind: Kind

    public var id: String { "\(kind.rawValue):\(name)" }

    public init(name: String, about: String, kind: Kind) {
        self.name = name
        self.about = about
        self.kind = kind
    }
}

/// What is typed after the slash while the first word of the message is "/…" and nothing
/// follows it yet; nil when the menu has nothing to do.
public func slashQuery(_ text: String) -> String? {
    guard text.hasPrefix("/") else { return nil }
    let rest = text.dropFirst()
    if rest.contains(where: { $0.isWhitespace || $0 == "/" }) { return nil }
    return rest.lowercased()
}

/// The rows that fit what is typed: names that start with it first, then names that hold it,
/// then descriptions that do. Commands come before skills in each group.
public func slashRows(_ query: String, commands: [SlashRow], skills: [SlashRow]) -> [SlashRow] {
    let all = commands + skills
    if query.isEmpty { return all }
    let starts = all.filter { $0.name.lowercased().hasPrefix(query) }
    let holds = all.filter { !starts.contains($0) && $0.name.lowercased().contains(query) }
    let about = all.filter {
        !starts.contains($0) && !holds.contains($0) && $0.about.lowercased().contains(query)
    }
    return starts + holds + about
}
