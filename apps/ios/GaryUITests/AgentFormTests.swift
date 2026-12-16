import XCTest

/// Every row a person taps in Settings > Agents and in an agent's form does its thing on the first
/// tap. An earlier UI test found a row here whose first tap opened nothing and whose second did,
/// and a row a person has to tap twice is a fault in the app. Each tap below is made once, and the
/// test fails if what the tap is for has not happened.
///
/// Runs against the fake gary serve (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517), which has
/// the agents Gary and Merlin; without it the test skips.
final class AgentFormTests: XCTestCase {
    /// What did not happen on the first tap.
    private var missed: [String] = []

    override func setUpWithError() throws {
        continueAfterFailure = true
        try XCTSkipUnless(fakeDaemonIsUp(), "the fake gary serve is not running on 127.0.0.1:7517")
    }

    @MainActor
    func testEveryRowOfTheAgentFormTakesOneTap() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token", "-garyPage", "settings-agents"]
        app.launch()

        // the list: an agent's row opens its form
        let row = app.buttons["agent-merlin"]
        // the first launch of a run, on a simulator that has just started, has taken over 15 s
        XCTAssertTrue(row.waitForExistence(timeout: 60), "no Merlin in Settings > Agents")
        let name = app.textFields["agent-name"]
        once("the agent's row opens the form", app, tap: row) { name.waitForExistence(timeout: 8) }
        if !name.exists {
            // the fault itself: a second tap, so the rest of the form can still be checked
            row.tap()
            XCTAssertTrue(name.waitForExistence(timeout: 8), "the agent form did not open on a second tap either")
        }
        keep(app, "agent-form")

        // the name, and a colour
        once("the name takes the keyboard", app, tap: name) { self.focused(name) }
        let swatch = app.buttons["#5bd68a"]
        once("a colour is chosen", app, tap: swatch) { swatch.isSelected }

        // the model: a pushed list of the app's own rows; a row chooses and goes back
        let model = app.buttons["agent-model"]
        XCTAssertTrue(model.waitForExistence(timeout: 5), "no model row in the agent form")
        let haiku = app.buttons["choice-claude/claude-haiku-5-5"]
        once("the model row opens its list", app, tap: model) { haiku.waitForExistence(timeout: 6) }
        if haiku.exists {
            keep(app, "agent-form-model-list")
            once("a model is chosen and the list goes", app, tap: haiku) {
                name.waitForExistence(timeout: 6) && model.label.contains("Haiku")
            }
        }

        // the effort: a menu
        let effort = app.buttons["agent-effort"]
        XCTAssertTrue(effort.waitForExistence(timeout: 5), "no effort row in the agent form")
        let low = app.buttons["Low"]
        once("the effort row opens its menu", app, tap: effort) { low.waitForExistence(timeout: 6) }
        if low.exists {
            once("an effort is chosen", app, tap: low) { effort.label.contains("Low") || (effort.value as? String ?? "").contains("Low") }
        }

        // the memory bank and the instructions
        let bank = app.textFields["agent-bank"]
        if !(bank.exists && bank.isHittable) { app.swipeUp() }
        once("the memory bank takes the keyboard", app, tap: bank) { self.focused(bank) }
        let instructions = app.textViews["agent-instructions"]
        if !(instructions.exists && instructions.isHittable) { app.swipeUp() }
        once("the instructions take the keyboard", app, tap: instructions) { self.focused(instructions) }

        // Cancel closes it, and Add an agent opens an empty one
        once("Cancel closes the form", app, tap: app.buttons["Cancel"]) { self.gone(name) }
        let add = app.buttons["agent-add"]
        XCTAssertTrue(add.waitForExistence(timeout: 5), "no Add an agent")
        once("Add an agent opens the form", app, tap: add) { name.waitForExistence(timeout: 8) }
        if name.exists { once("Cancel closes the new agent's form", app, tap: app.buttons["Cancel"]) { self.gone(name) } }

        print("Test timing agent-form missed=\(missed)")
        XCTAssertEqual(missed, [], "these needed more than one tap")
    }

    // --- helpers -------------------------------------------------------------------------------

    /// One tap, then what it is for. A miss keeps a picture of what was on the screen.
    @MainActor
    private func once(_ what: String, _ app: XCUIApplication, tap element: XCUIElement, _ done: () -> Bool) {
        guard element.waitForExistence(timeout: 5) else {
            missed.append("\(what): nothing to tap")
            keep(app, "agent-form-missing \(what)")
            return
        }
        let start = Date()
        element.tap()
        let tapped = Date()
        let ok = done()
        let ms = { (a: Date, b: Date) in Int(b.timeIntervalSince(a) * 1000) }
        print("Test timing agent-form \"\(what)\" ok=\(ok) tap=\(ms(start, tapped))ms after=\(ms(tapped, Date()))ms")
        if !ok {
            missed.append(what)
            keep(app, "agent-form-missed \(what)")
        }
    }

    @MainActor
    private func focused(_ element: XCUIElement) -> Bool {
        let deadline = Date().addingTimeInterval(5)
        while Date() < deadline {
            if (element.value(forKey: "hasKeyboardFocus") as? Bool) == true { return true }
            usleep(200_000)
        }
        return false
    }

    @MainActor
    private func gone(_ element: XCUIElement) -> Bool {
        let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: element)
        return XCTWaiter().wait(for: [gone], timeout: 6) == .completed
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
