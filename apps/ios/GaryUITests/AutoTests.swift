import XCTest

/// Auto (API 34), driven through the real app against the fake gary serve
/// (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without it the tests skip): picking Auto in the
/// chat's sheet, the switch over the message box, "Ask the smart model instead", the hand-over
/// line, Settings > Auto and the agent form, and a Gary below API 34, where no Auto control is
/// drawn anywhere. The chats these tests start are their own: the stored Auto chats the
/// screenshots show (s-auto and the others) are not changed.
final class AutoTests: XCTestCase {
    private var made: [String] = []

    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    override func tearDown() {
        // the fake keeps its state between tests (and the screenshots follow): back to a fresh one
        fake("POST", "/v1/_fake", #"{"api": 34, "auto_fast": "found", "auto_agents": {}}"#)
        fake("PATCH", "/v1/config", #"{"auto": {"default": false}}"#)
        for id in made { fake("DELETE", "/v1/sessions/\(id)", nil) }
        made = []
    }

    // --- the chat -----------------------------------------------------------------------------

    @MainActor
    func testPickingAutoForANewChatAndOverrulingOneMessage() throws {
        let app = launch([])
        let chip = app.buttons["choice-chip"]
        XCTAssertTrue(chip.waitForExistence(timeout: 20), "no model chip")
        XCTAssertFalse(chip.label.contains("Auto"), "a new chat starts in Auto: \(chip.label)")
        XCTAssertFalse(element(app, "auto-pick").exists, "the switch is there before Auto was picked")
        chip.tap()
        let row = element(app, "model-auto")
        XCTAssertTrue(row.waitForExistence(timeout: 15), "no Auto row in the sheet")
        // the row is greyed out until the sheet has read what Auto runs on
        let enabled = NSPredicate(format: "isEnabled == true")
        expectation(for: enabled, evaluatedWith: row)
        waitForExpectations(timeout: 15)
        keep(app, "auto-picker-new-chat")
        row.tap()
        app.buttons["Done"].tap()
        XCTAssertTrue(chip.label.contains("Auto"), "the chip does not say Auto: \(chip.label)")
        let pick = app.segmentedControls["auto-pick"]
        XCTAssertTrue(pick.waitForExistence(timeout: 10), "no switch over the message box")
        XCTAssertTrue(pick.buttons["Auto"].isSelected)
        pick.buttons["Smart"].tap()
        XCTAssertTrue(element(app, "auto-pick-hint").waitForExistence(timeout: 5), "no line under the switch")
        keep(app, "auto-switch-smart")
        let composer = element(app, "composer")
        composer.tap()
        composer.typeText("What is 2 + 2?")
        app.buttons["send"].tap()
        // the message he overruled Auto for carries the small mark; the switch is back on Auto
        let mark = element(app, "route-mark")
        XCTAssertTrue(mark.waitForExistence(timeout: 20), "no mark on the overruled message")
        XCTAssertTrue(mark.label.contains("Opus"), mark.label)
        XCTAssertTrue(pick.buttons["Auto"].isSelected, "the switch stayed on Smart")
        keep(app, "auto-overruled-message")
    }

    @MainActor
    func testAskTheSmartModelInsteadUnderTheFastAnswer() throws {
        let id = try autoChat(first: "What is 2 + 2?")
        let app = launch(["-garySession", id])
        let button = app.buttons["ask-smart"]
        XCTAssertTrue(button.waitForExistence(timeout: 20), "no button under the fast answer")
        XCTAssertEqual(button.label, "Ask the smart model instead")
        keep(app, "auto-ask-smart-offered")
        button.tap()
        let row = element(app, "asked-again")
        XCTAssertTrue(row.waitForExistence(timeout: 10), "his side of the chat says nothing")
        // the smart model's answer is the newest now: the button is gone
        let gone = NSPredicate(format: "exists == false")
        expectation(for: gone, evaluatedWith: button)
        waitForExpectations(timeout: 20)
        keep(app, "auto-asked-again")
    }

    @MainActor
    func testTheHandOverIsOneLineInTheAnswer() throws {
        let done = launch(["-garySession", "s-auto-hand"])
        let line = element(done, "hand-over")
        XCTAssertTrue(line.waitForExistence(timeout: 20), "no hand-over line in a chat that was handed over")
        XCTAssertTrue(line.label.hasPrefix("Handed to Opus 5.5: "), line.label)
        keep(done, "auto-hand-over-done")
        done.terminate()
        let going = launch(["-garySession", "s-handing"])
        let live = element(going, "hand-over")
        XCTAssertTrue(live.waitForExistence(timeout: 20), "no line while the message is handed over")
        XCTAssertTrue(live.label.hasPrefix("Handing over to Opus 5.5: "), live.label)
        keep(going, "auto-hand-over-live")
    }

    // --- Settings -----------------------------------------------------------------------------

    @MainActor
    func testSettingsAutoSaysNoMoreThanTheMeasurement() throws {
        let app = launch(["-garyPage", "settings"])
        let row = element(app, "settings-auto")
        XCTAssertTrue(row.waitForExistence(timeout: 20), "no Auto page in Settings")
        row.tap()
        let text = element(app, "auto-text")
        XCTAssertTrue(text.waitForExistence(timeout: 15))
        XCTAssertTrue(text.label.contains("handed over 2 of 3 hard messages and none of the easy ones"), text.label)
        XCTAssertTrue(text.label.contains("Use /smart, or the switch, when one matters."), text.label)
        XCTAssertTrue(element(app, "auto-fast").exists && element(app, "auto-fast-effort").exists)
        XCTAssertTrue(element(app, "auto-smart").exists && element(app, "auto-smart-effort").exists)
        keep(app, "settings-auto")
    }

    @MainActor
    func testTheAgentFormHasAutoToo() throws {
        let app = launch(["-garyPage", "settings-agents"])
        let merlin = app.buttons["agent-merlin"]
        XCTAssertTrue(merlin.waitForExistence(timeout: 20), "no agent in the list")
        merlin.tap()
        // the form is open when its name field is there (a toolbar button's identifier is not
        // always in the tree); a tap that came while the page was still settling is made again
        let name = element(app, "agent-name")
        if !name.waitForExistence(timeout: 8) {
            keep(app, "agent-form-not-open-after-first-tap")
            merlin.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.5)).tap()
        }
        if !name.waitForExistence(timeout: 10) {
            keep(app, "agent-form-not-open")
            XCTFail("the agent form did not open: " + String(app.debugDescription.prefix(6000)))
        }
        let picker = element(app, "agent-auto")
        if !picker.waitForExistence(timeout: 10) { app.swipeUp() }
        if !picker.waitForExistence(timeout: 10) { keep(app, "agent-form-without-auto") }
        XCTAssertTrue(picker.exists, "no Auto in the agent form")
        keep(app, "agent-form-auto")
        // the three choices are a pushed list
        picker.tap()
        let choice = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "Start in Auto")).firstMatch
        if !choice.waitForExistence(timeout: 8) {
            keep(app, "agent-form-auto-after-first-tap")
            picker.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.5)).tap()
        }
        if !choice.waitForExistence(timeout: 10) {
            keep(app, "agent-form-auto-choices-not-open")
            XCTFail("the Auto choices did not open: " + String(app.debugDescription.prefix(6000)))
        }
        keep(app, "agent-form-auto-choices")
    }

    // --- a Gary without Auto --------------------------------------------------------------------

    @MainActor
    func testAGaryBelowApi34ShowsNoTraceOfAuto() throws {
        fake("POST", "/v1/_fake", #"{"api": 33}"#)
        let app = launch(["-garySession", "s-tools"])
        let chip = app.buttons["choice-chip"]
        XCTAssertTrue(chip.waitForExistence(timeout: 20))
        XCTAssertFalse(chip.label.contains("Auto"), chip.label)
        XCTAssertFalse(element(app, "auto-pick").exists, "the switch is drawn")
        chip.tap()
        XCTAssertTrue(app.buttons["Done"].waitForExistence(timeout: 10))
        sleep(2)  // the models have been read by now
        XCTAssertFalse(element(app, "model-auto").exists, "an Auto row in the sheet")
        XCTAssertFalse(app.staticTexts["Auto"].exists, "the word Auto in the sheet")
        keep(app, "no-auto-in-the-sheet")
        app.buttons["Done"].tap()
        app.terminate()
        let settings = launch(["-garyPage", "settings"])
        XCTAssertTrue(element(settings, "settings-general").waitForExistence(timeout: 20))
        XCTAssertFalse(element(settings, "settings-auto").exists, "an Auto page in Settings")
    }

    // --- helpers -------------------------------------------------------------------------------

    @MainActor
    private func element(_ app: XCUIApplication, _ id: String) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: id).firstMatch
    }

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

    /// A chat in Auto of its own, with one message the fast model answered.
    private func autoChat(first: String) throws -> String {
        let created = fake("POST", "/v1/sessions", #"{"model": "auto"}"#)
        let json = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(created.utf8)) as? [String: Any])
        let id = try XCTUnwrap(json["id"] as? String, created)
        made.append(id)
        let body = try String(decoding: JSONSerialization.data(withJSONObject: ["text": first]), as: UTF8.self)
        let turn = fake("POST", "/v1/sessions/\(id)/turns", body)
        XCTAssertTrue(turn.contains("turn_done"), turn)
        return id
    }

    private final class Answer: @unchecked Sendable {
        var text = ""
    }

    @discardableResult
    private func fake(_ method: String, _ path: String, _ body: String?) -> String {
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
        _ = done.wait(timeout: .now() + 15)
        return answer.text
    }

    private func fakeDaemonIsUp() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:7517/v1/health"),
            let data = try? Data(contentsOf: url)
        else { return false }
        return String(decoding: data, as: UTF8.self).contains("\"ok\"")
    }
}
