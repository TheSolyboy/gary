import XCTest

/// The swipe that opens the side bar gives way to what is under the finger: code and tables that
/// scroll sideways, and text that is being selected. Elsewhere, and from the edge, it opens.
///
/// Against the fake gary serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without it the tests
/// skip), whose `_fake {"long": true}` makes the chat s-wide.
final class SideSwipeUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = true
        try XCTSkipUnless(
            request("GET", "/v1/health").contains("\"ok\""), "the fake gary serve is not running on 127.0.0.1:7517")
        _ = request("POST", "/v1/_fake", #"{"long": true}"#)
    }

    override func tearDownWithError() throws {
        _ = request("POST", "/v1/_fake", #"{"long": false}"#)
    }

    @MainActor
    func testCodeAndTablesScrollAndTextIsSelectedInsteadOfTheSideBar() throws {
        let app = launch()
        for (what, words) in [("code", "rsync -a --delete"), ("table", "photos")] {
            let wide = text(app, words)
            XCTAssertTrue(wide.waitForExistence(timeout: 20), "no \(what)")
            let was = wide.frame.minX
            drag(app, at: wide, by: -180)
            XCTAssertLessThan(wide.frame.minX, was - 60, "the \(what) does not scroll")
            drag(app, at: wide, by: 120, from: 150)
            XCTAssertFalse(opened(app), "back in the \(what) opened the side bar")
            // all the way back, and once more at its start
            for _ in 0..<3 where !opened(app) { drag(app, at: wide, by: 180, from: 60) }
            XCTAssertFalse(opened(app), "at the start of the \(what) the side bar opened")
            XCTAssertEqual(wide.frame.minX, was, accuracy: 3, "the \(what) is not back at its start")
            if opened(app) { close(app) }
        }
        // a finger that rests on words selects them
        let words = text(app, "A paragraph to select in")
        drag(app, at: words, by: 190, resting: 0.9)
        XCTAssertFalse(opened(app), "selecting text opened the side bar")
        keep(app, "swipe-selected")
        if opened(app) { close(app) }
        // on from where it ended: on iOS 27 that is the handle at the end of what is selected. Before
        // it nothing is selected, a menu offers to copy all of it, and a swipe is a swipe
        guard #available(iOS 27, *) else { return }
        let screen = app.coordinate(withNormalizedOffset: .zero)
        let end = CGVector(dx: words.frame.minX + 230, dy: words.frame.minY + 14)
        screen.withOffset(end).press(forDuration: 0.02, thenDragTo: screen.withOffset(CGVector(dx: end.dx + 130, dy: end.dy + 4)))
        Thread.sleep(forTimeInterval: 0.8)
        XCTAssertFalse(opened(app), "the handle of the selection opened the side bar")
        keep(app, "swipe-handle")
    }

    @MainActor
    func testASwipeOverWordsAndFromTheEdgeOpensIt() throws {
        let app = launch()
        let words = text(app, "A paragraph to select in")
        XCTAssertTrue(words.waitForExistence(timeout: 20))
        drag(app, at: words, by: 220)
        XCTAssertTrue(opened(app, within: 4), "a swipe over words does not open the side bar")
        close(app)
        // from the edge also where there is code
        let y = text(app, "rsync -a --delete").frame.midY
        let screen = app.coordinate(withNormalizedOffset: .zero)
        screen.withOffset(CGVector(dx: 3, dy: y))
            .press(forDuration: 0.02, thenDragTo: screen.withOffset(CGVector(dx: 260, dy: y)))
        XCTAssertTrue(opened(app, within: 4), "a swipe from the edge does not open the side bar")
        close(app)
        // up and down is the chat's
        words.swipeUp(velocity: .slow)
        XCTAssertFalse(opened(app))
    }

    // --- helpers -----------------------------------------------------------------------------------

    @MainActor
    private func launch() -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = [
            "-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token", "-garySession", "s-wide",
        ]
        app.launch()
        return app
    }

    @MainActor
    private func text(_ app: XCUIApplication, _ words: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
    }

    /// A drag sideways that starts `from` points right of the left edge of what can be seen of it.
    @MainActor
    private func drag(_ app: XCUIApplication, at place: XCUIElement, by dx: CGFloat, from: CGFloat? = nil, resting: Double = 0.02) {
        let screen = app.coordinate(withNormalizedOffset: .zero)
        let x = max(place.frame.minX, 30) + (from ?? (dx < 0 ? 250 : 40))
        let start = CGVector(dx: x, dy: min(place.frame.minY + 10, place.frame.midY))
        screen.withOffset(start).press(
            forDuration: resting, thenDragTo: screen.withOffset(CGVector(dx: min(x + dx, app.frame.width - 6), dy: start.dy)))
        Thread.sleep(forTimeInterval: 0.8)
    }

    @MainActor
    private func opened(_ app: XCUIApplication, within seconds: Double = 0) -> Bool {
        let home = app.buttons["sidebar-home"].firstMatch
        return seconds > 0 ? home.waitForExistence(timeout: seconds) : home.exists
    }

    @MainActor
    private func close(_ app: XCUIApplication) {
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.97, dy: 0.5)).tap()
        let gone = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: app.buttons["sidebar-home"].firstMatch)
        _ = XCTWaiter().wait(for: [gone], timeout: 5)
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
