import GaryKit
import Testing

@Suite("The top of a chat") struct ChatHeaderTests {
    @Test func theVoiceModelWhileHeTalksAndTheChatsOwnElse() {
        let chat = "claude/claude-opus-5-6"
        let closed = chatHeader(model: chat, effort: "high", voice: nil)
        #expect(closed.model == chat && closed.effort == "high")
        func voice(_ model: String, _ effort: String?) -> VoiceWho {
            VoiceWho(model: model, own: model != chat, effort: effort, readOnly: false, known: true, choice: .set)
        }
        let open = chatHeader(model: chat, effort: "high", voice: voice("grok/grok-4.7", "medium"))
        #expect(open.model == "grok/grok-4.7" && open.effort == "medium")
        // an effort that is not chosen for the voice is the chat's
        #expect(chatHeader(model: chat, effort: "high", voice: voice("grok/grok-4.7", nil)).effort == "high")
    }
}
