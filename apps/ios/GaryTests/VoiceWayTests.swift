import Foundation
import GaryKit
import Testing

// The way into voice mode (Talk with Gary), and Settings > Voice's model, effort and read-only
// rule (API 28). The JSON is a real gary serve's, API 28, from a throwaway daemon.

/// GET /v1/voice from a real gary serve at API 28, as it came (voice off, the defaults).
private let realVoice28 = #"{"enabled": false, "ready": false, "provider": "elevenlabs", "voice": "", "tts_model": "eleven_flash_v2_5", "stt_model": "scribe_v3", "language": "", "model": "", "effort": "", "read_only": true}"#
/// The same after PATCH /v1/config {"voice": {"model": "claude/claude-haiku-5-5", "effort": "low", "read_only": false}}.
private let realVoice28Set = #"{"enabled": false, "ready": false, "provider": "elevenlabs", "voice": "", "tts_model": "eleven_flash_v2_5", "stt_model": "scribe_v3", "language": "", "model": "claude/claude-haiku-5-5", "effort": "low", "read_only": false}"#

private let health28 = Health(status: "ok", version: "0.1.0", api: 28)
private let health23 = Health(status: "ok", version: "0.1.0", api: 23)
private let on = VoiceSettings(enabled: true, ready: true)

@Suite("Talk with Gary")
struct TalkWayTests {
    @Test func readsTheSpokenTurnsSettings() throws {
        let fresh = try JSONDecoder().decode(VoiceSettings.self, from: Data(realVoice28.utf8))
        #expect(fresh.model == "" && fresh.effort == "" && fresh.readOnly)
        #expect(fresh == VoiceSettings(enabled: false, ready: false, ttsModel: "eleven_flash_v2_5", sttModel: "scribe_v3"))
        let set = try JSONDecoder().decode(VoiceSettings.self, from: Data(realVoice28Set.utf8))
        #expect(set.model == "claude/claude-haiku-5-5" && set.effort == "low" && !set.readOnly)
        // a Gary below API 28 sends none of the three: the defaults, which the app does not show
        let old = try JSONDecoder().decode(
            VoiceSettings.self, from: Data(#"{"enabled": true, "ready": true, "provider": "elevenlabs"}"#.utf8))
        #expect(old.model == "" && old.effort == "" && old.readOnly)
        #expect(hasVoiceModel(28) && !hasVoiceModel(27) && !hasVoiceModel(nil))
    }

    @Test func settingsComeBackInConfig() throws {
        let config = try JSONDecoder().decode(
            ConfigState.self, from: Data(#"{"model": "x", "voice": \#(realVoice28Set)}"#.utf8))
        #expect(config.voice?.model == "claude/claude-haiku-5-5")
        #expect(config.voice?.readOnly == false)
    }

    /// Every state in which the old composer drew no Talk button, one by one. The composer's own
    /// state (a draft, files, a dictation) is not an input at all: the state is ready, or it says why.
    @Test func everyStateHasAWayAndAReason() {
        #expect(talkState(health: nil, settings: nil, busy: false) == .unknown)
        #expect(talkState(health: nil, settings: on, busy: false) == .unknown)
        #expect(talkState(health: health23, settings: nil, busy: false) == .tooOld)
        #expect(talkState(health: Health(status: "ok", version: "0.1", api: nil), settings: on, busy: false) == .tooOld)
        #expect(talkState(health: health28, settings: nil, busy: false) == .notRead)
        #expect(talkState(health: health28, settings: VoiceSettings(enabled: false, ready: false), busy: false) == .off)
        #expect(talkState(health: health28, settings: VoiceSettings(enabled: true, ready: false), busy: false) == .noKey)
        #expect(talkState(health: health28, settings: on, busy: false) == .ready)
        // a turn running: the button is there and says so
        #expect(talkState(health: health28, settings: on, busy: true) == .busy)
        // an old Gary stays old even with a turn running
        #expect(talkState(health: health23, settings: nil, busy: true) == .tooOld)

        #expect(talkWhy(.ready) == nil)
        for state in [TalkState.unknown, .tooOld, .notRead, .off, .noKey, .busy] {
            let why = talkWhy(state)
            #expect(why != nil, "\(state) says nothing")
            #expect(!(why ?? "").contains("\n"), "\(state) is more than one line")
        }
        #expect(talkWhy(.tooOld) == "Voice mode needs a newer Gary. Update gary serve to use it.")
        #expect(talkWhy(.off) == "Voice is off. Turn it on in Settings > Voice.")
        #expect(talkWhy(.noKey) == "Voice needs an ElevenLabs key. Add it in Settings > Voice.")
        // the same words voice mode itself uses when it is opened some other way
        #expect(talkWhy(.notRead) == voiceBlocked(nil, api: 28))
        #expect(talkWhy(.off) == voiceBlocked(VoiceSettings(enabled: false, ready: false), api: 28))
    }

    @Test func dimmedOnlyWhenATapCanOnlySaySo() {
        #expect(!talkDimmed(.ready) && !talkDimmed(.unknown) && !talkDimmed(.notRead))
        #expect(talkDimmed(.tooOld) && talkDimmed(.off) && talkDimmed(.noKey) && talkDimmed(.busy))
        #expect(talkCaption(.tooOld) == "Needs a newer Gary")
        #expect(talkCaption(.ready) == nil && talkCaption(.off) == nil)
        // the link to Settings > Voice is on exactly the lines that name it: voice off, no key
        #expect(voiceLineLeadsToSettings(talkWhy(.off) ?? "") && voiceLineLeadsToSettings(talkWhy(.noKey) ?? ""))
        for state in [TalkState.unknown, .tooOld, .busy] {
            #expect(!voiceLineLeadsToSettings(talkWhy(state) ?? ""), "\(state) has a link nothing there can fix")
        }
        #expect(voiceLineLeadsToSettings(voiceBlocked(nil, api: 23) ?? "") == false)
    }

    @Test func saysWhoTalks() {
        let own = VoiceSettings(enabled: true, ready: true)
        // nothing set: the chat's own model and effort
        #expect(voiceTalker(own, chatModel: "claude/claude-opus-5-5", chatEffort: "high", defaultEffort: "medium") == "Opus 5.5 · high")
        #expect(voiceTalker(own, chatModel: "claude/claude-opus-5-5", chatEffort: nil, defaultEffort: "medium") == "Opus 5.5 · medium")
        #expect(voiceTalker(own, chatModel: "claude/claude-opus-5-5", chatEffort: nil, defaultEffort: nil) == "Opus 5.5")
        let fast = VoiceSettings(enabled: true, ready: true, model: "claude/claude-haiku-5-5", effort: "low")
        #expect(voiceTalker(fast, chatModel: "claude/claude-opus-5-5", chatEffort: "high", defaultEffort: nil) == "Haiku 5.5 · low")
        // a model alone: the chat's effort goes with it (the daemon: empty is the chat's)
        let modelOnly = VoiceSettings(enabled: true, ready: true, model: "claude/claude-haiku-5-5")
        #expect(voiceTalker(modelOnly, chatModel: "claude/claude-opus-5-5", chatEffort: "high", defaultEffort: nil) == "Haiku 5.5 · high")
        #expect(voiceModelWords("") == "Same as the chat")
        #expect(voiceModelWords("claude/claude-sonnet-5-5") == "Sonnet 5.5")
    }

    @Test func saysWhenASubagentWorks() {
        var transcript = Transcript()
        #expect(voiceHelperLine(transcript) == nil)
        transcript.items = [
            .tools(key: "t1", rows: [ToolRow(id: "a", name: "read_file", summary: "notes.txt", status: .ok)])
        ]
        #expect(voiceHelperLine(transcript) == nil)
        transcript.items = [
            .tools(
                key: "t1",
                rows: [
                    ToolRow(id: "a", name: "read_file", summary: "notes.txt", status: .ok),
                    ToolRow(id: "b", name: "delegate", summary: "1 task: Add milk", status: .running),
                ])
        ]
        #expect(voiceHelperLine(transcript) == "A subagent is working on it · 1 task: Add milk")
        // waiting for an approval it needs is still working
        transcript.items = [
            .tools(key: "t1", rows: [ToolRow(id: "b", name: "delegate", summary: "", status: .waiting)])
        ]
        #expect(voiceHelperLine(transcript) == "A subagent is working on it")
        // back: the outcome is spoken, nothing is shown
        transcript.items = [
            .tools(key: "t1", rows: [ToolRow(id: "b", name: "delegate", summary: "1 task: Add milk", status: .ok)])
        ]
        #expect(voiceHelperLine(transcript) == nil)
    }
}
