import Foundation

// The side bar's chat list: the orchestrator, Pinned, then Today, Yesterday and Earlier, like
// the desktop's.

public struct SessionGroup: Equatable, Sendable, Identifiable {
    public var title: String
    public var sessions: [SessionSummary]

    public var id: String { title }

    /// The same chats, each with its forks under it.
    public var families: [ForkFamily] { forkFamilies(sessions) }

    public init(title: String, sessions: [SessionSummary]) {
        self.title = title
        self.sessions = sessions
    }
}

/// Sessions in the side bar's groups, newest first in each; empty groups are left out. A chat's
/// forks are in its group, right after it, and the newest of them all decides where they stand.
public func groupSessions(
    _ sessions: [SessionSummary], now: Date = Date(), calendar: Calendar = .current
) -> [SessionGroup] {
    var pinned: [SessionSummary] = []
    var today: [SessionSummary] = []
    var yesterday: [SessionSummary] = []
    var earlier: [SessionSummary] = []
    let startOfToday = calendar.startOfDay(for: now)
    let startOfYesterday = calendar.date(byAdding: .day, value: -1, to: startOfToday) ?? startOfToday
    let split = splitMain(sessions)
    for family in forkFamilies(split.rest).sorted(by: { $0.updatedAt > $1.updatedAt }) {
        let updated = Date(timeIntervalSince1970: family.updatedAt)
        let chats = [family.head] + family.forks
        if family.head.pinned == true {
            pinned += chats
        } else if updated >= startOfToday {
            today += chats
        } else if updated >= startOfYesterday {
            yesterday += chats
        } else {
            earlier += chats
        }
    }
    return [
        SessionGroup(title: "Main", sessions: split.main.map { [$0] } ?? []),
        SessionGroup(title: "Pinned", sessions: pinned),
        SessionGroup(title: "Today", sessions: today),
        SessionGroup(title: "Yesterday", sessions: yesterday),
        SessionGroup(title: "Earlier", sessions: earlier),
    ].filter { !$0.sessions.isEmpty }
}

/// What a chat runs on: who answers, the model ("provider/model") and the effort (nil is the
/// default). A new chat keeps it as a draft that its first message sends; a stored one changes
/// it through the session routes.
public struct ChatChoice: Equatable, Sendable {
    public var agent: String
    public var model: String?
    public var effort: String?

    public init(agent: String = "gary", model: String? = nil, effort: String? = nil) {
        self.agent = agent
        self.model = model
        self.effort = effort
    }
}

extension GaryClient {
    /// The session a new chat's first message goes to, started with the choice made before it.
    public func startSession(_ choice: ChatChoice) async throws -> SessionDetail {
        try await createSession(model: choice.model, effort: choice.effort, agent: choice.agent)
    }
}
