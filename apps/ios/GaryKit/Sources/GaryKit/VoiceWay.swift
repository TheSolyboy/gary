import Foundation

// The way into voice mode, and what voice mode says about itself. The Talk with Gary button is
// drawn in every chat and on Home, whatever the composer holds (a draft, files, a dictation, a
// turn) and whatever this app knows of Gary: it never hides. When voice mode cannot start, a tap
// says why in one line, and the button is drawn dimmed when that is already known.

/// Where the Talk button stands.
public enum TalkState: Equatable, Sendable {
    /// Voice mode can start.
    case ready
    /// The app has not read Gary's health (Gary was down at launch, or has not answered since).
    case unknown
    /// Gary is below API 25.
    case tooOld
    /// Gary has not said yet whether voice is on.
    case notRead
    /// Voice is switched off in Settings > Voice.
    case off
    /// Voice is on but the ElevenLabs key is not set.
    case noKey
    /// A turn is running in this chat.
    case busy
}

/// The state of the Talk button from what the app knows. `health` is nil until Gary has answered
/// once; `settings` is nil until GET /v1/voice has been read.
public func talkState(health: Health?, settings: VoiceSettings?, busy: Bool) -> TalkState {
    guard let health else { return .unknown }
    if !hasVoiceMode(health.api) { return .tooOld }
    if busy { return .busy }
    guard let settings else { return .notRead }
    if !settings.enabled { return .off }
    if !settings.ready { return .noKey }
    return .ready
}

/// The one line a tap on Talk shows when voice mode cannot start; nil when it can.
public func talkWhy(_ state: TalkState) -> String? {
    switch state {
    case .ready: return nil
    case .unknown: return "Gary does not answer, so voice mode cannot start. Try again in a moment."
    case .tooOld: return "Voice mode needs a newer Gary. Update gary serve to use it."
    case .busy: return "Gary is answering. Wait for the answer, or stop it, then talk."
    case .notRead: return voiceBlocked(nil, api: voiceAPI)
    case .off: return voiceBlocked(VoiceSettings(enabled: false, ready: false), api: voiceAPI)
    case .noKey: return voiceBlocked(VoiceSettings(enabled: true, ready: false), api: voiceAPI)
    }
}

/// The button is drawn dimmed: it is already known that a tap will only say why.
public func talkDimmed(_ state: TalkState) -> Bool {
    switch state {
    case .ready, .unknown, .notRead: return false
    case .tooOld, .off, .noKey, .busy: return true
    }
}

/// A few muted words beside the button, for the state that no setting on this phone can change.
public func talkCaption(_ state: TalkState) -> String? {
    switch state {
    case .tooOld: return "Needs a newer Gary"
    case .busy: return "Gary is answering"
    default: return nil
    }
}

/// Whether a line that says why voice mode cannot start points to Settings > Voice (a line that
/// does not, such as "needs a newer Gary", has no link there).
public func voiceLineLeadsToSettings(_ line: String) -> Bool {
    line.contains("Settings > Voice")
}

/// The `model` value that means "Same as the chat" (API 29; before it, "").
public let voiceSameAsChat = "chat"
/// The effort a fast model chosen by itself talks at when none is set.
public let voiceAutoEffort = "low"

/// What Settings > Voice says about the voice model (API 29): a fast model chosen by itself, the
/// chat's own, or one picked.
public enum VoiceModelChoice: String, Sendable, Equatable {
    case auto, chat, set
}

/// Who talks in voice mode and what they may do (the desktop's lib/voiceWho.ts).
public struct VoiceWho: Sendable, Equatable {
    /// provider/model.
    public var model: String
    /// It is not the chat's own model.
    public var own: Bool
    /// The effort Settings > Voice gives it (or the fast model's low), nil for the chat's own.
    public var effort: String?
    /// A spoken turn may only read.
    public var readOnly: Bool
    /// This Gary has the settings at all (API 28).
    public var known: Bool
    public var choice: VoiceModelChoice

    public init(model: String, own: Bool, effort: String?, readOnly: Bool, known: Bool, choice: VoiceModelChoice) {
        self.model = model
        self.own = own
        self.effort = effort
        self.readOnly = readOnly
        self.known = known
        self.choice = choice
    }
}

/// Who talks: the voice model when Settings > Voice has one, else the chat's own (API 28). Since
/// API 29 no model chosen means a fast one of the chat's provider (`fast`, at low effort), and
/// "chat" the chat's own. A Gary below API 28 knows neither.
public func voiceWho(_ settings: VoiceSettings?, api: Int?, chatModel: String) -> VoiceWho {
    guard hasVoiceModel(api), let settings else {
        return VoiceWho(model: chatModel, own: false, effort: nil, readOnly: false, known: false, choice: .chat)
    }
    let set = settings.model
    let chosenEffort: String? = settings.effort.isEmpty ? nil : settings.effort
    if hasVoiceThree(api) && (set.isEmpty || set == voiceSameAsChat) {
        let provider = String(chatModel.split(separator: "/").first ?? "")
        if set.isEmpty, let fast = settings.fast[provider], !fast.isEmpty {
            return VoiceWho(
                model: fast, own: fast != chatModel, effort: chosenEffort ?? voiceAutoEffort,
                readOnly: settings.readOnly, known: true, choice: .auto)
        }
        return VoiceWho(
            model: chatModel, own: false, effort: chosenEffort, readOnly: settings.readOnly, known: true,
            choice: set.isEmpty ? .auto : .chat)
    }
    return VoiceWho(
        model: set.isEmpty ? chatModel : set, own: !set.isEmpty, effort: chosenEffort, readOnly: settings.readOnly,
        known: true, choice: set.isEmpty ? .chat : .set)
}

/// The model and effort at the top of a chat: those the next words go to. `voice` is who talks while
/// voice mode is open there; an effort it does not say is the chat's.
public func chatHeader(model: String, effort: String?, voice: VoiceWho?) -> (model: String, effort: String?) {
    guard let voice else { return (model, effort) }
    return (voice.model, voice.effort ?? effort)
}

/// Which model talks in voice mode: "Haiku 5.5 · low". The voice model and effort when Settings >
/// Voice sets them (on API 29, a fast model when none is set), else the chat's own. An effort the
/// chat has not chosen is its default (nil: not known, so the model alone).
public func voiceTalker(
    _ settings: VoiceSettings, chatModel: String, chatEffort: String?, defaultEffort: String?, api: Int? = voiceModelAPI
) -> String {
    let who = voiceWho(settings, api: api, chatModel: chatModel)
    let effort = who.effort ?? chatEffort ?? defaultEffort ?? ""
    let name = modelLabel(who.model)
    if name.isEmpty { return effort }
    return effort.isEmpty ? name : name + " · " + effort
}

/// The muted words after the voice panel's pickers.
public func voiceTalkingWhy(_ who: VoiceWho) -> String {
    if who.choice == .auto && who.own { return "is talking, picked for speed" }
    return who.own ? "is talking" : "is talking, the chat's own model"
}

/// What a voice model's setting reads like: on API 29 "" is Automatic and "chat" the chat's own;
/// before it "" was the chat's own.
public func voiceModelWords(_ spec: String, api: Int? = voiceModelAPI) -> String {
    if hasVoiceThree(api) {
        if spec.isEmpty { return "Automatic" }
        if spec == voiceSameAsChat { return "Same as the chat" }
    }
    return spec.isEmpty ? "Same as the chat" : modelLabel(spec)
}

/// The choices before the models in a voice model picker (API 29). `fast`: what Automatic picks
/// for this chat, when it is known.
public func voiceModelChoices(fast: String? = nil) -> [(value: String, label: String, hint: String)] {
    let auto = fast.map { "a fast model, \(modelLabel($0)) here" } ?? "a fast model of the chat's provider"
    return [
        ("", "Automatic", auto),
        (voiceSameAsChat, "Same as the chat", "the chat's model and effort"),
    ]
}

/// The line under Settings > Voice's model (API 29), as the desktop's page has it.
public func voiceModelHint(_ settings: VoiceSettings, chatModel: String) -> String {
    let provider = String(chatModel.split(separator: "/").first ?? "")
    let fast = settings.fast[provider]
    let effort = settings.effort.isEmpty ? voiceAutoEffort : settings.effort
    if settings.model.isEmpty {
        if let fast, !fast.isEmpty {
            return "Automatic: a fast model of the chat's own provider answers when you talk, \(modelLabel(fast)) for \(modelLabel(chatModel)), at \(effort) effort. A chat on a provider without one talks on its own model."
        }
        let name = provider.isEmpty ? "This provider" : provider
        return "Automatic: a fast model of the chat's own provider answers when you talk (Haiku for Claude). \(name) has no small model Gary knows, so a chat on it talks on its own model."
    }
    if settings.model == voiceSameAsChat {
        return "The chat's own model and effort answer when you talk, as a typed message would."
    }
    return "Answers when you talk. A typed message in the same chat uses the chat's own model."
}

/// The line under Settings > Voice's effort (API 29).
public func voiceEffortHint(_ settings: VoiceSettings, chatModel: String) -> String {
    if !settings.effort.isEmpty { return "How hard it thinks before it answers when you talk." }
    let provider = String(chatModel.split(separator: "/").first ?? "")
    if settings.model.isEmpty, let fast = settings.fast[provider], !fast.isEmpty {
        return "Low with the fast model. Lower is faster."
    }
    return "The chat's own effort. Lower is faster."
}

/// What the voice panel's effort picker shows when Settings > Voice sets none.
public func voiceEffortUnset(_ who: VoiceWho) -> String {
    who.effort.map { "\($0), automatic" } ?? "the chat's effort"
}

/// Settings > Voice > Keep a trace on Gary (API 29).
public let voiceTraceHint =
    "Each voice session's steps, timings, microphone levels and errors, kept on Gary under cache/voice-traces (the last 20 sessions), so a problem can be looked into from the server. Never your words or any sound."

/// Settings > Voice > Interrupt by talking: what it does and what it costs on the phone.
public let voiceBargeInHint =
    "Talk over Gary to stop him. While it is on, the iPhone uses its call audio, which keeps Gary's voice out of the microphone but makes him sound like a phone call, and Bluetooth headphones use their own microphone. Off, Gary plays in full quality, Bluetooth headphones play and the iPhone's microphone listens, and a tap on the light stops him. A change counts the next time voice mode opens."

/// The line in voice mode while a subagent works for the voice model (a `delegate` call that has
/// not finished, or whose subagents work on in the background, API 36), or nil. `delegate`'s own
/// summary says how many tasks and which.
public func voiceHelperLine(_ transcript: Transcript) -> String? {
    var found: String? = nil
    for item in transcript.items {
        guard case .tools(_, let rows) = item else { continue }
        for row in rows
        where row.name == "delegate"
            && (row.status == .running || row.status == .waiting || row.children.contains(where: \.working))
        {
            let summary = row.summary.trimmingCharacters(in: .whitespacesAndNewlines)
            found = summary.isEmpty ? "A subagent is working on it" : "A subagent is working on it · " + summary
        }
    }
    return found
}

/// The two plain lines under Settings > Voice's model and "Voice may only read".
public let voiceModelFooter =
    "A spoken turn runs on this model and effort. A typed turn in the same chat runs on the chat's own. A fast model is the point."
public let voiceReadOnlyHint =
    "On: a spoken turn can only read. For anything harder, or anything that changes something, it hands the job to a subagent on the chat's own model, and you approve what the subagent needs on screen."
/// Shown instead of those settings on a Gary below API 28.
public let voiceModelTooOld = "The voice model and the read-only rule need a newer Gary (API 28)."

/// The colours of the Talk button (the wave beside the mic), drawn opaque on the composer: the
/// glyph, its ring and its fill (the fill with its own alpha). Orange when voice mode can start,
/// grey when a tap only says why, as it always was, except that the colours are made to read: the
/// glyph 3:1 against the ground and the ring 1.6:1. On Folio's paper the grey wave at 60% opacity
/// was 2.3:1 with an edge of 1.15:1, faint to the point of vanishing; in Gary's own theme only the
/// grey glyph moves, by one step (2.9:1 to 3:1).
public struct TalkInk: Sendable, Equatable {
    public var glyph: RGB
    public var ring: RGB
    public var fill: RGB
    public var fillAlpha: Double
}

public func talkInk(_ rgb: [String: RGB], dimmed: Bool) -> TalkInk {
    let ground = rgb["bg"] ?? RGB(13, 11, 10)
    let orange = rgb["o"] ?? RGB(255, 122, 26)
    let light = rgb["o2"] ?? orange
    let tint = rgb["tint"] ?? RGB.white
    if dimmed {
        // what the button drew at 60% opacity: the muted glyph and the faint edge, over the ground
        let glyph = readable(ground.mixed(with: rgb["mut"] ?? RGB(150, 140, 130), 0.6), on: ground, least: 3)
        let ring = readable(ground.mixed(with: tint, 0.13 * 0.6), on: ground, least: 1.6)
        return TalkInk(glyph: glyph, ring: ring, fill: rgb["hi"] ?? RGB.white, fillAlpha: 0.06 * 0.6)
    }
    let glyph = light.contrast(ground) >= 3 ? light : readable(orange, on: ground, least: 3)
    let ring = readable(ground.mixed(with: orange, 0.55), on: ground, least: 1.6)
    return TalkInk(glyph: glyph, ring: ring, fill: orange, fillAlpha: 0.16)
}
