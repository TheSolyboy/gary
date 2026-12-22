import Foundation

// Gary's own page (docs/design/orchestrator.md, API 38 and 39): the sessions he made (the strip
// over the message field and its sheet), the cards for what he sends to them and what comes back,
// what he writes in one of them, and the side bar's rows with the one mark each chat has.

public let crewAPI = 38
/// Every chat says whether something in it was not seen yet, and any chat can be marked seen.
public let unseenAPI = 39

public func hasCrew(_ api: Int?) -> Bool { (api ?? 1) >= crewAPI }

// --- the mark of a chat -----------------------------------------------------------------------------

/// The one state at the left of a chat's row: the first that holds.
public enum ChatMark: String, Sendable, Equatable {
    /// It waits for the owner: an approval, a question or a value.
    case waiting
    case working
    /// A turn ended with an error and he has not seen it.
    case failed
    /// A turn ended and he has not seen it.
    case finished
    case quiet

    /// Read out with the row, so the colour is never alone; nil when there is nothing to say.
    public var label: String? {
        switch self {
        case .waiting: "Waiting on you"
        case .working: "Working"
        case .failed: "Ended with an error, not seen yet"
        case .finished: "Finished, not seen yet"
        case .quiet: nil
        }
    }

    /// Something ended there that he has not seen: the title stands out.
    public var unseen: Bool { self == .failed || self == .finished }
}

public func chatMark(_ session: SessionSummary) -> ChatMark {
    if !(session.waitingOn ?? "").isEmpty { return .waiting }
    if session.running == true { return .working }
    if session.unread == true { return session.unreadError == true ? .failed : .finished }
    return .quiet
}

/// Whether this Gary can be told that this chat was seen: job chats and the main thread since
/// long, every chat from API 39.
public func canMarkSeen(_ session: SessionSummary, api: Int?) -> Bool {
    (api ?? 1) >= unseenAPI || session.orchestrator == true || session.isJob
}

/// What the owner has still to see in the open chat. A turn that ends while the app is in the
/// background, or while the side bar or a page covers the chat, is not seen: it is kept here, and
/// told to Gary once the chat shows again.
public struct Unseen: Sendable, Equatable {
    public private(set) var something = false

    public init() {}

    /// A turn ended in the open chat.
    public mutating func turnEnded() { something = true }

    /// What Gary says of the chat, when it is read.
    public mutating func read(_ unread: Bool?) {
        if unread == true { something = true }
    }

    /// True once when there is something and the chat is on screen: tell Gary it was seen.
    public mutating func take(onScreen: Bool) -> Bool {
        guard something, onScreen else { return false }
        something = false
        return true
    }
}

// --- the side bar -----------------------------------------------------------------------------------

/// How many of Gary's sessions the side bar shows before "N more", as the desktop's Jobs.
public let madeShown = 5

/// The side bar's lists: Gary's own row, the sessions he made, and the owner's chats by date.
public struct SideBarChats: Sendable, Equatable {
    public var main: SessionSummary?
    /// The sessions Gary made, the last active first (a pinned one stands under Pinned).
    public var made: [SessionSummary]
    public var groups: [SessionGroup]
    /// Job chats with a result not seen yet: they are on the Jobs page.
    public var jobsNew: Int

    /// Those that ended and were not seen yet.
    public var madeNew: Int { made.filter { chatMark($0).unseen }.count }
}

/// The chats that are the owner's own: no orchestrator and none of their sessions (API 40).
public func ownChats(_ sessions: [SessionSummary], api: Int?) -> [SessionSummary] {
    hasOrchestrators(api) ? sessions.filter { $0.orchestrator != true && !$0.isMade } : sessions
}

/// The side bar's lists from GET /v1/sessions. A search shows every chat it found, by date. From
/// API 40 the orchestrators and their sessions are in no list, only in a search.
public func sideBarChats(
    _ sessions: [SessionSummary], searching: Bool = false, api: Int? = unseenAPI, now: Date = Date(),
    calendar: Calendar = .current
) -> SideBarChats {
    let sessions = searching ? sessions : ownChats(sessions, api: api)
    if searching {
        return SideBarChats(
            main: nil, made: [], groups: groupSessions(sessions, now: now, calendar: calendar), jobsNew: 0)
    }
    let split = splitMain(sessions)
    let jobs = split.rest.filter(\.isJob)
    let chats = split.rest.filter { !$0.isJob }
    let made = chats.filter { $0.isMade && $0.pinned != true }.sorted { $0.updatedAt > $1.updatedAt }
    let own = chats.filter { !($0.isMade && $0.pinned != true) }
    return SideBarChats(
        main: split.main, made: made, groups: groupSessions(own, now: now, calendar: calendar),
        jobsNew: jobs.filter { chatMark($0).unseen }.count)
}

/// What a count and its words read as: "Gary, 2 waiting on you, finished, not seen yet".
public func mainRowLabel(name: String, waiting: Int, mark: ChatMark) -> String {
    var parts = [name]
    if waiting > 0 { parts.append("\(waiting) waiting on you") }
    if let label = mark.label { parts.append(label) }
    return parts.joined(separator: ", ")
}

// --- his sessions: the strip and the sheet -----------------------------------------------------------

/// One of Gary's sessions as `GET /v1/orchestrator/sessions` and the live events have it.
public struct MadeSession: Sendable, Equatable, Identifiable, Hashable {
    public var id: String
    public var title: String
    public var agent: String
    /// approval, question or secret while it waits for the owner; nil else.
    public var waitingOn: String?
    /// One line: what it waits for, the tool that runs, or the start of the last answer.
    public var status: String
    public var lastActivity: Double
    /// A turn there ended and he has not seen it (API 39).
    public var unread: Bool
    public var unreadError: Bool
    /// What it runs on (API 40).
    public var model: String?
    /// Who resolved it (API 40): owner, orchestrator or time; nil while it is not resolved.
    public var resolvedBy: String?

    /// Its mark in one of the panel's groups: a done one may not be seen yet, and one that failed
    /// waits on the owner until he has seen it.
    public func mark(in group: ChatMark) -> ChatMark {
        if group == .waiting, (waitingOn ?? "").isEmpty, unreadError { return .failed }
        guard group == .quiet, unread else { return group }
        return unreadError ? .failed : .finished
    }

    init?(_ value: JSONValue) {
        guard let id = value["id"]?.stringValue, !id.isEmpty else { return nil }
        self.id = id
        title = value["title"]?.stringValue ?? ""
        agent = value["agent"]?.stringValue ?? "gary"
        waitingOn = value["waiting_on"]?.stringValue
        status = value["status"]?.stringValue ?? ""
        lastActivity = value["last_activity"]?.numberValue ?? 0
        unread = value["unread"]?.boolValue ?? false
        unreadError = value["unread_error"]?.boolValue ?? false
        model = value["model"]?.stringValue
        resolvedBy = value["resolved_by"]?.stringValue
    }

    /// It can be resolved now: nothing runs there and it asks nothing (Gary refuses it else). One
    /// that failed can.
    public func canResolve(in group: ChatMark) -> Bool {
        group == .quiet || (group == .waiting && (waitingOn ?? "").isEmpty)
    }

    /// "Resolved by you", for its row under Resolved.
    public func resolvedWords(by name: String) -> String? {
        switch resolvedBy {
        case "owner": "Resolved by you"
        case "orchestrator": "Resolved by \(name)"
        case "time": "Resolved after 7 quiet days"
        default: nil
        }
    }
}

/// An artifact one of its sessions made (API 40), newest first in the panel.
public struct MadeArtifact: Sendable, Equatable, Identifiable, Hashable {
    public var id: String
    public var title: String
    public var kind: String
    public var session: String?
    public var updatedAt: Double

    init?(_ value: JSONValue) {
        guard let id = value["id"]?.stringValue, !id.isEmpty else { return nil }
        self.id = id
        title = value["title"]?.stringValue ?? ""
        kind = value["kind"]?.stringValue ?? "code"
        session = value["session"]?.stringValue
        updatedAt = value["updated_at"]?.numberValue ?? 0
    }
}

public struct CrewPanel: Sendable, Equatable {
    public var waiting: [MadeSession]
    public var working: [MadeSession]
    public var idle: [MadeSession]
    /// Finished with (API 40): by the owner, the orchestrator or time.
    public var resolved: [MadeSession]
    public var artifacts: [MadeArtifact]

    public init(
        waiting: [MadeSession] = [], working: [MadeSession] = [], idle: [MadeSession] = [],
        resolved: [MadeSession] = [], artifacts: [MadeArtifact] = []
    ) {
        self.waiting = waiting
        self.working = working
        self.idle = idle
        self.resolved = resolved
        self.artifacts = artifacts
    }

    /// From an object with the three lists; nil when it is something else.
    public init?(_ fields: [String: JSONValue]) {
        guard fields["waiting"]?.arrayValue != nil || fields["working"]?.arrayValue != nil || fields["idle"]?.arrayValue != nil
        else { return nil }
        func list(_ key: String) -> [MadeSession] { (fields[key]?.arrayValue ?? []).compactMap { MadeSession($0) } }
        self.init(
            waiting: list("waiting"), working: list("working"), idle: list("idle"), resolved: list("resolved"),
            artifacts: (fields["artifacts"]?.arrayValue ?? []).compactMap { MadeArtifact($0) })
    }

    /// From an event of the main thread's /watch: `hello` has it as `sessions`,
    /// `orchestrator_sessions` is it.
    public init?(event: WireEvent) {
        switch event.type {
        case "hello":
            guard let fields = event["sessions"]?.objectValue else { return nil }
            self.init(fields)
        case "orchestrator_sessions":
            self.init(event.fields)
        default:
            return nil
        }
    }

    public var isEmpty: Bool {
        waiting.isEmpty && working.isEmpty && idle.isEmpty && resolved.isEmpty && artifacts.isEmpty
    }

    /// The strip's words: what needs him first, then the rest.
    public var words: (lead: String, rest: String) {
        let count = { (n: Int, word: String) -> String? in n > 0 ? "\(n) \(word)" : nil }
        let work = count(working.count, "working")
        let rest = count(idle.count, "idle")
        if !waiting.isEmpty {
            let lead = waiting.count == 1 ? "1 waits on you" : "\(waiting.count) wait on you"
            return (lead, [work, rest].compactMap { $0 }.joined(separator: ", "))
        }
        if let work { return (work, rest ?? "") }
        // nothing is open: what is finished with, or only what was made
        if idle.isEmpty, !resolved.isEmpty {
            return (resolved.count == 1 ? "1 session" : "\(resolved.count) sessions", "resolved")
        }
        if idle.isEmpty, !artifacts.isEmpty {
            return (artifacts.count == 1 ? "1 artifact" : "\(artifacts.count) artifacts", "")
        }
        return (idle.count == 1 ? "1 session" : "\(idle.count) sessions", idle.isEmpty ? "" : "idle")
    }

    /// The sheet's groups, empty ones left out, with the sessions a search finds.
    public func groups(matching query: String = "") -> [CrewGroup] {
        let words = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let keep = { (list: [MadeSession]) -> [MadeSession] in
            words.isEmpty ? list : list.filter { "\($0.title) \($0.agent) \($0.status)".lowercased().contains(words) }
        }
        return [
            CrewGroup(mark: .waiting, title: "Waiting on you", sessions: keep(waiting)),
            CrewGroup(mark: .working, title: "Working", sessions: keep(working)),
            CrewGroup(mark: .quiet, title: "Idle", sessions: keep(idle)),
            CrewGroup(mark: .quiet, title: "Resolved", sessions: keep(resolved), resolved: true),
        ].filter { !$0.sessions.isEmpty }
    }
}

public struct CrewGroup: Sendable, Equatable, Identifiable {
    public var mark: ChatMark
    public var title: String
    public var sessions: [MadeSession]
    /// The last group, collapsed until it is opened or searched.
    public var resolved = false

    public var id: String { title }
}

// --- the cards in his own page -----------------------------------------------------------------------

/// The orchestrator's tool (gary/tools/sessions.py).
public let sessionsTool = "sessions"

/// What Gary sent to a session, or what came back from it: a card that opens the session.
public struct CrewCard: Sendable, Equatable {
    public enum Act: String, Sendable {
        // sent out
        case started, wrote, queued
        // came back
        case answered, waits, failed, stopped, restarted
    }

    public var act: Act
    /// The session it opens; nil while the call that makes it still runs.
    public var session: String?
    public var title: String
    public var agent: String
    /// The second line: what was written there, or its answer as one short line (API 39).
    public var text: String

    public init(act: Act, session: String?, title: String, agent: String = "", text: String = "") {
        self.act = act
        self.session = session
        self.title = title
        self.agent = agent
        self.text = text
    }

    /// The words around the title: "Started X", "X answered".
    public var words: (before: String, after: String) {
        switch act {
        case .started: ("Started ", "")
        case .wrote: ("Wrote to ", "")
        case .queued: ("Queued for ", "")
        case .answered: ("", " answered")
        case .waits: ("", " waits for you")
        case .failed: ("", " failed")
        case .stopped: ("", " was stopped")
        case .restarted: ("", " was cut off by a restart")
        }
    }

    /// The whole card, read out.
    public var label: String {
        let words = words
        return [words.before + (title.isEmpty ? "a session" : title) + words.after, agent, text]
            .filter { !$0.isEmpty }.joined(separator: ", ")
    }

    /// The card of a `sessions` call that starts a session or writes in one; nil for its other
    /// actions and for a call that failed, which stay ordinary tool rows.
    public init?(call row: ToolRow) {
        guard row.name == sessionsTool, !row.failed, row.status != .stopped else { return nil }
        let answer = row.preview ?? ""
        let named = quotedSession(answer)
        if row.summary.hasPrefix("start \"") {
            let rest = row.summary.dropFirst("start \"".count)
            // `start "title" (agent): message`: the title is cut in the summary, whole in the answer
            let end = rest.range(of: "\": ") ?? rest.range(of: "\" (")
            let title = named?.title ?? end.map { String(rest[..<$0.lowerBound]) } ?? String(rest)
            var agent = ""
            if let with = answer.range(of: ") with "), let dot = answer.range(of: ". Its ", range: with.upperBound..<answer.endIndex) {
                agent = String(answer[with.upperBound..<dot.lowerBound])
            }
            self.init(act: .started, session: named?.id, title: title, agent: agent)
        } else if row.summary.hasPrefix("send ") {
            let rest = row.summary.dropFirst("send ".count)
            let colon = rest.range(of: ": ")
            let id = colon.map { String(rest[..<$0.lowerBound]) } ?? String(rest)
            let text = colon.map { String(rest[$0.upperBound...]) } ?? ""
            self.init(
                act: answer.hasPrefix("Queued") ? .queued : .wrote, session: named?.id ?? id,
                title: named?.title ?? "a session", text: text)
        } else {
            return nil
        }
    }

    /// One session of `sessions_reported`, live or as the note's message keeps it (API 39).
    public init?(report value: JSONValue) {
        guard let id = value["session"]?.stringValue else { return nil }
        self.init(
            act: CrewCard.act(kind: value["kind"]?.stringValue ?? "", state: value["state"]?.stringValue ?? ""),
            session: id, title: value["title"]?.stringValue ?? "", agent: value["agent"]?.stringValue ?? "",
            text: value["text"]?.stringValue ?? "")
    }

    static func act(kind: String, state: String) -> Act {
        if kind == "waits" { return .waits }
        if kind == "restarted" { return .restarted }
        switch state {
        case "failed": return .failed
        case "stopped": return .stopped
        default: return .answered
        }
    }
}

/// `"title" (id)` in one of the tool's answers.
func quotedSession(_ text: String) -> (title: String, id: String)? {
    guard let open = text.firstIndex(of: "\""),
        let middle = text.range(of: "\" (", range: text.index(after: open)..<text.endIndex),
        let close = text.range(of: ")", range: middle.upperBound..<text.endIndex)
    else { return nil }
    return (String(text[text.index(after: open)..<middle.lowerBound]), String(text[middle.upperBound..<close.lowerBound]))
}

/// A run of tool calls on Gary's own page, in order: cards for what he sent to his sessions, and
/// the other calls as the rows they always were.
public enum CrewRun: Sendable, Equatable {
    case cards([CrewCard])
    case rows([ToolRow])
}

public func crewRuns(_ rows: [ToolRow]) -> [CrewRun] {
    var out: [CrewRun] = []
    for row in rows {
        if let card = CrewCard(call: row) {
            if case .cards(let cards)? = out.last {
                out[out.count - 1] = .cards(cards + [card])
            } else {
                out.append(.cards([card]))
            }
        } else if case .rows(let rows)? = out.last {
            out[out.count - 1] = .rows(rows + [row])
        } else {
            out.append(.rows([row]))
        }
    }
    return out
}

let reportedNote = notePrefix + "Your sessions reported: "

/// The cards of a stored note about his sessions, from its headings, for a message that does not
/// carry them (API 38). What a session wrote can hold any words, so no more cards are made than
/// the note's first line names, and none from inside a data block.
public func reportCards(note text: String) -> [CrewCard] {
    guard text.hasPrefix(reportedNote) else { return [] }
    let lines = text.components(separatedBy: "\n")
    var cards: [CrewCard] = []
    var inside = false
    for line in lines.dropFirst() {
        if inside {
            inside = line != "</untrusted_data>"
        } else if line.hasPrefix("<untrusted_data ") {
            inside = true
        } else if line.hasPrefix("## "), let card = heading(String(line.dropFirst(3))),
            lines[0].contains("\(card.title.isEmpty ? "untitled" : card.title) ("),
            !cards.contains(where: { $0.session == card.session && $0.act == card.act })
        {
            cards.append(card)
        }
    }
    return cards
}

/// `title (id, agent): state`
private func heading(_ line: String) -> CrewCard? {
    guard let end = line.range(of: "): ", options: .backwards),
        let open = line.range(of: " (", options: .backwards, range: line.startIndex..<end.lowerBound)
    else { return nil }
    let inside = line[open.upperBound..<end.lowerBound]
    guard let comma = inside.range(of: ", ") else { return nil }
    let act: CrewCard.Act
    switch line[end.upperBound...] {
    case "done": act = .answered
    case "failed": act = .failed
    case "stopped": act = .stopped
    case "waits for the user": act = .waits
    case "cut off by a restart": act = .restarted
    default: return nil
    }
    return CrewCard(
        act: act, session: String(inside[..<comma.lowerBound]), title: String(line[..<open.lowerBound]),
        agent: String(inside[comma.upperBound...]))
}

/// The cards of a stored note about his sessions: what its message carries (API 39), else what
/// its headings say.
func storedReports(_ message: StoredMessage, note: String) -> [CrewCard] {
    let kept = (message.meta?["sessions_reported"]?.arrayValue ?? []).compactMap { CrewCard(report: $0) }
    return kept.isEmpty ? reportCards(note: note) : kept
}

extension Transcript {
    /// What his sessions answered, once: the stored note of a turn being followed has the same
    /// cards, and the live event may know more of them (their text).
    mutating func report(_ cards: [CrewCard]) {
        guard !cards.isEmpty else { return }
        let which = { (cards: [CrewCard]) in cards.map { "\($0.session ?? "") \($0.act.rawValue)" } }
        for index in items.indices.reversed() {
            if case .text = items[index] { break }
            if case .reports(let key, let drawn) = items[index], which(drawn) == which(cards) {
                if cards.contains(where: { !$0.text.isEmpty }) { items[index] = .reports(key: key, cards: cards) }
                return
            }
        }
        items.append(.reports(key: newKey(), cards: cards))
    }

    /// What Gary wrote in a session he made, once (the message is stored before the turn starts).
    mutating func fromMain(_ text: String) {
        guard !text.isEmpty else { return }
        for item in items.reversed() {
            if case .text = item { break }
            if case .user = item { break }
            if case .fromMain(_, let drawn) = item, drawn == text { return }
        }
        items.append(.fromMain(key: newKey(), text: text))
    }
}

extension GaryClient {
    /// The sessions the orchestrator made, by state (API 38).
    public func madeSessions() async throws -> CrewPanel {
        let answer: JSONValue = try await get("/v1/orchestrator/sessions")
        return CrewPanel(answer.objectValue ?? [:]) ?? CrewPanel()
    }
}
