import XCTest

/// Orchestrators, as many as the owner wants (docs/design/orchestrator.md, API 40), in the real app
/// against the fake gary serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without it the tests
/// skip): the side bar's row and the list, a page and the way back, the sheet with artifacts and
/// Resolved, a new one with its settings, archive and delete, and Home's choice.
final class OrchestratorsUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(
            request("GET", "/v1/health").contains("\"ok\""), "the fake gary serve is not running on 127.0.0.1:7517")
        fake(#"{"api": 45, "orchestrators": "reset"}"#)
    }

    override func tearDownWithError() throws {
        fake(#"{"crew": "off"}"#)
        fake(#"{"orchestrators": "reset"}"#)
        for id in newChats() { _ = request("DELETE", "/v1/sessions/\(id)") }
    }

    @MainActor
    func testTheRowTheListAPageAndTheWayBack() throws {
        fake(#"{"crew": "on"}"#)
        let app = launch(page: "sidebar")
        let entry = app.buttons["sidebar-orchestrators"].firstMatch
        XCTAssertTrue(entry.waitForExistence(timeout: 60), "no Orchestrators in the side bar")
        XCTAssertTrue(waitUntil { entry.label.contains("3 waiting on you") }, entry.label)
        XCTAssertGreaterThan(entry.frame.minY, app.buttons["sidebar-home"].frame.minY, "it is not under Home")
        // neither they nor their sessions are among the chats
        XCTAssertFalse(app.buttons["session-main"].exists)
        XCTAssertFalse(app.buttons["made-more"].exists)
        XCTAssertFalse(row(app, "Fix the nightly backup").exists, "a session of an orchestrator is in the chat list")
        keep(app, "orchestrators-sidebar")

        // a search finds one, with whose it is
        let search = app.textFields["sidebar-search"]
        search.tap()
        search.typeText("nightly")
        let found = row(app, "Fix the nightly backup")
        XCTAssertTrue(found.waitForExistence(timeout: 10), "the search does not find it")
        XCTAssertTrue(found.isHittable, "what is found is behind something")
        XCTAssertFalse(entry.exists, "the pages are in the way of what is found")
        XCTAssertTrue(found.label.contains("Gary"), found.label)
        keep(app, "orchestrators-search")
        app.buttons["Clear search"].tap()

        XCTAssertTrue(entry.waitForExistence(timeout: 10), "the pages do not come back")
        entry.tap()
        let rows = app.buttons.matching(identifier: "orchestrator-row")
        XCTAssertTrue(rows.firstMatch.waitForExistence(timeout: 15), "the list is empty")
        XCTAssertEqual(rows.count, 2)
        let gary = rows.matching(NSPredicate(format: "label BEGINSWITH %@", "Gary")).firstMatch
        XCTAssertTrue(gary.label.contains("3 waiting on you"), gary.label)
        keep(app, "orchestrators-list")

        rows.matching(NSPredicate(format: "label BEGINSWITH %@", "Website")).firstMatch.tap()
        XCTAssertTrue(any(app, "gary-page").waitForExistence(timeout: 15), "its page has no name at the top")
        XCTAssertEqual(any(app, "gary-page").label, "Website")
        let strip = app.buttons["crew-strip"].firstMatch
        XCTAssertTrue(strip.waitForExistence(timeout: 10), "no strip over the message field")
        // only its own session
        XCTAssertTrue(strip.label.contains("1 working") && !strip.label.contains("wait"), strip.label)
        keep(app, "orchestrator-page")
        app.buttons["back-to-orchestrators"].tap()
        XCTAssertTrue(rows.firstMatch.waitForExistence(timeout: 10), "the way back does not lead to the list")
        // and from the list out, not into the page he came from
        app.navigationBars["Orchestrators"].buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.buttons["sidebar"].firstMatch.waitForExistence(timeout: 10), "back from the list is not out")
        XCTAssertFalse(any(app, "gary-page").exists, "back from the list leads into the orchestrator again")
        XCTAssertFalse(app.buttons["back-to-orchestrators"].exists)
    }

    @MainActor
    func testTheSheetHasArtifactsAndASessionIsResolvedAndReopened() throws {
        fake(#"{"crew": "on"}"#)
        let app = launch(page: "gary")
        let strip = app.buttons["crew-strip"].firstMatch
        XCTAssertTrue(strip.waitForExistence(timeout: 60), "no strip over the message field")
        strip.tap()
        let artifact = app.buttons["crew-artifact"].firstMatch
        XCTAssertTrue(artifact.waitForExistence(timeout: 10), "no artifacts over the groups")
        artifact.tap()
        XCTAssertTrue(app.navigationBars["Focus timer"].waitForExistence(timeout: 15), "the artifact did not open")
        // its own bar: on iOS 18 the first bar is the one of the page behind the sheet
        app.navigationBars["Focus timer"].buttons.element(boundBy: 0).tap()
        XCTAssertTrue(artifact.waitForExistence(timeout: 10))

        let rows = app.buttons.matching(identifier: "crew-session")
        let notes = rows.matching(NSPredicate(format: "label CONTAINS %@", "Write the release notes")).firstMatch
        for _ in 0..<5 where !(notes.exists && notes.isHittable) { app.swipeUp() }
        XCTAssertTrue(notes.isHittable, "no idle session in the sheet")
        // Resolved is closed
        XCTAssertFalse(rows.matching(NSPredicate(format: "label CONTAINS %@", "Renew the certificates")).firstMatch.exists)
        notes.press(forDuration: 1.2)
        let resolve = app.buttons["Resolve"].firstMatch
        XCTAssertTrue(resolve.waitForExistence(timeout: 8), "no Resolve in its menu")
        keep(app, "orchestrator-sheet-menu")
        resolve.tap()
        XCTAssertTrue(waitUntil { self.group("resolved").contains("s-made-notes") }, "it was not resolved")
        let resolved = app.buttons["crew-resolved"].firstMatch
        for _ in 0..<4 where !(resolved.exists && resolved.isHittable) { app.swipeUp() }
        resolved.tap()
        XCTAssertTrue(waitUntil { (notes.value as? String) == "Resolved" }, "it is not under Resolved")
        app.swipeUp()
        keep(app, "orchestrator-sheet-resolved")
        for _ in 0..<3 where !notes.isHittable { app.swipeDown(velocity: .slow) }
        notes.press(forDuration: 1.2)
        let reopen = app.buttons["Reopen"].firstMatch
        XCTAssertTrue(reopen.waitForExistence(timeout: 8), "no Reopen in its menu")
        reopen.tap()
        XCTAssertTrue(waitUntil { self.group("idle").contains("s-made-notes") }, "it was not reopened")
    }

    @MainActor
    func testANewOneItsSettingsArchiveAndDelete() throws {
        fake(#"{"orchestrators": "none"}"#)
        let app = launch(page: "orchestrators")
        let first = app.buttons["orchestrator-first"]
        XCTAssertTrue(first.waitForExistence(timeout: 60), "the empty page has no button")
        keep(app, "orchestrators-empty")
        first.tap()
        let name = app.textFields["orchestrator-name"]
        XCTAssertTrue(name.waitForExistence(timeout: 10), "the form did not open")
        XCTAssertFalse(app.buttons["orchestrator-save"].isEnabled, "it can be made without a name")
        name.tap()
        name.typeText("Shop\n")
        // its own model is a real one from the start
        let own = app.buttons["orchestrator-model"]
        for _ in 0..<4 where !(own.exists && own.isHittable) { app.swipeUp() }
        XCTAssertTrue(own.label.contains("Opus"), own.label)
        let model = app.buttons["orchestrator-session-model"]
        // clear of the bottom edge: there iOS takes the tap for the line that leads home
        let edge = app.windows.firstMatch.frame.maxY - 60
        for _ in 0..<4 where !(model.exists && model.isHittable && model.frame.maxY < edge) { app.swipeUp(velocity: .slow) }
        XCTAssertTrue(model.label.contains("Auto"), model.label)
        model.tap()
        let haiku = app.buttons["choice-claude/claude-haiku-5-5"]
        XCTAssertTrue(haiku.waitForExistence(timeout: 8), "no list of models")
        haiku.tap()
        XCTAssertTrue(waitUntil { model.exists && model.label.contains("Haiku") }, "the model was not chosen")
        app.buttons["orchestrator-save"].tap()

        XCTAssertTrue(any(app, "gary-page").waitForExistence(timeout: 15), "the new one did not open")
        XCTAssertEqual(any(app, "gary-page").label, "Shop")
        let made = try XCTUnwrap(orchestrators().first)
        XCTAssertEqual(made["session_model"] as? String, "claude/claude-haiku-5-5")
        XCTAssertTrue((made["model"] as? String)?.contains("opus") == true, "\(made["model"] ?? "no model")")

        // its settings: another name and a folder
        app.buttons["orchestrator-settings"].tap()
        XCTAssertTrue(name.waitForExistence(timeout: 10), "the settings did not open")
        XCTAssertEqual(name.value as? String, "Shop")
        name.tap()
        name.typeText(" two\n")
        let folder = app.textFields["orchestrator-folder"]
        for _ in 0..<4 where !(folder.exists && folder.isHittable) { app.swipeUp() }
        folder.tap()
        folder.typeText("/srv/shop\n")
        keep(app, "orchestrator-settings")
        app.buttons["orchestrator-save"].tap()
        XCTAssertTrue(waitUntil { self.any(app, "gary-page").label.hasSuffix("two") }, "the page has the old name")
        XCTAssertEqual(orchestrators().first?["folder"] as? String, "/srv/shop")

        // archived: gone from the list, and brought back from under it
        try end(app, "orchestrator-archive", "Archive")
        let archived = app.buttons["orchestrators-archived"].firstMatch
        XCTAssertTrue(archived.waitForExistence(timeout: 15), "it is not under Archived")
        XCTAssertTrue(orchestrators().isEmpty)
        archived.tap()
        let row = app.buttons["orchestrator-row"].firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 8))
        row.press(forDuration: 1.2)
        let back = app.buttons["Bring back"].firstMatch
        XCTAssertTrue(back.waitForExistence(timeout: 8), "no Bring back in its menu")
        back.tap()
        XCTAssertTrue(waitUntil { self.orchestrators().count == 1 }, "it was not brought back")
        XCTAssertTrue(waitUntil { !archived.exists })

        // deleted: asked first, then the empty page
        row.tap()
        XCTAssertTrue(any(app, "gary-page").waitForExistence(timeout: 15))
        try end(app, "orchestrator-delete", "Delete")
        XCTAssertTrue(first.waitForExistence(timeout: 15), "the list is not empty")
        XCTAssertTrue(orchestrators().isEmpty)
    }

    @MainActor
    func testHomeSendsWhereItWasChosenToAndRemembersIt() throws {
        let before = messages("s-web")
        var app = launch(page: "home", more: ["-gary.home.target", "nothing"])
        let target = app.buttons["home-target"].firstMatch
        XCTAssertTrue(target.waitForExistence(timeout: 60), "Home has no choice of where the message goes")
        XCTAssertTrue(target.label.contains("New chat"), "it does not start as a new chat: \(target.label)")
        choose(app, "Website")
        XCTAssertTrue(waitUntil { target.label.contains("Website") }, target.label)
        keep(app, "home-target")
        send(app, "Is the form in order")
        XCTAssertEqual(any(app, "gary-page").label, "Website")
        XCTAssertEqual(messages("s-web"), before + 1, "the message did not land in the orchestrator")
        XCTAssertTrue(newChats().isEmpty)

        // opened again: the last choice is there. Then a new chat.
        app = launch(page: "home")
        let again = app.buttons["home-target"].firstMatch
        XCTAssertTrue(again.waitForExistence(timeout: 60))
        XCTAssertTrue(waitUntil { again.label.contains("Website") }, "the choice was forgotten: \(again.label)")
        choose(app, "New chat")
        XCTAssertTrue(waitUntil { again.label.contains("New chat") }, again.label)
        send(app, "Something of its own")
        XCTAssertEqual(newChats().count, 1, "no new chat was made")
        XCTAssertEqual(messages("s-web"), before + 1)
    }

    // --- helpers -------------------------------------------------------------------------------

    /// Archive or Delete at the end of the settings, and yes to what it asks.
    @MainActor
    private func end(_ app: XCUIApplication, _ id: String, _ word: String) throws {
        app.buttons["orchestrator-settings"].tap()
        let button = app.buttons[id].firstMatch
        XCTAssertTrue(app.textFields["orchestrator-name"].waitForExistence(timeout: 10))
        for _ in 0..<6 where !(button.exists && button.isHittable) { app.swipeUp() }
        button.tap()
        let yes = app.buttons.matching(NSPredicate(format: "label == %@ AND identifier != %@", word, id)).firstMatch
        XCTAssertTrue(yes.waitForExistence(timeout: 8), "\(word) did not ask first")
        keep(app, id)
        yes.tap()
    }

    @MainActor
    private func choose(_ app: XCUIApplication, _ name: String) {
        app.buttons["home-target"].firstMatch.tap()
        let item = app.buttons.matching(NSPredicate(format: "label == %@", name)).firstMatch
        XCTAssertTrue(item.waitForExistence(timeout: 8), "\(name) is not in the menu")
        item.tap()
    }

    @MainActor
    private func send(_ app: XCUIApplication, _ words: String) {
        let composer = any(app, "home-composer")
        composer.tap()
        composer.typeText(words)
        app.buttons["home-send"].tap()
        let answer = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "Here is what I found.")).firstMatch
        XCTAssertTrue(answer.waitForExistence(timeout: 30), "no answer to \(words)")
    }

    @MainActor
    private func launch(page: String, more: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token", "-garyPage", page] + more
        app.launch()
        return app
    }

    @MainActor
    private func any(_ app: XCUIApplication, _ id: String) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: id).firstMatch
    }

    @MainActor
    private func row(_ app: XCUIApplication, _ title: String) -> XCUIElement {
        app.buttons.matching(identifier: "session-row")
            .matching(NSPredicate(format: "label CONTAINS %@", title)).firstMatch
    }

    @MainActor
    private func waitUntil(_ seconds: Double = 12, _ holds: () -> Bool) -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while Date() < end {
            if holds() { return true }
            RunLoop.current.run(until: Date().addingTimeInterval(0.3))
        }
        return holds()
    }

    @MainActor
    private func keep(_ app: XCUIApplication, _ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    private func fake(_ body: String) {
        _ = request("POST", "/v1/_fake", body)
    }

    private func object(_ path: String) -> [String: Any] {
        (try? JSONSerialization.jsonObject(with: Data(request("GET", path).utf8)) as? [String: Any]) ?? [:]
    }

    private func orchestrators() -> [[String: Any]] {
        object("/v1/orchestrators")["orchestrators"] as? [[String: Any]] ?? []
    }

    /// The ids in one group of the first orchestrator's panel.
    private func group(_ name: String) -> [String] {
        let rows = object("/v1/orchestrators/s-main/sessions")[name] as? [[String: Any]] ?? []
        return rows.compactMap { $0["id"] as? String }
    }

    private func messages(_ id: String) -> Int {
        object("/v1/sessions/\(id)")["message_count"] as? Int ?? -1
    }

    private func newChats() -> [String] {
        let rows = object("/v1/sessions?limit=200")["sessions"] as? [[String: Any]] ?? []
        return rows.compactMap { $0["id"] as? String }.filter { $0.hasPrefix("s-new-") }
    }

    private final class Answer: @unchecked Sendable {
        var text = ""
    }

    private func request(_ method: String, _ path: String, _ body: String? = nil) -> String {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:7517" + path)!)
        request.httpMethod = method
        request.httpBody = body.map { Data($0.utf8) }
        request.setValue("Bearer ci-fake-token", forHTTPHeaderField: "Authorization")
        let done = DispatchSemaphore(value: 0)
        let answer = Answer()
        URLSession.shared.dataTask(with: request) { data, _, _ in
            answer.text = data.map { String(decoding: $0, as: UTF8.self) } ?? ""
            done.signal()
        }.resume()
        _ = done.wait(timeout: .now() + 10)
        return answer.text
    }
}
