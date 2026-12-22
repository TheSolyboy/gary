import XCTest

/// Compaction in the chat (API 32), driven through the real app against the fake gary serve
/// (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without it the tests skip): a press on the
/// context meter in the chat's sheet moves the mark and the daemon is told, a chat that is past
/// the mark says so, and only the chat that is being compacted shows the spinner.
final class CompactionMeterTests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    override func tearDown() {
        // the fake keeps its state between tests: back to where a fresh one is
        fake("PATCH", "/v1/config", #"{"compression": {"threshold": 0.5}}"#)
        fake("POST", "/v1/_fake", #"{"compacting": []}"#)
    }

    @MainActor
    func testPressingTheMeterMovesTheMarkAndSavesIt() throws {
        let app = launch(["-garySession", "s-long", "-garyDemo", "context"])
        let meter = app.descendants(matching: .any).matching(identifier: "compaction-threshold").firstMatch
        XCTAssertTrue(meter.waitForExistence(timeout: 15), "no context meter in the sheet")
        XCTAssertEqual(meter.label, "Compaction threshold")
        // the meter is drawn before the settings have come
        let shown = NSPredicate(format: "value == %@", "50 percent of the context window")
        let settled = XCTNSPredicateExpectation(predicate: shown, object: meter)
        XCTAssertEqual(
            XCTWaiter.wait(for: [settled], timeout: 10), .completed, "\(String(describing: meter.value))")
        meter.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.5)).tap()
        let moved = NSPredicate(format: "value == %@", "30 percent of the context window")
        expectation(for: moved, evaluatedWith: meter)
        waitForExpectations(timeout: 10)
        // it was saved: the fake holds 30 percent now, and the chat (60 percent used) is over it
        let saved = try fakeConfig()
        XCTAssertTrue(saved.contains(#""threshold": 0.3"#), saved)
        XCTAssertTrue(app.descendants(matching: .any)["compaction-over"].waitForExistence(timeout: 5))
        keep(app, "context-meter-saved")
    }

    @MainActor
    func testOnlyTheChatThatIsCompactedShowsTheSpinner() throws {
        fake("POST", "/v1/_fake", #"{"compacting": ["s-compacting"]}"#)
        let busy = launch(["-garySession", "s-compacting"])
        XCTAssertTrue(
            busy.descendants(matching: .any)["chat-compacting"].waitForExistence(timeout: 15),
            "the chat that is being compacted shows nothing")
        keep(busy, "compacting-chat")
        busy.terminate()
        let other = launch(["-garySession", "s-tools"])
        XCTAssertTrue(other.buttons["choice-chip"].waitForExistence(timeout: 15))
        sleep(2)  // the watch stream has said what it knows by now
        XCTAssertFalse(
            other.descendants(matching: .any)["chat-compacting"].exists,
            "another chat shows the spinner")
        keep(other, "other-chat-not-compacting")
    }

    // --- helpers -------------------------------------------------------------------------------

    @MainActor
    private func keep(_ app: XCUIApplication, _ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    @MainActor
    private func launch(_ more: [String]) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token"] + more
        app.launch()
        return app
    }

    private final class Answer: @unchecked Sendable {
        var text = ""
    }

    private func request(_ method: String, _ path: String, _ body: String?) -> String {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:7517" + path)!)
        request.httpMethod = method
        if let body { request.httpBody = Data(body.utf8) }
        request.setValue("Bearer ci-fake-token", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let done = DispatchSemaphore(value: 0)
        let answer = Answer()
        URLSession.shared.dataTask(with: request) { data, _, _ in
            answer.text = data.map { String(decoding: $0, as: UTF8.self) } ?? ""
            done.signal()
        }.resume()
        _ = done.wait(timeout: .now() + 10)
        return answer.text
    }

    @discardableResult
    private func fake(_ method: String, _ path: String, _ body: String) -> String {
        request(method, path, body)
    }

    /// GET /v1/config as the fake sends it, for the saved threshold.
    private func fakeConfig() throws -> String {
        let text = request("GET", "/v1/config", nil)
        XCTAssertFalse(text.isEmpty)
        return text
    }

    private func fakeDaemonIsUp() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:7517/v1/health"),
            let data = try? Data(contentsOf: url)
        else { return false }
        return String(decoding: data, as: UTF8.self).contains("\"ok\"")
    }
}
