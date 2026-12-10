import Foundation
import GaryKit

/// A transport that answers from a script and remembers every request, so the client can be
/// tested without a network.
final class FakeTransport: Transport, @unchecked Sendable {
    private let lock = NSLock()
    private var answers: [String: (Int, Data)] = [:]
    private var streams: [[StreamPart]] = []
    private var streamErrors: [(any Error)?] = []
    private var seen: [URLRequest] = []

    var requests: [URLRequest] {
        lock.withLock { seen }
    }

    /// Answer `METHOD /path` (with its query) with a status and a JSON body.
    func answer(_ route: String, status: Int = 200, json: String) {
        lock.withLock { answers[route] = (status, Data(json.utf8)) }
    }

    /// Answer `METHOD /path` with bytes (a picture).
    func answer(_ route: String, status: Int = 200, data: Data) {
        lock.withLock { answers[route] = (status, data) }
    }

    /// The next stream opened gets these parts, then ends (or fails with `error`).
    func stream(_ parts: [StreamPart], error: (any Error)? = nil) {
        lock.withLock {
            streams.append(parts)
            streamErrors.append(error)
        }
    }

    private func key(_ request: URLRequest) -> String {
        let url = request.url!
        var path = url.path
        if let query = url.query { path += "?" + query }
        return "\(request.httpMethod ?? "GET") \(path)"
    }

    func data(for request: URLRequest) async throws -> (Data, Int) {
        let answer: (Int, Data)? = lock.withLock {
            seen.append(request)
            return answers[key(request)]
        }
        guard let answer else { return (Data(#"{"error":"no route"}"#.utf8), 404) }
        return (answer.1, answer.0)
    }

    func stream(for request: URLRequest) -> AsyncThrowingStream<StreamPart, any Error> {
        let next: ([StreamPart], (any Error)?)? = lock.withLock {
            seen.append(request)
            guard !streams.isEmpty else { return nil }
            return (streams.removeFirst(), streamErrors.removeFirst())
        }
        return AsyncThrowingStream { continuation in
            guard let next else {
                continuation.finish(throwing: URLError(.cannotConnectToHost))
                return
            }
            for part in next.0 { continuation.yield(part) }
            if let error = next.1 {
                continuation.finish(throwing: error)
            } else {
                continuation.finish()
            }
        }
    }
}

/// Events numbered from 1, like one turn's stream.
struct Events {
    private(set) var seq = 0

    mutating func callAsFunction(_ type: String, _ fields: [String: JSONValue] = [:]) -> WireEvent {
        seq += 1
        return WireEvent(type, seq: seq, fields)
    }
}

func eventStream(_ events: [WireEvent], fail: (any Error)? = nil) -> AsyncThrowingStream<WireEvent, any Error> {
    AsyncThrowingStream { continuation in
        for event in events { continuation.yield(event) }
        if let fail {
            continuation.finish(throwing: fail)
        } else {
            continuation.finish()
        }
    }
}

func sseBytes(_ text: String) -> StreamPart {
    .bytes(Array(text.utf8))
}

func makeClient(_ transport: FakeTransport, url: String = "https://gary.test") -> GaryClient {
    try! GaryClient(connection: Connection(url: url, token: "fake-token"), transport: transport)
}

extension Transcript {
    mutating func apply(_ events: [WireEvent]) {
        for event in events { apply(event, now: Date(timeIntervalSince1970: 1)) }
    }

    var kinds: [String] { items.map(\.kind) }

    func tools(at index: Int) -> [ToolRow] {
        if case .tools(_, let rows) = items[index] { return rows }
        return []
    }

    func text(at index: Int) -> String? {
        switch items[index] {
        case .text(_, let text), .summary(_, let text), .notice(_, _, let text), .user(_, let text, _):
            return text
        default:
            return nil
        }
    }
}
