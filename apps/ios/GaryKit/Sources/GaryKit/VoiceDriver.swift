import Foundation

// Voice mode: talk with Gary hands free, turn after turn, in the open chat. A port of the
// desktop's apps/desktop/src/lib/voice.ts, with the microphone, the speaker and the chat behind
// small protocols, so the whole loop runs in tests here and the app only supplies the sound
// (Components/VoiceMode.swift) and the chat (ChatModel).
//
// The loop's states are VoiceLoop.swift; this does what they ask. While listening the microphone
// is open and EndOfSpeech says when he has finished; the recording goes to POST
// /v1/voice/transcribe and his words are sent as his message with `voice: true`. While the turn
// streams, Sentences hands out each finished sentence and it is read aloud through POST
// /v1/voice/speak, so speech starts long before the answer is complete. An approval stops
// everything until it is answered on screen; a question is read out and his next words answer it.
//
// Time comes from `tick()`, which the app calls about every 30 ms while voice mode is open (one
// clock for end of speech, talking over Gary and the speaker's progress).

/// A finished recording, as the daemon takes it.
public struct VoiceRecording: Sendable, Equatable {
    public var data: Data
    /// audio/mp4, audio/wav, ...
    public var type: String

    public init(data: Data, type: String) {
        self.data = data
        self.type = type
    }
}

/// Why the microphone could not be opened.
public struct VoiceMicError: Error, Sendable, Equatable {
    public var kind: VoiceFailureKind

    public init(_ kind: VoiceFailureKind) {
        self.kind = kind
    }
}

/// The open microphone. One per voice mode; recordings come and go.
@MainActor
public protocol VoiceMicrophone: AnyObject {
    /// The level now, in dB (for end of speech).
    func db() -> Double
    /// The sound now, for the visualizer.
    func read() -> VoiceSound
    /// Start a new recording (any recording before it is thrown away).
    func record()
    var recording: Bool { get }
    /// End the recording and hand it over (nil when nothing was recorded).
    func finish() async -> VoiceRecording?
    /// End the recording and throw it away.
    func drop()
    func close()
}

/// What the speaker tells voice mode.
public struct VoiceSpeakerEvents {
    /// A clip started playing (its text is what is heard now).
    public var onClip: @MainActor (String) -> Void
    /// Everything queued has been played.
    public var onIdle: @MainActor () -> Void
    /// A clip could not be had or played. The rest of the queue is dropped.
    public var onFailed: @MainActor (String) -> Void

    public init(
        onClip: @escaping @MainActor (String) -> Void, onIdle: @escaping @MainActor () -> Void,
        onFailed: @escaping @MainActor (String) -> Void
    ) {
        self.onClip = onClip
        self.onIdle = onIdle
        self.onFailed = onFailed
    }
}

/// Plays clips one after another: `say` queues a clip and its audio is fetched at once (one fetch
/// at a time, ahead of the playing), played as soon as the one before it has ended.
@MainActor
public protocol VoiceSpeaker: AnyObject {
    func say(_ text: String, fetch: @escaping @Sendable () async throws -> Data)
    /// Clips given that have not started playing yet.
    var pending: Int { get }
    /// Something given has not finished playing (being fetched, waiting or playing).
    var active: Bool { get }
    /// Stop at once: what plays and what is queued.
    func hush()
    func close()
    /// What plays now, for the visualizer.
    func sound() -> VoiceSound
    /// The level of what plays now, in dB (-100 when nothing does).
    func db() -> Double
    /// Once a frame: tell which clip is heard now and when everything has been played.
    func tick()
}

/// What the chat lets voice mode do.
@MainActor
public protocol VoiceHost: AnyObject {
    /// Send his words as his message, spoken (`voice: true`), with the language they were heard in
    /// (a short code, or ""). False when it could not be sent.
    func send(_ text: String, language: String) async -> Bool
    /// Answer a question (clarify) with his words, as a typed answer would be.
    func answer(question: String, text: String) async
    /// Stop the running turn.
    func interruptTurn() async
    /// The recording as text, and the language it was heard in (POST /v1/voice/transcribe).
    func transcribe(_ recording: VoiceRecording) async throws -> Transcription
    /// How to get the audio of `text` (POST /v1/voice/speak), spoken in `language` (a short code,
    /// or "" for the setting's), to run off the main actor.
    func speech(for text: String, language: String) -> @Sendable () async throws -> Data
    /// Where voice mode's trace goes, or nil when this Gary keeps none (API 29, Settings > Voice).
    func traceSender() -> VoiceTraceSend?
}

/// Below this share of the period's characters left, voice mode says so quietly.
public let voiceLowCredits = 0.1

/// A recording with nothing said in it is started again after this long, so it stays small.
let freshMs = 30_000.0

/// Why voice mode cannot open right now, in one line, or nil when it can. A feature that is off
/// says so; it does not hide.
public func voiceBlocked(_ settings: VoiceSettings?, api: Int?) -> String? {
    if (api ?? 1) < voiceAPI { return "Voice mode needs a newer Gary. Update gary serve to use it." }
    guard let settings else { return "Gary has not said yet whether voice is on. Try again in a moment." }
    if !settings.enabled { return "Voice is off. Turn it on in Settings > Voice." }
    if !settings.ready { return "Voice needs an ElevenLabs key. Add it in Settings > Voice." }
    return nil
}

/// The words for a microphone that could not be opened.
public func voiceMicWords(_ kind: VoiceFailureKind) -> String {
    switch kind {
    case .micRefused: VoiceWords.micRefused
    case .noMic: VoiceWords.noMic
    case .paused: VoiceWords.paused
    case .connection: VoiceWords.lost
    case .voice: ""
    }
}

@MainActor
public final class VoiceDriver {
    public private(set) var state = VoiceState.off
    /// Called after every change of `state`.
    public var onChange: (() -> Void)?
    /// Settings > Voice > Interrupt by talking.
    public var bargeIn: () -> Bool = { false }
    /// What the loop does, for its Gary (VoiceTrace.swift).
    public let trace: VoiceTrace

    private let openMic: @MainActor () async throws -> any VoiceMicrophone
    private let makeSpeaker: @MainActor (VoiceSpeakerEvents) -> any VoiceSpeaker
    /// Milliseconds on a steady clock.
    private let now: () -> Double

    private var host: (any VoiceHost)?
    private var mic: (any VoiceMicrophone)?
    private var speaker: (any VoiceSpeaker)?
    private var ending = EndOfSpeech()
    private var talkOver: TalkOver
    /// The microphone's frames are read (listening or hearing).
    private var listeningOn = false
    private var lastFrame: Double?
    /// While Gary speaks, with "interrupt by talking" on: listening for him talking over.
    private var overOn = false
    private var lastOver: Double?
    private var recordingSince = 0.0
    private var heldVoicedMs = 0.0
    // the answer being spoken
    private var sentences = Sentences()
    private var waiting: [String] = []
    private var spokeFirst = false
    private var running = false
    /// His message was sent and its turn has not shown up in the transcript yet.
    private var awaitingTurn = false
    private var approvalSaid = false
    private var asked: Set<String> = []
    /// The language his last words were heard in: the answer is spoken in it.
    private var language = ""
    private var sound = VoiceSound()
    /// Goes up when voice mode is opened or closed: an answer from before is dropped.
    private var generation = 0
    private var opening: Task<Void, Never>?
    private var sending: Task<Void, Never>?

    public init(
        openMic: @escaping @MainActor () async throws -> any VoiceMicrophone,
        makeSpeaker: @escaping @MainActor (VoiceSpeakerEvents) -> any VoiceSpeaker,
        now: @escaping () -> Double = { ProcessInfo.processInfo.systemUptime * 1000 }
    ) {
        self.openMic = openMic
        self.makeSpeaker = makeSpeaker
        self.now = now
        talkOver = TalkOver(floor: ending)
        trace = VoiceTrace(now: now)
    }

    public var on: Bool { state.phase != .off }

    /// Open voice mode for a chat.
    public func open(_ host: any VoiceHost) {
        close()
        self.host = host
        language = ""
        trace.start(host.traceSender())
        trace.add("open", ["barge_in": .bool(bargeIn())])
        dispatch(.open)
        speaker = makeSpeaker(
            VoiceSpeakerEvents(
                onClip: { [weak self] text in
                    self?.trace.add("clip", ["chars": .number(Double(text.count))])
                    self?.dispatch(.say(text))
                    _ = self?.feed()
                },
                onIdle: { [weak self] in
                    self?.trace.add("played")
                    self?.idle()
                },
                // the provider failed mid-answer: the text is on screen, nothing more is said
                onFailed: { [weak self] message in
                    self?.trace.add("clip_failed", ["error": .string(message)])
                    self?.dispatch(.speechFailed(""))
                }))
        let mine = generation
        opening = Task { [weak self] in
            guard let self else { return }
            do {
                let mic = try await self.openMic()
                guard mine == self.generation, self.state.phase == .opening else {
                    mic.close()
                    return
                }
                self.mic = mic
                self.ending = EndOfSpeech()
                self.talkOver = TalkOver(floor: self.ending)
                self.dispatch(.micReady)
            } catch {
                guard mine == self.generation else { return }
                let kind = (error as? VoiceMicError)?.kind ?? .noMic
                self.trace.add(
                    "mic_failed", ["failure": .string(kind.rawValue), "error": .string(String(describing: error))])
                self.dispatch(.micFailed(kind, voiceMicWords(kind)))
            }
        }
    }

    /// Leave voice mode: the microphone closes, speech stops; the chat stays as it is.
    public func close() {
        generation += 1
        listeningOn = false
        overOn = false
        sending?.cancel()
        sending = nil
        mic?.close()
        mic = nil
        speaker?.close()
        speaker = nil
        waiting = []
        if state.phase != .off {
            dispatch(.close)
            trace.add("close")
        }
        trace.stop()
    }

    /// The chat on screen now (a new chat gets its session, another chat opens).
    public func attach(_ host: any VoiceHost) {
        self.host = host
    }

    /// The connection to the daemon is gone.
    public func lost() {
        guard on, state.phase != .failed else { return }
        speaker?.hush()
        waiting = []
        trace.add("lost")
        dispatch(.lost(VoiceWords.lost))
    }

    /// The sound was taken away (a call, Siri, the app going to the background): everything
    /// stops, the microphone is let go, and voice mode waits for him to go on (`retry`).
    public func pause(_ message: String) {
        guard on, state.phase != .failed else { return }
        generation += 1
        speaker?.hush()
        waiting = []
        sending?.cancel()
        sending = nil
        listeningOn = false
        mic?.close()
        mic = nil
        dispatch(.micFailed(.paused, message))
    }

    /// Try again after a failure (or go on after a pause).
    public func retry() {
        if let host { open(host) }
    }

    /// Stop Gary talking at once (and the turn, if it still runs) and listen.
    public func interrupt() {
        let phase = state.phase
        guard phase == .speaking || phase == .thinking else { return }
        trace.add("interrupt", ["running": .bool(running)])
        speaker?.hush()
        waiting = []
        if running, let host {
            Task { await host.interruptTurn() }
        }
        dispatch(.interrupt)
    }

    /// Push to talk: held (a long press on the visualizer).
    public func hold() {
        if state.phase == .speaking || state.phase == .thinking { interrupt() }
        guard voiceListens(state.phase) else { return }
        heldVoicedMs = 0
        if !(mic?.recording ?? false) { startRecording() }
        dispatch(.hold)
    }

    public func release() {
        guard state.holding else { return }
        let enough = heldVoicedMs >= Ending.standard.leastSpeechMs
        dispatch(.release(enough: enough))
        if enough {
            sendRecording()
        } else {
            startRecording()
        }
    }

    /// The sound to draw now: his voice while listening, Gary's while speaking.
    public func sample() -> VoiceSound {
        let phase = state.phase
        if voiceListens(phase), let mic {
            sound = mic.read()
        } else if let speaker, phase == .speaking || phase == .waiting {
            sound = speaker.sound()
        } else {
            sound.fade()
        }
        return sound
    }

    /// Once a frame (about every 30 ms): end of speech, talking over Gary, the speaker's progress.
    public func tick() {
        speaker?.tick()
        if listeningOn { frame() }
        if overOn { overFrame() }
    }

    /// What the chat's transcript is now: the answer to speak, approvals, questions, the end.
    public func follow(_ t: Transcript) {
        let phase = state.phase
        let wasRunning = running
        running = t.running
        if phase == .off || phase == .failed || phase == .opening { return }
        // his message is on its way: until its turn shows, the transcript is the one before it
        if awaitingTurn {
            if !t.running { return }
            awaitingTurn = false
            trace.add("turn_started")
            dispatch(.turnStarted)
        } else if !wasRunning && t.running {
            trace.add("turn_started")
            dispatch(.turnStarted)
        }
        // an approval: say what was said before it, then one line, and wait for it on screen
        if t.running && !t.pendingApprovals.isEmpty {
            if state.phase != .waiting {
                // what the model said before the call ("I will hand that to a helper.") plays out
                // and is not cut off; what is yet to be said is not dropped either, the approval
                // line follows it
                if phase == .thinking || phase == .speaking { speakSoFar(t) }
                stopListening()
                dispatch(.approval)
            }
            if !approvalSaid {
                approvalSaid = true
                queue([VoiceWords.approvalLine], always: true)
            }
            return
        }
        if state.phase == .waiting {
            approvalSaid = false
            dispatch(.approved)
        }
        let now = state.phase
        if now == .thinking || now == .speaking {
            speakSoFar(t)
            // a question, with or without choices: read it out, his next words answer it
            if let question = openQuestion(t), !asked.contains(question.id) {
                asked.insert(question.id)
                dispatch(.question(question.id))
                queue([questionLine(question.text, choices: question.choices)], always: true)
            }
        }
        if wasRunning && !t.running {
            // what is still queued or playing is said before he is listened to again
            let speaking = !waiting.isEmpty || (speaker?.active ?? false)
            trace.add("turn_ended", ["speaking": .bool(speaking), "queued": .number(Double(waiting.count))])
            dispatch(.turnEnded(speaking: speaking))
        }
    }

    /// What is new of the answer, said. While the model still writes, a sentence waits for its
    /// end; when a tool call came after the text (a hand-over to a subagent, say) the text is
    /// complete, a last piece without a full stop included, and is said at once, not when the call
    /// is over.
    private func speakSoFar(_ t: Transcript) {
        if state.muted { return }
        let text = answerSoFar(t.items)
        queue(t.running && !textClosed(t.items) ? sentences.push(text) : sentences.end(text))
    }

    /// Wait for what voice mode started in the background (opening the microphone, a recording
    /// on its way): for tests.
    public func settled() async {
        await opening?.value
        await sending?.value
    }

    // --- inside ------------------------------------------------------------------------------

    private func dispatch(_ event: VoiceEvent) {
        let before = state
        let after = voiceStep(before, event)
        if after == before { return }
        state = after
        if after.phase != before.phase {
            var fields: [String: JSONValue] = [
                "from": .string(before.phase.rawValue), "to": .string(after.phase.rawValue),
                "reason": .string(event.name),
            ]
            if let failed = after.failure, failed != before.failure {
                fields["failure"] = .string(failed.kind.rawValue)
                fields["error"] = .string(failed.message)
            }
            trace.add("phase", fields)
        }
        if voiceListens(after.phase) && !voiceListens(before.phase) { startListening() }
        if !voiceListens(after.phase) && voiceListens(before.phase) {
            stopListening(drop: after.phase != .sending)
        }
        if after.phase == .speaking && before.phase != .speaking { watchTalkOver() }
        if after.phase != .speaking { overOn = false }
        if case .heard = event, after.phase == .thinking, before.question == nil {
            // a new message: its answer begins (an answer to a question goes on in the same turn)
            sentences = Sentences()
            waiting = []
            spokeFirst = false
            approvalSaid = false
            awaitingTurn = true
            talkOver.reset()
        }
        onChange?()
    }

    /// Pieces to say, sent to the speaker as requests: the first alone, then what piled up.
    private func queue(_ pieces: [String], always: Bool = false) {
        let words = pieces.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
        guard !words.isEmpty, speaker != nil, host != nil else { return }
        if state.muted && !always { return }
        waiting.append(contentsOf: words)
        dispatch(.say(state.saying.isEmpty ? waiting[0] : state.saying))
        _ = feed()
    }

    /// One request ahead of what plays: what piles up meanwhile goes in the next one, together.
    private func feed() -> Bool {
        guard let speaker, let host, speaker.pending == 0 else { return false }
        guard let chunk = nextChunk(waiting, first: !spokeFirst) else { return false }
        waiting.removeFirst(chunk.used)
        spokeFirst = true
        let language = self.language
        let chars = Double(chunk.text.count)
        trace.add("speak_asked", ["chars": .number(chars), "queued": .number(Double(waiting.count))])
        let fetch = host.speech(for: chunk.text, language: language)
        let trace = self.trace
        speaker.say(chunk.text) {
            let clock = ContinuousClock()
            let began = clock.now
            do {
                let audio = try await fetch()
                let ms = voiceMillis(clock.now - began)
                await trace.add(
                    "speak",
                    ["ms": .number(ms), "chars": .number(chars), "status": .number(200), "language": .string(language)])
                return audio
            } catch {
                let ms = voiceMillis(clock.now - began)
                await trace.add(
                    "speak",
                    ["ms": .number(ms), "chars": .number(chars), "error": .string(ApiError.wrap(error).message)])
                throw error
            }
        }
        return true
    }

    private func idle() {
        if feed() { return }
        dispatch(.said)
    }

    /// "Interrupt by talking": while Gary speaks, his voice over Gary's stops Gary and is heard.
    private func watchTalkOver() {
        guard bargeIn(), mic != nil, !overOn else { return }
        overOn = true
        lastOver = nil
    }

    private func overFrame() {
        guard let mic, let speaker, state.phase == .speaking else { return }
        let t = now()
        let ms = min(200, t - (lastOver ?? t))
        lastOver = t
        guard talkOver.feed(mic: mic.db(), gary: speaker.db(), ms: ms) else { return }
        interrupt()
        // he is talking already: the message has begun
        ending.begin()
        dispatch(.speechStart)
    }

    private func startListening() {
        guard mic != nil else { return }
        speaker?.hush()
        ending.reset()
        startRecording()
        listeningOn = true
        lastFrame = nil
    }

    private func stopListening(drop: Bool = true) {
        listeningOn = false
        if drop { mic?.drop() }
    }

    private func startRecording() {
        mic?.record()
        recordingSince = now()
    }

    private func frame() {
        guard let mic, voiceListens(state.phase) else { return }
        let t = now()
        let ms = min(200, t - (lastFrame ?? t))
        lastFrame = t
        let db = mic.db()
        let tune = Ending.standard
        if state.holding {
            if db > tune.quietestDb && db > ending.floor + tune.overFloorDb - tune.holdDb { heldVoicedMs += ms }
            return
        }
        let heard = ending.feed(db, ms)
        if let heard {
            trace.add("speech_\(heard.rawValue)", ["db": .number(db), "floor": .number(ending.floor)])
        }
        switch heard {
        case .start?:
            dispatch(.speechStart)
        case .drop?:
            dispatch(.speechDropped)
            startRecording()
        case .end?:
            dispatch(.speechEnd)
            sendRecording()
        case nil:
            if state.phase == .listening && t - recordingSince > freshMs { startRecording() }
        }
    }

    /// The recording, as text, sent as his message (or his answer to the question).
    private func sendRecording() {
        guard let mic, let host else { return }
        let mine = generation
        sending = Task { [weak self] in
            let audio = await mic.finish()
            guard let self, mine == self.generation, self.state.phase == .sending else { return }
            guard let audio else {
                self.dispatch(.heard(""))
                return
            }
            let question = self.state.question
            let text: String
            let began = self.now()
            let bytes = JSONValue.number(Double(audio.data.count))
            let type = JSONValue.string(audio.type.split(separator: ";").first.map(String.init) ?? "")
            do {
                let heard = try await host.transcribe(audio)
                text = heard.text
                // the answer is spoken in the language he was heard in (one set in Settings wins
                // on the daemon)
                if !heard.language.isEmpty { self.language = heard.language }
                self.trace.add(
                    "transcribe",
                    [
                        "ms": .number(self.now() - began), "bytes": bytes, "type": type,
                        "chars": .number(Double(text.count)), "language": .string(heard.language),
                    ])
            } catch {
                guard mine == self.generation, self.state.phase == .sending else { return }
                let api = ApiError.wrap(error)
                if api.kind == .aborted { return }
                let status: Int? = api.kind == .down ? nil : (api.status ?? 0)
                self.trace.add(
                    "transcribe",
                    [
                        "ms": .number(self.now() - began), "bytes": bytes, "type": type,
                        "status": status.map { .number(Double($0)) } ?? .null, "error": .string(api.message),
                    ])
                self.dispatch(.hearingFailed(status: status, message: api.message))
                return
            }
            guard mine == self.generation, self.state.phase == .sending else { return }
            let said = speakable(text).isEmpty ? "" : text.trimmingCharacters(in: .whitespacesAndNewlines)
            self.dispatch(.heard(said))
            if said.isEmpty { return }
            let sent = self.now()
            if let question {
                await host.answer(question: question, text: said)
            } else if !(await host.send(said, language: self.language)) {
                self.trace.add("send", ["ok": .bool(false), "ms": .number(self.now() - sent)])
                // it could not be sent (the chat shows why): listen again
                self.awaitingTurn = false
                self.dispatch(.turnEnded(speaking: false))
            } else {
                self.trace.add("send", ["ok": .bool(true), "ms": .number(self.now() - sent)])
            }
        }
    }
}

/// A duration in milliseconds.
func voiceMillis(_ duration: Duration) -> Double {
    let parts = duration.components
    return Double(parts.seconds) * 1000 + Double(parts.attoseconds) / 1e15
}

/// The question (clarify) waiting for his answer in the newest turn, if there is one.
func openQuestion(_ t: Transcript) -> (id: String, text: String, choices: [String])? {
    for item in t.items.reversed() {
        switch item {
        case .user:
            return nil
        case .tools(_, let rows):
            for row in rows.reversed() {
                if let question = row.question, question.state == .pending {
                    return (row.id, question.text, question.choices)
                }
            }
        default:
            continue
        }
    }
    return nil
}
