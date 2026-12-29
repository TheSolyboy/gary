import Foundation
#if canImport(Accelerate)
import Accelerate
#endif

// Is it speech? Silero VAD (MIT, Copyright (c) 2020-present Silero Team), a small model that
// answers for every 32 ms of sound how sure it is that somebody talks. It runs here, on the phone:
// no sound leaves it for this, and it costs under a thousandth of a core's time a piece. The
// weights are silero-vad 6.3's own file (Gary/Resources/silero_vad_16k.safetensors); the arithmetic
// is written out so the app needs no machine learning library. scripts/voice_sense.py is the same
// in numpy, and GaryTests/SpeechSenseTests.swift holds the two together.
//
// Why: a car's fan, engine and road are uneven from one moment to the next, so a detector that goes
// by the level alone either never notices that he stopped or never hears him over them.

/// The model: one probability for each 512 samples at 16 kHz, remembering what came before.
public final class SpeechSense {
    public static let rate = 16_000.0
    /// Samples a probability is given for (32 ms).
    public static let chunk = 512
    private static let context = 64

    private struct Layer {
        let weight: [Float]
        let bias: [Float]
        let rows: Int
        let columns: Int
    }

    private let stft: Layer
    private let convs: [(layer: Layer, stride: Int)]
    private let input: Layer
    private let hidden: Layer
    private let last: Layer
    private var h = [Float](repeating: 0, count: 128)
    private var c = [Float](repeating: 0, count: 128)
    private var before = [Float](repeating: 0, count: SpeechSense.context)

    /// `weights`: the safetensors file. Nil when it is not the model this is written for.
    public init?(weights: Data) {
        guard let tensors = readTensors(weights) else { return nil }
        func layer(_ weight: String, _ bias: String?, _ rows: Int, _ columns: Int) -> Layer? {
            guard let w = tensors[weight], w.count == rows * columns else { return nil }
            let b = bias.map { tensors[$0] ?? [] } ?? [Float](repeating: 0, count: rows)
            return b.count == rows ? Layer(weight: w, bias: b, rows: rows, columns: columns) : nil
        }
        guard let stft = layer("stft_conv.weight", nil, 258, 256),
            let one = layer("conv1.weight", "conv1.bias", 128, 129 * 3),
            let two = layer("conv2.weight", "conv2.bias", 64, 128 * 3),
            let three = layer("conv3.weight", "conv3.bias", 64, 64 * 3),
            let four = layer("conv4.weight", "conv4.bias", 128, 64 * 3),
            let input = layer("lstm_cell.weight_ih", "lstm_cell.bias_ih", 512, 128),
            let hidden = layer("lstm_cell.weight_hh", "lstm_cell.bias_hh", 512, 128),
            let last = layer("final_conv.weight", "final_conv.bias", 1, 128)
        else { return nil }
        self.stft = stft
        convs = [(one, 1), (two, 2), (three, 2), (four, 1)]
        self.input = input
        self.hidden = hidden
        self.last = last
    }

    /// Forget what was heard.
    public func reset() {
        h = [Float](repeating: 0, count: 128)
        c = [Float](repeating: 0, count: 128)
        before = [Float](repeating: 0, count: SpeechSense.context)
    }

    /// How sure it is that these 512 samples (16 kHz) hold speech, 0 to 1.
    public func feed(_ samples: [Float]) -> Double {
        precondition(samples.count == SpeechSense.chunk)
        var x = before + samples
        before = Array(x.suffix(SpeechSense.context))
        // mirrored at the end
        x += x.dropLast().suffix(SpeechSense.context).reversed()
        // the spectrum of each quarter: [time][bin]
        var frames: [[Float]] = []
        for at in stride(from: 0, through: x.count - 256, by: 128) {
            let parts = times(stft, Array(x[at..<(at + 256)]))
            var bins = [Float](repeating: 0, count: 129)
            for bin in 0..<129 {
                let re = parts[bin]
                let im = parts[129 + bin]
                bins[bin] = (re * re + im * im).squareRoot()
            }
            frames.append(bins)
        }
        for conv in convs { frames = convolve(frames, conv.layer, conv.stride) }
        let fromInput = times(input, frames[0])
        let fromHidden = times(hidden, h)
        for i in 0..<128 {
            func gate(_ n: Int) -> Float { fromInput[n * 128 + i] + fromHidden[n * 128 + i] }
            let kept: Float = sigmoid(gate(1)) * c[i]
            let new: Float = sigmoid(gate(0)) * tanh(gate(2))
            c[i] = kept + new
            h[i] = sigmoid(gate(3)) * tanh(c[i])
        }
        return Double(sigmoid(times(last, h.map { max(0, $0) })[0]))
    }

    /// A convolution three wide with a zero on each side, then relu.
    private func convolve(_ frames: [[Float]], _ layer: Layer, _ stride: Int) -> [[Float]] {
        let channels = layer.columns / 3
        var out: [[Float]] = []
        for at in Swift.stride(from: 0, to: frames.count, by: stride) {
            var patch = [Float](repeating: 0, count: layer.columns)
            for k in 0..<3 {
                let from = at + k - 1
                guard from >= 0, from < frames.count else { continue }
                for channel in 0..<channels { patch[channel * 3 + k] = frames[from][channel] }
            }
            out.append(times(layer, patch).map { max(0, $0) })
        }
        return out
    }

    /// The layer's weights times `x`, and its bias.
    private func times(_ layer: Layer, _ x: [Float]) -> [Float] {
        var out = [Float](repeating: 0, count: layer.rows)
        #if canImport(Accelerate)
        vDSP_mmul(layer.weight, 1, x, 1, &out, 1, vDSP_Length(layer.rows), 1, vDSP_Length(layer.columns))
        for row in 0..<layer.rows { out[row] += layer.bias[row] }
        #else
        for row in 0..<layer.rows { out[row] = dot(layer.weight, row * layer.columns, x, 0, x.count) + layer.bias[row] }
        #endif
        return out
    }
}

private func sigmoid(_ x: Float) -> Float {
    1 / (1 + exp(-x))
}

/// `count` numbers of `a` from `at` times those of `b` from `bAt`, summed.
private func dot(_ a: [Float], _ at: Int, _ b: [Float], _ bAt: Int, _ count: Int) -> Float {
    a.withUnsafeBufferPointer { a in
        b.withUnsafeBufferPointer { b in
            var sum: Float = 0
            #if canImport(Accelerate)
            vDSP_dotpr(a.baseAddress! + at, 1, b.baseAddress! + bAt, 1, &sum, vDSP_Length(count))
            #else
            for i in 0..<count { sum += a[at + i] * b[bAt + i] }
            #endif
            return sum
        }
    }
}

/// The tensors of a safetensors file: eight bytes with the header's length, the header (JSON: each
/// tensor's type and place), then the numbers, little endian. Nil when it is not one, or not of
/// 32-bit floats.
func readTensors(_ data: Data) -> [String: [Float]]? {
    let bytes = [UInt8](data)
    guard bytes.count > 8 else { return nil }
    let length = (0..<8).reduce(UInt64(0)) { $0 | UInt64(bytes[$1]) << (8 * UInt64($1)) }
    guard length < UInt64(bytes.count - 8) else { return nil }
    let start = 8 + Int(length)
    guard let header = try? JSONSerialization.jsonObject(with: Data(bytes[8..<start])) as? [String: Any] else {
        return nil
    }
    var out: [String: [Float]] = [:]
    for (name, value) in header where name != "__metadata__" {
        guard let entry = value as? [String: Any], entry["dtype"] as? String == "F32",
            let place = entry["data_offsets"] as? [Int], place.count == 2,
            place[0] >= 0, place[1] >= place[0], start + place[1] <= bytes.count, (place[1] - place[0]) % 4 == 0
        else { return nil }
        out[name] = bytes.withUnsafeBytes { raw in
            stride(from: start + place[0], to: start + place[1], by: 4).map {
                Float(bitPattern: UInt32(littleEndian: raw.loadUnaligned(fromByteOffset: $0, as: UInt32.self)))
            }
        }
    }
    return out
}

/// Sound at any whole rate as 16 kHz, piece by piece: a windowed sinc, so what is over 8 kHz does
/// not fold down into the voice.
public struct SpeechResampler: Sendable {
    public let rate: Int
    /// Out for each `down` in.
    private let up: Int
    private let down: Int
    private let taps: Int
    /// A row of taps for each place between two samples.
    private let table: [Float]
    /// The samples still needed, and where the next one out is, in steps of 1/`up` of a sample.
    private var held: [Float]
    private var at = 0

    public init(rate: Int) {
        self.rate = rate
        func divisor(_ a: Int, _ b: Int) -> Int { b == 0 ? a : divisor(b, a % b) }
        let target = Int(SpeechSense.rate)
        let common = divisor(target, rate)
        up = target / common
        down = rate / common
        // the share of the input's rate that is kept
        let cut = 0.45 * Double(min(target, rate)) / Double(rate)
        let half = Int((8 / (2 * cut)).rounded(.up))
        taps = 2 * half
        var table = [Float]()
        table.reserveCapacity(up * taps)
        for phase in 0..<up {
            var row: [Double] = []
            for tap in 0..<(2 * half) {
                let x = Double(tap - half + 1) - Double(phase) / Double(up)
                let sinc = x == 0 ? 2 * cut : sin(2 * Double.pi * cut * x) / (Double.pi * x)
                let edge = abs(x) / Double(half)
                row.append(edge >= 1 ? 0 : sinc * (0.5 + 0.5 * cos(Double.pi * edge)))
            }
            let sum = row.reduce(0, +)
            table += row.map { Float($0 / sum) }
        }
        self.table = table
        held = [Float](repeating: 0, count: half - 1)
    }

    public mutating func feed(_ samples: UnsafeBufferPointer<Float>) -> [Float] {
        if up == down { return Array(samples) }
        held.append(contentsOf: samples)
        var out: [Float] = []
        while at / up + taps <= held.count {
            let from = at / up
            out.append(dot(table, (at % up) * taps, held, from, taps))
            at += down
        }
        let done = min(at / up, held.count)
        held.removeFirst(done)
        at -= done * up
        return out
    }
}

/// A piece of what the microphone heard: how loud, how long, and how sure the phone is that it is
/// speech (0 to 1).
public struct VoicePiece: Sendable, Equatable {
    public var db: Double
    public var ms: Double
    public var speech: Double

    public init(db: Double, ms: Double, speech: Double) {
        self.db = db
        self.ms = ms
        self.speech = speech
    }
}

/// The microphone's sound as pieces: written by the audio thread, taken by the main one.
public final class SpeechListener: @unchecked Sendable {
    private let lock = NSLock()
    private let sense: SpeechSense
    private var resampler = SpeechResampler(rate: 48000)
    private var rest: [Float] = []
    private var heard: [VoicePiece] = []
    /// Pieces nobody took (Gary speaks) go after this many: about six seconds.
    private static let most = 200

    public init(_ sense: SpeechSense) {
        self.sense = sense
    }

    public func write(_ samples: UnsafeBufferPointer<Float>, rate: Double) {
        guard rate >= 8000 else { return }
        lock.withLock {
            if resampler.rate != Int(rate) {
                // another microphone (the car's)
                resampler = SpeechResampler(rate: Int(rate))
                rest = []
                sense.reset()
            }
            rest += resampler.feed(samples)
            while rest.count >= SpeechSense.chunk {
                let chunk = Array(rest.prefix(SpeechSense.chunk))
                rest.removeFirst(SpeechSense.chunk)
                heard.append(
                    VoicePiece(
                        db: dbOf(rmsOf(chunk)), ms: 1000 * Double(chunk.count) / SpeechSense.rate,
                        speech: sense.feed(chunk)))
            }
            if heard.count > SpeechListener.most { heard.removeFirst(heard.count - SpeechListener.most) }
        }
    }

    /// The pieces heard since the last time, oldest first.
    public func take() -> [VoicePiece] {
        lock.withLock {
            let out = heard
            heard = []
            return out
        }
    }

    /// Forget what was heard (Gary's own voice, as he stops).
    public func afresh() {
        lock.withLock {
            heard = []
            rest = []
            sense.reset()
        }
    }
}
