import Foundation

// When a spoken message has ended, from the microphone's level frame by frame (the desktop's
// lib/voiceEnd.ts and the daemon's gary/voice/ending.py; the three must not drift:
// tests/voice_ending_cases.json holds frames and the events all three must give).
//
// Every number that decides it is in `Ending`, the one place to tune it. A frame is speech when
// it is clearly over the room's noise floor. The floor follows the room and is never below the
// quietest level of the last `roomMs`, nor below a level that has held steady for `steadyMs`, so a
// fan, a car or a phone whose gain rose stops counting as speech even while a message goes on.
// Inside a message a frame also counts only when it is within `voiceRangeDb` of his own voice in
// that message, so music or a TV well under his voice does not hold the message open, and a weak
// sound breaks a quiet spell only when it lasts `burstMs`. A message ends after `endMs` with no
// speech. One with too little speech in it (a cough, a click), or whose loudest part was never
// clearly over the room as it is at its end (the room got louder and nobody spoke), is dropped.
//
// The phone also knows whether a frame is speech (SpeechSense.swift). Then that decides instead of
// the floor (`SpeechTune`): a fan, an engine and the road are never speech, however loud or uneven,
// and a voice barely over them is. The desktop has levels only.

public struct Ending: Sendable {
    /// A frame is speech when it is this many dB over the noise floor...
    public var overFloorDb: Double = 13
    /// ...and louder than this at all.
    public var quietestDb: Double = -52
    /// Once speaking, a frame still counts as speech this many dB lower (hysteresis).
    public var holdDb: Double = 5
    /// This much speech in a row starts a message.
    public var startMs: Double = 120
    /// This much quiet after speech ends it. Pauses between sentences are about 0.3 to 0.8 s.
    public var endMs: Double = 1100
    /// A message with less speech than this in all is dropped.
    public var leastSpeechMs: Double = 300
    /// A message ends at this length whatever.
    public var longestMs: Double = 120_000
    /// The floor before anything is heard, and the range it may move in.
    public var floorDb: Double = -60
    public var floorMinDb: Double = -75
    public var floorMaxDb: Double = -22
    /// How fast the floor rises towards a louder room, per second (a share of the gap).
    public var floorRise: Double = 0.35
    /// The first this-many ms after the microphone opens only listen to the room.
    public var warmMs: Double = 300
    /// The floor is never below the quietest level of this long...
    public var roomMs: Double = 2000
    /// ...nor below a level that has held this long within `steadyDb` (a fan, a hum: speech is
    /// never that even).
    public var steadyMs: Double = 1000
    public var steadyDb: Double = 8
    /// In a message, a frame this far under his voice is not his speech (music, a TV).
    public var voiceRangeDb: Double = 18
    /// In a message, a weaker sound breaks a quiet spell only after this much of it in a row.
    public var burstMs: Double = 100
    /// His voice's level rises towards a louder frame this fast, and falls this many dB a second.
    public var voiceRiseMs: Double = 150
    public var voiceFallDb: Double = 3
    /// A message's recording starts this long before its start was noticed.
    public var leadMs: Double = 600

    public init() {}

    public static let standard = Ending()

    /// Every setting by the name the desktop gives it, for the trace and the shared cases.
    public var named: [(String, Double)] {
        [
            ("overFloorDb", overFloorDb), ("quietestDb", quietestDb), ("holdDb", holdDb),
            ("startMs", startMs), ("endMs", endMs), ("leastSpeechMs", leastSpeechMs),
            ("longestMs", longestMs), ("floorDb", floorDb), ("floorMinDb", floorMinDb),
            ("floorMaxDb", floorMaxDb), ("floorRise", floorRise), ("warmMs", warmMs),
            ("roomMs", roomMs), ("steadyMs", steadyMs), ("steadyDb", steadyDb),
            ("voiceRangeDb", voiceRangeDb), ("burstMs", burstMs), ("voiceRiseMs", voiceRiseMs),
            ("voiceFallDb", voiceFallDb), ("leadMs", leadMs),
        ]
    }
}

/// How sure the phone must be that a frame is speech (SpeechSense), 0 to 1.
public struct SpeechTune: Sendable {
    /// A frame is speech when it is this sure...
    public var start: Double = 0.5
    /// ...and inside a message, this sure.
    public var hold: Double = 0.35

    public init() {}

    public static let standard = SpeechTune()
}

/// dB full scale of an RMS level (0..1); silence is -100.
public func dbOf(_ rms: Double) -> Double {
    rms > 1e-5 ? 20 * log10(rms) : -100
}

/// The RMS level (0..1) of samples in -1..1.
public func rmsOf(_ samples: [Float]) -> Double {
    var sum = 0.0
    for sample in samples {
        let value = Double(sample)
        sum += value * value
    }
    return samples.isEmpty ? 0 : (sum / Double(samples.count)).squareRoot()
}

public enum EndEvent: String, Sendable, Equatable {
    case start, end, drop
}

private func clamp(_ value: Double, _ low: Double, _ high: Double) -> Double {
    max(low, min(high, value))
}

public final class EndOfSpeech {
    public var floor: Double
    /// Speech has started (a message is being said).
    public private(set) var speaking = false
    /// Milliseconds of speech heard since the start.
    public private(set) var voicedMs: Double = 0
    /// Milliseconds since the last speech, in a message.
    public private(set) var quietMs: Double = 0
    /// Milliseconds since the start.
    public private(set) var lengthMs: Double = 0
    /// His voice's level in this message (-100 before it is known), and its highest.
    public private(set) var voice: Double = -100
    public private(set) var loudest: Double = -100
    private var run: Double = 0
    private var runTop: Double = -100
    private var burst: Double = 0
    private var warm: Double = 0
    private var warmSum: Double = 0
    /// The last frames, oldest first.
    private var room: [(db: Double, ms: Double)] = []
    private var roomMs: Double = 0
    private let tune: Ending

    public init(_ tune: Ending = .standard) {
        self.tune = tune
        floor = tune.floorDb
    }

    /// One frame of `ms` milliseconds at `db`. Says when a message starts, ends, or is dropped.
    /// `speech`: how sure the phone is that it is speech, where it can tell.
    public func feed(_ db: Double, _ ms: Double, speech: Double? = nil) -> EndEvent? {
        let t = tune
        remember(db, ms)
        if warm < t.warmMs {
            // the room: the floor is the average of the first frames
            warm += ms
            warmSum += db * ms
            floor = clamp(warmSum / warm, t.floorMinDb, t.floorMaxDb)
            // speech is speech from the first moment
            if speech == nil { return nil }
        }
        let over = speaking ? t.overFloorDb - t.holdDb : t.overFloorDb
        var voiced = db > t.quietestDb && db > floor + over
        if let speech { voiced = speech >= (speaking ? SpeechTune.standard.hold : SpeechTune.standard.start) }
        if speaking && db <= voice - t.voiceRangeDb { voiced = false }
        if !voiced { follow(db, ms) }
        // the room as it is now: never below its quietest level of the last roomMs, nor below a
        // level that has held steady for steadyMs
        if let room = span(t.roomMs) {
            floor = max(floor, clamp(room.low, t.floorMinDb, t.floorMaxDb))
        }
        if let steady = span(t.steadyMs), steady.high - steady.low <= t.steadyDb {
            floor = max(floor, clamp(steady.low, t.floorMinDb, t.floorMaxDb))
        }
        if !speaking {
            if voiced {
                run += ms
                runTop = max(runTop, db)
            } else {
                run = 0
                runTop = -100
            }
            if run >= t.startMs {
                speaking = true
                voicedMs = run
                quietMs = 0
                lengthMs = run
                voice = runTop
                loudest = runTop
                burst = run
                return .start
            }
            return nil
        }
        lengthMs += ms
        if voiced {
            voicedMs += ms
            burst += ms
            // his voice breaks a quiet spell at once; a weaker sound (a beat under it, a click)
            // only when it goes on for a moment
            let strong = db > voice - t.voiceRangeDb / 2
            quietMs = strong || burst >= t.burstMs ? 0 : quietMs + ms
            if voice <= -100 {
                voice = db
            } else if db > voice {
                voice += (db - voice) * min(1, ms / t.voiceRiseMs)
            } else {
                voice = max(db, voice - (t.voiceFallDb * ms) / 1000)
            }
            loudest = max(loudest, voice)
        } else {
            burst = 0
            quietMs += ms
        }
        if quietMs >= t.endMs || lengthMs >= t.longestMs {
            let heard = voicedMs >= t.leastSpeechMs
            let clear = speech != nil || loudest > floor + t.overFloorDb - t.holdDb
            reset()
            return heard && clear ? .end : .drop
        }
        return nil
    }

    /// He is already talking (he talked over Gary): a message has started.
    public func begin() {
        speaking = true
        voicedMs = tune.startMs
        quietMs = 0
        lengthMs = tune.startMs
        // learnt from his next frames
        voice = -100
        loudest = -100
        run = 0
        burst = tune.startMs
        warm = tune.warmMs
    }

    /// Something is heard right now that may become a message.
    public var stirring: Bool { speaking || run > 0 }

    /// Whether what was heard so far is enough to send (push to talk ends on release).
    public func enough() -> Bool {
        voicedMs >= tune.leastSpeechMs
    }

    /// Forget the message (the floor is kept: it is the room).
    public func reset() {
        speaking = false
        voicedMs = 0
        quietMs = 0
        lengthMs = 0
        voice = -100
        loudest = -100
        run = 0
        runTop = -100
        burst = 0
    }

    private func remember(_ db: Double, _ ms: Double) {
        room.append((db: db, ms: ms))
        roomMs += ms
        let keep = max(tune.roomMs, tune.steadyMs)
        while room.count > 1 && roomMs - room[0].ms >= keep {
            roomMs -= room.removeFirst().ms
        }
    }

    /// The quietest and loudest of the newest frames that make up `ms`, or nil while fewer than
    /// that were heard.
    private func span(_ ms: Double) -> (low: Double, high: Double)? {
        var low = 100.0
        var high = -200.0
        var seen = 0.0
        for frame in room.reversed() {
            low = min(low, frame.db)
            high = max(high, frame.db)
            seen += frame.ms
            if seen >= ms { return (low: low, high: high) }
        }
        return nil
    }

    /// The floor drops to a quieter frame at once and creeps up towards a louder room.
    private func follow(_ db: Double, _ ms: Double) {
        let t = tune
        let level = clamp(db, t.floorMinDb, t.floorMaxDb)
        if level < floor {
            floor = level
        } else {
            floor += (level - floor) * min(1, (t.floorRise * ms) / 1000)
        }
    }
}

/// Talking over Gary (Settings > Voice, off by default).
public struct TalkOverTune: Sendable {
    /// His voice in the microphone must be this many dB above the echo of Gary's...
    public var overEchoDb: Double = 9
    /// ...for this long in all, within `windowMs`, to stop Gary.
    public var needMs: Double = 320
    public var windowMs: Double = 600
    /// Gary's first this-many ms of each answer only teach how loud his echo is.
    public var learnMs: Double = 900
    /// Gary counts as audible above this level.
    public var audibleDb: Double = -50

    public init() {}

    public static let standard = TalkOverTune()
}

/// Whether someone is talking over Gary, from the microphone's level and the level of what Gary
/// is playing, frame by frame. What comes out of the speakers comes back into the microphone (less
/// with the phone's echo cancellation): the first moments of each answer teach how much louder or
/// quieter that echo is than the playing (`gap`), and only sound clearly above that echo, or
/// speech in his pauses, counts. A steady room does not count either (the same floor as
/// end of speech).
public final class TalkOver {
    /// The mic's level minus the playing's while only the echo is heard (dB), learned.
    public private(set) var gap: Double = -40
    private var learnt: Double = 0
    /// The last frames, oldest first: the ms of speech in each, and its length.
    private var heard: [(voiced: Double, ms: Double)] = []
    private let floor: EndOfSpeech
    private let tune: TalkOverTune

    public init(floor: EndOfSpeech, tune: TalkOverTune = .standard) {
        self.floor = floor
        self.tune = tune
    }

    /// A new answer starts playing: learn its echo again.
    public func reset() {
        learnt = 0
        gap = -40
        heard = []
    }

    /// One frame: true when he is talking over Gary.
    public func feed(mic micDb: Double, gary garyDb: Double, ms: Double) -> Bool {
        let t = tune
        let audible = garyDb > t.audibleDb
        if learnt < t.learnMs {
            // the loudest echo seen while Gary is audible (he is not expected to talk at once)
            if audible {
                gap = max(gap, micDb - garyDb)
                learnt += ms
            }
            return false
        }
        // the room's numbers are end of speech's standard ones, as on the desktop
        let room = floor.floor + Ending.standard.overFloorDb
        let echo = audible ? garyDb + gap + t.overEchoDb : -Double.infinity
        let voiced = micDb > Ending.standard.quietestDb && micDb > room && micDb > echo
        heard.append((voiced: voiced ? ms : 0, ms: ms))
        // keep `windowMs` of frames
        var span: Double = 0
        for frame in heard.reversed() { span += frame.ms }
        while span > t.windowMs && heard.count > 1 {
            span -= heard.removeFirst().ms
        }
        var voicedMs: Double = 0
        for frame in heard { voicedMs += frame.voiced }
        return voicedMs >= t.needMs
    }
}
