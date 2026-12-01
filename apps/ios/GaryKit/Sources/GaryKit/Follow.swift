import Foundation

/// How following a turn ended.
public enum TurnEnd: Sendable, Equatable {
    /// The stream said `stream_end`.
    case done
    /// The stream said `interrupted`.
    case interrupted
    /// The daemon no longer has the turn, or it stayed out of reach.
    case lost
    /// The caller stopped following (the task was cancelled).
    case aborted
}

/// Milliseconds to wait before attempt `n` (1-based) to attach again: 0.5 s, 1 s, 2 s, 4 s, then
/// 5 s.
public func backoff(_ attempt: Int) -> Int {
    if attempt <= 1 { return 500 }
    if attempt >= 5 { return 5000 }
    return min(500 << (attempt - 1), 5000)
}

/// Follow a turn to its end, attaching again with /events?after=N whenever the stream drops (the
/// same rules as `apps/desktop/src/lib/follow.ts`).
///
/// A turn belongs to the daemon, so a dropped connection (mobile data, the app going to the
/// background, a Cloudflare idle timeout) loses nothing: the events are kept, and attaching from
/// the last number seen picks up exactly where the stream stopped. `after` is the last event
/// number already applied. Cancelling the calling task stops following, not the turn.
@MainActor
public func followTurn(
    _ first: AsyncThrowingStream<WireEvent, any Error>,
    after start: Int = 0,
    attach: (Int) -> AsyncThrowingStream<WireEvent, any Error>,
    onEvent: (WireEvent) -> Void,
    onReconnecting: (Int, ApiError) -> Void = { _, _ in },
    onReconnected: () -> Void = {},
    delay: (Int) -> Int = backoff,
    maxAttempts: Int = 60,
    sleep: (Int) async -> Void = { ms in try? await Task.sleep(for: .milliseconds(ms)) }
) async throws -> TurnEnd {
    var after = start
    var stream = first
    var attempt = 0
    var seen = start > 0
    while true {
        do {
            for try await event in stream {
                if attempt > 0 {
                    attempt = 0
                    onReconnected()
                }
                seen = true
                if event.seq > 0 { after = max(after, event.seq) }
                onEvent(event)
                if event.type == "stream_end" { return .done }
                if event.type == "interrupted" { return .interrupted }
            }
            if Task.isCancelled { return .aborted }
            throw ApiError(.down, "The stream ended before the turn did.")
        } catch {
            if Task.isCancelled { return .aborted }
            let failure = ApiError.wrap(error)
            if failure.kind == .aborted { return .aborted }
            if failure.kind == .unauthorized || failure.kind == .version { throw failure }
            // The turn was never started, or the daemon no longer has it: nothing to attach to.
            if !seen { throw failure }
            if failure.kind == .http, failure.status == 404 { return .lost }
            if failure.kind == .http, let status = failure.status, status < 500 { throw failure }
            attempt += 1
            if attempt > maxAttempts { return .lost }
            onReconnecting(attempt, failure)
            await sleep(delay(attempt))
            if Task.isCancelled { return .aborted }
            stream = attach(after)
        }
    }
}
