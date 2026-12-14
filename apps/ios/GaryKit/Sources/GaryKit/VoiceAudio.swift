import Foundation

// Voice mode's sound, the part that is maths: what the visualizer and end of speech read from the
// microphone and from Gary's playing voice. A port of the desktop's apps/desktop/src/lib/voiceAudio.ts
// (`Listener`, `levelOf`), with the browser's AnalyserNode written out (the Web Audio spec's
// algorithm: a Blackman window, an FFT, smoothing over time, decibels as bytes), so the phone
// reads a voice into the same numbers the desktop does. The app (Components/VoiceMode.swift) feeds
// it samples from AVAudioEngine; nothing here touches audio hardware.

/// 0..1 for a level in dB: -54 dB and below (a quiet room) is 0, -14 dB and above 1.
public func voiceLevelOf(_ db: Double) -> Double {
    max(0, min(1, (db + 54) / 40))
}

/// The voice's range, for the bands (log spaced).
let lowHz = 90.0
let highHz = 7000.0

/// The browser's AnalyserNode as the desktop sets it up: 1024 samples, smoothing 0.55, -90 to
/// -20 dB. `byteFrequencies` gives what getByteFrequencyData gives.
public struct SpectrumAnalyser: Sendable {
    public let size: Int
    public let smoothing: Double
    public let minDb: Double
    public let maxDb: Double
    private let window: [Double]
    private var smoothed: [Double]

    public init(size: Int = 1024, smoothing: Double = 0.55, minDb: Double = -90, maxDb: Double = -20) {
        self.size = size
        self.smoothing = smoothing
        self.minDb = minDb
        self.maxDb = maxDb
        // Blackman, as the spec has it
        let a = 0.16
        let a0 = (1 - a) / 2
        let a1 = 0.5
        let a2 = a / 2
        let n = Double(size)
        window = (0..<size).map { i in
            let x = Double(i) / n
            return a0 - a1 * cos(2 * Double.pi * x) + a2 * cos(4 * Double.pi * x)
        }
        smoothed = [Double](repeating: 0, count: size / 2)
    }

    /// How many frequency bins there are (half the size).
    public var bins: Int { size / 2 }

    /// The magnitudes of the newest `size` samples (fewer are padded with silence in front), smoothed
    /// with the last call's, as bytes: 0 at `minDb` and below, 255 at `maxDb` and above.
    public mutating func byteFrequencies(_ samples: [Float]) -> [UInt8] {
        var re = [Double](repeating: 0, count: size)
        var im = [Double](repeating: 0, count: size)
        let start = max(0, samples.count - size)
        let pad = size - (samples.count - start)
        for i in 0..<(samples.count - start) {
            re[pad + i] = Double(samples[start + i]) * window[pad + i]
        }
        fft(&re, &im)
        var out = [UInt8](repeating: 0, count: bins)
        let scale = 255 / (maxDb - minDb)
        let n = Double(size)
        for k in 0..<bins {
            let magnitude = (re[k] * re[k] + im[k] * im[k]).squareRoot() / n
            smoothed[k] = smoothing * smoothed[k] + (1 - smoothing) * magnitude
            let db = smoothed[k] > 0 ? 20 * log10(smoothed[k]) : -1000
            let byte = (scale * (db - minDb)).rounded(.down)
            out[k] = UInt8(max(0, min(255, byte)))
        }
        return out
    }
}

/// An in-place radix-2 FFT (the size is a power of two).
func fft(_ re: inout [Double], _ im: inout [Double]) {
    let n = re.count
    guard n > 1 else { return }
    // bit reversal
    var j = 0
    for i in 1..<n {
        var bit = n >> 1
        while j & bit != 0 {
            j ^= bit
            bit >>= 1
        }
        j |= bit
        if i < j {
            re.swapAt(i, j)
            im.swapAt(i, j)
        }
    }
    var length = 2
    while length <= n {
        let angle = -2 * Double.pi / Double(length)
        let wr = cos(angle)
        let wi = sin(angle)
        var start = 0
        while start < n {
            var cr = 1.0
            var ci = 0.0
            for k in 0..<(length / 2) {
                let a = start + k
                let b = a + length / 2
                let tr = re[b] * cr - im[b] * ci
                let ti = re[b] * ci + im[b] * cr
                re[b] = re[a] - tr
                im[b] = im[a] - ti
                re[a] += tr
                im[a] += ti
                let next = cr * wr - ci * wi
                ci = cr * wi + ci * wr
                cr = next
            }
            start += length
        }
        length <<= 1
    }
}

/// Reads samples into a VoiceSound, smoothed so it moves like a voice, not like noise (the
/// desktop's Listener). One for the microphone, one for Gary's voice.
public struct SoundReader: Sendable {
    public private(set) var sound = VoiceSound()
    private var analyser: SpectrumAnalyser
    private let edges: [Int]
    /// The loudest band lately, falling slowly: the spectrum is shown against it.
    private var peak = 0.4

    public init(sampleRate: Double, size: Int = 1024) {
        analyser = SpectrumAnalyser(size: size)
        let hzPerBin = sampleRate / Double(size)
        edges = (0...voiceBands).map { i in
            max(1, Int((lowHz * pow(highHz / lowHz, Double(i) / Double(voiceBands)) / hzPerBin).rounded()))
        }
    }

    /// The level of the samples in dB (for end of speech).
    public static func db(_ samples: [Float]) -> Double {
        dbOfRMS(rms(samples))
    }

    /// Update `sound` from the newest samples: the level rises at once and falls over about 150
    /// ms; the spectrum is shaped against its recent loudest band (so a loud voice does not fill
    /// every band), and only shows as far as there is a level (a quiet room draws nothing).
    @discardableResult
    public mutating func read(_ samples: [Float]) -> VoiceSound {
        let level = voiceLevelOf(SoundReader.db(samples))
        sound.instant = level
        sound.level = level > sound.level ? level : sound.level * 0.82 + level * 0.18
        let freq = analyser.byteFrequencies(samples)
        var raw = [Double](repeating: 0, count: voiceBands)
        var loudest = 0.0
        for b in 0..<voiceBands {
            var top = 0
            let to = max(edges[b + 1], edges[b] + 1)
            for i in edges[b]..<to where i < freq.count {
                top = max(top, Int(freq[i]))
            }
            // the bytes span -90..-20 dB; below about -62 dB is the room
            raw[b] = max(0, (Double(top) / 255 - 0.4) / 0.6)
            loudest = max(loudest, raw[b])
        }
        peak = max(loudest, peak * 0.995, 0.25)
        let gate = min(1, sound.level * 2.2)
        for b in 0..<voiceBands {
            let v = min(1, pow(raw[b] / peak, 1.3)) * gate
            sound.bands[b] = v > sound.bands[b] ? v : sound.bands[b] * 0.8 + v * 0.2
        }
        return sound
    }

    /// Nothing new is heard: the sound dies away.
    @discardableResult
    public mutating func fade() -> VoiceSound {
        sound.fade()
        return sound
    }
}

/// The RMS level (0..1) of samples in -1..1.
func rms(_ samples: [Float]) -> Double {
    guard !samples.isEmpty else { return 0 }
    var sum = 0.0
    for s in samples { sum += Double(s) * Double(s) }
    return (sum / Double(samples.count)).squareRoot()
}

/// dB full scale of an RMS level; silence is -100 (the desktop's dbOf).
func dbOfRMS(_ value: Double) -> Double {
    value > 1e-5 ? 20 * log10(value) : -100
}

/// The newest samples heard, written by the audio thread and read once a frame by the main one.
public final class SampleRing: @unchecked Sendable {
    private let lock = NSLock()
    private var buffer: [Float]
    private var at = 0
    private var filled = 0
    /// Samples written since the ring was made or cleared.
    private var written = 0

    public init(capacity: Int = 4096) {
        buffer = [Float](repeating: 0, count: max(1, capacity))
    }

    public func write(_ samples: UnsafeBufferPointer<Float>) {
        lock.withLock {
            for s in samples {
                buffer[at] = s
                at = (at + 1) % buffer.count
            }
            filled = min(buffer.count, filled + samples.count)
            written += samples.count
        }
    }

    public func write(_ samples: [Float]) {
        samples.withUnsafeBufferPointer { write($0) }
    }

    /// The newest `count` samples, oldest first (fewer when fewer were heard).
    public func newest(_ count: Int) -> [Float] {
        lock.withLock {
            let n = min(count, filled)
            var out = [Float](repeating: 0, count: n)
            var from = (at - n + buffer.count) % buffer.count
            for i in 0..<n {
                out[i] = buffer[from]
                from = (from + 1) % buffer.count
            }
            return out
        }
    }

    /// How many samples were written in all (a reader sees whether anything new came).
    public var total: Int { lock.withLock { written } }

    public func clear() {
        lock.withLock {
            at = 0
            filled = 0
            written = 0
            for i in buffer.indices { buffer[i] = 0 }
        }
    }
}

/// Gary's clips one after another on the player's clock (the desktop's Web Audio path): each
/// starts when the one before has ended, or now when nothing plays. Says which clip is heard at a
/// moment (for the captions), when everything has been played, and which samples sound now (for
/// the visualizer).
public struct ClipTimeline: Sendable {
    public struct Clip: Sendable, Equatable {
        public var text: String
        /// On the player's clock, in samples.
        public var start: Double
        public var end: Double
        /// The clip's own samples (one channel), for what sounds now.
        public var samples: [Float]
    }

    public let rate: Double
    public private(set) var clips: [Clip] = []
    /// Clips that have started (their caption was shown).
    public private(set) var started = 0
    /// When the last clip ends, on the player's clock, in samples.
    public private(set) var until = 0.0
    /// How far behind the player's clock the sound is heard, in samples (the output's latency: a
    /// few ms on the loudspeaker, a fifth of a second or more on Bluetooth). A clip begins, sounds
    /// and ends when it is heard, so nobody is listened to while its last word is still coming
    /// out of the headphones.
    public var lag = 0.0

    public init(rate: Double) {
        self.rate = rate
    }

    /// A clip scheduled at `now` (the player's clock): it starts after the one before. Answers its
    /// start.
    @discardableResult
    public mutating func add(text: String, samples: [Float], now: Double) -> Double {
        let start = max(now, until)
        until = start + Double(samples.count)
        clips.append(Clip(text: text, start: start, end: until, samples: samples))
        return start
    }

    /// The texts of the clips that have begun since the last call (at `now`).
    public mutating func begun(now: Double) -> [String] {
        var out: [String] = []
        let heard = now - lag
        // a clip has started when the playing reaches its start (with 50 ms to spare)
        while started < clips.count, clips[started].start <= heard + 0.05 * rate {
            out.append(clips[started].text)
            started += 1
        }
        // clips long over are let go (the last one stays for its samples)
        while clips.count > 1, started > 0, clips[0].end < heard {
            clips.removeFirst()
            started -= 1
        }
        return out
    }

    /// Whether something plays at `now`.
    public func sounding(now: Double) -> Bool {
        now - lag < until
    }

    /// The `count` samples just before `now` (silence where nothing played).
    public func window(now: Double, count: Int) -> [Float] {
        var out = [Float](repeating: 0, count: count)
        let heard = now - lag
        let from = heard - Double(count)
        for clip in clips where clip.end > from && clip.start < heard {
            for i in 0..<count {
                let at = Int((from + Double(i) - clip.start).rounded(.down))
                if at >= 0 && at < clip.samples.count { out[i] = clip.samples[at] }
            }
        }
        return out
    }

    /// Everything stopped (hush).
    public mutating func clear() {
        clips = []
        started = 0
        until = 0
    }
}

/// The last `capacity` frames of the microphone's sound, kept in the pieces they came in (the
/// microphone's tap hands over buffers of a few hundred frames): a recording starts with them, so
/// a message carries the moment before its start was noticed (`Ending.leadMs`).
public struct VoiceLead<Piece> {
    public var capacity: Int
    public private(set) var pieces: [Piece] = []
    private var sizes: [Int] = []
    /// The frames kept now.
    public private(set) var frames = 0

    public init(capacity: Int) {
        self.capacity = capacity
    }

    /// A new piece of `count` frames; the oldest go while the rest still hold `capacity`.
    public mutating func add(_ piece: Piece, frames count: Int) {
        pieces.append(piece)
        sizes.append(count)
        frames += count
        while let oldest = sizes.first, frames - oldest >= capacity {
            frames -= oldest
            sizes.removeFirst()
            pieces.removeFirst()
        }
    }

    public mutating func clear() {
        pieces = []
        sizes = []
        frames = 0
    }
}
