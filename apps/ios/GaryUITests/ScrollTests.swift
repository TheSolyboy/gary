import XCTest

/// The chat that went black: in a long chat (an orchestrator's, with pictures and long answers) a
/// message was sent, and the whole transcript was gone, somewhere further up. The app measures
/// itself (`ScrollProbe`, `-garyDemo scroll-probe`): how much of the readable part is covered by
/// messages, twenty times a second, whatever a loaded simulator needs for one look at the screen.
///
/// Against the fake gary serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without it the tests
/// skip), whose `_fake {"long": true}` makes such a chat.
final class ScrollTests: XCTestCase {
    /// The longest a full chat may show (almost) nothing, in ms: a frame or two while it moves.
    private let moment = 400

    override func setUpWithError() throws {
        continueAfterFailure = true
        try XCTSkipUnless(
            request("GET", "/v1/health").contains("\"ok\""), "the fake gary serve is not running on 127.0.0.1:7517")
        _ = request("POST", "/v1/_fake", #"{"long": true}"#)
    }

    override func tearDownWithError() throws {
        // what the app saw, for a test that failed
        if (testRun?.failureCount ?? 0) > 0, let all = try? String(contentsOfFile: "/tmp/gary-scroll-probe.log", encoding: .utf8) {
            let log = XCTAttachment(string: all)
            log.name = "scroll-probe"
            log.lifetime = .keepAlways
            add(log)
        }
        _ = request("POST", "/v1/_fake", #"{"long": false, "api": 45, "rate": 0}"#)
    }

    @MainActor
    func testSendingInALongChatShowsTheMessageAndTheAnswer() throws {
        try sends(in: "s-main")
    }

    @MainActor
    func testSendingInAnOrdinaryLongChat() throws {
        try sends(in: "s-long")
    }

    @MainActor
    private func sends(in session: String) throws {
        let app = launch(session)
        settled(app, "opened")
        let composer = field(app)
        focus(app, composer)
        settled(app, "keyboard up")
        for n in 1...4 {
            composer.typeText("Number \(n)")
            app.buttons["send"].firstMatch.tap()
            let during = wait(app, "send \(n)", for: 3) { $0["sent"] == 1 && $0["covered", default: 0] >= 20 }
            XCTAssertEqual(during["sent"], 1, "his message cannot be seen after send \(n)")
            waitUntilDone(app)
            settled(app, "answer \(n)")
            if n % 2 == 0, session == "s-main" {
                // his sessions report: the chat is read again
                _ = request("POST", "/v1/_fake", #"{"told": true}"#)
                Thread.sleep(forTimeInterval: 1.5)
                settled(app, "reported after \(n)")
            }
        }
        keep(app, "scroll-after-sends")
    }

    /// He scrolls up to read while an answer comes: what he reads stays where it is. The arrow, and
    /// a message of his own, bring him down to real messages.
    @MainActor
    func testReadingIsLeftAloneAndTheArrowLandsOnTheNewest() throws {
        let app = launch("s-long")
        settled(app, "opened")
        let composer = field(app)
        focus(app, composer)
        composer.typeText("Take your time")
        app.buttons["send"].firstMatch.tap()
        app.swipeDown(velocity: .fast)
        let before = wait(app, "reading", for: 0.4) { _ in false }
        XCTAssertEqual(before["bottom"], 0, "he could not scroll up: \(before)")
        waitUntilDone(app)
        let after = wait(app, "still reading", for: 1) { _ in false }
        XCTAssertGreaterThan(after["size", default: 0], before["size", default: 0], "no answer came meanwhile")
        XCTAssertLessThanOrEqual(abs(after["off", default: 0] - before["off", default: 0]), 4, "he was moved")
        app.buttons["scroll-to-bottom"].firstMatch.tap()
        settled(app, "the arrow")
        app.swipeDown(velocity: .fast)
        focus(app, composer)
        composer.typeText("And from up here")
        app.buttons["send"].firstMatch.tap()
        let sent = wait(app, "sent from above", for: 3) { $0["sent"] == 1 }
        XCTAssertEqual(sent["sent"], 1, "his message cannot be seen")
        waitUntilDone(app)
        settled(app, "answered")
    }

    /// Up through the whole chat: never black, no jumps when older messages come in, and its
    /// first message is there.
    @MainActor
    func testTheWholeChatCanBeReadUpToItsStart() throws {
        let app = launch("s-mid")
        settled(app, "opened")
        let first = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", "Message 1: ")).firstMatch
        var start = wait(app, "from here", for: 0) { _ in true }
        for n in 1...45 {
            app.swipeDown(velocity: .fast)
            let seen = wait(app, "up \(n)", for: 0) { _ in true }
            XCTAssertGreaterThanOrEqual(seen["covered", default: 0], 40, "black on the way up: \(seen)")
            XCTAssertEqual(seen["jumps"], start["jumps"], "it jumped: \(seen)")
            start = seen
            if seen["off", default: 1] <= 4 - seen["top", default: 0], first.exists { break }
        }
        XCTAssertTrue(first.exists, "the first message was not reached")
        keep(app, "scroll-first-message")
        app.buttons["scroll-to-bottom"].firstMatch.tap()
        settled(app, "down again")
    }

    /// Only the end of a very long chat is read when it is opened, and older messages as he scrolls
    /// up to them, without a jump. The times are printed, also those of an older Gary, which sends
    /// the whole chat.
    @MainActor
    func testAVeryLongChatOpensWithItsEnd() throws {
        for rounds in [10, 1500] {
            // on this machine, and at the 10 Mbit/s of a phone on the move
            for (api, rate) in [(44, 0), (45, 0), (44, 1_250_000), (45, 1_250_000)] where rate == 0 || rounds > 10 {
                _ = request("POST", "/v1/_fake", #"{"long": \#(rounds), "api": \#(api), "rate": \#(rate)}"#)
                let app = launch("s-long")
                settled(app, "\(rounds) rounds, API \(api)")
                let (times, read) = opening()
                print("Test open rounds=\(rounds) api=\(api) rate=\(rate) \(read) \(times)")
                if rounds == 1500 {
                    XCTAssertEqual(read.contains(" from 0"), api == 44, read)
                    if api == 45, rate > 0 { try readUp(app) }
                }
                app.terminate()
            }
        }
    }

    @MainActor
    private func readUp(_ app: XCUIApplication) throws {
        let start = wait(app, "from here", for: 0) { _ in true }
        var most = 0
        for n in 1...60 where most <= 60 {
            app.swipeDown(velocity: .fast)
            let seen = wait(app, "long up \(n)", for: 0) { _ in true }
            XCTAssertGreaterThanOrEqual(seen["covered", default: 0], 40, "black on the way up: \(seen)")
            XCTAssertEqual(seen["jumps"], start["jumps"], "it jumped: \(seen)")
            most = max(most, seen["rows", default: 0])
        }
        XCTAssertGreaterThan(most, 60, "no older messages came")
        app.buttons["scroll-to-bottom"].firstMatch.tap()
        settled(app, "down from far up")
    }

    /// A chat whose turn has worked for a while: all of that is there at once, at the bottom, and is
    /// not played again line by line.
    @MainActor
    func testAChatThatWorksOpensWithWhatItHasDone() throws {
        _ = request("POST", "/v1/_fake", #"{"replay": 300}"#)
        defer { _ = request("POST", "/v1/_fake", #"{"replay": 0}"#) }
        let app = launch("s-live")
        settled(app, "opened at work")
        let all = (try? String(contentsOfFile: "/tmp/gary-scroll-probe.log", encoding: .utf8)) ?? ""
        // how high the chat was, from its first messages until it got quiet
        var heights: [String] = []
        for line in all.split(separator: "\n") where line.hasPrefix("t=") && !line.contains("rows=0") {
            let size = line.split(separator: " ").first { $0.hasPrefix("size=") }.map(String.init) ?? ""
            if heights.last != size { heights.append(size) }
        }
        print("Test replay heights \(heights.count): \(heights.prefix(30))")
        XCTAssertLessThanOrEqual(heights.count, 6, "the turn was played again: \(heights.prefix(40))")
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'New 4.'")).firstMatch.waitForExistence(timeout: 20))
        settled(app, "went on")
    }

    /// From the app's account: ms from asking for the chat to its answer, to its transcript, and to
    /// messages on the screen; and what was read.
    private func opening() -> (times: String, read: String) {
        let all = (try? String(contentsOfFile: "/tmp/gary-scroll-probe.log", encoding: .utf8)) ?? ""
        var at: [String: Int] = [:]
        var read = ""
        for line in all.split(separator: "\n") {
            let words = line.split(separator: " ")
            if line.hasPrefix("# "), let ms = Int(words[1]) {
                if line.hasSuffix("open: asks") { at["asked"] = at["asked"] ?? ms }
                if line.contains(" messages from ") {
                    at["read"] = at["read"] ?? ms
                    if read.isEmpty { read = words.dropFirst(3).joined(separator: " ") }
                }
                if line.hasSuffix("open: made") { at["made"] = at["made"] ?? ms }
            } else if at["made"] != nil, at["drawn"] == nil, let t = words.first?.dropFirst(2), let ms = Int(t),
                let covered = words.dropFirst().first?.split(separator: "=").last.flatMap({ Int($0) }), covered > 50
            {
                at["drawn"] = ms
            }
        }
        let asked = at["asked"] ?? 0
        return (["read", "made", "drawn"].map { "\($0)=\((at[$0] ?? -1) - asked)ms" }.joined(separator: " "), read)
    }

    /// A short chat, the keyboard up and down, another chat and back, and the app away and back.
    @MainActor
    func testAShortChatAndComingBack() throws {
        let app = launch("s-tools")
        let short = wait(app, "short", for: 5) { $0["covered", default: 0] > 10 && $0["bottom"] == 1 }
        XCTAssertGreaterThan(short["covered", default: 0], 10, "\(short)")
        // and by the picture itself, whatever the app says of it
        XCTAssertGreaterThan(drawn(app, short), 10, "nothing is drawn: \(short)")
        XCTAssertFalse(app.buttons["scroll-to-bottom"].exists, "an arrow with nowhere to go")
        app.terminate()

        let long = launch("s-long")
        settled(long, "opened")
        focus(long, field(long))
        settled(long, "keyboard up")
        long.swipeDown(velocity: .slow)
        Thread.sleep(forTimeInterval: 1)
        if long.buttons["scroll-to-bottom"].firstMatch.exists { long.buttons["scroll-to-bottom"].firstMatch.tap() }
        settled(long, "keyboard down")
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: 3)
        long.activate()
        settled(long, "back from away")
        // away while he reads: he is still there
        long.swipeDown(velocity: .slow)
        let reading = wait(long, "reading", for: 1.5) { _ in false }
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: 3)
        long.activate()
        let still = wait(long, "still there", for: 4) { _ in false }
        XCTAssertLessThanOrEqual(abs(still["off", default: 0] - reading["off", default: 0]), 4, "he was moved")
        long.buttons["sidebar"].tap()
        let other = long.staticTexts["Why is the backup job slow?"].firstMatch
        XCTAssertTrue(other.waitForExistence(timeout: 15))
        other.tap()
        let switched = wait(long, "another chat", for: 6) { $0["bottom"] == 1 && $0["covered", default: 0] > 10 }
        XCTAssertGreaterThan(switched["covered", default: 0], 10, "\(switched)")
    }

    // --- helpers -----------------------------------------------------------------------------------

    @MainActor
    private func launch(_ session: String) -> XCUIApplication {
        let app = XCUIApplication()
        try? FileManager.default.removeItem(atPath: "/tmp/gary-scroll-probe.log")
        app.launchArguments = [
            "-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token", "-garySession", session, "-garyDemo",
            "scroll-probe",
        ]
        app.launch()
        // the first start on a new simulator is slow, and a look at the screen then can time out:
        // first the app's own account, which only an app that is not stuck goes on writing
        let end = Date().addingTimeInterval(90)
        while probe(app)["covered", default: 0] == 0, Date() < end { usleep(300_000) }
        let drawn = probe(app)
        XCTAssertGreaterThan(drawn["covered", default: 0], 0, "the chat was not drawn: \(drawn)")
        Thread.sleep(forTimeInterval: 3)
        XCTAssertGreaterThan(probe(app)["t", default: 0], drawn["t", default: 0], "the app is stuck: \(drawn)")
        XCTAssertTrue(field(app).waitForExistence(timeout: 60), "no composer")
        return app
    }

    @MainActor
    private func field(_ app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: "composer").firstMatch
    }

    /// A tap while the chat still moves only stops it: until the keyboard is there.
    @MainActor
    private func focus(_ app: XCUIApplication, _ composer: XCUIElement) {
        for _ in 0..<4 {
            composer.tap()
            if app.keyboards.firstMatch.waitForExistence(timeout: 4) { return }
        }
        XCTFail("no keyboard")
    }

    /// The probe's numbers now: the last line of the app's own account.
    @MainActor
    private func probe(_ app: XCUIApplication) -> [String: Int] {
        guard let all = try? String(contentsOfFile: "/tmp/gary-scroll-probe.log", encoding: .utf8),
            let line = all.split(separator: "\n").last(where: { !$0.hasPrefix("#") })
        else { return [:] }
        var out: [String: Int] = [:]
        for part in line.split(separator: " ") {
            let pair = part.split(separator: "=")
            if pair.count == 2, let value = Int(pair[1]) { out[String(pair[0])] = value }
        }
        return out
    }

    /// How much of the readable part has something drawn on it, in percent of its height, from a
    /// picture of the screen: what he sees.
    @MainActor
    private func drawn(_ app: XCUIApplication, _ seen: [String: Int]) -> Int {
        let picture = app.screenshot().image
        guard let image = picture.cgImage, let from = seen["from"], let to = seen["to"], to > from else { return 0 }
        let wide = Int(picture.size.width)
        let high = Int(picture.size.height)
        var pixels = [UInt8](repeating: 0, count: wide * high * 4)
        pixels.withUnsafeMutableBytes { bytes in
            let page = CGContext(
                data: bytes.baseAddress, width: wide, height: high, bitsPerComponent: 8, bytesPerRow: wide * 4,
                space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
            page?.draw(image, in: CGRect(x: 0, y: 0, width: wide, height: high))
        }
        let rows = max(0, from)..<min(high, to)
        let inked = rows.filter { y in
            let ground = (y * wide + 3) * 4
            return stride(from: 16, to: wide - 16, by: 2).contains { x in
                let at = (y * wide + x) * 4
                return (0..<3).reduce(0) { $0 + abs(Int(pixels[at + $1]) - Int(pixels[ground + $1])) } > 90
            }
        }
        let share = inked.count * 100 / max(1, rows.count)
        print("Test scroll drawn: \(share) % of \(rows)")
        return share
    }

    /// Look for `seconds`, or until `good`; the last look, and each one in the log.
    @MainActor
    private func wait(
        _ app: XCUIApplication, _ what: String, for seconds: Double, until good: ([String: Int]) -> Bool
    ) -> [String: Int] {
        let end = Date().addingTimeInterval(seconds)
        var seen = probe(app)
        while !good(seen), Date() < end {
            usleep(150_000)
            seen = probe(app)
        }
        print("Test scroll \(what): \(seen.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" }.joined(separator: " "))")
        return seen
    }

    /// At rest at the bottom: messages show, the last one right over the composer, and it was
    /// never black for more than a moment since his last message.
    @MainActor
    private func settled(_ app: XCUIApplication, _ what: String, file: StaticString = #filePath, line: UInt = #line) {
        let seen = wait(app, what, for: 6) {
            $0["covered", default: 0] >= 50 && $0["bottom"] == 1 && abs($0["gap", default: 999]) <= 80
        }
        let all = "\(what): \(seen)"
        XCTAssertGreaterThanOrEqual(seen["covered", default: 0], 50, "the chat is (almost) empty, \(all)", file: file, line: line)
        XCTAssertEqual(seen["bottom"], 1, "not at the bottom, \(all)", file: file, line: line)
        XCTAssertLessThanOrEqual(abs(seen["gap", default: 999]), 80, "the last message is not over the composer, \(all)", file: file, line: line)
        XCTAssertLessThanOrEqual(seen["worst", default: 9999], moment, "it was black for a while, \(all)", file: file, line: line)
        if seen["covered", default: 0] < 50 { keep(app, "scroll-black-" + what.replacingOccurrences(of: " ", with: "-")) }
    }

    @MainActor
    private func waitUntilDone(_ app: XCUIApplication) {
        Thread.sleep(forTimeInterval: 4)
        let stop = app.buttons["stop"].firstMatch
        let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: stop)
        _ = XCTWaiter().wait(for: [gone], timeout: 30)
    }

    @MainActor
    private func keep(_ app: XCUIApplication, _ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    private func request(_ method: String, _ path: String, _ body: String? = nil) -> String {
        var ask = URLRequest(url: URL(string: "http://127.0.0.1:7517" + path)!)
        ask.httpMethod = method
        ask.timeoutInterval = 5
        ask.setValue("Bearer ci-fake-token", forHTTPHeaderField: "Authorization")
        ask.httpBody = body.map { Data($0.utf8) }
        nonisolated(unsafe) var answer = ""
        let done = DispatchSemaphore(value: 0)
        URLSession.shared.dataTask(with: ask) { data, _, _ in
            answer = data.map { String(decoding: $0, as: UTF8.self) } ?? ""
            done.signal()
        }.resume()
        done.wait()
        return answer
    }
}
