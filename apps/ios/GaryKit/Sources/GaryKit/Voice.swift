import Foundation

// Voice mode's routes (docs/config.md, "Voice"): the daemon keeps the ElevenLabs key and does the
// talking to ElevenLabs; the phone sends a recording and gets text back, sends text and gets
// audio back. The same shapes as the desktop's apps/desktop/src/lib/api.ts.

/// Voice: /v1/voice (settings, voices, transcribe, speak) and `voice: true` on a turn.
public let voiceAPI = 25
/// Voice mode in the apps: /v1/voice/usage, each voice's category and the default voice.
public let voiceUsageAPI = 26
/// A spoken turn's own model and effort, and "Voice may only read" (`model`, `effort`,
/// `read_only` in /v1/voice and /v1/config).
public let voiceModelAPI = 28

/// Whether this Gary has voice mode (API 25). Below that the composer has no voice mode button
/// and Settings > Voice says why.
public func hasVoiceMode(_ api: Int?) -> Bool {
    (api ?? 1) >= voiceAPI
}

/// Whether this Gary has the spoken turn's own model, effort and read-only rule (API 28).
public func hasVoiceModel(_ api: Int?) -> Bool {
    (api ?? 1) >= voiceModelAPI
}

/// GET /v1/voice and `voice` in /v1/config (API 25; the last three fields from API 28).
public struct VoiceSettings: Codable, Sendable, Equatable {
    public var enabled: Bool
    /// On, and the provider's key is set.
    public var ready: Bool
    public var provider: String
    /// A voice id; "" means the provider's default (the first stock voice, API 26).
    public var voice: String
    public var ttsModel: String
    public var sttModel: String
    /// A short language code; "" means the provider detects it.
    public var language: String
    /// The model a spoken turn runs on, "provider/model"; "" means the chat's own (API 28).
    public var model: String
    /// The effort a spoken turn runs on; "" means the chat's own (API 28).
    public var effort: String
    /// A spoken turn may only read; anything else goes to a subagent (API 28, on by default).
    public var readOnly: Bool

    enum CodingKeys: String, CodingKey {
        case enabled, ready, provider, voice, language, model, effort
        case ttsModel = "tts_model"
        case sttModel = "stt_model"
        case readOnly = "read_only"
    }

    public init(
        enabled: Bool, ready: Bool, provider: String = "elevenlabs", voice: String = "",
        ttsModel: String = "", sttModel: String = "", language: String = "",
        model: String = "", effort: String = "", readOnly: Bool = true
    ) {
        self.enabled = enabled
        self.ready = ready
        self.provider = provider
        self.voice = voice
        self.ttsModel = ttsModel
        self.sttModel = sttModel
        self.language = language
        self.model = model
        self.effort = effort
        self.readOnly = readOnly
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled) ?? false
        ready = try c.decodeIfPresent(Bool.self, forKey: .ready) ?? false
        provider = try c.decodeIfPresent(String.self, forKey: .provider) ?? "elevenlabs"
        voice = try c.decodeIfPresent(String.self, forKey: .voice) ?? ""
        ttsModel = try c.decodeIfPresent(String.self, forKey: .ttsModel) ?? ""
        sttModel = try c.decodeIfPresent(String.self, forKey: .sttModel) ?? ""
        language = try c.decodeIfPresent(String.self, forKey: .language) ?? ""
        model = try c.decodeIfPresent(String.self, forKey: .model) ?? ""
        effort = try c.decodeIfPresent(String.self, forKey: .effort) ?? ""
        readOnly = try c.decodeIfPresent(Bool.self, forKey: .readOnly) ?? true
    }
}

/// One of the account's voices.
public struct VoiceInfo: Codable, Sendable, Equatable, Identifiable {
    public var id: String
    public var name: String
    public var labels: [String: String]?
    public var previewURL: String?
    /// "premade" for a stock voice (API 26).
    public var category: String?

    enum CodingKeys: String, CodingKey {
        case id, name, labels, category
        case previewURL = "preview_url"
    }

    public init(id: String, name: String, labels: [String: String]? = nil, category: String? = nil) {
        self.id = id
        self.name = name
        self.labels = labels
        self.category = category
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? id
        labels = try? c.decodeIfPresent([String: String].self, forKey: .labels)
        previewURL = try c.decodeIfPresent(String.self, forKey: .previewURL)
        category = try c.decodeIfPresent(String.self, forKey: .category)
    }

    /// The line under its name in the picker: "stock · female, calm".
    public var line: String {
        let kind = category == "premade" ? "stock" : category
        let words = (labels ?? [:]).sorted { $0.key < $1.key }.prefix(3).map(\.value).joined(separator: ", ")
        return [kind ?? "", words].filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

/// GET /v1/voice/voices: the account's voices and the one used when none is chosen (API 26).
public struct VoiceList: Codable, Sendable, Equatable {
    public var voices: [VoiceInfo]
    public var defaultID: String?

    enum CodingKeys: String, CodingKey {
        case voices
        case defaultID = "default"
    }

    public init(voices: [VoiceInfo], defaultID: String? = nil) {
        self.voices = voices
        self.defaultID = defaultID
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        voices = (try? c.decodeIfPresent([VoiceInfo].self, forKey: .voices)) ?? []
        defaultID = try c.decodeIfPresent(String.self, forKey: .defaultID)
    }

    /// The voice that speaks when none is chosen.
    public var fallback: VoiceInfo? {
        voices.first { $0.id == defaultID }
    }

    /// The name of the voice that speaks with `chosen` set ("" for the default), or "" while
    /// that is not known.
    public func inUse(_ chosen: String) -> String {
        if chosen.isEmpty { return fallback?.name ?? "" }
        return voices.first { $0.id == chosen }?.name ?? chosen
    }
}

/// The provider's credits this period (GET /v1/voice/usage, API 26).
public struct VoiceUsage: Codable, Sendable, Equatable {
    public var used: Int
    public var limit: Int
    public var left: Int
    /// Unix seconds, or nil when the provider does not say.
    public var resetsAt: Double?
    public var tier: String
    public var unit: String

    enum CodingKeys: String, CodingKey {
        case used, limit, left, tier, unit
        case resetsAt = "resets_at"
    }

    public init(used: Int, limit: Int, left: Int, resetsAt: Double? = nil, tier: String = "", unit: String = "characters") {
        self.used = used
        self.limit = limit
        self.left = left
        self.resetsAt = resetsAt
        self.tier = tier
        self.unit = unit
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        used = Int(try c.decodeIfPresent(Double.self, forKey: .used) ?? 0)
        limit = Int(try c.decodeIfPresent(Double.self, forKey: .limit) ?? 0)
        left = Int(try c.decodeIfPresent(Double.self, forKey: .left) ?? 0)
        resetsAt = try c.decodeIfPresent(Double.self, forKey: .resetsAt)
        tier = try c.decodeIfPresent(String.self, forKey: .tier) ?? ""
        unit = try c.decodeIfPresent(String.self, forKey: .unit) ?? "characters"
    }

    /// Little is left this period: voice mode says so quietly.
    public var low: Bool {
        limit > 0 && Double(left) / Double(limit) < voiceLowCredits
    }

    /// How much is used, 0 to 1 (full when the limit is unknown).
    public var share: Double {
        limit > 0 ? min(1, Double(used) / Double(limit)) : 1
    }

    /// "1,240 of 10,000 characters left this period."
    public var leftLine: String {
        "\(groupedNumber(left)) of \(groupedNumber(limit)) characters left this period."
    }
}

/// 12345 as "12,345" (the desktop's toLocaleString("en-US")).
public func groupedNumber(_ value: Int) -> String {
    let digits = String(abs(value))
    var out = ""
    for (index, char) in digits.enumerated() {
        if index > 0 && (digits.count - index) % 3 == 0 { out.append(",") }
        out.append(char)
    }
    return value < 0 ? "-" + out : out
}

/// POST /v1/voice/transcribe's answer.
public struct Transcription: Codable, Sendable, Equatable {
    public var text: String
    public var language: String
    public var ms: Int

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        text = try c.decodeIfPresent(String.self, forKey: .text) ?? ""
        language = try c.decodeIfPresent(String.self, forKey: .language) ?? ""
        ms = Int(try c.decodeIfPresent(Double.self, forKey: .ms) ?? 0)
    }

    enum CodingKeys: String, CodingKey { case text, language, ms }
}

/// The languages Settings > Voice offers for listening (the desktop's list), Automatic first.
public let voiceLanguages: [(code: String, name: String)] = [
    ("", "Automatic"),
    ("en", "English"),
    ("no", "Norwegian"),
    ("sv", "Swedish"),
    ("da", "Danish"),
    ("de", "German"),
    ("nl", "Dutch"),
    ("fr", "French"),
    ("es", "Spanish"),
    ("it", "Italian"),
    ("pt", "Portuguese"),
    ("pl", "Polish"),
    ("fi", "Finnish"),
    ("uk", "Ukrainian"),
    ("ja", "Japanese"),
    ("zh", "Chinese"),
]

/// The name of a listening language ("" is Automatic; an unknown code is shown as it is).
public func voiceLanguageName(_ code: String) -> String {
    voiceLanguages.first { $0.code == code }?.name ?? code
}

/// What a voice's preview says (about 40 characters of credits).
public func voicePreviewLine(_ name: String) -> String {
    "Hello, I am \(name). This is how I sound."
}

extension GaryClient {
    /// The voice settings, and whether voice can be used now (API 25).
    public func voice() async throws -> VoiceSettings { try await get("/v1/voice") }

    /// The account's voices (API 25; `default` and `category` from API 26).
    public func voices() async throws -> VoiceList { try await get("/v1/voice/voices") }

    /// The provider's credits this period (API 26).
    public func voiceUsage() async throws -> VoiceUsage { try await get("/v1/voice/usage") }

    /// A recording as text. `language`: a short code, or nil for the setting's.
    public func transcribe(_ recording: VoiceRecording, language: String? = nil) async throws -> Transcription {
        var path = "/v1/voice/transcribe"
        if let language, !language.isEmpty { path += "?language=" + percentEncode(language) }
        let data = try await send("POST", path, body: recording.data, contentType: recording.type)
        return try decode(Transcription.self, data)
    }

    /// Text read aloud: the whole clip of audio/mpeg (the provider's error comes as an ApiError
    /// with its words). `voice`: another voice than the setting's (a preview).
    public func speak(_ text: String, voice: String? = nil) async throws -> Data {
        var body: [String: JSONValue] = ["text": .string(text)]
        if let voice, !voice.isEmpty { body["voice"] = .string(voice) }
        let payload = try JSONEncoder().encode(JSONValue.object(body))
        return try await send("POST", "/v1/voice/speak", body: payload, contentType: "application/json")
    }
}
