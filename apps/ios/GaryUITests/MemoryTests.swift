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
        // while the 3D picture starts the app is busy, and a tap can be lost: again until it took
        let list = app.segmentedControls["memory-mode"].buttons["List"]
        for _ in 0..<3 where !list.isSelected {
            list.tap()
            let taken = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isSelected == true"), object: list)
            _ = XCTWaiter.wait(for: [taken], timeout: 10)
        }
        XCTAssertTrue(list.isSelected, "List cannot be chosen")
        let memory = app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Jellyfin")).firstMatch
        XCTAssertTrue(memory.waitForExistence(timeout: 10))
    }
}
