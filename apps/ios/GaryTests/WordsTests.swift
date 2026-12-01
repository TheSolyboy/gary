import Foundation
import GaryKit
import Testing

@Suite("Words the screens share with the desktop app")
struct WordsTests {
    @Test func namesModelsShortly() {
        #expect(modelLabel("anthropic/claude-haiku-5-5") == "Haiku 5.5")
        #expect(modelLabel("claude/claude-opus-5") == "Opus 5")
        #expect(modelLabel("openrouter/google/gemini-3-pro") == "gemini-3-pro")
    }

    @Test func saysHowRecallWent() {
        #expect(recallText(outcome: "ok", results: 6, ms: 284) == "recalled 6 memories · 284 ms")
        #expect(recallText(outcome: "ok", results: 1, ms: 9) == "recalled 1 memory · 9 ms")
        #expect(recallText(outcome: "ok", results: 0, ms: 9) == "no memories matched · 9 ms")
        #expect(recallText(outcome: "timeout", results: 0, ms: 1500) == "memory came too late · 1500 ms, answered without it")
        #expect(recallText(outcome: "down", results: 0, ms: 0) == "memory is not running, answered without it")
    }

    @Test func titlesSessions() {
        #expect(sessionTitle("Jobb: Morning brief", id: "abc123") == "Morning brief")
        #expect(sessionTitle("  ", id: "abc123") == "Session c123")
        #expect(isJobSession("Jobb: x"))
        #expect(homePath("/home/alex/projects") == "~/projects")
    }

    @Test func saysWhenAPlanWindowResets() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let iso = ISO8601DateFormatter().string(from: now.addingTimeInterval(2 * 3600 + 5 * 60))
        #expect(resetsIn(iso, now: now) == "resets in 2 h 5 min")
        #expect(resetsIn(ISO8601DateFormatter().string(from: now.addingTimeInterval(1800)), now: now) == "resets in 30 min")
        #expect(resetsIn(nil, now: now) == "")
        #expect(resetsIn("2000-01-01T00:00:00Z", now: now) == "")
    }

    @Test func laysTheTranscriptOutInBlocks() {
        var t = Transcript()
        t.startTurn(text: "one")
        t.apply(WireEvent("text_delta", seq: 1, ["text": "a"]))
        t.apply(WireEvent("tool_started", seq: 2, ["id": "x", "name": "terminal"]))
        t.apply(WireEvent("stream_end", seq: 3))
        t.startTurn(text: "two")
        let blocks = chatBlocks(t.items)
        #expect(blocks.count == 3)
        #expect(blocks[0].user != nil)
        #expect(blocks[1].user == nil)
        #expect(blocks[1].items.map(\.kind) == ["text", "tools"])
        #expect(blocks[2].user != nil)
    }
}

@Suite("Job chats")
struct JobChatTests {
    @Test func aJobsChatIsKnownByItsJobOrItsTitle() throws {
        let json = #"[{"id":"a","title":"aksje-innhenting","job":"2a09"},{"id":"b","title":"Hi"},{"id":"c","title":"Jobb: Rapport"}]"#
        let sessions = try JSONDecoder().decode([SessionSummary].self, from: Data(json.utf8))
        #expect(sessions.map(\.isJob) == [true, false, true])
    }
}

@Suite("Background processes")
struct BackgroundProcessTests {
    @Test func readsTheDaemonsProcessesAndShortensTheCommand() throws {
        let json = #"{"processes":[{"id":"p1","session_id":"s","command":"~/bin/build main > /tmp/b.log 2>&1","cwd":"/","pid":1,"notify":true,"state":"running","exit_code":null,"started":100,"ended":null,"output_bytes":0},{"id":"p2","command":"ls","state":"exited","exit_code":2,"started":100,"ended":130}]}"#
        let list = try JSONDecoder().decode([String: [BackgroundProcess]].self, from: Data(json.utf8))["processes"]!
        #expect(list[0].running && list[0].shortCommand == "~/bin/build main")
        #expect(list[1].failed && list[1].seconds() == 30)
        #expect(list[1].shown(now: Date(timeIntervalSince1970: 150)))
        #expect(!list[1].shown(now: Date(timeIntervalSince1970: 300)))
    }
}
