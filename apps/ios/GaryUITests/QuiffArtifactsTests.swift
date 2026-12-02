import XCTest

/// Quiff in the transcript and artifacts on the phone, against the fake gary serve
/// (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without it the tests skip):
///
/// - Quiff waits in a new chat's composer, jumps into the transcript with the first message and
///   works there; there is exactly one `turn-quiff` at every moment, and none in the composer
///   after the start.
/// - An artifact opens from its card in the chat (a sheet) and from the Artifacts page (a page
///   with Open chat), with the version picker.
///
/// Each step leaves a screenshot in the test's attachments (composer Quiff, Quiff mid-turn,
/// artifact card, artifact sheet, Artifacts page).
final class QuiffArtifactsTests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(fakeIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    @MainActor
    func testQuiffJumpsOutOfTheComposerAndIsNeverTwo() throws {
        let app = start()
        let composer = app.descendants(matching: .any).matching(identifier: "composer").firstMatch
        XCTAssertTrue(composer.waitForExistence(timeout: 10))
        let quiffs = app.descendants(matching: .any).matching(identifier: "turn-quiff")
        XCTAssertTrue(quiffs.firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual(quiffs.count, 1)
        XCTAssertEqual(quiffs.firstMatch.value as? String, "composer", "before the first message Quiff is in the composer")
        keep(app, "composer-quiff")

        composer.tap()
        composer.typeText("Check the notes")
        app.buttons["send"].tap()

        // the jump takes 0.75 s; look the whole time
        var counts: [Int] = []
        let until = Date().addingTimeInterval(1.6)
        var described = false
        while Date() < until {
            let n = quiffs.count
            counts.append(n)
            if n != 1 && !described {
                described = true
                for e in quiffs.allElementsBoundByIndex {
                    print("DIAG quiff value=\(String(describing: e.value)) frame=\(e.frame) type=\(e.elementType.rawValue)")
                }
            }
        }
        XCTAssertFalse(counts.isEmpty)
        XCTAssertTrue(counts.allSatisfy { $0 == 1 }, "not one Quiff at every moment: \(counts)")

        XCTAssertEqual(quiffs.firstMatch.value as? String, "transcript", "Quiff did not land in the transcript")
        let box = app.otherElements["composer-box"]
        XCTAssertEqual(box.descendants(matching: .any).matching(identifier: "turn-quiff").count, 0, "a Quiff stayed in the composer")
        // it sits under the user's message
        let message = app.staticTexts["Check the notes"].firstMatch
        if message.exists {
            XCTAssertGreaterThan(quiffs.firstMatch.frame.minY, message.frame.minY)
        }
        keep(app, "quiff-mid-turn")

        // the turn ends: still one, still in the transcript
        XCTAssertTrue(app.buttons["send"].waitForExistence(timeout: 10))
        sleep(1)
        XCTAssertEqual(quiffs.count, 1)
        XCTAssertEqual(quiffs.firstMatch.value as? String, "transcript")
    }

    @MainActor
    func testAnArtifactOpensFromItsCardWithItsVersions() throws {
        let app = start("-garySession", "s-art")
        let card = app.descendants(matching: .any).matching(identifier: "artifact-card").firstMatch
        XCTAssertTrue(card.waitForExistence(timeout: 10))
        keep(app, "artifact-card")
        if !card.isHittable { print("DIAG card frame=\(card.frame)\n\(app.debugDescription)") }
        card.tap()
        let viewer = app.descendants(matching: .any).matching(identifier: "artifact-viewer").firstMatch
        XCTAssertTrue(viewer.waitForExistence(timeout: 5))
        let version = app.staticTexts["artifact-version"]
        XCTAssertTrue(version.waitForExistence(timeout: 5))
        // the first card made v1 of the timer; the arrow goes on to v2
        XCTAssertEqual(version.label, "v1 of 2")
        sleep(2)
        keep(app, "artifact-sheet")
        app.buttons["artifact-newer"].tap()
        let newest = NSPredicate(format: "label == %@", "v2 of 2")
        XCTAssertEqual(XCTWaiter().wait(for: [XCTNSPredicateExpectation(predicate: newest, object: version)], timeout: 5), .completed)
        XCTAssertTrue(app.buttons["artifact-copy"].exists)
        // a sheet over the chat has no Open chat: it is this chat
        XCTAssertFalse(app.buttons["artifact-open-chat"].exists)
    }

    @MainActor
    func testTheArtifactsPageListsThemAndOpensOne() throws {
        let app = start("-garyPage", "artifacts")
        let row = app.descendants(matching: .any).matching(identifier: "artifact-art-7472f1f1").firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        keep(app, "artifacts-page")
        if !app.buttons["artifacts-kind-code"].isHittable { print("DIAG chips\n\(app.debugDescription)") }
        app.buttons["artifacts-kind-code"].tap()
        let code = app.descendants(matching: .any).matching(identifier: "artifact-art-6ed61233").firstMatch
        XCTAssertTrue(code.waitForExistence(timeout: 5))
        XCTAssertFalse(app.descendants(matching: .any).matching(identifier: "artifact-art-7472f1f1").firstMatch.exists)
        app.buttons["artifacts-kind-all"].tap()
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        row.tap()
        XCTAssertTrue(app.buttons["artifact-open-chat"].waitForExistence(timeout: 5))
        keep(app, "artifact-viewer-page")
    }

    // --- helpers -------------------------------------------------------------------------------

    @MainActor
    private func start(_ extra: String...) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token"] + extra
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

    private func fakeIsUp() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:7517/v1/health"),
            let data = try? Data(contentsOf: url)
        else { return false }
        return String(decoding: data, as: UTF8.self).contains("\"ok\"")
    }
}
