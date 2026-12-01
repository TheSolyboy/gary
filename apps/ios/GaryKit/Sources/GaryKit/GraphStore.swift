import CryptoKit
import Foundation

/// The whole bank's memory graph as Gary last sent it (the compact shape, API 13), one file per
/// bank under Caches/gary-graphs/, so the Memory screen draws every memory at once on a cold
/// start and only asks Gary whether it changed (If-None-Match, 304). The desktop keeps the same
/// thing in IndexedDB (apps/desktop/src/lib/graphStore.ts).
///
/// Too big for `AnswerCache` (MBs), so it has its own folder. Clear it on disconnect.
public final class GraphStore: @unchecked Sendable {
    /// Bump when the kept shape changes: the folder of another version is never read.
    public static let version = 1

    private let folder: URL?
    private let lock = NSLock()

    /// `folder` nil keeps nothing (tests, or no Caches/ folder).
    public init(folder: URL?) {
        self.folder = folder
        if let folder {
            try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        }
    }

    static func root() -> URL? {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
            .appendingPathComponent("gary-graphs", isDirectory: true)
    }

    /// The folder for one Gary: its own per address.
    public static func folder(for connection: Connection, root: URL? = nil) -> URL? {
        guard let base = root ?? GraphStore.root() else { return nil }
        return base.appendingPathComponent(
            "v\(version)-" + AnswerCache.fileName(connection.url), isDirectory: true)
    }

    /// Every graph kept for every Gary (disconnect, another daemon).
    public static func removeAll(root: URL? = nil) {
        guard let base = root ?? GraphStore.root() else { return }
        try? FileManager.default.removeItem(at: base)
    }

    private func file(_ bank: String?) -> URL? {
        folder?.appendingPathComponent(AnswerCache.fileName(bank ?? "default") + ".json")
    }

    /// The bytes kept for `bank` (nil: Gary's own), or nil.
    public func kept(bank: String?) -> Data? {
        lock.lock()
        defer { lock.unlock() }
        guard let file = file(bank) else { return nil }
        return try? Data(contentsOf: file)
    }

    /// Keep Gary's answer for `bank`.
    public func keep(_ data: Data, bank: String?) {
        lock.lock()
        defer { lock.unlock() }
        guard let file = file(bank) else { return }
        try? data.write(to: file, options: .atomic)
    }

    /// Forget what is kept for this Gary.
    public func clear() {
        lock.lock()
        defer { lock.unlock() }
        if let folder { try? FileManager.default.removeItem(at: folder) }
    }

    /// The ETag Gary gives these bytes: the first 20 hex digits of their SHA-1 and the shape
    /// (gary/memory/graphcache.py, `Entry.etag`; tests/test_graphcache.py pins the format). A
    /// change there only makes every ask a full answer again, never a wrong one.
    public static func etag(of data: Data) -> String {
        let digest = Insecure.SHA1.hash(data: data).map { String(format: "%02x", $0) }.joined()
        return "\"\(digest.prefix(20))-compact\""
    }
}
