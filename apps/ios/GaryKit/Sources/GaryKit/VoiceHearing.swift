import Foundation

// Settings > Voice, how Gary hears you (API 31, voice round four): the speech to text model, the
// key terms (words it is told to expect, sent with every clip) and kept recordings. The desktop's
// lib/voiceHearing.ts has the same words and rules; the two must not drift.

/// Voice, fourth round: key terms, the speech to text models to choose from, kept recordings.
public let voiceFourAPI = 31

/// Whether this Gary has voice's fourth round (API 31).
public func hasVoiceFour(_ api: Int?) -> Bool {
    (api ?? 1) >= voiceFourAPI
}

/// Key terms as he types them: separated by commas or lines, each trimmed, each once.
public func voiceKeyTerms(_ text: String) -> [String] {
    var seen: Set<String> = []
    var out: [String] = []
    for piece in text.split(whereSeparator: { $0 == "," || $0 == "\n" }) {
        let term = piece.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        let key = term.lowercased()
        if term.isEmpty || seen.contains(key) { continue }
        seen.insert(key)
        out.append(term)
    }
    return out
}

/// Key terms as the field shows them.
public func voiceKeyTermsText(_ terms: [String]) -> String {
    terms.joined(separator: ", ")
}

/// The line under the key terms: what they are for, what Gary adds by itself, and the cost.
public func voiceKeyTermsHint(_ auto: [String]) -> String {
    let also = auto.isEmpty ? "" : " Gary also sends \(auto.joined(separator: ", ")) by itself."
    return "Names and words to hear right, such as a place or a person. Separate them with commas.\(also) ElevenLabs charges 20% more for a clip with key terms."
}

/// The line under the speech to text model.
public func voiceHearingModelHint(_ model: String) -> String {
    switch model {
    case "scribe_v2":
        "The default. On real recordings of spoken Norwegian from a phone it got the words right where Scribe v3 did not."
    case "scribe_v3":
        "ElevenLabs' newest. On spoken Norwegian from a phone it heard more words wrong than Scribe v2."
    default:
        "A model set in Gary's config."
    }
}

/// A model's name as the picker shows it: scribe_v2 is "Scribe v2".
public func voiceHearingModelName(_ model: String) -> String {
    let prefix = "scribe_v"
    guard model.hasPrefix(prefix) else { return model }
    let number = model.dropFirst(prefix.count)
    guard !number.isEmpty, number.allSatisfy(\.isNumber) else { return model }
    return "Scribe v\(number)"
}

public let voiceKeepClipsLabel = "Keep my recordings on Gary"
public let voiceKeepClipsHint =
    "For finding faults: your last 20 spoken clips and what they were heard as are kept in this Gary's home (cache/voice-clips), nowhere else. Turning it off deletes them."
