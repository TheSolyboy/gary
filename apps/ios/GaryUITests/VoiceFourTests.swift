import XCTest

/// Voice, fourth round, as far as a simulator can show it (it has no microphone): while he is
/// heard, one obvious button sends what was heard (`-garyDemo voice-hearing`); and Settings > Voice
/// says how Gary hears him: the hearing model, his key terms with the names Gary adds, and kept
/// recordings (the fake gary serve on 127.0.0.1:7517, at API 31; without it the tests skip). The
/// settings are below the fold, so this test scrolls to them and keeps a picture of them.
final class VoiceFourTests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    @MainActor
    func testWhileHeIsHeardOneButtonSendsWhatWasHeard() throws {
        let app = launch(["-garyDemo", "voice-hearing"])
        let send = app.buttons["voice-send"]
        XCTAssertTrue(send.waitForExistence(timeout: 10), "no Send now while he is heard")
        XCTAssertEqual(send.label, "Send what you said now")
        keep(app, "voice-hearing-send-now")
    }

    @MainActor
    func testSettingsSaysHowGaryHearsYou() throws {
        try fake("POST", "/v1/_fake", #"{"voice": "on"}"#)
        defer { try? fake("POST", "/v1/_fake", #"{"voice": "off"}"#) }
        let app = launch(["-garyPage", "settings-voice"])
        let terms = app.descendants(matching: .any).matching(identifier: "voice-key-terms").firstMatch
        var swipes = 0
        while !(terms.exists && terms.isHittable) && swipes < 12 {
            app.swipeUp()
            swipes += 1
        }
        XCTAssertTrue(terms.exists, "no key terms in Settings > Voice")
        let model = app.descendants(matching: .any).matching(identifier: "voice-stt-model").firstMatch
        XCTAssertTrue(model.exists, "no hearing model")
        let hint = app.descendants(matching: .any).matching(identifier: "voice-key-terms-hint").firstMatch
        XCTAssertTrue(hint.exists)
        XCTAssertTrue(hint.label.contains("Gary also sends Gary, Merlin"), "the names Gary adds are not said: \(hint.label)")
        // the picture while the key terms are in view (the section's top with them)
        self.keep(app, "settings-voice-hearing")
        let keep = app.descendants(matching: .any).matching(identifier: "voice-keep-clips").firstMatch
        if !(keep.exists && keep.isHittable) { app.swipeUp() }
        XCTAssertTrue(keep.waitForExistence(timeout: 5), "no switch for kept recordings")
        self.keep(app, "settings-voice-kept-recordings")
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

    /// Tell the fake gary serve something (its `/v1/_fake` switches), and wait for its answer.
    private func fake(_ method: String, _ path: String, _ body: String) throws {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:7517" + path)!)
        request.httpMethod = method
        request.httpBody = Data(body.utf8)
        request.setValue("Bearer ci-fake-token", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let done = expectation(description: path)
        URLSession.shared.dataTask(with: request) { _, _, _ in done.fulfill() }.resume()
        wait(for: [done], timeout: 10)
    }

    private func fakeDaemonIsUp() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:7517/v1/health"),
            let data = try? Data(contentsOf: url)
        else { return false }
        return String(decoding: data, as: UTF8.self).contains("\"ok\"")
    }
}
