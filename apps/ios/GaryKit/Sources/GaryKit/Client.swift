import Foundation

/// What went wrong talking to Gary, in words the app can show as they are.
public struct ApiError: Error, Sendable, Equatable, LocalizedError {
    public enum Kind: String, Sendable {
        case down, unauthorized, version, http, aborted, badURL, badAnswer
    }

    public var kind: Kind
    public var message: String
    public var status: Int?

    public init(_ kind: Kind, _ message: String, status: Int? = nil) {
        self.kind = kind
        self.message = message
        self.status = status
    }

    public var errorDescription: String? { message }

    /// Any error as an ApiError: cancellation is `aborted`, a network failure is `down`.
    public static func wrap(_ error: any Error, base: String = "the server") -> ApiError {
        if let error = error as? ApiError { return error }
        if error is CancellationError { return ApiError(.aborted, "Stopped.") }
        if let error = error as? URLError {
            switch error.code {
            case .cancelled: return ApiError(.aborted, "Stopped.")
            case .timedOut: return ApiError(.down, "Gary did not answer at \(base) in time.")
            case .appTransportSecurityRequiresSecureConnection:
                return ApiError(.badURL, "iOS only allows https:// for an address outside your network.")
            default: return ApiError(.down, "Gary does not answer at \(base).")
            }
        }
        if error is DecodingError {
            return ApiError(.badAnswer, "Gary answered something this app cannot read.")
        }
        return ApiError(.down, "Gary does not answer at \(base).")
    }
}

/// The oldest API level this app works with: agents, attachments and effort on a new session
/// all arrived in level 6.
public let minimumAPI = 6

/// Turn what someone typed into the base URL of a Gary. No scheme means https, except for an
/// address on the local network, which gets http (as gary serve speaks it there).
public func normalizeURL(_ raw: String) throws -> URL {
    var text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    if text.isEmpty { throw ApiError(.badURL, "Enter the server address.") }
    if text.range(of: "^[a-zA-Z][a-zA-Z0-9+.-]*://", options: .regularExpression) == nil {
        text = (isLocalAddress(text) ? "http://" : "https://") + text
    }
    guard var parts = URLComponents(string: text), let scheme = parts.scheme?.lowercased(),
        let host = parts.host, !host.isEmpty
    else {
        throw ApiError(.badURL, "\"\(raw)\" is not an address.")
    }
    guard scheme == "http" || scheme == "https" else {
        throw ApiError(.badURL, "The address must start with http:// or https://.")
    }
    parts.scheme = scheme
    parts.query = nil
    parts.fragment = nil
    while parts.path.hasSuffix("/") { parts.path.removeLast() }
    guard let url = parts.url else { throw ApiError(.badURL, "\"\(raw)\" is not an address.") }
    return url
}

func isLocalAddress(_ text: String) -> Bool {
    let host = text.split(separator: "/").first.map(String.init) ?? text
    let name = host.split(separator: ":").first.map { $0.lowercased() } ?? host.lowercased()
    if name == "localhost" || name.hasSuffix(".local") || name.hasSuffix(".lan") { return true }
    let octets = name.split(separator: ".").compactMap { Int($0) }
    guard octets.count == 4, name.split(separator: ".").count == 4 else { return false }
    return octets[0] == 10 || octets[0] == 127 || (octets[0] == 192 && octets[1] == 168)
        || (octets[0] == 172 && (16...31).contains(octets[1]))
        || (octets[0] == 100 && (64...127).contains(octets[1]))
}

/// Part of a streamed answer: its status code first, then its bytes.
public enum StreamPart: Sendable, Equatable {
    case head(Int)
    case bytes([UInt8])
}

/// How requests reach the network. Tests give the client a fake one.
public protocol Transport: Sendable {
    func data(for request: URLRequest) async throws -> (Data, Int)
    func stream(for request: URLRequest) -> AsyncThrowingStream<StreamPart, any Error>
}

public struct URLSessionTransport: Transport {
    public let session: URLSession

    public init(session: URLSession = .shared) {
        self.session = session
    }

    /// A session for the app: no cache, and a long wait between bytes, because the server says
    /// something (a keep-alive) at least every few seconds while a turn runs.
    public static func standard() -> URLSessionTransport {
        let config = URLSessionConfiguration.default
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.urlCache = nil
        config.timeoutIntervalForRequest = 90
        config.waitsForConnectivity = false
        return URLSessionTransport(session: URLSession(configuration: config))
    }

    public func data(for request: URLRequest) async throws -> (Data, Int) {
        let (data, response) = try await session.data(for: request)
        return (data, (response as? HTTPURLResponse)?.statusCode ?? 0)
    }

    public func stream(for request: URLRequest) -> AsyncThrowingStream<StreamPart, any Error> {
        let session = self.session
        return AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let (bytes, response) = try await session.bytes(for: request)
                    continuation.yield(.head((response as? HTTPURLResponse)?.statusCode ?? 0))
                    var chunk: [UInt8] = []
                    chunk.reserveCapacity(2048)
                    for try await byte in bytes {
                        chunk.append(byte)
                        // hand over every line as it ends, so text shows while it streams
                        if byte == 0x0A || chunk.count >= 16_384 {
                            continuation.yield(.bytes(chunk))
                            chunk.removeAll(keepingCapacity: true)
                        }
                    }
                    if !chunk.isEmpty { continuation.yield(.bytes(chunk)) }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}

/// Downloads of sent files (a video can be 200 MB): straight to disk, no cache, and up to half
/// an hour for the whole file.
private let attachmentDownloads: URLSession = {
    let config = URLSessionConfiguration.default
    config.requestCachePolicy = .reloadIgnoringLocalCacheData
    config.urlCache = nil
    config.timeoutIntervalForRequest = 90
    config.timeoutIntervalForResource = 30 * 60
    config.waitsForConnectivity = false
    return URLSession(configuration: config)
}()

/// The client for `gary serve`. Everything the app shows comes from these routes.
public final class GaryClient: Sendable {
    public let base: URL
    public let token: String
    private let transport: any Transport
    private let baseText: String

    public init(connection: Connection, transport: any Transport = URLSessionTransport.standard())
        throws
    {
        self.base = try normalizeURL(connection.url)
        self.token = connection.token.trimmingCharacters(in: .whitespacesAndNewlines)
        self.transport = transport
        self.baseText = base.absoluteString
    }

    public var connection: Connection { Connection(url: baseText, token: token) }

    // --- plumbing --------------------------------------------------------------------------

    func makeRequest(
        _ method: String, _ path: String, body: Data? = nil, contentType: String? = nil,
        headers: [String: String] = [:], auth: Bool = true
    ) throws -> URLRequest {
        guard let url = URL(string: baseText + path) else {
            throw ApiError(.badURL, "\"\(baseText + path)\" is not an address.")
        }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.cachePolicy = .reloadIgnoringLocalCacheData
        if auth, !token.isEmpty {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        if let contentType { request.setValue(contentType, forHTTPHeaderField: "Content-Type") }
        for (name, value) in headers { request.setValue(value, forHTTPHeaderField: name) }
        request.httpBody = body
        return request
    }

    static func failure(status: Int, body: Data, method: String, path: String) -> ApiError {
        if status == 401 { return ApiError(.unauthorized, "The token is wrong.", status: 401) }
        if let object = try? JSONDecoder().decode(JSONValue.self, from: body),
            let message = object["error"]?.stringValue, !message.isEmpty
        {
            return ApiError(.http, message, status: status)
        }
        return ApiError(.http, "\(method) \(path) answered \(status).", status: status)
    }

    /// Send a request and return the body of a good answer.
    public func send(
        _ method: String, _ path: String, body: Data? = nil, contentType: String? = nil,
        headers: [String: String] = [:], auth: Bool = true
    ) async throws -> Data {
        let request = try makeRequest(
            method, path, body: body, contentType: contentType, headers: headers, auth: auth)
        let data: Data
        let status: Int
        do {
            (data, status) = try await transport.data(for: request)
        } catch {
            throw ApiError.wrap(error, base: baseText)
        }
        guard (200..<300).contains(status) else {
            throw GaryClient.failure(status: status, body: data, method: method, path: path)
        }
        return data
    }

    func decode<T: Decodable>(_ type: T.Type, _ data: Data) throws -> T {
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw ApiError(.badAnswer, "Gary answered something this app cannot read.")
        }
    }

    public func get<T: Decodable>(_ path: String, as type: T.Type = T.self) async throws -> T {
        try decode(T.self, try await send("GET", path))
    }

    public func call<T: Decodable>(
        _ method: String, _ path: String, _ body: [String: JSONValue]? = nil,
        as type: T.Type = T.self
    ) async throws -> T {
        let data = try body.map { try JSONEncoder().encode(JSONValue.object($0)) }
        let answer = try await send(
            method, path, body: data, contentType: data == nil ? nil : "application/json")
        if answer.isEmpty {
            if let empty = EmptyAnswer() as? T { return empty }
            if let null = JSONValue.null as? T { return null }
        }
        return try decode(T.self, answer)
    }

    // --- the routes ------------------------------------------------------------------------

    /// Is a Gary there, and does it speak an API level this app knows? Needs no token.
    public func health() async throws -> Health {
        let data = try await send("GET", "/v1/health", auth: false)
        guard let health = try? JSONDecoder().decode(Health.self, from: data), health.status == "ok"
        else {
            throw ApiError(.down, "Something answers at \(baseText), but it is not Gary.")
        }
        if (health.api ?? 1) < minimumAPI {
            throw ApiError(
                .version,
                "Gary \(health.version) is too old for this app. Update Gary and restart gary serve.")
        }
        return health
    }

    /// The whole connection check: the server, its version, then the token.
    public func check() async throws -> (Health, Status) {
        let health = try await health()
        let status = try await status()
        return (health, status)
    }

    public func status() async throws -> Status { try await get("/v1/status") }

    /// `families` (API 42): also the forks of the chats listed, and what the forks listed came from.
    public func sessions(limit: Int = 30, query: String? = nil, families: Bool = false) async throws -> [SessionSummary] {
        var path = "/v1/sessions?limit=\(limit)"
        if let query, !query.trimmingCharacters(in: .whitespaces).isEmpty {
            path += "&q=" + percentEncode(query.trimmingCharacters(in: .whitespaces))
        } else if families {
            path += "&families=1"
        }
        struct Answer: Decodable { var sessions: [SessionSummary] }
        return try await get(path, as: Answer.self).sessions
    }

    public func session(_ id: String, messages: Bool = false) async throws -> SessionDetail {
        try await get("/v1/sessions/\(percentEncode(id))\(messages ? "?messages=1" : "")")
    }

    /// A session with its newest messages: `last` or a few more, long tool results cut (API 45). An
    /// older Gary does not know of it and sends them all.
    public func session(_ id: String, last: Int) async throws -> SessionDetail {
        try await get("/v1/sessions/\(percentEncode(id))?messages=1&last=\(last)&brief=1")
    }

    /// The messages before number `before`, the same way (API 45).
    public func messages(_ id: String, before: Int, last: Int) async throws -> MessagePage {
        try await get("/v1/sessions/\(percentEncode(id))/messages?before=\(before)&last=\(last)&brief=1")
    }

    public func agents() async throws -> [Agent] {
        struct Answer: Decodable { var agents: [Agent] }
        return try await get("/v1/agents", as: Answer.self).agents
    }

    public func createSession(model: String? = nil, effort: String? = nil, agent: String? = nil)
        async throws -> SessionDetail
    {
        var body: [String: JSONValue] = [:]
        if let model, !model.isEmpty { body["model"] = .string(model) }
        if let effort, !effort.isEmpty { body["effort"] = .string(effort) }
        if let agent, agent != "gary" { body["agent"] = .string(agent) }
        return try await call("POST", "/v1/sessions", body)
    }

    public func setModel(_ id: String, model: String) async throws -> SessionDetail {
        try await call("POST", "/v1/sessions/\(percentEncode(id))/model", ["model": .string(model)])
    }

    public func setEffort(_ id: String, effort: String?) async throws -> SessionDetail {
        try await call(
            "POST", "/v1/sessions/\(percentEncode(id))/effort", ["effort": effort.map(JSONValue.string) ?? .null])
    }

    public func models() async throws -> Models { try await get("/v1/models") }

    @discardableResult
    public func interrupt(_ id: String) async throws -> Bool {
        let answer: JSONValue = try await call("POST", "/v1/sessions/\(percentEncode(id))/interrupt")
        return answer["interrupted"]?.boolValue ?? false
    }

    public func compact(_ id: String) async throws -> CompactResult {
        try await call("POST", "/v1/sessions/\(percentEncode(id))/compact")
    }

    public func answer(session: String, approval: String, approved: Bool) async throws {
        let _: JSONValue = try await call(
            "POST", "/v1/sessions/\(percentEncode(session))/approvals/\(percentEncode(approval))",
            ["approved": .bool(approved)])
    }

    /// The answer to a clarify question; nil leaves the choice to the model.
    public func answer(session: String, question: String, answer: String?) async throws {
        let _: JSONValue = try await call(
            "POST", "/v1/sessions/\(percentEncode(session))/questions/\(percentEncode(question))",
            ["answer": answer.map { .string($0) } ?? .null])
    }

    /// The session's background processes, running and ended.
    public func processes(_ session: String) async throws -> [BackgroundProcess] {
        let list: ProcessList = try await get("/v1/sessions/\(percentEncode(session))/processes")
        return list.processes
    }

    public func killProcess(session: String, process: String) async throws {
        let _: JSONValue = try await call(
            "POST", "/v1/sessions/\(percentEncode(session))/processes/\(percentEncode(process))/kill")
    }

    public func memoryState(_ session: String) async throws -> MemoryState {
        try await get("/v1/sessions/\(percentEncode(session))/memory")
    }

    public func memoryStats(bank: String? = nil) async throws -> MemoryStats {
        try await get("/v1/memory/stats" + bankQuery(bank, "?"))
    }

    public func memories(
        query: String? = nil, type: String? = nil, limit: Int = 40, offset: Int = 0, bank: String? = nil
    ) async throws -> MemoryPage {
        var parts = ["limit=\(limit)"]
        if offset > 0 { parts.append("offset=\(offset)") }
        if let type, !type.isEmpty { parts.append("type=\(percentEncode(type))") }
        if let query, !query.trimmingCharacters(in: .whitespaces).isEmpty {
            parts.append("q=\(percentEncode(query.trimmingCharacters(in: .whitespaces)))")
        }
        return try await get("/v1/memory/memories?" + parts.joined(separator: "&") + bankQuery(bank, "&"))
    }

    public func memory(_ id: String, bank: String? = nil) async throws -> Memory {
        try await get("/v1/memory/memories/\(percentEncode(id))" + bankQuery(bank, "?"))
    }

    /// The banks there are (Gary's own and other agents'); an unknown bank is a 404 on every
    /// memory route, so pickers only offer these.
    public func memoryBanks() async throws -> [MemoryBank] {
        struct Answer: Decodable { var banks: [MemoryBank] }
        return try await get("/v1/memory/banks", as: Answer.self).banks
    }

    /// The memories and their links, as the desktop's Memory page and Home ask for them.
    /// `links: false` for a search, which only needs the ids.
    public func memoryGraph(limit: Int = 150, bank: String? = nil, query: String? = nil, links: Bool = true)
        async throws -> MemoryGraph
    {
        var parts = ["limit=\(limit)"]
        if let query, !query.trimmingCharacters(in: .whitespaces).isEmpty {
            parts.append("q=\(percentEncode(query.trimmingCharacters(in: .whitespaces)))")
        }
        if !links { parts.append("links=0") }
        let data = try await send("GET", "/v1/memory/graph?" + parts.joined(separator: "&") + bankQuery(bank, "&"))
        do {
            return try MemoryGraph(raw: data)
        } catch {
            throw ApiError(.badAnswer, "Gary answered something this app cannot read.")
        }
    }

    /// Every memory of the bank in the compact shape (API 13), sent with If-None-Match for the
    /// answer this phone kept (`kept`, its bytes as Gary sent them). Nil when Gary says the kept
    /// one is still current (304).
    public func memoryGraphAll(bank: String? = nil, kept: Data? = nil) async throws -> MemoryGraph? {
        var headers: [String: String] = [:]
        if let kept { headers["If-None-Match"] = GraphStore.etag(of: kept) }
        let data: Data
        do {
            data = try await send(
                "GET", "/v1/memory/graph?limit=all&shape=compact" + bankQuery(bank, "&"), headers: headers)
        } catch let error as ApiError where error.status == 304 {
            return nil
        }
        do {
            return try MemoryGraph(raw: data)
        } catch {
            throw ApiError(.badAnswer, "Gary answered something this app cannot read.")
        }
    }

    /// Pin a session to the top of every list, or unpin it (API 12).
    public func pinSession(_ id: String, pinned: Bool) async throws -> SessionDetail {
        try await call("POST", "/v1/sessions/\(percentEncode(id))/pin", ["pinned": .bool(pinned)])
    }

    /// Fork a session from the answer at index `message` of its messages, or from its last answer
    /// (API 34): a new chat with a copy of it up to there.
    public func forkSession(_ id: String, message: Int? = nil) async throws -> SessionDetail {
        var body: [String: JSONValue] = [:]
        if let message { body["message"] = .number(Double(message)) }
        return try await call("POST", "/v1/sessions/\(percentEncode(id))/fork", body)
    }

    /// Rename a session (API 21).
    public func renameSession(_ id: String, title: String) async throws -> SessionDetail {
        try await call("POST", "/v1/sessions/\(percentEncode(id))/title", ["title": .string(title)])
    }

    /// Delete a session; refused (409) while a turn runs in it.
    public func deleteSession(_ id: String) async throws {
        let _: JSONValue = try await call("DELETE", "/v1/sessions/\(percentEncode(id))")
    }

    public func usage(days: Int = 7) async throws -> Usage { try await get("/v1/usage?days=\(days)") }

    public func jobs() async throws -> [Job] {
        struct Answer: Decodable { var jobs: [Job] }
        return try await get("/v1/jobs", as: Answer.self).jobs
    }

    public func jobRuns(_ id: String) async throws -> [JobRun] {
        struct Answer: Decodable { var runs: [JobRun] }
        return try await get("/v1/jobs/\(percentEncode(id))/runs", as: Answer.self).runs
    }

    public func runJob(_ id: String) async throws {
        let _: JSONValue = try await call("POST", "/v1/jobs/\(percentEncode(id))/run")
    }

    public func setJobEnabled(_ id: String, enabled: Bool) async throws -> Job {
        try await call("PATCH", "/v1/jobs/\(percentEncode(id))", ["enabled": .bool(enabled)])
    }

    /// The orchestrators and sessions a job can deliver to (API 44).
    public func jobTargets() async throws -> JobTargets {
        struct Answer: Decodable { var targets: JobTargets }
        return try await get("/v1/jobs?targets=1", as: Answer.self).targets
    }

    /// A new job (API: POST /v1/jobs). `model` nil runs it on the default model. `place`: where it
    /// sends its answer (`jobPlaceFields`).
    public func createJob(
        name: String, schedule: String, prompt: String, model: String?, cwd: String, place: [String: JSONValue] = [:]
    ) async throws -> Job {
        let body = jobBody(name: name, schedule: schedule, prompt: prompt, model: model, cwd: cwd)
        return try await call("POST", "/v1/jobs", body.merging(place) { $1 })
    }

    public func updateJob(
        _ id: String, name: String, schedule: String, prompt: String, model: String?, cwd: String,
        place: [String: JSONValue] = [:]
    ) async throws -> Job {
        try await call(
            "PATCH", "/v1/jobs/\(percentEncode(id))",
            jobBody(name: name, schedule: schedule, prompt: prompt, model: model, cwd: cwd).merging(place) { $1 })
    }

    /// `chats` (API 46): every chat its runs made goes too.
    public func deleteJob(_ id: String, chats: Bool = false) async throws {
        let _: JSONValue = try await call("DELETE", "/v1/jobs/\(percentEncode(id))" + (chats ? "?chats=1" : ""))
    }

    /// Job chats that are in no other list, and how many there are (API 46).
    public func jobChats(limit: Int = 200) async throws -> LeftJobChats {
        try await get("/v1/job-chats?limit=\(limit)", as: LeftJobChats.self)
    }

    private func jobBody(name: String, schedule: String, prompt: String, model: String?, cwd: String)
        -> [String: JSONValue]
    {
        [
            "name": .string(name), "schedule": .string(schedule), "prompt": .string(prompt),
            "model": model.map { .string($0) } ?? .null, "cwd": .string(cwd),
        ]
    }

    // skills and learning (the side bar's Skills and Learning pages)

    public func skills() async throws -> SkillList { try await get("/v1/skills") }

    public func skill(_ name: String) async throws -> SkillDetail {
        try await get("/v1/skills/\(percentEncode(name))")
    }

    public func learning(agent: String? = nil) async throws -> LearningState {
        try await get("/v1/learning" + (agent.map { "?agent=\(percentEncode($0))" } ?? ""))
    }

    /// Older log entries than `before` (an entry id), newest first.
    public func learningLog(agent: String, before: Int, limit: Int = 50) async throws -> [LogEntry] {
        struct Answer: Decodable { var log: [LogEntry] }
        return try await get(
            "/v1/learning/log?agent=\(percentEncode(agent))&before=\(before)&limit=\(limit)", as: Answer.self
        ).log
    }

    /// The person's own change to a lesson: new text, or status active / retired.
    public func changeLesson(_ id: Int, text: String? = nil, status: String? = nil) async throws -> LearningState {
        var body: [String: JSONValue] = [:]
        if let text { body["text"] = .string(text) }
        if let status { body["status"] = .string(status) }
        return try await call("PATCH", "/v1/learning/lessons/\(id)", body)
    }

    public func undoEntry(_ id: Int) async throws -> LearningState {
        try await call("POST", "/v1/learning/log/\(id)/undo")
    }

    public func dreamNow(agent: String) async throws -> LearningState {
        try await call("POST", "/v1/learning/dream", ["agent": .string(agent)])
    }

    // memory, edited by the person

    public func editMemory(_ id: String, text: String, bank: String? = nil) async throws -> Memory {
        try await call("PATCH", "/v1/memory/memories/\(percentEncode(id))\(bankQuery(bank, "?"))", ["text": .string(text)])
    }

    public func deleteMemory(_ id: String, bank: String? = nil) async throws {
        let _: JSONValue = try await call("DELETE", "/v1/memory/memories/\(percentEncode(id))\(bankQuery(bank, "?"))")
    }

    // settings

    public func config() async throws -> ConfigState { try await get("/v1/config") }

    /// Set a secret in gary serve's .env (a value), or remove it (nil). Gary never sends one back.
    public func setSecret(_ name: String, value: String?) async throws -> ConfigState {
        if let value {
            return try await call("PUT", "/v1/config/secrets/\(percentEncode(name))", ["value": .string(value)])
        }
        return try await call("DELETE", "/v1/config/secrets/\(percentEncode(name))")
    }

    /// Telegram and Discord as they are now (connected, bot name, last error).
    public func channels() async throws -> [ConfigState.Channel] {
        struct Answer: Decodable { var channels: [ConfigState.Channel] }
        return try await get("/v1/channels", as: Answer.self).channels
    }

    /// Send a test message to the first allowed user; answers who got it.
    public func testChannel(_ name: String) async throws -> String {
        let answer: JSONValue = try await call("POST", "/v1/channels/\(percentEncode(name))/test")
        return answer["sent_to"]?.text ?? ""
    }

    public func changeConfig(_ changes: [String: JSONValue]) async throws -> ConfigState {
        try await call("PATCH", "/v1/config", changes)
    }

    // themes (API 24, docs/themes.md)

    /// The installed themes and the one Gary wears.
    public func themes() async throws -> ThemeList { try await get("/v1/themes") }

    /// Make an installed theme the active one; answers the list as it is then.
    public func useTheme(_ id: String) async throws -> ThemeList {
        try await themeCall("PUT", "/v1/themes/active", ["id": .string(id)])
    }

    /// Install (or update) a theme from GitHub; Gary checks it itself. A theme that fails the
    /// checks throws a ThemeProblem with the checker's list.
    public func installTheme(_ id: String, sha: String? = nil) async throws -> ThemeEntry {
        var body: [String: JSONValue] = ["id": .string(id)]
        if let sha, !sha.isEmpty { body["sha"] = .string(sha) }
        struct Answer: Decodable { var theme: ThemeEntry }
        let answer: Answer = try await themeCall("POST", "/v1/themes/install", body)
        return answer.theme
    }

    /// A file of an installed theme (API 27) by the name its JSON lists: its stylesheet or one of
    /// its pictures, the bytes as Gary sent them. Nothing is ever fetched from GitHub by the phone.
    public func themeFile(_ id: String, name: String) async throws -> Data {
        try await send("GET", "/v1/themes/asset?id=\(percentEncode(id))&name=\(percentEncode(name))")
    }

    /// A theme's background picture, checked: the picture its first bytes say (PNG, JPEG or WebP)
    /// and no larger than a theme may carry, or a ThemeProblem.
    public func themePicture(_ id: String, name: String) async throws -> Data {
        let data = try await themeFile(id, name: name)
        guard themePictureType(data) != nil else {
            throw ThemeProblem("\(name) is not the picture the theme says.")
        }
        return data
    }

    /// Remove a marketplace or file theme (the active one makes Gary's own active again).
    public func removeTheme(_ id: String) async throws -> ThemeList {
        try await themeCall("DELETE", "/v1/themes/\(percentEncode(id))")
    }

    /// The marketplace through Gary. The website down with a list from before answers that list
    /// with `stale` and the `error`, instead of throwing.
    public func themeMarket(query: String = "", sort: String = "new") async throws -> MarketList {
        var path = "/v1/themes/market?sort=\(sort == "top" ? "top" : "new")"
        let q = query.trimmingCharacters(in: .whitespaces)
        if !q.isEmpty { path += "&q=" + percentEncode(q) }
        let request = try makeRequest("GET", path)
        let data: Data
        let status: Int
        do {
            (data, status) = try await transport.data(for: request)
        } catch {
            throw ApiError.wrap(error, base: baseText)
        }
        if (200..<300).contains(status) { return try decode(MarketList.self, data) }
        if status == 502, var list = try? JSONDecoder().decode(MarketList.self, from: data),
            (try? JSONDecoder().decode(JSONValue.self, from: data))?["themes"]?.arrayValue != nil
        {
            list.stale = true
            return list
        }
        throw GaryClient.failure(status: status, body: data, method: "GET", path: path)
    }

    /// A theme route whose error may carry the checker's list (`errors`).
    private func themeCall<T: Decodable>(_ method: String, _ path: String, _ body: [String: JSONValue]? = nil)
        async throws -> T
    {
        let payload = try body.map { try JSONEncoder().encode(JSONValue.object($0)) }
        let request = try makeRequest(
            method, path, body: payload, contentType: payload == nil ? nil : "application/json")
        let data: Data
        let status: Int
        do {
            (data, status) = try await transport.data(for: request)
        } catch {
            throw ThemeProblem.of(ApiError.wrap(error, base: baseText))
        }
        guard (200..<300).contains(status) else {
            let failure = GaryClient.failure(status: status, body: data, method: method, path: path)
            throw ThemeProblem(failure.message, errors: ThemeProblem.errors(in: data), status: status)
        }
        return try decode(T.self, data)
    }

    /// Upload a file for the next message; send its id with the turn.
    public func upload(_ data: Data, name: String, mediaType: String) async throws -> AttachmentRef {
        let answer = try await send(
            "POST", "/v1/uploads", body: data,
            contentType: mediaType.isEmpty ? "application/octet-stream" : mediaType,
            headers: ["X-Gary-Filename": percentEncode(name.isEmpty ? "file" : name)])
        return try decode(AttachmentRef.self, answer)
    }

    /// A file sent in a session (its bytes), for a thumbnail.
    public func attachment(session: String, id: String) async throws -> Data {
        try await send("GET", "/v1/sessions/\(percentEncode(session))/attachments/\(percentEncode(id))")
    }

    /// A file sent in a session, downloaded straight into `target` (replaced when it is there),
    /// so a big video never sits in memory whole. The folder is made when it is missing.
    public func downloadAttachment(session: String, id: String, to target: URL) async throws {
        let path = "/v1/sessions/\(percentEncode(session))/attachments/\(percentEncode(id))"
        let request = try makeRequest("GET", path)
        let downloaded: URL
        let status: Int
        do {
            let (url, response) = try await attachmentDownloads.download(for: request)
            downloaded = url
            status = (response as? HTTPURLResponse)?.statusCode ?? 0
        } catch {
            throw ApiError.wrap(error, base: baseText)
        }
        let manager = FileManager.default
        defer { try? manager.removeItem(at: downloaded) }
        guard (200..<300).contains(status) else {
            let body = (try? Data(contentsOf: downloaded)) ?? Data()
            throw GaryClient.failure(status: status, body: body, method: "GET", path: path)
        }
        do {
            try manager.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
            if manager.fileExists(atPath: target.path) { try manager.removeItem(at: target) }
            try manager.moveItem(at: downloaded, to: target)
        } catch {
            throw ApiError(.badAnswer, "The file could not be kept on this device.")
        }
    }

    /// Tell Gary where to send notifications for this phone (API 10). Answers whether this Gary
    /// sends any ([push] in its config).
    @discardableResult
    public func registerDevice(_ registration: DeviceRegistration) async throws -> Bool {
        let answer: JSONValue = try await call("POST", "/v1/devices", registration.body)
        return answer["push"]?.boolValue ?? false
    }

    public func unregisterDevice(token: String) async throws {
        let _: JSONValue = try await call("DELETE", "/v1/devices/\(percentEncode(token))")
    }

    /// Start a turn and read its events. The turn lives in the daemon: stopping the read does
    /// not stop the turn, only interrupt() does. `attachments` are upload ids. `step`: a next-step
    /// button the owner tapped (API 20): `text` is its prompt, its label is what the chat shows,
    /// and its action is expanded by the daemon. `voice`: the text was spoken in voice mode (API
    /// 25): for this turn only the model is told to answer in short spoken sentences. `language`:
    /// the short code the spoken words were heard in (API 29), so the model answers in it.
    public func turn(
        _ session: String, text: String, attachments: [String] = [], step: NextStep? = nil, voice: Bool = false,
        language: String = "", preface: [String] = []
    ) -> AsyncThrowingStream<WireEvent, any Error> {
        var body: [String: JSONValue] = ["text": .string(text)]
        if !attachments.isEmpty { body["attachments"] = .array(attachments.map(JSONValue.string)) }
        if voice { body["voice"] = .bool(true) }
        if voice && !language.isEmpty { body["language"] = .string(language) }
        if !preface.isEmpty { body["preface"] = .array(preface.map(JSONValue.string)) }
        if let step {
            body["label"] = .string(step.label)
            if !step.action.isEmpty { body["action"] = .string(step.action) }
        }
        let path = "/v1/sessions/\(percentEncode(session))/turns"
        do {
            let data = try JSONEncoder().encode(JSONValue.object(body))
            let request = try makeRequest("POST", path, body: data, contentType: "application/json")
            return events(request, method: "POST", path: path)
        } catch {
            return AsyncThrowingStream { $0.finish(throwing: ApiError.wrap(error)) }
        }
    }

    /// Attach to the turn that runs (or last ran) in a session, from event number `after`.
    public func attach(_ session: String, after: Int) -> AsyncThrowingStream<WireEvent, any Error> {
        let path = "/v1/sessions/\(percentEncode(session))/events?after=\(after)"
        do {
            let request = try makeRequest("GET", path, headers: ["Accept": "text/event-stream"])
            return events(request, method: "GET", path: path)
        } catch {
            return AsyncThrowingStream { $0.finish(throwing: ApiError.wrap(error)) }
        }
    }

    /// A session's own events for as long as the stream is open (API 8): `hello` (with `compacting`
    /// from API 32), turns that start and end, `compaction_started` and `compaction_ended`.
    public func watch(_ session: String) -> AsyncThrowingStream<WireEvent, any Error> {
        let path = "/v1/sessions/\(percentEncode(session))/watch"
        do {
            let request = try makeRequest("GET", path, headers: ["Accept": "text/event-stream"])
            return events(request, method: "GET", path: path)
        } catch {
            return AsyncThrowingStream { $0.finish(throwing: ApiError.wrap(error)) }
        }
    }

    func events(_ request: URLRequest, method: String, path: String)
        -> AsyncThrowingStream<WireEvent, any Error>
    {
        let parts = transport.stream(for: request)
        let base = baseText
        return AsyncThrowingStream { continuation in
            let task = Task {
                var parser = SSEParser()
                var status = 0
                var errorBody: [UInt8] = []
                do {
                    for try await part in parts {
                        switch part {
                        case .head(let code):
                            status = code
                        case .bytes(let bytes):
                            guard (200..<300).contains(status) else {
                                errorBody.append(contentsOf: bytes)
                                continue
                            }
                            for message in parser.push(bytes) {
                                if let event = WireEvent(message: message) { continuation.yield(event) }
                            }
                        }
                    }
                    guard (200..<300).contains(status) else {
                        if status == 0 { throw ApiError(.down, "Gary does not answer at \(base).") }
                        throw GaryClient.failure(
                            status: status, body: Data(errorBody), method: method, path: path)
                    }
                    for message in parser.end() {
                        if let event = WireEvent(message: message) { continuation.yield(event) }
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: ApiError.wrap(error, base: base))
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}

/// An answer with no body, for routes whose answer the app does not read.
public struct EmptyAnswer: Decodable, Sendable {
    public init() {}
}

/// "?bank=x" or "&bank=x" for another agent's bank; nothing for Gary's own.
func bankQuery(_ bank: String?, _ join: String) -> String {
    guard let bank, !bank.isEmpty else { return "" }
    return join + "bank=" + percentEncode(bank)
}

/// Percent-encode a path segment or query value.
public func percentEncode(_ value: String) -> String {
    // ASCII only: CharacterSet.alphanumerics would let letters like å through unencoded.
    let allowed = CharacterSet(
        charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
    return value.addingPercentEncoding(withAllowedCharacters: allowed) ?? value
}

/// What a phone tells Gary about itself for push (POST /v1/devices).
public struct DeviceRegistration: Sendable, Equatable {
    public var token: String
    public var name: String
    /// "sandbox" for a build from Xcode, "production" for TestFlight and the App Store.
    public var environment: String
    /// The session whose turn should notify when it ends, while the app is in the background.
    public var watch: String?

    public init(token: String, name: String, environment: String, watch: String? = nil) {
        self.token = token
        self.name = name
        self.environment = environment
        self.watch = watch
    }

    public var body: [String: JSONValue] {
        [
            "token": .string(token), "name": .string(name), "environment": .string(environment),
            "watch": watch.map(JSONValue.string) ?? .null,
        ]
    }
}

/// Hex text of an APNs device token.
public func hexToken(_ data: Data) -> String {
    data.map { String(format: "%02x", $0) }.joined()
}
