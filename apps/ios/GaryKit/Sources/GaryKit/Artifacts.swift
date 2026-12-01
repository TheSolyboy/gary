import Foundation

// Artifacts (API 15): pages, drawings, documents and scripts Gary makes for the person to look
// at and keep. The shapes are the real daemon's (gary/server/app.py `_artifacts`), and the card
// a chat draws for an `artifact` call follows apps/desktop/src/lib/transcript.ts.

/// The kinds an artifact can be.
public enum ArtifactKind: String, Sendable, CaseIterable, Equatable {
    case html, svg, markdown, code

    /// The word for a filter chip.
    public var label: String {
        switch self {
        case .html: "Pages"
        case .svg: "Drawings"
        case .markdown: "Documents"
        case .code: "Code"
        }
    }
}

/// One artifact as GET /v1/artifacts lists it (no content), and as PATCH answers it.
public struct ArtifactSummary: Decodable, Sendable, Equatable, Identifiable, Hashable {
    public var id: String
    /// The chat that made it; nil when it was made outside a chat.
    public var sessionID: String?
    public var agent: String
    public var title: String
    /// html, svg, markdown or code.
    public var kind: String
    /// The language of a code artifact ("python"); "" for the other kinds.
    public var language: String
    public var createdAt: Double
    public var updatedAt: Double
    public var pinned: Bool
    /// The newest version's number.
    public var version: Int
    /// How many versions there are.
    public var versions: Int
    /// Bytes of the newest version.
    public var size: Int
    /// A short line of what it holds.
    public var excerpt: String
    /// The first lines of the newest version (in the list only).
    public var head: String?
    /// The signed path of its content on its own (`/v1/artifacts/<id>/raw?sig=…`), which opens
    /// without the token and only for this artifact.
    public var raw: String

    enum CodingKeys: String, CodingKey {
        case id, agent, title, kind, language, pinned, version, versions, size, excerpt, head, raw
        case sessionID = "session_id"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }

    public init(
        id: String, sessionID: String? = nil, agent: String = "gary", title: String, kind: String,
        language: String = "", createdAt: Double = 0, updatedAt: Double = 0, pinned: Bool = false,
        version: Int = 1, versions: Int = 1, size: Int = 0, excerpt: String = "", head: String? = nil,
        raw: String = ""
    ) {
        self.id = id
        self.sessionID = sessionID
        self.agent = agent
        self.title = title
        self.kind = kind
        self.language = language
        self.createdAt = createdAt
        self.updatedAt = updatedAt
        self.pinned = pinned
        self.version = version
        self.versions = versions
        self.size = size
        self.excerpt = excerpt
        self.head = head
        self.raw = raw
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        sessionID = try c.decodeIfPresent(String.self, forKey: .sessionID)
        agent = try c.decodeIfPresent(String.self, forKey: .agent) ?? "gary"
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        kind = try c.decodeIfPresent(String.self, forKey: .kind) ?? "code"
        language = try c.decodeIfPresent(String.self, forKey: .language) ?? ""
        createdAt = try c.decodeIfPresent(Double.self, forKey: .createdAt) ?? 0
        updatedAt = try c.decodeIfPresent(Double.self, forKey: .updatedAt) ?? createdAt
        pinned = try c.decodeIfPresent(Bool.self, forKey: .pinned) ?? false
        version = try c.decodeIfPresent(Int.self, forKey: .version) ?? 1
        versions = try c.decodeIfPresent(Int.self, forKey: .versions) ?? version
        size = try c.decodeIfPresent(Int.self, forKey: .size) ?? 0
        excerpt = try c.decodeIfPresent(String.self, forKey: .excerpt) ?? ""
        head = try c.decodeIfPresent(String.self, forKey: .head)
        raw = try c.decodeIfPresent(String.self, forKey: .raw) ?? ""
    }

    /// The kind as the app draws it (an unknown kind is shown as code).
    public var kindValue: ArtifactKind { ArtifactKind(rawValue: kind) ?? .code }

    /// The chip for its kind: "html", "svg", "markdown", or the code's language.
    public var kindChip: String { artifactChip(kind: kind, language: language) }
}

/// One version in an artifact's history.
public struct ArtifactVersion: Decodable, Sendable, Equatable, Hashable {
    public var version: Int
    public var size: Int
    public var createdAt: Double

    enum CodingKeys: String, CodingKey {
        case version, size
        case createdAt = "created_at"
    }

    public init(version: Int, size: Int = 0, createdAt: Double = 0) {
        self.version = version
        self.size = size
        self.createdAt = createdAt
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decode(Int.self, forKey: .version)
        size = try c.decodeIfPresent(Int.self, forKey: .size) ?? 0
        createdAt = try c.decodeIfPresent(Double.self, forKey: .createdAt) ?? 0
    }
}

/// GET /v1/artifacts/{id}?version=N: the artifact, one version's content and every version.
public struct ArtifactDetail: Decodable, Sendable, Equatable {
    public var summary: ArtifactSummary
    /// The version whose content this is (`version` in the summary is always the newest).
    public var shown: Int
    public var content: String
    public var history: [ArtifactVersion]
    /// The title of the chat that made it; nil when that chat was deleted (or there was none).
    public var sessionTitle: String?

    enum CodingKeys: String, CodingKey {
        case shown, content, history
        case sessionTitle = "session_title"
    }

    public init(
        summary: ArtifactSummary, shown: Int, content: String, history: [ArtifactVersion],
        sessionTitle: String? = nil
    ) {
        self.summary = summary
        self.shown = shown
        self.content = content
        self.history = history
        self.sessionTitle = sessionTitle
    }

    public init(from decoder: any Decoder) throws {
        summary = try ArtifactSummary(from: decoder)
        let c = try decoder.container(keyedBy: CodingKeys.self)
        shown = try c.decodeIfPresent(Int.self, forKey: .shown) ?? summary.version
        content = try c.decodeIfPresent(String.self, forKey: .content) ?? ""
        history = (try? c.decodeIfPresent([ArtifactVersion].self, forKey: .history)) ?? []
        sessionTitle = try c.decodeIfPresent(String.self, forKey: .sessionTitle)
    }

    public var id: String { summary.id }

    /// The version numbers, oldest first (the history, or 1…newest for a short answer).
    public var versionNumbers: [Int] {
        let numbers = history.map(\.version).sorted()
        return numbers.isEmpty ? Array(1...max(1, summary.version)) : numbers
    }

    /// The version before and after the one shown, for the ← → buttons.
    public var previousVersion: Int? { versionNumbers.last { $0 < shown } }
    public var nextVersion: Int? { versionNumbers.first { $0 > shown } }

    /// The chat that made it is gone (its artifacts stay).
    public var chatDeleted: Bool { summary.sessionID != nil && sessionTitle == nil }

    /// A file name for sharing the shown version: the title made safe, and the kind's extension.
    public var fileName: String { artifactFileName(title: summary.title, kind: summary.kind, language: summary.language) }
}

/// The chip for a kind: html, svg, markdown, or a code artifact's language.
public func artifactChip(kind: String, language: String) -> String {
    if kind == "code" { return language.isEmpty ? "code" : language }
    return kind
}

/// gary/artifacts.py LANGUAGE_EXTENSIONS, the same table.
private let codeExtensions: [String: String] = [
    "python": "py", "javascript": "js", "typescript": "ts", "tsx": "tsx", "jsx": "jsx", "bash": "sh",
    "shell": "sh", "sh": "sh", "rust": "rs", "go": "go", "swift": "swift", "json": "json", "yaml": "yaml",
    "toml": "toml", "css": "css", "sql": "sql", "c": "c", "cpp": "cpp", "java": "java", "kotlin": "kt",
    "ruby": "rb", "php": "php", "lua": "lua",
]

/// A file name for an artifact, the rule of gary/artifacts.py `file_name`: every run of
/// characters outside A-Z a-z 0-9 . _ - becomes "-", the ends lose "-" and ".", at most 80
/// characters, then an extension for the kind (a code artifact's from its language).
public func artifactFileName(title: String, kind: String, language: String = "") -> String {
    let safe = title.replacingOccurrences(of: "[^A-Za-z0-9._-]+", with: "-", options: .regularExpression)
    let trimmed = safe.trimmingCharacters(in: CharacterSet(charactersIn: "-."))
    let stem = trimmed.isEmpty ? "artifact" : String(trimmed.prefix(80))
    let ext: String
    switch kind {
    case "html": ext = "html"
    case "svg": ext = "svg"
    case "markdown": ext = "md"
    default: ext = codeExtensions[language.lowercased()] ?? "txt"
    }
    return "\(stem).\(ext)"
}

/// Artifacts with the pinned ones first, then the newest (the order gary serve sends, kept when
/// the app changes one in place).
public func sortArtifacts(_ list: [ArtifactSummary]) -> [ArtifactSummary] {
    list.sorted { a, b in
        if a.pinned != b.pinned { return a.pinned }
        return a.updatedAt > b.updatedAt
    }
}

/// A short line of what an artifact holds (gary/artifacts.py `excerpt`, the same rules), for a
/// card made from a stored message's input.
public func artifactExcerpt(kind: String, content: String, limit: Int = 160) -> String {
    var text = content
    if kind == "html" || kind == "svg" {
        text = text.replacingOccurrences(
            of: "(?is)<(script|style|head)\\b.*?</\\1\\s*>", with: " ", options: .regularExpression)
        text = text.replacingOccurrences(of: "<[^>]+>", with: " ", options: .regularExpression)
        text = text.replacingOccurrences(of: "&nbsp;", with: " ")
    } else if kind == "markdown" {
        text = text.replacingOccurrences(
            of: "(?m)^\\s{0,3}(#{1,6}|[-*+>]|\\d+\\.)\\s+", with: "", options: .regularExpression)
        text = text.replacingOccurrences(of: "[*_`]+", with: "", options: .regularExpression)
    }
    text = text.split(whereSeparator: { $0.isWhitespace || $0.isNewline }).joined(separator: " ")
    if text.count <= limit { return text }
    let cut = String(text.prefix(limit - 1))
    return cut.trimmingCharacters(in: .whitespaces) + "…"
}

// --- the card a chat draws for an artifact call -------------------------------------------------

/// The artifact tool's name.
public let artifactTool = "artifact"

/// An `artifact` call that made or changed an artifact (create and update; list and read stay
/// tool rows): the card in the chat that opens it.
public struct ArtifactCard: Sendable, Equatable {
    public enum Status: String, Sendable, Equatable {
        /// The model is writing the call (its content streams in).
        case writing
        /// The call runs.
        case running
        case ok, error
    }

    /// The tool call.
    public var callID: String
    /// create, update, or "" while it is not known yet.
    public var action: String
    public var status: Status
    public var title: String
    public var kind: String
    public var language: String
    /// Known once it is made (an update knows it from the start).
    public var id: String?
    public var version: Int?
    public var excerpt: String?
    public var error: String?

    public init(
        callID: String, action: String = "", status: Status, title: String = "", kind: String = "",
        language: String = "", id: String? = nil, version: Int? = nil, excerpt: String? = nil,
        error: String? = nil
    ) {
        self.callID = callID
        self.action = action
        self.status = status
        self.title = title
        self.kind = kind
        self.language = language
        self.id = id
        self.version = version
        self.excerpt = excerpt
        self.error = error
    }

    /// The chip for its kind (empty while not known).
    public var kindChip: String { kind.isEmpty ? "" : artifactChip(kind: kind, language: language) }

    /// The card can open the artifact.
    public var canOpen: Bool { status == .ok && id != nil }

    /// A card from a stored call's input (a create or update).
    static func from(callID: String, input: JSONValue?) -> ArtifactCard? {
        guard let input = input?.objectValue else { return nil }
        let action = input["action"]?.stringValue ?? ""
        guard action == "create" || action == "update" else { return nil }
        let kind = input["kind"]?.stringValue ?? ""
        let content = input["content"]?.stringValue ?? ""
        return ArtifactCard(
            callID: callID, action: action, status: .running, title: input["title"]?.stringValue ?? "",
            kind: kind, language: input["language"]?.stringValue ?? "",
            id: action == "update" ? input["id"]?.stringValue : nil,
            excerpt: content.isEmpty ? nil : artifactExcerpt(kind: kind, content: content))
    }

    /// The tool's answer to a create or update ("Created artifact art-1a2b v3: \"Title\" (html, …)").
    mutating func finish(text: String, isError: Bool) {
        if isError {
            status = .error
            error = previewLine(text)
            return
        }
        status = .ok
        let pattern = #"artifact (art-[0-9a-f]+) v(\d+): "(.*)" \(([a-z]+)"#
        guard let regex = try? NSRegularExpression(pattern: pattern),
            let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
            match.numberOfRanges == 5
        else { return }
        func group(_ n: Int) -> String {
            guard let range = Range(match.range(at: n), in: text) else { return "" }
            return String(text[range])
        }
        id = group(1)
        version = Int(group(2))
        title = group(3)
        kind = group(4)
    }

    /// Facts from the call's summary while it runs ("create html: Title", "update art-1 (…)").
    mutating func learn(summary: String) {
        if summary.hasPrefix("create ") {
            action = "create"
            let rest = summary.dropFirst("create ".count)
            if let colon = rest.range(of: ": ") {
                let word = String(rest[..<colon.lowerBound])
                if !word.isEmpty, kind.isEmpty {
                    if ["html", "svg", "markdown"].contains(word) {
                        kind = word
                    } else {
                        kind = "code"
                        language = word
                    }
                }
                title = String(rest[colon.upperBound...])
            }
        } else if summary.hasPrefix("update ") {
            action = "update"
            let rest = summary.dropFirst("update ".count)
            if let word = rest.split(separator: " ").first { id = String(word) }
        }
    }

    /// What `tool_finished.artifact` says about the made artifact.
    mutating func made(_ artifact: [String: JSONValue]) {
        status = .ok
        if let value = artifact["id"]?.stringValue { id = value }
        if let value = artifact["version"]?.numberValue { version = Int(value) }
        if let value = artifact["title"]?.stringValue { title = value }
        if let value = artifact["kind"]?.stringValue { kind = value }
        if let value = artifact["language"]?.stringValue { language = value }
        if let value = artifact["action"]?.stringValue { action = value }
        if let value = artifact["excerpt"]?.stringValue { excerpt = value }
    }
}

/// An artifact to open: its id and, when a card made an older one, that version.
public struct ArtifactRef: Sendable, Hashable, Identifiable {
    public var id: String
    public var version: Int?

    public init(id: String, version: Int? = nil) {
        self.id = id
        self.version = version
    }
}

// --- the routes -----------------------------------------------------------------------------------

/// GET /v1/artifacts.
public struct ArtifactList: Decodable, Sendable, Equatable {
    public var artifacts: [ArtifactSummary]
    public var total: Int

    public init(artifacts: [ArtifactSummary], total: Int) {
        self.artifacts = artifacts
        self.total = total
    }

    enum CodingKeys: String, CodingKey { case artifacts, total }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        artifacts = try c.decodeIfPresent([ArtifactSummary].self, forKey: .artifacts) ?? []
        total = try c.decodeIfPresent(Int.self, forKey: .total) ?? artifacts.count
    }
}

extension GaryClient {
    /// Artifacts, pinned first, then the newest (API 15). `query` searches title and content.
    public func artifacts(
        query: String? = nil, kind: String? = nil, agent: String? = nil, session: String? = nil, limit: Int = 200
    ) async throws -> ArtifactList {
        var parts = ["limit=\(limit)"]
        if let query, !query.trimmingCharacters(in: .whitespaces).isEmpty {
            parts.append("q=\(percentEncode(query.trimmingCharacters(in: .whitespaces)))")
        }
        if let kind, !kind.isEmpty { parts.append("kind=\(percentEncode(kind))") }
        if let agent, !agent.isEmpty { parts.append("agent=\(percentEncode(agent))") }
        if let session, !session.isEmpty { parts.append("session=\(percentEncode(session))") }
        return try await get("/v1/artifacts?" + parts.joined(separator: "&"))
    }

    /// One artifact with a version's content (the newest when `version` is nil) and its history.
    public func artifact(_ id: String, version: Int? = nil) async throws -> ArtifactDetail {
        try await get("/v1/artifacts/\(percentEncode(id))" + (version.map { "?version=\($0)" } ?? ""))
    }

    public func renameArtifact(_ id: String, title: String) async throws -> ArtifactSummary {
        try await call("PATCH", "/v1/artifacts/\(percentEncode(id))", ["title": .string(title)])
    }

    public func pinArtifact(_ id: String, pinned: Bool) async throws -> ArtifactSummary {
        try await call("PATCH", "/v1/artifacts/\(percentEncode(id))", ["pinned": .bool(pinned)])
    }

    /// Delete an artifact for good, every version.
    public func deleteArtifact(_ id: String) async throws {
        let _: JSONValue = try await call("DELETE", "/v1/artifacts/\(percentEncode(id))")
    }

    /// The address of an artifact's content on its own: its signed `raw` path on this Gary, for
    /// a version, with `frame=1` for an svg (a page that scales the drawing to fit). Nil for an
    /// answer from a Gary that sent no `raw`.
    public func artifactURL(raw: String, version: Int? = nil, frame: Bool = false) -> URL? {
        guard raw.hasPrefix("/") else { return nil }
        var text = base.absoluteString + raw
        let join = raw.contains("?") ? "&" : "?"
        var extra: [String] = []
        if let version { extra.append("version=\(version)") }
        if frame { extra.append("frame=1") }
        if !extra.isEmpty { text += join + extra.joined(separator: "&") }
        return URL(string: text)
    }
}
