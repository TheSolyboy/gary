import Foundation

// Voice mode: talk with Gary hands free, turn after turn, in the open chat. A port of the
// desktop's apps/desktop/src/lib/voice.ts, with the microphone, the speaker and the chat behind
// small protocols, so the whole loop runs in tests here and the app only supplies the sound
// (Components/VoiceMode.swift) and the chat (ChatModel).
//
// The loop's states are VoiceLoop.swift; this does what they ask. While listening the microphone
// is open and EndOfSpeech says when he has started and finished; each message's recording (with
// the moment before its start) goes to POST /v1/voice/transcribe and his words are sent as his
// message with `voice: true`. The microphone is heard while a recording is on its way too: what he
// says meanwhile is recorded and goes with it, one message. While the turn
// streams, Sentences hands out each finished sentence and it is read aloud through POST
// /v1/voice/speak, so speech starts long before the answer is complete. An approval stops
// everything until it is answered on screen; a question is read out and his next words answer it.
//
// Time comes from `tick()`, which the app calls about every 30 ms while voice mode is open (one
// clock for end of speech, talking over Gary and the speaker's progress).
//
// Where the microphone can tell speech from noise (`pieces`, SpeechSense.swift) that says when he
// starts and stops, not the level alone. And when his words come back as half a sentence he is
// given a moment more to think (`VoicePause`) before the message goes.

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
    /// Start a new recording, with the moment before now in it (`Ending.leadMs`; any recording
    /// before it is thrown away).
    func record()
    var recording: Bool { get }
    /// End the recording and hand it over (nil when nothing was recorded). At once: the next
    /// recording may start a moment later.
    func finish() -> VoiceRecording?
    /// End the recording and throw it away.
    func drop()
    func close()
    /// What was heard since the last time, piece by piece, with how sure the phone is that it is
    /// speech. Nil where it cannot tell: then the level decides (`db`).
    func pieces() -> [VoicePiece]?
    /// Forget what was heard until now (Gary's own voice, as he stops).
    func afresh()
}

extension VoiceMicrophone {
    public func pieces() -> [VoicePiece]? { nil }
    public func afresh() {}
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
    /// `trace`: voice mode's trace session, kept with the clip when Gary keeps recordings.
    func transcribe(_ recording: VoiceRecording, trace: String) async throws -> Transcription
    /// How to get the audio of `text` (POST /v1/voice/speak), spoken in `language` (a short code,
    /// or "" for the setting's), to run off the main actor.
    func speech(for text: String, language: String) -> @Sendable () async throws -> Data
    /// Where voice mode's trace goes, or nil when this Gary keeps none (API 29, Settings > Voice).
    func traceSender() -> VoiceTraceSend?
}

/// Below this share of the period's characters left, voice mode says so quietly.
public let voiceLowCredits = 0.1

/// How often the trace gets a line about the microphone: while he talks, and while it waits.
let levelEveryMs = 1000.0
let levelIdleEveryMs = 5000.0

/// A pause to think: a message whose words stop in the middle of a sentence waits a moment more
/// before it goes, and what he says meanwhile goes with it.
public struct VoicePause: Sendable {
    /// How much longer it waits after its words came back.
    public var graceMs: Double = 1000
    /// Fewer words than this without a full stop are an answer ("Ja"), not half a sentence.
    public var leastWords = 4

    public init() {}

    public static let standard = VoicePause()
}

/// A recording he starts and ends by hand is sent when it is this long, whatever was heard in it.
public let voiceByHandMs = 1000.0

/// Words a sentence does not end with, in Norwegian and English.
private let voiceLeadsOn: Set<String> = [
    "og", "men", "eller", "at", "som", "om", "hvis", "fordi", "så", "for", "til", "med", "å", "en", "et",
    "and", "but", "or", "that", "which", "if", "because", "so", "to", "with", "the", "a",
]

/// Whether the words stop in the middle of a sentence: speech to text writes the full stop when it
/// hears an end.
public func voiceUnfinished(_ text: String) -> Bool {
    let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard let end = trimmed.last else { return false }
    if trimmed.hasSuffix("...") || "…,-–—:".contains(end) { return true }
    if ".?!\"”»)".contains(end) { return false }
    let words = trimmed.split(whereSeparator: \.isWhitespace)
    if words.count > 1, let last = words.last, voiceLeadsOn.contains(last.lowercased()) { return true }
    return words.count >= VoicePause.standard.leastWords
}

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
    /// How it talks where it is open (a phone's screen, or the car).
    public var manner = VoiceManner.phone
    /// The car: a command waits for approval, he has been told, and the conversation goes on in
    /// another chat. The app gives the driver that chat (`attach`).
    public var onAside: (() -> Void)?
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
    private var lastLevel = 0.0
    /// While Gary speaks, with "interrupt by talking" on: listening for him talking over.
    private var overOn = false
    private var lastOver: Double?
    private var heldVoicedMs = 0.0
    private var heldSince = 0.0
    // the answer being spoken
    private var sentences = Sentences()
    private var waiting: [String] = []
    private var spokeFirst = false
    private var running = false
    /// His message was sent and its turn has not shown up in the transcript yet.
    private var awaitingTurn = false
    private var approvalSaid = false
    // the car (`manner.hearsAll`): an answer he has not heard is read out when nobody talks
    /// The chat as last seen.
    private var latest: Transcript?
    /// The answer as far as it was read out, or was there before he came.
    private var answered = ""
    /// He stopped this answer: what is left of it is not read out later.
    private var skipping = false
    private var asked: Set<String> = []
    /// The language his last words were heard in: the answer is spoken in it.
    private var language = ""
    private var sound = VoiceSound()
    /// Goes up when voice mode is opened or closed: an answer from before is dropped.
    private var generation = 0
    private var opening: Task<Void, Never>?
    /// The clips on their way, one after another (their words go together in order).
    private var sending: Task<Void, Never>?
    /// Half a sentence that waits for the rest (`VoicePause`): when it goes anyway, and what goes on.
    private var held: (until: Double, go: CheckedContinuation<Void, Never>)?
    /// He sent it himself (a tap, or he let go): it does not wait.
    private var byHand = false
    private var settling = false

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
        if manner.hearsAll { awaitingTurn = false }
        trace.start(host.traceSender())
        trace.add("open", ["barge_in": .bool(bargeIn())])
        traceEnding()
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
        hearAgain()
        dispatch(.lost(VoiceWords.lost))
    }

    /// Let the microphone and the sound go, and stay in the state it is in (the car, after a
    /// failure: the music comes back). `retry` takes them again.
    public func letGo() {
        generation += 1
        listeningOn = false
        overOn = false
        sending?.cancel()
        sending = nil
        waiting = []
        speaker?.hush()
        mic?.close()
        mic = nil
    }

    /// The chat as it is when he comes to it: what is there already is not read out.
    public func begin(with t: Transcript) {
        latest = t
        running = t.running
        answered = answerSoFar(t.items)
        skipping = false
        // his message is on its way to this chat: its answer begins afresh
        if awaitingTurn && state.phase == .thinking { return }
        awaitingTurn = false
        sentences = Sentences(code: manner.code, table: manner.table)
        _ = sentences.end(answered)
    }

    /// The chat holds something he has not heard: an answer, or an approval that waits.
    public var hasNews: Bool {
        guard manner.hearsAll, let latest, !skipping else { return false }
        if latest.running && !latest.pendingApprovals.isEmpty { return true }
        return isNew(answerSoFar(latest.items))
    }

    /// Say a line of Gary's own as part of the answer (the car).
    public func say(line: String) {
        queue([line], always: true)
    }

    private func isNew(_ text: String) -> Bool {
        func bare(_ s: String) -> String { String(s.unicodeScalars.filter { !$0.properties.isWhitespace }) }
        let new = bare(text)
        // a stored answer may lack the end of one that was cut off, and is spaced in its own way
        return !new.isEmpty && !bare(answered).hasPrefix(new)
    }

    /// The sound is taken away in the middle of an answer: in the car it is read from its start
    /// when he is back, since he has nowhere to read the rest.
    private func hearAgain() {
        guard manner.hearsAll, state.phase == .speaking || state.phase == .thinking, !state.muted, !awaitingTurn else {
            return
        }
        answered = ""
    }

    /// The sound was taken away (a call, Siri, the app going to the background): everything
    /// stops, the microphone is let go, and voice mode waits for him to go on (`retry`).
    public func pause(_ message: String) {
        guard on, state.phase != .failed else { return }
        hearAgain()
        letGo()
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
        skipping = running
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
        guard voiceHears(state.phase) else { return }
        // what he said before the hold goes in the recording too, unless it is a message already
        // on its way
        if state.phase != .hearing || !(mic?.recording ?? false) { mic?.record() }
        heldVoicedMs = ending.speaking ? ending.voicedMs : 0
        heldSince = now()
        ending.reset()
        dispatch(.hold)
    }

    public func release() {
        guard state.holding else { return }
        // he says himself where it begins and ends: a recording of some length goes also when the
        // noise hides that it is speech (that is when he does it by hand)
        let said = heldVoicedMs >= Ending.standard.leastSpeechMs || now() - heldSince >= voiceByHandMs
        if !said { mic?.drop() }
        // nothing more was said: the words before it, which wait, go
        let enough = said || heldBack
        dispatch(.release(enough: enough))
        if enough {
            sendClip(byHand: true)
        } else {
            mic?.drop()
        }
    }

    /// He tapped while he was heard: send what was heard so far, now.
    public func sendNow() {
        guard state.phase == .hearing, !state.holding else { return }
        trace.add(
            "send_now",
            ["speech_ms": .number(ending.voicedMs.rounded()), "quiet_ms": .number(ending.quietMs.rounded())])
        ending.reset()
        dispatch(.sendNow)
        sendClip(byHand: true)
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
        if let held, now() >= held.until, !ending.stirring { goOn() }
    }

    /// What the chat's transcript is now: the answer to speak, approvals, questions, the end.
    public func follow(_ t: Transcript) {
        let phase = state.phase
        let wasRunning = running
        running = t.running
        latest = t
        // a new turn: he stopped the one before it, not this one
        if !wasRunning && t.running { skipping = false }
        if phase == .off || phase == .failed || phase == .opening { return }
        // his message is on its way: until its turn shows, the transcript is the one before it
        if awaitingTurn {
            if !t.running { return }
            awaitingTurn = false
            answered = ""
            trace.add("turn_started")
            dispatch(.turnStarted)
        } else if !wasRunning && t.running {
            trace.add("turn_started")
            dispatch(.turnStarted)
        }
        if manner.hearsAll && !hearRest(t) { return }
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
            // nothing on a screen says that it went wrong
            if let line = manner.failed, endedInError(t) { queue([line], always: true) }
            // what is still queued or playing is said before he is listened to again
            let speaking = !waiting.isEmpty || (speaker?.active ?? false)
            trace.add("turn_ended", ["speaking": .bool(speaking), "queued": .number(Double(waiting.count))])
            dispatch(.turnEnded(speaking: speaking))
        } else if manner.hearsAll, !t.running, state.phase == .thinking, waiting.isEmpty, !(speaker?.active ?? false) {
            // an answer read out later that had nothing to say
            dispatch(.turnEnded(speaking: false))
        }
    }

    /// The car: what the chat holds that he has not heard is read out as soon as nobody talks, and
    /// an approval is told and set aside. False when there is nothing more to do with `t` now.
    private func hearRest(_ t: Transcript) -> Bool {
        let waits = t.running && !t.pendingApprovals.isEmpty
        if state.phase == .listening && (state.question ?? "").isEmpty {
            let text = answerSoFar(t.items)
            if skipping {
                answered = text
            } else if waits || isNew(text) {
                // the answer that is read already goes on (a report under it), or a new one begins
                if answered.isEmpty || !text.hasPrefix(answered) {
                    sentences = Sentences(code: manner.code, table: manner.table)
                }
                waiting = []
                spokeFirst = false
                dispatch(.rejoin(running: t.running))
            }
        }
        guard waits, let line = manner.aside else { return true }
        // he is talking: it is told when he is done
        guard state.phase == .thinking || state.phase == .speaking else { return false }
        speakSoFar(t)
        queue([line], always: true)
        trace.add("aside")
        // for him this turn is over; the command goes on waiting in its own chat
        latest = nil
        running = false
        skipping = false
        onAside?()
        dispatch(.turnEnded(speaking: !waiting.isEmpty || (speaker?.active ?? false)))
        return false
    }

    /// The turn's last word is an error's.
    private func endedInError(_ t: Transcript) -> Bool {
        guard state.phase == .thinking || state.phase == .speaking else { return false }
        for item in t.items.reversed() {
            if case .notice(_, .error, _) = item { return true }
            if case .text = item { return false }
            if item.isMessage { return false }
        }
        return false
    }

    /// What is new of the answer, said. While the model still writes, a sentence waits for its
    /// end; when a tool call came after the text (a hand-over to a subagent, say) the text is
    /// complete, a last piece without a full stop included, and is said at once, not when the call
    /// is over.
    private func speakSoFar(_ t: Transcript) {
        let text = answerSoFar(t.items)
        answered = text
        if state.muted { return }
        queue(t.running && !textClosed(t.items) ? sentences.push(text) : sentences.end(text))
    }

    /// Wait for what voice mode started in the background (opening the microphone, the clips on
    /// their way; half a sentence does not wait for the rest): for tests.
    public func settled() async {
        await opening?.value
        settling = true
        goOn()
        await sending?.value
        settling = false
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
        if voiceHears(after.phase) && !voiceHears(before.phase) { startListening() }
        if !voiceHears(after.phase) && voiceHears(before.phase) { stopListening() }
        if after.phase == .speaking && before.phase != .speaking { watchTalkOver() }
        if after.phase != .speaking { overOn = false }
        if after.phase != .sending { goOn() }
        if case .heard = event, after.phase == .thinking, before.question == nil {
            // a new message: its answer begins (an answer to a question goes on in the same turn)
            sentences = Sentences(code: manner.code, table: manner.table)
            waiting = []
            spokeFirst = false
            approvalSaid = false
            awaitingTurn = true
            talkOver.reset()
        }
        onChange?()
        // the car: nobody talks any more, so what came meanwhile is read out
        if manner.hearsAll, after.phase == .listening, before.phase != .listening, !awaitingTurn,
            state.phase == .listening, let latest, hasNews
        {
            follow(latest)
        }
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
        // he is talking already: the message has begun, and its recording (with the moment
        // before, as any start)
        ending.begin()
        mic.record()
        dispatch(.speechStart)
    }

    private func startListening() {
        guard let mic else { return }
        speaker?.hush()
        ending.reset()
        mic.drop()
        mic.afresh()
        listeningOn = true
        lastFrame = nil
        lastLevel = now()
    }

    private func stopListening() {
        listeningOn = false
        mic?.drop()
    }

    private func frame() {
        guard let mic, voiceHears(state.phase) else { return }
        let t = now()
        let ms = min(200, t - (lastFrame ?? t))
        lastFrame = t
        guard let pieces = mic.pieces() else {
            hear(mic.db(), ms, speech: nil, at: t)
            return
        }
        for piece in pieces where listeningOn { hear(piece.db, piece.ms, speech: piece.speech, at: t) }
    }

    /// One frame of the microphone's sound.
    private func hear(_ db: Double, _ ms: Double, speech: Double?, at t: Double) {
        guard let mic else { return }
        let tune = Ending.standard
        if state.holding {
            let over = db > tune.quietestDb && db > ending.floor + tune.overFloorDb - tune.holdDb
            if speech.map({ $0 >= SpeechTune.standard.hold }) ?? over { heldVoicedMs += ms }
            return
        }
        // his voice in the message, as it was before an end forgets it
        let loudest = ending.loudest
        let heard = ending.feed(db, ms, speech: speech)
        if let heard {
            trace.add(
                "speech_\(heard.rawValue)",
                [
                    "db": .number(db), "floor": .number(ending.floor),
                    "voice": .number(heard == .start ? ending.voice : loudest),
                    "phase": .string(state.phase.rawValue),
                ])
        }
        // what the microphone does, about once a second while he talks (and now and then while not)
        if t - lastLevel >= (ending.speaking ? levelEveryMs : levelIdleEveryMs) {
            lastLevel = t
            var line = voiceLevelLine(db, ending, phase: state.phase)
            if let speech { line["sure"] = .number(speech) }
            trace.add("level", line)
        }
        switch heard {
        case .start?:
            // the recording starts with the moment before the start was noticed
            mic.record()
            dispatch(.speechStart)
        case .drop?:
            mic.drop()
            if heldBack {
                // the words before it are back and wait for these, which were none: they go
                dispatch(.speechEnd)
                sendClip()
            } else {
                dispatch(.speechDropped)
            }
        case .end?:
            dispatch(.speechEnd)
            sendClip()
        case nil:
            break
        }
    }

    /// The recording of what he said, on its way to be turned into text: after the clips before it,
    /// so their words go together in order. The microphone goes on meanwhile.
    private func sendClip(byHand: Bool = false) {
        guard let mic, host != nil else { return }
        self.byHand = byHand
        let mine = generation
        let before = sending
        let audio = mic.finish()
        sending = Task { [weak self] in
            await before?.value
            await self?.hear(audio, mine)
        }
    }

    /// One clip as text; when it was the last of his message, the message goes.
    private func hear(_ audio: VoiceRecording?, _ mine: Int) async {
        guard let host, mine == generation, state.clips > 0 else { return }
        var said = ""
        if let audio {
            let began = now()
            let bytes = JSONValue.number(Double(audio.data.count))
            let type = JSONValue.string(audio.type.split(separator: ";").first.map(String.init) ?? "")
            do {
                let heard = try await host.transcribe(audio, trace: trace.session)
                guard mine == generation else { return }
                // the answer is spoken in the language he was heard in (one set in Settings wins
                // on the daemon)
                if !heard.language.isEmpty { language = heard.language }
                said = speakable(heard.text).isEmpty ? "" : heard.text.trimmingCharacters(in: .whitespacesAndNewlines)
                trace.add(
                    "transcribe",
                    [
                        "ms": .number(now() - began), "bytes": bytes, "type": type,
                        "chars": .number(Double(heard.text.count)), "language": .string(heard.language),
                        "phase": .string(state.phase.rawValue),
                    ])
            } catch {
                guard mine == generation else { return }
                let api = ApiError.wrap(error)
                if api.kind == .aborted { return }
                let status: Int? = api.kind == .down ? nil : (api.status ?? 0)
                trace.add(
                    "transcribe",
                    [
                        "ms": .number(now() - began), "bytes": bytes, "type": type,
                        "status": status.map { .number(Double($0)) } ?? .null, "error": .string(api.message),
                    ])
                dispatch(.hearingFailed(status: status, message: api.message))
                return
            }
        }
        if state.phase == .sending, state.clips == 1, !byHand, !settling, !said.isEmpty, voiceUnfinished(said) {
            trace.add("wait", ["ms": .number(VoicePause.standard.graceMs)])
            await withCheckedContinuation { held = (now() + VoicePause.standard.graceMs, $0) }
            guard mine == generation, state.clips > 0 else { return }
        }
        let question = state.question
        let before = state.phase
        dispatch(.heard(said))
        guard before == .sending, state.phase == .thinking else { return }
        // the last clip of his message is back: it goes, as his message or his answer
        let message = state.heard
        let sent = now()
        if let question {
            await host.answer(question: question, text: message)
        } else if !(await host.send(message, language: language)) {
            trace.add("send", ["ok": .bool(false), "ms": .number(now() - sent)])
            // it could not be sent (the chat shows why): listen again
            awaitingTurn = false
            dispatch(.turnEnded(speaking: false))
        } else {
            trace.add("send", ["ok": .bool(true), "ms": .number(now() - sent)])
        }
    }

    /// Words of his are back and wait for what he says now, with nothing else on its way.
    private var heldBack: Bool { state.clips == 0 && !state.held.isEmpty }

    /// Half a sentence has waited long enough, he talks again, or voice mode is over.
    private func goOn() {
        guard let held else { return }
        self.held = nil
        held.go.resume()
    }

    /// The detector's settings, once a session, in two events (the daemon keeps 16 keys an event).
    private func traceEnding() {
        let named = Ending.standard.named
        let half = (named.count + 1) / 2
        var first: [String: JSONValue] = [:]
        var second: [String: JSONValue] = [:]
        for (i, (name, value)) in named.enumerated() {
            if i < half {
                first[voiceSnake(name)] = .number(value)
            } else {
                second[voiceSnake(name)] = .number(value)
            }
        }
        trace.add("ending", first)
        trace.add("ending_more", second)
    }
}

/// What the microphone does now, for the trace: the level, the floor, his voice, how long it has
/// been speech and quiet.
public func voiceLevelLine(_ db: Double, _ e: EndOfSpeech, phase: VoicePhase) -> [String: JSONValue] {
    func round(_ v: Double) -> Double { (v * 10).rounded() / 10 }
    return [
        "db": .number(round(db)), "floor": .number(round(e.floor)), "voice": .number(round(e.voice)),
        "speaking": .bool(e.speaking), "speech_ms": .number(e.voicedMs.rounded()),
        "quiet_ms": .number(e.quietMs.rounded()), "phase": .string(phase.rawValue),
    ]
}

/// `leadMs` as `lead_ms`.
func voiceSnake(_ name: String) -> String {
    var out = ""
    for character in name {
        if character.isUppercase {
            out += "_" + character.lowercased()
        } else {
            out.append(character)
        }
    }
    return out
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
        case .user, .fromMain:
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
