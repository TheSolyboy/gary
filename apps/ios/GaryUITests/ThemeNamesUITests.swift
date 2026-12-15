import XCTest

/// A theme that passes for Gary never shows under its own name on the Themes page, and every theme
/// shows as a theme (in quotes, with its id; Gary's own look by the app's words). The fake gary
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
            // the app's own words for Gary's own card stand alone; no theme's name says them
            XCTAssertTrue(!label.contains("Gary's own look") || label == "Gary's own look" || label.hasPrefix("A preview of "), label)
            XCTAssertFalse(label.contains("\u{201C}Gary's own look"), label)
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
        // a theme is always shown as a theme: its name in quotes, its id beside it, its author in
        // quotes; Gary's own look by the app's words (its card is first: up to the top)
        let own = app.staticTexts["Gary's own look"]
        var up = 0
        while !own.exists && up < 14 {
            app.swipeDown()
            up += 1
        }
        XCTAssertTrue(own.exists, "Gary's own card is not called Gary's own look")
        keep(app, "themes-shown-as-themes")
        let shown = app.staticTexts.allElementsBoundByIndex.map(\.label)
        XCTAssertTrue(shown.contains { $0.hasPrefix("\u{201C}") && $0.hasSuffix("\u{201D}") }, "\(shown)")
        XCTAssertTrue(shown.contains { $0.hasPrefix("by \u{201C}") }, "\(shown)")
        XCTAssertFalse(shown.contains("Gary"), "Gary's own card is not called Gary: \(shown)")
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
