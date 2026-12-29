import Foundation

// What gary serve answers (see the top of gary/server/app.py and apps/desktop/src/lib/api.ts).
// Fields a daemon may leave out are optional, so an answer from a slightly different version
// still decodes.

public struct Connection: Codable, Sendable, Equatable {
    public var url: String
    public var token: String

    public init(url: String, token: String) {
        self.url = url
        self.token = token
    }
}

public struct Health: Decodable, Sendable, Equatable {
    public var status: String
    public var version: String
    public var api: Int?

    public init(status: String, version: String, api: Int? = nil) {
        self.status = status
        self.version = version
        self.api = api
    }
}

public struct Status: Decodable, Sendable, Equatable {
    public var version: String
    public var uptimeSeconds: Double?
    public var rssBytes: Int?
    public var model: String
    public var runningTurns: [String]
    public var skills: Int?
    public var memory: Bool?
    public var jobs: Int?
    /// How many artifacts there are (API 15; nil before).
    public var artifacts: Int?
    /// How many of the orchestrators' sessions wait on the owner (API 40; nil before).
    public var orchestratorsWaiting: Int?

    enum CodingKeys: String, CodingKey {
        case version, model, skills, memory, jobs, artifacts
        case orchestratorsWaiting = "orchestrators_waiting"
        case uptimeSeconds = "uptime_seconds"
        case rssBytes = "rss_bytes"
        case runningTurns = "running_turns"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decode(String.self, forKey: .version)
        uptimeSeconds = try c.decodeIfPresent(Double.self, forKey: .uptimeSeconds)
        rssBytes = try c.decodeIfPresent(Int.self, forKey: .rssBytes)
        model = try c.decodeIfPresent(String.self, forKey: .model) ?? ""
        runningTurns = try c.decodeIfPresent([String].self, forKey: .runningTurns) ?? []
        skills = try c.decodeIfPresent(Int.self, forKey: .skills)
        memory = try c.decodeIfPresent(Bool.self, forKey: .memory)
        jobs = try c.decodeIfPresent(Int.self, forKey: .jobs)
        artifacts = try c.decodeIfPresent(Int.self, forKey: .artifacts)
        orchestratorsWaiting = try? c.decodeIfPresent(Int.self, forKey: .orchestratorsWaiting)
    }
}

/// One of the agents in this Gary (GET /v1/agents).
public struct Agent: Decodable, Sendable, Equatable, Identifiable, Hashable {
    public var id: String
    public var name: String
    public var colour: String
    public var model: String
    public var effort: String?
    public var bank: String
    public var state: String
    public var running: Int

    public init(
        id: String, name: String, colour: String, model: String = "", effort: String? = nil,
        bank: String = "", state: String = "idle", running: Int = 0
    ) {
        self.id = id
        self.name = name
        self.colour = colour
        self.model = model
        self.effort = effort
        self.bank = bank
        self.state = state
        self.running = running
    }

    enum CodingKeys: String, CodingKey {
        case id, name, colour, model, effort, bank, state, running
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? id
        colour = try c.decodeIfPresent(String.self, forKey: .colour) ?? Agent.garyColour
        model = try c.decodeIfPresent(String.self, forKey: .model) ?? ""
        effort = try c.decodeIfPresent(String.self, forKey: .effort)
        bank = try c.decodeIfPresent(String.self, forKey: .bank) ?? ""
        state = try c.decodeIfPresent(String.self, forKey: .state) ?? "idle"
        running = try c.decodeIfPresent(Int.self, forKey: .running) ?? 0
    }

    /// Gary's own orange: Gary stays the Quiff he always was.
    public static let garyColour = "#f2902b"
    public static let gary = Agent(id: "gary", name: "Gary", colour: garyColour)

    /// The agent a session belongs to, by its `agent` (or profile); Gary when it is not known.
    public static func of(_ list: [Agent], id: String?) -> Agent {
        let key = (id == nil || id == "" || id == "default") ? "gary" : id!
        if let found = list.first(where: { $0.id == key }) { return found }
        if key == "gary" { return gary }
        return Agent(id: key, name: key, colour: garyColour)
    }
}

/// A file sent with a message, as gary serve stores it.
public struct AttachmentRef: Codable, Sendable, Equatable, Identifiable, Hashable {
    public var type: String
    public var id: String
    public var name: String
    public var mediaType: String
    public var size: Int
    public var kind: String

    public init(id: String, name: String, mediaType: String, size: Int, kind: String) {
        self.type = "attachment"
        self.id = id
        self.name = name
        self.mediaType = mediaType
        self.size = size
        self.kind = kind
    }

    enum CodingKeys: String, CodingKey {
        case type, id, name, size, kind
        case mediaType = "media_type"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        type = try c.decodeIfPresent(String.self, forKey: .type) ?? "attachment"
        id = try c.decode(String.self, forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? "file"
        mediaType = try c.decodeIfPresent(String.self, forKey: .mediaType) ?? ""
        size = try c.decodeIfPresent(Int.self, forKey: .size) ?? 0
        kind = try c.decodeIfPresent(String.self, forKey: .kind) ?? "file"
    }
}

public struct SessionSummary: Decodable, Sendable, Equatable, Identifiable, Hashable {
    public var id: String
    public var profile: String
    public var agent: String?
    public var title: String
    public var model: String
    public var cwd: String
    public var createdAt: Double
    public var updatedAt: Double
    public var effort: String?
    public var running: Bool?
    public var snippet: String?
    /// Pinned to the top of the list (API 12); nil from an older daemon.
    public var pinned: Bool?
    /// The job whose runs this chat holds (API 17); nil for an ordinary chat.
    public var job: String?
    /// Gary has answered in it, so there is an answer to fork from (API 35); nil from an older
    /// daemon.
    public var answered: Bool?
    /// Gary's main thread (API 37, docs/design/orchestrator.md); nil from an older daemon.
    public var orchestrator: Bool?
    /// Gary wrote here by himself and nobody has opened it since.
    public var unread: Bool?
    /// The turn he has not seen ended with an error (API 39).
    public var unreadError: Bool?
    /// It waits for the owner: approval, question (or secret); nil when it does not, and from a
    /// daemon below API 39.
    public var waitingOn: String?
    /// Who made it (API 38): orchestrator, owner, job or subagent.
    public var madeBy: String?
    /// Which orchestrator made it (API 40); nil for every other chat and from an older daemon.
    public var orchestratorRef: OrchestratorRef?
    /// The chat in the same list that its family of forks began with (API 42).
    public var forkOf: String?
    /// A subagent's session names its parent; a dream's or a job's has a kind.
    public var parentID: String?
    public var kind: String?

    /// A job's chat: it belongs on the Jobs page, not in the chat list.
    public var isJob: Bool { (job ?? "").isEmpty == false || isJobSession(title) }

    /// An orchestrator made it: from API 40 it is only in that one's panel, before in a group of its own.
    public var isMade: Bool { madeBy == "orchestrator" }

    public init(
        id: String, title: String, model: String = "", agent: String? = nil,
        updatedAt: Double = 0, running: Bool? = nil, pinned: Bool? = nil
    ) {
        self.id = id
        self.profile = agent ?? "default"
        self.agent = agent
        self.title = title
        self.model = model
        self.cwd = ""
        self.createdAt = updatedAt
        self.updatedAt = updatedAt
        self.effort = nil
        self.running = running
        self.snippet = nil
        self.pinned = pinned
    }

    enum CodingKeys: String, CodingKey {
        case id, profile, agent, title, model, cwd, effort, running, snippet, pinned, job, answered, kind
        case orchestrator, unread
        case unreadError = "unread_error"
        case waitingOn = "waiting_on"
        case madeBy = "made_by"
        case orchestratorRef = "orchestrator_ref"
        case forkOf = "fork_of"
        case parentID = "parent_id"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        profile = try c.decodeIfPresent(String.self, forKey: .profile) ?? "default"
        agent = try c.decodeIfPresent(String.self, forKey: .agent)
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        model = try c.decodeIfPresent(String.self, forKey: .model) ?? ""
        cwd = try c.decodeIfPresent(String.self, forKey: .cwd) ?? ""
        createdAt = try c.decodeIfPresent(Double.self, forKey: .createdAt) ?? 0
        updatedAt = try c.decodeIfPresent(Double.self, forKey: .updatedAt) ?? createdAt
        effort = try c.decodeIfPresent(String.self, forKey: .effort)
        running = try c.decodeIfPresent(Bool.self, forKey: .running)
        snippet = try c.decodeIfPresent(String.self, forKey: .snippet)
        pinned = try? c.decodeIfPresent(Bool.self, forKey: .pinned)
        job = try? c.decodeIfPresent(String.self, forKey: .job)
        answered = try? c.decodeIfPresent(Bool.self, forKey: .answered)
        orchestrator = try? c.decodeIfPresent(Bool.self, forKey: .orchestrator)
        unread = try? c.decodeIfPresent(Bool.self, forKey: .unread)
        unreadError = try? c.decodeIfPresent(Bool.self, forKey: .unreadError)
        waitingOn = try? c.decodeIfPresent(String.self, forKey: .waitingOn)
        madeBy = try? c.decodeIfPresent(String.self, forKey: .madeBy)
        orchestratorRef = try? c.decodeIfPresent(OrchestratorRef.self, forKey: .orchestratorRef)
        forkOf = try? c.decodeIfPresent(String.self, forKey: .forkOf)
        parentID = try? c.decodeIfPresent(String.self, forKey: .parentID)
        kind = try? c.decodeIfPresent(String.self, forKey: .kind)
    }

    /// The agent the session belongs to: `agent`, or its profile for an older daemon.
    public var agentID: String {
        if let agent, !agent.isEmpty { return agent }
        return profile == "" || profile == "default" ? "gary" : profile
    }
}

public struct ContentBlock: Decodable, Sendable, Equatable {
    public var type: String
    public var text: String?
    public var id: String?
    public var name: String?
    public var mediaType: String?
    public var size: Int?
    public var kind: String?
    public var summary: String?
    public var toolUseID: String?
    public var content: JSONValue?
    public var isError: Bool?
    /// A tool call's input (an artifact card is drawn from it).
    public var input: JSONValue?

    public init(
        type: String, text: String? = nil, id: String? = nil, name: String? = nil,
        mediaType: String? = nil, size: Int? = nil, kind: String? = nil, summary: String? = nil,
        toolUseID: String? = nil, content: JSONValue? = nil, isError: Bool? = nil, input: JSONValue? = nil
    ) {
        self.type = type
        self.text = text
        self.id = id
        self.name = name
        self.mediaType = mediaType
        self.size = size
        self.kind = kind
        self.summary = summary
        self.toolUseID = toolUseID
        self.content = content
        self.isError = isError
        self.input = input
    }

    enum CodingKeys: String, CodingKey {
        case type, text, id, name, size, kind, summary, content, input
        case mediaType = "media_type"
        case toolUseID = "tool_use_id"
        case isError = "is_error"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        type = try c.decodeIfPresent(String.self, forKey: .type) ?? "text"
        text = try? c.decodeIfPresent(String.self, forKey: .text)
        id = try? c.decodeIfPresent(String.self, forKey: .id)
        name = try? c.decodeIfPresent(String.self, forKey: .name)
        mediaType = try? c.decodeIfPresent(String.self, forKey: .mediaType)
        size = try? c.decodeIfPresent(Int.self, forKey: .size)
        kind = try? c.decodeIfPresent(String.self, forKey: .kind)
        summary = try? c.decodeIfPresent(String.self, forKey: .summary)
        toolUseID = try? c.decodeIfPresent(String.self, forKey: .toolUseID)
        content = try c.decodeIfPresent(JSONValue.self, forKey: .content)
        isError = try? c.decodeIfPresent(Bool.self, forKey: .isError)
        input = try? c.decodeIfPresent(JSONValue.self, forKey: .input)
    }

    /// This block as an attachment reference, when it is one.
    public var attachment: AttachmentRef? {
        guard type == "attachment", let id else { return nil }
        return AttachmentRef(
            id: id, name: name ?? "file", mediaType: mediaType ?? "", size: size ?? 0,
            kind: kind ?? "file")
    }
}

public struct StoredMessage: Decodable, Sendable, Equatable {
    public var role: String
    public var content: [ContentBlock]
    /// What the app draws besides the content (API 20), never sent to the model: `label` of a
    /// next step the owner tapped, `auto: "review"` on a review's fix message, `reviews` and
    /// `suggestions` after an answer.
    public var meta: JSONValue?

    public init(role: String, content: [ContentBlock], meta: JSONValue? = nil) {
        self.role = role
        self.content = content
        self.meta = meta
    }

    public init(role: String, text: String, meta: JSONValue? = nil) {
        self.role = role
        self.content = [ContentBlock(type: "text", text: text)]
        self.meta = meta
    }

    enum CodingKeys: String, CodingKey { case role, content, meta }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        role = try c.decode(String.self, forKey: .role)
        if let blocks = try? c.decode([ContentBlock].self, forKey: .content) {
            content = blocks
        } else {
            let text = (try? c.decode(String.self, forKey: .content)) ?? ""
            content = [ContentBlock(type: "text", text: text)]
        }
        // extras the app can draw without: a meta it cannot read is left out, not an error
        meta = try? c.decodeIfPresent(JSONValue.self, forKey: .meta)
    }
}

public struct UsageTotals: Decodable, Sendable, Equatable {
    public var inputTokens: Int
    public var outputTokens: Int
    public var cacheReadTokens: Int
    public var cacheWriteTokens: Int
    public var requests: Int
    public var totalTokens: Int

    enum CodingKeys: String, CodingKey {
        case requests
        case inputTokens = "input_tokens"
        case outputTokens = "output_tokens"
        case cacheReadTokens = "cache_read_tokens"
        case cacheWriteTokens = "cache_write_tokens"
        case totalTokens = "total_tokens"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        inputTokens = try c.decodeIfPresent(Int.self, forKey: .inputTokens) ?? 0
        outputTokens = try c.decodeIfPresent(Int.self, forKey: .outputTokens) ?? 0
        cacheReadTokens = try c.decodeIfPresent(Int.self, forKey: .cacheReadTokens) ?? 0
        cacheWriteTokens = try c.decodeIfPresent(Int.self, forKey: .cacheWriteTokens) ?? 0
        requests = try c.decodeIfPresent(Int.self, forKey: .requests) ?? 0
        totalTokens =
            try c.decodeIfPresent(Int.self, forKey: .totalTokens)
            ?? (inputTokens + outputTokens + cacheReadTokens + cacheWriteTokens)
    }
}

public struct SessionDetail: Decodable, Sendable, Equatable {
    public var summary: SessionSummary
    public var messageCount: Int
    public var contextTokens: Int?
    public var contextWindow: Int?
    public var compactAt: Int?
    public var running: Bool
    /// The session is being compacted now (API 32), whoever asked for it.
    public var compacting: Bool
    /// The daemon's own answer to "will the next message compact this chat" (API 32); nil from
    /// a daemon that does not say.
    public var compactDue: Bool?
    public var messages: [StoredMessage]
    /// The number of the first of `messages` in the chat (API 45); nil: they are all of it.
    public var messagesFrom: Int?
    /// A fork says where it came from (API 34); nil for any other chat and an older daemon.
    public var forkedFrom: ForkOrigin?
    /// Its subagents (API 8), with their states: the cards of its delegate calls.
    public var children: [ChildSession]

    public var id: String { summary.id }

    enum CodingKeys: String, CodingKey {
        case running, messages, children
        case messagesFrom = "messages_from"
        case forkedFrom = "forked_from"
        case messageCount = "message_count"
        case contextTokens = "context_tokens"
        case contextWindow = "context_window"
        case compactAt = "compact_at"
        case compacting
        case compactDue = "compact_due"
    }

    public init(from decoder: any Decoder) throws {
        summary = try SessionSummary(from: decoder)
        let c = try decoder.container(keyedBy: CodingKeys.self)
        messageCount = try c.decodeIfPresent(Int.self, forKey: .messageCount) ?? 0
        contextTokens = try c.decodeIfPresent(Int.self, forKey: .contextTokens)
        contextWindow = try c.decodeIfPresent(Int.self, forKey: .contextWindow)
        compactAt = try c.decodeIfPresent(Int.self, forKey: .compactAt)
        running = try c.decodeIfPresent(Bool.self, forKey: .running) ?? false
        compacting = try c.decodeIfPresent(Bool.self, forKey: .compacting) ?? false
        compactDue = try c.decodeIfPresent(Bool.self, forKey: .compactDue)
        messages = try c.decodeIfPresent([StoredMessage].self, forKey: .messages) ?? []
        messagesFrom = try c.decodeIfPresent(Int.self, forKey: .messagesFrom)
        forkedFrom = try c.decodeIfPresent(ForkOrigin.self, forKey: .forkedFrom)
        children = (try? c.decodeIfPresent([ChildSession].self, forKey: .children)) ?? []
    }
}

public struct ModelGroup: Decodable, Sendable, Equatable, Hashable {
    public var name: String
    public var access: String?
    public var models: [String]

    public init(name: String, access: String? = nil, models: [String]) {
        self.name = name
        self.access = access
        self.models = models
    }

    /// The models as the daemon takes them: "provider/model". GET /v1/models lists each
    /// provider's models by their own name ("claude-opus-5-5" under "claude"), but every session
    /// route refuses a model without its provider ("model must be written provider/model"). A
    /// name that already starts with this provider is kept as it is.
    public var specs: [String] {
        models.map { $0.hasPrefix(name + "/") ? $0 : "\(name)/\($0)" }
    }
}

public struct Models: Decodable, Sendable, Equatable {
    public var providers: [ModelGroup]
    public var efforts: [String]
    public var defaultEffort: String?

    enum CodingKeys: String, CodingKey {
        case providers, efforts
        case defaultEffort = "default_effort"
    }

    public init(providers: [ModelGroup] = [], efforts: [String] = [], defaultEffort: String? = nil) {
        self.providers = providers
        self.efforts = efforts
        self.defaultEffort = defaultEffort
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        providers = try c.decodeIfPresent([ModelGroup].self, forKey: .providers) ?? []
        efforts = try c.decodeIfPresent([String].self, forKey: .efforts) ?? []
        defaultEffort = try c.decodeIfPresent(String.self, forKey: .defaultEffort)
    }

    /// Every model as "provider/model", the way the session routes take them, without repeats.
    public var all: [String] {
        var seen = Set<String>()
        var out: [String] = []
        for group in providers {
            for spec in group.specs where seen.insert(spec).inserted { out.append(spec) }
        }
        return out
    }

    /// The models under the provider that runs them, for a picker: the same model can be there
    /// twice, once on a subscription and once on an API key that costs money for each answer.
    /// `selection` is listed too when no provider names it (a model taken off the list since).
    public func sections(with selection: String? = nil) -> [ModelSection] {
        var out = providers.map { ModelSection(title: $0.label, specs: $0.specs) }
        guard let selection, selection.contains("/"), !all.contains(selection) else { return out }
        let owner = providerName(of: selection)
        if let index = providers.firstIndex(where: { $0.name == owner }) {
            out[index].specs.insert(selection, at: 0)
        } else {
            out.insert(ModelSection(title: GaryKit.providerLabel(owner, access: nil), specs: [selection]), at: 0)
        }
        return out
    }

    /// Who runs a "provider/model" and how that is paid for: "Claude · Subscription". Only the
    /// provider's name when Gary has not said how.
    public func runsOn(_ spec: String) -> String {
        let owner = providerName(of: spec)
        return GaryKit.providerLabel(owner, access: providers.first { $0.name == owner }?.access)
    }
}

/// One provider's part of a model picker.
public struct ModelSection: Sendable, Equatable, Hashable {
    public var title: String
    public var specs: [String]

    public init(title: String, specs: [String]) {
        self.title = title
        self.specs = specs
    }
}

extension ModelGroup {
    /// "Claude · Subscription", "Anthropic · API key".
    public var label: String { providerLabel(name, access: access) }
}

/// The provider of a "provider/model": the part before the first slash ("" without one).
public func providerName(of spec: String) -> String {
    spec.contains("/") ? String(spec.prefix { $0 != "/" }) : ""
}

/// A provider as people read it, with how it is paid for as GET /v1/models says (`access`). An
/// access this app does not know is left out, never guessed.
public func providerLabel(_ name: String, access: String?) -> String {
    let known = ["openai": "OpenAI", "openrouter": "OpenRouter", "chatgpt": "ChatGPT", "xai": "xAI"]
    let shown = known[name] ?? (name.prefix(1).uppercased() + String(name.dropFirst()))
    let paid = ["subscription": "Subscription", "key": "API key", "none": "No API key", "missing": "Not set up"]
    guard let access, let words = paid[access] else { return shown }
    return shown.isEmpty ? words : "\(shown) · \(words)"
}

public struct MemoryState: Decodable, Sendable, Equatable {
    public var enabled: Bool
    public var count: Int?
    public var saving: Int?
    public var last: String?
    public var age: Double?
}

public struct CompactResult: Decodable, Sendable, Equatable {
    public struct Result: Decodable, Sendable, Equatable {
        public var tokensBefore: Int
        public var tokensAfter: Int
        public var summarized: Bool

        enum CodingKeys: String, CodingKey {
            case summarized
            case tokensBefore = "tokens_before"
            case tokensAfter = "tokens_after"
        }
    }

    public var result: Result?
}

/// One window of the Claude subscription, as Anthropic counts it.
public struct PlanWindow: Decodable, Sendable, Equatable, Identifiable {
    public var key: String
    public var label: String
    public var percent: Double
    public var resetsAt: String?

    public var id: String { key }

    enum CodingKeys: String, CodingKey {
        case key, label, percent
        case resetsAt = "resets_at"
    }
}

public struct Usage: Decodable, Sendable, Equatable {
    public struct Plan: Decodable, Sendable, Equatable {
        public var windows: [PlanWindow]
    }

    public struct Day: Decodable, Sendable, Equatable {
        public var day: String
        public var totalTokens: Int

        public init(day: String, totalTokens: Int) {
            self.day = day
            self.totalTokens = totalTokens
        }

        enum CodingKeys: String, CodingKey {
            case day
            case totalTokens = "total_tokens"
        }
    }

    /// Tokens of one model (`by_model` this week, `month_by_model` this month), most first.
    public struct ByModel: Decodable, Sendable, Equatable {
        public var model: String
        public var totalTokens: Int

        enum CodingKeys: String, CodingKey {
            case model
            case totalTokens = "total_tokens"
        }
    }

    public var plan: Plan?
    /// The Grok subscription's week, or month (API 43).
    public var grokPlan: Plan?
    public var week: UsageTotals?
    public var daily: [Day]
    /// This month so far (API 12; older daemons leave it out).
    public var month: UsageTotals?
    /// Every day of this month, later days empty (API 12).
    public var monthDaily: [Day]?
    public var byModel: [ByModel]
    public var monthByModel: [ByModel]?

    enum CodingKeys: String, CodingKey {
        case plan, week, daily, month
        case grokPlan = "grok_plan"
        case monthDaily = "month_daily"
        case byModel = "by_model"
        case monthByModel = "month_by_model"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        plan = try? c.decodeIfPresent(Plan.self, forKey: .plan)
        grokPlan = try? c.decodeIfPresent(Plan.self, forKey: .grokPlan)
        week = try? c.decodeIfPresent(UsageTotals.self, forKey: .week)
        daily = (try? c.decodeIfPresent([Day].self, forKey: .daily)) ?? []
        month = try? c.decodeIfPresent(UsageTotals.self, forKey: .month)
        monthDaily = try? c.decodeIfPresent([Day].self, forKey: .monthDaily)
        byModel = (try? c.decodeIfPresent([ByModel].self, forKey: .byModel)) ?? []
        monthByModel = try? c.decodeIfPresent([ByModel].self, forKey: .monthByModel)
    }
}

public struct JobRun: Decodable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var jobID: String
    public var sessionID: String?
    public var startedAt: Double
    public var finishedAt: Double?
    public var status: String
    public var output: String
    public var error: String?
    public var delivered: Bool
    /// Why nothing was delivered; with `delivered`, why it went elsewhere (API 44).
    public var note: String

    enum CodingKeys: String, CodingKey {
        case id, status, output, error, delivered, note
        case jobID = "job_id"
        case sessionID = "session_id"
        case startedAt = "started_at"
        case finishedAt = "finished_at"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        jobID = try c.decodeIfPresent(String.self, forKey: .jobID) ?? ""
        sessionID = try c.decodeIfPresent(String.self, forKey: .sessionID)
        startedAt = try c.decodeIfPresent(Double.self, forKey: .startedAt) ?? 0
        finishedAt = try c.decodeIfPresent(Double.self, forKey: .finishedAt)
        status = try c.decodeIfPresent(String.self, forKey: .status) ?? ""
        output = try c.decodeIfPresent(String.self, forKey: .output) ?? ""
        error = try c.decodeIfPresent(String.self, forKey: .error)
        delivered = (try? c.decodeIfPresent(Bool.self, forKey: .delivered)) ?? false
        note = (try? c.decodeIfPresent(String.self, forKey: .note)) ?? ""
    }

    /// The first line of what the run said, for a list.
    public var firstLine: String {
        let text = (error?.isEmpty == false ? error! : output)
        return text.split(separator: "\n").first.map { $0.trimmingCharacters(in: .whitespaces) } ?? ""
    }
}

public struct Job: Decodable, Sendable, Equatable, Identifiable {
    public var id: String
    public var name: String
    public var schedule: String
    public var prompt: String
    public var model: String?
    /// Where the job's shell starts; empty is Gary's home.
    public var cwd: String
    public var enabled: Bool
    public var nextRunAt: Double?
    public var lastRunAt: Double?
    public var lastRun: JobRun?
    /// agent, script, gate or watch (a job made on the desktop or with `gary jobs`).
    public var kind: String
    /// A script job that runs outside the sandbox.
    public var trusted: Bool
    /// Where its results go: inbox, silent, main (an orchestrator, API 37) or session (API 44).
    public var deliver: String?
    /// Which orchestrator (API 40) or session.
    public var deliverTo: JobPlace?
    /// It tells only when this is true (API 44); empty is every time.
    public var onlyIf: String
    /// How many chats its runs made (API 46; nil when Gary does not say).
    public var chats: Int?

    enum CodingKeys: String, CodingKey {
        case id, name, schedule, prompt, model, enabled, cwd, kind, trusted, deliver, chats
        case deliverTo = "deliver_to"
        case onlyIf = "only_if"
        case nextRunAt = "next_run_at"
        case lastRunAt = "last_run_at"
        case lastRun = "last_run"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? id
        schedule = try c.decodeIfPresent(String.self, forKey: .schedule) ?? ""
        prompt = try c.decodeIfPresent(String.self, forKey: .prompt) ?? ""
        model = try c.decodeIfPresent(String.self, forKey: .model)
        cwd = (try? c.decodeIfPresent(String.self, forKey: .cwd)) ?? ""
        enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled) ?? true
        nextRunAt = try c.decodeIfPresent(Double.self, forKey: .nextRunAt)
        lastRunAt = try c.decodeIfPresent(Double.self, forKey: .lastRunAt)
        lastRun = try c.decodeIfPresent(JobRun.self, forKey: .lastRun)
        kind = (try? c.decodeIfPresent(String.self, forKey: .kind)) ?? "agent"
        trusted = (try? c.decodeIfPresent(Bool.self, forKey: .trusted)) ?? false
        deliver = try? c.decodeIfPresent(String.self, forKey: .deliver)
        deliverTo = try? c.decodeIfPresent(JobPlace.self, forKey: .deliverTo)
        onlyIf = (try? c.decodeIfPresent(String.self, forKey: .onlyIf)) ?? ""
        chats = try? c.decodeIfPresent(Int.self, forKey: .chats)
    }

    /// It runs a script outside the sandbox when it runs.
    public var runsUnsandboxed: Bool { kind == "script" && trusted }
}

public struct MemoryStats: Decodable, Sendable, Equatable {
    public var bank: String
    public var total: Int
    public var kinds: [String: Int]
    public var documents: Int
    public var links: Int?

    enum CodingKeys: String, CodingKey { case bank, total, kinds, documents, links }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        bank = try c.decodeIfPresent(String.self, forKey: .bank) ?? ""
        total = try c.decodeIfPresent(Int.self, forKey: .total) ?? 0
        kinds = try c.decodeIfPresent([String: Int].self, forKey: .kinds) ?? [:]
        documents = try c.decodeIfPresent(Int.self, forKey: .documents) ?? 0
        links = try c.decodeIfPresent(Int.self, forKey: .links)
    }
}

public struct Memory: Decodable, Sendable, Equatable, Identifiable {
    public var id: String
    public var text: String
    public var factType: String?
    public var date: String?
    public var mentionedAt: String?
    public var entities: [String]
    public var context: String?
    public var state: String?

    enum CodingKeys: String, CodingKey {
        case id, text, date, entities, context, state
        case factType = "fact_type"
        case mentionedAt = "mentioned_at"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        text = try c.decodeIfPresent(String.self, forKey: .text) ?? ""
        factType = try c.decodeIfPresent(String.self, forKey: .factType)
        date = try c.decodeIfPresent(String.self, forKey: .date)
        mentionedAt = try c.decodeIfPresent(String.self, forKey: .mentionedAt)
        entities = (try? c.decodeIfPresent([String].self, forKey: .entities)) ?? []
        context = try c.decodeIfPresent(String.self, forKey: .context)
        state = try c.decodeIfPresent(String.self, forKey: .state)
    }

    public init(
        id: String, text: String, factType: String? = nil, date: String? = nil,
        mentionedAt: String? = nil, entities: [String] = [], context: String? = nil,
        state: String? = nil
    ) {
        self.id = id
        self.text = text
        self.factType = factType
        self.date = date
        self.mentionedAt = mentionedAt
        self.entities = entities
        self.context = context
        self.state = state
    }
}

public struct MemoryPage: Decodable, Sendable, Equatable {
    public var items: [Memory]
    public var total: Int
}

/// One memory bank (GET /v1/memory/banks): Gary's own, or another agent's.
public struct MemoryBank: Decodable, Sendable, Equatable, Identifiable, Hashable {
    public var bank: String
    public var agents: [String]
    public var isDefault: Bool

    public var id: String { bank }

    enum CodingKeys: String, CodingKey {
        case bank, agents
        case isDefault = "default"
    }

    public init(bank: String, agents: [String] = [], isDefault: Bool = false) {
        self.bank = bank
        self.agents = agents
        self.isDefault = isDefault
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        bank = try c.decode(String.self, forKey: .bank)
        agents = (try? c.decodeIfPresent([String].self, forKey: .agents)) ?? []
        isDefault = (try? c.decodeIfPresent(Bool.self, forKey: .isDefault)) ?? false
    }
}

/// GET /v1/memory/graph: the memories and their links. The app reads the memories (for the
/// legend and the detail sheet); the links stay in `raw`, which goes to the Memory picture as
/// it came.
public struct MemoryGraph: Sendable, Equatable {
    public var bank: String
    public var total: Int
    public var nodes: [Memory]
    public var raw: Data

    struct Head: Decodable {
        var bank: String?
        var total: Int?
        var nodes: [Memory]
    }

    struct Shape: Decodable { var shape: String? }

    /// The compact answer (API 13, `shape=compact`): one array per memory, named by `fields`.
    struct Compact: Decodable {
        var bank: String?
        var total: Int?
        var fields: [String]
        var nodes: [[JSONValue]]
    }

    public init(raw: Data) throws {
        self.raw = raw
        if (try? JSONDecoder().decode(Shape.self, from: raw))?.shape == "compact" {
            let compact = try JSONDecoder().decode(Compact.self, from: raw)
            let at = { (name: String) in compact.fields.firstIndex(of: name) ?? -1 }
            let (id, type, saved, text) = (at("id"), at("fact_type"), at("saved"), at("text"))
            let stamp = ISO8601DateFormatter()
            nodes = compact.nodes.map { row in
                let cell = { (k: Int) in k >= 0 && k < row.count ? row[k] : JSONValue.null }
                let when = cell(saved).numberValue.map { stamp.string(from: Date(timeIntervalSince1970: $0)) }
                return Memory(
                    id: cell(id).stringValue ?? "", text: cell(text).stringValue ?? "",
                    factType: cell(type).stringValue, date: when, mentionedAt: when)
            }
            bank = compact.bank ?? ""
            total = compact.total ?? nodes.count
            return
        }
        let head = try JSONDecoder().decode(Head.self, from: raw)
        bank = head.bank ?? ""
        total = head.total ?? head.nodes.count
        nodes = head.nodes
    }

    public var ids: [String] { nodes.map(\.id) }

    /// How many of each type, for the legend.
    public var kinds: [String: Int] {
        var out: [String: Int] = [:]
        for node in nodes { out[node.factType ?? "other", default: 0] += 1 }
        return out
    }
}
