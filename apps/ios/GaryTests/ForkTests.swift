import Foundation
import GaryKit
import Testing

// Forks on the phone (API 34, docs/design/fork.md): which answer a block of Gary's ends with, and
// what the daemon says of a fork. The JSON is what gary serve (gary/server/app.py) sends.

@Suite("Forks: from which answer, and where a fork came from")
struct ForkTests {
    static func text(_ role: String, _ words: String) -> StoredMessage {
        StoredMessage(role: role, text: words)
    }

    /// A question, a tool round, the answer; a second question and its answer.
    static let chat: [StoredMessage] = [
        text("user", "first question"),
        StoredMessage(role: "assistant", content: [
            ContentBlock(type: "tool_use", id: "t1", name: "terminal", input: .object(["command": .string("ls")]))
        ]),
        StoredMessage(role: "user", content: [ContentBlock(type: "tool_result", toolUseID: "t1", content: .string("a b"))]),
        text("assistant", "first answer"),
        text("user", "second question"),
        text("assistant", "second answer"),
    ]

    @Test func answersAreGarysMessagesWithoutAToolCall() {
        #expect(Self.chat.map(isAnswer) == [false, false, false, true, false, true])
    }

    @Test func eachBlockOfGarysForksFromItsLastAnswer() {
        #expect(forkIndex(messages: Self.chat, ordinal: 0) == 3)
        #expect(forkIndex(messages: Self.chat, ordinal: 1) == 5)
        #expect(forkIndex(messages: Self.chat, ordinal: 2) == nil)
        #expect(forkIndex(messages: Self.chat, ordinal: -1) == nil)
    }

    @Test func aBlockWithoutWordsHasNoFork() {
        let working = Transcript.from(messages: Array(Self.chat.prefix(3))).items
        #expect(!canFork(working))
        #expect(canFork(Transcript.from(messages: Self.chat).items))
    }

    @Test func aForkSaysWhereItCameFrom() throws {
        let json = #"{"id": "f1", "profile": "default", "agent": "gary", "title": "Backups (fork)", "model": "fake/fake-1", "cwd": "", "created_at": 1, "updated_at": 2, "effort": null, "running": false, "message_count": 2, "forked_from": {"id": "s1", "title": "Backups", "message": 1}}"#
        let fork = try JSONDecoder().decode(SessionDetail.self, from: Data(json.utf8))
        #expect(fork.forkedFrom == ForkOrigin(id: "s1", title: "Backups", message: 1))
        let gone = #"{"id": "f1", "profile": "default", "agent": "gary", "title": "x (fork)", "model": "fake/fake-1", "cwd": "", "created_at": 1, "updated_at": 2, "effort": null, "running": false, "forked_from": {"id": "s1", "title": null, "message": null}}"#
        let orphan = try JSONDecoder().decode(SessionDetail.self, from: Data(gone.utf8))
        #expect(orphan.forkedFrom?.title == nil && orphan.forkedFrom?.message == nil)
        let plain = #"{"id": "s1", "profile": "default", "agent": "gary", "title": "x", "model": "fake/fake-1", "cwd": "", "created_at": 1, "updated_at": 2, "effort": null, "running": false}"#
        #expect(try JSONDecoder().decode(SessionDetail.self, from: Data(plain.utf8)).forkedFrom == nil)
    }

    @Test func forksAreApi34() {
        #expect(hasForks(34) && hasForks(40))
        #expect(!hasForks(33) && !hasForks(nil))
    }
}
