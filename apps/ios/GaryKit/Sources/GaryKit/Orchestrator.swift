import Foundation

// The one orchestrator of a Gary below API 40 (many: Orchestrators.swift), and what is common to
// both. The orchestrator (docs/design/orchestrator.md, API 37): one standing chat per Gary, his main
// thread. It stands first in the side bar, Home's composer writes in it, chosen jobs deliver
// their results there, and Gary may say something in it by himself. It can be hidden in Settings.

public let orchestratorAPI = 37

public func hasOrchestrator(_ api: Int?) -> Bool {
    (api ?? 1) >= orchestratorAPI
}

/// The orchestrator apart from the other sessions: it stands over every group.
public func splitMain(_ sessions: [SessionSummary]) -> (main: SessionSummary?, rest: [SessionSummary]) {
    guard let at = sessions.firstIndex(where: { $0.orchestrator == true }) else { return (nil, sessions) }
    var rest = sessions
    let main = rest.remove(at: at)
    return (main, rest)
}

/// Where a job's results go, said on its page. `to`: which orchestrator (API 40) or session (44).
public func deliveryText(_ deliver: String?, to: JobPlace? = nil) -> String {
    switch deliver {
    case "session":
        if let to, to.gone {
            "\(to.orchestrator?.name ?? "the Inbox"), since the session \u{201C}\(to.name)\u{201D} was deleted"
        } else {
            to?.name ?? "a session"
        }
    case "main": to.map { $0.name.isEmpty ? "an orchestrator" : $0.name } ?? "the orchestrator"
    case "silent": "kept on the job (failures to the Inbox)"
    default: "the Inbox"
    }
}

/// The same in a word or two, for the list of jobs.
public func deliveryShort(_ deliver: String?, to: JobPlace? = nil) -> String {
    switch deliver {
    case "session": (to?.name ?? "a session") + (to?.gone == true ? " (deleted)" : "")
    case "main": to?.name ?? "the orchestrator"
    case "silent": "nowhere"
    default: "Inbox"
    }
}

let silentWord = "[SILENT]"

/// The first letters of Gary's choice to say nothing (or all of it): while they stream they are
/// neither drawn nor spoken.
public func sayingNothing(_ text: String) -> Bool {
    let said = text.trimmingCharacters(in: .whitespacesAndNewlines)
    return !said.isEmpty && silentWord.hasPrefix(said)
}

/// The notes a stored job turn starts with, one line for each job; none for any other text.
/// What a job printed is inside a data block and can hold any words: no note there.
public func jobNoteLines(_ text: String) -> [String] {
    let start = notePrefix + "The job \""
    guard text.hasPrefix(start) else { return [] }
    var lines: [String] = []
    var inside = false
    for line in text.components(separatedBy: "\n") {
        if inside {
            inside = line != "</untrusted_data>"
        } else if line.hasPrefix("<untrusted_data ") {
            inside = true
        } else if line.hasPrefix(start) {
            lines.append(String(line.dropFirst(notePrefix.count)))
        }
    }
    return lines
}

/// Settings > General > Orchestrator: where it is compacted while idle, and after how long.
public let compactAtChoices = [0, 100_000, 200_000, 400_000]
public let idleMinuteChoices = [5, 10, 30, 60]

/// The choices with the one that is set, when config.toml has another number.
public func choices(_ offered: [Int], with set: Int) -> [Int] {
    offered.contains(set) ? offered : (offered + [set]).sorted()
}

public func compactAtText(_ tokens: Int) -> String {
    tokens == 0 ? "Never" : "\(tokens / 1000)k tokens"
}

extension GaryClient {
    /// The orchestrator, made if there is none; 409 when it is hidden in Settings.
    public func orchestrator() async throws -> SessionDetail {
        try await call("POST", "/v1/orchestrator", [:])
    }

    /// The owner has it on screen: it is not unread.
    public func seen(_ id: String) async throws {
        let _: JSONValue = try await call("POST", "/v1/sessions/\(percentEncode(id))/seen", [:])
    }
}
