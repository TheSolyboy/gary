import Foundation

// Where a job sends its answer (docs/design/orchestrator.md, "Jobs"): the Inbox, an orchestrator, a
// session (API 44) or nowhere, and whether it tells every time.

public let jobSessionsAPI = 44

/// The orchestrator or session a job delivers to (`deliver_to`).
public struct JobPlace: Decodable, Sendable, Equatable, Hashable {
    public var id: String
    public var name: String
    /// A session that was deleted: results go to `orchestrator`, or the Inbox without one.
    public var gone: Bool
    public var orchestrator: OrchestratorRef?

    enum CodingKeys: String, CodingKey { case id, name, gone, orchestrator }

    public init(id: String, name: String, gone: Bool = false, orchestrator: OrchestratorRef? = nil) {
        self.id = id
        self.name = name
        self.gone = gone
        self.orchestrator = orchestrator
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        gone = (try? c.decodeIfPresent(Bool.self, forKey: .gone)) ?? false
        orchestrator = try? c.decodeIfPresent(OrchestratorRef.self, forKey: .orchestrator)
    }
}

/// GET /v1/jobs?targets=1: what a job can deliver to besides the Inbox.
public struct JobTargets: Decodable, Sendable, Equatable {
    public var orchestrators: [JobPlace]
    public var sessions: [JobPlace]

    public init(orchestrators: [JobPlace] = [], sessions: [JobPlace] = []) {
        self.orchestrators = orchestrators
        self.sessions = sessions
    }
}

/// One place in the picker: `value` is "inbox", "silent", "main:<id>" or "session:<id>".
public struct JobPlaceChoice: Sendable, Equatable {
    public var value: String
    public var label: String

    public init(value: String, label: String) {
        self.value = value
        self.label = label
    }
}

/// What the picker holds for this job now.
public func jobPlaceValue(_ deliver: String?, to: JobPlace?) -> String {
    guard let deliver, let to, deliver == "main" || deliver == "session" else {
        return deliver == "silent" ? "silent" : "inbox"
    }
    return "\(deliver):\(to.id)"
}

/// The places to choose from. Where the job delivers now stays one of them, also when that was
/// deleted, resolved or archived.
public func jobPlaceChoices(_ targets: JobTargets, now deliver: String? = nil, to: JobPlace? = nil) -> [JobPlaceChoice] {
    var list = [JobPlaceChoice(value: "inbox", label: "The Inbox")]
    list += targets.orchestrators.map { JobPlaceChoice(value: "main:\($0.id)", label: $0.name) }
    list += targets.sessions.map { place in
        let whose = place.orchestrator.map { " (\($0.name))" } ?? ""
        return JobPlaceChoice(value: "session:\(place.id)", label: "Session: \(place.name)\(whose)")
    }
    let now = jobPlaceValue(deliver, to: to)
    if let to, !list.contains(where: { $0.value == now }), now.contains(":") {
        list.append(JobPlaceChoice(value: now, label: deliver == "main" ? to.name : "Session: " + deliveryShort(deliver, to: to)))
    }
    return list + [JobPlaceChoice(value: "silent", label: "Nowhere")]
}

/// The fields a job is saved with for a value of the picker and the condition.
public func jobPlaceFields(_ value: String, onlyIf: String) -> [String: JSONValue] {
    let parts = value.split(separator: ":", maxSplits: 1).map(String.init)
    var fields: [String: JSONValue] = [
        "deliver": .string(parts.first ?? "inbox"),
        "only_if": .string(onlyIf.trimmingCharacters(in: .whitespacesAndNewlines)),
    ]
    if parts.count == 2 { fields["deliver_to"] = .string(parts[1]) }
    return fields
}
