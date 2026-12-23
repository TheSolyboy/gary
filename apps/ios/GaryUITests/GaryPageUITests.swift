import XCTest

/// An orchestrator's page, its sheet and a session it made, "finished, not seen yet", and the group
/// in the side bar of a Gary below API 40 (docs/design/orchestrator.md) in the real app against the fake gary serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without
/// it the tests skip): the page, the strip and its sheet, a session he made and the way back, his
/// group in the side bar, and the green mark that goes when the chat is opened.
final class GaryPageUITests: XCTestCase {
    private let finished = "Finished, not seen yet"

    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(
            request("GET", "/v1/health").contains("\"ok\""), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    override func tearDownWithError() throws {
        fake(#"{"api": 43, "crew": "off"}"#)
        for id in ["s-files", "s-tools"] { _ = request("POST", "/v1/sessions/\(id)/seen", "{}") }
        for id in newChats() { _ = request("DELETE", "/v1/sessions/\(id)") }
    }

    @MainActor
    func testThePageTheSheetASessionAndTheWayBack() throws {
        fake(#"{"crew": "on"}"#)
        let app = launch(page: "gary")
        XCTAssertTrue(any(app, "gary-page").waitForExistence(timeout: 60), "his page has no name at the top")
        XCTAssertFalse(app.buttons["choice-chip"].exists, "his page has a chat's title")
        XCTAssertTrue(app.buttons["crew-card-answered"].firstMatch.waitForExistence(timeout: 10), "no card of an answer")
        XCTAssertTrue(app.buttons["crew-card-waits"].firstMatch.exists, "no card of a session that waits")

        let strip = app.buttons["crew-strip"].firstMatch
        XCTAssertTrue(strip.waitForExistence(timeout: 10), "no strip over the message field")
        // two wait and one failed unseen
        XCTAssertTrue(strip.label.contains("3 wait on you, 1 working, 2 idle"), strip.label)
        keep(app, "gary-page")
        strip.tap()
        let rows = app.buttons.matching(identifier: "crew-session")
        XCTAssertTrue(rows.firstMatch.waitForExistence(timeout: 10), "the sheet has no sessions")
        XCTAssertEqual(rows.firstMatch.value as? String, "Waiting on you", "what waits is not first")
        keep(app, "gary-sheet")

        let backup = rows.matching(NSPredicate(format: "label CONTAINS %@", "Fix the nightly backup")).firstMatch
        for _ in 0..<4 where !(backup.exists && backup.isHittable) { app.swipeUp() }
        XCTAssertEqual(backup.value as? String, finished)
        backup.tap()
        XCTAssertTrue(any(app, "made-by-gary").waitForExistence(timeout: 15), "it does not say who made it")
        XCTAssertTrue(any(app, "from-gary").exists, "his message is not marked as his")
        keep(app, "gary-session")
        XCTAssertTrue(waitUntil { self.unread("s-made-backup") == false }, "opened, and still unread")

        app.buttons["back-to-gary"].tap()
        XCTAssertTrue(any(app, "gary-page").waitForExistence(timeout: 15), "the way back does not lead to his page")
        XCTAssertTrue(app.buttons["sidebar"].exists)
    }

    @MainActor
    func testBelowAPI40HisSessionsAreAGroupInTheSideBar() throws {
        fake(#"{"api": 39, "crew": "on"}"#)
        let app = launch(page: "sidebar")
        let main = app.buttons["session-main"].firstMatch
        XCTAssertTrue(main.waitForExistence(timeout: 60), "no row for Gary's page")
        XCTAssertTrue(waitUntil { main.label.contains("2 waiting on you") }, main.label)
        let more = app.buttons["made-more"].firstMatch
        for _ in 0..<4 where !(more.exists && more.isHittable) { app.swipeUp() }
        XCTAssertTrue(more.exists, "the group shows no \"1 more\"")
        // iOS 18 can leave it under the group's heading, where it counts as hittable all the same
        let heading = any(app, "made-new")
        for _ in 0..<3 where heading.exists && more.frame.minY < heading.frame.maxY + 8 {
            let middle = app.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.5))
            middle.press(
                forDuration: 0.05, thenDragTo: middle.withOffset(CGVector(dx: 0, dy: 120)),
                withVelocity: .slow, thenHoldForDuration: 0.2)
        }
        XCTAssertEqual(more.label, "1 more")
        keep(app, "gary-group")
        more.tap()
        XCTAssertTrue(waitUntil { more.label == "Fewer" })
        // the scroll to "1 more" may have taken the group's first rows out of the list
        let backup = row(app, "Fix the nightly backup")
        for _ in 0..<3 where !backup.exists { app.swipeDown(velocity: .slow) }
        XCTAssertTrue(backup.exists, "the group does not show the finished session")
        XCTAssertEqual(backup.value as? String, finished)
        // from the list it is an ordinary chat: the side bar's button, not the way back. (The row
        // that "1 more" uncovered: the first ones may lie under the group's own heading now.)
        let notes = row(app, "Write the release notes")
        XCTAssertTrue(notes.waitForExistence(timeout: 5))
        for _ in 0..<3 where !notes.isHittable { app.swipeUp() }
        notes.tap()
        XCTAssertTrue(any(app, "made-by-gary").waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["sidebar"].exists)
        XCTAssertFalse(app.buttons["back-to-gary"].exists)
    }

    @MainActor
    func testFinishedIsGreenUntilTheChatIsOpened() throws {
        fake(#"{"ended": "s-files"}"#)
        fake(#"{"ended": "s-tools", "error": true}"#)
        let app = launch(page: "sidebar")
        XCTAssertTrue(app.buttons["sidebar-home"].waitForExistence(timeout: 60))
        let failed = row(app, "Why is the backup job slow?")
        let done = row(app, "What does this receipt say?")
        for _ in 0..<4 where !failed.exists { app.swipeUp() }
        XCTAssertEqual(failed.value as? String, "Ended with an error, not seen yet")
        for _ in 0..<4 where !(done.exists && done.isHittable) { app.swipeUp() }
        XCTAssertEqual(done.value as? String, finished)
        keep(app, "finished-not-seen")
        done.tap()
        XCTAssertTrue(waitUntil { self.unread("s-files") == false }, "opened, and still unread")
        XCTAssertEqual(unread("s-tools"), true, "a chat nobody opened was marked seen")

        app.buttons["sidebar"].tap()
        XCTAssertTrue(app.buttons["sidebar-home"].waitForExistence(timeout: 10))
        for _ in 0..<4 where !(done.exists && done.isHittable) { app.swipeUp() }
        XCTAssertTrue(waitUntil { (done.value as? String ?? "") != self.finished }, "the mark did not go")
    }

    /// The chat is open, but the side bar covers it when its turn ends: it is marked until the
    /// chat shows again.
    @MainActor
    func testATurnThatEndsBehindTheSideBarWaitsUntilTheChatShows() throws {
        let app = launch(page: nil)
        let composer = any(app, "composer")
        XCTAssertTrue(composer.waitForExistence(timeout: 60))
        composer.tap()
        composer.typeText("Look behind the bar")
        app.buttons["send"].tap()
        XCTAssertTrue(app.buttons["stop"].waitForExistence(timeout: 10), "no turn runs")
        app.buttons["sidebar"].tap()
        let mine = row(app, "Look behind the bar")
        for _ in 0..<4 where !(mine.exists && mine.isHittable) { app.swipeUp() }
        XCTAssertTrue(waitUntil(20) { (mine.value as? String) == self.finished }, "it ended unseen and has no mark")
        keep(app, "finished-behind-the-side-bar")
        let id = try XCTUnwrap(newChats().first)
        XCTAssertEqual(unread(id), true)
        mine.tap()
        XCTAssertTrue(waitUntil { self.unread(id) == false }, "it shows, and is still unread")
    }

    // --- helpers -------------------------------------------------------------------------------

    @MainActor
    private func launch(page: String?) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token"]
        if let page { app.launchArguments += ["-garyPage", page] }
        app.launch()
        return app
    }

    @MainActor
    private func any(_ app: XCUIApplication, _ id: String) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: id).firstMatch
    }

    @MainActor
    private func row(_ app: XCUIApplication, _ title: String) -> XCUIElement {
        app.buttons.matching(identifier: "session-row")
            .matching(NSPredicate(format: "label CONTAINS %@", title)).firstMatch
    }

    @MainActor
    private func waitUntil(_ seconds: Double = 12, _ holds: () -> Bool) -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while Date() < end {
            if holds() { return true }
            RunLoop.current.run(until: Date().addingTimeInterval(0.3))
        }
        return holds()
    }

    @MainActor
    private func keep(_ app: XCUIApplication, _ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    private func fake(_ body: String) {
        _ = request("POST", "/v1/_fake", body)
    }

    private func sessions() -> [[String: Any]] {
        let json = try? JSONSerialization.jsonObject(with: Data(request("GET", "/v1/sessions?limit=200").utf8)) as? [String: Any]
        return json?["sessions"] as? [[String: Any]] ?? []
    }

    /// Asked of the session itself: an orchestrator's sessions are in no list.
    private func unread(_ id: String) -> Bool? {
        let json = try? JSONSerialization.jsonObject(with: Data(request("GET", "/v1/sessions/\(id)").utf8)) as? [String: Any]
        return json?["unread"] as? Bool
    }

    private func newChats() -> [String] {
        sessions().compactMap { $0["id"] as? String }.filter { $0.hasPrefix("s-new-") }
    }

    private final class Answer: @unchecked Sendable {
        var text = ""
    }

    private func request(_ method: String, _ path: String, _ body: String? = nil) -> String {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:7517" + path)!)
        request.httpMethod = method
        request.httpBody = body.map { Data($0.utf8) }
        request.setValue("Bearer ci-fake-token", forHTTPHeaderField: "Authorization")
        let done = DispatchSemaphore(value: 0)
        let answer = Answer()
        URLSession.shared.dataTask(with: request) { data, _, _ in
            answer.text = data.map { String(decoding: $0, as: UTF8.self) } ?? ""
            done.signal()
        }.resume()
        _ = done.wait(timeout: .now() + 10)
        return answer.text
    }
}
