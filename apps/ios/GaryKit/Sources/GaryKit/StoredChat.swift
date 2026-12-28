import Foundation

// A long chat in parts (API 45): the newest messages when it is opened, older ones as he scrolls up
// to them. An older Gary sends the whole chat, which is then all there is.

/// A part of a chat before what is here: GET /v1/sessions/{id}/messages.
public struct MessagePage: Decodable, Sendable, Equatable {
    public var messages: [StoredMessage]
    /// The number of its first message in the whole chat.
    public var from: Int
    public var children: [ChildSession]

    public init(messages: [StoredMessage], from: Int, children: [ChildSession] = []) {
        self.messages = messages
        self.from = from
        self.children = children
    }

    enum CodingKeys: String, CodingKey {
        case messages, children
        case from = "messages_from"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        messages = try c.decode([StoredMessage].self, forKey: .messages)
        from = try c.decode(Int.self, forKey: .from)
        children = (try? c.decodeIfPresent([ChildSession].self, forKey: .children)) ?? []
    }
}

/// The messages of a chat that are on this phone: its end, from message number `from` on.
public struct StoredChat: Sendable, Equatable {
    /// How many messages are asked for at a time.
    public static let page = 60
    /// The most a Gary sends at once.
    public static let most = 500

    public private(set) var messages: [StoredMessage] = []
    public private(set) var from = 0
    public private(set) var children: [ChildSession] = []
    /// Where the first part began: what is drawn from there on keeps its keys when older come in.
    private var anchor = 0

    public init() {}

    public var hasOlder: Bool { from > 0 }
    public var end: Int { from + messages.count }

    /// How many messages are between what is here and what was just read. 0: they meet.
    public func missing(before detail: SessionDetail) -> Int {
        messages.isEmpty ? 0 : max(0, (detail.messagesFrom ?? 0) - end)
    }

    /// The chat was read again: its end is new, and older messages that are here stay. `between`:
    /// what was missing. Without it a chat that grew by more than was read begins anew.
    public mutating func take(_ detail: SessionDetail, between: MessagePage? = nil) {
        let first = detail.messagesFrom ?? 0
        if let between, between.from <= end, between.from >= from, between.from + between.messages.count == first {
            messages = Array(messages.prefix(between.from - from)) + between.messages
            merge(between.children)
        }
        if !messages.isEmpty, first >= from, first <= end {
            messages = Array(messages.prefix(first - from)) + detail.messages
            merge(detail.children)
        } else {
            messages = detail.messages
            children = detail.children
            from = first
            anchor = first
        }
    }

    /// Older messages, right before what is here. False when they are not (the chat was read anew
    /// meanwhile).
    public mutating func add(_ older: MessagePage) -> Bool {
        guard older.from < from, older.from + older.messages.count == from else { return false }
        messages = older.messages + messages
        from = older.from
        merge(older.children)
        return true
    }

    private mutating func merge(_ new: [ChildSession]) {
        let ids = Set(new.map(\.id))
        children = children.filter { !ids.contains($0.id) } + new
    }

    /// What is drawn of it; `running`: up to where the turn that runs began (its events are played
    /// from the start).
    public func transcript(running: Bool = false) -> Transcript {
        let shown = running ? Transcript.beforeRunningTurn(messages) : messages
        return Transcript.from(messages: shown, children: children, first: from, anchor: anchor)
    }
}
