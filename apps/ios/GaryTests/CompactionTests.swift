import Foundation
import GaryKit
import Testing

// Compaction on the phone (API 32): which chat is being compacted, and the threshold set by
// pressing on the context meter. The JSON is what gary serve (gary/server/app.py) sends.

@Suite("Compaction: which chat, and the threshold")
struct CompactionTests {
    static func session(id: String, compacting: Bool?, due: Bool? = nil, tokens: Int = 60_000) -> String {
        let flag = compacting.map { ", \"compacting\": \($0)" } ?? ""
        let owed = due.map { ", \"compact_due\": \($0)" } ?? ""
        return """
            {"id": "\(id)", "profile": "default", "agent": "gary", "title": "", "model": "fake/fake-1", "cwd": "/home/alex", "created_at": 1, "updated_at": 2, "effort": null, "running": false, "message_count": 30, "context_tokens": \(tokens), "context_window": 100000, "compact_at": 50000\(flag)\(owed)}
            """
    }

    static let config = #"{"model": "fake/fake-1", "efforts": [], "mcp_servers": [], "secrets": {}, "restart": [], "path": "", "compression": {"enabled": true, "threshold": 0.5, "min": 0.2, "max": 0.9}}"#

    // --- what the daemon says ---------------------------------------------------------------

    @Test func aSessionSaysWhetherItIsBeingCompacted() throws {
        let busy = try JSONDecoder().decode(
            SessionDetail.self, from: Data(Self.session(id: "s1", compacting: true, due: true).utf8))
        #expect(busy.compacting && busy.compactDue == true && busy.compactAt == 50_000)
        let idle = try JSONDecoder().decode(
            SessionDetail.self, from: Data(Self.session(id: "s2", compacting: false, due: false).utf8))
        #expect(!idle.compacting && idle.compactDue == false)
    }

    @Test func anOlderDaemonSaysNeither() throws {
        let old = try JSONDecoder().decode(
            SessionDetail.self, from: Data(Self.session(id: "s1", compacting: nil).utf8))
        #expect(!old.compacting)
        #expect(old.compactDue == nil)
    }

    @Test func theConfigSaysWhereCompactionMayStart() throws {
        let state = try JSONDecoder().decode(ConfigState.self, from: Data(Self.config.utf8))
        let compression = try #require(state.compression)
        #expect(compression.enabled && compression.percent == 50)
        #expect(compression.bounds == ThresholdBounds(lowest: 20, highest: 90))
        // a daemon without it: no way to set the threshold from here
        let old = try JSONDecoder().decode(
            ConfigState.self,
            from: Data(#"{"model": "fake/fake-1", "efforts": [], "mcp_servers": [], "secrets": {}, "restart": [], "path": ""}"#.utf8))
        #expect(old.compression == nil)
    }

    @Test func theBoundsAreTheDaemonsOwn() throws {
        let narrow = try JSONDecoder().decode(
            CompressionSettings.self,
            from: Data(#"{"enabled": false, "threshold": 0.35, "min": 0.3, "max": 0.8}"#.utf8))
        #expect(!narrow.enabled && narrow.percent == 35)
        #expect(narrow.bounds == ThresholdBounds(lowest: 30, highest: 80))
    }

    @Test func compactionIsApi32() {
        #expect(hasCompaction(32) && hasCompaction(40))
        #expect(!hasCompaction(31) && !hasCompaction(nil))
    }

    // --- pressing and dragging on the meter ---------------------------------------------------

    @Test func aPressSetsTheLevelAlongTheMeterInWholePercent() {
        let bounds = ThresholdBounds()
        #expect(bounds.percent(x: 150, width: 300) == 50)
        #expect(bounds.percent(x: 105, width: 300) == 35)
        #expect(bounds.percent(x: 104.4, width: 300) == 35)  // snaps to a whole percent
        #expect(bounds.percent(x: 2, width: 300) == 20)
        #expect(bounds.percent(x: 299, width: 300) == 90)
    }

    @Test func theLevelIsHeldWithinTheBoundsAlsoOutsideTheMeter() {
        let bounds = ThresholdBounds()
        #expect(bounds.percent(x: -400, width: 300) == 20)  // a finger dragged past the left edge
        #expect(bounds.percent(x: 4000, width: 300) == 90)  // and past the right
        #expect(bounds.percent(x: 150, width: 0) == 20)  // a meter with no width yet
        #expect(bounds.percent(x: .nan, width: 300) == 20)
        #expect(ThresholdBounds(lowest: 30, highest: 80).percent(x: 299, width: 300) == 80)
        #expect(bounds.clamp(19) == 20 && bounds.clamp(91) == 90 && bounds.clamp(55) == 55)
    }

    @Test func voiceOverStepsOnePercentAndStopsAtTheBounds() {
        let bounds = ThresholdBounds()
        #expect(bounds.step(50, by: 1) == 51 && bounds.step(50, by: -1) == 49)
        #expect(bounds.step(20, by: -1) == 20 && bounds.step(90, by: 1) == 90)
    }

    @Test func theMarkIsOneColumnAndNeverOffTheMeter() {
        #expect(markColumn(percent: 50) == 12)
        #expect(markColumn(percent: 20) == 5)
        #expect(markColumn(percent: 90) == 22)
        #expect(markColumn(percent: 100) == 23)  // the last column at most
        #expect(markColumn(percent: 0) == 0)
        #expect(markColumn(percent: 50, columns: 10) == 5)
    }

    @Test func theMeterFillsCellsAsTheChatGrows() {
        #expect(filledCells(share: 0) == 0)
        #expect(filledCells(share: 0.001) == 1)  // a chat that has begun shows something
        #expect(filledCells(share: 0.5) == 72)
        #expect(filledCells(share: 3) == 144)  // never past the window
    }

    // --- over the mark ----------------------------------------------------------------------------

    @Test func aChatAtOrOverTheMarkIsOver() {
        #expect(isOverTheMark(tokens: 50_000, window: 100_000, percent: 50))
        #expect(!isOverTheMark(tokens: 49_999, window: 100_000, percent: 50))
        #expect(isOverTheMark(tokens: 30_000, window: 100_000, percent: 20))
        #expect(!isOverTheMark(tokens: nil, window: 100_000, percent: 20))
        #expect(!isOverTheMark(tokens: 30_000, window: nil, percent: 20))
    }

    @Test func movingTheMarkBelowTheChatSaysTheNextMessageCompactsIt() {
        // previewing: the numbers decide, the daemon has not heard yet
        let note = overTheMarkNote(
            enabled: true, due: false, previewing: true, tokens: 30_000, window: 100_000, percent: 20,
            compactAt: 50_000)
        #expect(note == overTheMarkWords)
        #expect(overTheMarkWords == "This chat is over the mark. It will be compacted with your next message.")
        let under = overTheMarkNote(
            enabled: true, due: true, previewing: true, tokens: 30_000, window: 100_000, percent: 40,
            compactAt: 50_000)
        #expect(under == nil)  // the preview is what counts, not the old answer
    }

    @Test func atRestTheDaemonsOwnAnswerDecides() {
        // it just compacted and is still large: over the mark, but nothing will happen
        let still = overTheMarkNote(
            enabled: true, due: false, previewing: false, tokens: 60_000, window: 100_000, percent: 50,
            compactAt: 50_000)
        #expect(still == nil)
        let due = overTheMarkNote(
            enabled: true, due: true, previewing: false, tokens: 60_000, window: 100_000, percent: 50,
            compactAt: 50_000)
        #expect(due == overTheMarkWords)
    }

    @Test func anOlderDaemonFallsBackToTheSessionsOwnMark() {
        let over = overTheMarkNote(
            enabled: true, due: nil, previewing: false, tokens: 60_000, window: 100_000, percent: 50,
            compactAt: 50_000)
        #expect(over == overTheMarkWords)
        let under = overTheMarkNote(
            enabled: true, due: nil, previewing: false, tokens: 40_000, window: 100_000, percent: 50,
            compactAt: 50_000)
        #expect(under == nil)
    }

    @Test func nothingIsSaidWhenCompactionIsOff() {
        let note = overTheMarkNote(
            enabled: false, due: true, previewing: false, tokens: 90_000, window: 100_000, percent: 50,
            compactAt: 50_000)
        #expect(note == nil)
    }

    // --- which chat is being compacted ---------------------------------------------------------------

    @Test func onlyTheChatThatIsCompactedShowsIt() {
        var board = CompactionBoard()
        board.apply(WireEvent("compaction_started"), session: "s1")
        #expect(board.isCompacting("s1"))
        #expect(!board.isCompacting("s2"))  // another chat is not shown as compacting
        board.apply(WireEvent("compaction_ended", ["result": .null]), session: "s1")
        #expect(!board.isCompacting("s1"))
    }

    @Test func aChatThatIsLeftAndOpenedAgainIsStillRight() {
        // the board lives with the app: a new chat screen for s1 asks it, and the daemon's word
        // (the session's `compacting`, the watch stream's hello) corrects it
        var board = CompactionBoard()
        board.apply(WireEvent("compaction_started"), session: "s1")
        #expect(board.isCompacting("s1"))  // back in s1 while it still runs
        board.seed("s1", compacting: true)
        #expect(board.isCompacting("s1"))
        board.seed("s1", compacting: false)  // it ended while the app was elsewhere
        #expect(!board.isCompacting("s1"))
    }

    @Test func aReloadOrAnotherDeviceStartsFromWhatTheDaemonSays() {
        var board = CompactionBoard()
        board.apply(WireEvent("hello", ["running": .bool(false), "compacting": .bool(true)]), session: "s1")
        #expect(board.isCompacting("s1"))
        board.apply(WireEvent("hello", ["compacting": .bool(false)]), session: "s1")
        #expect(!board.isCompacting("s1"))
    }

    @Test func aHelloFromAnOlderDaemonLeavesWhatIsKnown() {
        var board = CompactionBoard()
        board.seed("s1", compacting: true)
        board.apply(WireEvent("hello", ["running": .bool(false), "processes": .array([])]), session: "s1")
        #expect(board.isCompacting("s1"))
    }

    @Test func aCompactionTheAgentStartsInATurnIsShownLikeAnyOther() {
        // the daemon says so on the watch stream whoever asked: the turn's own events say nothing
        var board = CompactionBoard()
        board.apply(WireEvent("turn_started", ["source": .string("user")]), session: "s1")
        #expect(!board.isCompacting("s1"))
        board.apply(WireEvent("compaction_started"), session: "s1")
        #expect(board.isCompacting("s1"))
        board.apply(WireEvent("turn_ended"), session: "s1")  // other events change nothing
        #expect(board.isCompacting("s1"))
        board.apply(WireEvent("compaction_ended", ["result": .object(["summarized": .bool(true)])]), session: "s1")
        #expect(!board.isCompacting("s1"))
    }

    @Test func aSecondPressDoesNotStartAnother() {
        var board = CompactionBoard()
        let first = board.ask("s1")
        #expect(first)
        #expect(board.isCompacting("s1") && board.isAsked("s1"))
        let second = board.ask("s1")
        #expect(!second)  // pressed again while it waits
        board.answered("s1")
        #expect(!board.isCompacting("s1"))
        let tookAgain = board.ask("s1")
        #expect(tookAgain)  // and can be pressed again once it is over
    }

    @Test func noPressWhileTheDaemonOrAnotherDeviceCompacts() {
        var board = CompactionBoard()
        board.apply(WireEvent("compaction_started"), session: "s1")
        let refused = board.ask("s1")
        #expect(!refused)
        let free = board.ask("s2")
        #expect(free)  // another chat is free
    }

    @Test func myAnswerArrivingFirstOrLastLeavesItRight() {
        var board = CompactionBoard()
        let mine = board.ask("s1")
        #expect(mine)
        board.apply(WireEvent("compaction_started"), session: "s1")
        board.apply(WireEvent("compaction_ended"), session: "s1")
        #expect(board.isCompacting("s1"))  // my request still waits for its answer
        board.answered("s1")
        #expect(!board.isCompacting("s1"))
    }

    // --- the routes --------------------------------------------------------------------------------------

    @Test func savingTheThresholdIsOnePatchOfTheConfig() async throws {
        let transport = FakeTransport()
        transport.answer("PATCH /v1/config", json: Self.config.replacingOccurrences(of: "0.5", with: "0.35"))
        let state = try await makeClient(transport).changeConfig(
            ["compression": .object(["threshold": .number(0.35)])])
        #expect(state.compression?.percent == 35)
        let request = try #require(transport.requests.last)
        #expect(request.httpMethod == "PATCH" && request.url?.path == "/v1/config")
        let body = try JSONDecoder().decode(JSONValue.self, from: try #require(request.httpBody))
        #expect(body == ["compression": ["threshold": 0.35]])
    }

    @Test func aRefusedThresholdSaysWhy() async {
        let transport = FakeTransport()
        transport.answer(
            "PATCH /v1/config", status: 400,
            json: #"{"error": "compression threshold must be a number from 0.2 to 0.9"}"#)
        await #expect(
            throws: ApiError(.http, "compression threshold must be a number from 0.2 to 0.9", status: 400)
        ) {
            _ = try await makeClient(transport).changeConfig(
                ["compression": .object(["threshold": .number(0.95)])])
        }
    }

    @Test func theWatchStreamIsTheSessionsOwnEvents() async throws {
        let transport = FakeTransport()
        transport.stream([
            .head(200),
            sseBytes("id: 1\nevent: hello\ndata: {\"type\": \"hello\", \"running\": false, \"compacting\": true}\n\n"),
            sseBytes("id: 2\nevent: compaction_ended\ndata: {\"type\": \"compaction_ended\", \"result\": null}\n\n"),
        ])
        var board = CompactionBoard()
        var seen: [String] = []
        for try await event in makeClient(transport).watch("s1") {
            board.apply(event, session: "s1")
            seen.append("\(event.type):\(board.isCompacting("s1"))")
        }
        #expect(seen == ["hello:true", "compaction_ended:false"])
        let request = try #require(transport.requests.last)
        #expect(request.url?.path == "/v1/sessions/s1/watch")
        #expect(request.value(forHTTPHeaderField: "Accept") == "text/event-stream")
    }
}
