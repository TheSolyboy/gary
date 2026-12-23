import XCTest

/// Fork in a chat's menu in the side bar (docs/design/fork.md), driven through the real app
/// against the fake gary serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without it the
/// tests skip):
///
/// - a long press on a chat shows Fork beside Pin, and Fork opens the new chat, which says where
///   it came from;
/// - while a turn runs in a chat (the fake's s-live), its Fork is there but cannot be pressed, and
///   the menu says why.
///
/// The pictures it keeps (fork-menu, fork-menu-running, forked-chat) are the iPhone's session menu
/// with Fork: a launch argument cannot open a context menu, so screenshots.sh cannot take them.
final class ForkMenuTests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    override func tearDownWithError() throws {
        // the forks a test made go, so the other tests see the fake's own chats
        for id in forks() { _ = request("DELETE", "/v1/sessions/\(id)") }
    }

    @MainActor
    func testForkInAChatsMenuOpensTheNewChat() throws {
        let app = launch()
        let row = app.staticTexts["Why is the backup job slow?"].firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 60), "no chat in the side bar")
        row.press(forDuration: 1.2)
        let fork = forkItem(app)
        XCTAssertTrue(fork.waitForExistence(timeout: 8), "no Fork in the chat's menu")
        XCTAssertTrue(app.buttons["Unpin"].exists || app.buttons["Pin"].exists, "no Pin beside Fork")
        XCTAssertTrue(fork.isEnabled, "Fork is disabled in a chat that can be forked")
        keep(app, "fork-menu")

        let before = forks().count
        fork.tap()
        let origin = app.descendants(matching: .any).matching(identifier: "forked-from").firstMatch
        XCTAssertTrue(origin.waitForExistence(timeout: 15), "the fork did not open")
        XCTAssertEqual(forks().count, before + 1)
        keep(app, "forked-chat")
    }

    @MainActor
    func testAForkStandsUnderItsOriginalAndFoldsAway() throws {
        XCTAssertTrue(request("POST", "/v1/sessions/s-tools/fork").contains("(fork)"), "no fork was made")
        let app = launch()
        let fold = app.buttons["session-forks"].firstMatch
        XCTAssertTrue(fold.waitForExistence(timeout: 60), "the original has no chevron")
        let original = app.staticTexts["Why is the backup job slow?"].firstMatch
        let fork = app.staticTexts["Why is the backup job slow? (fork)"].firstMatch
        for _ in 0..<4 where !(fork.exists && fork.isHittable) { app.swipeUp() }
        XCTAssertTrue(fork.exists, "the fork is not in the list")
        XCTAssertGreaterThan(fork.frame.minX, original.frame.minX + 10, "the fork is not set in")
        XCTAssertLessThan(fork.frame.minY - original.frame.maxY, 60, "the fork is not right under it")
        keep(app, "fork-under-its-original")
        fold.tap()
        let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: fork)
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 5), .completed, "it did not fold away")
        fold.tap()
        XCTAssertTrue(fork.waitForExistence(timeout: 5), "it did not come back")
    }

    @MainActor
    func testForkIsDisabledAndSaysWhyWhileATurnRuns() throws {
        let app = launch()
        let row = app.staticTexts["Clean up the old Docker images"].firstMatch
        XCTAssertTrue(
            app.staticTexts["Why is the backup job slow?"].firstMatch.waitForExistence(timeout: 60), "no chats")
        // below the orchestrator and the pinned chat it starts under the screen's edge
        for _ in 0..<4 where !(row.exists && row.isHittable) { app.swipeUp() }
        XCTAssertTrue(row.waitForExistence(timeout: 10), "no running chat in the side bar")
        row.press(forDuration: 1.2)
        let fork = forkItem(app)
        XCTAssertTrue(fork.waitForExistence(timeout: 8), "no Fork in the running chat's menu")
        keep(app, "fork-menu-running")
        XCTAssertFalse(fork.isEnabled, "Fork can be pressed while a turn runs")
        // the reason is the item's subtitle ("A turn is running. Fork when it ends."), which iOS
        // draws under the title but leaves out of the item's accessibility label: the item is a
        // line taller than Pin's (seen in the picture fork-menu-running)
        let pin = app.buttons["Pin"].firstMatch
        XCTAssertTrue(pin.exists, "no Pin beside Fork")
        XCTAssertGreaterThan(
            fork.frame.height, pin.frame.height * 1.4,
            "Fork has no second line under it (\(fork.frame.height) against Pin's \(pin.frame.height))")
        let before = forks().count
        fork.press(forDuration: 0.2)
        sleep(1)
        XCTAssertEqual(forks().count, before, "a disabled Fork made a fork")
    }

    @MainActor
    private func launch() -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = [
            "-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token", "-garyPage", "sidebar",
        ]
        app.launch()
        return app
    }

    /// Fork in the open menu: by its identifier, else by its words.
    @MainActor
    private func forkItem(_ app: XCUIApplication) -> XCUIElement {
        let byID = app.buttons["session-fork"].firstMatch
        if byID.waitForExistence(timeout: 4) { return byID }
        return app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Fork")).firstMatch
    }

    @MainActor
    private func keep(_ app: XCUIApplication, _ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// The ids of the forks the fake holds now.
    private func forks() -> [String] {
        let text = request("GET", "/v1/sessions?limit=200")
        guard let json = try? JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any],
            let rows = json["sessions"] as? [[String: Any]]
        else { return [] }
        return rows.compactMap { $0["id"] as? String }.filter { $0.hasPrefix("s-fork-") }
    }

    private final class Answer: @unchecked Sendable {
        var text = ""
    }

    private func request(_ method: String, _ path: String) -> String {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:7517" + path)!)
        request.httpMethod = method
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

    private func fakeDaemonIsUp() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:7517/v1/health"),
            let data = try? Data(contentsOf: url)
        else { return false }
        return String(decoding: data, as: UTF8.self).contains("\"ok\"")
    }
}
