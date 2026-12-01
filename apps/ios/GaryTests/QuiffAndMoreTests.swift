import Foundation
import GaryKit
import Testing

@Suite("Quiff")
struct QuiffTests {
    /// A small sheet with the shapes the real one has: a looping idle with a rest, a looping
    /// working state, and a one-shot done that becomes idle.
    let sheet = QuiffSheet(
        palette: ["O": "#E8743B", "L": "#F5A66B", "K": "#111111", "G": "#8C8680"],
        full: QuiffSizeSheet(
            box: [-6, -6, 31, 19],
            states: [
                "idle": QuiffAnim(ms: 450, loop: true, anchor: [0, 0], size: [16, 13], frames: [[0, 0], [17, 0], [34, 0]]),
                "working": QuiffAnim(ms: 200, loop: true, anchor: [2, 1], size: [20, 15], frames: [[0, 20], [21, 20]]),
                "done": QuiffAnim(ms: 300, loop: false, next: "idle", anchor: [0, 3], size: [16, 16], frames: [[0, 40], [17, 40]]),
                "waiting": QuiffAnim(ms: 400, loop: true, anchor: [0, 0], size: [16, 13], frames: [[0, 60]]),
            ]),
        compact: QuiffSizeSheet(box: [-5, 0, 30, 10], states: [:]))

    @Test func readsTheRealSpriteSheet() throws {
        let url = try #require(Bundle.main.url(forResource: "quiff-sprites", withExtension: "json"))
        let real = try QuiffSheet.decode(try Data(contentsOf: url))
        for state in QuiffState.allCases {
            #expect(real.full.states[state.rawValue] != nil, "full \(state.rawValue)")
            #expect(real.compact.states[state.rawValue] != nil, "compact \(state.rawValue)")
        }
        #expect(real.full.box == [-6, -6, 31, 19])
    }

    @Test func toolsPutQuiffInTheirState() {
        #expect(quiffToolState("terminal") == .command)
        #expect(quiffToolState("memory_save") == .memory)
        #expect(quiffToolState("read_file") == .reading)
        #expect(quiffToolState("browser_click") == .reading)
        #expect(quiffToolState("patch_file") == .working)
    }

    @Test func aTurnsEventsPickTheState() {
        var t = Transcript()
        #expect(t.quiffState() == .idle)
        t.startTurn(text: "go")
        #expect(t.quiffState() == .thinking)
        #expect(t.quiffState(memory: true) == .memory)
        t.apply(WireEvent("text_delta", seq: 1, ["text": "Hi"]))
        #expect(t.quiffState() == .writing)
        t.apply(WireEvent("tool_started", seq: 2, ["id": "a", "name": "terminal", "summary": "ls"]))
        #expect(t.quiffState() == .command)
        t.apply(WireEvent("approval_needed", seq: 3, ["id": "a", "reason": "x"]))
        #expect(t.quiffState() == .waiting)
        t.apply(WireEvent("tool_finished", seq: 4, ["id": "a"]))
        #expect(t.quiffState() == .thinking)
        t.apply(WireEvent("turn_error", seq: 5, ["message": "boom"]))
        t.apply(WireEvent("stream_end", seq: 6))
        #expect(t.quiffState() == .idle)
        #expect(t.quiffEndState == .error)
        #expect(t.toolTally.count == 1)
    }

    @Test func playsFramesWithARestBetweenIdleRounds() throws {
        let idle = try #require(sheet.full.states["idle"])
        #expect(quiffFrame(idle, elapsed: 0) == 0)
        #expect(quiffFrame(idle, elapsed: 460) == 1)
        #expect(quiffFrame(idle, elapsed: 1360) == 0)  // the next round
        #expect(quiffFrame(idle, elapsed: 1360, rest: 2600) == 0)  // resting on the first frame
        #expect(quiffFrame(idle, elapsed: 1350 + 2600 + 460, rest: 2600) == 1)
        let done = try #require(sheet.full.states["done"])
        #expect(quiffFrame(done, elapsed: 310) == 1)
        #expect(quiffFrame(done, elapsed: 600) == nil)
    }

    @Test func aStateShowsAtLeastItsDwellAndWaitingNeverWaits() {
        var s = QuiffShowing(state: .idle, since: 0)
        s = s.ask(.working, now: 100)  // idle has had 100 ms: working waits
        #expect(s.state == .idle)
        #expect(s.pending == .working)
        s = s.ask(.done, now: 200)  // asked for after working
        #expect(s.next == .done)
        var settled = s.settle(sheet, size: .full, now: 650)
        #expect(settled.state == .working)
        #expect(settled.pending == .done)
        settled = settled.settle(sheet, size: .full, now: 1250)
        #expect(settled.state == .done)
        // done plays once (2 x 300 ms) and becomes idle
        #expect(settled.settle(sheet, size: .full, now: 1900).state == .idle)
        #expect(QuiffShowing(state: .idle, since: 0).ask(.waiting, now: 10).state == .waiting)
    }

    @Test func drawsEveryStateInTheSameBox() {
        let idle = sheet.offset(.full, .idle)
        let working = sheet.offset(.full, .working)
        #expect(idle.x == 6 && idle.y == 6)
        #expect(working.x == 4 && working.y == 5)
    }

    @Test func garyStaysOrangeAndOtherAgentsGetTheirColour() {
        #expect(agentPalette("#f2902b", base: sheet.palette) == sheet.palette)
        #expect(agentPalette(nil, base: sheet.palette) == sheet.palette)
        #expect(agentPalette("not a colour", base: sheet.palette) == sheet.palette)
        let purple = agentPalette("#8f78f0", base: sheet.palette)
        #expect(purple["O"] != sheet.palette["O"])
        #expect(purple["K"] == "#111111")
        // too dark to read on the dark ground: lifted
        let dark = agentPalette("#101040", base: sheet.palette)
        let body = rgb(dark["O"]!)!
        #expect(max(body.0, body.1, body.2) > 0x60)
    }

    @Test func recoloursOnlyTheBodyPixels() {
        var pixels: [UInt8] = [
            0xE8, 0x74, 0x3B, 255,  // body
            0xE9, 0x75, 0x3A, 255,  // body, one step off after decoding
            0x11, 0x11, 0x11, 255,  // eye
            0xE8, 0x74, 0x3B, 0,  // transparent
        ]
        recolor(&pixels, from: sheet.palette, to: agentPalette("#5bd68a", base: sheet.palette))
        let green = rgb(agentPalette("#5bd68a", base: sheet.palette)["O"]!)!
        #expect(Array(pixels[0..<3]) == [green.0, green.1, green.2])
        #expect(Array(pixels[4..<7]) == [green.0, green.1, green.2])
        #expect(Array(pixels[8..<11]) == [0x11, 0x11, 0x11])
        #expect(Array(pixels[12..<15]) == [0xE8, 0x74, 0x3B])
    }
}

@Suite("Markdown, pairing, files and words")
struct MiscTests {
    @Test func splitsMarkdownIntoBlocks() {
        let blocks = markdownBlocks(
            """
            # Plan

            Two **steps**:

            1. Read `a.txt`
            2. Write it

            - one
            - two

            > a quote

            ```swift
            let x = 1
            ```

            | a | b |
            |---|---|
            | 1 | 2 |

            ---
            ```bash
            still streaming
            """)
        #expect(
            blocks == [
                .heading(level: 1, text: "Plan"),
                .paragraph("Two **steps**:"),
                .list(ordered: true, start: 1, items: ["Read `a.txt`", "Write it"]),
                .list(ordered: false, start: 1, items: ["one", "two"]),
                .quote("a quote"),
                .code(language: "swift", text: "let x = 1"),
                .table(header: ["a", "b"], rows: [["1", "2"]]),
                .rule,
                .code(language: "bash", text: "still streaming"),
            ])
    }

    @Test func pairingLinksGoBothWays() {
        let connection = Connection(url: "https://gary.example.com", token: "abc+/=123")
        let link = pairingLink(connection)
        #expect(link.hasPrefix("gary://connect?url=https%3A%2F%2Fgary.example.com&token="))
        #expect(parsePairing(link) == connection)
        #expect(parsePairing(#"{"url":"http://10.0.0.2:7317","token":"t"}"#) == Connection(url: "http://10.0.0.2:7317", token: "t"))
        #expect(parsePairing("https://example.com") == nil)
        #expect(parsePairing("gary://connect?url=x") == nil)
    }

    @Test func checksFilesTheWayGaryServeDoes() {
        #expect(attachKind(name: "IMG_1.HEIC", type: "image/jpeg") == .image)
        #expect(attachKind(name: "report.pdf", type: "") == .pdf)
        #expect(attachKind(name: "main.swift", type: "") == .text)
        #expect(attachKind(name: "archive.zip", type: "application/zip") == .file)
        #expect(refuseFile(name: "a.txt", size: 0, type: "text/plain", count: 0) == "a.txt is empty.")
        #expect(refuseFile(name: "big.png", size: 6 * 1024 * 1024, type: "image/png", count: 0) == "big.png is 6.0 MB; images can be at most 5 MB.")
        #expect(refuseFile(name: "a.txt", size: 10, type: "text/plain", count: 10) == "At most 10 files per message.")
        #expect(refuseFile(name: "a.txt", size: 10, type: "text/plain", count: 1) == nil)
        let scaled = scaledSize(width: 4032, height: 3024)
        #expect(scaled.0 == 2048)
        #expect(scaled.1 == 1536)
        #expect(scaledSize(width: 800, height: 600).0 == 800)
    }

    @Test func saysNumbersAndTimesShortly() {
        #expect(compactNumber(950) == "950")
        #expect(compactNumber(1400) == "1.4 k")
        #expect(compactNumber(12_400) == "12 k")
        #expect(compactNumber(1_400_000) == "1.4 M")
        #expect(duration(0.05) == "<0.1s")
        #expect(duration(4.25) == "4.2s" || duration(4.25) == "4.3s")
        #expect(duration(252) == "4m 12s")
        #expect(duration(7500) == "2h 5m")
        #expect(sizeText(812) == "812 B")
        #expect(sizeText(34 * 1024) == "34 kB")
        let now = Date(timeIntervalSince1970: 1_000_000)
        #expect(ago(1_000_000 - 30, now: now) == "now")
        #expect(ago(1_000_000 - 300, now: now) == "5m")
        #expect(ago(1_000_000 - 7200, now: now) == "2h")
        #expect(ago(1_000_000 - 100_000, now: now) == "yesterday")
    }

    @Test func motionFollowsTheSettingAndTheSystem() {
        #expect(MotionSetting.full.allows(systemReduced: true))
        #expect(!MotionSetting.system.allows(systemReduced: true))
        #expect(MotionSetting.system.allows(systemReduced: false))
        #expect(!MotionSetting.reduced.allows(systemReduced: false))
    }

    @Test func keepsTheConnectionInTheKeychain() throws {
        let store = ConnectionStore(accessGroup: nil, account: "test-\(UUID().uuidString)")
        defer { try? store.clear() }
        #expect(store.load() == nil)
        try store.save(Connection(url: "https://gary.test", token: "secret-1"))
        #expect(store.load() == Connection(url: "https://gary.test", token: "secret-1"))
        try store.save(Connection(url: "https://gary.test", token: "secret-2"))
        #expect(store.load()?.token == "secret-2")
        try store.clear()
        #expect(store.load() == nil)
    }

    @Test func fallsBackWhenTheBuildHasNoKeychainGroup() throws {
        // In CI the app is not signed, so the shared group is not in its entitlements.
        let store = ConnectionStore(accessGroup: "XXXXXXXXXX.com.example.gary.shared", account: "test-\(UUID().uuidString)")
        defer { try? store.clear() }
        try store.save(Connection(url: "https://gary.test", token: "t"))
        #expect(store.load()?.token == "t")
    }
}
