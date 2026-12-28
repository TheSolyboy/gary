import GaryKit
import Testing

@testable import Gary

/// Back goes one level up, and out in the end: never round in a ring.
@MainActor
@Suite("The way back") struct WayBackTests {
    /// Back on the list itself takes it away: under it is the chat on screen.
    private func back(_ app: AppModel) { app.path.removeLast() }

    @Test func fromTheListIntoOneAndOutAgain() {
        let app = AppModel()
        app.open(session: "a-chat")
        app.show(.orchestrators)
        app.open(session: "one", list: true)
        #expect(app.fromList && app.path.isEmpty && app.route == .session("one"))
        app.show(.orchestrators)  // the arrow on its page
        #expect(app.path.count == 1 && !app.fromList)
        back(app)
        #expect(app.route == .session("a-chat") && app.chatOnScreen && !app.fromList && app.cameFrom == nil)
    }

    @Test func throughSeveralOrchestratorsAndASessionOfOne() {
        let app = AppModel()
        app.show(.orchestrators)
        app.open(session: "one", list: true)
        app.open(session: "made", from: "one")
        #expect(app.cameFrom == "one" && app.fromList)
        app.open(session: "one")  // back to its page
        #expect(app.cameFrom == nil && app.fromList && app.route == .session("one"))
        app.show(.orchestrators)
        app.open(session: "two", list: true)
        // and by the side bar to the list, from a session of it
        app.open(session: "made-too", from: "two")
        app.show(.orchestrators)
        #expect(app.cameFrom == nil)
        back(app)
        #expect(app.route == .new(agent: nil) && !app.fromList && app.cameFrom == nil)
    }

    /// He was on one that he opened from Home: the list is not over an orchestrator after that.
    @Test func fromOneOpenedElsewhere() {
        let app = AppModel()
        app.mainID = "one"
        app.open(session: "one")
        app.show(.orchestrators)
        app.open(session: "two", list: true)
        app.show(.orchestrators)
        back(app)
        #expect(app.route == .new(agent: nil))
    }

    @Test func aNotificationLeavesTheListBehind() {
        let app = AppModel()
        app.show(.orchestrators)
        app.open(session: "one", list: true)
        app.open(session: "from-a-notification")
        #expect(!app.fromList && app.cameFrom == nil)
        app.show(.orchestrators)
        back(app)
        #expect(app.route == .session("from-a-notification"))
    }
}
