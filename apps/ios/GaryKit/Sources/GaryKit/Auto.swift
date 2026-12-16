import Foundation

// Auto mode (docs/design/auto.md, API 34): a fast model answers each message and hands the hard
// ones to a smart model. A daemon below API 34 has none of it, and the app then shows no trace of
// it: every control asks `hasAuto` first.

/// The first API level with Auto: "auto" as a model, `auto` on a session, in /v1/models,
/// /v1/config, /v1/agents and /v1/usage, `auto` on a turn, and the `auto` and `handed_over` events.
public let autoAPI = 34

public func hasAuto(_ api: Int?) -> Bool { (api ?? 1) >= autoAPI }

/// What a picker sends to put a chat in Auto (POST /v1/sessions, POST /v1/sessions/{id}/model).
public let autoModelWord = "auto"

/// The tool the fast model calls to hand a message over. It is never drawn as a tool row.
public let handOverTool = "hand_over"

/// What the owner's "ask the smart model instead" is called in the chat (the daemon stores the
/// same label, gary/strings.py auto.again_label).
public let askSmartLabel = "Ask the smart model instead"

/// What "Auto" in a picker runs on (`auto` of GET /v1/models, `resolved` in GET /v1/config).
/// `fast` is "" when there is no fast model to be found: Auto is then refused.
public struct AutoSetup: Decodable, Sendable, Equatable {
    public var fast: String
    public var fastEffort: String
    public var smart: String
    /// "" means the chat's own effort.
    public var smartEffort: String
    /// New chats start in Auto.
    public var isDefault: Bool

    public init(
        fast: String = "", fastEffort: String = "low", smart: String = "", smartEffort: String = "",
        isDefault: Bool = false
    ) {
        self.fast = fast
        self.fastEffort = fastEffort
        self.smart = smart
        self.smartEffort = smartEffort
        self.isDefault = isDefault
    }

    enum CodingKeys: String, CodingKey {
        case fast, smart
        case fastEffort = "fast_effort"
        case smartEffort = "smart_effort"
        case isDefault = "default"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        fast = (try? c.decodeIfPresent(String.self, forKey: .fast)) ?? ""
        fastEffort = (try? c.decodeIfPresent(String.self, forKey: .fastEffort)) ?? ""
        smart = (try? c.decodeIfPresent(String.self, forKey: .smart)) ?? ""
        smartEffort = (try? c.decodeIfPresent(String.self, forKey: .smartEffort)) ?? ""
        isDefault = (try? c.decodeIfPresent(Bool.self, forKey: .isDefault)) ?? false
    }

    public var hasFast: Bool { !fast.isEmpty }

    /// The line under "Auto" in a picker: "Haiku 5.5 answers, hands hard messages to Opus 5.5".
    public var line: String {
        guard hasFast else { return autoNeedsFast }
        let hand = smart.isEmpty ? "the smart model" : modelLabel(smart)
        return "\(modelLabel(fast)) answers, hands hard messages to \(hand)"
    }
}

/// Why Auto is greyed out when there is no fast model (the daemon's own refusal says the same).
public let autoNeedsFast = "No fast model was found. Choose one in Settings > Auto."

/// `auto` of GET /v1/config: the settings as written ("" is automatic) and what they come to.
public struct AutoConfig: Decodable, Sendable, Equatable {
    public var fast: String
    public var fastEffort: String
    public var smart: String
    public var smartEffort: String
    public var isDefault: Bool
    public var resolved: AutoSetup?

    enum CodingKeys: String, CodingKey {
        case fast, smart, resolved
        case fastEffort = "fast_effort"
        case smartEffort = "smart_effort"
        case isDefault = "default"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        fast = (try? c.decodeIfPresent(String.self, forKey: .fast)) ?? ""
        fastEffort = (try? c.decodeIfPresent(String.self, forKey: .fastEffort)) ?? ""
        smart = (try? c.decodeIfPresent(String.self, forKey: .smart)) ?? ""
        smartEffort = (try? c.decodeIfPresent(String.self, forKey: .smartEffort)) ?? ""
        isDefault = (try? c.decodeIfPresent(Bool.self, forKey: .isDefault)) ?? false
        resolved = try? c.decodeIfPresent(AutoSetup.self, forKey: .resolved)
    }
}

/// What Settings > Auto may say about how well Auto works. It promises what docs/evals.md,
/// "Auto", Verdict measured and no more: not that every hard message gets the smart model's
/// quality. Change it only with a new measurement.
public let autoSettingsText =
    "The fast model answers, and hands what it judges hard to the smart model. In Gary's tests it "
    + "handed over 2 of 3 hard messages and none of the easy ones, and Auto's answers were right as "
    + "often as the smart model's. Use /smart, or the switch, when one matters."

// --- the composer's switch and the slash commands ----------------------------------------------------

/// Who answers one message in an Auto chat: Auto lets the fast model decide, Smart and Fast
/// overrule it for this message only (the composer's switch goes back to Auto after sending).
public enum AutoPick: String, Sendable, CaseIterable, Identifiable, Hashable {
    case auto, smart, fast

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .auto: "Auto"
        case .smart: "Smart"
        case .fast: "Fast"
        }
    }

    /// What it says under the switch while it is not Auto.
    public var hint: String? {
        switch self {
        case .auto: nil
        case .smart: "The smart model answers this message."
        case .fast: "The fast model answers this message itself."
        }
    }

    /// What POST /turns takes as `auto`; nil for Auto.
    public var route: String? { self == .auto ? nil : rawValue }
}

/// `/smart ...` and `/fast ...` typed as a message in an Auto chat, as the daemon reads them
/// (gary/agent/auto.py `slash`): the route and the message after the word. `/smart` alone asks
/// the smart model about the last message again. `/fast` alone is left to the daemon, which says
/// what to write after it.
public struct AutoSlash: Sendable, Equatable {
    public var route: String
    public var text: String

    public init(route: String, text: String) {
        self.route = route
        self.text = text
    }
}

public func autoSlash(_ message: String) -> AutoSlash? {
    let stripped = message.trimmingCharacters(in: .whitespacesAndNewlines)
    for word in ["smart", "fast"] {
        let command = "/" + word
        let lower = stripped.lowercased()
        guard lower == command || lower.hasPrefix(command + " ") || lower.hasPrefix(command + "\n") else {
            continue
        }
        let rest = String(stripped.dropFirst(command.count)).trimmingCharacters(in: .whitespacesAndNewlines)
        if rest.isEmpty { return word == "smart" ? AutoSlash(route: "again", text: "") : nil }
        return AutoSlash(route: word, text: rest)
    }
    return nil
}

/// The menu under "/" in an Auto chat.
public let autoSlashRows = [
    SlashRow(name: "smart", about: "The smart model answers this message", kind: .command),
    SlashRow(name: "fast", about: "The fast model answers this message", kind: .command),
]

/// The small mark on a message the owner overruled Auto for ("to Opus 5.5", "kept fast").
public func routeMark(route: String?, smart: String) -> String? {
    switch route {
    case "smart": smart.isEmpty ? "to the smart model" : "to \(modelLabel(smart))"
    case "fast": "kept fast"
    default: nil
    }
}

// --- the hand-over in the transcript -----------------------------------------------------------------

/// The fast model handing a message to the smart one, as one line of the transcript: pending while
/// the fast model's call is on its way (live), done once the smart model has it.
public struct HandOver: Sendable, Equatable {
    public var callID: String
    /// The smart model ("provider/model"); "" when it is not known.
    public var smart: String
    public var reason: String
    public var done: Bool

    public init(callID: String, smart: String = "", reason: String = "", done: Bool = false) {
        self.callID = callID
        self.smart = smart
        self.reason = reason
        self.done = done
    }

    /// "Handed to Opus 5.5: a proof with a catch", or while it happens "Handing over to Opus 5.5: ...".
    public var words: String {
        let who = smart.isEmpty ? "the smart model" : modelLabel(smart)
        let head = done ? "Handed to \(who)" : "Handing over to \(who)"
        let why = reason.trimmingCharacters(in: .whitespacesAndNewlines)
        return why.isEmpty ? head : "\(head): \(why)"
    }
}

// --- usage -------------------------------------------------------------------------------------------

/// Tokens of one model role in Auto turns (`fast`, `smart`, `handover_cost` of GET /v1/usage `auto`).
public struct AutoTokens: Decodable, Sendable, Equatable {
    public var inputTokens: Int
    public var outputTokens: Int
    public var cacheReadTokens: Int
    public var cacheWriteTokens: Int
    public var requests: Int

    enum CodingKeys: String, CodingKey {
        case requests
        case inputTokens = "input_tokens"
        case outputTokens = "output_tokens"
        case cacheReadTokens = "cache_read_tokens"
        case cacheWriteTokens = "cache_write_tokens"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        inputTokens = (try? c.decodeIfPresent(Int.self, forKey: .inputTokens)) ?? 0
        outputTokens = (try? c.decodeIfPresent(Int.self, forKey: .outputTokens)) ?? 0
        cacheReadTokens = (try? c.decodeIfPresent(Int.self, forKey: .cacheReadTokens)) ?? 0
        cacheWriteTokens = (try? c.decodeIfPresent(Int.self, forKey: .cacheWriteTokens)) ?? 0
        requests = (try? c.decodeIfPresent(Int.self, forKey: .requests)) ?? 0
    }

    public init(input: Int = 0, output: Int = 0, cacheRead: Int = 0, cacheWrite: Int = 0, requests: Int = 0) {
        inputTokens = input
        outputTokens = output
        cacheReadTokens = cacheRead
        cacheWriteTokens = cacheWrite
        self.requests = requests
    }

    public var total: Int { inputTokens + outputTokens + cacheReadTokens + cacheWriteTokens }
}

/// One period (the week or the month) of `auto` in GET /v1/usage.
public struct AutoPeriod: Decodable, Sendable, Equatable {
    public var turns: Int
    /// fast, handed and smart: how many messages went each way.
    public var routes: [String: Int]
    public var reasons: [String: Int]
    public var fast: AutoTokens
    public var smart: AutoTokens
    public var handoverCost: AutoTokens
    /// A turn's median time in milliseconds per route; a route with no turns has none.
    public var medianMS: [String: Int]

    enum CodingKeys: String, CodingKey {
        case turns, routes, reasons, fast, smart
        case handoverCost = "handover_cost"
        case medianMS = "median_ms"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        turns = (try? c.decodeIfPresent(Int.self, forKey: .turns)) ?? 0
        routes = (try? c.decodeIfPresent([String: Int].self, forKey: .routes)) ?? [:]
        reasons = (try? c.decodeIfPresent([String: Int].self, forKey: .reasons)) ?? [:]
        fast = (try? c.decodeIfPresent(AutoTokens.self, forKey: .fast)) ?? AutoTokens()
        smart = (try? c.decodeIfPresent(AutoTokens.self, forKey: .smart)) ?? AutoTokens()
        handoverCost = (try? c.decodeIfPresent(AutoTokens.self, forKey: .handoverCost)) ?? AutoTokens()
        // null means no turn on that route: dropped, so a route is either there with a time or not
        let times = (try? c.decodeIfPresent([String: JSONValue].self, forKey: .medianMS)) ?? [:]
        medianMS = times.compactMapValues { $0.numberValue.map { Int($0) } }
    }

    public init(
        turns: Int = 0, routes: [String: Int] = [:], reasons: [String: Int] = [:], fast: AutoTokens = AutoTokens(),
        smart: AutoTokens = AutoTokens(), handoverCost: AutoTokens = AutoTokens(), medianMS: [String: Int] = [:]
    ) {
        self.turns = turns
        self.routes = routes
        self.reasons = reasons
        self.fast = fast
        self.smart = smart
        self.handoverCost = handoverCost
        self.medianMS = medianMS
    }

    /// Messages the fast model answered alone: the smart model never saw them (what Auto saved).
    public var keptFast: Int { routes["fast"] ?? 0 }
    public var handedOver: Int { routes["handed"] ?? 0 }
    public var startedSmart: Int { routes["smart"] ?? 0 }
}

/// `auto` of GET /v1/usage.
public struct AutoUsage: Decodable, Sendable, Equatable {
    public var week: AutoPeriod
    public var month: AutoPeriod

    public init(week: AutoPeriod = AutoPeriod(), month: AutoPeriod = AutoPeriod()) {
        self.week = week
        self.month = month
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        week = (try? c.decodeIfPresent(AutoPeriod.self, forKey: .week)) ?? AutoPeriod()
        month = (try? c.decodeIfPresent(AutoPeriod.self, forKey: .month)) ?? AutoPeriod()
    }

    enum CodingKeys: String, CodingKey { case week, month }
}

/// The lines of the usage card for one period: what each part of Auto did. Counts of messages and
/// tokens, a share, and a time; nothing is turned into money (the plans are quota, not prices).
public func autoUsageLines(_ period: AutoPeriod) -> [(title: String, value: String)] {
    guard period.turns > 0 else { return [] }
    let share = Int((Double(period.keptFast) / Double(period.turns) * 100).rounded())
    var lines: [(title: String, value: String)] = [
        ("Messages", "\(period.turns)"),
        ("Answered by the fast model alone", "\(period.keptFast) · \(share)%"),
        ("Handed to the smart model", "\(period.handedOver)"),
        ("Started on the smart model", "\(period.startedSmart)"),
        ("Fast model tokens", compactNumber(period.fast.total)),
        ("Smart model tokens", compactNumber(period.smart.total)),
    ]
    if period.handoverCost.total > 0 {
        lines.append(("Spent deciding", compactNumber(period.handoverCost.total)))
    }
    for (route, title) in [("fast", "Median time, fast"), ("handed", "Median time, handed over"), ("smart", "Median time, smart")] {
        if let ms = period.medianMS[route] { lines.append((title, secondsWords(ms))) }
    }
    return lines
}

/// 850 ms as "0.9 s", 12400 ms as "12 s".
public func secondsWords(_ ms: Int) -> String {
    if ms >= 9_950 { return "\((ms + 500) / 1000) s" }
    let tenths = (ms + 50) / 100
    return "\(tenths / 10).\(tenths % 10) s"
}
