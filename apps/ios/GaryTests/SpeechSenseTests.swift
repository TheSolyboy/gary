import Foundation
import GaryKit
import Testing

// Telling speech from a car's noise (GaryKit's SpeechSense.swift). The sounds and numbers come from
// scripts/voice_noise_bench.py: a made voice (piper) in made fan and engine noise 5 dB under it, and
// levels and probabilities of more, real people and a real road among them. Nobody's own recording.

private final class Here {}

private struct Sound: Decodable {
    /// When the sentence is over, in ms.
    let stop: Int
    /// What the model gives for each 512 samples, by silero-vad's own arithmetic in numpy.
    let speech: [Double]
}

private func file(_ name: String, _ type: String) throws -> Data {
    try Data(contentsOf: try #require(Bundle(for: Here.self).url(forResource: name, withExtension: type)))
}

/// The model as the app carries it (the tests run inside the app).
private func sense() throws -> SpeechSense {
    let url = try #require(Bundle.main.url(forResource: "silero_vad_16k", withExtension: "safetensors"))
    return try #require(SpeechSense(weights: Data(contentsOf: url)))
}

/// A 16-bit mono WAV's samples (its header is 44 bytes, as soundfile writes it).
private func samples(_ name: String) throws -> [Float] {
    let bytes = [UInt8](try file(name, "wav").dropFirst(44))
    return stride(from: 0, to: bytes.count - 1, by: 2).map {
        Float(Int16(bitPattern: UInt16(bytes[$0]) | UInt16(bytes[$0 + 1]) << 8)) / 32768
    }
}

private func sounds() throws -> [String: Sound] {
    try JSONDecoder().decode([String: Sound].self, from: try file("sounds", "json"))
}

/// `sound` at three times its rate, in the pieces a microphone's tap comes in.
private func tripled(_ sound: [Float]) -> [Float] {
    sound.indices.flatMap { i -> [Float] in
        let next = i + 1 < sound.count ? sound[i + 1] : sound[i]
        return [sound[i], sound[i] + (next - sound[i]) / 3, sound[i] + 2 * (next - sound[i]) / 3]
    }
}

private func write(_ sound: [Float], to listener: SpeechListener, rate: Double, piece: Int = 1021) {
    for at in stride(from: 0, to: sound.count, by: piece) {
        Array(sound[at..<min(sound.count, at + piece)]).withUnsafeBufferPointer { listener.write($0, rate: rate) }
    }
}

/// The events of what a listener heard, with the ms they came at.
private func events(_ pieces: [VoicePiece]) -> [(EndEvent, Double)] {
    let detector = EndOfSpeech()
    var at = 0.0
    var out: [(EndEvent, Double)] = []
    for piece in pieces {
        at += piece.ms
        if let event = detector.feed(piece.db, piece.ms, speech: piece.speech) { out.append((event, at)) }
    }
    return out
}

@Suite("Speech in a car's noise")
struct SpeechSenseTests {
    @Test func givesTheNumbersOfTheModelItIsAPortOf() throws {
        for (name, sound) in try sounds() {
            let sense = try sense()
            let all = try samples(name)
            #expect(sound.speech.count == all.count / SpeechSense.chunk)
            var worst = 0.0
            for (i, want) in sound.speech.enumerated() {
                let got = sense.feed(Array(all[(i * SpeechSense.chunk)..<((i + 1) * SpeechSense.chunk)]))
                worst = max(worst, abs(got - want))
            }
            #expect(worst < 0.002, "\(name): off by \(worst)")
        }
    }

    @Test func hearsTheSentenceAndThatItIsOverAtAnyMicrophonesRate() throws {
        for (name, sound) in try sounds() {
            let all = try samples(name)
            for (rate, heard) in [(16000.0, all), (48000.0, tripled(all))] {
                let listener = SpeechListener(try sense())
                write(heard, to: listener, rate: rate)
                let got = events(listener.take())
                #expect(got.map(\.0) == [.start, .end], "\(name) at \(rate): \(got)")
                guard got.count == 2 else { continue }
                #expect(got[0].1 > 1400 && got[0].1 < 2000, "\(name) at \(rate) began at \(got[0].1)")
                let after = got[1].1 - Double(sound.stop)
                #expect(after > 900 && after < 1600, "\(name) at \(rate) ended \(after) ms after")
            }
        }
    }

    @Test func takesEachPieceOnceAndKeepsNoneFromBefore() throws {
        let listener = SpeechListener(try sense())
        let all = try samples("fan")
        write(all, to: listener, rate: 16000)
        #expect(listener.take().count == all.count / SpeechSense.chunk)
        #expect(listener.take().isEmpty)
        write(all, to: listener, rate: 16000)
        listener.afresh()
        #expect(listener.take().isEmpty)
        // nobody takes them while Gary talks: they do not pile up
        for _ in 0..<4 { write(all, to: listener, rate: 16000) }
        #expect(listener.take().count == 200)
    }

    @Test func theCarsMicrophoneAfterThePhonesIsHeardAtItsOwnRate() throws {
        let listener = SpeechListener(try sense())
        write([Float](repeating: 0, count: 48000), to: listener, rate: 48000)
        #expect(abs(listener.take().map(\.ms).reduce(0, +) - 1000) < 40)
        write([Float](repeating: 0, count: 24000), to: listener, rate: 24000)
        #expect(abs(listener.take().map(\.ms).reduce(0, +) - 1000) < 40)
    }

    @Test func resamplingKeepsTheVoiceAndNothingFoldsIntoIt() {
        func tone(_ hz: Double, rate: Int) -> Double {
            var resampler = SpeechResampler(rate: rate)
            let sound = (0..<rate).map { Float(sin(2 * Double.pi * hz * Double($0) / Double(rate))) }
            var out: [Float] = []
            for at in stride(from: 0, to: rate, by: 1000) {
                out += Array(sound[at..<min(rate, at + 1000)]).withUnsafeBufferPointer { resampler.feed($0) }
            }
            #expect(abs(out.count - 16000) < 40, "\(rate): \(out.count)")
            return dbOf(rmsOf(Array(out.dropFirst(200).dropLast(200))))
        }
        for rate in [8000, 24000, 44100, 48000] {
            #expect(abs(tone(1000, rate: rate) + 3) < 0.3, "\(rate)")
        }
        for rate in [24000, 44100, 48000] {
            #expect(tone(10500, rate: rate) < -40, "\(rate)")
        }
    }

    @Test func aFileThatIsNotTheModelIsRefused() {
        #expect(SpeechSense(weights: Data()) == nil)
        #expect(SpeechSense(weights: Data([255, 255, 255, 255, 255, 255, 255, 255, 1])) == nil)
        #expect(SpeechSense(weights: Data([2, 0, 0, 0, 0, 0, 0, 0]) + Data("{}".utf8) + Data([0])) == nil)
    }
}

private struct SpeechCases: Decodable {
    struct Case: Decodable {
        let name: String
        let start: Double
        let stop: Double
        let levels: [Double]
        let speech: [Double]
        let events: [[SpeechCaseValue]]
    }

    let frame_ms: Double
    let cases: [Case]
}

private enum SpeechCaseValue: Decodable, Equatable {
    case text(String)
    case number(Double)

    init(from decoder: any Decoder) throws {
        let value = try decoder.singleValueContainer()
        if let number = try? value.decode(Double.self) {
            self = .number(number)
        } else {
            self = .text(try value.decode(String.self))
        }
    }
}

@Suite("The detector, told what is speech (the same events as gary/voice/ending.py)")
struct SpeechCaseTests {
    private func run(_ c: SpeechCases.Case, _ ms: Double, told: Bool) -> [[SpeechCaseValue]] {
        let detector = EndOfSpeech()
        var out: [[SpeechCaseValue]] = []
        for (i, db) in c.levels.enumerated() {
            if let event = detector.feed(db, ms, speech: told ? c.speech[i] : nil) {
                out.append([.text(event.rawValue), .number(Double(i + 1) * ms)])
            }
        }
        return out
    }

    @Test func oneMessageThatEndsSoonAfterHimInEveryNoise() throws {
        let all = try JSONDecoder().decode(SpeechCases.self, from: Data(voiceSpeechCasesJSON.utf8))
        #expect(all.cases.count >= 9)
        var missedByLevel = 0
        for c in all.cases {
            let got = run(c, all.frame_ms, told: true)
            #expect(got == c.events, "\(c.name)")
            #expect(got.count == 2, "\(c.name)")
            if case let .number(end)? = got.last?.last {
                #expect(end > c.stop && end < c.stop + 1700, "\(c.name): ended at \(end), he stopped at \(c.stop)")
            }
            // the level alone, as it was: no message, or one that goes on long after him
            let before = run(c, all.frame_ms, told: false)
            if case let .number(end)? = before.last?.last, before.count == 2, end > c.stop, end < c.stop + 1700 {
                continue
            }
            missedByLevel += 1
        }
        #expect(missedByLevel >= 5)
    }
}
