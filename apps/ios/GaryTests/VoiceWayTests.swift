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

// --- voice, third round (API 29) ----------------------------------------------------------------

/// GET /v1/voice from a real gary serve at API 29 (voice off, the defaults), as it came.
let realVoice29 = #"{"enabled": false, "ready": false, "provider": "elevenlabs", "voice": "", "tts_model": "eleven_flash_v2_5", "stt_model": "scribe_v3", "language": "", "model": "", "effort": "", "read_only": true, "trace": true, "fast": {"claude": "claude/claude-haiku-5-5"}}"#

private let chatModel = "claude/claude-opus-5-5"

@Suite("Who talks in voice mode, API 29")
struct VoiceWhoTests {
    let base = VoiceSettings(enabled: true, ready: true, readOnly: true, trace: true, fast: ["claude": "claude/claude-haiku-5-5"])

    @Test func readsTheRealSettings() throws {
        let real = try JSONDecoder().decode(VoiceSettings.self, from: Data(realVoice29.utf8))
        #expect(real.trace == true)
        #expect(real.fast == ["claude": "claude/claude-haiku-5-5"])
        #expect(real.model == "")
        #expect(hasVoiceThree(29) && !hasVoiceThree(28) && !hasVoiceThree(nil))
    }

    @Test func withNothingChosenIsTheFastModelOfTheChatsProviderAtLowEffort() {
        let who = voiceWho(base, api: 29, chatModel: chatModel)
        #expect(who == VoiceWho(model: "claude/claude-haiku-5-5", own: true, effort: "low", readOnly: true, known: true, choice: .auto))
        #expect(voiceTalker(base, chatModel: chatModel, chatEffort: "medium", defaultEffort: nil, api: 29) == "Haiku 5.5 · low")
        #expect(voiceTalkingWhy(who) == "is talking, picked for speed")
        // an effort he set goes with it
        var high = base
        high.effort = "high"
        #expect(voiceWho(high, api: 29, chatModel: chatModel).effort == "high")
    }

    @Test func aChatOnAProviderWithoutAFastModelTalksOnItsOwn() {
        let who = voiceWho(base, api: 29, chatModel: "lokal/big-1")
        #expect(who.model == "lokal/big-1")
        #expect(!who.own)
        #expect(who.effort == nil)
        #expect(who.choice == .auto)
        #expect(voiceTalkingWhy(who) == "is talking, the chat's own model")
    }

    @Test func chatIsTheChatsOwnAndAModelPickedIsThatModel() {
        var same = base
        same.model = "chat"
        #expect(voiceWho(same, api: 29, chatModel: chatModel).model == chatModel)
        #expect(!voiceWho(same, api: 29, chatModel: chatModel).own)
        #expect(voiceWho(same, api: 29, chatModel: chatModel).choice == .chat)
        #expect(voiceTalker(same, chatModel: chatModel, chatEffort: "high", defaultEffort: nil, api: 29) == "Opus 5.5 · high")
        var picked = base
        picked.model = "claude/claude-sonnet-5-5"
        let who = voiceWho(picked, api: 29, chatModel: chatModel)
        #expect(who.model == "claude/claude-sonnet-5-5")
        #expect(who.own)
        #expect(who.choice == .set)
        #expect(voiceTalkingWhy(who) == "is talking")
    }

    @Test func onAPI28AnEmptyModelIsStillTheChatsOwn() {
        #expect(voiceWho(base, api: 28, chatModel: chatModel).model == chatModel)
        #expect(voiceTalker(base, chatModel: chatModel, chatEffort: "high", defaultEffort: nil, api: 28) == "Opus 5.5 · high")
        // below API 28 nothing is known
        #expect(voiceWho(base, api: 27, chatModel: chatModel) == VoiceWho(model: chatModel, own: false, effort: nil, readOnly: false, known: false, choice: .chat))
    }

    @Test func thePickersOwnChoicesSayWhatAutomaticPicks() {
        let choices = voiceModelChoices(fast: "claude/claude-haiku-5-5")
        #expect(choices[0].value == "" && choices[0].label == "Automatic" && choices[0].hint == "a fast model, Haiku 5.5 here")
        #expect(choices[1].value == "chat" && choices[1].label == "Same as the chat")
        #expect(voiceModelChoices()[0].hint == "a fast model of the chat's provider")
        #expect(voiceModelWords("", api: 29) == "Automatic")
        #expect(voiceModelWords("chat", api: 29) == "Same as the chat")
        #expect(voiceModelWords("", api: 28) == "Same as the chat")
        #expect(voiceEffortUnset(voiceWho(base, api: 29, chatModel: chatModel)) == "low, automatic")
        var same = base
        same.model = "chat"
        #expect(voiceEffortUnset(voiceWho(same, api: 29, chatModel: chatModel)) == "the chat's effort")
    }

    @Test func settingsSaysWhatEachChoiceDoes() {
        #expect(
            voiceModelHint(base, chatModel: chatModel)
                == "Automatic: a fast model of the chat's own provider answers when you talk, Haiku 5.5 for Opus 5.5, at low effort. A chat on a provider without one talks on its own model.")
        #expect(voiceModelHint(base, chatModel: "lokal/big-1").contains("lokal has no small model Gary knows"))
        var same = base
        same.model = "chat"
        #expect(voiceModelHint(same, chatModel: chatModel).hasPrefix("The chat's own model and effort"))
        #expect(voiceEffortHint(base, chatModel: chatModel) == "Low with the fast model. Lower is faster.")
        #expect(voiceEffortHint(same, chatModel: chatModel) == "The chat's own effort. Lower is faster.")
        let list = SpeechModelList(
            models: [
                SpeechModel(id: "eleven_flash_v2_5", name: "Eleven Flash v2.5", languages: ["en", "no"]),
                SpeechModel(id: "eleven_english", name: "Eleven English", languages: ["en"]),
            ], chosen: "eleven_english")
        #expect(speechModelHint(list, chosen: "eleven_english", language: "no").hasPrefix("Eleven English does not list"))
        #expect(speechModelHint(list, chosen: "eleven_flash_v2_5", language: "no").hasPrefix("What makes Gary's voice"))
        #expect(list.models[1].speaks("") && !list.models[1].speaks("no"))
    }
}

@Suite("The Talk button reads in every theme")
struct TalkInkTests {
    func folio() -> Theme {
        var out = Theme.gary
        out.schema = 2
        out.name = "Folio"
        out.scheme = "light"
        out.colors = Theme.Colors(
            bg: "#faf9f5", accent: "#c96442", accent2: "#a9502f", text: "#1f1e1d", muted: "#6f6d66", dim: "#9a978e",
            ok: "#3d7a4f", wait: "#6b5cc4", err: "#b8432f", link: "#2f62c4", panel: "#ffffff", glow: "#e7c3ae")
        return out
    }

    @Test func garysOwnLooksAsItAlwaysDid() {
        let rgb = palette(.gary)
        let ground = rgb["bg"]!
        let ready = talkInk(rgb, dimmed: false)
        #expect(ready.glyph == rgb["o2"])
        #expect(ready.ring == ground.mixed(with: rgb["o"]!, 0.55))
        #expect(ready.fill == rgb["o"] && ready.fillAlpha == 0.16)
        // dimmed, the grey was a little under 3:1 here too (2.9): it is darkened by one step
        let dimmed = talkInk(rgb, dimmed: true)
        let before = ground.mixed(with: rgb["mut"]!, 0.6)
        #expect(before.contrast(ground) < 3 && before.contrast(ground) > 2.8)
        #expect(dimmed.glyph == readable(before, on: ground, least: 3))
        #expect(dimmed.glyph.contrast(ground) >= 3)
    }

    @Test func inFolioTheDimmedWaveIsNoLongerFaintAndGrey() {
        // the leftover from the first rounds: at 60% opacity on paper the grey wave and its edge
        // all but vanished
        let rgb = palette(folio())
        let ground = rgb["bg"]!
        let before = ground.mixed(with: rgb["mut"]!, 0.6)
        let edgeBefore = ground.mixed(with: rgb["tint"]!, 0.13 * 0.6)
        let dimmed = talkInk(rgb, dimmed: true)
        print("Folio dimmed glyph \(before.contrast(ground)) -> \(dimmed.glyph.contrast(ground)), edge \(edgeBefore.contrast(ground)) -> \(dimmed.ring.contrast(ground))")
        #expect(before.contrast(ground) < 3)
        #expect(dimmed.glyph.contrast(ground) >= 3)
        #expect(dimmed.ring.contrast(ground) >= 1.6)
        let ready = talkInk(rgb, dimmed: false)
        print("Folio ready glyph \(ready.glyph.contrast(ground)), ring \(ground.mixed(with: rgb["o"]!, 0.55).contrast(ground)) -> \(ready.ring.contrast(ground))")
        #expect(ready.glyph.contrast(ground) >= 3)
        #expect(ready.ring.contrast(ground) >= 1.6)
    }
}
