import Foundation

// Forking a chat (docs/design/fork.md): Fork in a chat's menu in the side bar makes a new chat
// with the whole chat, from its last answer (POST /v1/sessions/{id}/fork, API 34), and a fork's
// session says where it came from (`forked_from`). From API 35 the list says whether Gary has
// answered in a chat (`answered`).

public let forkAPI = 34

public func hasForks(_ api: Int?) -> Bool {
    (api ?? 1) >= forkAPI
}

/// Why Fork is there but cannot be pressed: a turn runs (the daemon answers 409), or there is no
/// answer to fork from yet. Shown under the item, in the same words as the desktop's.
public let forkRunning = "A turn is running. Fork when it ends."
public let forkUnanswered = "No answer to fork from yet."

/// What a chat's menu offers for Fork.
public struct ForkOffer: Sendable, Equatable {
    /// Why it is disabled; nil when it can be pressed.
    public var why: String?

    public init(why: String?) {
        self.why = why
    }
}

/// Fork in a chat's menu: nil against a daemon without forks and for a session the daemon will
/// not fork (a subagent's or a dream's: 400), else the item, with the reason it is disabled when
/// it is. A daemon before 35 does not say `answered`: Fork is offered and the daemon's own
/// refusal is shown if there is nothing to fork from.
public func forkOffer(_ session: SessionSummary, api: Int?) -> ForkOffer? {
    guard hasForks(api) else { return nil }
    if let parent = session.parentID, !parent.isEmpty { return nil }
    if let kind = session.kind, !kind.isEmpty, kind != "job" { return nil }
    if session.running == true { return ForkOffer(why: forkRunning) }
    if session.answered == false { return ForkOffer(why: forkUnanswered) }
    return ForkOffer(why: nil)
}

/// Where a fork came from: the original (its title nil once it was deleted) and the answer's
/// index in its messages (nil when it is gone).
public struct ForkOrigin: Decodable, Sendable, Equatable {
    public var id: String
    public var title: String?
    public var message: Int?

    public init(id: String, title: String?, message: Int?) {
        self.id = id
        self.title = title
        self.message = message
    }
}

/// A chat and the forks made from it, which stand under it in the side bar (API 42).
public struct ForkFamily: Sendable, Equatable, Identifiable {
    public var head: SessionSummary
    /// The oldest first, so a row stays where it is while one works in them.
    public var forks: [SessionSummary]

    public init(head: SessionSummary, forks: [SessionSummary]) {
        self.head = head
        self.forks = forks
    }

    public var id: String { head.id }
    /// The newest in it: the family stands where that one would.
    public var updatedAt: Double { max(head.updatedAt, forks.map(\.updatedAt).max() ?? 0) }

    /// The forks to draw. Folded, the open one still shows, and so does one that works, waits or
    /// has something new: nothing is missed.
    public func shown(folded: Bool, current: String?) -> [SessionSummary] {
        folded ? forks.filter { $0.id == current || chatMark($0) != .quiet } : forks
    }
}

/// Chats with their forks under them, in the order of the chats. A fork stands by itself when its
/// original is not in the list, or when it was pinned and the original was not.
public func forkFamilies(_ sessions: [SessionSummary]) -> [ForkFamily] {
    let byID = Dictionary(sessions.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
    func headID(_ session: SessionSummary) -> String? {
        guard let id = session.forkOf, id != session.id, let head = byID[id] else { return nil }
        return session.pinned == true && head.pinned != true ? nil : id
    }
    var under: [String: [SessionSummary]] = [:]
    for session in sessions {
        if let id = headID(session) { under[id, default: []].append(session) }
    }
    return sessions.filter { headID($0) == nil }.map { head in
        ForkFamily(head: head, forks: (under[head.id] ?? []).sorted { $0.createdAt < $1.createdAt })
    }
}
