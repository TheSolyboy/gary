import XCTest

/// A theme that passes for Gary never shows under its own name on the Themes page. The fake gary
/// serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517) lists one installed theme named with a
/// Cyrillic a in Gary and one marketplace theme named "Gary's own look", as an older daemon would
/// let them through; without the fake the test skips.
final class ThemeNamesUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    @MainActor
    func testNoThemeShowsUnderANameThatPassesForGary() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token", "-garyPage", "themes"]
        app.launch()
        let hidden = app.staticTexts["A theme with a hidden name"]
        var swipes = 0
        while !hidden.exists && swipes < 14 {
            app.swipeUp()
            swipes += 1
        }
        XCTAssertTrue(hidden.exists, "the marketplace theme that passes for Gary is not shown as a theme with a hidden name")
        keep(app, "themes-name-hidden-market")
        let labels = app.staticTexts.allElementsBoundByIndex.map(\.label)
        for label in labels {
            XCTAssertFalse(label.contains("Gary's own look"), label)
            XCTAssertFalse(label.contains("G\u{430}ry"), label)
        }
        // the card says why, and offers no Install
        XCTAssertTrue(labels.contains { $0.contains("may not pass for Gary") }, "\(labels)")
        // the installed one is shown by its id, with the problem
        var more = 0
        let lookalike = app.staticTexts["file/lookalike"]
        while !lookalike.exists && more < 14 {
            app.swipeDown()
            more += 1
        }
        XCTAssertTrue(lookalike.exists, "the installed theme that passes for Gary is not shown by its id")
        keep(app, "themes-name-hidden-installed")
    }

    @MainActor
    private func keep(_ app: XCUIApplication, _ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    private func fakeDaemonIsUp() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:7517/v1/health"),
            let data = try? Data(contentsOf: url)
        else { return false }
        return String(decoding: data, as: UTF8.self).contains("\"ok\"")
    }
}
