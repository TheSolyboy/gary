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

/// Which model talks in voice mode: "Haiku 5.5 · low". The voice model and effort when Settings >
/// Voice sets them, else the chat's own. An effort the chat has not chosen is its default (nil:
/// not known, so the model alone).
public func voiceTalker(
    _ settings: VoiceSettings, chatModel: String, chatEffort: String?, defaultEffort: String?
) -> String {
    let model = settings.model.isEmpty ? chatModel : settings.model
    let effort = settings.effort.isEmpty ? (chatEffort ?? defaultEffort ?? "") : settings.effort
    let name = modelLabel(model)
    if name.isEmpty { return effort }
    return effort.isEmpty ? name : name + " · " + effort
}

/// What a voice model's setting reads like in Settings > Voice: "Same as the chat" for none.
public func voiceModelWords(_ spec: String) -> String {
    spec.isEmpty ? "Same as the chat" : modelLabel(spec)
}

/// The line in voice mode while a subagent works for the voice model (a `delegate` call that has
/// not finished), or nil. `delegate`'s own summary says how many tasks and which.
public func voiceHelperLine(_ transcript: Transcript) -> String? {
    var found: String? = nil
    for item in transcript.items {
        guard case .tools(_, let rows) = item else { continue }
        for row in rows where row.name == "delegate" && (row.status == .running || row.status == .waiting) {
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
