import Foundation

/// The Grok subscription (API 43): signed in through xAI's own grok command on the machine Gary
/// runs on. The phone only sees a link and a code, never the sign-in.
public struct GrokState: Decodable, Sendable, Equatable {
    public struct Login: Decodable, Sendable, Equatable {
        /// idle, starting, waiting or failed.
        public var state: String
        public var url: String?
        public var code: String?
        public var error: String?
    }

    public static let api = 43

    public var installed: Bool
    /// The command that installs xAI's grok command.
    public var install: String
    public var signedIn: Bool
    /// Whether the provider is in config.toml, so that its models can be picked.
    public var enabled: Bool
    public var login: Login

    enum CodingKeys: String, CodingKey {
        case installed, install, enabled, login
        case signedIn = "signed_in"
    }

    public var signingIn: Bool { login.state == "starting" || login.state == "waiting" }

    /// The link to confirm the code at, only when it is a page of xAI's.
    public var link: URL? {
        guard let text = login.url, let url = URL(string: text), url.scheme == "https",
            let host = url.host()?.lowercased()
        else { return nil }
        return ["x.ai", "grok.com"].contains { host == $0 || host.hasSuffix(".\($0)") } ? url : nil
    }

    public var hint: String {
        if !installed {
            return "Runs Grok on SuperGrok or X Premium+. Needs xAI's grok command on the machine Gary runs on."
        }
        if signedIn && enabled {
            return "On. Models under \"grok\" use your plan, through xAI's own grok command. Gary stops when the plan is used up."
        }
        if signedIn { return "Signed in, but off: its models cannot be picked." }
        if enabled { return "On, but not signed in." }
        return "Run Grok on SuperGrok or X Premium+, through xAI's own grok command, instead of an API key."
    }
}

extension GaryClient {
    public func grok() async throws -> GrokState { try await get("/v1/grok") }

    /// Start signing in: the link and the code come with the next `grok()`.
    public func grokSignIn() async throws -> GrokState { try await call("POST", "/v1/grok/login") }

    public func grokStop() async throws -> GrokState { try await call("DELETE", "/v1/grok/login") }

    public func grokSignOut() async throws -> GrokState { try await call("POST", "/v1/grok/logout") }
}
