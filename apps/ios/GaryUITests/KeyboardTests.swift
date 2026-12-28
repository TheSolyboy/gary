import XCTest

/// The keyboard bug Alex hit on build 2 (round 3): focus the composer, open the side bar, open
/// a page, come back. The keyboard stayed up, and back on the chat the composer sat under it with
/// the headline cut off. Now the keyboard goes down before anything covers the chat, and the
/// composer must be on screen (above the keyboard if one is up) after every way back.
///
/// Runs against the fake gary serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517), which CI
/// starts before `xcodebuild test`; without it the tests skip.
final class KeyboardTests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    @MainActor
    func testTheSideBarPutsTheKeyboardAway() throws {
        let app = launch()
        let composer = composerField(app)
        XCTAssertTrue(composer.waitForExistence(timeout: 10))
        composer.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))

        app.buttons["sidebar"].tap()
        XCTAssertTrue(waitForNoKeyboard(app), "the keyboard stayed up over the side bar")
    }

    /// The keyboard goes when the side bar opens, stays away while a page is pushed, and back
    /// on the chat the composer sits right above it again.
    ///
    /// "Gone" is read from the app's own clock (`KeyboardProbe`, started with `-garyDemo
    /// keyboard-probe`), not by looking at the screen: on CI one look takes between 0.2 and 2.3
    /// seconds, which is how the old three second wait failed with "the keyboard stayed up over
    /// sidebar-jobs" while the app had put it away. Measured on CI over ten pushes, every page,
    /// motion on and still: the keyboard starts to go 25 to 50 ms after the tap on the side
    /// bar's button and is gone 0.5 to 0.9 s after it, two seconds before the page is pushed.
    @MainActor
    func testTheComposerIsThereAfterAPageAndBack() throws {
        let app = launch(["-garyDemo", "keyboard-probe"])
        let composer = composerField(app)
        XCTAssertTrue(composer.waitForExistence(timeout: 15))
        composer.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 10))
        waitUntilUp(app)
        for page in ["sidebar-jobs", "sidebar-settings", "sidebar-skills", "sidebar-home"] {
            app.buttons["sidebar"].tap()
            let row = app.buttons[page].firstMatch
            XCTAssertTrue(row.waitForExistence(timeout: 10), "no \(page) in the side bar")
            row.tap()
            // the app's own account of it, from the tap on the side bar's button to the page
            let events = try keyboardEvents(app, since: "sidebar", until: "show")
            let went = events.first { $0.word == "didHide" }
            XCTAssertNotNil(went, "the keyboard stayed up over \(page): \(events)")
            XCTAssertLessThan(went?.ms ?? 0, 3000, "the keyboard took too long to go before \(page): \(events)")
            XCTAssertFalse(events.contains { $0.word == "willShow" }, "the keyboard came back over \(page): \(events)")
            print("Test timing keyboard page=\(page) gone after \(went?.ms ?? -1) ms \(events.map { "\($0.word)@\($0.ms)" })")

            app.navigationBars.buttons.element(boundBy: 0).tap()
            XCTAssertTrue(composer.waitForExistence(timeout: 10))
            XCTAssertTrue(composer.isHittable, "the composer is not on screen after \(page) and back")
            XCTAssertFalse(app.keyboards.firstMatch.exists, "the keyboard is up after \(page) and back")

            // the keyboard up again: the composer must sit right above it
            composer.tap()
            XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 10))
            waitUntilUp(app)
            assertComposerAboveKeyboard(app, composer)
        }
    }

    @MainActor
    func testThePickerSheetPutsTheKeyboardAway() throws {
        let app = launch()
        let composer = composerField(app)
        XCTAssertTrue(composer.waitForExistence(timeout: 10))
        composer.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        app.buttons["choice-chip"].tap()
        XCTAssertTrue(waitForNoKeyboard(app), "the keyboard stayed up under the picker")
    }

    // --- helpers -------------------------------------------------------------------------------

    @MainActor
    private func launch(_ more: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token"] + more
        app.launch()
        return app
    }

    /// The keyboard is all the way up, by the app's clock. One that is still on its way when it is
    /// told to go says "willShow" once more by itself, with nobody asking for it (measured: 11 of 900
    /// times in the app itself, and it always went), which is not a keyboard that came back.
    @MainActor
    private func waitUntilUp(_ app: XCUIApplication) {
        let probe = app.descendants(matching: .any).matching(identifier: "keyboard-probe").firstMatch
        let deadline = Date().addingTimeInterval(15)
        while Date() < deadline {
            if probe.exists, probe.label.split(separator: " ").last?.hasPrefix("didShow@") == true { return }
            usleep(200_000)
        }
        XCTFail("the keyboard did not come all the way up: \(probe.exists ? probe.label : "no clock")")
    }

    /// What the app's keyboard clock says happened from the last `since` up to the `until` after
    /// it, in milliseconds after `since` ("sidebar", "dismiss", "willHide", "didHide", "show").
    @MainActor
    private func keyboardEvents(_ app: XCUIApplication, since: String, until: String) throws -> [(word: String, ms: Int)] {
        let probe = app.descendants(matching: .any).matching(identifier: "keyboard-probe").firstMatch
        XCTAssertTrue(probe.waitForExistence(timeout: 5), "the app has no keyboard clock")
        var all: [(word: String, ms: Int)] = []
        let deadline = Date().addingTimeInterval(10)
        repeat {
            all = probe.label.split(separator: " ").compactMap { (item: Substring) -> (word: String, ms: Int)? in
                let parts = item.split(separator: "@")
                guard parts.count == 2, let ms = Int(parts[1]) else { return nil }
                return (word: String(parts[0]), ms: ms)
            }
            // the page is pushed (the app noted "show") after the side bar was opened
            if let from = all.lastIndex(where: { $0.word == since }), all[from...].contains(where: { $0.word == until }) { break }
            usleep(300_000)
        } while Date() < deadline
        guard let from = all.lastIndex(where: { $0.word == since }) else { return [] }
        let start = all[from].ms
        var events: [(word: String, ms: Int)] = []
        for event in all[from...] {
            events.append((event.word, event.ms - start))
            if event.word == until { break }
        }
        return events
    }

    /// The composer is a vertical text field: XCUITest may see it as a text view.
    @MainActor
    private func composerField(_ app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: "composer").firstMatch
    }

    @MainActor
    private func assertComposerAboveKeyboard(
        _ app: XCUIApplication, _ composer: XCUIElement, file: StaticString = #filePath, line: UInt = #line
    ) {
        let keyboard = app.keyboards.firstMatch
        guard keyboard.exists, keyboard.frame.height > 0 else { return }
        XCTAssertLessThanOrEqual(
            composer.frame.maxY, keyboard.frame.minY + 1,
            "the composer (\(composer.frame)) is under the keyboard (\(keyboard.frame))", file: file, line: line)
    }

    /// Ten seconds, not three: on a loaded CI simulator one look at the screen can take seconds
    /// (see testTheComposerIsThereAfterAPageAndBack). A keyboard that really stays up is still
    /// there after ten.
    @MainActor
    private func waitForNoKeyboard(_ app: XCUIApplication, timeout: TimeInterval = 10) -> Bool {
        let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: app.keyboards.firstMatch)
        return XCTWaiter().wait(for: [gone], timeout: timeout) == .completed
    }

    private func fakeDaemonIsUp() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:7517/v1/health"),
            let data = try? Data(contentsOf: url)
        else { return false }
        return String(decoding: data, as: UTF8.self).contains("\"ok\"")
    }
}
