import GaryKit
import Testing

@Suite("The part of a long chat that is laid out")
struct TranscriptWindowTests {
    @Test func aShortChatIsAllOfIt() {
        let window = TranscriptWindow()
        #expect(window.start(of: 0) == 0 && window.start(of: 1) == 0 && window.start(of: TranscriptWindow.page) == 0)
    }

    @Test func theNewestAreFollowedAndWhatIsReadStays() {
        var window = TranscriptWindow()
        #expect(window.start(of: 100) == 80 && window.start(of: 103) == 83)
        window.hold(count: 103)
        #expect(window.start(of: 140) == 83)
        window.follow()
        #expect(window.start(of: 140) == 120)
    }

    @Test func olderOnesComeUntilThereAreNone() {
        var window = TranscriptWindow()
        let one = window.older(count: 50)
        #expect(one && window.start(of: 50) == 10)
        let two = window.older(count: 50)
        #expect(two && window.start(of: 50) == 0)
        let three = window.older(count: 50)
        #expect(!three && window.start(of: 50) == 0)
    }

    @Test func aChatReadAgainThatIsShorterStillShowsSomething() {
        var window = TranscriptWindow()
        window.hold(count: 100)
        #expect(window.start(of: 5) == 4 && window.start(of: 0) == 0)
    }
}
