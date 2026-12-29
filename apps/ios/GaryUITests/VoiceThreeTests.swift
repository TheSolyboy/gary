import XCTest

/// Voice, third round, as far as a simulator can show it (it has no microphone, so voice mode is
/// the still state of `-garyDemo voice-<state>`): the approval card is drawn once, in the panel,
/// with a line in the transcript saying where; and the voice model is changed right in the panel
/// and saved on Gary (the fake gary serve on 127.0.0.1:7517, at API 30; without it the tests skip).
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
        XCTAssertTrue(app.buttons["Sonnet 5.5"].firstMatch.waitForExistence(timeout: 5))
        keep(app, "voice-panel-model-menu")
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

    /// Settings > Voice: the same model stands under each provider with how it is paid for, and the
    /// row says which one was chosen.
    @MainActor
    func testTheVoiceModelSaysItsProviderInSettings() throws {
        let app = launch(["-garyPage", "settings-voice"])
        let row = app.buttons["voice-model-setting"]
        XCTAssertTrue(row.waitForExistence(timeout: 30), "no voice model row")
        for _ in 0..<4 where !row.isHittable { app.swipeUp() }
        row.tap()
        let plan = app.buttons["choice-claude/claude-sonnet-5-5"]
        XCTAssertTrue(plan.waitForExistence(timeout: 10), "the list has no Claude models")
        XCTAssertTrue(app.buttons["choice-anthropic/claude-sonnet-5-5"].exists, "the API key's own is not listed")
        for title in ["Anthropic · API key", "Claude · Subscription"] {
            let head = app.staticTexts.matching(NSPredicate(format: "label ==[c] %@", title)).firstMatch
            XCTAssertTrue(head.exists, "no heading \(title)")
        }
        keep(app, "voice-model-list")
        plan.tap()
        let says = expectation(for: NSPredicate(format: "label CONTAINS 'Claude · Subscription'"), evaluatedWith: row)
        XCTAssertEqual(XCTWaiter().wait(for: [says], timeout: 15), .completed, "the row does not name the provider")
        keep(app, "voice-model-row")
        // as it was: Automatic
        row.tap()
        let auto = app.buttons["choice-default"]
        XCTAssertTrue(auto.waitForExistence(timeout: 10))
        auto.tap()
        let back = expectation(for: NSPredicate(format: "label CONTAINS 'Automatic'"), evaluatedWith: row)
        XCTAssertEqual(XCTWaiter().wait(for: [back], timeout: 15), .completed)
    }

    @MainActor
    func testTheAnswerIsHeadedWithTheModelThatWroteIt() throws {
        // a spoken question in a chat on Opus, written by Haiku: the header says Haiku, while the
        // top bar keeps the chat's own model
        let app = launch(["-garySession", "s-old"])
        let head = app.staticTexts.matching(identifier: "answer-model").firstMatch
        XCTAssertTrue(head.waitForExistence(timeout: 30), "no header over the answer")
        XCTAssertEqual(head.label, "Haiku 5.5", "the header does not name the model that wrote the answer")
        XCTAssertFalse(app.staticTexts.matching(identifier: "answered-by").firstMatch.exists)
        // an old chat has no record: the chat's own model, as before
        app.terminate()
        let old = launch(["-garySession", "s-tools"])
        let oldHead = old.staticTexts.matching(identifier: "answer-model").firstMatch
        XCTAssertTrue(oldHead.waitForExistence(timeout: 30), "no header over the old answer")
        XCTAssertEqual(oldHead.label, "Opus 5.5")
    }

    // --- helpers -------------------------------------------------------------------------------

    @MainActor
    private func keep(_ app: XCUIApplication, _ name: String) {
        let picture = XCTAttachment(screenshot: app.screenshot())
        picture.name = name
        picture.lifetime = .keepAlways
        add(picture)
    }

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
