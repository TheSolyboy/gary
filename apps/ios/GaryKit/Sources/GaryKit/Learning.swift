import Foundation

// Skills (GET /v1/skills) and Learning (GET /v1/learning), in the shapes the desktop reads
// (apps/desktop/src/lib/api.ts), and the words the Learning screen uses for them (the port of
// apps/desktop/src/lib/learning.ts).

// --- skills ------------------------------------------------------------------------------------

public struct SkillInfo: Decodable, Sendable, Equatable, Identifiable, Hashable {
    public var name: String
    public var description: String
    public var path: String
    public var category: String?

    public var id: String { name }

    public init(name: String, description: String = "", path: String = "", category: String? = nil) {
        self.name = name
        self.description = description
        self.path = path
        self.category = category
    }

    enum CodingKeys: String, CodingKey { case name, description, path, category }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        description = try c.decodeIfPresent(String.self, forKey: .description) ?? ""
        path = try c.decodeIfPresent(String.self, forKey: .path) ?? ""
        category = try c.decodeIfPresent(String.self, forKey: .category)
    }
}

public struct SkillList: Decodable, Sendable, Equatable {
    public var root: String
    public var skills: [SkillInfo]
}

public struct SkillDetail: Decodable, Sendable, Equatable {
    public var name: String
    public var description: String
    public var path: String
    public var category: String?
    public var meta: [String: JSONValue]
    public var body: String
    public var files: [String]

    enum CodingKeys: String, CodingKey { case name, description, path, category, meta, body, files }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        description = try c.decodeIfPresent(String.self, forKey: .description) ?? ""
        path = try c.decodeIfPresent(String.self, forKey: .path) ?? ""
        category = try c.decodeIfPresent(String.self, forKey: .category)
        meta = (try? c.decodeIfPresent([String: JSONValue].self, forKey: .meta)) ?? [:]
        body = try c.decodeIfPresent(String.self, forKey: .body) ?? ""
        files = (try? c.decodeIfPresent([String].self, forKey: .files)) ?? []
    }

    /// The front matter beyond name and description, as label and text, sorted by label.
    public var extraMeta: [(key: String, value: String)] {
        meta.filter { $0.key != "name" && $0.key != "description" }
            .map { ($0.key, metaText($0.value)) }
            .sorted { $0.key < $1.key }
    }
}

func metaText(_ value: JSONValue) -> String {
    switch value {
    case .array(let items): items.map(metaText).joined(separator: ", ")
    case .object:
        (try? String(decoding: JSONEncoder().encode(value), as: UTF8.self)) ?? ""
    default: value.text
    }
}

/// Skills grouped by category (no category first), sorted, filtered by a search over the name
/// and the description.
public func groupSkills(_ skills: [SkillInfo], query: String) -> [(category: String, skills: [SkillInfo])] {
    let needle = query.trimmingCharacters(in: .whitespaces).lowercased()
    var groups: [String: [SkillInfo]] = [:]
    for skill in skills {
        if !needle.isEmpty, !"\(skill.name) \(skill.description)".lowercased().contains(needle) { continue }
        groups[skill.category ?? "", default: []].append(skill)
    }
    return groups.keys
        .sorted { a, b in a.isEmpty ? !b.isEmpty : b.isEmpty ? false : a < b }
        .map { ($0, groups[$0]!.sorted { $0.name < $1.name }) }
}

// --- learning ----------------------------------------------------------------------------------

public struct Lesson: Decodable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var agent: String
    public var text: String
    public var source: String
    public var sessionID: String?
    public var timesShown: Int
    public var timesUsed: Int
    /// active, retired or edited.
    public var status: String
    /// Set by the person (edited, retired or brought back): dreaming leaves it alone.
    public var locked: Bool
    /// In the prompt of the next new session (the cap leaves some out).
    public var inPrompt: Bool
    public var sessionTitle: String?

    enum CodingKeys: String, CodingKey {
        case id, agent, text, source, status, locked
        case sessionID = "session_id"
        case timesShown = "times_shown"
        case timesUsed = "times_used"
        case inPrompt = "in_prompt"
        case sessionTitle = "session_title"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        agent = try c.decodeIfPresent(String.self, forKey: .agent) ?? "gary"
        text = try c.decodeIfPresent(String.self, forKey: .text) ?? ""
        source = try c.decodeIfPresent(String.self, forKey: .source) ?? "live"
        sessionID = try c.decodeIfPresent(String.self, forKey: .sessionID)
        timesShown = try c.decodeIfPresent(Int.self, forKey: .timesShown) ?? 0
        timesUsed = try c.decodeIfPresent(Int.self, forKey: .timesUsed) ?? 0
        status = try c.decodeIfPresent(String.self, forKey: .status) ?? "active"
        locked = try c.decodeIfPresent(Bool.self, forKey: .locked) ?? false
        inPrompt = try c.decodeIfPresent(Bool.self, forKey: .inPrompt) ?? false
        sessionTitle = try c.decodeIfPresent(String.self, forKey: .sessionTitle)
    }

    /// "used 3 · shown in 5 sessions".
    public var meta: String {
        "used \(timesUsed) · shown in \(timesShown) \(timesShown == 1 ? "session" : "sessions")"
    }

    /// The person's own: edited, or locked by a retire or bring back.
    public var isYours: Bool { locked || status == "edited" }
}

public struct LogEntry: Decodable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var at: Double
    public var agent: String
    /// live, dreaming or you.
    public var source: String
    public var action: String
    public var target: String
    public var before: JSONValue
    public var after: JSONValue
    public var sessionID: String?
    public var sessionTitle: String?
    public var sessionKind: String?
    public var dreamID: Int?
    public var note: String
    /// yes, partial or no.
    public var undo: String
    public var undoNote: String?
    public var undoneAt: Double?

    enum CodingKeys: String, CodingKey {
        case id, at, agent, source, action, target, before, after, note, undo
        case sessionID = "session_id"
        case sessionTitle = "session_title"
        case sessionKind = "session_kind"
        case dreamID = "dream_id"
        case undoNote = "undo_note"
        case undoneAt = "undone_at"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        at = try c.decodeIfPresent(Double.self, forKey: .at) ?? 0
        agent = try c.decodeIfPresent(String.self, forKey: .agent) ?? "gary"
        source = try c.decodeIfPresent(String.self, forKey: .source) ?? "live"
        action = try c.decodeIfPresent(String.self, forKey: .action) ?? ""
        target = try c.decodeIfPresent(String.self, forKey: .target) ?? ""
        before = (try? c.decodeIfPresent(JSONValue.self, forKey: .before)) ?? .null
        after = (try? c.decodeIfPresent(JSONValue.self, forKey: .after)) ?? .null
        sessionID = try c.decodeIfPresent(String.self, forKey: .sessionID)
        sessionTitle = try c.decodeIfPresent(String.self, forKey: .sessionTitle)
        sessionKind = try c.decodeIfPresent(String.self, forKey: .sessionKind)
        dreamID = try c.decodeIfPresent(Int.self, forKey: .dreamID)
        note = try c.decodeIfPresent(String.self, forKey: .note) ?? ""
        undo = try c.decodeIfPresent(String.self, forKey: .undo) ?? "no"
        undoNote = try c.decodeIfPresent(String.self, forKey: .undoNote)
        undoneAt = try c.decodeIfPresent(Double.self, forKey: .undoneAt)
    }
}

public struct DreamRun: Decodable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var startedAt: Double
    /// running, done, partial, skipped, failed or busy.
    public var status: String
    public var sessions: Int
    public var sessionID: String?
    public var summary: String
    public var error: String?

    enum CodingKeys: String, CodingKey {
        case id, status, sessions, summary, error
        case startedAt = "started_at"
        case sessionID = "session_id"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        startedAt = try c.decodeIfPresent(Double.self, forKey: .startedAt) ?? 0
        status = try c.decodeIfPresent(String.self, forKey: .status) ?? "done"
        sessions = try c.decodeIfPresent(Int.self, forKey: .sessions) ?? 0
        sessionID = try c.decodeIfPresent(String.self, forKey: .sessionID)
        summary = try c.decodeIfPresent(String.self, forKey: .summary) ?? ""
        error = try c.decodeIfPresent(String.self, forKey: .error)
    }
}

public struct LearningState: Decodable, Sendable, Equatable {
    public struct AgentRef: Decodable, Sendable, Equatable, Identifiable, Hashable {
        public var id: String
        public var name: String
        public var colour: String?

        public init(id: String, name: String, colour: String? = nil) {
            self.id = id
            self.name = name
            self.colour = colour
        }
    }

    public struct Cap: Decodable, Sendable, Equatable {
        public var rules: Int
        public var chars: Int
    }

    public var agent: String
    public var agents: [AgentRef]
    public var lessons: [Lesson]
    public var cap: Cap
    public var log: [LogEntry]
    public var dreams: [DreamRun]
    public var dreaming: Bool
    public var nextDream: Double?
    public var memory: Bool
    public var settings: ConfigState.LearningConfig?

    enum CodingKeys: String, CodingKey {
        case agent, agents, lessons, cap, log, dreams, dreaming, memory, settings
        case nextDream = "next_dream"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        agent = try c.decodeIfPresent(String.self, forKey: .agent) ?? "gary"
        agents = (try? c.decodeIfPresent([AgentRef].self, forKey: .agents)) ?? []
        lessons = try c.decodeIfPresent([Lesson].self, forKey: .lessons) ?? []
        cap = (try? c.decodeIfPresent(Cap.self, forKey: .cap)) ?? Cap(rules: 12, chars: 2000)
        log = try c.decodeIfPresent([LogEntry].self, forKey: .log) ?? []
        dreams = try c.decodeIfPresent([DreamRun].self, forKey: .dreams) ?? []
        dreaming = try c.decodeIfPresent(Bool.self, forKey: .dreaming) ?? false
        nextDream = try c.decodeIfPresent(Double.self, forKey: .nextDream)
        memory = try c.decodeIfPresent(Bool.self, forKey: .memory) ?? false
        settings = try? c.decodeIfPresent(ConfigState.LearningConfig.self, forKey: .settings)
    }

    /// "4 of 12 rules, 310 of 2000 characters": what goes into a new session's prompt.
    public var capLine: String {
        let chosen = lessons.filter(\.inPrompt)
        let chars = chosen.reduce(0) { $0 + $1.text.count + 3 }
        return "\(chosen.count) of \(cap.rules) rules, \(chars) of \(cap.chars) characters"
    }

    /// How many log entries each dream made.
    public func changes(of dream: DreamRun) -> Int {
        log.filter { $0.dreamID == dream.id }.count
    }
}

private let actionWords: [String: String] = [
    "lesson_added": "Added lesson",
    "lesson_changed": "Changed lesson",
    "lesson_merged": "Merged lessons",
    "lesson_retired": "Retired lesson",
    "lesson_restored": "Brought back lesson",
    "skill_created": "Created the skill",
    "skill_patched": "Patched the skill",
    "skill_file": "Wrote",
    "memory_changed": "Changed memory",
    "memory_merged": "Merged memories",
    "memory_deleted": "Deleted memory",
    "undo": "Undid entry",
]

public let learningSourceLabel: [String: String] = ["live": "live", "dreaming": "dream", "you": "you"]

extension LogEntry {
    public var title: String {
        let verb = actionWords[action] ?? action.replacingOccurrences(of: "_", with: " ")
        return "\(verb) \(target)".trimmingCharacters(in: .whitespaces)
    }

    /// What the entry changed: lines that went, and lines that came.
    public var change: (before: [String], after: [String]) {
        if action.hasPrefix("lesson_") { return lessonChange(before, after) }
        if action.hasPrefix("memory_") { return (stateLines(before), stateLines(after)) }
        if action.hasPrefix("skill_") { return fileChange(before["content"]?.stringValue, after["content"]?.stringValue) }
        return ([], [])
    }

    /// Whether Undo shows, its label, and the warning a partial undo needs first.
    public var undoState: (can: Bool, label: String, note: String?) {
        if undoneAt != nil { return (false, "Undone", nil) }
        if action == "undo" { return (false, "", nil) }
        if undo == "no" { return (false, "Cannot be undone", nil) }
        return (true, "Undo", undo == "partial" ? (undoNote ?? "Undo may not bring everything back.") : nil)
    }
}

private func stateLines(_ value: JSONValue) -> [String] {
    let items = value.arrayValue ?? value["items"]?.arrayValue ?? []
    return items.map { item in
        let state = item["state"]?.stringValue
        let mark = state != nil && state != "active" && state != "valid" ? " (\(state!))" : ""
        return (item["text"]?.stringValue ?? "") + mark
    }
}

private func lessonChange(_ before: JSONValue, _ after: JSONValue) -> (before: [String], after: [String]) {
    var old: [String: JSONValue] = [:]
    for item in before.arrayValue ?? [] { old[item["id"]?.text ?? ""] = item }
    var out: (before: [String], after: [String]) = ([], [])
    for item in after.arrayValue ?? [] {
        let text = item["text"]?.stringValue ?? ""
        let status = item["status"]?.stringValue
        let mark = status != nil && status != "active" ? " (\(status!))" : ""
        if let was = old[item["id"]?.text ?? ""] {
            if was["text"]?.stringValue == text {
                if was["status"]?.stringValue != status { out.after.append(text + mark) }
                continue
            }
            out.before.append(was["text"]?.stringValue ?? "")
        }
        out.after.append(text + mark)
    }
    return out
}

/// Lines in `after` and not in `before`, and the other way round, at most six each.
public func fileChange(_ before: String?, _ after: String?) -> (before: [String], after: [String]) {
    let old = (before ?? "").components(separatedBy: "\n")
    let now = (after ?? "").components(separatedBy: "\n")
    let kept = Set(old)
    let had = Set(now)
    let blank = { (line: String) in line.trimmingCharacters(in: .whitespaces).isEmpty }
    return (
        Array(old.filter { !blank($0) && !had.contains($0) }.prefix(6)),
        Array(now.filter { !blank($0) && !kept.contains($0) }.prefix(6))
    )
}

extension DreamRun {
    /// "Read 3 sessions, 2 changes", or what happened instead.
    public func line(changes: Int) -> String {
        let read = "\(sessions) \(sessions == 1 ? "session" : "sessions")"
        switch status {
        case "running": return "Dreaming now: reading \(read)"
        case "skipped": return "Nothing new to dream about"
        case "failed": return "Stopped early" + (error.map { ": \($0)" } ?? "")
        default:
            let made = "\(changes) \(changes == 1 ? "change" : "changes")"
            return "Read \(read), \(made)" + (status == "partial" ? " (stopped at its budget)" : "")
        }
    }
}
