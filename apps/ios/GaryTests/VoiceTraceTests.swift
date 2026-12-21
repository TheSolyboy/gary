import Foundation
import GaryKit
import Testing

// Voice mode's trace (API 29): the desktop's lib/voiceTrace.test.ts, case by case, and what the
// phone's loop puts in it.

@Suite("Voice mode's trace")
@MainActor
struct VoiceTraceTests {
    /// A clock the test moves, in milliseconds.
    final class Ticks: @unchecked Sendable {
        var ms = 0.0
    }

    @Test func isOnOnlyWhenTheDaemonSaysItKeepsTraces() throws {
        #expect(voiceTraceOn(VoiceSettings(enabled: true, ready: true, trace: true)))
        #expect(!voiceTraceOn(VoiceSettings(enabled: true, ready: true, trace: false)))
        // an older Gary has no `trace`
        let old = try JSONDecoder().decode(VoiceSettings.self, from: Data(#"{"enabled": true, "ready": true}"#.utf8))
        #expect(old.trace == nil)
        #expect(!voiceTraceOn(old))
        #expect(!voiceTraceOn(nil))
    }

    @Test func sendsSmallBatchesOfShortValuesEveryFewSecondsOrWhenManyPiledUp() async throws {
        let box = TraceBox()
        let ticks = Ticks()
        let trace = VoiceTrace(every: .milliseconds(80), now: { ticks.ms })
        trace.start { id, events in
            await box.add(id, events)
            return false
        }
        ticks.ms = 12.4
        trace.add("phase", ["from": "listening", "to": "hearing", "reason": "speech-start"])
        trace.add("speech_start", ["db": .number(-31.234), "floor": .number(-52.06)])
        trace.add("speak", ["error": .string(String(repeating: "x", count: 500)), "ms": .number(212.37)])
        #expect(box.batches.isEmpty)
        // the timer sends them (settled waits for it rather than for a guessed stretch of time,
        // which a busy simulator overran)
        await trace.settled()
        #expect(box.batches.count == 1)
        let events = try #require(box.batches.first).events.compactMap(\.objectValue)
        try #require(events.count == 3)
        #expect(events[0] == ["t": 12, "kind": "phase", "from": "listening", "to": "hearing", "reason": "speech-start"])
        #expect(events[1]["db"] == .number(-31.2))
        #expect(events[1]["floor"] == .number(-52.1))
        #expect(events[2]["error"]?.stringValue?.count == 200)
        #expect(events[2]["ms"] == .number(212.4))
        for _ in 0..<40 { trace.add("level", ["db": .number(-40)]) }
        await trace.settled()
        try #require(box.batches.count == 2)
        #expect(box.batches[1].events.count == 40)
        // one session, one id, as the daemon takes it (6 to 64 of A-Z a-z 0-9 - _)
        #expect(box.batches[1].id == box.batches[0].id)
        let id = box.batches[0].id
        #expect(id.count >= 6 && id.count <= 64)
        #expect(id.allSatisfy { $0.isLetter || $0.isNumber || $0 == "-" || $0 == "_" })
        trace.stop()
    }

    @Test func isOffWhenTheDaemonSaysSoSendsNothingWhenNotOnAndStopsAfterAFailure() async {
        let off = TraceBox()
        let trace = VoiceTrace()
        trace.start { id, events in
            await off.add(id, events)
            return true
        }
        trace.add("open")
        trace.flush()
        await trace.settled()
        trace.add("phase")
        trace.flush()
        await trace.settled()
        #expect(off.batches.count == 1)

        trace.start(nil)
        trace.add("open")
        trace.stop()
        await trace.settled()
        #expect(off.batches.count == 1)

        let broken = TraceBox()
        trace.start { id, events in
            await broken.add(id, events)
            throw ApiError(.down, "down")
        }
        trace.add("open")
        trace.flush()
        await trace.settled()
        trace.add("phase")
        trace.stop()
        await trace.settled()
        #expect(broken.batches.count == 1)
    }

    @Test func aSpokenExchangeIsTracedWithItsReasonsTimingsAndLanguageButNoWords() async throws {
        let box = TraceBox()
        let r = await rig(traces: box)
        r.chat.heard = "Hva er i backup-mappen?"
        r.chat.heardIn = "no"
        await r.say()
        r.driver.follow(answer("Tre ting. Mest bilder. "))
        r.speaker.play()
        r.driver.follow(answer("Tre ting. Mest bilder. ", running: false))
        // the clip is fetched as the speaker would, so its timing is traced
        _ = try await r.speaker.fetches[0]()
        r.speaker.play()
        r.speaker.done()
        #expect(r.driver.state.phase == .listening)
        r.driver.close()
        await r.driver.trace.settled()
        let kinds = box.events.compactMap { $0.objectValue?["kind"]?.stringValue }
        #expect(kinds.first == "open")
        #expect(kinds.last == "close")
        for kind in ["speech_start", "speech_end", "transcribe", "send", "turn_started", "speak_asked", "speak", "clip", "turn_ended", "played"] {
            #expect(kinds.contains(kind), "\(kind)")
        }
        let phases = box.kind("phase").map { "\($0["from"]?.stringValue ?? "")>\($0["to"]?.stringValue ?? ""):\($0["reason"]?.stringValue ?? "")" }
        #expect(phases.contains("listening>hearing:speech-start"))
        #expect(phases.contains("sending>thinking:heard"))
        #expect(phases.contains("speaking>listening:said"))
        #expect(box.kind("transcribe").first?["language"] == "no")
        #expect(box.kind("transcribe").first?["type"] == "audio/mp4")
        #expect(box.kind("speak").first?["language"] == "no")
        #expect(box.kind("turn_ended").first?["speaking"] == .bool(true))
        // none of his words and none of Gary's
        let written = String(decoding: try JSONEncoder().encode(JSONValue.array(box.events)), as: UTF8.self)
        #expect(!written.contains("backup"))
        #expect(!written.contains("Tre ting"))
        #expect(!written.contains("\"text\""))
        // the language he was heard in went with his message and with each clip
        #expect(r.chat.sentIn == ["no"])
        #expect(r.chat.spokenIn == ["no", "no"])
    }

    @Test func aGaryThatKeepsNoTracesGetsNone() async {
        let r = await rig()
        await r.say()
        #expect(!r.driver.trace.on)
        // and the language is "" until one is heard
        #expect(r.chat.sentIn == [""])
    }
}
