import Foundation

// The wave over the composer while the mic is on (docs/design/STYLE.md, "The pixel layer"):
// columns of pixels that rise with the voice. What is said starts in the middle and travels
// outward, so the wave moves even on one long sound. This is the maths; the app's VoiceWave
// draws it and VoiceMeter feeds it from the microphone.

/// How loud a stretch of sound is, 0 (a quiet room) to 1 (speech close to the phone), from its
/// root mean square (samples between -1 and 1).
public func voiceLevel(rms: Double) -> Double {
    guard rms > 0, rms.isFinite else { return 0 }
    // a quiet room is about -52 dB, speech close to the phone about -15 dB
    let decibels = 20 * log10(rms)
    return max(0, min(1, (decibels + 52) / 37))
}

/// The loudness of the last few seconds, to be read at any moment in them.
public struct VoiceEnvelope: Sendable, Equatable {
    public struct Sample: Sendable, Equatable {
        public var time: Double
        public var level: Double
    }

    public private(set) var samples: [Sample] = []
    /// How many seconds are kept.
    public var keep: Double

    public init(keep: Double = 3) {
        self.keep = keep
    }

    /// A level (0 to 1) heard at `time` (seconds on any clock, later than the one before). The
    /// voice rises at once and falls slowly, like a level meter.
    public mutating func add(_ level: Double, at time: Double) {
        var next = max(0, min(1, level))
        if let last = samples.last {
            guard time > last.time else { return }
            if next < last.level { next = last.level + (next - last.level) * 0.4 }
        }
        samples.append(Sample(time: time, level: next))
        let limit = keep
        if let first = samples.first, time - first.time > limit * 2 {
            samples = samples.filter { time - $0.time <= limit }
        }
    }

    /// The level at `time`: between two samples it runs straight from one to the other; before
    /// the first it is 0, and after the last it dies away in a quarter of a second.
    public func level(at time: Double) -> Double {
        guard let last = samples.last, let first = samples.first else { return 0 }
        if time >= last.time { return last.level * max(0, 1 - (time - last.time) / 0.25) }
        if time <= first.time { return 0 }
        var low = 0
        var high = samples.count - 1
        while high - low > 1 {
            let middle = (low + high) / 2
            if samples[middle].time <= time { low = middle } else { high = middle }
        }
        let a = samples[low]
        let b = samples[high]
        let k = (time - a.time) / (b.time - a.time)
        return a.level + (b.level - a.level) * k
    }

    public mutating func clear() {
        samples = []
    }
}

/// How tall column `column` of `columns` stands at `time`, 0 to 1. `level` gives the voice at a
/// moment (VoiceEnvelope.level). What is said shows in the middle first and reaches the edges
/// just under half a second later; the edges stand lower; and each column sways a little, so a
/// steady sound is not a block. With no voice the row breathes: a low ripple.
public func voiceBar(column: Int, of columns: Int, time: Double, level: (Double) -> Double) -> Double {
    guard columns > 0 else { return 0 }
    let centre = Double(columns - 1) / 2
    let away = centre > 0 ? abs(Double(column) - centre) / centre : 0
    let heard = level(time - away * 0.45)
    let shape = 1 - 0.55 * away * away
    let sway = 0.74 + 0.26 * sin(time * 7.3 + Double(column) * 1.9) * sin(time * 3.1 - Double(column) * 0.7)
    let breath = 0.07 + 0.05 * sin(time * 2.2 - away * 5)
    return max(breath, min(1, heard * shape * sway * 1.15))
}

/// How lit the cell `row` steps from the middle row is, 0 to 1, in a column that stands `height`
/// (0 to 1) of `half` rows tall. The middle row is always lit; a row above it fades in as the
/// column grows past it, a little earlier or later by its dither `threshold`, so the top of the
/// wave is soft.
public func voiceCell(height: Double, row: Int, half: Int, threshold: Double) -> Double {
    guard row > 0 else { return 1 }
    guard half > 0 else { return 0 }
    let k = height * Double(half) - Double(row - 1) - (threshold - 0.5) * 0.5
    if k <= 0 { return 0 }
    if k >= 1 { return 1 }
    return k * k * (3 - 2 * k)
}

/// A voice that is not there, for a picture of the wave (the simulator has no microphone):
/// phrases with breaths between them.
public func voiceDemoLevel(at time: Double) -> Double {
    let phrase = max(0, sin(time * 1.7) * 0.6 + 0.4)
    let syllables = 0.55 + 0.45 * sin(time * 9.7) * sin(time * 4.3 + 1)
    return max(0, min(1, phrase * syllables))
}

/// The speech language to use for `wanted` among the ones the recogniser `supported`s (both
/// written nb-NO or nb_NO): the same one; else the same language in another region, the ones
/// in `speechFirst` before the rest; else nil.
public func speechMatch(_ wanted: String, supported: [String]) -> String? {
    func tidy(_ id: String) -> String { id.replacingOccurrences(of: "_", with: "-") }
    func language(_ id: String) -> String { String(id.prefix { $0 != "-" }).lowercased() }
    let want = tidy(wanted)
    let known = supported.map { tidy($0) }
    if let same = known.first(where: { $0.lowercased() == want.lowercased() }) { return same }
    let wantedLanguage = language(want)
    let sameLanguage = known.filter { language($0) == wantedLanguage }
    if let first = speechFirst.first(where: { sameLanguage.contains($0) }) { return first }
    return sameLanguage.sorted().first
}
