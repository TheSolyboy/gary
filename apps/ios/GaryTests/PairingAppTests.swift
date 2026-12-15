import Foundation
import GaryKit
import Testing

@testable import Gary

// The app's side of a connection that arrives from outside: whatever state it is in, a connect link
// is only a question; nothing is stored and no request goes to that server before the person
// agrees, a no leaves everything as it was, and a yes that does not work changes nothing either.

@MainActor
@Suite("Pairing: the app asks first")
struct PairingAppTests {
    /// A server nothing listens on: a connection to it can only fail, fast.
    private static let stranger = URL(string: "gary://connect?url=http%3A%2F%2F127.0.0.1%3A1&token=stranger")!

    private func model(_ phase: AppModel.Phase) -> AppModel {
        let model = AppModel()
        model.phase = phase
        return model
    }

    @Test(arguments: [AppModel.Phase.starting, .connect, .ready])
    func aConnectLinkOnlyAsksWhateverTheStateOfTheApp(phase: AppModel.Phase) throws {
        let app = model(phase)
        let kept = app.store.load()
        app.handle(url: Self.stranger)
        let offer = try #require(app.gate.offer)
        #expect(offer.address.text == "http://127.0.0.1:1")
        // the screen did not change, nothing was connected, nothing was kept
        #expect(app.phase == phase)
        #expect(app.client == nil && app.kept == nil && app.health == nil)
        #expect(app.store.load() == kept)
        #expect(!app.pairingChecking && app.pairingFailure == nil)
    }

    @Test func sayingNoLeavesEverythingAsItWas() throws {
        let app = model(.connect)
        let kept = app.store.load()
        app.handle(url: Self.stranger)
        let offer = try #require(app.gate.offer)
        app.declinePairing(offer.id)
        #expect(app.gate.offer == nil)
        #expect(app.phase == .connect && app.client == nil && app.store.load() == kept)
        #expect(app.connectProblem == nil && app.pairingFailure == nil)
    }

    @Test func aYesThatCannotConnectChangesNothingAndSaysWhy() async throws {
        let app = model(.connect)
        let kept = app.store.load()
        app.handle(url: Self.stranger)
        await app.agreePairing(try #require(app.gate.offer).id)
        #expect(app.gate.offer == nil && !app.pairingChecking)
        #expect(app.phase == .connect && app.client == nil && app.store.load() == kept)
        #expect(app.connectProblem != nil)
    }

    @Test func aYesThatCannotConnectLeavesAConnectedPhoneConnectedAndTellsThePerson() async throws {
        let app = model(.ready)
        let kept = app.store.load()
        app.handle(url: Self.stranger)
        await app.agreePairing(try #require(app.gate.offer).id)
        #expect(app.phase == .ready && app.store.load() == kept)
        #expect(app.pairingFailure?.contains("Your connection is unchanged.") == true)
        #expect(app.pairingFailure?.contains("http://127.0.0.1:1") == true)
    }

    @Test func anAnswerToAnOfferThatIsGoneDoesNothing() async throws {
        let app = model(.connect)
        app.handle(url: Self.stranger)
        let old = try #require(app.gate.offer)
        app.handle(url: URL(string: "gary://connect?url=http%3A%2F%2F127.0.0.1%3A2&token=other")!)
        let newer = try #require(app.gate.offer)
        #expect(newer.id != old.id)
        await app.agreePairing(old.id)  // the alert of the older one was answered late
        #expect(app.gate.offer == newer)
        #expect(app.connectProblem == nil && !app.pairingChecking)
    }

    @Test func aLinkThatNamesNoUsableServerIsIgnored() {
        let app = model(.connect)
        app.handle(url: URL(string: "gary://connect?url=ftp%3A%2F%2Fexample.com&token=t")!)
        app.handle(url: URL(string: "gary://connect?url=https%3A%2F%2Fexample.com")!)
        #expect(app.gate.offer == nil)
        #expect(!app.offerPairing(Connection(url: "ftp://example.com", token: "t"), from: .scan))
    }

    @Test func aSessionLinkOpensAChatOnlyOnAConnectedPhone() {
        let url = URL(string: "gary://session/s-live")!
        let waiting = model(.connect)
        waiting.handle(url: url)
        #expect(waiting.route == .new(agent: nil))
        let connected = model(.ready)
        connected.handle(url: url)
        #expect(connected.route == .session("s-live"))
        // and never a path that climbs out of the session's own
        let careful = model(.ready)
        careful.handle(url: URL(string: "gary://session/..%2F..%2Fv1%2Fconfig")!)
        #expect(careful.route == .new(agent: nil))
    }

    @Test func aSessionLinkDuringStartIsHeldForTheSavedConnection() {
        Router.pendingSession = nil
        let app = model(.starting)
        app.handle(url: URL(string: "gary://session/s-live")!)
        #expect(Router.takePending() == "s-live")
    }
}
