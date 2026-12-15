import XCTest

final class MemoryTests: XCTestCase {
    @MainActor
    func testMemoryGraphOpensAndSwitchesToList() throws {
        let server = "http://127.0.0.1:7517"
        let health = try XCTUnwrap(URL(string: "\(server)/v1/health"))
        try XCTSkipUnless((try? Data(contentsOf: health)) != nil, "the fake gary serve is not running")

        let app = XCUIApplication()
        app.launchArguments = ["-garyURL", server, "-garyToken", "ci-fake-token", "-garyPage", "memory"]
        app.launch()
        let count = app.descendants(matching: .any)
            .matching(NSPredicate(format: "label MATCHES %@", ".*[1-9][0-9]* memories"))
            .firstMatch
        XCTAssertTrue(count.waitForExistence(timeout: 15))
        let mode = app.descendants(matching: .any).matching(identifier: "memory-mode").firstMatch
        mode.tap()
        XCTAssertTrue(app.textFields["memory-search"].waitForExistence(timeout: 5))
    }
}
