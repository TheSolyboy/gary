import Foundation

// Words the screens share with the desktop app (apps/desktop/src/lib/strings.ts).

/// claude/claude-haiku-5-5 -> Haiku 5.5; anything else keeps its own name.
public func modelLabel(_ spec: String) -> String {
    let name = spec.split(separator: "/").last.map(String.init) ?? spec
    guard name.hasPrefix("claude-") else { return name }
    let parts = name.dropFirst("claude-".count).split(separator: "-")
    guard let family = parts.first, parts.count >= 2, let major = Int(parts[1]) else { return name }
    var label = String(family.prefix(1)).uppercased() + String(family.dropFirst()) + " " + String(major)
    if parts.count >= 3, let minor = Int(parts[2]) { label += ".\(minor)" }
    return label
}

/// The recall row, worded like the terminal's (gary/strings.py recall.*).
public func recallText(outcome: String, results: Int, ms: Int) -> String {
    switch outcome {
    case "timeout": return "memory came too late · \(ms) ms, answered without it"
    case "down": return "memory is not running, answered without it"
    case "error": return "memory recall failed, answered without it"
    default:
        // From a stored chat the time is not known (ms < 0): the count alone.
        let time = ms < 0 ? "" : " · \(ms) ms"
        if results == 0 { return "no memories matched\(time)" }
        if results == 1 { return "recalled 1 memory\(time)" }
        return "recalled \(results) memories\(time)"
    }
}

/// A short title for a session; job runs are stored as "Jobb: name".
public func sessionTitle(_ title: String, id: String) -> String {
    var clean = title
    if clean.hasPrefix("Jobb: ") { clean.removeFirst("Jobb: ".count) }
    clean = clean.trimmingCharacters(in: .whitespacesAndNewlines)
    return clean.isEmpty ? "Session \(id.suffix(4))" : clean
}

public func isJobSession(_ title: String) -> Bool {
    title.hasPrefix("Jobb: ")
}

/// /home/alex/x -> ~/x.
public func homePath(_ path: String) -> String {
    path.replacingOccurrences(of: "^/(home|Users)/[^/]+", with: "~", options: .regularExpression)
}

/// When a plan window starts over: "resets in 2 h 5 min", or a weekday and a time.
public func resetsIn(_ iso: String?, now: Date = Date()) -> String {
    guard let iso, let at = parseISODate(iso), at > now else { return "" }
    let minutes = Int((at.timeIntervalSince(now) / 60).rounded())
    if minutes < 60 { return "resets in \(minutes) min" }
    if minutes < 24 * 60 {
        let h = minutes / 60
        let m = minutes % 60
        return "resets in \(h) h" + (m > 0 ? " \(m) min" : "")
    }
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "en_GB")
    formatter.dateFormat = "EEE HH:mm"
    return "resets " + formatter.string(from: at)
}

public func parseISODate(_ text: String) -> Date? {
    let full = ISO8601DateFormatter()
    full.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    if let date = full.date(from: text) { return date }
    let plain = ISO8601DateFormatter()
    plain.formatOptions = [.withInternetDateTime]
    if let date = plain.date(from: text) { return date }
    let day = ISO8601DateFormatter()
    day.formatOptions = [.withFullDate]
    return day.date(from: text)
}

/// Home's greeting for the hour: "Good morning" and a question in two lines.
public func greeting(hour: Int) -> (hello: String, first: String, second: String) {
    if hour < 5 { return ("Up late", "What should we fix", "tonight?") }
    if hour < 12 { return ("Good morning", "What should we fix", "this morning?") }
    if hour < 18 { return ("Good afternoon", "What should we fix", "today?") }
    return ("Good evening", "What should we fix", "tonight?")
}

/// The transcript as the chat lays it out: a message the user (or Gary, in a session he made)
/// sent is a block of its own, and everything the agent did and said until the next one is one
/// block under the agent's name.
public struct ChatBlock: Sendable, Equatable, Identifiable {
    public var id: String
    /// The user's message (or Gary's own in a session he made), for a message block.
    public var user: Item?
    /// The agent's items, for an agent block.
    public var items: [Item]
}

public func chatBlocks(_ items: [Item]) -> [ChatBlock] {
    var out: [ChatBlock] = []
    for item in items {
        if item.isMessage {
            out.append(ChatBlock(id: item.id, user: item, items: []))
        } else if let last = out.indices.last, out[last].user == nil {
            out[last].items.append(item)
        } else {
            out.append(ChatBlock(id: "g-\(item.id)", user: nil, items: [item]))
        }
    }
    return out
}
