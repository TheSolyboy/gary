import AVFoundation
import GaryKit
import Observation
import UIKit

// The conversation in the car (CarPlay): the phone's own voice mode (VoiceModeModel and GaryKit's
// VoiceDriver) in an ordinary chat, with what a car needs around it. The screen is
// Car/CarScene.swift, which only shows `screen` and passes the buttons on; everything here also
// runs in tests, without a car.
//
// Nothing may send the driver to the phone (CarPlay addendum 3.1), so whatever stops the
// conversation is said aloud with the iPhone's own voice (it needs no connection) and leaves one
// button, Talk, on the car's screen. No permission is asked for here, since iOS asks on the phone.
//
// Which chat: the one Home writes to (an orchestrator, or a new chat), kept for the whole drive.
// When a turn there waits for approval, that chat is busy until it is answered. It is left as it
// is, waiting, and the conversation goes on in a fork of it from Gary's last answer.

/// Says a line without Gary: the iPhone's own voice.
@MainActor
protocol CarVoice: AnyObject {
    /// `own`: nothing else holds the sound, so it is taken for the line and given back after.
    func say(_ line: String, own: Bool)
    func hush()
}

/// The car's conversation now: one at a time. CarPlay may hand over a new screen without a word of
/// the old one being gone (seen when the car connects again after CarPlay lost the app's screen).
@MainActor
final class CarSeat {
    static let shared = CarSeat()
    private(set) var talk: CarTalk?

    func take(_ next: CarTalk) {
        talk?.leave()
        talk = next
    }

    /// Its screen is gone. One that says so late does not end the conversation that came after.
    func leave(_ old: CarTalk) {
        old.leave()
        if talk === old { talk = nil }
    }
}

@MainActor
@Observable
final class CarTalk {
    /// What the car's screen shows.
    private(set) var screen = CarScreen.starting

    @ObservationIgnored private let app: AppModel
    @ObservationIgnored private let local: any CarVoice
    /// Whether iOS lets Gary hear, as it is now. Never asks.
    @ObservationIgnored private let mayHear: () -> Bool
    @ObservationIgnored private(set) var chat: ChatModel?
    @ObservationIgnored private var host: CarVoiceHost?
    @ObservationIgnored private var clocks = CarClocks()
    @ObservationIgnored private var ticking: Task<Void, Never>?
    @ObservationIgnored private var opening: Task<Void, Never>?
    /// Which `opening` is the newest: one that was cancelled does not clear another.
    @ObservationIgnored private var round = 0
    /// The chat beside the one that waits, on its way.
    @ObservationIgnored private var moving: Task<Void, Never>?
    /// CarPlay says that Gary is in front (not Maps, not a call).
    @ObservationIgnored private(set) var front = false
    /// CarPlay has put up a screen of Gary's. It can say that he is in front and show nothing: an app
    /// it started again too soon after a crash is refused, and never told (README, CarPlay).
    @ObservationIgnored private var drawn = false
    /// The driver can see Gary: both of these.
    @ObservationIgnored private var shown = false
    /// He ended it: nothing starts by itself until he chooses Talk.
    @ObservationIgnored private var ended = false
    /// Nobody said anything for a while: an answer that comes still speaks.
    @ObservationIgnored private var quiet = false
    /// Since when he records by hand.
    @ObservationIgnored private var byHand: Double?
    /// When it started again by itself lately.
    @ObservationIgnored private var tries: [Date] = []

    private var voice: VoiceModeModel { app.voice }
    /// How loud whoever talks is now, 0...1: his voice while he is heard, Gary's while he speaks.
    var level: Double {
        touring ? voiceDemoLevel(at: ProcessInfo.processInfo.systemUptime) : voice.tap.current.level
    }
    /// Every screen is shown for pictures: no conversation, and a press is only told of.
    private var touring: Bool { app.launch.demo == "car-tour" }
    /// Whether the pictures on the car's screen move (Settings > Appearance > Motion).
    var moves: Bool { app.motion.allows(systemReduced: UIAccessibility.isReduceMotionEnabled) }

    init(app: AppModel, local: (any CarVoice)? = nil, mayHear: (() -> Bool)? = nil) {
        self.app = app
        self.local = local ?? PhoneCarVoice()
        self.mayHear = mayHear ?? { AVAudioApplication.shared.recordPermission == .granted }
    }

    // --- the car's screen ------------------------------------------------------------------------

    /// Gary is in front in the car: he listens as soon as his screen shows, unless he was ended here.
    func appear() {
        front = true
        begin()
    }

    /// CarPlay took a screen of Gary's and shows it. Until then nothing starts: no microphone may be
    /// open behind a car's screen that is empty, with no button to end it.
    func drew() {
        drawn = true
        begin()
    }

    private func begin() {
        guard front, drawn, !shown else { return }
        shown = true
        if touring { return tour() }
        startTicking()
        if !ended { talk() }
    }

    /// Every screen after another with no microphone and no Gary, for pictures (`-garyDemo car-tour`),
    /// or the one the simulator's test asks for, for as long as it asks (`ci/carplay.py`).
    private func tour() {
        opening = Task { [weak self] in
            while !Task.isCancelled {
                if let asked = try? String(contentsOfFile: "/tmp/gary-car-screen", encoding: .utf8) {
                    if let screen = CarScreen(rawValue: asked) { self?.show(screen) }
                    try? await Task.sleep(for: .milliseconds(300))
                    continue
                }
                for screen in CarScreen.allCases {
                    self?.show(screen)
                    try? await Task.sleep(for: .seconds(6))
                    if Task.isCancelled { return }
                }
            }
        }
    }

    /// Another app is on the car's screen, or a call: the microphone and the sound go. A turn goes
    /// on at Gary, and its answer is read out when he is back.
    func disappear() {
        front = false
        guard shown else { return }
        shown = false
        ticking?.cancel()
        ticking = nil
        opening?.cancel()
        opening = nil
        local.hush()
        if voice.car === self, voice.state.failure == nil { voice.pause() }
        show(.paused)
    }

    /// CarPlay is gone.
    func leave() {
        disappear()
        moving?.cancel()
        if voice.car === self { voice.leaveCar() }
        chat?.leave()
        chat = nil
        host = nil
    }

    func press(_ button: CarButton) {
        if touring {
            let told = URL(fileURLWithPath: "/tmp/gary-car-presses")
            let before = (try? String(contentsOf: told, encoding: .utf8)) ?? ""
            try? Data((before + button.rawValue + "\n").utf8).write(to: told)
            return
        }
        switch button {
        case .talk: speak()
        case .done: finish()
        case .end: end()
        }
    }

    /// Talk: with the conversation open he begins now, whatever Gary does, and it goes on until Done
    /// (in noise nobody can hear where he begins and ends); else it opens.
    private func speak() {
        guard voice.car === self, opening == nil, shown, !ended,
            [.listening, .sending, .thinking, .speaking].contains(voice.state.phase)
        else { return talk() }
        // the music may have had the sound during a long think
        guard voice.wake() else { return talk() }
        local.hush()
        voice.hold()
        byHand = voice.state.holding ? ProcessInfo.processInfo.systemUptime : nil
    }

    private func finish() {
        byHand = nil
        if voice.state.holding { voice.release() } else { voice.sendNow() }
    }

    /// Start, or go on. What came since is read out first.
    func talk() {
        ended = false
        quiet = false
        guard shown, opening == nil else { return }
        local.hush()
        show(.starting)
        round += 1
        let mine = round
        opening = Task { [weak self] in
            await self?.open()
            if let self, mine == self.round { self.opening = nil }
        }
    }

    /// Start again by itself in a while.
    private func talk(after seconds: Double) {
        opening?.cancel()
        round += 1
        opening = Task { [weak self] in
            try? await Task.sleep(for: .seconds(seconds))
            guard let self, !Task.isCancelled else { return }
            self.opening = nil
            if self.shown, !self.ended { self.talk() }
        }
    }

    private func end() {
        ended = true
        quiet = false
        opening?.cancel()
        opening = nil
        local.hush()
        if voice.car === self { voice.leaveCar() }
        show(.paused)
    }

    /// Wait for what was started (tests).
    func settled() async {
        await opening?.value
        await moving?.value
    }

    // --- opening ---------------------------------------------------------------------------------

    private func open() async {
        guard mayHear() else { return stop(.noMicrophone) }
        await app.start()
        if app.client == nil { return stop(.notSetUp) }
        guard await app.reach(), let client = app.client else { return stop(.offline) }
        await voice.refresh(client, api: app.health?.api)
        guard let settings = voice.settings else { return stop(hasVoiceMode(app.health?.api) ? .offline : .notSetUp) }
        guard voiceBlocked(settings, api: app.health?.api) == nil else { return stop(.notSetUp) }
        guard !Task.isCancelled, shown, !ended else { return }

        var fresh = false
        if let chat {
            // the car showed something else, or the connection was away: read what came since
            if !chat.isNew { await chat.reload() }
        } else {
            let made = await homeChat()
            fresh = true
            guard !Task.isCancelled, shown, !ended else { return made.leave() }
            chat = made
        }
        guard let chat, !Task.isCancelled, shown, !ended else { return }
        let host = CarVoiceHost(talk: self, client: client, api: app.health?.api, settings: settings)
        self.host = host
        clocks = CarClocks()
        // ended and started again: what was said until he ended it is not read out once more
        voice.open(car: self, chat: chat, host: host, fresh: fresh || voice.car == nil)
    }

    /// The chat Home writes to, or a new one when that cannot be had.
    private func homeChat() async -> ChatModel {
        if let id = try? await app.mainThread() {
            let chat = ChatModel(app: app, route: .session(id))
            await chat.open()
            if chat.session != nil { return chat }
            chat.leave()
        }
        return ChatModel(app: app, route: .new(agent: nil))
    }

    /// It cannot go on: the screen says so in two words, and the line says it aloud, once.
    private func stop(_ why: CarScreen) {
        guard shown, !ended else { return }
        show(why)
        if let line = why.line { local.say(line, own: true) }
    }

    // --- while it is open ------------------------------------------------------------------------

    /// Voice mode's state changed.
    func changed(from before: VoicePhase) {
        guard voice.car === self, shown else { return }
        let state = voice.state
        if state.phase == .speaking { local.hush() }
        let next = CarScreen.of(state)
        // while it opens (`open` may still be reading the chat) the screen is not turned back
        if opening == nil || state.phase != .off { show(next) }
        if state.phase == .failed, before != .failed {
            voice.letGo()
            stop(next)
            if state.failure?.kind == .noMic { again() }
        } else if let note = state.note, state.phase == .listening, before != .listening {
            // what a phone would show in passing
            switch note.kind {
            case .notUnderstood, .hearingFailed: tell(CarWords.notHeard)
            case .speechFailed: tell(CarWords.notRead)
            default: break
            }
        }
    }

    /// Say a line, then listen again: the microphone is not open while the iPhone talks.
    private func tell(_ line: String) {
        voice.pause()
        local.say(line, own: true)
        talk(after: CarTalk.length(of: line))
    }

    /// About how long a line takes to say, in seconds.
    static func length(of line: String) -> Double { 0.8 + Double(line.count) / 14 }

    /// The sound went, or could not be had (the car's sound changes hands as CarPlay starts, a
    /// call): it starts again by itself, a little later each time, and three times in half a minute
    /// at most. Then Talk does.
    func again() {
        guard shown, !ended else { return }
        tries = tries.filter { Date().timeIntervalSince($0) < 30 }
        guard tries.count < CarTalk.waits.count else { return }
        let wait = CarTalk.waits[tries.count]
        tries.append(Date())
        talk(after: wait)
    }

    static let waits = [0.6, 1.5, 4.0]

    /// Voice mode is told of each change in the chat first; then this, for what came while paused.
    func heardNews() {
        guard quiet, shown, !ended, opening == nil, voice.car === self, voice.hasNews else { return }
        talk()
    }

    private func startTicking() {
        guard ticking == nil else { return }
        ticking = Task { [weak self] in
            while !Task.isCancelled {
                self?.tick(at: ProcessInfo.processInfo.systemUptime)
                try? await Task.sleep(for: .milliseconds(400))
            }
        }
    }

    /// The clocks: a pause when nobody talks, the music during a long think, a weak connection.
    func tick(at now: Double) {
        guard voice.car === self, shown, let chat else { return }
        if chat.link == .lost, voice.state.phase == .thinking {
            voice.lost()
            return
        }
        if let since = byHand {
            if !voice.state.holding { byHand = nil } else if now - since > CarClocks.byHand { finish() }
        }
        switch clocks.due(at: now, phase: voice.state.phase, reconnecting: chat.link == .reconnecting) {
        case .pause?:
            quiet = true
            voice.pause()
        case .rest?:
            voice.rest()
        case .weak?:
            if voice.wake() { local.say(CarWords.weak, own: false) }
        case nil:
            break
        }
    }

    private func show(_ next: CarScreen) {
        guard screen != next else { return }
        screen = next
        if voice.car === self { voice.note("car", ["screen": .string(next.rawValue), "shown": .bool(shown)]) }
    }

    // --- an approval that waits --------------------------------------------------------------------

    /// He has been told that a command waits until after the drive. The chat stays as it is, and
    /// the conversation goes on in one beside it.
    func setAside() {
        // the answer's own voice does not work: the line is said by the iPhone
        if voice.state.muted { local.say(CarWords.aside, own: false) }
        move()
    }

    private func move() {
        guard moving == nil, let old = chat else { return }
        moving = Task { [weak self] in
            guard let self else { return }
            let next = await self.beside(old)
            self.moving = nil
            guard self.chat === old else { return next.leave() }
            self.chat = next
            old.leave()
            self.voice.move(to: next)
        }
    }

    /// A fork of the chat from Gary's last answer there (one can be made while a turn runs), or a
    /// new chat when there is none.
    private func beside(_ old: ChatModel) async -> ChatModel {
        if let id = old.id, let client = app.client, let stored = try? await client.session(id, messages: true),
            let at = lastAnswer(stored.messages), let made = try? await client.forkSession(id, message: at)
        {
            app.forget("/v1/sessions")
            let chat = ChatModel(app: app, route: .session(made.id))
            await chat.open()
            if chat.session != nil { return chat }
            chat.leave()
        }
        return ChatModel(app: app, route: .new(agent: old.isMain ? nil : old.agent.id))
    }

    /// His words, sent in the chat that can take them. A turn Gary started by himself is waited
    /// for a moment; one that waits for approval is left, and he is told.
    fileprivate func send(_ text: String, language: String) async -> Bool {
        await moving?.value
        guard let now = chat else { return false }
        for _ in 0..<40 where now.transcript.running && now.transcript.pendingApprovals.isEmpty {
            try? await Task.sleep(for: .milliseconds(250))
        }
        if now.transcript.running {
            let waits = !now.transcript.pendingApprovals.isEmpty
            move()
            await moving?.value
            if waits { voice.say(line: CarWords.aside) }
        }
        guard let chat, let host else { return false }
        let sent = await chat.sendSpoken(text, language: host.three ? language : "", note: CarWords.note)
        if !sent { Task { [weak self] in self?.tell(CarWords.notSent) } }
        return sent
    }
}

/// The car's chat as voice mode's host. The chat may change under it (`CarTalk.move`), and a
/// recording or a clip is tried again when the connection drops for a moment.
@MainActor
final class CarVoiceHost: VoiceHost {
    private weak var talk: CarTalk?
    private let client: GaryClient
    /// The Gary has voice's third round (API 29): the language goes with the turn and each clip.
    let three: Bool
    private let traces: Bool

    init(talk: CarTalk, client: GaryClient, api: Int?, settings: VoiceSettings?) {
        self.talk = talk
        self.client = client
        three = hasVoiceThree(api)
        traces = hasVoiceThree(api) && voiceTraceOn(settings)
    }

    func send(_ text: String, language: String) async -> Bool {
        await talk?.send(text, language: language) ?? false
    }

    func answer(question: String, text: String) async {
        await talk?.chat?.reply(question: question, answer: text)
    }

    func interruptTurn() async {
        await talk?.chat?.interrupt()
    }

    func transcribe(_ recording: VoiceRecording, trace: String) async throws -> Transcription {
        let client = self.client
        return try await CarVoiceHost.again { try await client.transcribe(recording, trace: trace) }
    }

    func speech(for text: String, language: String) -> @Sendable () async throws -> Data {
        let client = self.client
        let spoken = three ? language : ""
        return { try await CarVoiceHost.again { try await client.speak(text, language: spoken) } }
    }

    func traceSender() -> VoiceTraceSend? {
        traces ? voiceTraceSender(client) : nil
    }

    /// Up to three times while Gary cannot be reached (a tunnel, a dead spot).
    nonisolated static func again<T: Sendable>(
        pause: Duration = .seconds(2), _ ask: @Sendable () async throws -> T
    ) async throws -> T {
        for _ in 0..<2 {
            do {
                return try await ask()
            } catch {
                guard ApiError.wrap(error).kind == .down else { throw error }
                try await Task.sleep(for: pause)
            }
        }
        return try await ask()
    }
}

/// The iPhone's own voice, for the lines that must be heard without a connection.
@MainActor
final class PhoneCarVoice: NSObject, CarVoice, AVSpeechSynthesizerDelegate {
    private let synthesizer = AVSpeechSynthesizer()
    private var own = false

    override init() {
        super.init()
        synthesizer.delegate = self
    }

    func say(_ line: String, own: Bool) {
        hush()
        if own {
            let session = AVAudioSession.sharedInstance()
            // a call has the sound: the screen says it alone
            guard (try? session.setCategory(.playback, mode: .voicePrompt, options: [.duckOthers])) != nil,
                (try? session.setActive(true)) != nil
            else { return }
        }
        self.own = own
        let words = AVSpeechUtterance(string: line)
        words.voice = AVSpeechSynthesisVoice(language: "en-US")
        synthesizer.speak(words)
    }

    func hush() {
        if synthesizer.isSpeaking { synthesizer.stopSpeaking(at: .immediate) }
        giveBack()
    }

    private func giveBack() {
        guard own else { return }
        own = false
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        Task { @MainActor in if !self.synthesizer.isSpeaking { self.giveBack() } }
    }
}

#if DEBUG
/// A microphone in a quiet room (`-garyDemo car-silent`).
@MainActor
final class SilentMic: VoiceMicrophone {
    /// Whether it is open, for the test outside (`ci/carplay.py`).
    private func tell(_ state: String) {
        try? Data(state.utf8).write(to: URL(fileURLWithPath: "/tmp/gary-car-microphone"))
    }

    init() { tell("open") }
    let recording = false
    func db() -> Double { -70 }
    func read() -> VoiceSound { .silence }
    func record() {}
    func finish() -> VoiceRecording? { nil }
    func drop() {}
    func close() { tell("closed") }
}
#endif
