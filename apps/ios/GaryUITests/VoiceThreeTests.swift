import XCTest

/// Voice, third round, as far as a simulator can show it (it has no microphone, so voice mode is
/// the still state of `-garyDemo voice-<state>`): the approval card is drawn once, in the panel,
/// with a line in the transcript saying where; and the voice model is changed right in the panel
/// and saved on Gary (the fake gary serve on 127.0.0.1:7517, at API 29; without it the tests skip).
final class VoiceThreeTests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    @MainActor
    func testTheApprovalCardIsShownOnceInVoiceMode() throws {
        let app = launch(["-garySession", "s-live", "-garyDemo", "voice-waiting"])
        let card = app.descendants(matching: .any).matching(identifier: "voice-approval").firstMatch
        XCTAssertTrue(card.waitForExistence(timeout: 30), "the approval never reached the panel")
        let line = app.descendants(matching: .any).matching(identifier: "approval-in-panel").firstMatch
        XCTAssertTrue(line.waitForExistence(timeout: 5), "the transcript does not say where to answer")
        // one Deny on screen: the panel's (counted by its words, whatever its identifier)
        let denies = app.buttons.matching(NSPredicate(format: "label == %@", "Deny"))
        XCTAssertEqual(denies.count, 1, "the approval card is not drawn exactly once")
    }

    @MainActor
    func testTheVoiceModelIsPickedInThePanel() throws {
        let app = launch(["-garySession", "s-tools", "-garyDemo", "voice-speaking"])
        let model = app.buttons["voice-panel-model"]
        XCTAssertTrue(model.waitForExistence(timeout: 10), "no voice model picker in the panel")
        XCTAssertTrue(app.buttons["voice-panel-effort"].exists, "no effort picker in the panel")
        let why = app.descendants(matching: .any).matching(identifier: "voice-model-why").firstMatch
        XCTAssertTrue(why.waitForExistence(timeout: 5))
        XCTAssertEqual(why.label, "is talking, picked for speed")
        // the chat's own, saved on Gary; then Automatic again, as it was
        model.tap()
        let same = app.buttons["Same as the chat: the chat's model and effort"].firstMatch
        XCTAssertTrue(same.waitForExistence(timeout: 5), "the menu has no Same as the chat")
        same.tap()
        XCTAssertTrue(wait(for: why, label: "is talking, the chat's own model"), "the pick was not saved")
        model.tap()
        let auto = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Automatic'")).firstMatch
        XCTAssertTrue(auto.waitForExistence(timeout: 5), "the menu has no Automatic")
        auto.tap()
        XCTAssertTrue(wait(for: why, label: "is talking, picked for speed"), "Automatic was not saved")
    }

    // --- helpers -------------------------------------------------------------------------------

    @MainActor
    private func wait(for element: XCUIElement, label: String) -> Bool {
        let done = expectation(for: NSPredicate(format: "label == %@", label), evaluatedWith: element)
        return XCTWaiter().wait(for: [done], timeout: 10) == .completed
    }

    @MainActor
    private func launch(_ more: [String]) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token"] + more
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
