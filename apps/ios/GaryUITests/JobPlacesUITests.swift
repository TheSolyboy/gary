import XCTest

/// Where a job sends its answer (API 44), in the real app against the fake gary serve
/// (apps/ios/ci/fake_daemon.py on 127.0.0.1:7517; without it the test skips): the list says it, a
/// job whose session was deleted says so, and a new one is given a session and a condition.
final class JobPlacesUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(
            request("GET", "/v1/health").contains("\"ok\""), "the fake gary serve is not running on 127.0.0.1:7517")
        _ = request("POST", "/v1/_fake", #"{"api": 44, "orchestrators": "reset"}"#)
    }

    override func tearDownWithError() throws {
        for job in jobs() where job["name"] as? String == "Watch the PR" {
            _ = request("DELETE", "/v1/jobs/\(job["id"] as? String ?? "")")
        }
    }

    @MainActor
    func testAJobIsGivenASessionAndACondition() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token", "-garyPage", "jobs"]
        app.launch()
        let gone = app.staticTexts["to Clean up the disk (deleted)"].firstMatch
        let labelled = app.descendants(matching: .any).matching(
            NSPredicate(format: "label CONTAINS %@", "since the session")).firstMatch
        XCTAssertTrue(gone.waitForExistence(timeout: 60) || labelled.exists, "the list does not say where a job goes")
        keep(app, "jobs-list")

        app.buttons["job-add"].firstMatch.tap()
        let name = app.textFields["job-name"].firstMatch
        XCTAssertTrue(name.waitForExistence(timeout: 15), "no form")
        name.tap()
        name.typeText("Watch the PR")
        let prompt = app.textViews["job-prompt"].firstMatch
        prompt.tap()
        prompt.typeText("Look at the pull request.")
        let place = app.descendants(matching: .any).matching(identifier: "job-place").firstMatch
        reach(app, place)
        place.tap()
        let choice = app.descendants(matching: .any).matching(
            NSPredicate(format: "label CONTAINS %@", "Session: Why is the backup job slow?")).firstMatch
        XCTAssertTrue(choice.waitForExistence(timeout: 15), "the sessions are not among the places")
        keep(app, "jobs-places")
        choice.tap()
        let condition = app.descendants(matching: .any).matching(identifier: "job-only-if-field").firstMatch
        XCTAssertTrue(condition.waitForExistence(timeout: 15), "the form did not come back")
        reach(app, condition)
        condition.tap()
        condition.typeText("it has new comments")
        keep(app, "jobs-form")
        app.buttons["job-save"].firstMatch.tap()
        XCTAssertTrue(app.buttons["job-add"].firstMatch.waitForExistence(timeout: 15), "the form did not close")

        let made = jobs().first { $0["name"] as? String == "Watch the PR" }
        XCTAssertEqual(made?["prompt"] as? String, "Look at the pull request.", "the form lost what was written")
        XCTAssertEqual(made?["deliver"] as? String, "session")
        XCTAssertEqual((made?["deliver_to"] as? [String: Any])?["id"] as? String, "s-tools")
        XCTAssertEqual(made?["only_if"] as? String, "it has new comments")
    }

    @MainActor
    private func reach(_ app: XCUIApplication, _ element: XCUIElement) {
        for _ in 0..<6 where !(element.exists && element.isHittable) { app.swipeUp() }
    }

    @MainActor
    private func keep(_ app: XCUIApplication, _ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    private final class Answer: @unchecked Sendable {
        var text = ""
    }

    private func jobs() -> [[String: Any]] {
        let answer = try? JSONSerialization.jsonObject(with: Data(request("GET", "/v1/jobs").utf8)) as? [String: Any]
        return answer?["jobs"] as? [[String: Any]] ?? []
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
