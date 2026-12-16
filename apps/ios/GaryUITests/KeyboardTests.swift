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

    @MainActor
    func testTheComposerIsThereAfterAPageAndBack() throws {
        let app = launch()
        for page in ["sidebar-jobs", "sidebar-settings", "sidebar-skills", "sidebar-home"] {
            let composer = composerField(app)
            XCTAssertTrue(composer.waitForExistence(timeout: 10))
            composer.tap()
            XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))

            app.buttons["sidebar"].tap()
            XCTAssertTrue(waitForNoKeyboard(app), "the keyboard stayed up over the side bar")
            let row = app.buttons[page].firstMatch
            XCTAssertTrue(row.waitForExistence(timeout: 5), "no \(page) in the side bar")
            row.tap()
            XCTAssertTrue(waitForNoKeyboard(app), "the keyboard stayed up over \(page)")

            app.navigationBars.buttons.element(boundBy: 0).tap()
            XCTAssertTrue(composer.waitForExistence(timeout: 5))
            XCTAssertTrue(composer.isHittable, "the composer is not on screen after \(page) and back")
            assertComposerAboveKeyboard(app, composer)

            // the keyboard up again: the composer must sit right above it
            composer.tap()
            XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
            assertComposerAboveKeyboard(app, composer)
            app.buttons["sidebar"].tap()
            XCTAssertTrue(waitForNoKeyboard(app))
            // close the side bar with a tap on the dimmed chat
            app.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.5)).tap()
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
    private func launch() -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token"]
        app.launch()
        return app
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

    @MainActor
    private func waitForNoKeyboard(_ app: XCUIApplication, timeout: TimeInterval = 15) -> Bool {
        // A single accessibility query can take several seconds on a busy simulator.
        // Allow time for another snapshot after the navigation transition.
        let gone = XCTNSPredicateExpectation(
            predicate: NSPredicate { object, _ in
                guard let keyboard = object as? XCUIElement else { return false }
                return !keyboard.exists || keyboard.frame.height == 0
            },
            object: app.keyboards.firstMatch
        )
        return XCTWaiter().wait(for: [gone], timeout: timeout) == .completed
    }

    private func fakeDaemonIsUp() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:7517/v1/health"),
            let data = try? Data(contentsOf: url)
        else { return false }
        return String(decoding: data, as: UTF8.self).contains("\"ok\"")
    }
}
