import Foundation

// Orchestrators (docs/design/orchestrator.md, API 40): as many as the owner wants, one for each
// project. An orchestrator is its session: everything that works on a chat works on it with the
// same id. It has settings of its own, and sessions of its own that are in no list of chats.
// Below API 40 there is one, "Gary" (Orchestrator.swift and Crew.swift).

public let orchestratorsAPI = 40

public func hasOrchestrators(_ api: Int?) -> Bool { (api ?? 1) >= orchestratorsAPI }

/// The longest instructions an orchestrator takes.
public let instructionsLimit = 16_000
public let nameLimit = 80

public struct Orchestrator: Decodable, Sendable, Equatable, Identifiable, Hashable {
    public struct Counts: Decodable, Sendable, Equatable, Hashable {
        public var waiting: Int
        public var working: Int
        public var idle: Int
        public var resolved: Int

        public var all: Int { waiting + working + idle + resolved }

        enum CodingKeys: String, CodingKey { case waiting, working, idle, resolved }

        public init(waiting: Int = 0, working: Int = 0, idle: Int = 0, resolved: Int = 0) {
            self.waiting = waiting
            self.working = working
            self.idle = idle
            self.resolved = resolved
        }

        public init(from decoder: any Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            waiting = (try? c.decodeIfPresent(Int.self, forKey: .waiting)) ?? 0
            working = (try? c.decodeIfPresent(Int.self, forKey: .working)) ?? 0
            idle = (try? c.decodeIfPresent(Int.self, forKey: .idle)) ?? 0
            resolved = (try? c.decodeIfPresent(Int.self, forKey: .resolved)) ?? 0
        }
    }

    public var id: String
    public var name: String
    public var archived: Bool
    /// Given to it and to every new session it starts.
    public var instructions: String
    /// Where its new sessions start; nil when it is not set.
    public var folder: String?
    /// The model of its sessions; nil is Auto: it picks one for each piece of work.
    public var sessionModel: String?
    public var sessionEffort: String?
    /// What it runs on itself.
    public var model: String
    public var effort: String?
    public var counts: Counts
    public var unread: Bool
    public var unreadError: Bool
    public var running: Bool
    /// What its own chat waits for from the owner: approval, question or secret; nil when nothing.
    public var waitingOn: String?
    public var lastActivity: Double
    /// What it does now, or the first line of its last answer.
    public var status: String
    public var createdAt: Double

    enum CodingKeys: String, CodingKey {
        case id, name, archived, instructions, folder, model, effort, counts, unread, running, status
        case sessionModel = "session_model"
        case sessionEffort = "session_effort"
        case unreadError = "unread_error"
        case waitingOn = "waiting_on"
        case lastActivity = "last_activity"
        case createdAt = "created_at"
    }

    public init(id: String, name: String, archived: Bool = false, counts: Counts = Counts()) {
        self.id = id
        self.name = name
        self.archived = archived
        self.counts = counts
        instructions = ""
        model = ""
        unread = false
        unreadError = false
        running = false
        lastActivity = 0
        status = ""
        createdAt = 0
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
        archived = (try? c.decodeIfPresent(Bool.self, forKey: .archived)) ?? false
        instructions = (try? c.decodeIfPresent(String.self, forKey: .instructions)) ?? ""
        folder = try? c.decodeIfPresent(String.self, forKey: .folder)
        sessionModel = try? c.decodeIfPresent(String.self, forKey: .sessionModel)
        sessionEffort = try? c.decodeIfPresent(String.self, forKey: .sessionEffort)
        model = (try? c.decodeIfPresent(String.self, forKey: .model)) ?? ""
        effort = try? c.decodeIfPresent(String.self, forKey: .effort)
        counts = (try? c.decodeIfPresent(Counts.self, forKey: .counts)) ?? Counts()
        unread = (try? c.decodeIfPresent(Bool.self, forKey: .unread)) ?? false
        unreadError = (try? c.decodeIfPresent(Bool.self, forKey: .unreadError)) ?? false
        running = (try? c.decodeIfPresent(Bool.self, forKey: .running)) ?? false
        waitingOn = try? c.decodeIfPresent(String.self, forKey: .waitingOn)
        lastActivity = (try? c.decodeIfPresent(Double.self, forKey: .lastActivity)) ?? 0
        status = (try? c.decodeIfPresent(String.self, forKey: .status)) ?? ""
        createdAt = (try? c.decodeIfPresent(Double.self, forKey: .createdAt)) ?? 0
    }

    /// Its one mark in the list, of its own chat. How many of its sessions wait is a number of its own beside it.
    public var mark: ChatMark {
        if !(waitingOn ?? "").isEmpty { return .waiting }
        if running { return .working }
        if unread { return unreadError ? .failed : .finished }
        return .quiet
    }

    /// The row, read out: "Website, 1 waiting on you, Working".
    public var label: String { mainRowLabel(name: name, waiting: counts.waiting, mark: mark) }

    /// What is under its name in the list, when it says nothing of itself.
    public var line: String {
        if !status.isEmpty { return status }
        return counts.all == 0 ? "Nothing yet" : counts.all == 1 ? "1 session" : "\(counts.all) sessions"
    }

    /// What deleting it takes with it, asked first.
    public var deleteWords: String {
        let sessions = counts.all
        let what =
            switch sessions {
            case 0: "Its conversation is removed. It has no sessions."
            case 1: "Its conversation and its 1 session are removed."
            default: "Its conversation and its \(sessions) sessions are removed."
            }
        return what + " Files and branches they made are left alone."
    }

    /// Archiving it, asked first while something runs there.
    public var archiveWords: String {
        let runs = counts.working + counts.waiting
        let what = runs == 1 ? "1 session of it is at work and stops." : "\(runs) sessions of it are at work and stop."
        return what + " You can bring it back from the list."
    }
}

/// Which orchestrator made a session (`orchestrator_ref`).
public struct OrchestratorRef: Decodable, Sendable, Equatable, Hashable {
    public var id: String
    public var name: String

    public init(id: String, name: String) {
        self.id = id
        self.name = name
    }
}

/// Those in use and those put away, each as Gary sends them: the last active first.
public func splitArchived(_ list: [Orchestrator]) -> (open: [Orchestrator], archived: [Orchestrator]) {
    (list.filter { !$0.archived }, list.filter(\.archived))
}

// --- the form ---------------------------------------------------------------------------------------

/// What the form for a new or an existing orchestrator holds.
public struct OrchestratorDraft: Sendable, Equatable {
    public var name = ""
    public var instructions = ""
    public var folder = ""
    /// nil is Auto.
    public var sessionModel: String?
    public var sessionEffort: String?
    /// The orchestrator's own: always a real model in the form; nil only before one is known.
    public var model: String?
    public var effort: String?

    /// How long the instructions are as Gary counts them (code points, so a flag is two).
    public var length: Int { instructions.unicodeScalars.count }

    public init() {}

    public init(_ made: Orchestrator) {
        name = made.name
        instructions = made.instructions
        folder = made.folder ?? ""
        sessionModel = made.sessionModel
        sessionEffort = made.sessionEffort
        model = made.model.isEmpty ? nil : made.model
        effort = made.effort
    }

    private static func tidy(_ text: String) -> String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// Why it cannot be saved yet, in words; nil when it can. An empty name says nothing: the
    /// Save button is enough.
    public func problem(among others: [Orchestrator], editing id: String? = nil) -> String? {
        let mine = Self.tidy(name).lowercased()
        if !mine.isEmpty, others.contains(where: { $0.id != id && $0.name.lowercased() == mine }) {
            return "There is already an orchestrator with that name."
        }
        if mine.unicodeScalars.count > nameLimit { return "A name is at most \(nameLimit) characters." }
        if ["main", "inbox", "silent"].contains(mine) { return "Jobs use that word. Choose another name." }
        if length > instructionsLimit {
            return "The instructions are \(length - instructionsLimit) characters too long."
        }
        return nil
    }

    public func canSave(among others: [Orchestrator], editing id: String? = nil) -> Bool {
        !Self.tidy(name).isEmpty && problem(among: others, editing: id) == nil
    }

    /// POST /v1/orchestrators: the name and what was filled in.
    public var newFields: [String: JSONValue] {
        var fields: [String: JSONValue] = ["name": .string(Self.tidy(name))]
        if !Self.tidy(instructions).isEmpty { fields["instructions"] = .string(instructions) }
        if !Self.tidy(folder).isEmpty { fields["folder"] = .string(Self.tidy(folder)) }
        if let sessionModel { fields["session_model"] = .string(sessionModel) }
        if let sessionEffort { fields["session_effort"] = .string(sessionEffort) }
        if let model { fields["model"] = .string(model) }
        if let effort { fields["effort"] = .string(effort) }
        return fields
    }

    /// PATCH /v1/orchestrators/{id}: only what was changed; null takes a setting away.
    public func changes(from was: Orchestrator) -> [String: JSONValue] {
        let before = OrchestratorDraft(was)
        var fields: [String: JSONValue] = [:]
        if Self.tidy(name) != before.name { fields["name"] = .string(Self.tidy(name)) }
        if instructions != before.instructions { fields["instructions"] = .string(instructions) }
        if Self.tidy(folder) != before.folder {
            fields["folder"] = Self.tidy(folder).isEmpty ? .null : .string(Self.tidy(folder))
        }
        if sessionModel != before.sessionModel { fields["session_model"] = sessionModel.map { .string($0) } ?? .null }
        if sessionEffort != before.sessionEffort { fields["session_effort"] = sessionEffort.map { .string($0) } ?? .null }
        if model != before.model { fields["model"] = model.map { .string($0) } ?? .null }
        if effort != before.effort { fields["effort"] = effort.map { .string($0) } ?? .null }
        return fields
    }
}

// --- where Home's message goes ----------------------------------------------------------------------

/// Home's choice of where a message goes, kept on this device: an orchestrator's id, or nothing
/// for a new chat (which it starts as).
public struct HomeTarget {
    public static let key = "gary.home.target"

    private let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    public var id: String? { defaults.string(forKey: HomeTarget.key) }

    public func save(_ id: String?) {
        if let id {
            defaults.set(id, forKey: HomeTarget.key)
        } else {
            defaults.removeObject(forKey: HomeTarget.key)
        }
    }
}

/// The orchestrator Home writes to, or nil for a new chat: also when the chosen one is archived
/// or gone.
public func homeTarget(_ id: String?, among list: [Orchestrator]) -> Orchestrator? {
    list.first { $0.id == id && !$0.archived }
}

// --- the routes --------------------------------------------------------------------------------------

extension GaryClient {
    private func path(_ id: String) -> String { "/v1/orchestrators/\(percentEncode(id))" }

    /// The last active first; empty when they are switched off.
    public func orchestrators(archived: Bool = false) async throws -> [Orchestrator] {
        struct Answer: Decodable { var orchestrators: [Orchestrator] }
        return try await get("/v1/orchestrators" + (archived ? "?archived=1" : ""), as: Answer.self).orchestrators
    }

    public func orchestrator(_ id: String) async throws -> Orchestrator {
        try await get(path(id))
    }

    public func createOrchestrator(_ draft: OrchestratorDraft) async throws -> Orchestrator {
        try await call("POST", "/v1/orchestrators", draft.newFields)
    }

    public func changeOrchestrator(_ id: String, _ fields: [String: JSONValue]) async throws -> Orchestrator {
        try await call("PATCH", path(id), fields)
    }

    /// It and its sessions; answers how many went with it.
    @discardableResult
    public func deleteOrchestrator(_ id: String) async throws -> Int {
        let answer: JSONValue = try await call("DELETE", path(id))
        return Int(answer["sessions"]?.numberValue ?? 0)
    }

    /// One orchestrator's sessions by state, and what they made.
    public func orchestratorSessions(_ id: String) async throws -> CrewPanel {
        let answer: JSONValue = try await get(path(id) + "/sessions")
        return CrewPanel(answer.objectValue ?? [:]) ?? CrewPanel()
    }

    /// Resolve or reopen a session an orchestrator made.
    public func resolve(_ session: String, _ resolved: Bool) async throws {
        let _: JSONValue = try await call(
            "POST", "/v1/sessions/\(percentEncode(session))/resolve", ["resolved": .bool(resolved)])
    }
}
