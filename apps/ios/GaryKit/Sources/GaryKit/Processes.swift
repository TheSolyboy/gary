import Foundation

/// A background process Gary started in a session (the terminal tool with background: true),
/// as GET /v1/sessions/{id}/processes gives it (gary/processes.py BackgroundProcess.info).
public struct BackgroundProcess: Decodable, Sendable, Equatable, Identifiable {
    public var id: String
    public var command: String
    /// running, exited or killed
    public var state: String
    public var exitCode: Int?
    /// Seconds since 1970, by the server's clock.
    public var started: Double
    public var ended: Double?

    public init(id: String, command: String, state: String, exitCode: Int? = nil, started: Double, ended: Double? = nil) {
        self.id = id
        self.command = command
        self.state = state
        self.exitCode = exitCode
        self.started = started
        self.ended = ended
    }

    enum CodingKeys: String, CodingKey {
        case id, command, state, started, ended
        case exitCode = "exit_code"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        command = try c.decodeIfPresent(String.self, forKey: .command) ?? ""
        state = try c.decodeIfPresent(String.self, forKey: .state) ?? "running"
        exitCode = try? c.decodeIfPresent(Int.self, forKey: .exitCode)
        started = try c.decodeIfPresent(Double.self, forKey: .started) ?? 0
        ended = try? c.decodeIfPresent(Double.self, forKey: .ended)
    }

    public var running: Bool { state == "running" }
    public var failed: Bool { state == "killed" || (exitCode ?? 0) != 0 }

    /// The command in one short line: the newlines and the redirections Gary adds go.
    public var shortCommand: String {
        let line = command.split(whereSeparator: \.isNewline).first.map(String.init) ?? command
        return line.replacingOccurrences(of: #"(\s+2?>{1,2}&?\s*\S+)+\s*$"#, with: "", options: .regularExpression)
    }

    /// How long it ran, or has run so far.
    public func seconds(now: Date = Date()) -> Double {
        max(0, (ended ?? now.timeIntervalSince1970) - started)
    }

    /// Worth showing above the composer: it runs, or it ended less than `recent` seconds ago.
    public func shown(now: Date = Date(), recent: Double = 60) -> Bool {
        running || now.timeIntervalSince1970 - (ended ?? 0) < recent
    }
}

struct ProcessList: Decodable {
    var processes: [BackgroundProcess]
}
