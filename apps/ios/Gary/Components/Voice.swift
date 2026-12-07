import AVFoundation
import GaryKit
import Speech
import SwiftUI

/// Voice in: tap the mic, talk, and the words appear in the composer as you speak, under a wave
/// of pixels that rises with your voice. Tap again to stop. Nothing is sent until you press
/// Send. The language is Settings > Voice (Automatic is the phone's first language); a long
/// press on the mic switches it.
struct VoiceButton: View {
    let chat: ChatModel
    @Environment(AppModel.self) private var app
    @Environment(\.garyMotion) private var motion
    @State private var voice = VoiceInput()
    @State private var pulse = false

    private var listening: Bool { chat.listening }

    var body: some View {
        Button {
            if chat.listening {
                stop()
            } else {
                Task { await start() }
            }
        } label: {
            Image(systemName: listening ? "waveform" : "mic")
                .font(.system(size: 17, weight: .medium))
                .foregroundStyle(listening ? Palette.orangeLight : Palette.muted)
                .symbolEffect(.variableColor.iterative, isActive: listening && motion)
                .frame(width: 34, height: 38)
                .background {
                    if listening {
                        Circle().fill(Palette.orange.opacity(pulse ? 0.28 : 0.14))
                    }
                }
        }
        .accessibilityLabel(listening ? "Stop listening" : "Speak")
        .accessibilityValue(languageName)
        .accessibilityHint("Touch and hold to change the speech language")
        .accessibilityIdentifier("voice")
        .contextMenu {
            // long press: the quick switch; every language is in Settings > Voice
            Section("Speech language") {
                ForEach(quickChoices) { choice in
                    Button {
                        app.setSpeechLanguage(choice.id)
                    } label: {
                        if choice.id == app.speechLanguage {
                            Label(choice.name, systemImage: "checkmark")
                        } else {
                            Text(choice.name)
                        }
                    }
                }
            }
            Button {
                app.show(.setting(.voice))
            } label: {
                Label("All languages…", systemImage: "globe")
            }
        }
        .disabled(chat.transcript.running)
        .sensoryFeedback(.start, trigger: listening) { _, now in now }
        .sensoryFeedback(.stop, trigger: listening) { _, now in !now }
        .onAppear {
            // CI: the simulator has no microphone; show the state with words and a voice in it
            if app.launch.demo == "voice" {
                chat.meter.demo = true
                chat.listening = true
                chat.text = "Remind me on Monday to renew the mailcow certificate"
            }
        }
        .onDisappear { if listening { stop() } }
        // the message went: the mic goes off with it
        .onChange(of: chat.transcript.running) { _, running in
            if running, listening { stop() }
        }
        .task(id: listening) {
            guard listening, motion else { return }
            while !Task.isCancelled {
                withAnimation(.easeInOut(duration: 0.6)) { pulse.toggle() }
                try? await Task.sleep(for: .milliseconds(600))
            }
        }
    }

    private func start() async {
        guard await VoiceInput.permitted() else {
            chat.problem = "Gary may not use the microphone or speech recognition. Allow both in Settings."
            return
        }
        let typed = chat.text.trimmingCharacters(in: .whitespaces)
        let prefix = typed.isEmpty ? "" : typed + " "
        let model = chat
        let take = chat.beginVoice()
        chat.listening = true
        do {
            try await voice.start(
                locale: speechLocale(app.speechLanguage),
                meter: chat.meter,
                onPreparing: { @Sendable in
                    Task { @MainActor in model.preparingVoice(take) }
                },
                onText: { @Sendable text in
                    Task { @MainActor in model.heard(prefix + text, take: take) }
                },
                onEnd: { @Sendable in
                    Task { @MainActor in model.endVoice(take) }
                })
            chat.voiceNote = nil
        } catch is CancellationError {
            // stopped while the language was being fetched
        } catch {
            chat.endVoice(take)
            chat.problem = "Listening did not start: \(error.localizedDescription)"
        }
    }

    private func stop() {
        voice.stop()
        chat.listening = false
        chat.voiceNote = nil
    }

    /// Automatic, Norwegian Bokmål, English, and the chosen one if it is another.
    private var quickChoices: [SpeechChoice] {
        let all = VoiceInput.choices
        var quick = all.filter { $0.id.isEmpty || speechFirst.contains($0.id) }
        if let chosen = all.first(where: { $0.id == app.speechLanguage }), !quick.contains(chosen) {
            quick.append(chosen)
        }
        return quick
    }

    private var languageName: String {
        VoiceInput.choices.first { $0.id == app.speechLanguage }?.name ?? "Automatic"
    }
}

/// What the microphone hears, as loudness over the last seconds: written by the audio thread,
/// read by the wave over the composer once a frame.
final class VoiceMeter: @unchecked Sendable {
    private let lock = NSLock()
    private var envelope = VoiceEnvelope()
    private var pretend = false

    /// A voice that is not there (the simulator has no microphone), for the picture of the wave.
    var demo: Bool {
        get { lock.withLock { pretend } }
        set { lock.withLock { pretend = newValue } }
    }

    func clear() {
        lock.withLock { envelope.clear() }
    }

    /// Sound from the microphone. It comes in pieces of about a tenth of a second; each is read
    /// as several shorter stretches, so the wave has something to move on between two pieces.
    func add(_ buffer: AVAudioPCMBuffer) {
        guard let channels = buffer.floatChannelData else { return }
        let frames = Int(buffer.frameLength)
        let rate = buffer.format.sampleRate
        guard frames > 0, rate > 0 else { return }
        let samples = channels[0]
        let stretch = max(256, Int(rate / 50))
        let now = Date().timeIntervalSinceReferenceDate
        var heard: [(time: Double, level: Double)] = []
        var start = 0
        while start < frames {
            let end = min(frames, start + stretch)
            var sum: Float = 0
            for index in start..<end { sum += samples[index] * samples[index] }
            let rms = Double((sum / Float(end - start)).squareRoot())
            heard.append((now - Double(frames - end) / rate, voiceLevel(rms: rms)))
            start = end
        }
        lock.withLock {
            for piece in heard { envelope.add(piece.level, at: piece.time) }
        }
    }

    /// How loud it was at `time` (seconds since the reference date), 0 to 1.
    func level(at time: Double) -> Double {
        lock.withLock { pretend ? voiceDemoLevel(at: time) : envelope.level(at: time) }
    }
}

/// How a speech language is recognised on this iPhone.
enum SpeechEngine {
    /// The speech model of iOS 26, on the iPhone itself: the good one.
    case new
    /// The older recogniser, by Apple's servers.
    case old
}

/// The microphone and the Speech framework. Not tied to the main actor: the audio engine calls
/// its tap on its own thread, and recognition answers on another.
///
/// Two recognisers. The one that came with iOS 26 (SpeechAnalyzer with a SpeechTranscriber) is
/// far better, Norwegian included, and runs on the iPhone; it is used whenever the iPhone has it
/// for the language. Its language model is downloaded the first time. Where it is not to be had
/// (an older iPhone, a language it does not know, a download that fails), the older recogniser
/// (SFSpeechRecognizer, by Apple's servers) listens instead.
final class VoiceInput: @unchecked Sendable {
    private let engine = AVAudioEngine()
    private let lock = NSLock()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var analyzer: SpeechAnalyzer?
    private var feed: AsyncStream<AnalyzerInput>.Continuation?
    private var tapped = false
    /// Goes up at every start and stop: a start that was overtaken while it waited gives up.
    private var round = 0

    static func permitted() async -> Bool {
        let speech = await withCheckedContinuation { (done: CheckedContinuation<Bool, Never>) in
            SFSpeechRecognizer.requestAuthorization { status in done.resume(returning: status == .authorized) }
        }
        guard speech else { return false }
        return await AVAudioApplication.requestRecordPermission()
    }

    /// Every language speech recognition knows on this iPhone, Automatic first, then Norwegian
    /// Bokmål and English, then the rest by name.
    static let choices: [SpeechChoice] = speechChoices(
        SFSpeechRecognizer.supportedLocales().map(\.identifier))

    /// How `id` ("" for the phone's language) is recognised on this iPhone.
    static func engine(for id: String) async -> SpeechEngine {
        guard await SpeechTranscriber.isAvailable else { return .old }
        return await SpeechTranscriber.supportedLocale(equivalentTo: speechLocale(id)) == nil ? .old : .new
    }

    /// Start listening in `locale`. `onPreparing` is called if the language has to be fetched
    /// first; `onText` with everything heard so far, again and again; `onEnd` when recognition
    /// is over. Throws CancellationError when `stop` came before it had started.
    func start(
        locale: Locale, meter: VoiceMeter,
        onPreparing: @escaping @Sendable () -> Void,
        onText: @escaping @Sendable (String) -> Void,
        onEnd: @escaping @Sendable () -> Void
    ) async throws {
        stop()
        let mine = lock.withLock { () -> Int in
            round += 1
            return round
        }
        meter.clear()
        if await SpeechTranscriber.isAvailable,
            let known = await SpeechTranscriber.supportedLocale(equivalentTo: locale)
        {
            do {
                try await startNew(
                    locale: known, round: mine, meter: meter, onPreparing: onPreparing, onText: onText, onEnd: onEnd)
                return
            } catch is CancellationError {
                throw CancellationError()
            } catch {
                // the new model is not to be had right now: the older recogniser listens instead
                closeMicrophone()
            }
        }
        guard current(mine) else { throw CancellationError() }
        try startOld(locale: locale, meter: meter, onText: onText, onEnd: onEnd)
    }

    private func current(_ mine: Int) -> Bool {
        lock.withLock { round == mine }
    }

    // --- the recogniser of iOS 26 -------------------------------------------------------------

    private func startNew(
        locale: Locale, round mine: Int, meter: VoiceMeter,
        onPreparing: @escaping @Sendable () -> Void,
        onText: @escaping @Sendable (String) -> Void,
        onEnd: @escaping @Sendable () -> Void
    ) async throws {
        // words as they come (they may still change), then the same stretch once more as final
        let transcriber = SpeechTranscriber(
            locale: locale, transcriptionOptions: [], reportingOptions: [.volatileResults], attributeOptions: [])
        if let install = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) {
            onPreparing()
            try await install.downloadAndInstall()
        }
        guard current(mine) else { throw CancellationError() }
        guard let wanted = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) else {
            throw NSError(
                domain: "Gary", code: 3,
                userInfo: [NSLocalizedDescriptionKey: "Speech recognition has no audio format to listen in."])
        }
        let analyzer = SpeechAnalyzer(modules: [transcriber])
        let (stream, feed) = AsyncStream.makeStream(of: AnalyzerInput.self)
        let results = transcriber.results
        try await analyzer.start(inputSequence: stream)
        guard current(mine) else {
            feed.finish()
            await analyzer.cancelAndFinishNow()
            throw CancellationError()
        }
        do {
            // the microphone's format is not the recogniser's: every piece is converted first
            nonisolated(unsafe) let format = wanted
            try openMicrophone(meter: meter) { microphone in
                guard let converter = AVAudioConverter(from: microphone, to: wanted) else {
                    throw NSError(
                        domain: "Gary", code: 4,
                        userInfo: [NSLocalizedDescriptionKey: "The microphone's sound could not be converted."])
                }
                nonisolated(unsafe) let convert = converter
                let send: @Sendable (AVAudioPCMBuffer) -> Void = { buffer in
                    guard let ready = VoiceInput.converted(buffer, with: convert, to: format) else { return }
                    feed.yield(AnalyzerInput(buffer: ready))
                }
                return send
            }
        } catch {
            feed.finish()
            await analyzer.cancelAndFinishNow()
            throw error
        }
        lock.withLock {
            self.analyzer = analyzer
            self.feed = feed
        }
        Task {
            // what is final stays; what is not yet is replaced by the next guess
            var settled = ""
            do {
                for try await result in results {
                    let words = String(result.text.characters)
                    if result.isFinal {
                        settled += words
                        onText(settled)
                    } else {
                        onText(settled + words)
                    }
                }
            } catch {
                // recognition broke off: what was heard so far stays in the composer
            }
            onEnd()
        }
    }

    /// `buffer` in the recogniser's `format` (another sample rate, most often).
    private static func converted(
        _ buffer: AVAudioPCMBuffer, with converter: AVAudioConverter, to format: AVAudioFormat
    ) -> AVAudioPCMBuffer? {
        let ratio = format.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount((Double(buffer.frameLength) * ratio).rounded(.up)) + 1024
        guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else { return nil }
        // the converter asks for its input: the piece once, then nothing more for now
        nonisolated(unsafe) var supplied = false
        nonisolated(unsafe) let source = buffer
        var failure: NSError?
        let status = converter.convert(to: out, error: &failure) { _, state in
            if supplied {
                state.pointee = .noDataNow
                return nil
            }
            supplied = true
            state.pointee = .haveData
            return source
        }
        guard failure == nil, status != .error, out.frameLength > 0 else { return nil }
        return out
    }

    // --- the older recogniser -----------------------------------------------------------------

    private func startOld(
        locale: Locale, meter: VoiceMeter, onText: @escaping @Sendable (String) -> Void,
        onEnd: @escaping @Sendable () -> Void
    ) throws {
        // the recogniser's own spelling of the language (the phone may say nb, it knows nb-NO)
        let supported = SFSpeechRecognizer.supportedLocales().map(\.identifier)
        let id = speechMatch(locale.identifier, supported: supported) ?? locale.identifier
        guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: id)) else {
            let name = Locale(identifier: "en_US").localizedString(forIdentifier: locale.identifier) ?? locale.identifier
            throw NSError(
                domain: "Gary", code: 2,
                userInfo: [NSLocalizedDescriptionKey: "\(name) is not a speech language on this iPhone. Pick another in Settings > Voice."])
        }
        guard recognizer.isAvailable else {
            throw NSError(
                domain: "Gary", code: 1,
                userInfo: [NSLocalizedDescriptionKey: "Speech recognition is not available right now."])
        }
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true
        // Apple's servers recognise Norwegian far better than the old on-device model, so never
        // force on-device here
        request.requiresOnDeviceRecognition = false
        request.addsPunctuation = true

        nonisolated(unsafe) let into = request
        let send: @Sendable (AVAudioPCMBuffer) -> Void = { buffer in into.append(buffer) }
        try openMicrophone(meter: meter) { _ in send }

        let task = recognizer.recognitionTask(with: request) { [weak self] result, error in
            if let result {
                onText(result.bestTranscription.formattedString)
            }
            if error != nil || result?.isFinal == true {
                self?.stop()
                onEnd()
            }
        }
        lock.withLock {
            self.request = request
            self.task = task
        }
    }

    // --- the microphone -----------------------------------------------------------------------

    /// Turn the microphone on. `sink` gets the microphone's format and gives back where each
    /// piece of sound goes; the meter gets every piece too.
    private func openMicrophone(
        meter: VoiceMeter, sink: (AVAudioFormat) throws -> @Sendable (AVAudioPCMBuffer) -> Void
    ) throws {
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.record, mode: .measurement, options: .duckOthers)
        try session.setActive(true, options: .notifyOthersOnDeactivation)
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        let send = try sink(format)
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            meter.add(buffer)
            send(buffer)
        }
        lock.withLock { tapped = true }
        engine.prepare()
        try engine.start()
    }

    private func closeMicrophone() {
        let had = lock.withLock { () -> Bool in
            let was = tapped
            tapped = false
            return was
        }
        if engine.isRunning { engine.stop() }
        if had { engine.inputNode.removeTap(onBus: 0) }
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    /// What is running, taken out from under the lock so it can be ended outside it.
    private struct Running {
        var request: SFSpeechAudioBufferRecognitionRequest?
        var task: SFSpeechRecognitionTask?
        var analyzer: SpeechAnalyzer?
        var feed: AsyncStream<AnalyzerInput>.Continuation?
    }

    func stop() {
        let running = lock.withLock { () -> Running in
            let now = Running(request: request, task: task, analyzer: analyzer, feed: feed)
            request = nil
            task = nil
            analyzer = nil
            feed = nil
            round += 1
            return now
        }
        closeMicrophone()
        running.request?.endAudio()
        running.task?.finish()
        // no more sound is coming; the recogniser finishes what it has, and the last words arrive
        running.feed?.finish()
        if let analyzer = running.analyzer {
            Task { try? await analyzer.finalizeAndFinishThroughEndOfInput() }
        }
    }
}

/// The wave over the composer while the mic is on: columns of pixels that rise with the voice,
/// outward from the middle (GaryKit's voiceBar). Thirty frames a second; with Motion reduced it
/// is a still row of dots.
struct VoiceWave: View {
    let meter: VoiceMeter
    var cell: CGFloat = 3
    var gap: CGFloat = 1
    /// Rows above the middle row, and as many under it.
    var half = 3

    @Environment(\.garyMotion) private var motion
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        let pitch = cell + gap
        let dot = cell
        let rows = half
        let moving = motion
        let source = meter
        let ramp = voiceRamp
        TimelineView(.animation(minimumInterval: 1.0 / 30, paused: !(motion && scenePhase == .active))) { timeline in
            let now = timeline.date.timeIntervalSinceReferenceDate
            Canvas { context, area in
                let columns = Int((area.width + pitch - dot) / pitch)
                guard columns > 0 else { return }
                let left = (area.width - (CGFloat(columns) * pitch - (pitch - dot))) / 2
                let middle = (area.height - dot) / 2
                for column in 0..<columns {
                    // the microphone's sound comes in pieces of a tenth of a second: read a
                    // little behind, where it has all arrived
                    let height =
                        moving
                        ? voiceBar(column: column, of: columns, time: now, level: { source.level(at: $0 - 0.12) })
                        : 0
                    let x = left + CGFloat(column) * pitch
                    for row in 0...rows {
                        let lit = voiceCell(
                            height: height, row: row, half: rows, threshold: Dither.threshold(column, row))
                        if lit <= 0.03 { continue }
                        let strength = row == 0 ? 0.5 + 0.5 * min(1, height * 3) : lit
                        let colour = ramp[min(ramp.count - 1, row)].opacity(strength)
                        let up = CGRect(x: x, y: middle - CGFloat(row) * pitch, width: dot, height: dot)
                        context.fill(Path(up), with: .color(colour))
                        if row > 0 {
                            let down = CGRect(x: x, y: middle + CGFloat(row) * pitch, width: dot, height: dot)
                            context.fill(Path(down), with: .color(colour))
                        }
                    }
                }
            }
        }
        .frame(height: CGFloat(half * 2 + 1) * (cell + gap) - gap)
        .frame(maxWidth: .infinity)
        .accessibilityHidden(true)
    }
}

/// The wave's colours from its middle row outward: light, then deeper.
private let voiceRamp: [Color] = [
    Palette.orangeLight, Palette.orange, Color(hex: 0xc9701f), Color(hex: 0x8c4214),
]
