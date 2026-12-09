import XCTest

/// Hold to approve, against the fake gary serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517;
/// without it the test skips). The live session `s-live` runs into an approval that waits:
///
/// - a tap and a press let go early leave it waiting;
/// - a press kept for the whole hold approves it, and the turn finishes.
final class ApprovalTests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(fakeIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    @MainActor
    func testAShortPressDoesNotApproveAndAHoldDoes() throws {
        let app = XCUIApplication()
        app.launchArguments = [
            "-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token", "-garySession", "s-live",
        ]
        app.launch()

        let approve = app.descendants(matching: .any).matching(identifier: "approve").firstMatch
        let deny = app.descendants(matching: .any).matching(identifier: "deny").firstMatch
        XCTAssertTrue(approve.waitForExistence(timeout: 30), "the approval never came")
        XCTAssertEqual(approve.label, "Approve")
        keep(app, "approval-waiting")

        approve.tap()
        approve.press(forDuration: 0.4)
        sleep(2)
        XCTAssertTrue(approve.exists, "a short press approved")
        XCTAssertTrue(deny.exists)

        approve.press(forDuration: 2.0)
        let until = Date().addingTimeInterval(8)
        while approve.exists && Date() < until { usleep(200_000) }
        keep(app, "approval-held")
        XCTAssertFalse(approve.exists, "the hold did not approve")
        // the turn goes on and ends: Stop is gone (the empty composer shows Talk where Send is)
        XCTAssertTrue(app.buttons["talk"].waitForExistence(timeout: 15))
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
