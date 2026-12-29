import AVFoundation
import GaryKit
import Observation
import SwiftUI
import UIKit

// Voice mode on the phone: talk with Gary hands free, turn after turn, in the open chat. The loop
// is GaryKit's VoiceDriver (the desktop's lib/voice.ts, tested on its own); this file gives it a
// microphone and a speaker made of AVAudioEngine, and the chat as its host.
//
// The sound: one AVAudioEngine, the audio session in playAndRecord, out of the loudspeaker unless
// headphones are there. Gary's voice is played in full quality (the session's default mode, no
// voice processing; Bluetooth headphones play in A2DP and the iPhone's own microphone listens),
// because nobody is listened to while Gary speaks. Only with "Interrupt by talking" on, when the
// microphone must hear him over Gary, is the call path used: Apple's voice processing on the
// microphone (echo cancellation), the voiceChat mode and a Bluetooth headset's own microphone
// (HFP), which makes Gary sound like a phone call. A change of that switch counts the next time
// voice mode opens (the engine is made anew for it). The silent switch does not mute it: voice
// mode is a conversation he started, like a call. Other apps' music stops while it is open and may
// go on when it closes.
// His words are recorded as AAC (audio/mp4, which gary serve takes), one file a message, starting
// with the moment before its start was noticed (the tap keeps the last `Ending.leadMs` of sound);
// the microphone is heard all the while voice mode listens, also while a message is on its way.
// Gary's are played one clip a sentence on a player node as each clip has arrived (the first
// sentence alone, so it starts while the answer is still being written).
//
// The phone's own rules: the screen stays awake while voice mode is open; a call, Siri or another
// app taking the sound pauses it (and it goes on by itself when iOS says it may); the app going to
// the background pauses it too (no listening in the background: the app has no background audio
// mode, and an open microphone nobody sees is not what he asked for). He goes on with a tap.

/// The sound to draw now, written by voice mode about thirty times a second and read by the
/// visualizer's canvas (which may draw off the main actor).
final class VoiceSoundTap: @unchecked Sendable {
    private let lock = NSLock()
    private var sound = VoiceSound()

    var current: VoiceSound {
        get { lock.withLock { sound } }
        set { lock.withLock { sound = newValue } }
    }
}

/// The model that tells speech from a car's noise (GaryKit's SpeechSense), from the app's own files.
/// Read once; nil when it cannot be, and then the level alone decides.
enum SpeechModelFile {
    static let weights: Data? = Bundle.main.url(forResource: "silero_vad_16k", withExtension: "safetensors")
        .flatMap { try? Data(contentsOf: $0) }

    static func listener() -> SpeechListener? {
        weights.flatMap { SpeechSense(weights: $0) }.map { SpeechListener($0) }
    }
}

/// One recording at a time, written by the microphone's tap on the audio thread, and the last
/// moment of sound kept all the time, so a recording starts with what came just before it. All of
/// it goes to `speech` too, which says what of it is somebody talking.
final class VoiceRecorder: @unchecked Sendable {
    private let lock = NSLock()
    private var file: AVAudioFile?
    private var url: URL?
    private var frames: Int64 = 0
    private var lead = VoiceLead<AVAudioPCMBuffer>(capacity: 0)
    let speech = SpeechModelFile.listener()

    var recording: Bool { lock.withLock { file != nil } }

    /// The microphone's format is known: keep `Ending.leadMs` of it.
    func prepare(format: AVAudioFormat) {
        lock.withLock {
            lead.clear()
            lead.capacity = Int(format.sampleRate * Ending.standard.leadMs / 1000)
        }
    }

    /// Start a new recording in the microphone's format, with the moment before now in it (any
    /// recording before it is thrown away).
    func start(format: AVAudioFormat) {
        drop()
        let target = FileManager.default.temporaryDirectory
            .appendingPathComponent("gary-voice-\(UUID().uuidString).m4a")
        let plain: [String: Any] = [
            AVFormatIDKey: kAudioFormatMPEG4AAC,
            AVSampleRateKey: format.sampleRate,
            AVNumberOfChannelsKey: format.channelCount,
        ]
        func making(_ settings: [String: Any]) -> AVAudioFile? {
            try? AVAudioFile(
                forWriting: target, settings: settings, commonFormat: .pcmFormatFloat32, interleaved: false)
        }
        var made: AVAudioFile?
        if let rate = voiceBitRate(from: format, settings: plain) {
            made = making(
                plain.merging([
                    AVEncoderBitRateKey: rate,
                    AVEncoderBitRateStrategyKey: AVAudioBitRateStrategy_LongTermAverage,
                ]) { $1 })
        }
        made = made ?? making(plain)
        lock.withLock {
            file = made
            url = made == nil ? nil : target
            frames = 0
            guard let made else { return }
            for piece in lead.pieces {
                if (try? made.write(from: piece)) != nil { frames += Int64(piece.frameLength) }
            }
        }
    }

    func write(_ buffer: AVAudioPCMBuffer) {
        if let speech, let channel = buffer.floatChannelData?[0] {
            speech.write(
                UnsafeBufferPointer(start: channel, count: Int(buffer.frameLength)), rate: buffer.format.sampleRate)
        }
        lock.withLock {
            // the tap hands over the same buffer again: the lead keeps a copy
            if lead.capacity > 0, let copy = copyBuffer(buffer) {
                lead.add(copy, frames: Int(buffer.frameLength))
            }
            guard let file else { return }
            do {
                try file.write(from: buffer)
                frames += Int64(buffer.frameLength)
            } catch {
                // a piece that could not be written is left out; the rest is still sent
            }
        }
    }

    /// End the recording and hand it over. Letting go of the file finishes it.
    func finish() -> VoiceRecording? {
        let (done, heard): (URL?, Int64) = lock.withLock {
            let was = (url, frames)
            file = nil
            url = nil
            frames = 0
            return was
        }
        guard let done else { return nil }
        defer { try? FileManager.default.removeItem(at: done) }
        guard heard > 0, let data = try? Data(contentsOf: done), !data.isEmpty else { return nil }
        return VoiceRecording(data: data, type: "audio/mp4")
    }

    /// End the recording and throw it away.
    func drop() {
        let done: URL? = lock.withLock {
            let was = url
            file = nil
            url = nil
            frames = 0
            return was
        }
        if let done { try? FileManager.default.removeItem(at: done) }
    }
}

/// The bits a second a recording gets: as many as the encoder takes for the microphone's format, up
/// to 64 000 (what it gives the iPhone's own). Left to itself it gives the car's microphone (24 kHz) about 31 000, and with a fan
/// behind the voice that costs words.
func voiceBitRate(from format: AVAudioFormat, settings: [String: Any]) -> Int? {
    guard let coded = AVAudioFormat(settings: settings), let encoder = AVAudioConverter(from: format, to: coded) else {
        return nil
    }
    return encoder.applicableEncodeBitRates?.map(\.intValue).filter { $0 <= 64_000 }.max()
}

/// A buffer of the microphone's sound, copied (the tap reuses its own).
func copyBuffer(_ buffer: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
    guard let copy = AVAudioPCMBuffer(pcmFormat: buffer.format, frameCapacity: buffer.frameLength),
        let from = buffer.floatChannelData, let to = copy.floatChannelData
    else { return nil }
    copy.frameLength = buffer.frameLength
    for channel in 0..<Int(buffer.format.channelCount) {
        to[channel].update(from: from[channel], count: Int(buffer.frameLength))
    }
    return copy
}

/// The microphone's tap, made outside the main actor: it runs on the audio thread.
func installVoiceTap(on input: AVAudioInputNode, format: AVAudioFormat, ring: SampleRing, recorder: VoiceRecorder) {
    input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
        guard let channel = buffer.floatChannelData?[0] else { return }
        ring.write(UnsafeBufferPointer(start: channel, count: Int(buffer.frameLength)))
        recorder.write(buffer)
    }
}

/// One clip of Gary's voice (mp3 bytes) as samples in the player's format.
func decodeClip(_ data: Data, to format: AVAudioFormat) throws -> (buffer: AVAudioPCMBuffer, samples: [Float]) {
    let url = FileManager.default.temporaryDirectory.appendingPathComponent("gary-say-\(UUID().uuidString).mp3")
    try data.write(to: url)
    defer { try? FileManager.default.removeItem(at: url) }
    let file = try AVAudioFile(forReading: url)
    let length = AVAudioFrameCount(max(0, file.length))
    guard length > 0, let read = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: length) else {
        throw NSError(domain: "Gary", code: 5, userInfo: [NSLocalizedDescriptionKey: "The audio was empty."])
    }
    try file.read(into: read)
    var buffer = read
    if !read.format.isEqual(format) {
        buffer = try convertClip(read, to: format)
    }
    guard let channel = buffer.floatChannelData?[0] else {
        throw NSError(domain: "Gary", code: 6, userInfo: [NSLocalizedDescriptionKey: "The audio could not be read."])
    }
    let samples = Array(UnsafeBufferPointer(start: channel, count: Int(buffer.frameLength)))
    return (buffer, samples)
}

/// A clip in another sample rate or channel count than the player's, converted.
func convertClip(_ source: AVAudioPCMBuffer, to format: AVAudioFormat) throws -> AVAudioPCMBuffer {
    guard let converter = AVAudioConverter(from: source.format, to: format) else {
        throw NSError(domain: "Gary", code: 7, userInfo: [NSLocalizedDescriptionKey: "The audio could not be converted."])
    }
    let ratio = format.sampleRate / source.format.sampleRate
    let capacity = AVAudioFrameCount((Double(source.frameLength) * ratio).rounded(.up)) + 1024
    guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else {
        throw NSError(domain: "Gary", code: 7, userInfo: [NSLocalizedDescriptionKey: "The audio could not be converted."])
    }
    // the converter asks for its input: the clip once, then the end
    nonisolated(unsafe) var supplied = false
    nonisolated(unsafe) let input = source
    var failure: NSError?
    let status = converter.convert(to: out, error: &failure) { _, state in
        if supplied {
            state.pointee = .endOfStream
            return nil
        }
        supplied = true
        state.pointee = .haveData
        return input
    }
    if let failure { throw failure }
    guard status != .error else {
        throw NSError(domain: "Gary", code: 7, userInfo: [NSLocalizedDescriptionKey: "The audio could not be converted."])
    }
    return out
}

/// The audio engine voice mode runs on: the microphone in, Gary's voice out.
@MainActor
final class VoiceEngine {
    private(set) var engine = AVAudioEngine()
    private(set) var player = AVAudioPlayerNode()
    /// What ElevenLabs sends (mp3_44100_128): every clip is played in this format.
    let playFormat = AVAudioFormat(standardFormatWithSampleRate: 44100, channels: 1)!
    private(set) var running = false
    private var attached = false
    /// The engine has Apple's voice processing on (the call path), nil before it first started.
    private(set) var processing: Bool?
    /// The sound is given back for a while (`rest`), the microphone's tap and the player kept.
    private(set) var resting = false
    /// The microphone's place in the engine, for `wake`, and who must know its new format.
    private var tapped: (ring: SampleRing, recorder: VoiceRecorder)?
    var onFormat: ((AVAudioFormat) -> Void)?
    /// The sound could not be had back when there was something to say.
    var onLost: (() -> Void)?
    /// The car: every start is with a new engine. One that ran before keeps the microphone's format
    /// from then, and a tap in another format than the car's microphone stops the app.
    var afresh = false
    /// How far behind the player Gary is heard, in samples of playFormat (the output's latency),
    /// read each time a clip is given, so a headset that comes or goes counts at once.
    var lag: Double {
        let session = AVAudioSession.sharedInstance()
        return max(0, session.outputLatency + session.ioBufferDuration) * playFormat.sampleRate
    }

    /// Start the session and the engine with the microphone's tap. Answers the microphone's format.
    /// `call`: the call path, for "Interrupt by talking" (echo cancellation, call quality).
    func start(ring: SampleRing, recorder: VoiceRecorder, call: Bool) throws -> AVAudioFormat {
        tapped = (ring, recorder)
        let session = AVAudioSession.sharedInstance()
        if call {
            try session.setCategory(
                .playAndRecord, mode: .voiceChat, options: [.defaultToSpeaker, .allowBluetooth, .allowBluetoothA2DP])
        } else {
            // full quality: Bluetooth headphones play in A2DP (the iPhone's microphone listens)
            try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetoothA2DP])
        }
        try session.setActive(true)
        // voice processing is not switched off and on again on one engine (that can leave the
        // output unpatched): a change makes a new engine
        if afresh || (processing.map { $0 != call } ?? false) { remake() }
        let input = engine.inputNode
        if call {
            // echo cancellation: Gary's voice from the speaker is taken out of what the microphone hears
            try? input.setVoiceProcessingEnabled(true)
        }
        processing = call
        if !attached {
            engine.attach(player)
            attached = true
        }
        engine.connect(player, to: engine.mainMixerNode, format: playFormat)
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else { throw VoiceMicError(.noMic) }
        installVoiceTap(on: input, format: format, ring: ring, recorder: recorder)
        engine.prepare()
        do {
            try engine.start()
        } catch {
            input.removeTap(onBus: 0)
            throw error
        }
        player.play()
        running = true
        resting = false
        return format
    }

    /// Give the sound back to other apps while there is nothing to say or hear (the car, a long
    /// think): the music goes on.
    func rest() {
        guard running, !resting else { return }
        resting = true
        player.stop()
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    /// Take the sound again after `rest`. Throws when another has it (a call).
    func wake() throws {
        guard running, resting, let tapped else { return }
        onFormat?(try start(ring: tapped.ring, recorder: tapped.recorder, call: processing ?? false))
    }

    /// Where the sound goes and comes from now, for the trace (port types, no names).
    func route() -> [String: JSONValue] {
        let session = AVAudioSession.sharedInstance()
        let now = session.currentRoute
        return [
            "out": .string(now.outputs.map(\.portType.rawValue).joined(separator: ",")),
            "in": .string(now.inputs.map(\.portType.rawValue).joined(separator: ",")),
            // what else could listen: the car's microphone or the iPhone's own
            "could": .string((session.availableInputs ?? []).map(\.portType.rawValue).joined(separator: ",")),
            "processing": .bool(processing ?? false),
            "mode": .string(session.mode.rawValue),
            "rate": .number(session.sampleRate),
            "latency_ms": .number(lag / playFormat.sampleRate * 1000),
        ]
    }

    /// Stop everything and give the sound back to other apps.
    func stop() {
        guard running else { return }
        running = false
        resting = false
        player.stop()
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        // voice processing stays on: switching it off and on again can leave the output unpatched
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    /// iOS reset its media services: the old engine is dead, so a new one is made.
    func rebuild() {
        stop()
        remake()
    }

    private func remake() {
        engine = AVAudioEngine()
        player = AVAudioPlayerNode()
        attached = false
        processing = nil
    }

    /// Where the player is, in samples of playFormat since it last started.
    func playerSample() -> Double {
        guard running, let node = player.lastRenderTime, let time = player.playerTime(forNodeTime: node) else {
            return 0
        }
        return Double(time.sampleTime)
    }

    /// Drop what is scheduled and be ready for more.
    func resetPlayer() {
        player.stop()
        // iOS may have stopped the engine itself (a call, a route change): playing then would throw
        if running && engine.isRunning { player.play() }
    }
}

/// The FFT size for a microphone's rate: about 21 ms of sound, as on the desktop (1024 at 48 kHz).
func voiceWindow(_ rate: Double) -> Int {
    rate >= 32000 ? 1024 : 512
}

/// The microphone: its level and spectrum from the newest samples, and recordings.
@MainActor
final class PhoneMic: VoiceMicrophone {
    private let engine: VoiceEngine
    private let ring = SampleRing(capacity: 8192)
    private let recorder = VoiceRecorder()
    /// Set once the engine runs and the microphone's format is known.
    private var format: AVAudioFormat?
    private var window = 1024
    private var reader = SoundReader(sampleRate: 48000)

    private init(engine: VoiceEngine) {
        self.engine = engine
    }

    /// Ask for the microphone (the first time iOS asks him) and open it. `call`: the call path
    /// (Interrupt by talking).
    static func open(_ engine: VoiceEngine, call: Bool) async throws -> PhoneMic {
        guard await AVAudioApplication.requestRecordPermission() else { throw VoiceMicError(.micRefused) }
        let mic = PhoneMic(engine: engine)
        do {
            let format = try engine.start(ring: mic.ring, recorder: mic.recorder, call: call)
            mic.took(format)
            engine.onFormat = { [weak mic] in mic?.took($0) }
        } catch {
            engine.stop()
            // it may have been taken before it failed: the music goes on
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
            throw (error as? VoiceMicError) ?? VoiceMicError(.noMic)
        }
        return mic
    }

    private func took(_ format: AVAudioFormat) {
        recorder.prepare(format: format)
        self.format = format
        window = voiceWindow(format.sampleRate)
        reader = SoundReader(sampleRate: format.sampleRate, size: window)
    }

    func db() -> Double { SoundReader.db(ring.newest(window)) }

    func read() -> VoiceSound { reader.read(ring.newest(window)) }

    func record() {
        guard let format else { return }
        recorder.start(format: format)
    }

    var recording: Bool { recorder.recording }

    func finish() -> VoiceRecording? { recorder.finish() }

    func drop() { recorder.drop() }

    func pieces() -> [VoicePiece]? { recorder.speech?.take() }

    func afresh() { recorder.speech?.afresh() }

    func close() {
        recorder.drop()
        engine.stop()
    }
}

/// Gary's voice: each clip played after the one before, on the engine's player.
@MainActor
final class PhoneSpeaker: VoiceSpeaker {
    private struct Clip {
        var text: String
        var fetch: @Sendable () async throws -> Data
    }

    private let engine: VoiceEngine
    private let events: VoiceSpeakerEvents
    private var queue: [Clip] = []
    private var busy = false
    /// Something was given since the last time everything had been played.
    private var watching = false
    private var given = 0
    private var started = 0
    /// Goes up at every hush: a clip on its way from before is dropped.
    private var round = 0
    private var timeline: ClipTimeline
    private var reader = SoundReader(sampleRate: 44100)

    init(engine: VoiceEngine, events: VoiceSpeakerEvents) {
        self.engine = engine
        self.events = events
        timeline = ClipTimeline(rate: engine.playFormat.sampleRate)
    }

    func say(_ text: String, fetch: @escaping @Sendable () async throws -> Data) {
        given += 1
        watching = true
        // a clip is over when it is heard, not when the player has rendered it
        timeline.lag = engine.lag
        queue.append(Clip(text: text, fetch: fetch))
        if !busy { pump() }
    }

    var pending: Int { given - started }

    /// Something given has not been played to its end (being fetched, scheduled or heard).
    var active: Bool { watching }

    private func pump() {
        busy = true
        let mine = round
        Task { [weak self] in
            while true {
                guard let self, mine == self.round, !self.queue.isEmpty else { break }
                let clip = self.queue.removeFirst()
                do {
                    let data = try await clip.fetch()
                    guard mine == self.round else { return }
                    do {
                        try self.engine.wake()
                    } catch {
                        self.hush()
                        self.engine.onLost?()
                        return
                    }
                    let decoded = try decodeClip(data, to: self.engine.playFormat)
                    // the engine stopped meanwhile: the clip is skipped (it counts as played)
                    guard self.engine.running else { continue }
                    self.engine.player.scheduleBuffer(decoded.buffer, at: nil, options: [], completionHandler: nil)
                    self.timeline.add(text: clip.text, samples: decoded.samples, now: self.engine.playerSample())
                } catch {
                    guard mine == self.round else { return }
                    self.hush()
                    self.events.onFailed(error.localizedDescription)
                    return
                }
            }
            if let self, mine == self.round { self.busy = false }
        }
    }

    func tick() {
        guard watching else { return }
        let now = engine.playerSample()
        let sounding = timeline.sounding(now: now)
        if sounding {
            for text in timeline.begun(now: now) {
                started += 1
                events.onClip(text)
            }
        }
        if !busy && queue.isEmpty && !sounding {
            // what was fetched is all played (a clip too short to be seen playing counts as played)
            started = given
            watching = false
            timeline.clear()
            events.onIdle()
        }
    }

    func sound() -> VoiceSound {
        let now = engine.playerSample()
        guard timeline.sounding(now: now) else { return reader.fade() }
        return reader.read(timeline.window(now: now, count: 1024))
    }

    func db() -> Double {
        let now = engine.playerSample()
        guard timeline.sounding(now: now) else { return -100 }
        return SoundReader.db(timeline.window(now: now, count: 1024))
    }

    func hush() {
        round += 1
        queue = []
        busy = false
        watching = false
        given = 0
        started = 0
        timeline.clear()
        engine.resetPlayer()
    }

    func close() {
        hush()
    }
}

/// The chat voice mode is open in, as the driver's host.
@MainActor
final class ChatVoiceHost: VoiceHost {
    private weak var chat: ChatModel?
    private let client: GaryClient
    /// The Gary has voice's third round (API 29): the language goes with the turn and each clip.
    private let three: Bool
    /// It keeps traces (API 29 and Settings > Voice says so).
    private let traces: Bool

    init(chat: ChatModel, client: GaryClient, api: Int?, settings: VoiceSettings?) {
        self.chat = chat
        self.client = client
        three = hasVoiceThree(api)
        traces = hasVoiceThree(api) && voiceTraceOn(settings)
    }

    func send(_ text: String, language: String) async -> Bool {
        await chat?.sendSpoken(text, language: three ? language : "") ?? false
    }

    func answer(question: String, text: String) async {
        await chat?.reply(question: question, answer: text)
    }

    func interruptTurn() async {
        await chat?.interrupt()
    }

    func transcribe(_ recording: VoiceRecording, trace: String) async throws -> Transcription {
        try await client.transcribe(recording, trace: trace)
    }

    func speech(for text: String, language: String) -> @Sendable () async throws -> Data {
        let client = self.client
        // an older Gary does not take a language with a clip
        let spoken = three ? language : ""
        return { try await client.speak(text, language: spoken) }
    }

    func traceSender() -> VoiceTraceSend? {
        traces ? voiceTraceSender(client) : nil
    }
}

/// Voice mode for the whole app: one at a time, in the chat on screen.
@MainActor
@Observable
final class VoiceModeModel {
    /// The loop's state (or a still one for a screenshot).
    private(set) var state = VoiceState.off
    /// GET /v1/voice as last read: whether voice mode can open.
    var settings: VoiceSettings? = nil
    /// The provider's credits this period, read when voice mode opens (API 26).
    private(set) var usage: VoiceUsage? = nil
    /// Settings > Voice > Visualizer (this iPhone's own choice).
    private(set) var kind: VisualizerKind
    /// Settings > Voice > Interrupt by talking (off by default).
    private(set) var bargeIn: Bool
    /// The sound to draw, for the visualizer.
    let tap = VoiceSoundTap()
    /// The line about a subagent at work, in a screenshot's state (a real one is read from the chat).
    private(set) var helperDemo: String? = nil

    @ObservationIgnored private let engine = VoiceEngine()
    @ObservationIgnored private var driver: VoiceDriver!
    @ObservationIgnored private weak var chat: ChatModel?
    @ObservationIgnored private var ticking: Task<Void, Never>?
    @ObservationIgnored private var observers: [any NSObjectProtocol] = []
    /// The car's conversation, while voice mode is open there (CarPlay). The phone does not open it then.
    @ObservationIgnored private(set) weak var car: CarTalk?
    /// A call or Siri took the sound in the car: it goes on by itself after.
    @ObservationIgnored private var cut = false
    /// A screenshot's state: no microphone, a voice that is not there.
    @ObservationIgnored private var demo = false

    static let visualizerKey = "gary.voice.visualizer"
    static let bargeInKey = "gary.voice.bargeIn"

    /// `mic` and `speaker` stand in for the phone's in tests.
    init(
        mic: (@MainActor () async throws -> any VoiceMicrophone)? = nil,
        speaker: (@MainActor (VoiceSpeakerEvents) -> any VoiceSpeaker)? = nil
    ) {
        kind = VisualizerKind.of(UserDefaults.standard.string(forKey: VoiceModeModel.visualizerKey))
        bargeIn = UserDefaults.standard.bool(forKey: VoiceModeModel.bargeInKey)
        let engine = self.engine
        driver = VoiceDriver(
            // the call path only with "Interrupt by talking" on (kept on the phone, read as it opens)
            openMic: { [weak self] in
                if let mic { return try await mic() }
                // never in the car: nobody has tried talking over Gary there
                let call = self?.car == nil && UserDefaults.standard.bool(forKey: VoiceModeModel.bargeInKey)
                return try await PhoneMic.open(engine, call: call)
            },
            makeSpeaker: { events in 
                if let speaker { return speaker(events) }
                return PhoneSpeaker(engine: engine, events: events)
            })
        driver.onChange = { [weak self] in self?.changed() }
        driver.bargeIn = { [weak self] in self.map { $0.bargeIn && $0.car == nil } ?? false }
        engine.onLost = { [weak self] in self?.soundLost() }
        watchTheSession()
    }

    var on: Bool { state.phase != .off }

    /// Voice mode is open in this chat.
    func isOpen(in chat: ChatModel) -> Bool {
        on && self.chat === chat
    }

    func setKind(_ next: VisualizerKind) {
        kind = next
        UserDefaults.standard.set(next.rawValue, forKey: VoiceModeModel.visualizerKey)
    }

    func setBargeIn(_ on: Bool) {
        bargeIn = on
        UserDefaults.standard.set(on, forKey: VoiceModeModel.bargeInKey)
    }

    /// Read whether voice can be used (at connect, when a chat opens, after Settings > Voice).
    func refresh(_ client: GaryClient?, api: Int?) async {
        guard hasVoiceMode(api), let client else {
            settings = nil
            return
        }
        if let fresh = try? await client.voice() { settings = fresh }
    }

    /// Open voice mode in `chat`, or say in the chat why it cannot.
    func open(in chat: ChatModel, app: AppModel) {
        if car != nil {
            chat.voiceBlocked = VoiceModeModel.inCar
            return
        }
        // not read yet (just connected, or never asked): ask, then open
        if app.config?.voice == nil, settings == nil, hasVoiceMode(app.health?.api), let client = app.client {
            Task {
                await refresh(client, api: app.health?.api)
                if settings != nil {
                    open(in: chat, app: app)
                } else {
                    chat.voiceBlocked = voiceBlocked(nil, api: app.health?.api)
                }
            }
            return
        }
        if let why = voiceBlocked(settings ?? app.config?.voice, api: app.health?.api) {
            chat.voiceBlocked = why
            return
        }
        guard let client = app.client else { return }
        chat.voiceBlocked = nil
        chat.quiffRect = nil
        app.dismissKeyboard()
        self.chat = chat
        demo = false
        driver.manner = .phone
        driver.onAside = nil
        let api = app.health?.api
        driver.open(ChatVoiceHost(chat: chat, client: client, api: api, settings: settings ?? app.config?.voice))
        if (app.health?.api ?? 1) >= voiceUsageAPI {
            Task { self.usage = try? await client.voiceUsage() }
        }
    }

    /// A still voice mode for a screenshot (the simulator has no microphone): `phase` with a
    /// voice that is not there.
    func showDemo(_ phase: VoicePhase, in chat: ChatModel, helper: String? = nil) {
        self.chat = chat
        demo = true
        helperDemo = helper
        var next = VoiceState.off
        next.phase = phase
        next.turnDone = false
        next.heard = "What is in the backup folder?"
        switch phase {
        case .speaking: next.saying = "Three things. Most of it is photos, about 4.1 GB."
        case .waiting: next.note = VoiceNote(kind: .approval, message: VoiceWords.approval)
        case .failed: next.failure = VoiceFailure(kind: .micRefused, message: VoiceWords.micRefused)
        default: break
        }
        state = next
        startTicking()
    }

    func close() {
        demo = false
        helperDemo = nil
        ticking?.cancel()
        ticking = nil
        driver.close()
        state = driver.state
        chat = nil
    }

    // --- the car (Car/CarTalk.swift) ---------------------------------------------------------

    static let inCar = "Gary is talking in the car. End it there to talk here."

    /// Open voice mode in the car, in `chat`. The conversation keeps the driver's place in the
    /// chat over a pause, so an answer that came meanwhile is read out (`fresh`: another chat, or
    /// the first time here).
    func open(car: CarTalk, chat: ChatModel, host: any VoiceHost, fresh: Bool) {
        if on, self.car == nil { close() }
        self.car = car
        self.chat = chat
        demo = false
        cut = false
        engine.afresh = true
        driver.manner = .car
        driver.onAside = { [weak self, weak car] in
            // what still happens in the chat that waits is not told
            self?.chat = nil
            car?.setAside()
        }
        if fresh {
            driver.begin(with: chat.transcript)
        } else {
            // read again while it was paused: the driver sees what came
            driver.follow(chat.transcript)
        }
        driver.open(host)
    }

    /// The conversation in the car goes on in another chat (`host` is the same).
    func move(to chat: ChatModel) {
        self.chat = chat
        driver.begin(with: chat.transcript)
    }

    /// Something in the car's chat waits to be read out.
    var hasNews: Bool { driver.hasNews }

    func say(line: String) { driver.say(line: line) }

    /// Nobody talks in the car, or its screen is away: the microphone and the sound are let go.
    func pause() {
        driver.pause(VoiceWords.paused)
        // another app may have the car's screen, and iOS may suspend this one
        driver.trace.flush()
    }

    /// After a failure in the car: the sound goes, the state stays.
    func letGo() { driver.letGo() }

    /// A long think in the car: the music has the sound until there is something to say.
    func rest() {
        engine.rest()
        note("rest")
    }

    /// Take the sound back for a line of the car's own. False when another has it.
    func wake() -> Bool { (try? engine.wake()) != nil }

    func leaveCar() {
        close()
        car = nil
        driver.onAside = nil
        driver.manner = .phone
    }

    /// There was something to say and the sound could not be had (the car): it is tried again, and
    /// the answer read from its start.
    private func soundLost() {
        note("sound_lost")
        driver.pause(VoiceWords.paused)
        car?.again()
    }

    func interrupt() { driver.interrupt() }
    func sendNow() { driver.sendNow() }
    func hold() { driver.hold() }
    func release() { driver.release() }
    func retry() { driver.retry() }

    /// The chat's transcript changed.
    func follow(_ transcript: Transcript) {
        guard !demo else { return }
        driver.follow(transcript)
        car?.heardNews()
    }

    /// The connection to Gary is gone.
    func lost() { driver.lost() }

    /// The app went to the background: no listening there.
    func pauseForBackground() {
        guard !demo else { return }
        driver.pause(VoiceWords.background)
        // iOS may suspend the app at any moment now: what the trace holds goes at once
        driver.trace.flush()
    }

    // --- inside ------------------------------------------------------------------------------

    private func changed() {
        let before = state.phase
        state = driver.state
        // he is listened to again after a rest: a call may have taken the sound meanwhile
        if voiceHears(state.phase), engine.resting, (try? engine.wake()) == nil {
            driver.pause(VoiceWords.paused)
            car?.again()
            return
        }
        // the sound's route once the microphone is open, for the trace (port types only)
        if before == .opening && state.phase == .listening { driver.trace.add("audio", engine.route()) }
        if driver.on && state.phase != .failed {
            startTicking()
        } else {
            ticking?.cancel()
            ticking = nil
            tap.current = VoiceSound()
        }
        // the screen stays awake while voice mode is open
        UIApplication.shared.isIdleTimerDisabled = driver.on && state.phase != .failed && car == nil
        car?.changed(from: before)
    }

    private func startTicking() {
        guard ticking == nil else { return }
        ticking = Task { [weak self] in
            var t = 0.0
            while !Task.isCancelled {
                guard let self else { return }
                if self.demo {
                    t += 0.03
                    self.tap.current = voiceDemoSound(at: t)
                } else {
                    self.driver.tick()
                    self.tap.current = self.driver.sample()
                }
                try? await Task.sleep(for: .milliseconds(30))
            }
        }
    }

    /// A call, Siri, another app taking the sound, or the headphones pulled out.
    private func watchTheSession() {
        let center = NotificationCenter.default
        observers.append(
            center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) {
                [weak self] note in
                let type = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
                let options = note.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0
                let began = type == AVAudioSession.InterruptionType.began.rawValue
                let resume = options & AVAudioSession.InterruptionOptions.shouldResume.rawValue != 0
                MainActor.assumeIsolated { self?.interrupted(began: began, resume: resume) }
            })
        observers.append(
            center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) {
                [weak self] note in
                let reason = note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt
                let gone = reason == AVAudioSession.RouteChangeReason.oldDeviceUnavailable.rawValue
                // the headphones came out: Gary stops rather than go on out loud
                MainActor.assumeIsolated { self?.routeMoved(reason: reason, gone: gone) }
            })
        observers.append(
            center.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: .main) {
                [weak self] _ in
                MainActor.assumeIsolated {
                    self?.driver.pause(VoiceWords.paused)
                    self?.engine.rebuild()
                }
            })
        // a new route with another format (a Bluetooth headset coming or going) stops the engine:
        // voice mode pauses, and Go on starts it again
        observers.append(
            center.addObserver(forName: .AVAudioEngineConfigurationChange, object: nil, queue: .main) {
                [weak self] _ in
                MainActor.assumeIsolated { self?.engineChanged() }
            })
    }

    private func routeMoved(reason: UInt?, gone: Bool) {
        guard driver.on, !demo else { return }
        if car != nil {
            // the car's sound comes and goes as its apps take turns; when CarPlay itself goes, its
            // screen goes (CarTalk.leave)
            note("route", ["reason": .number(Double(reason ?? 0))].merging(engine.route()) { old, _ in old })
        } else if gone {
            driver.interrupt()
        }
    }

    /// A line in the trace about the car's sound: what happened on a drive can be read on Gary after.
    func note(_ kind: String, _ fields: [String: JSONValue] = [:]) {
        driver.trace.add(kind, fields)
    }

    private func engineChanged() {
        guard driver.on, !demo, engine.running, !engine.resting, !engine.engine.isRunning else { return }
        note("engine_changed", engine.route())
        driver.pause(VoiceWords.paused)
        car?.again()
    }

    private func interrupted(began: Bool, resume: Bool) {
        guard driver.on, !demo else { return }
        note("interruption", ["began": .bool(began), "resume": .bool(resume)])
        if began {
            // in the car a pause of its own is not ended by a call that ends
            cut = state.failure == nil
            driver.pause(VoiceWords.paused)
        } else if resume, state.failure?.kind == .paused {
            if let car {
                if cut { car.talk() }
            } else {
                driver.retry()
            }
        }
    }
}
