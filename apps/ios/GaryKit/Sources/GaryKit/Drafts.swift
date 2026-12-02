import Foundation

/// Unsent text in a composer, kept per chat in UserDefaults (the port of
/// apps/desktop/src/lib/drafts.ts), so leaving a chat (or the app) and coming back finds what
/// was typed. A new chat keeps one draft per agent; Home has its own (`Drafts.home`).
public struct Drafts {
    public static let prefix = "gary.draft."
    /// Home's composer.
    public static let home = "home"

    private let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    /// The key for a chat's draft: the session, or a new chat with an agent.
    public static func key(session: String?, agent: String = "gary") -> String {
        session ?? "new.\(agent)"
    }

    public func load(_ key: String) -> String {
        defaults.string(forKey: Drafts.prefix + key) ?? ""
    }

    /// Keep `text` as the draft; blank text removes it.
    public func save(_ key: String, _ text: String) {
        if text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            defaults.removeObject(forKey: Drafts.prefix + key)
        } else {
            defaults.set(text, forKey: Drafts.prefix + key)
        }
    }
}
