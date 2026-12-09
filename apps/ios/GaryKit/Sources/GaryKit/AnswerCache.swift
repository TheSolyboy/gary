import Foundation

/// What the app last loaded from Gary, as the bytes Gary sent, so Settings, Memory, the side
/// bar's chats and Jobs open with it at once and refresh behind it (the desktop's lib/cache.ts).
///
/// Every successful GET through a `RecordingTransport` lands here. Small answers that hold no
/// secrets (config, usage, sessions, jobs, agents, banks, memory stats) are also written to a
/// folder in Caches/, so a cold start shows them; anything else (the memory graph) stays in
/// memory only. A `ReplayTransport` answers GETs from here, so a `GaryClient` on it decodes a
/// kept answer exactly as it decodes a fresh one. Clear it on disconnect.
public final class AnswerCache: @unchecked Sendable {
    /// Paths whose answers may go to disk.
    public static let kept = [
        "/v1/config", "/v1/usage", "/v1/sessions", "/v1/jobs", "/v1/agents", "/v1/memory/banks",
        "/v1/memory/stats", "/v1/artifacts", "/v1/themes", "/v1/themes/market",
    ]
    /// Bump when an answer's shape changes: the folder of another version is never read.
    public static let version = 1
    /// Answers bigger than this are never written to disk.
    static let largest = 300_000

    private let lock = NSLock()
    private var answers: [String: Data] = [:]
    private let folder: URL?

    /// `folder` nil keeps everything in memory only (tests, or no Caches/ folder).
    public init(folder: URL?) {
        self.folder = folder
        if let folder {
            try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        }
    }

    /// The folder for one Gary under Caches/: its own per address, so another daemon never
    /// sees this one's answers.
    public static func folder(for connection: Connection, root: URL? = nil) -> URL? {
        guard
            let base = root
                ?? FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
                .appendingPathComponent("gary-answers", isDirectory: true)
        else { return nil }
        return base.appendingPathComponent("v\(version)-" + fileName(connection.url), isDirectory: true)
    }

    /// Everything kept for every Gary, in memory and on disk (disconnect, another daemon).
    public static func removeAll(root: URL? = nil) {
        guard
            let base = root
                ?? FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
                .appendingPathComponent("gary-answers", isDirectory: true)
        else { return }
        try? FileManager.default.removeItem(at: base)
    }

    /// A path and query as a file name: letters and digits kept, the rest as `_`.
    static func fileName(_ text: String) -> String {
        let allowed = CharacterSet.alphanumerics
        let clean = text.unicodeScalars.map { allowed.contains($0) ? Character($0) : "_" }
        return String(clean.prefix(180))
    }

    /// Whether an answer may go to disk: its path ends in one of `kept` (a Gary behind a path,
    /// like https://host/base, puts that in front).
    static func persists(_ key: String) -> Bool {
        let path = key.split(separator: "?", maxSplits: 1).first.map(String.init) ?? key
        return kept.contains { path.hasSuffix($0) }
    }

    /// The kept answer for a path with its query (`/v1/usage?days=7`), from memory or disk.
    public func data(for key: String) -> Data? {
        lock.lock()
        defer { lock.unlock() }
        if let hit = answers[key] { return hit }
        guard AnswerCache.persists(key), let folder else { return nil }
        let file = folder.appendingPathComponent(AnswerCache.fileName(key) + ".json")
        guard let data = try? Data(contentsOf: file) else { return nil }
        answers[key] = data
        return data
    }

    /// Keep an answer.
    public func store(_ data: Data, for key: String) {
        lock.lock()
        defer { lock.unlock() }
        answers[key] = data
        guard AnswerCache.persists(key), let folder, data.count <= AnswerCache.largest else { return }
        let file = folder.appendingPathComponent(AnswerCache.fileName(key) + ".json")
        try? data.write(to: file, options: .atomic)
    }

    /// Forget the answers under `path` (`/v1/sessions`), after a change made from this phone.
    public func forget(_ path: String) {
        lock.lock()
        defer { lock.unlock() }
        for key in Array(answers.keys) where key.contains(path) { answers[key] = nil }
        guard let folder else { return }
        let part = AnswerCache.fileName(path)
        let files = (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []
        for name in files where name.contains(part) {
            try? FileManager.default.removeItem(at: folder.appendingPathComponent(name))
        }
    }

    /// Forget everything this cache holds.
    public func clear() {
        lock.lock()
        defer { lock.unlock() }
        answers = [:]
        if let folder { try? FileManager.default.removeItem(at: folder) }
    }

    /// The cache key of a request: its path and query.
    static func key(_ request: URLRequest) -> String? {
        guard let url = request.url else { return nil }
        var components = URLComponents(url: url, resolvingAgainstBaseURL: false)
        components?.scheme = nil
        components?.host = nil
        components?.port = nil
        components?.user = nil
        components?.password = nil
        return components?.string
    }
}

/// A transport that keeps every good GET answer in an `AnswerCache` on the way through.
public struct RecordingTransport: Transport {
    let inner: any Transport
    let cache: AnswerCache

    public init(inner: any Transport, cache: AnswerCache) {
        self.inner = inner
        self.cache = cache
    }

    public func data(for request: URLRequest) async throws -> (Data, Int) {
        let (data, status) = try await inner.data(for: request)
        if (request.httpMethod ?? "GET") == "GET", (200..<300).contains(status), let key = AnswerCache.key(request) {
            cache.store(data, for: key)
        }
        return (data, status)
    }

    public func stream(for request: URLRequest) -> AsyncThrowingStream<StreamPart, any Error> {
        inner.stream(for: request)
    }
}

/// A transport that answers GETs from an `AnswerCache` only, never the network: a `GaryClient`
/// on it gives the last answers at once, or `down` when nothing is kept.
public struct ReplayTransport: Transport {
    let cache: AnswerCache

    public init(cache: AnswerCache) {
        self.cache = cache
    }

    public func data(for request: URLRequest) async throws -> (Data, Int) {
        guard (request.httpMethod ?? "GET") == "GET", let key = AnswerCache.key(request),
            let data = cache.data(for: key)
        else { throw ApiError(.down, "Nothing kept for this yet.") }
        return (data, 200)
    }

    public func stream(for request: URLRequest) -> AsyncThrowingStream<StreamPart, any Error> {
        AsyncThrowingStream { $0.finish(throwing: ApiError(.down, "Nothing kept for this yet.")) }
    }
}
