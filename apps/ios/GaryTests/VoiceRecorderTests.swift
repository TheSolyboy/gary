import AVFoundation
import GaryKit
import Testing

@testable import Gary

/// Noise as a microphone's tap hands it over: a second in pieces.
private func second(_ format: AVAudioFormat) -> [AVAudioPCMBuffer] {
    (0..<10).compactMap { _ in
        let frames = AVAudioFrameCount(format.sampleRate / 10)
        guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frames),
            let channel = buffer.floatChannelData?[0]
        else { return nil }
        buffer.frameLength = frames
        for i in 0..<Int(frames) { channel[i] = Float.random(in: -0.1...0.1) }
        return buffer
    }
}

@Suite("Voice mode's recordings")
struct VoiceRecorderTests {
    @Test(arguments: [16000.0, 24000, 44100, 48000])
    func aRecordingKeepsWhatTheMicrophoneHeard(rate: Double) async throws {
        let format = try #require(AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1))
        let recorder = VoiceRecorder()
        recorder.prepare(format: format)
        recorder.start(format: format)
        for _ in 0..<4 { for buffer in second(format) { recorder.write(buffer) } }
        let made = try #require(recorder.finish())
        #expect(made.type == "audio/mp4")
        // and it can be read again
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).m4a")
        try made.data.write(to: url)
        defer { try? FileManager.default.removeItem(at: url) }
        let read = try AVAudioFile(forReading: url)
        #expect(read.fileFormat.sampleRate == rate)
        #expect(abs(Double(read.length) / rate - 4) < 0.2)
        // the sound's own bits, not the file's size (a short file is a third wrapping). The car's
        // microphone is 24 kHz: left to itself the encoder gave it 31 kbit/s
        let track = try #require(try await AVURLAsset(url: url).loadTracks(withMediaType: .audio).first)
        let kbits = Double(try await track.load(.estimatedDataRate)) / 1000
        #expect(kbits > (rate < 20000 ? 40 : 55), "\(rate): \(kbits) kbit/s")
        #expect(kbits < 75, "\(rate): \(kbits) kbit/s")
    }

    @Test func theAppCarriesTheModelAndTheMicrophoneUsesIt() throws {
        let recorder = VoiceRecorder()
        let speech = try #require(recorder.speech)
        let format = try #require(AVAudioFormat(standardFormatWithSampleRate: 24000, channels: 1))
        for buffer in second(format) { recorder.write(buffer) }
        let heard = speech.take()
        #expect(abs(heard.map(\.ms).reduce(0, +) - 1000) < 40)
        #expect(heard.allSatisfy { $0.speech < 0.5 })
    }
}
