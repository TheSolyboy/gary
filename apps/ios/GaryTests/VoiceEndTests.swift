import Foundation
import GaryKit
import Testing

// The desktop's lib/voiceEnd.test.ts, case by case: the phone and the desktop must not drift.

private let frame = 20

/// A level sequence: (dB, milliseconds) parts, as 20 ms frames.
private func levels(_ parts: (Double, Int)...) -> [Double] {
    parts.flatMap { db, ms in
        Array(repeating: db, count: Int((Double(ms) / Double(frame)).rounded()))
    }
}

/// Words: loud syllables with short dips between them, `ms` long in all.
private func words(_ ms: Int, loud: Double = -22, dip: Double = -40) -> [Double] {
    stride(from: 0, to: ms, by: frame).map { t in t % 240 < 180 ? loud : dip }
}

/// An event and the time (ms) it came at.
private struct Timed: Equatable {
    let event: EndEvent
    let at: Int
}

/// Feed a sequence; the events with the time (ms) they came at.
private func run(_ sequence: [Double], _ detector: EndOfSpeech = EndOfSpeech()) -> [Timed] {
    var out: [Timed] = []
    for (i, db) in sequence.enumerated() {
        if let event = detector.feed(db, Double(frame)) {
            out.append(Timed(event: event, at: (i + 1) * frame))
        }
    }
    return out
}

@Suite("When a spoken message ends")
struct VoiceEndTests {
    @Test func startsOnSpeechAndEndsALittleOverASecondAfterItStops() throws {
        let events = run(levels((-70, 500)) + words(1500) + levels((-70, 3000)))
        #expect(events.map(\.event) == [.start, .end])
        try #require(events.count == 2)
        #expect(events[0].at < 500 + 200)
        // ends Ending's endMs after the last speech, not later
        let lastSpeech = 500 + 1500 - 60
        #expect(Double(events[1].at - lastSpeech) >= Ending.standard.endMs)
        #expect(Double(events[1].at - lastSpeech) <= Ending.standard.endMs + 120)
    }

    @Test func doesNotCutASpeakerOffAtAPauseBetweenSentences() throws {
        let events = run(
            levels((-70, 300))
                + words(1200)
                + levels((-70, 700)) // a breath between sentences
                + words(900)
                + levels((-70, 850)) // a longer think
                + words(600)
                + levels((-70, 2000))
        )
        #expect(events.map(\.event) == [.start, .end])
        try #require(events.count == 2)
        #expect(events[1].at > 300 + 1200 + 700 + 900 + 850 + 600)
    }

    @Test func dropsARecordingWithNoSpeechInItSilenceNeverStartsAMessage() {
        #expect(run(levels((-100, 10_000))) == [])
        #expect(run(levels((-70, 10_000))) == [])
    }

    @Test func aClickStartsNothingAndACoughIsDroppedNotSent() {
        #expect(run(levels((-70, 500)) + levels((-15, 60)) + levels((-70, 2000))) == [])
        let cough = run(levels((-70, 500)) + levels((-15, 200)) + levels((-70, 2000)))
        #expect(cough.map(\.event) == [.start, .drop])
    }

    @Test func followsANoisyRoomASteadyFanIsNotSpeechAVoiceOverItIs() {
        let fan = levels((-38, 6000))
        let detector = EndOfSpeech()
        #expect(run(fan, detector) == [])
        #expect(detector.floor > -42)
        let events = run(words(1500, loud: -12, dip: -30) + levels((-38, 2500)), detector)
        #expect(events.map(\.event) == [.start, .end])
    }

    @Test func endsAMessageThatGoesOnAndOnAtTheLongestLength() throws {
        let longest = Int(Ending.standard.longestMs)
        let events = run(levels((-70, 400)) + words(longest + 2000))
        try #require(events.count >= 2)
        #expect(events[1] == Timed(event: .end, at: 400 + longest))
    }

    @Test func pushToTalkSaysWhetherEnoughWasHeard() {
        let detector = EndOfSpeech()
        _ = run(levels((-70, 400), (-20, 140)), detector)
        #expect(detector.speaking == true)
        #expect(detector.enough() == false)
        _ = run(levels((-20, 400)), detector)
        #expect(detector.enough() == true)
        detector.reset()
        #expect(detector.enough() == false)
    }

    @Test func listensToTheRoomForAMomentBeforeAnythingCanStart() {
        let detector = EndOfSpeech()
        #expect(run(levels((-20, Int(Ending.standard.warmMs))), detector) == [])
        #expect(detector.floor == Ending.standard.floorMaxDb)
    }

    @Test func measuresLevels() {
        #expect(dbOf(1) == 0)
        #expect(dbOf(0) == -100)
        #expect(dbOf(0.1).rounded() == -20)
        #expect(rmsOf([1, -1, 1, -1]) == 1)
        #expect(rmsOf([]) == 0)
    }
}

/// The cases the desktop, the phone and the daemon's replay script share (VoiceEndCases.swift is
/// tests/voice_ending_cases.json, written by scripts/voice_ending_cases.py from the phone's trace of
/// voice round four).
private struct SharedCases: Decodable {
    struct Case: Decodable {
        let name: String
        let what: String
        let stops: [Int]
        let most_after: Int
        let frames: [Double]
        let events: [[SharedValue]]
    }

    let frame_ms: Int
    let ending: [String: Double]
    let cases: [Case]
}

/// An event's kind or time, as the JSON has them side by side.
private enum SharedValue: Decodable, Equatable {
    case text(String)
    case number(Int)

    init(from decoder: Decoder) throws {
        let value = try decoder.singleValueContainer()
        if let number = try? value.decode(Int.self) {
            self = .number(number)
        } else {
            self = .text(try value.decode(String.self))
        }
    }
}

private func sharedCases() throws -> SharedCases {
    try JSONDecoder().decode(SharedCases.self, from: Data(voiceEndCasesJSON.utf8))
}

@Suite("The shared cases (desktop, phone and the replay script give the same events)")
struct VoiceEndSharedTests {
    @Test func hasTheSameSettings() throws {
        let shared = try sharedCases()
        var camel: [String: Double] = [:]
        for (key, value) in shared.ending {
            let parts = key.split(separator: "_").map(String.init)
            let name = parts[0] + parts.dropFirst().map { $0.prefix(1).uppercased() + $0.dropFirst() }.joined()
            camel[name] = value
        }
        var mine: [String: Double] = [:]
        for (name, value) in Ending.standard.named { mine[name] = value }
        #expect(mine == camel)
    }

    @Test func eachCaseGivesTheSameEventsAndEndsSoonAfterHeStops() throws {
        let shared = try sharedCases()
        #expect(shared.cases.count >= 9)
        for c in shared.cases {
            let detector = EndOfSpeech()
            var events: [[SharedValue]] = []
            for (i, db) in c.frames.enumerated() {
                if let event = detector.feed(db, Double(shared.frame_ms)) {
                    events.append([.text(event.rawValue), .number((i + 1) * shared.frame_ms)])
                }
            }
            var ends: [Int] = []
            for event in events where event.first == .text("end") {
                if case let .number(at) = event[1] { ends.append(at) }
            }
            #expect(ends.count == c.stops.count, "\(c.name): \(events)")
            for (stop, end) in zip(c.stops, ends) {
                #expect(end >= stop && end - stop <= c.most_after, "\(c.name): ended at \(end), he stopped at \(stop)")
            }
            #expect(events == c.events, "\(c.name)")
        }
    }
}

/// Gary's playing level: words with pauses.
private func gary(_ i: Int) -> Double {
    i % 30 < 22 ? -24 + 4 * sin(Double(i) * 0.7) : -80
}

private func room() -> EndOfSpeech {
    let floor = EndOfSpeech()
    for _ in 0..<20 { _ = floor.feed(-62, Double(frame)) }
    return floor
}

/// The echo: what Gary plays, `coupling` dB quieter, a frame late, with a little jitter.
private func echo(_ i: Int, _ coupling: Double) -> Double {
    max(-62, gary(i - 1) - coupling + 2 * sin(Double(i) * 1.9))
}

@Suite("Talking over Gary")
struct TalkOverTests {
    @Test func doesNotTriggerOnGarysOwnVoiceComingBackFromTheSpeakers() {
        for coupling in [30.0, 18, 10, 6] {
            let over = TalkOver(floor: room())
            var fired = 0
            for i in 0..<1500 where over.feed(mic: echo(i, coupling), gary: gary(i), ms: Double(frame)) {
                fired += 1
            }
            #expect(fired == 0, "echo \(coupling) dB below the playing")
        }
    }

    @Test func doesNotTriggerWhenTheEchoGrowsALittleAfterItWasLearntTheVolumeTurnedUp() {
        let over = TalkOver(floor: room())
        var fired = 0
        for i in 0..<1500 where over.feed(mic: echo(i, i < 100 ? 16 : 11), gary: gary(i), ms: Double(frame)) {
            fired += 1
        }
        #expect(fired == 0)
    }

    @Test func triggersSoonWhenHeTalksOverGaryLouderThanTheEcho() {
        let over = TalkOver(floor: room())
        var at = -1
        for i in 0..<600 {
            let him: Double = i >= 200 && i % 12 < 10 ? -14 : -80
            if over.feed(mic: max(echo(i, 16), him), gary: gary(i), ms: Double(frame)) && at < 0 { at = i }
        }
        #expect(at >= 200)
        #expect((at - 200) * frame <= 500)
    }

    @Test func triggersOnSpeechInAPauseBetweenGarysSentences() {
        let over = TalkOver(floor: room())
        var at = -1
        for i in 0..<600 {
            let between = i >= 300 && i < 350 // Gary is quiet for a second
            let playing = between ? -80 : gary(i)
            let him: Double = between ? -30 : -80
            if over.feed(mic: max(between ? -62 : echo(i, 16), him), gary: playing, ms: Double(frame)) && at < 0 {
                at = i
            }
        }
        #expect(at > 300)
        #expect((at - 300) * frame <= 500)
    }

    @Test func learnsNothingAndSaysNothingDuringTheFirstMomentsOfAnAnswer() {
        let over = TalkOver(floor: room())
        for i in 0..<Int((TalkOverTune.standard.learnMs / Double(frame)).rounded()) {
            #expect(over.feed(mic: -10, gary: gary(i), ms: Double(frame)) == false)
        }
    }
}
