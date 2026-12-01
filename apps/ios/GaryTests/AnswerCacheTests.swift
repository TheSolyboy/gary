import Foundation
import GaryKit
import Testing

/// What the phone keeps of Gary's answers (AnswerCache): Settings, Memory, the side bar's chats
/// and Jobs open with them at once and refresh behind them.
@Suite("Kept answers")
struct AnswerCacheTests {
    private func folder() -> URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("answers-\(UUID().uuidString)", isDirectory: true)
    }

    @Test func aRecordedAnswerIsReplayedWithoutTheNetwork() async throws {
        let network = FakeTransport()
        network.answer("GET /v1/config", json: #"{"model":"claude/claude-haiku-5-5","efforts":["low","high"]}"#)
        let cache = AnswerCache(folder: nil)
        let live = makeClient(network)
        let recording = try GaryClient(
            connection: live.connection, transport: RecordingTransport(inner: network, cache: cache))
        let kept = try GaryClient(connection: live.connection, transport: ReplayTransport(cache: cache))

        // nothing kept yet: the replay says so instead of waiting
        await #expect(throws: ApiError.self) { _ = try await kept.config() }
        let fresh = try await recording.config()
        let again = try await kept.config()
        #expect(again == fresh)
        #expect(again.model == "claude/claude-haiku-5-5")
        #expect(network.requests.count == 1)
    }

    @Test func smallAnswersSurviveAColdStartAndTheGraphDoesNot() throws {
        let place = folder()
        defer { try? FileManager.default.removeItem(at: place) }
        let first = AnswerCache(folder: place)
        first.store(Data(#"{"sessions":[]}"#.utf8), for: "/v1/sessions?limit=60")
        first.store(Data(#"{"nodes":[],"edges":[]}"#.utf8), for: "/v1/memory/graph?limit=150")
        // the app starts again: a new cache on the same folder
        let second = AnswerCache(folder: place)
        #expect(second.data(for: "/v1/sessions?limit=60") != nil)
        #expect(second.data(for: "/v1/memory/graph?limit=150") == nil)
    }

    @Test func aChangeForgetsWhatItMadeOld() throws {
        let place = folder()
        defer { try? FileManager.default.removeItem(at: place) }
        let cache = AnswerCache(folder: place)
        cache.store(Data("[]".utf8), for: "/v1/sessions?limit=60")
        cache.store(Data("{}".utf8), for: "/v1/config")
        cache.forget("/v1/sessions")
        #expect(cache.data(for: "/v1/sessions?limit=60") == nil)
        #expect(AnswerCache(folder: place).data(for: "/v1/sessions?limit=60") == nil)
        #expect(cache.data(for: "/v1/config") != nil)
        cache.clear()
        #expect(AnswerCache(folder: place).data(for: "/v1/config") == nil)
    }

    @Test func everyGaryHasItsOwnFolder() {
        let root = folder()
        let home = AnswerCache.folder(for: Connection(url: "http://192.168.1.20:7317", token: "a"), root: root)
        let work = AnswerCache.folder(for: Connection(url: "https://gary.test", token: "a"), root: root)
        #expect(home != nil && work != nil && home != work)
    }
}
