import Foundation

// The parts of Gary that can be switched on and off, for Settings > Features. The same list as
// the desktop's apps/desktop/src/lib/features.ts (FEATURES): add a new switchable feature to
// both, one entry each. `read` says whether it is on in a GET /v1/config answer (nil when this
// Gary is too old to say, and the row is left out); `patch` is the PATCH /v1/config body.

public struct Feature: Sendable, Identifiable {
    public enum Restart: Sendable { case serve, terminal }

    public let id: String
    public let name: String
    /// One line under the name.
    public let description: String
    /// More, shown under the line when there is room.
    public let detail: String?
    public let read: @Sendable (ConfigState) -> Bool?
    public let patch: @Sendable (Bool) -> [String: JSONValue]
    public let restart: Restart?
    /// The Settings page with the rest of its settings.
    public let section: SettingsPage?
    /// Another feature this one only works with (Save automatically needs Memory).
    public let needs: String?

    init(
        id: String, name: String, description: String, detail: String? = nil,
        read: @escaping @Sendable (ConfigState) -> Bool?, patch: @escaping @Sendable (Bool) -> [String: JSONValue],
        restart: Restart? = nil, section: SettingsPage? = nil, needs: String? = nil
    ) {
        self.id = id
        self.name = name
        self.description = description
        self.detail = detail
        self.read = read
        self.patch = patch
        self.restart = restart
        self.section = section
        self.needs = needs
    }

    /// When a change takes effect, said short.
    public var whenItApplies: String? {
        switch restart {
        case .serve: "takes effect after restart"
        case .terminal: "next time the terminal starts"
        case nil: nil
        }
    }
}

private func nested(_ key: String, _ field: String, _ on: Bool) -> [String: JSONValue] {
    [key: .object([field: .bool(on)])]
}

/// The theme marketplace Gary asks when it is on (`[themes] market`).
public let themeMarket = "https://gary-agent.space"

public let features: [Feature] = [
    Feature(
        id: "memory", name: "Memory",
        description: "Recall before answering, and keep what was said. Off keeps every memory.",
        detail: "Turning memory off stops recall and saving. Nothing in the bank is deleted.",
        read: { $0.memory?.enabled }, patch: { nested("memory", "enabled", $0) },
        restart: .serve, section: .memory),
    Feature(
        id: "auto_retain", name: "Save to memory automatically",
        description: "Every finished turn goes into memory by itself.",
        detail: "Off: only what Gary saves on purpose (memory_retain) goes in.",
        read: { $0.memory?.autoRetain }, patch: { nested("memory", "auto_retain", $0) },
        restart: .serve, section: .memory, needs: "memory"),
    Feature(
        id: "learning", name: "Learn from corrections",
        description: "When you correct Gary, it keeps the rule for later sessions.",
        detail: "What it learns is in the log on the Learning screen, where you can change or undo it.",
        read: { $0.learning?.live }, patch: { nested("learning", "live", $0) }, section: .learning),
    Feature(
        id: "dreaming", name: "Dream every night",
        description: "Looks over the day's sessions and tidies lessons, skills and memory.",
        read: { $0.learning?.dream }, patch: { nested("learning", "dream", $0) }, section: .learning),
    Feature(
        id: "artifacts", name: "Artifacts",
        description: "Pages, charts, documents and scripts Gary makes to keep, in a panel by the chat.",
        detail: "Off: Gary stops making new ones. The ones already made stay on the Artifacts page.",
        read: { $0.artifacts?.enabled }, patch: { nested("artifacts", "enabled", $0) }),
    Feature(
        id: "review", name: "Review after build",
        description: "When Gary changed code, a separate reviewer checks the diff and Gary fixes what it finds.",
        detail: "Every turn that changes code in a git repo costs extra model calls: one review, and a fix turn and a new review for each round with findings. Settings > Tools has the rounds and the model.",
        read: { $0.review?.enabled }, patch: { nested("review", "enabled", $0) }, section: .tools),
    Feature(
        id: "suggestions", name: "Next steps as buttons",
        description: "After a task, Gary can offer the next step, like a quality check before production, as a button.",
        detail: "Off: Gary no longer has the suggest tool, and the system prompt leaves out its line.",
        read: { $0.suggestions?.enabled }, patch: { nested("suggestions", "enabled", $0) }),
    Feature(
        id: "orchestrator", name: "Orchestrators",
        description: "A standing conversation for each project, which hands the work to sessions of its own.",
        detail: "Off: they are hidden everywhere, Home starts a new chat, and nothing in them reaches your phone. Nothing is deleted.",
        read: { $0.orchestrator?.enabled }, patch: { nested("orchestrator", "enabled", $0) }, section: .general),
    Feature(
        id: "telegram", name: "Telegram", description: "Talk to Gary from Telegram.",
        read: { $0.channel("telegram")?.enabled },
        patch: { ["channels": .object(["telegram": .object(["enabled": .bool($0)])])] },
        section: .channels),
    Feature(
        id: "discord", name: "Discord", description: "Talk to Gary from Discord.",
        read: { $0.channel("discord")?.enabled },
        patch: { ["channels": .object(["discord": .object(["enabled": .bool($0)])])] },
        section: .channels),
    Feature(
        id: "themes_market", name: "Theme marketplace",
        description: "Themes other people made, listed on the Themes screen from gary-agent.space.",
        detail: "Off: the Marketplace is hidden and Gary asks the website nothing. Installed themes keep working. On uses gary-agent.space; another address is set in config.toml.",
        read: { $0.themes.map { !$0.market.isEmpty } },
        patch: { ["themes": .object(["market": .string($0 ? themeMarket : "")])] }),
    Feature(
        id: "voice", name: "Voice",
        description: "Talk with Gary in a chat: ElevenLabs listens and speaks, Gary answers.",
        detail: "Needs an ElevenLabs API key (Settings > Voice). Speaking an answer uses ElevenLabs credits, one character a letter.",
        read: { $0.voice?.enabled }, patch: { nested("voice", "enabled", $0) }, section: .voice),
    Feature(
        id: "web", name: "Web UI",
        description: "The desktop app in a browser, served by gary serve, with the same token.",
        detail: "Turning it off signs every browser out after the restart.",
        read: { $0.serve?.web }, patch: { nested("serve", "web", $0) }, restart: .serve),
    Feature(
        id: "mascot", name: "Mascot in the terminal",
        description: "Gary himself, drawn over the terminal's status line while a turn runs.",
        read: { $0.ui?.mascot }, patch: { nested("ui", "mascot", $0) }, restart: .terminal),
]

/// A feature that cannot be on because the one it needs is off.
public func blockedBy(_ feature: Feature, _ config: ConfigState) -> Feature? {
    guard let need = feature.needs, let found = features.first(where: { $0.id == need }) else { return nil }
    return found.read(config) == false ? found : nil
}

/// Settings' pages in the desktop's groups (Gary / Capabilities / App), as far as they make
/// sense on a phone: no keyboard shortcuts and no app updates (TestFlight does those), and
/// Voice is the phone's own.
public enum SettingsPage: String, Sendable, CaseIterable, Identifiable, Hashable {
    case general, features, agents, providers
    case memory, learning, tools, channels
    case appearance, voice, notifications, connection, about

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .general: "General"
        case .features: "Features"
        case .agents: "Agents"
        case .providers: "Providers"
        case .memory: "Memory"
        case .learning: "Learning"
        case .tools: "Tools"
        case .channels: "Channels"
        case .appearance: "Appearance"
        case .voice: "Voice"
        case .notifications: "Notifications"
        case .connection: "Connection"
        case .about: "About"
        }
    }

    /// One line under the title in the list.
    public var line: String {
        switch self {
        case .general: "Default model, effort and fallbacks"
        case .features: "Switch parts of Gary on and off"
        case .agents: "Names, colours, models and memory banks"
        case .providers: "The Claude plan and API keys"
        case .memory: "Recall, saving and the bank"
        case .learning: "Corrections and nightly dreaming"
        case .tools: "Dangerous actions and MCP servers"
        case .channels: "Telegram and Discord"
        case .appearance: "Theme and motion"
        case .voice: "Speech language for the mic"
        case .notifications: "Jobs, approvals and finished turns"
        case .connection: "The server, its token and status"
        case .about: "Versions"
        }
    }

    /// The line for a Gary at `api`: Voice gains voice mode from API 25.
    public func line(api: Int?) -> String {
        self == .voice && hasVoiceMode(api) ? "Voice mode, and the mic's speech language" : line
    }

    /// Pages that edit gary serve's config.toml (they need GET /v1/config).
    public var needsConfig: Bool {
        switch self {
        case .general, .features, .agents, .providers, .memory, .learning, .tools, .channels: true
        default: false
        }
    }

    public static let groups: [(title: String, pages: [SettingsPage])] = [
        ("Gary", [.general, .features, .agents, .providers]),
        ("Capabilities", [.memory, .learning, .tools, .channels]),
        ("App", [.appearance, .voice, .notifications, .connection, .about]),
    ]
}
