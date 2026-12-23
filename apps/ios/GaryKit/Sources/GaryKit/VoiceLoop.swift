import Foundation

// Voice mode's loop, as states and the events that move between them (the desktop's
// lib/voiceLoop.ts; the two must not drift). Pure: `voiceStep` takes the state and an event and
// gives the next state; the app does what a state asks (opens the microphone while listening,
// plays what is said, sends what was heard).
//
//   opening -> listening -> hearing -> sending -> thinking -> speaking -> listening ...
//
// - listening: the microphone is open and nobody talks yet. hearing: he is talking (or holds
//   the push-to-talk). sending: the recording is being turned into text. The microphone stays
//   open in all three: what he says while a clip is on its way is heard (hearing again), and the
//   words of each clip are put together into one message (`clips` on their way, `held` words
//   back already) that goes when the last clip is back and he is not talking.
// - thinking: his words were sent as his message and the turn runs. speaking: Gary's answer is
//   being read aloud, sentence by sentence as it streams; when it has all been said and the
//   turn is over, listening again.
// - waiting: a command waits for an approval on screen. Nothing is listened to until it is
//   answered; it is never approved by voice.
// - failed: something he has to fix or retry (no microphone, the key, the connection).

public enum VoicePhase: String, Sendable, Equatable {
    case off, opening, listening, hearing, sending, thinking, speaking, waiting, failed
}

/// What stops voice mode until he does something. The phone has no "insecure" or "unsupported";
/// it has `paused` (a call, Siri, or the app going to the background took the sound away).
public enum VoiceFailureKind: String, Sendable, Equatable {
    case micRefused = "mic-refused"
    case noMic = "no-mic"
    case voice
    case connection
    case paused
}

public struct VoiceFailure: Sendable, Equatable {
    public var kind: VoiceFailureKind
    public var message: String

    public init(kind: VoiceFailureKind, message: String) {
        self.kind = kind
        self.message = message
    }
}

/// What voice mode says in passing and goes on.
public enum VoiceNoteKind: String, Sendable, Equatable {
    case notUnderstood = "not-understood"
    case speechFailed = "speech-failed"
    case hearingFailed = "hearing-failed"
    case approval
    case credits
}

public struct VoiceNote: Sendable, Equatable {
    public var kind: VoiceNoteKind
    public var message: String

    public init(kind: VoiceNoteKind, message: String) {
        self.kind = kind
        self.message = message
    }
}

public struct VoiceState: Sendable, Equatable {
    public var phase: VoicePhase
    public var failure: VoiceFailure?
    public var note: VoiceNote?
    /// The last thing he said, as a caption.
    public var heard: String
    /// What Gary says right now, as a caption.
    public var saying: String
    /// The push-to-talk is held.
    public var holding: Bool
    /// A question (clarify) that his next words answer, by its id.
    public var question: String?
    /// The turn has ended (speaking goes back to listening once everything is said).
    public var turnDone: Bool
    /// This answer is not spoken any more (he interrupted, or speech failed): the text is on screen.
    public var muted: Bool
    /// Clips of the message he is saying that are on their way to be turned into text.
    public var clips: Int
    /// The words of the clips that came back, waiting for the rest of the message.
    public var held: String

    /// The defaults are `off`'s.
    public init(
        phase: VoicePhase = .off,
        failure: VoiceFailure? = nil,
        note: VoiceNote? = nil,
        heard: String = "",
        saying: String = "",
        holding: Bool = false,
        question: String? = nil,
        turnDone: Bool = true,
        muted: Bool = false,
        clips: Int = 0,
        held: String = ""
    ) {
        self.phase = phase
        self.failure = failure
        self.note = note
        self.heard = heard
        self.saying = saying
        self.holding = holding
        self.question = question
        self.turnDone = turnDone
        self.muted = muted
        self.clips = clips
        self.held = held
    }

    public static let off = VoiceState()
}

public enum VoiceEvent: Sendable, Equatable {
    case open
    case micReady
    case micFailed(VoiceFailureKind, String)
    case speechStart
    case speechDropped
    case speechEnd
    case hold
    case release(enough: Bool)
    /// He tapped to send what was heard so far.
    case sendNow
    case heard(String)
    /// `status` nil: Gary could not be reached.
    case hearingFailed(status: Int?, message: String)
    case turnStarted
    case say(String)
    case said
    case speechFailed(String)
    /// `speaking`: words of the answer are still queued or playing (said before listening).
    case turnEnded(speaking: Bool)
    case approval
    case approved
    /// A question's id.
    case question(String)
    case interrupt
    case lost(String)
    case note(VoiceNoteKind, String)
    /// There is an answer he has not heard, and nobody talks (the car only): it is read out.
    /// `running`: its turn still runs.
    case rejoin(running: Bool)
    case close
}

extension VoiceEvent {
    /// The event's name as the desktop's loop has it ("turn-ended"), for the trace.
    public var name: String {
        switch self {
        case .open: "open"
        case .micReady: "mic-ready"
        case .micFailed: "mic-failed"
        case .speechStart: "speech-start"
        case .speechDropped: "speech-dropped"
        case .speechEnd: "speech-end"
        case .hold: "hold"
        case .release: "release"
        case .sendNow: "send-now"
        case .heard: "heard"
        case .hearingFailed: "hearing-failed"
        case .turnStarted: "turn-started"
        case .say: "say"
        case .said: "said"
        case .speechFailed: "speech-failed"
        case .turnEnded: "turn-ended"
        case .approval: "approval"
        case .approved: "approved"
        case .question: "question"
        case .interrupt: "interrupt"
        case .lost: "lost"
        case .note: "note"
        case .rejoin: "rejoin"
        case .close: "close"
        }
    }
}

/// Plain words for the notes voice mode makes itself (the daemon's errors come with their own).
public enum VoiceWords {
    public static let notUnderstood = "I did not catch that. Say it again."
    public static let speechFailed = "Gary could not be read aloud. The answer is on screen."
    public static let approval = "Listening again after you answer it."
    public static let approvalLine = "I need your approval on screen."
    public static let micRefused =
        "Gary may not use the microphone. Allow it in the iPhone's Settings > Gary, then try again."
    public static let noMic = "No microphone is available right now. Try again in a moment."
    public static let lost = "The connection to Gary dropped."
    public static let paused = "Paused while another app used the sound. Go on when you are ready."
    public static let background = "Paused while Gary was in the background. Go on when you are ready."
}

/// The phases where the microphone is open.
public func voiceListens(_ phase: VoicePhase) -> Bool {
    phase == .listening || phase == .hearing
}

/// The phases where the microphone is heard: listening, and while a clip is on its way too.
public func voiceHears(_ phase: VoicePhase) -> Bool {
    voiceListens(phase) || phase == .sending
}

/// Two pieces of what he said, as one.
private func joined(_ held: String, _ text: String) -> String {
    [held, text].filter { !$0.isEmpty }.joined(separator: " ")
}

/// A question id counts as set the way it does on the desktop (an empty id does not).
private func asks(_ state: VoiceState) -> Bool {
    !(state.question ?? "").isEmpty
}

public func voiceStep(_ state: VoiceState, _ event: VoiceEvent) -> VoiceState {
    let phase = state.phase
    switch event {
    case .open:
        var next = VoiceState.off
        next.phase = .opening
        return next
    case .close:
        return .off
    default:
        break
    }
    if phase == .off { return state }
    var next = state
    switch event {
    case .open, .close:
        return state
    case .micReady:
        guard phase == .opening else { return state }
        next.phase = .listening
        return next
    case let .micFailed(kind, message):
        next.phase = .failed
        next.failure = VoiceFailure(kind: kind, message: message)
        next.holding = false
        return next
    case let .lost(message):
        next.phase = .failed
        next.failure = VoiceFailure(kind: .connection, message: message)
        next.holding = false
        next.saying = ""
        return next
    case .speechStart:
        // he talks while the clip before is on its way: it is heard, and goes with it
        guard phase == .listening || phase == .sending else { return state }
        next.phase = .hearing
        return next
    case .speechDropped:
        guard phase == .hearing, !state.holding else { return state }
        next.phase = state.clips > 0 ? .sending : .listening
        return next
    case .speechEnd, .sendNow:
        guard phase == .hearing, !state.holding else { return state }
        next.phase = .sending
        next.clips = state.clips + 1
        return next
    case .hold:
        guard voiceHears(phase) else { return state }
        next.phase = .hearing
        next.holding = true
        return next
    case let .release(enough):
        guard state.holding else { return state }
        next.holding = false
        if enough {
            next.phase = .sending
            next.clips = state.clips + 1
        } else {
            next.phase = state.clips > 0 ? .sending : .listening
        }
        return next
    case let .heard(said):
        guard state.clips > 0, phase == .sending || phase == .hearing else { return state }
        next.clips = state.clips - 1
        let held = joined(state.held, said.trimmingCharacters(in: .whitespacesAndNewlines))
        next.held = held
        // more of the message is on its way, or he is still talking: it waits for the rest
        if next.clips > 0 || phase == .hearing { return next }
        if held.isEmpty {
            next.phase = .listening
            next.note = VoiceNote(kind: .notUnderstood, message: VoiceWords.notUnderstood)
            return next
        }
        // his words go out as his message (or as the answer to the question): a new answer begins
        next.held = ""
        next.phase = .thinking
        next.heard = held
        next.saying = ""
        next.note = nil
        next.question = nil
        next.turnDone = false
        next.muted = false
        return next
    case let .hearingFailed(status, message):
        guard state.clips > 0, phase == .sending || phase == .hearing else { return state }
        // 409: voice is off, has no key, the key was refused or the credits are spent
        if status == 409 || status == nil {
            next.phase = .failed
            next.failure = VoiceFailure(kind: status == 409 ? .voice : .connection, message: message)
            next.clips = 0
            next.held = ""
            next.holding = false
            return next
        }
        // the words before the clip that failed are dropped with it (he says it again); what he
        // says on after it is a message of its own
        next.note = VoiceNote(kind: .hearingFailed, message: message)
        next.clips = state.clips - 1
        next.held = ""
        if next.clips > 0 || phase == .hearing { return next }
        next.phase = .listening
        return next
    case .turnStarted:
        next.turnDone = false
        return next
    case let .say(text):
        if state.muted || text.isEmpty { return state }
        if phase == .thinking || phase == .speaking {
            next.phase = .speaking
            next.saying = text
            return next
        }
        // the one line about an approval is said while waiting for it
        if phase == .waiting {
            next.saying = text
            return next
        }
        return state
    case .said:
        if phase == .waiting {
            next.saying = ""
            return next
        }
        guard phase == .speaking else { return state }
        next.saying = ""
        next.phase = state.turnDone || asks(state) ? .listening : .thinking
        return next
    case let .speechFailed(message):
        next.muted = true
        if phase != .speaking && phase != .thinking { return next }
        next.saying = ""
        next.note = VoiceNote(kind: .speechFailed, message: message.isEmpty ? VoiceWords.speechFailed : message)
        next.phase = state.turnDone ? .listening : .thinking
        return next
    case let .turnEnded(speaking):
        next.turnDone = true
        if phase == .thinking && speaking && !state.muted {
            // the last words are still on their way: they are said first, then he is listened to
            next.phase = .speaking
            return next
        }
        if phase == .thinking || (phase == .waiting && state.saying.isEmpty) {
            next.phase = .listening
            if state.note?.kind == .approval { next.note = nil }
        }
        return next
    case .approval:
        if phase == .failed || phase == .opening { return state }
        next.phase = .waiting
        next.holding = false
        next.note = VoiceNote(kind: .approval, message: VoiceWords.approval)
        return next
    case .approved:
        guard phase == .waiting else { return state }
        next.phase = state.turnDone ? .listening : .thinking
        next.saying = ""
        if state.note?.kind == .approval { next.note = nil }
        return next
    case let .question(id):
        // read out (say), then his next words are the answer
        if phase == .failed { return state }
        next.question = id
        return next
    case .interrupt:
        guard phase == .speaking || phase == .thinking else { return state }
        next.phase = .listening
        next.saying = ""
        next.muted = true
        next.turnDone = true
        return next
    case let .rejoin(running):
        guard phase == .listening else { return state }
        next.phase = .thinking
        next.saying = ""
        next.muted = false
        next.turnDone = !running
        return next
    case let .note(kind, message):
        next.note = VoiceNote(kind: kind, message: message)
        return next
    }
}

/// The words under the visualizer for a state, short.
public func voicePhaseLabel(_ state: VoiceState) -> String {
    switch state.phase {
    case .opening: "Opening the microphone"
    case .listening: asks(state) ? "Listening for your answer" : "Listening"
    case .hearing: state.holding ? "Recording while you hold" : "Hearing you"
    case .sending: "Turning it into text"
    case .thinking: "Thinking"
    case .speaking: "Speaking"
    case .waiting: "Waiting for your approval"
    case .failed: "Voice stopped"
    case .off: ""
    }
}
