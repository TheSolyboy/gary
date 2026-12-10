import XCTest

/// The way into voice mode (build 26 had none the owner could find): the Talk with Gary button is
/// in every chat and on Home, and a draft in the composer does not hide it. Against the fake
/// gary serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517), which has voice switched off, so a
/// tap says why in one line; without the fake the tests skip.
final class TalkTests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    @MainActor
    func testTalkIsInAChatWithAnEmptyComposerAndWithADraft() throws {
        let app = launch()
        let talk = app.buttons["talk"]
        XCTAssertTrue(talk.waitForExistence(timeout: 10))
        XCTAssertTrue(talk.isHittable)

        let composer = app.descendants(matching: .any).matching(identifier: "composer").firstMatch
        XCTAssertTrue(composer.waitForExistence(timeout: 5))
        composer.tap()
        composer.typeText("a draft that is not sent")
        XCTAssertTrue(talk.exists, "a draft hid Talk with Gary")
        XCTAssertTrue(app.buttons["send"].exists, "Send is not where it was")

        // voice is off on the fake: one line says so, with the way to Settings > Voice
        talk.tap()
        XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "voice-blocked").firstMatch.waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["voice-blocked-settings"].exists)
        XCTAssertTrue(talk.exists)
        clear(composer, typed: "a draft that is not sent")
    }

    @MainActor
    func testTalkIsOnHomeWithADraftToo() throws {
        let app = launch()
        XCTAssertTrue(app.buttons["sidebar"].waitForExistence(timeout: 10))
        app.buttons["sidebar"].tap()
        let home = app.buttons["sidebar-home"].firstMatch
        XCTAssertTrue(home.waitForExistence(timeout: 5))
        home.tap()
        let talk = app.buttons["home-talk"]
        XCTAssertTrue(talk.waitForExistence(timeout: 10))
        let composer = app.descendants(matching: .any).matching(identifier: "home-composer").firstMatch
        XCTAssertTrue(composer.waitForExistence(timeout: 5))
        composer.tap()
        composer.typeText("a draft on Home")
        XCTAssertTrue(talk.exists, "a draft hid Talk with Gary on Home")
        talk.tap()
        XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "voice-blocked").firstMatch.waitForExistence(timeout: 5))
        clear(composer, typed: "a draft on Home")
    }

    /// A draft stays on the phone: take it out again so the next test starts with an empty
    /// composer.
    @MainActor
    private func clear(_ field: XCUIElement, typed: String) {
        field.tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: typed.count))
    }

    @MainActor
    private func launch() -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token"]
        app.launch()
        return app
    }

    private func fakeDaemonIsUp() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:7517/v1/health"),
            let data = try? Data(contentsOf: url)
        else { return false }
        return String(decoding: data, as: UTF8.self).contains("\"ok\"")
    }
}
