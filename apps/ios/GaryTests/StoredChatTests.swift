import Foundation
import GaryKit
import Testing

/// A long chat in parts (API 45): what is here, what is asked for, and that nothing on screen
/// changes its key when older messages come in.
@Suite("A chat in parts") struct StoredChatTests {
    private let whole: [StoredMessage] = (0..<200).map { n in
        StoredMessage(role: n % 2 == 0 ? "user" : "assistant", text: n % 2 == 0 ? "question \(n)" : "answer \(n)")
    }

    private func detail(_ messages: ArraySlice<StoredMessage>, from: Int?) throws -> SessionDetail {
        var out = try JSONDecoder().decode(
            SessionDetail.self,
            from: Data(#"{"id": "s", "title": "t", "agent": "gary", "model": "m/m", "updated_at": "2026-12-28T10:00:00Z"}"#.utf8))
        out.messages = Array(messages)
        out.messagesFrom = from
        return out
    }

    private func page(_ range: Range<Int>) -> MessagePage {
        MessagePage(messages: Array(whole[range]), from: range.lowerBound)
    }

    @Test func theEndFirstAndOlderOnesBeforeIt() throws {
        var chat = StoredChat()
        chat.take(try detail(whole[140...], from: 140))
        #expect(chat.hasOlder && chat.from == 140 && chat.end == 200)
        let first = chat.transcript()
        let twice = chat.add(page(80..<140))
        #expect(twice && chat.from == 80)
        let more = chat.transcript()
        // the same rows, with the same keys, and others before them
        #expect(Array(more.items.suffix(first.items.count)) == first.items)
        #expect(Set(more.items.map(\.id)).count == more.items.count)
        // put in before a transcript that lives, they are what a new read of it all would draw
        var live = first
        live.prepend(
            Transcript.from(messages: Array(whole[80..<140]), first: 80, anchor: 140))
        #expect(live.items == more.items)
        // not where they belong: left out
        let again = chat.add(page(80..<140))
        let apart = chat.add(page(0..<60))
        #expect(!again && !apart && chat.from == 80)
        _ = chat.add(page(0..<80))
        #expect(!chat.hasOlder && chat.messages == whole)
    }

    @Test func readAgainKeepsWhatHeScrolledUpTo() throws {
        var chat = StoredChat()
        chat.take(try detail(whole[100..<160], from: 100))
        _ = chat.add(page(40..<100))
        let before = chat.transcript()
        // ten more came: the new end meets what is here
        let grown = try detail(whole[110..<170], from: 110)
        #expect(chat.missing(before: grown) == 0)
        chat.take(grown)
        #expect(chat.from == 40 && chat.messages == Array(whole[40..<170]))
        #expect(Array(chat.transcript().items.prefix(before.items.count)) == before.items)
        // many more came: what is between is asked for, and without it the chat begins anew
        let far = try detail(whole[190...], from: 190)
        #expect(chat.missing(before: far) == 20)
        var filled = chat
        filled.take(far, between: page(170..<190))
        #expect(filled.from == 40 && filled.messages == Array(whole[40...]))
        chat.take(far)
        #expect(chat.from == 190 && chat.messages == Array(whole[190...]))
    }

    @Test func anOlderGarySendsAllOfItAtOnce() throws {
        var chat = StoredChat()
        chat.take(try detail(whole[...], from: nil))
        #expect(!chat.hasOlder && chat.transcript() == Transcript.from(messages: whole))
    }

    @Test func theWindowStaysOnTheSameBlocks() {
        var window = TranscriptWindow()
        window.prepended(7)
        #expect(window.start(of: 50) == 30)  // the newest are followed
        window.hold(count: 50)
        window.prepended(12)
        #expect(window.start(of: 62) == 42)
    }
}
