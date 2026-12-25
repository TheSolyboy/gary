import XCTest

/// The one orchestrator of a Gary at API 37 to 39 (many: OrchestratorsUITests) in the real app
/// against the fake gary serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without it the tests skip): it stands
/// under Home in the side bar, as Gary's own row with no Pin in its menu, Home's message lands in it, and hidden it is
/// gone and Home starts a new chat.
final class OrchestratorUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(
            request("GET", "/v1/health").contains("\"ok\""), "the fake gary serve is not running on 127.0.0.1:7517")
        _ = request("POST", "/v1/_fake", #"{"api": 39}"#)
        show(true)
    }

    override func tearDownWithError() throws {
        show(true)
        _ = request("POST", "/v1/_fake", #"{"api": 44}"#)
    }

    @MainActor
    func testItHasItsOwnRowInTheSideBarWithoutPin() throws {
        let app = launch(page: "sidebar")
        let main = app.descendants(matching: .any).matching(identifier: "session-main").firstMatch
        XCTAssertTrue(main.waitForExistence(timeout: 60), "no orchestrator in the side bar")
        let other = app.descendants(matching: .any).matching(identifier: "session-row").firstMatch
        XCTAssertTrue(other.waitForExistence(timeout: 10), "no other chat in the side bar")
        XCTAssertLessThan(main.frame.minY, other.frame.minY, "it is not first")
        XCTAssertGreaterThan(main.frame.minY, app.buttons["sidebar-home"].frame.minY, "it is not under Home")
        main.press(forDuration: 1.2)
        XCTAssertTrue(app.buttons["Delete"].waitForExistence(timeout: 8), "no menu")
        XCTAssertFalse(app.buttons["Pin"].exists, "Pin is in its menu")
        keep(app, "orchestrator-menu")
    }

    /// Home's list of sessions is below the screen's edge, where screenshots.sh cannot scroll.
    @MainActor
    func testItIsFirstInHomesList() throws {
        let app = launch(page: "home")
        XCTAssertTrue(app.buttons["home-send"].waitForExistence(timeout: 60), "Home did not open")
        let main = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Main thread")).firstMatch
        for _ in 0..<6 where !(main.exists && main.isHittable) { app.swipeUp() }
        XCTAssertTrue(main.waitForExistence(timeout: 10), "no orchestrator on Home")
        app.swipeUp()
        keep(app, "home-sessions")
        // the pinned chat comes next; its title is on Continue, above the list, too
        let pinned = app.staticTexts.matching(NSPredicate(format: "label == %@", "Why is the backup job slow?"))
        let lowest = pinned.allElementsBoundByIndex.map(\.frame.minY).max() ?? 0
        XCTAssertLessThan(main.frame.minY, lowest, "it is not first")
    }

    @MainActor
    func testHomeWritesToItAndToANewChatWhenItIsHidden() throws {
        let before = messages()
        try sendFromHome("Look after the backup today")
        XCTAssertEqual(messages(), before + 1, "Home's message did not land in the orchestrator")

        show(false)
        let app = try sendFromHome("Something of its own")
        XCTAssertEqual(messages(), before + 1, "a hidden orchestrator got Home's message")
        app.buttons["sidebar"].tap()
        XCTAssertTrue(app.buttons["sidebar-home"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["Something of its own"].firstMatch.waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["session-main"].exists, "it is hidden but listed")
        for id in newChats() { _ = request("DELETE", "/v1/sessions/\(id)") }
    }

    @MainActor
    @discardableResult
    private func sendFromHome(_ words: String) throws -> XCUIApplication {
        let app = launch(page: "home")
        let composer = app.descendants(matching: .any).matching(identifier: "home-composer").firstMatch
        XCTAssertTrue(composer.waitForExistence(timeout: 60), "no composer on Home")
        composer.tap()
        composer.typeText(words)
        app.buttons["home-send"].tap()
        // the chat, with the message in it and the fake's answer
        let answer = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "Here is what I found.")).firstMatch
        XCTAssertTrue(answer.waitForExistence(timeout: 30), "no answer to \(words)")
        keep(app, "from-home-" + (words.hasPrefix("Look") ? "orchestrator" : "new-chat"))
        return app
    }

    @MainActor
    private func launch(page: String) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = [
            "-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token", "-garyPage", page,
        ]
        app.launch()
        return app
    }

    @MainActor
    private func keep(_ app: XCUIApplication, _ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    private func show(_ on: Bool) {
        _ = request("PATCH", "/v1/config", #"{"orchestrator": {"enabled": \#(on)}}"#)
    }

    /// How many messages the fake holds in the orchestrator.
    private func messages() -> Int {
        let json = try? JSONSerialization.jsonObject(with: Data(request("GET", "/v1/sessions/s-main").utf8)) as? [String: Any]
        return json?["message_count"] as? Int ?? -1
    }

    private func newChats() -> [String] {
        let json = try? JSONSerialization.jsonObject(with: Data(request("GET", "/v1/sessions?limit=200").utf8)) as? [String: Any]
        let rows = json?["sessions"] as? [[String: Any]] ?? []
        return rows.compactMap { $0["id"] as? String }.filter { $0.hasPrefix("s-new-") }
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
