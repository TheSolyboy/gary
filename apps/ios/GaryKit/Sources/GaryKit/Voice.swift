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
/// Voice, third round: `model` "" is a fast model chosen by itself (`fast`) and "chat" the chat's
/// own; the language heard goes with the turn and each clip; the speech models; the trace.
public let voiceThreeAPI = 29

/// Whether this Gary has voice mode (API 25). Below that the composer has no voice mode button
/// and Settings > Voice says why.
public func hasVoiceMode(_ api: Int?) -> Bool {
    (api ?? 1) >= voiceAPI
}

/// Whether this Gary has the spoken turn's own model, effort and read-only rule (API 28).
public func hasVoiceModel(_ api: Int?) -> Bool {
    (api ?? 1) >= voiceModelAPI
}

/// Whether this Gary has voice's third round (API 29).
public func hasVoiceThree(_ api: Int?) -> Bool {
    (api ?? 1) >= voiceThreeAPI
}

/// GET /v1/voice and `voice` in /v1/config (API 25; model, effort and read_only from API 28,
/// trace and fast from API 29; key terms, the speech to text models and kept clips from API 31).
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
    /// The model a spoken turn runs on, "provider/model"; "" means the chat's own (API 28). Since
    /// API 29 "" means a fast model chosen by itself (`fast`) and "chat" the chat's own.
    public var model: String
    /// The effort a spoken turn runs on; "" means the chat's own (API 28; API 29: low with the
    /// fast model).
    public var effort: String
    /// A spoken turn may only read; anything else goes to a subagent (API 28, on by default).
    public var readOnly: Bool
    /// Voice mode sends its trace (no words, no audio) to the daemon (API 29; nil before it).
    public var trace: Bool?
    /// The fast model each provider talks on when `model` is "", "provider/model" by provider
    /// (API 29; empty when none).
    public var fast: [String: String]
    /// His key terms, sent with every clip (API 31).
    public var keyTerms: [String]
    /// This home's names, sent after his key terms by itself (API 31).
    public var autoTerms: [String]
    /// The speech to text models to choose from, the default first (API 31).
    public var sttModels: [String]
    /// His last spoken clips are kept on Gary for finding faults (API 31; nil before it).
    public var keepClips: Bool?

    enum CodingKeys: String, CodingKey {
        case enabled, ready, provider, voice, language, model, effort, trace, fast
        case keyTerms = "key_terms"
        case autoTerms = "auto_terms"
        case sttModels = "stt_models"
        case keepClips = "keep_clips"
        case ttsModel = "tts_model"
        case sttModel = "stt_model"
        case readOnly = "read_only"
    }

    public init(
        enabled: Bool, ready: Bool, provider: String = "elevenlabs", voice: String = "",
        ttsModel: String = "", sttModel: String = "", language: String = "",
        model: String = "", effort: String = "", readOnly: Bool = true, trace: Bool? = nil,
        fast: [String: String] = [:], keyTerms: [String] = [], autoTerms: [String] = [], sttModels: [String] = [],
        keepClips: Bool? = nil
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
        self.trace = trace
        self.fast = fast
        self.keyTerms = keyTerms
        self.autoTerms = autoTerms
        self.sttModels = sttModels
        self.keepClips = keepClips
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
        trace = try c.decodeIfPresent(Bool.self, forKey: .trace)
        fast = (try? c.decodeIfPresent([String: String].self, forKey: .fast)) ?? [:]
        keyTerms = (try? c.decodeIfPresent([String].self, forKey: .keyTerms)) ?? []
        autoTerms = (try? c.decodeIfPresent([String].self, forKey: .autoTerms)) ?? []
        sttModels = (try? c.decodeIfPresent([String].self, forKey: .sttModels)) ?? []
        keepClips = try c.decodeIfPresent(Bool.self, forKey: .keepClips)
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
    /// The languages ElevenLabs has checked it in, short codes (API 29).
    public var languages: [String]?

    enum CodingKeys: String, CodingKey {
        case id, name, labels, category, languages
        case previewURL = "preview_url"
    }

    public init(
        id: String, name: String, labels: [String: String]? = nil, category: String? = nil, languages: [String]? = nil
    ) {
        self.id = id
        self.name = name
        self.labels = labels
        self.category = category
        self.languages = languages
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? id
        labels = try? c.decodeIfPresent([String: String].self, forKey: .labels)
        previewURL = try c.decodeIfPresent(String.self, forKey: .previewURL)
        category = try c.decodeIfPresent(String.self, forKey: .category)
        languages = try? c.decodeIfPresent([String].self, forKey: .languages)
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

/// A text-to-speech model of the account (GET /v1/voice/models, API 29).
public struct SpeechModel: Codable, Sendable, Equatable, Identifiable {
    public var id: String
    public var name: String
    /// Short codes: "no", "en".
    public var languages: [String]
    public var description: String?
    /// The longest text it takes in one request, when the provider says.
    public var mostChars: Int?

    enum CodingKeys: String, CodingKey {
        case id, name, languages, description
        case mostChars = "most_chars"
    }

    public init(id: String, name: String, languages: [String] = [], description: String? = nil, mostChars: Int? = nil) {
        self.id = id
        self.name = name
        self.languages = languages
        self.description = description
        self.mostChars = mostChars
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? id
        languages = (try? c.decodeIfPresent([String].self, forKey: .languages)) ?? []
        description = try? c.decodeIfPresent(String.self, forKey: .description)
        mostChars = (try? c.decodeIfPresent(Double.self, forKey: .mostChars)).map { Int($0) }
    }

    /// It reads `language` (a short code; "" is any; a model that lists none is taken to read all).
    public func speaks(_ language: String) -> Bool {
        language.isEmpty || languages.isEmpty || languages.contains(language)
    }
}

/// GET /v1/voice/models: the account's speech models and the one in use (API 29).
public struct SpeechModelList: Codable, Sendable, Equatable {
    public var models: [SpeechModel]
    public var chosen: String

    public init(models: [SpeechModel], chosen: String) {
        self.models = models
        self.chosen = chosen
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        models = (try? c.decodeIfPresent([SpeechModel].self, forKey: .models)) ?? []
        chosen = try c.decodeIfPresent(String.self, forKey: .chosen) ?? ""
    }

    enum CodingKeys: String, CodingKey { case models, chosen }
}

/// The line under Settings > Voice's speech model: what it is, or why the one chosen may not
/// suit the language set (the desktop's SpeechModelRow).
public func speechModelHint(_ list: SpeechModelList?, chosen: String, language: String) -> String {
    if let current = list?.models.first(where: { $0.id == chosen }), !current.speaks(language) {
        return "\(current.name) does not list the language you set. Pick one that does, or set the language to Automatic."
    }
    return "What makes Gary's voice. Eleven Flash v2.5 is the fastest one ElevenLabs lists for both Norwegian and English; try others with Hear above."
}

/// POST /v1/voice/trace's answer: how many events were kept, or that the daemon keeps no traces.
public struct VoiceTraceAnswer: Codable, Sendable, Equatable {
    public var kept: Int
    public var dropped: Int
    public var off: Bool

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        kept = Int(try c.decodeIfPresent(Double.self, forKey: .kept) ?? 0)
        dropped = Int(try c.decodeIfPresent(Double.self, forKey: .dropped) ?? 0)
        off = try c.decodeIfPresent(Bool.self, forKey: .off) ?? false
    }

    enum CodingKeys: String, CodingKey { case kept, dropped, off }
}

/// POST /v1/voice/transcribe's answer.
public struct Transcription: Codable, Sendable, Equatable {
    public var text: String
    /// The short code it was heard in ("no"; API 29), or what the provider said before it.
    public var language: String
    public var ms: Int

    public init(text: String, language: String = "", ms: Int = 0) {
        self.text = text
        self.language = language
        self.ms = ms
    }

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

    /// The account's voices (API 25; `default` and `category` from API 26). `language` (API 29):
    /// the default is a voice checked in it.
    public func voices(language: String = "") async throws -> VoiceList {
        try await get("/v1/voice/voices" + (language.isEmpty ? "" : "?language=" + percentEncode(language)))
    }

    /// The account's speech models and the one in use (API 29).
    public func voiceModels() async throws -> SpeechModelList { try await get("/v1/voice/models") }

    /// Voice mode's trace, a batch at a time (API 29). `client` is "ios".
    public func voiceTrace(id: String, client: String, events: [JSONValue]) async throws -> VoiceTraceAnswer {
        try await call(
            "POST", "/v1/voice/trace", ["id": .string(id), "client": .string(client), "events": .array(events)])
    }

    /// The provider's credits this period (API 26).
    public func voiceUsage() async throws -> VoiceUsage { try await get("/v1/voice/usage") }

    /// A recording as text. `language`: a short code, or nil for the setting's. `trace`: voice
    /// mode's trace session, kept with the clip when Gary keeps recordings (API 31; an older Gary
    /// ignores it).
    public func transcribe(_ recording: VoiceRecording, language: String? = nil, trace: String = "") async throws
        -> Transcription
    {
        var query: [String] = []
        if let language, !language.isEmpty { query.append("language=" + percentEncode(language)) }
        if !trace.isEmpty { query.append("trace=" + percentEncode(trace)) }
        var path = "/v1/voice/transcribe"
        if !query.isEmpty { path += "?" + query.joined(separator: "&") }
        let data = try await send("POST", path, body: recording.data, contentType: recording.type)
        return try decode(Transcription.self, data)
    }

    /// Text read aloud: the whole clip of audio/mpeg (the provider's error comes as an ApiError
    /// with its words). `voice`: another voice than the setting's (a preview). `language`: the one
    /// his words were heard in (API 29), so the voice speaks it.
    public func speak(_ text: String, voice: String? = nil, language: String = "") async throws -> Data {
        var body: [String: JSONValue] = ["text": .string(text)]
        if let voice, !voice.isEmpty { body["voice"] = .string(voice) }
        if !language.isEmpty { body["language"] = .string(language) }
        let payload = try JSONEncoder().encode(JSONValue.object(body))
        return try await send("POST", "/v1/voice/speak", body: payload, contentType: "application/json")
    }
}
