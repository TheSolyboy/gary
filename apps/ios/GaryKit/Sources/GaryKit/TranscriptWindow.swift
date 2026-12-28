import Foundation

/// Which part of a long chat is laid out: the newest blocks, and older ones as he scrolls up to
/// them. What is laid out has its real height, and that is the point. A lazy list guesses the
/// height of every row it has not drawn; in a chat with one-line messages, answers of several
/// screens and pictures the guess was off by a hundred thousand points, and "scroll to the bottom"
/// went to the bottom of the guess, far below the last message: a black chat.
public struct TranscriptWindow: Sendable, Equatable {
    /// How many blocks are laid out at first, and how many more each time he nears the top.
    public static let page = 20

    /// The first block laid out while he reads: it stays, whatever is added under it. Nil while
    /// the newest are followed: the last `page` blocks.
    public private(set) var pinned: Int?

    public init() {}

    /// Where the laid out part begins, of `count` blocks.
    public func start(of count: Int) -> Int {
        max(0, min(pinned ?? (count - Self.page), count - 1))
    }

    /// He reads: nothing he can scroll to goes away or moves.
    public mutating func hold(count: Int) {
        pinned = start(of: count)
    }

    /// Older ones, over the first. False when there are none.
    public mutating func older(count: Int) -> Bool {
        let start = start(of: count)
        guard start > 0 else { return false }
        pinned = max(0, start - Self.page)
        return true
    }

    /// Older blocks were put before the ones there are: the same are laid out.
    public mutating func prepended(_ count: Int) {
        if let pinned { self.pinned = pinned + count }
    }

    /// The newest again.
    public mutating func follow() {
        pinned = nil
    }
}
