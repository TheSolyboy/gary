import Foundation

// Voice mode's trace (API 29), the desktop's lib/voiceTrace.ts: what the loop did, sent to its Gary
// in small batches so that "it does not work on my phone" can be answered from the server. Every
// phase change with its reason, what was asked of the daemon and how long it took, the
// microphone's level when it decided someone spoke or stopped, clip timings and errors. Never
// audio and never words: an event holds numbers, codes and the daemon's own error lines, and the
// daemon drops keys such as `text` as well.
//
// Off when Settings > Voice says so (`trace: false`) or the Gary is older than API 29.

/// Sends one batch of a session's events; answers true when the daemon keeps no traces (`off`).
/// Throws when the batch could not be sent.
public typealias VoiceTraceSend = @Sendable (_ id: String, _ events: [JSONValue]) async throws -> Bool

/// The way a phone's trace reaches its Gary (POST /v1/voice/trace as "ios").
public func voiceTraceSender(_ client: GaryClient) -> VoiceTraceSend {
    { id, events in try await client.voiceTrace(id: id, client: "ios", events: events).off }
}

/// Whether a Gary keeps traces: its voice settings have `trace` (API 29) and it is on.
public func voiceTraceOn(_ settings: VoiceSettings?) -> Bool {
    settings?.trace == true
}

@MainActor
public final class VoiceTrace {
    /// Events sent at once when this many have piled up; otherwise every few seconds.
    public static let batch = 40
    /// The most a session sends (the daemon keeps a file of at most 256 KB anyway).
    public static let most = 3000

    private let every: Duration
    /// Milliseconds on a steady clock.
    private let now: () -> Double
    private var send: VoiceTraceSend?
    private var id = ""
    private var began = 0.0
    private var events: [JSONValue] = []
    private var timer: Task<Void, Never>?
    private var sending: Task<Void, Never>?
    private var sent = 0
    private var failed = false
    /// Goes up with every session: an answer for the one before is not this one's.
    private var round = 0

    public init(every: Duration = .seconds(4), now: @escaping () -> Double = { ProcessInfo.processInfo.systemUptime * 1000 }) {
        self.every = every
        self.now = now
    }

    /// A new voice-mode session; `send` nil when this Gary keeps no traces.
    public func start(_ send: VoiceTraceSend?) {
        stop()
        round += 1
        self.send = send
        id = String(Int(Date().timeIntervalSince1970 * 1000), radix: 36) + "-" + voiceTraceNonce()
        began = now()
        sent = 0
        failed = false
    }

    public var on: Bool { send != nil && !failed }

    /// The session's id, as the daemon names its file.
    public var session: String { id }

    /// One thing voice mode did. Numbers are rounded to a tenth, text is cut at 200 characters.
    public func add(_ kind: String, _ fields: [String: JSONValue] = [:]) {
        guard on, sent + events.count < VoiceTrace.most else { return }
        var event: [String: JSONValue] = ["t": .number((now() - began).rounded()), "kind": .string(kind)]
        for (key, value) in fields {
            switch value {
            case .number(let number): event[key] = .number((number * 10).rounded() / 10)
            case .string(let text): event[key] = .string(String(text.prefix(200)))
            case .bool, .null: event[key] = value
            case .array, .object: continue
            }
        }
        events.append(.object(event))
        if events.count >= VoiceTrace.batch {
            flush()
        } else if timer == nil {
            let every = self.every
            timer = Task { [weak self] in
                try? await Task.sleep(for: every)
                guard !Task.isCancelled else { return }
                self?.flush()
            }
        }
    }

    /// Send what has piled up. A failure stops the trace for this session (it is never retried).
    public func flush() {
        timer?.cancel()
        timer = nil
        guard let send, !events.isEmpty else { return }
        let batch = events
        events = []
        sent += batch.count
        let id = self.id
        let mine = round
        let before = sending
        sending = Task { [weak self] in
            // one batch after the other, in order
            await before?.value
            do {
                let off = try await send(id, batch)
                if off, let self, self.round == mine { self.send = nil }
            } catch {
                if let self, self.round == mine { self.failed = true }
            }
        }
    }

    /// The session is over: what is left goes now.
    public func stop() {
        flush()
        send = nil
    }

    /// Wait for what is being sent, and first for a batch whose timer is running, so that
    /// nothing depends on how soon a busy main actor gets round to the timer: for tests.
    public func settled() async {
        if let timer { await timer.value }
        await sending?.value
    }
}

/// Eight letters and digits, for a session's id.
func voiceTraceNonce() -> String {
    let letters = Array("abcdefghijklmnopqrstuvwxyz0123456789")
    return String((0..<8).map { _ in letters[Int.random(in: 0..<letters.count)] })
}
