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
            .matching(NSPredicate(format: "label CONTAINS %@", "90 memories"))
            .firstMatch
        XCTAssertTrue(count.waitForExistence(timeout: 15))
        app.segmentedControls["memory-mode"].buttons["List"].tap()
        let memory = app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Jellyfin")).firstMatch
        XCTAssertTrue(memory.waitForExistence(timeout: 10))
    }
}
