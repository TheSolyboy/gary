import Foundation
import GaryKit
import Testing

// The composer's drafts, as apps/desktop/src/lib/drafts.test.ts checks them.
@Suite("Drafts")
struct DraftsTests {
    let suite = "gary.tests.drafts.\(UUID().uuidString)"

    @Test func keepsADraftPerChatAndOnePerAgentForANewChat() throws {
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let drafts = Drafts(defaults: defaults)
        drafts.save(Drafts.key(session: "s1"), "half a thought")
        drafts.save(Drafts.key(session: nil, agent: "seneca"), "for seneca")
        #expect(drafts.load(Drafts.key(session: "s1")) == "half a thought")
        #expect(drafts.load(Drafts.key(session: "s2")) == "")
        #expect(drafts.load(Drafts.key(session: nil, agent: "seneca")) == "for seneca")
        #expect(drafts.load(Drafts.key(session: nil)) == "")
        #expect(Drafts.key(session: nil) == "new.gary")
        #expect(Drafts.key(session: "s1", agent: "seneca") == "s1")
    }

    @Test func forgetsADraftThatIsEmptied() throws {
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let drafts = Drafts(defaults: defaults)
        drafts.save("s1", "text")
        drafts.save("s1", "   ")
        #expect(drafts.load("s1") == "")
        #expect(defaults.object(forKey: Drafts.prefix + "s1") == nil)
    }

    @Test func homeHasItsOwn() throws {
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let drafts = Drafts(defaults: defaults)
        drafts.save(Drafts.home, "for home")
        #expect(drafts.load(Drafts.home) == "for home")
        #expect(drafts.load(Drafts.key(session: nil)) == "")
    }
}
