import Foundation
import GaryKit
import Observation
import Testing

@testable import Gary

private let fake = "http://127.0.0.1:7517"

private func fakeIsUp() async -> Bool {
    var request = URLRequest(url: URL(string: fake + "/v1/health")!)
    request.timeoutInterval = 3
    return (try? await URLSession.shared.data(for: request)) != nil
}

private func tellFake(_ body: [String: Int]) async throws {
    var request = URLRequest(url: URL(string: fake + "/v1/_fake")!)
    request.httpMethod = "POST"
    request.setValue("Bearer ci-fake-token", forHTTPHeaderField: "Authorization")
    request.httpBody = try JSONSerialization.data(withJSONObject: body)
    _ = try await URLSession.shared.data(for: request)
}

/// A chat whose turn has run for a while when it is opened, against the fake gary serve
/// (ci/fake_daemon.py): 300 events of the past, then nothing for a while, then new ones.
@MainActor
@Suite("A turn joined late", .serialized, .enabled("the fake gary serve is running", { await fakeIsUp() }))
struct ReplayTests {
    @MainActor
    private final class Changes {
        var count = 0
        func watch(_ chat: ChatModel) {
            withObservationTracking { _ = chat.transcript } onChange: { [weak self, weak chat] in
                Task { @MainActor in
                    guard let self, let chat else { return }
                    self.count += 1
                    self.watch(chat)
                }
            }
        }
    }

    private func open(_ settings: [String: Int]) async throws -> (AppModel, ChatModel, Changes) {
        try await tellFake(settings)
        let app = AppModel()
        try await app.connect(Connection(url: fake, token: "ci-fake-token"), save: false)
        let chat = ChatModel(app: app, route: .session("s-live"))
        let changes = Changes()
        changes.watch(chat)
        return (app, chat, changes)
    }

    private func words(_ chat: ChatModel) -> String {
        chat.transcript.items.compactMap { if case .text(_, let text) = $0 { text } else { nil } }.joined()
    }

    private func until(_ what: String, _ test: () -> Bool) async throws {
        let end = Date().addingTimeInterval(20)
        while !test() {
            try #require(Date() < end, "waited for \(what)")
            try await Task.sleep(for: .milliseconds(20))
        }
    }

    /// Every old piece once, in order.
    private func whole(_ text: String) -> Bool {
        let found = text.matches(of: /Old (\d+)\./).compactMap { Int($0.1) }
        return found == Array(stride(from: 3, to: 298, by: 3))
    }

    @Test func whatItHasDoneIsOneChangeAndNewWordsStream() async throws {
        let (app, chat, changes) = try await open(["replay": 300])
        await chat.open()
        // on a busy machine the first of it may come after the chat gave up waiting: then it is one
        // change more, still not one for each event
        try await until("what the turn has done") { whole(words(chat)) }
        try await Task.sleep(for: .milliseconds(100))
        #expect(changes.count <= 2, "\(changes.count) changes")
        #expect(whole(words(chat)) && !words(chat).contains("New"))
        // what waits for him shows, and did not buzz: it was asked before
        #expect(chat.transcript.pendingApprovals.count == 1)
        #expect(chat.approvalsAsked == 0 && chat.pulseCount == 0)
        let before = changes.count
        try await until("the end") { !chat.transcript.running }
        #expect(words(chat).contains("New 0. New 1. New 2. New 3. New 4."))
        #expect(changes.count >= before + 5, "the new ones do not stream")
        #expect(whole(words(chat)))
        chat.leave()
        try await tellFake(["replay": 0])
        _ = app
    }

    @Test func aLineThatDropsInTheMiddleLosesAndDoublesNothing() async throws {
        let (app, chat, _) = try await open(["replay": 300, "drop": 150])
        await chat.open()
        try await until("the end") { words(chat).contains("New 4.") && !chat.transcript.running }
        #expect(whole(words(chat)), "\(words(chat).prefix(300))")
        chat.leave()
        // read again with something on the screen, and away in the middle of it
        try await tellFake(["replay": 300, "drop": 40])
        let again = ChatModel(app: app, route: .session("s-live"))
        await again.open()
        again.resume()
        await again.open()
        try await until("the end again") { words(again).contains("New 4.") && !again.transcript.running }
        #expect(whole(words(again)) && words(again).components(separatedBy: "New 0.").count == 2)
        again.leave()
        try await tellFake(["replay": 0, "drop": 0])
    }
}
