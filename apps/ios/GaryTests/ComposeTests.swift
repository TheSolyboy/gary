import Foundation
import GaryKit
import Testing

@Suite("The composer: links and the menu under /")
struct ComposeTests {
    private func links(_ text: String) -> [String] {
        linkRanges(text).map { (text as NSString).substring(with: $0) }
    }

    @Test func findsTypedAndPastedLinks() {
        #expect(
            links("se https://example.com/a?b=1#c og http://localhost:7391/x")
                == ["https://example.com/a?b=1#c", "http://localhost:7391/x"])
        #expect(links("www.example.com er nede") == ["www.example.com"])
        #expect(links("første linje\nhttps://example.com\nsiste") == ["https://example.com"])
    }

    @Test func leavesTheSentencesMarksOutside() {
        #expect(links("Les https://example.com/docs.") == ["https://example.com/docs"])
        #expect(links("(se https://example.com/a), ok?") == ["https://example.com/a"])
        #expect(
            links("https://en.wikipedia.org/wiki/Gary_(given_name)!")
                == ["https://en.wikipedia.org/wiki/Gary_(given_name)"])
    }

    @Test func aHalfTypedAddressIsNoLinkYet() {
        #expect(links("https://").isEmpty)
        #expect(links("www.").isEmpty)
        #expect(links("www.example").isEmpty)
        #expect(links("ingen lenker her, bare tekst.no/sti").isEmpty)
    }

    @Test func rangesCountTheWayATextViewDoes() {
        // letters outside the basic plane take two UTF-16 units before the link
        let text = "𝒳 https://example.com"
        let range = linkRanges(text)[0]
        #expect(range.location == 3 && range.length == 19)
    }

    private let commands = [SlashRow(name: "compress", about: "Compact this chat now", kind: .command)]
    private let skills = [
        SlashRow(name: "graphify", about: "Turn notes into a graph", kind: .skill),
        SlashRow(name: "weekly-review", about: "Sunday review of the week", kind: .skill),
        SlashRow(name: "notes", about: "Take notes, new ones too", kind: .skill),
    ]

    private func names(_ query: String) -> [String] {
        slashRows(query, commands: commands, skills: skills).map(\.name)
    }

    @Test func theMenuOpensWhileTheFirstWordIsTyped() {
        #expect(slashQuery("/") == "")
        #expect(slashQuery("/Gra") == "gra")
        #expect(slashQuery("/graphify ") == nil)
        #expect(slashQuery("/etc/hosts") == nil)
        #expect(slashQuery("hei /gra") == nil)
        #expect(slashQuery("") == nil)
    }

    @Test func theMenuFiltersAsYouType() {
        #expect(names("") == ["compress", "graphify", "weekly-review", "notes"])
        #expect(names("gra") == ["graphify"])
        #expect(names("review") == ["weekly-review"])
        #expect(names("no") == ["notes", "compress", "graphify"])
        #expect(names("zzz").isEmpty)
    }
}

@Suite("A skill loaded with /name")
struct SkillLoadedTests {
    @Test func showsWhichSkillWasUsedLiveAndFromHistory() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "/graphify notatene")
        t.apply([ev("skill_loaded", ["name": "graphify"])])
        #expect(t.items.map(\.kind) == ["user", "skill"])
        if case .skill(_, let name) = t.items[1] { #expect(name == "graphify") }

        let stored = Transcript.from(messages: [
            StoredMessage(
                role: "user",
                content: [
                    ContentBlock(type: "text", text: "[The owner typed /graphify: the skill is loaded.]"),
                    ContentBlock(type: "text", text: "/graphify notatene"),
                ],
                meta: ["label": "/graphify notatene", "skills": ["graphify"]]),
        ])
        // the words typed, never the skill's text; then the same row
        #expect(stored.items.map(\.kind) == ["user", "skill"])
        #expect(stored.text(at: 0) == "/graphify notatene")
    }
}
