import Foundation

// When a spoken message has ended, from the microphone's level frame by frame (the desktop's
// lib/voiceEnd.ts; the two must not drift).
//
// Every number that decides it is in `Ending`, the one place to tune it: a pause between words
// or sentences must not end the recording, and the recording must not wait long after the
// person is done. The level is compared with a noise floor that follows the room (it falls at
// once to a quieter level and rises slowly), so a fan or a street does not count as speech.
// A recording with too little speech in it (a cough, a click, a door) is dropped, not sent.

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
    public var floorMaxDb: Double = -28
    /// How fast the floor rises towards a louder room, per second (a share of the gap).
    public var floorRise: Double = 0.35
    /// The first this-many ms after the microphone opens only listen to the room.
    public var warmMs: Double = 300

    public init() {}

    public static let standard = Ending()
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

public final class EndOfSpeech {
    public var floor: Double
    /// Speech has started (a message is being said).
    public private(set) var speaking = false
    /// Milliseconds of speech heard since the start.
    public private(set) var voicedMs: Double = 0
    private var run: Double = 0
    private var quiet: Double = 0
    private var length: Double = 0
    private var warm: Double = 0
    private var warmSum: Double = 0
    private let tune: Ending

    public init(_ tune: Ending = .standard) {
        self.tune = tune
        floor = tune.floorDb
    }

    /// One frame of `ms` milliseconds at `db`. Says when a message starts, ends, or is dropped.
    public func feed(_ db: Double, _ ms: Double) -> EndEvent? {
        let t = tune
        if warm < t.warmMs {
            // the room: the floor is the average of the first frames
            warm += ms
            warmSum += db * ms
            floor = max(t.floorMinDb, min(t.floorMaxDb, warmSum / warm))
            return nil
        }
        let over = speaking ? t.overFloorDb - t.holdDb : t.overFloorDb
        let voiced = db > t.quietestDb && db > floor + over
        if !voiced { follow(db, ms) }
        if !speaking {
            run = voiced ? run + ms : 0
            if run >= t.startMs {
                speaking = true
                voicedMs = run
                quiet = 0
                length = run
                return .start
            }
            return nil
        }
        length += ms
        if voiced {
            voicedMs += ms
            quiet = 0
        } else {
            quiet += ms
        }
        if quiet >= t.endMs || length >= t.longestMs {
            let enough = voicedMs >= t.leastSpeechMs
            reset()
            return enough ? .end : .drop
        }
        return nil
    }

    /// He is already talking (he talked over Gary): a message has started.
    public func begin() {
        speaking = true
        voicedMs = tune.startMs
        run = 0
        quiet = 0
        length = tune.startMs
        warm = tune.warmMs
    }

    /// Whether what was heard so far is enough to send (push to talk ends on release).
    public func enough() -> Bool {
        voicedMs >= tune.leastSpeechMs
    }

    /// Forget the message (the floor is kept: it is the room).
    public func reset() {
        speaking = false
        voicedMs = 0
        run = 0
        quiet = 0
        length = 0
    }

    /// The floor drops to a quieter frame at once and creeps up towards a louder room.
    private func follow(_ db: Double, _ ms: Double) {
        let t = tune
        let level = max(t.floorMinDb, min(t.floorMaxDb, db))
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
