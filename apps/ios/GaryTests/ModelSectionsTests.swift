import GaryKit
import Testing

/// A model picker says who runs each model and how it is paid for, as GET /v1/models has it.
struct ModelSectionsTests {
    let models = Models(providers: [
        ModelGroup(name: "anthropic", access: "key", models: ["claude-sonnet-5-6"]),
        ModelGroup(name: "claude", access: "subscription", models: ["claude-sonnet-5-6", "claude-opus-5-6"]),
        ModelGroup(name: "local", access: "none", models: ["org/small"]),
    ])

    @Test func theSameModelStandsUnderEachProvider() {
        #expect(models.sections().map(\.title) == ["Anthropic · API key", "Claude · Subscription", "Local · No API key"])
        #expect(models.sections()[0].specs == ["anthropic/claude-sonnet-5-6"])
        #expect(models.sections()[1].specs.first == "claude/claude-sonnet-5-6")
        #expect(models.sections()[2].specs == ["local/org/small"])
    }

    @Test func theChosenModelNamesItsProvider() {
        #expect(models.providerLabel(of: "claude/claude-sonnet-5-6") == "Claude · Subscription")
        #expect(models.providerLabel(of: "anthropic/claude-sonnet-5-6") == "Anthropic · API key")
        #expect(models.providerLabel(of: "local/org/small") == "Local · No API key")
    }

    @Test func aModelTakenOffTheListIsStillThere() {
        #expect(models.sections(with: "claude/claude-opus-4").map(\.title) == models.sections().map(\.title))
        #expect(models.sections(with: "claude/claude-opus-4")[1].specs.first == "claude/claude-opus-4")
        let gone = models.sections(with: "openai/gpt-5")
        #expect(gone.count == 4 && gone[0] == ModelSection(title: "OpenAI", specs: ["openai/gpt-5"]))
        // not a model: Automatic, Same as the chat
        #expect(models.sections(with: "").count == 3 && models.sections(with: "chat").count == 3)
    }

    @Test func howItIsPaidForIsNeverGuessed() {
        #expect(providerLabel("claude", access: nil) == "Claude")
        #expect(providerLabel("claude", access: "something-new") == "Claude")
        #expect(Models().sections(with: "claude/claude-opus-5-6") == [ModelSection(title: "Claude", specs: ["claude/claude-opus-5-6"])])
    }
}
