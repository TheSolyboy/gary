import XCTest

/// A gary:// link opens the app and names a server. The app asks first, in every state it can be
/// in, naming the address and saying what agreeing does; a no, or a yes that does not work, leaves
/// everything as it was. The link is handed to the app at start (-garyOpen), which goes the same
/// way a link from the system does (AppModel.handle). Against the fake gary serve
/// (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without it the connected tests skip). Nothing
/// listens on 127.0.0.1:7599: the stranger's server, where a request could only fail.
final class ConnectLinkTests: XCTestCase {
    private let stranger = "gary://connect?url=http%3A%2F%2F127.0.0.1%3A7599&token=stranger-token"
    /// The fake itself under another name: a server that answers, so a yes can work.
    private let sameServerOtherName = "gary://connect?url=http%3A%2F%2Flocalhost%3A7517&token=ci-fake-token"

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    // --- connected -----------------------------------------------------------------------------

    @MainActor
    func testAConnectedPhoneAsksAndNoLeavesTheChat() throws {
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
        let app = launch(connected: true, open: stranger)
        let alert = app.alerts["Connect to this server?"]
        XCTAssertTrue(alert.waitForExistence(timeout: 20), "no question about the link")
        let said = alert.staticTexts.allElementsBoundByIndex.map(\.label).joined(separator: "\n")
        XCTAssertTrue(said.contains("http://127.0.0.1:7599"), said)
        XCTAssertTrue(said.contains("sends the token from the link to that server"), said)
        XCTAssertTrue(said.contains("It replaces your current connection to http://127.0.0.1:7517."), said)
        keep(app, "connect-link-connected")
        alert.buttons["Don't connect"].tap()
        XCTAssertTrue(app.buttons["choice-chip"].waitForExistence(timeout: 15), "the chat is gone")
        XCTAssertFalse(app.alerts.firstMatch.exists)
        XCTAssertFalse(app.textFields["connect.address"].exists, "the Connect screen came up")
    }

    @MainActor
    func testAYesThatCannotConnectKeepsTheChatAndSaysSo() throws {
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
        let app = launch(connected: true, open: stranger)
        let alert = app.alerts["Connect to this server?"]
        XCTAssertTrue(alert.waitForExistence(timeout: 20))
        alert.buttons["Connect"].tap()
        let failed = app.alerts["Could not connect"]
        XCTAssertTrue(failed.waitForExistence(timeout: 30), "no word that it failed")
        let said = failed.staticTexts.allElementsBoundByIndex.map(\.label).joined(separator: "\n")
        XCTAssertTrue(said.contains("Your connection is unchanged."), said)
        keep(app, "connect-link-failed")
        failed.buttons["OK"].tap()
        XCTAssertTrue(app.buttons["choice-chip"].waitForExistence(timeout: 15), "the chat is gone")
    }

    @MainActor
    func testAYesToAServerThatAnswersConnectsToIt() throws {
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
        let app = launch(connected: true, open: sameServerOtherName)
        let alert = app.alerts["Connect to this server?"]
        XCTAssertTrue(alert.waitForExistence(timeout: 20))
        alert.buttons["Connect"].tap()
        // a new chat on the server now connected to (the launch connection is never saved)
        XCTAssertTrue(app.buttons["choice-chip"].waitForExistence(timeout: 30))
        XCTAssertFalse(app.alerts.firstMatch.exists)
    }

    @MainActor
    func testAChatInTheMiddleOfATurnIsAskedOverToo() throws {
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
        let app = launch(connected: true, open: stranger, more: ["-garySession", "s-live"])
        let alert = app.alerts["Connect to this server?"]
        XCTAssertTrue(alert.waitForExistence(timeout: 20))
        keep(app, "connect-link-mid-chat")
        alert.buttons["Don't connect"].tap()
        XCTAssertFalse(app.alerts.firstMatch.exists)
        XCTAssertFalse(app.textFields["connect.address"].exists)
    }

    // --- not connected yet -----------------------------------------------------------------------

    @MainActor
    func testAPhoneThatIsNotConnectedAsksToo() throws {
        let app = launch(connected: false, open: stranger)
        let alert = app.alerts["Connect to this server?"]
        XCTAssertTrue(alert.waitForExistence(timeout: 20), "no question about the link")
        let said = alert.staticTexts.allElementsBoundByIndex.map(\.label).joined(separator: "\n")
        XCTAssertTrue(said.contains("http://127.0.0.1:7599"), said)
        XCTAssertFalse(said.contains("replaces"), said)
        keep(app, "connect-link-first")
        alert.buttons["Don't connect"].tap()
        // still the Connect screen, empty: nothing was filled in or tried
        let address = app.textFields["connect.address"]
        XCTAssertTrue(address.waitForExistence(timeout: 10))
        XCTAssertFalse((address.value as? String ?? "").contains("7599"))
        XCTAssertFalse(app.staticTexts["connect.problem"].exists)
    }

    @MainActor
    func testAYesThatCannotConnectShowsWhyOnTheConnectScreen() throws {
        let app = launch(connected: false, open: stranger)
        let alert = app.alerts["Connect to this server?"]
        XCTAssertTrue(alert.waitForExistence(timeout: 20))
        alert.buttons["Connect"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["connect.problem"].waitForExistence(timeout: 30))
        XCTAssertTrue(app.textFields["connect.address"].exists, "left the Connect screen")
    }

    @MainActor
    func testAnAddressThatIsNotEncryptedSaysSo() throws {
        let link = "gary://connect?url=http%3A%2F%2F203.0.113.9%3A7317&token=t"
        let app = launch(connected: false, open: link)
        let alert = app.alerts["Connect to this server?"]
        XCTAssertTrue(alert.waitForExistence(timeout: 20))
        let said = alert.staticTexts.allElementsBoundByIndex.map(\.label).joined(separator: "\n")
        XCTAssertTrue(said.contains("without encryption"), said)
        keep(app, "connect-link-unencrypted")
        alert.buttons["Don't connect"].tap()
    }

    // --- helpers -------------------------------------------------------------------------------

    @MainActor
    private func launch(connected: Bool, open: String, more: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        let who = connected ? ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token"] : []
        app.launchArguments = who + more + ["-garyOpen", open]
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

    private func fakeDaemonIsUp() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:7517/v1/health"),
            let data = try? Data(contentsOf: url)
        else { return false }
        return String(decoding: data, as: UTF8.self).contains("\"ok\"")
    }
}
