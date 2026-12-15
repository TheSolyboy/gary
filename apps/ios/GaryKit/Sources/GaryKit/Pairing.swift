import Foundation

// --- connecting from outside ---------------------------------------------------------------------
//
// A connection can reach the phone from outside: a gary:// link (a web page, a message, the Camera
// app scanning a QR code), a code scanned in the app, or text pasted into it. Anyone can make one,
// so none of them connects by itself. Each becomes a `PairingOffer`, held in memory in a
// `PairingGate`; the person is asked, naming the server's address; and only `agree` hands the
// connection on. Until then nothing is stored and nothing is sent to that server, and `decline`
// leaves everything as it was. Typing an address and a token on the Connect screen is the person's
// own act and needs no gate.

/// What a gary:// link asks for.
public enum GaryLink: Equatable, Sendable {
    /// gary://connect?url=...&token=... : a connection to offer, never to use at once.
    case connect(Connection)
    /// gary://session/<id> : a chat of the Gary this phone is already connected to.
    case session(String)
    /// Anything else with the gary scheme (or none): nothing to do.
    case unknown
}

/// Read a link that opened the app.
public func parseGaryLink(_ url: URL) -> GaryLink {
    guard url.scheme?.lowercased() == "gary" else { return .unknown }
    if let connection = parsePairing(url.absoluteString) { return .connect(connection) }
    if url.host?.lowercased() == "session" {
        let id = url.path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        if isSessionID(id) { return .session(id) }
    }
    return .unknown
}

/// A session id as Gary writes them: letters, digits, "_" and "-". Nothing that could climb out of
/// the path it is put into.
public func isSessionID(_ text: String) -> Bool {
    (1...80).contains(text.count)
        && text.unicodeScalars.allSatisfy { scalar in
            (scalar.value < 128 && (CharacterSet.alphanumerics.contains(scalar))) || scalar == "-" || scalar == "_"
        }
}

/// Where a connection came from.
public enum PairingSource: Equatable, Sendable {
    /// A gary:// link opened the app.
    case link
    /// A code scanned in the app.
    case scan
    /// Text pasted into the app.
    case paste

    var noun: String {
        switch self {
        case .link: "link"
        case .scan: "code"
        case .paste: "pasted text"
        }
    }
}

/// A server's address as the phone would connect to it, for naming it plainly.
public struct ServerAddress: Equatable, Sendable {
    public let scheme: String
    /// The host as the phone connects to it, in lower case.
    public let host: String
    public let port: Int?
    public let path: String
    /// The address was written with letters outside ASCII (it may be a look-alike of another).
    let written: Bool

    init(scheme: String, host: String, port: Int?, path: String, written: Bool = false) {
        self.scheme = scheme
        self.host = host
        self.port = port
        self.path = path
        self.written = written
    }

    /// "https://gary.example.com:7317": what is shown.
    public var text: String {
        let name = host.contains(":") ? "[\(host)]" : host
        return "\(scheme)://\(name)\(port.map { ":\($0)" } ?? "")\(path)"
    }

    /// The token travels without encryption.
    public var plainHTTP: Bool { scheme == "http" }
    /// An address on this phone's own network (a home server), where plain http is usual.
    public var local: Bool { isLocalAddress(host) }
    /// Letters outside ASCII, or an internationalised name: it may be a look-alike of another
    /// address.
    public var unusualCharacters: Bool {
        written || host.unicodeScalars.contains { $0.value > 127 } || host.split(separator: ".").contains { $0.hasPrefix("xn--") }
    }
}

/// The address a connection's `url` means, or nil when it is none the phone could use (not http
/// or https, no host, or one that hides its real host behind a user name). The host is the name
/// the phone would connect to: an internationalised one is shown in its `xn--` form, and flagged.
public func serverAddress(_ raw: String) -> ServerAddress? {
    guard let url = try? normalizeURL(raw), let scheme = url.scheme?.lowercased(),
        var host = url.host?.lowercased(), url.user == nil, url.password == nil
    else { return nil }
    if host.hasPrefix("["), host.hasSuffix("]") { host = String(host.dropFirst().dropLast()) }
    guard !host.isEmpty else { return nil }
    // letters outside ASCII in the part the person (or the link) wrote as the host
    let typed = raw.components(separatedBy: "://").last ?? raw
    let written = typed.split(whereSeparator: { "/?#".contains($0) }).first.map(String.init) ?? ""
    let lookalike = written.unicodeScalars.contains { $0.value > 127 }
    return ServerAddress(
        scheme: scheme, host: host, port: url.port, path: url.path, written: lookalike)
}

/// One connection that arrived from outside and waits to be agreed to.
public struct PairingOffer: Identifiable, Equatable, Sendable {
    public let id: UUID
    /// The connection as the phone would keep it (address written the way the client writes it,
    /// token trimmed).
    public let connection: Connection
    public let address: ServerAddress
    public let source: PairingSource
    /// The connection this phone has now, when there is one.
    public let current: ServerAddress?

    public static let title = "Connect to this server?"
    public static let agreeLabel = "Connect"
    public static let declineLabel = "Don't connect"

    /// The server's address first, then what agreeing does, in plain words.
    public var message: String {
        var lines = [address.text, ""]
        lines.append(
            "If you agree, this iPhone sends the token from the \(source.noun) to that server to log in, "
                + "and keeps it as your Gary connection.")
        if let current {
            lines.append(
                current == address
                    ? "It replaces the token saved for this server now."
                    : "It replaces your current connection to \(current.text).")
        }
        if address.plainHTTP && !address.local {
            lines.append("The address starts with http, so the token is sent without encryption.")
        }
        if address.unusualCharacters {
            lines.append("The address has unusual characters. It may look like another one.")
        }
        lines.append("Only agree if you made this \(source.noun) yourself, from your own Gary.")
        return lines.joined(separator: "\n")
    }
}

/// Holds the one offer that waits for an answer. A value, so the rules are tested without a
/// screen; the app keeps one in `AppModel` and asks the person through an alert.
public struct PairingGate: Equatable, Sendable {
    public private(set) var offer: PairingOffer?

    public init() {}

    /// A connection arrived. Nothing is stored or sent: it is only held. A newer one takes the
    /// place of one still waiting (the alert shows the newest). Answers the offer, or nil when
    /// what arrived names no server the phone could use.
    @discardableResult
    public mutating func receive(
        _ connection: Connection, from source: PairingSource, current: Connection?, id: UUID = UUID()
    ) -> PairingOffer? {
        let token = connection.token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !token.isEmpty, let address = serverAddress(connection.url),
            let url = try? normalizeURL(connection.url)
        else { return nil }
        let made = PairingOffer(
            id: id, connection: Connection(url: url.absoluteString, token: token), address: address,
            source: source, current: current.flatMap { serverAddress($0.url) })
        offer = made
        return made
    }

    /// The person agreed to the offer `id` showed: the connection to check and keep. Nil when that
    /// offer is not the one waiting (it was answered, or a newer one replaced it).
    public mutating func agree(_ id: UUID) -> Connection? {
        guard let offer, offer.id == id else { return nil }
        self.offer = nil
        return offer.connection
    }

    /// The person said no (to the offer `id` showed, or to whatever waits when `id` is nil).
    public mutating func decline(_ id: UUID? = nil) {
        guard let offer, id == nil || offer.id == id else { return }
        self.offer = nil
    }
}
