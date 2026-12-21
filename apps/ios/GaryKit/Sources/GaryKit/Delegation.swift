import Foundation

// Delegation that does not block the chat (API 35, docs/design/agentic.md): in a chat a
// `delegate` call returns at once and its subagents work in the background. Their cards stay
// live after the turn, one can be stopped on its own, an approval one of them asks for shows like
// any other, and their reports come as a turn of their own (a delegate turn) that starts with
// `subagents_reported`.

public let delegateBackgroundAPI = 35

public func hasBackgroundDelegation(_ api: Int?) -> Bool {
    (api ?? 1) >= delegateBackgroundAPI
}

/// A subagent of a chat, as `GET /v1/sessions/{id}` lists it in `children`.
public struct ChildSession: Decodable, Sendable, Equatable {
    public var id: String
    public var title: String
    public var parentCall: String?
    public var runState: String?

    public init(id: String, title: String, parentCall: String?, runState: String?) {
        self.id = id
        self.title = title
        self.parentCall = parentCall
        self.runState = runState
    }

    enum CodingKeys: String, CodingKey {
        case id, title
        case parentCall = "parent_call"
        case runState = "run_state"
    }
}

/// One subagent under its delegate call's row.
public struct ChildRow: Sendable, Equatable, Identifiable {
    public var id: String  // its session
    public var name: String
    /// queued, running, done, failed, timeout or stopped
    public var state: String
    /// What it does now (its current tool call, "writing", "waiting for approval").
    public var doing: String
    /// The approval it waits for, while it does: its row in the transcript has the card.
    public var approvalID: String?

    public init(id: String, name: String, state: String, doing: String = "", approvalID: String? = nil) {
        self.id = id
        self.name = name
        self.state = state
        self.doing = doing
        self.approvalID = approvalID
    }

    public init(session: ChildSession) {
        var name = session.title
        if name.hasPrefix("Subagent: ") { name = String(name.dropFirst("Subagent: ".count)) }
        self.init(id: session.id, name: name, state: session.runState ?? "done")
    }

    public var working: Bool { state == "queued" || state == "running" }

    /// The line beside its name.
    public var line: String {
        if working { return doing.isEmpty ? (state == "queued" ? "waiting to start" : "working") : doing }
        switch state {
        case "done": return "done"
        case "failed": return "failed"
        case "timeout": return "ran out of time"
        case "stopped": return "stopped"
        default: return state
        }
    }
}

/// The first line of a delegate turn's note, as the daemon writes it (gary/strings.py).
public func subagentsNote(_ event: WireEvent) -> String {
    let children = (event["children"]?.arrayValue ?? []).compactMap { $0.objectValue }
    if event["interrupted"]?.boolValue == true {
        let names = children.map { $0["name"]?.stringValue ?? "" }.joined(separator: ", ")
        return "Gary restarted while subagents you delegated to were working: \(names). Their work was cut off and they are gone."
    }
    let words = ["done": "done", "failed": "failed", "timeout": "ran out of time", "stopped": "stopped"]
    let names = children.map { child -> String in
        let state = child["state"]?.stringValue ?? ""
        return "\(child["name"]?.stringValue ?? "") (\(words[state] ?? state))"
    }.joined(separator: ", ")
    return "The subagents you delegated to are done: \(names)."
}

/// The note a stored delegate turn starts with, as one line; nil for any other text.
public func delegateNoteLine(_ text: String) -> String? {
    guard text.hasPrefix(notePrefix) else { return nil }
    let body = String(text.dropFirst(notePrefix.count))
    guard body.hasPrefix("The subagents you delegated to") || body.hasPrefix("Gary restarted while subagents")
    else { return nil }
    return body.components(separatedBy: "\n").first ?? body
}

/// The subagents still working in a transcript, under any delegate row.
public func workingChildren(_ transcript: Transcript) -> [ChildRow] {
    var found: [ChildRow] = []
    for item in transcript.items {
        guard case .tools(_, let rows) = item else { continue }
        for row in rows { found += row.children.filter(\.working) }
    }
    return found
}
