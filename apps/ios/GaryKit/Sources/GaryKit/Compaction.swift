import Foundation

// Compaction in the app (API 32): which chats are being compacted, and the threshold that is set
// by pressing on the context meter. The same rules as the desktop's Chat.tsx and ContextCard
// (apps/desktop/src), with the same numbers: a meter of 24 columns by 6 rows, a mark column where
// compaction starts, the share held between what the daemon says it can work with.

/// Compaction as the apps know it: `compacting` on a session, compaction_started and
/// compaction_ended on /watch, `compression` in /v1/config with PATCH compression: {threshold}.
public let compactionAPI = 32

public func hasCompaction(_ api: Int?) -> Bool {
    (api ?? 1) >= compactionAPI
}

/// `compression` in GET /v1/config (API 32). The bounds are the daemon's: it refuses a threshold
/// outside them. A daemon without this object has no way to set the threshold from here.
public struct CompressionSettings: Decodable, Sendable, Equatable {
    public var enabled: Bool
    /// The share of the model's window where compaction starts, 0 to 1.
    public var threshold: Double
    public var min: Double
    public var max: Double

    enum CodingKeys: String, CodingKey { case enabled, threshold, min, max }

    public init(enabled: Bool = true, threshold: Double = 0.5, min: Double = 0.2, max: Double = 0.9) {
        self.enabled = enabled
        self.threshold = threshold
        self.min = min
        self.max = max
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled) ?? true
        threshold = try c.decodeIfPresent(Double.self, forKey: .threshold) ?? 0.5
        min = try c.decodeIfPresent(Double.self, forKey: .min) ?? 0.2
        max = try c.decodeIfPresent(Double.self, forKey: .max) ?? 0.9
    }

    /// The saved threshold in whole percent.
    public var percent: Int { wholePercent(threshold) }
    public var bounds: ThresholdBounds {
        ThresholdBounds(lowest: wholePercent(min), highest: wholePercent(max))
    }
}

public func wholePercent(_ share: Double) -> Int {
    let value = (share * 100).rounded()
    return value.isFinite ? Int(value) : 0
}

/// What a press or a drag on the meter may set, in whole percent.
public struct ThresholdBounds: Sendable, Equatable {
    public var lowest: Int
    public var highest: Int

    public init(lowest: Int = 20, highest: Int = 90) {
        self.lowest = lowest
        self.highest = Swift.max(highest, lowest)
    }

    public func clamp(_ percent: Int) -> Int {
        Swift.min(Swift.max(percent, lowest), highest)
    }

    /// The level for a touch at `x` on a meter `width` wide: the share along the meter, in whole
    /// percent, held within the bounds. A meter with no width gives the lowest.
    public func percent(x: Double, width: Double) -> Int {
        guard width > 0, x.isFinite else { return lowest }
        return clamp(wholePercent(Swift.min(Swift.max(x / width, 0), 1)))
    }

    /// One step up or down, for VoiceOver's adjustable action.
    public func step(_ percent: Int, by amount: Int) -> Int {
        clamp(percent + amount)
    }
}

/// The meter's cells. `markColumn` is where compaction starts: the column at that share, the
/// last one at most, as the desktop draws it.
public func markColumn(percent: Int, columns: Int = 24) -> Int {
    Swift.min(columns - 1, Swift.max(0, Int((Double(percent) / 100 * Double(columns)).rounded())))
}

/// How many cells are lit for a share of the window (at least one when anything is used).
public func filledCells(share: Double, columns: Int = 24, rows: Int = 6) -> Int {
    guard share > 0 else { return 0 }
    return Swift.max(1, Int((Swift.min(share, 1) * Double(columns * rows)).rounded()))
}

/// Whether the chat uses as much as the mark asks for: at or over it, compaction runs with the
/// next message. Nothing is compacted when the mark is moved; this is only what is said.
public func isOverTheMark(tokens: Int?, window: Int?, percent: Int) -> Bool {
    guard let tokens, let window, window > 0 else { return false }
    return tokens >= Int(Double(window) * Double(percent) / 100)
}

/// What to say about a chat that is over its mark, or nil. `due` is the daemon's own answer
/// (`compact_due` on a session) and is used when nothing is being previewed; a preview (a drag
/// that is not saved yet) and a daemon that does not say fall back to the numbers.
public func overTheMarkNote(
    enabled: Bool, due: Bool?, previewing: Bool, tokens: Int?, window: Int?, percent: Int,
    compactAt: Int?
) -> String? {
    guard enabled else { return nil }
    let over: Bool
    if previewing {
        over = isOverTheMark(tokens: tokens, window: window, percent: percent)
    } else if let due {
        over = due
    } else if let tokens, let compactAt {
        over = tokens >= compactAt
    } else {
        over = isOverTheMark(tokens: tokens, window: window, percent: percent)
    }
    return over ? overTheMarkWords : nil
}

public let overTheMarkWords = "This chat is over the mark. It will be compacted with your next message."

/// Which sessions are being compacted, as this phone knows it. Two things say so: the daemon (a
/// session's `compacting`, the watch stream's hello, compaction_started and compaction_ended: it
/// also covers a compaction the agent started in the middle of a turn, or another device did)
/// and this phone's own Compact request while it waits for its answer. It lives with the app,
/// not with a chat's screen, so a chat that is left and opened again is still shown truthfully.
public struct CompactionBoard: Sendable, Equatable {
    private var daemon: Set<String> = []
    private var asked: Set<String> = []

    public init() {}

    public func isCompacting(_ session: String) -> Bool {
        daemon.contains(session) || asked.contains(session)
    }

    /// This phone's own request for the session is waiting for its answer.
    public func isAsked(_ session: String) -> Bool {
        asked.contains(session)
    }

    /// The daemon's word for one session (its `compacting`).
    public mutating func seed(_ session: String, compacting: Bool) {
        if compacting { daemon.insert(session) } else { daemon.remove(session) }
    }

    /// This phone presses Compact. False when the session is being compacted already: a second
    /// press does not start another.
    public mutating func ask(_ session: String) -> Bool {
        guard !isCompacting(session) else { return false }
        asked.insert(session)
        return true
    }

    /// The answer to this phone's request came (or failed).
    public mutating func answered(_ session: String) {
        asked.remove(session)
    }

    /// An event from `session`'s watch stream. Events of another kind are not ours.
    public mutating func apply(_ event: WireEvent, session: String) {
        switch event.type {
        case "hello":
            // an older daemon says nothing: leave what is known
            if case .bool(let compacting)? = event["compacting"] { seed(session, compacting: compacting) }
        case "compaction_started":
            daemon.insert(session)
        case "compaction_ended":
            daemon.remove(session)
        default:
            break
        }
    }
}
