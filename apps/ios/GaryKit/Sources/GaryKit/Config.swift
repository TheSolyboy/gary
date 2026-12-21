import Foundation

// GET /v1/config, as the desktop app's Settings reads it (apps/desktop/src/lib/api.ts,
// ConfigState). Every part a daemon may leave out is optional, so an older Gary still decodes;
// secrets only say whether they are set, never their value.

public struct ConfigState: Decodable, Sendable, Equatable {
    public struct Approval: Decodable, Sendable, Equatable { public var mode: String }

    public struct MemoryConfig: Decodable, Sendable, Equatable {
        public var enabled: Bool
        public var autoRetain: Bool?
        public var bank: String
        public var running: Bool

        enum CodingKeys: String, CodingKey {
            case enabled, bank, running
            case autoRetain = "auto_retain"
        }

        public init(from decoder: any Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled) ?? false
            autoRetain = try c.decodeIfPresent(Bool.self, forKey: .autoRetain)
            bank = try c.decodeIfPresent(String.self, forKey: .bank) ?? ""
            running = try c.decodeIfPresent(Bool.self, forKey: .running) ?? false
        }
    }

    public struct LearningConfig: Decodable, Sendable, Equatable {
        public var live: Bool
        public var dream: Bool
        public var dreamAt: String
        public var dreamModel: String?

        enum CodingKeys: String, CodingKey {
            case live, dream
            case dreamAt = "dream_at"
            case dreamModel = "dream_model"
        }

        public init(from decoder: any Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            live = try c.decodeIfPresent(Bool.self, forKey: .live) ?? false
            dream = try c.decodeIfPresent(Bool.self, forKey: .dream) ?? false
            dreamAt = try c.decodeIfPresent(String.self, forKey: .dreamAt) ?? "03:30"
            dreamModel = try c.decodeIfPresent(String.self, forKey: .dreamModel)
        }
    }

    public struct McpServer: Decodable, Sendable, Equatable, Identifiable {
        public var name: String
        public var enabled: Bool
        public var transport: String
        /// up, down or off.
        public var state: String
        public var tools: Int
        public var error: String?

        public var id: String { name }

        public init(from decoder: any Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            name = try c.decode(String.self, forKey: .name)
            enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled) ?? false
            transport = try c.decodeIfPresent(String.self, forKey: .transport) ?? "http"
            state = try c.decodeIfPresent(String.self, forKey: .state) ?? "off"
            tools = try c.decodeIfPresent(Int.self, forKey: .tools) ?? 0
            error = try c.decodeIfPresent(String.self, forKey: .error)
        }

        enum CodingKeys: String, CodingKey { case name, enabled, transport, state, tools, error }
    }

    /// An agent as config.toml has it: an unset model, effort or bank means the default.
    public struct AgentConfig: Decodable, Sendable, Equatable, Identifiable {
        public var id: String
        public var name: String
        public var colour: String
        public var model: String?
        public var effort: String?
        public var bank: String?
        public var promptText: String

        enum CodingKeys: String, CodingKey {
            case id, name, colour, model, effort, bank
            case promptText = "prompt_text"
        }

        public init(from decoder: any Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decode(String.self, forKey: .id)
            name = try c.decodeIfPresent(String.self, forKey: .name) ?? id
            colour = try c.decodeIfPresent(String.self, forKey: .colour) ?? Agent.garyColour
            model = try c.decodeIfPresent(String.self, forKey: .model)
            effort = try c.decodeIfPresent(String.self, forKey: .effort)
            bank = try c.decodeIfPresent(String.self, forKey: .bank)
            promptText = try c.decodeIfPresent(String.self, forKey: .promptText) ?? ""
        }
    }

    /// Telegram or Discord.
    public struct Channel: Decodable, Sendable, Equatable, Identifiable {
        public var name: String
        public var enabled: Bool
        public var allow: [String]
        public var agent: String
        public var token: Bool
        public var running: Bool
        public var connected: Bool
        public var bot: String?
        public var lastError: String?

        public var id: String { name }

        enum CodingKeys: String, CodingKey {
            case name, enabled, allow, agent, token, running, connected, bot
            case lastError = "last_error"
        }

        public init(from decoder: any Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            name = try c.decode(String.self, forKey: .name)
            enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled) ?? false
            allow = (try? c.decodeIfPresent([String].self, forKey: .allow)) ?? []
            agent = try c.decodeIfPresent(String.self, forKey: .agent) ?? "gary"
            token = try c.decodeIfPresent(Bool.self, forKey: .token) ?? false
            running = try c.decodeIfPresent(Bool.self, forKey: .running) ?? false
            connected = try c.decodeIfPresent(Bool.self, forKey: .connected) ?? false
            bot = try c.decodeIfPresent(String.self, forKey: .bot)
            lastError = try c.decodeIfPresent(String.self, forKey: .lastError)
        }
    }

    public struct Serve: Decodable, Sendable, Equatable {
        public var web: Bool
        public var webRunning: Bool?

        enum CodingKeys: String, CodingKey {
            case web
            case webRunning = "web_running"
        }
    }

    public struct UI: Decodable, Sendable, Equatable {
        public var mascot: Bool
    }

    /// `[artifacts]` (API 15): off removes the tool; what was made stays.
    public struct Artifacts: Decodable, Sendable, Equatable {
        public var enabled: Bool
    }

    /// `[titles]` (API 23): the small model that names new sessions. `model` empty: off, a new
    /// session keeps the first line of its first message.
    public struct Titles: Decodable, Sendable, Equatable {
        public var model: String

        public init(from decoder: any Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            model = try c.decodeIfPresent(String.self, forKey: .model) ?? ""
        }

        enum CodingKeys: String, CodingKey { case model }
    }

    /// `[review]` (API 20): review after build. `model` empty: the session's own model.
    public struct Review: Decodable, Sendable, Equatable {
        public var enabled: Bool
        public var maxRounds: Int
        public var model: String

        enum CodingKeys: String, CodingKey {
            case enabled, model
            case maxRounds = "max_rounds"
        }

        public init(from decoder: any Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            enabled = try c.decode(Bool.self, forKey: .enabled)
            maxRounds = try c.decodeIfPresent(Int.self, forKey: .maxRounds) ?? 2
            model = try c.decodeIfPresent(String.self, forKey: .model) ?? ""
        }
    }

    /// `[suggestions]` (API 20): next steps as buttons, the suggest tool.
    public struct Suggestions: Decodable, Sendable, Equatable {
        public var enabled: Bool
    }

    /// `[orchestrator]` (API 37): shown or hidden, and when it is compacted while idle.
    public struct Orchestrator: Decodable, Sendable, Equatable {
        public var enabled: Bool
        /// Tokens in context from which it is compacted while nobody uses it; 0 is never.
        public var compactAt: Int
        public var idleMinutes: Int

        enum CodingKeys: String, CodingKey {
            case enabled
            case compactAt = "compact_at"
            case idleMinutes = "idle_minutes"
        }

        public init(enabled: Bool, compactAt: Int, idleMinutes: Int) {
            self.enabled = enabled
            self.compactAt = compactAt
            self.idleMinutes = idleMinutes
        }
    }

    /// `[appearance]` (API 24): the active theme's id as config.toml has it (it may name a theme
    /// that is gone; GET /v1/themes `active` is what to wear).
    public struct Appearance: Decodable, Sendable, Equatable {
        public var theme: String
    }

    /// `[themes]` (API 24): the marketplace's address, "" when it is switched off.
    public struct Themes: Decodable, Sendable, Equatable {
        public var market: String
    }

    public struct Providers: Decodable, Sendable, Equatable {
        public struct Provider: Decodable, Sendable, Equatable, Identifiable {
            public var name: String
            public var type: String
            /// subscription, key or none.
            public var access: String

            public var id: String { name }
        }

        public var list: [Provider]
        /// The provider that runs on the Claude subscription, if one does.
        public var subscription: String?
        public var claudeCodeLogin: Bool

        enum CodingKeys: String, CodingKey {
            case list, subscription
            case claudeCodeLogin = "claude_code_login"
        }

        public init(from decoder: any Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            list = (try? c.decodeIfPresent([Provider].self, forKey: .list)) ?? []
            subscription = try c.decodeIfPresent(String.self, forKey: .subscription)
            claudeCodeLogin = try c.decodeIfPresent(Bool.self, forKey: .claudeCodeLogin) ?? false
        }
    }

    public var model: String
    public var effort: String?
    /// Models that answer, in order, when the model keeps failing (API 7).
    public var fallback: [String]?
    public var efforts: [String]
    public var approval: Approval?
    public var memory: MemoryConfig?
    public var learning: LearningConfig?
    public var mcpServers: [McpServer]
    public var agents: [AgentConfig]?
    public var channels: [Channel]?
    public var serve: Serve?
    public var ui: UI?
    public var artifacts: Artifacts?
    public var review: Review?
    public var titles: Titles?
    public var suggestions: Suggestions?
    public var orchestrator: Orchestrator?
    /// `[compression]` (API 32): where compaction starts. Nil from a daemon without it.
    public var compression: CompressionSettings?
    public var appearance: Appearance?
    public var themes: Themes?
    /// `[voice]` (API 25): the same object as GET /v1/voice. The key is `secrets.ELEVENLABS_API_KEY`.
    public var voice: VoiceSettings?
    public var secrets: [String: Bool]
    public var providers: Providers?
    /// Changes written to config.toml that wait for gary serve to restart.
    public var restart: [String]
    public var path: String

    enum CodingKeys: String, CodingKey {
        case model, effort, fallback, efforts, approval, memory, learning, agents, channels, serve, ui
        case artifacts, review, titles, suggestions, appearance, themes, voice, compression, orchestrator
        case secrets, providers, restart, path
        case mcpServers = "mcp_servers"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        model = try c.decodeIfPresent(String.self, forKey: .model) ?? ""
        effort = try c.decodeIfPresent(String.self, forKey: .effort)
        fallback = try? c.decodeIfPresent([String].self, forKey: .fallback)
        efforts = try c.decodeIfPresent([String].self, forKey: .efforts) ?? []
        approval = try? c.decodeIfPresent(Approval.self, forKey: .approval)
        memory = try? c.decodeIfPresent(MemoryConfig.self, forKey: .memory)
        learning = try? c.decodeIfPresent(LearningConfig.self, forKey: .learning)
        mcpServers = (try? c.decodeIfPresent([McpServer].self, forKey: .mcpServers)) ?? []
        agents = try? c.decodeIfPresent([AgentConfig].self, forKey: .agents)
        channels = try? c.decodeIfPresent([Channel].self, forKey: .channels)
        serve = try? c.decodeIfPresent(Serve.self, forKey: .serve)
        ui = try? c.decodeIfPresent(UI.self, forKey: .ui)
        artifacts = try? c.decodeIfPresent(Artifacts.self, forKey: .artifacts)
        review = try? c.decodeIfPresent(Review.self, forKey: .review)
        titles = try? c.decodeIfPresent(Titles.self, forKey: .titles)
        suggestions = try? c.decodeIfPresent(Suggestions.self, forKey: .suggestions)
        orchestrator = try? c.decodeIfPresent(Orchestrator.self, forKey: .orchestrator)
        compression = try? c.decodeIfPresent(CompressionSettings.self, forKey: .compression)
        appearance = try? c.decodeIfPresent(Appearance.self, forKey: .appearance)
        themes = try? c.decodeIfPresent(Themes.self, forKey: .themes)
        voice = try? c.decodeIfPresent(VoiceSettings.self, forKey: .voice)
        secrets = (try? c.decodeIfPresent([String: Bool].self, forKey: .secrets)) ?? [:]
        providers = try? c.decodeIfPresent(Providers.self, forKey: .providers)
        restart = (try? c.decodeIfPresent([String].self, forKey: .restart)) ?? []
        path = (try? c.decodeIfPresent(String.self, forKey: .path)) ?? ""
    }

    public func channel(_ name: String) -> Channel? {
        channels?.first { $0.name == name }
    }
}

/// The provider API keys Settings > Providers can set (the same list as the desktop's).
public let providerKeys: [(name: String, label: String)] = [
    ("ANTHROPIC_API_KEY", "Anthropic API key"),
    ("OPENAI_API_KEY", "OpenAI API key"),
    ("OPENROUTER_API_KEY", "OpenRouter API key"),
]

/// The secret that holds the ElevenLabs key voice mode uses (Settings > Voice).
public let voiceKeyName = "ELEVENLABS_API_KEY"

/// The secret that holds a channel's bot token.
public func channelTokenName(_ channel: String) -> String {
    "GARY_\(channel.uppercased())_TOKEN"
}

/// Dangerous actions: ask, refuse or allow (Settings > Tools).
public let approvalModes: [(value: String, label: String, hint: String)] = [
    ("ask", "Ask", "Dangerous actions wait for your yes"),
    ("deny", "Refuse", "Dangerous actions are never run"),
    ("allow", "Allow", "Nothing asks in your chats, not even the trust check. Payments still ask."),
]

/// What an agent id may be: a lowercase letter or digit first, then letters, digits, - and _.
public func isAgentID(_ id: String) -> Bool {
    guard let first = id.first, id.count <= 32 else { return false }
    let allowed = Set("abcdefghijklmnopqrstuvwxyz0123456789")
    guard allowed.contains(first) else { return false }
    return id.allSatisfy { allowed.contains($0) || $0 == "-" || $0 == "_" }
}

/// An agent's id from its name, as the desktop makes it ("Mr. Merlin" -> "mr-merlin").
public func agentSlug(_ name: String) -> String {
    let folded = name.lowercased().folding(options: [.diacriticInsensitive], locale: nil)
    var out = ""
    var dash = false
    for char in folded {
        if char.isASCII, char.isLetter || char.isNumber {
            out.append(char)
            dash = false
        } else if !dash, !out.isEmpty {
            out.append("-")
            dash = true
        }
    }
    while out.hasSuffix("-") { out.removeLast() }
    return String(out.prefix(32))
}
