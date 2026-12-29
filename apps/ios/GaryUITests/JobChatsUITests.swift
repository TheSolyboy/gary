import XCTest

/// What becomes of a job's chats (API 46), in the real app against the fake gary serve: a deleted
/// job's are reached from Jobs, opened and deleted there, and deleting a job asks about its own.
final class JobChatsUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
        try XCTSkipUnless(
            request("GET", "/v1/health").contains("\"ok\""), "the fake gary serve is not running on 127.0.0.1:7517")
        _ = request("POST", "/v1/_fake", #"{"api": 46, "orchestrators": "reset", "left_chats": 2}"#)
    }

    override func tearDownWithError() throws {
        _ = request("POST", "/v1/_fake", #"{"left_chats": 0}"#)
    }

    @MainActor
    func testChatsOfADeletedJobAreFoundAndDeleted() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", "http://127.0.0.1:7517", "-garyToken", "ci-fake-token", "-garyPage", "jobs"]
        app.launch()
        let way = app.buttons["job-chats-left"].firstMatch
        XCTAssertTrue(way.waitForExistence(timeout: 60), "Jobs does not say there are chats without a job")
        reach(app, way)
        keep(app, "jobs-chats-link")
        way.tap()
        let chat = app.buttons["job-chat-s-left-0"].firstMatch
        XCTAssertTrue(chat.waitForExistence(timeout: 30), "the chats are not listed")
        keep(app, "jobs-chats-left")
        chat.swipeLeft()
        let delete = app.buttons["job-chat-delete"].firstMatch
        XCTAssertTrue(delete.waitForExistence(timeout: 10), "a swipe offers no Delete")
        delete.tap()
        XCTAssertTrue(app.staticTexts["Delete this chat for good?"].firstMatch.waitForExistence(timeout: 10), "it does not ask")
        keep(app, "jobs-chats-ask")
        let yes = app.buttons.matching(NSPredicate(format: "label == 'Delete' AND identifier != 'job-chat-delete'")).firstMatch
        XCTAssertTrue(yes.waitForExistence(timeout: 10))
        yes.tap()
        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: chat)
        XCTAssertEqual(XCTWaiter().wait(for: [gone], timeout: 20), .completed, "the chat is still listed")
        XCTAssertTrue(request("GET", "/v1/job-chats").contains("\"total\": 1"), "Gary still has it")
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
