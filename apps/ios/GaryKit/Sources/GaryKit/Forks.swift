import Foundation

// Forking a chat from one of Gary's answers (docs/design/fork.md): POST
// /v1/sessions/{id}/fork {message} makes a new chat with this one up to that answer (API 34),
// and a fork's session says where it came from (`forked_from`).

public let forkAPI = 34

public func hasForks(_ api: Int?) -> Bool {
    (api ?? 1) >= forkAPI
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

/// One of Gary's messages with no tool call in it: it ends a step, so a fork can start from it
/// (gary/forks.py `is_answer`).
public func isAnswer(_ message: StoredMessage) -> Bool {
    message.role == "assistant" && !message.content.contains { $0.type == "tool_use" }
}

/// Whether a block of Gary's can be forked from: it has words of his.
public func canFork(_ items: [Item]) -> Bool {
    items.contains { item in
        if case .text(_, let text) = item {
            return !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
        return false
    }
}

/// The index in `messages` of the answer that ends Gary's `ordinal`-th block (counted from 0)
/// as the stored chat draws it, or nil. A live transcript draws the same blocks in the same
/// order, so the block the person pressed on is found again in what is stored.
public func forkIndex(messages: [StoredMessage], ordinal: Int) -> Int? {
    let transcript = Transcript.from(messages: messages)
    let garys = chatBlocks(transcript.items).filter { $0.user == nil }
    guard ordinal >= 0, ordinal < garys.count else { return nil }
    for item in garys[ordinal].items.reversed() {
        if case .text(let key, _) = item, let at = transcript.forkPoints[key] {
            return at
        }
    }
    return nil
}
