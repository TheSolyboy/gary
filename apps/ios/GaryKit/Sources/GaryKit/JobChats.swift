import Foundation

/// From this API level a job says how many chats it has and can be deleted with them, and the
/// chats of deleted jobs that are in no other list can be asked for.
public let jobChatsAPI = 46

public struct LeftJobChats: Decodable, Sendable, Equatable {
    public var chats: [SessionSummary]
    public var total: Int
}

/// "its chat", "its 3 chats".
public func jobChatCount(_ count: Int) -> String {
    count == 1 ? "its chat" : "its \(count) chats"
}

/// What goes with a job, and where its chats are when they stay (the desktop's words).
public func jobDeleteSays(_ chats: Int?) -> String {
    guard let chats else { return "The job and its schedule go. Chats it delivered stay in the Inbox." }
    if chats == 0 { return "The job and its schedule go. It has no chats." }
    return "The job and its schedule go. If you keep \(jobChatCount(chats)), look in the Inbox, or in Jobs under Chats without a job."
}
