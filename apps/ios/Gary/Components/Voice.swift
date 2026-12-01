import AVFoundation
import GaryKit
import Speech
import SwiftUI

/// Voice in: tap the mic, talk, and the words appear in the composer as you speak. Tap again to
/// stop. Nothing is sent until you press Send. The language is Settings > Voice (Automatic is
/// the phone's own); a long press on the mic switches it.
struct VoiceButton: View {
    let chat: ChatModel
    @Environment(AppModel.self) private var app
    @Environment(\.garyMotion) private var motion
    @State private var voice = VoiceInput()
    @State private var before = ""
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
            // CI: the simulator has no microphone; show the state with words in it
            if app.launch.demo == "voice" {
                chat.listening = true
                chat.text = "Remind me on Monday to renew the mailcow certificate"
            }
        }
        .onDisappear { if listening { stop() } }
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
        before = chat.text.trimmingCharacters(in: .whitespaces)
        let prefix = before.isEmpty ? "" : before + " "
        let model = chat
        do {
            try voice.start(
                locale: speechLocale(app.speechLanguage),
                onText: { @Sendable text in
                    Task { @MainActor in model.text = prefix + text }
                },
                onEnd: { @Sendable in
                    Task { @MainActor in model.listening = false }
                })
            chat.listening = true
        } catch {
            chat.problem = "Listening did not start: \(error.localizedDescription)"
        }
    }

    private func stop() {
        voice.stop()
        chat.listening = false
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

/// The microphone and the Speech framework. Not tied to the main actor: the audio engine calls
/// its tap on its own thread, and recognition answers on another.
final class VoiceInput: @unchecked Sendable {
    private let engine = AVAudioEngine()
    private let lock = NSLock()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?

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

    /// Whether `id` ("" for the phone's language) can be recognised on the iPhone itself.
    static func onDevice(_ id: String) -> Bool {
        SFSpeechRecognizer(locale: speechLocale(id))?.supportsOnDeviceRecognition ?? false
    }

    /// Start listening in `locale`.
    func start(
        locale: Locale, onText: @escaping @Sendable (String) -> Void, onEnd: @escaping @Sendable () -> Void
    ) throws {
        stop()
        guard let recognizer = SFSpeechRecognizer(locale: locale) else {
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
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.record, mode: .measurement, options: .duckOthers)
        try session.setActive(true, options: .notifyOthersOnDeactivation)

        let request = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true
        // Apple's servers recognise Norwegian far better than the on-device model, so never
        // force on-device (it was on whenever the language allowed it, round 2)
        request.requiresOnDeviceRecognition = false
        request.addsPunctuation = true

        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        nonisolated(unsafe) let feed = request
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            feed.append(buffer)
        }
        engine.prepare()
        try engine.start()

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

    func stop() {
        let (request, task) = lock.withLock { () -> (SFSpeechAudioBufferRecognitionRequest?, SFSpeechRecognitionTask?) in
            defer {
                self.request = nil
                self.task = nil
            }
            return (self.request, self.task)
        }
        if engine.isRunning {
            engine.stop()
            engine.inputNode.removeTap(onBus: 0)
        }
        request?.endAudio()
        task?.finish()
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }
}
