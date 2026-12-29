import Foundation

// Voice mode in the car (CarPlay), the parts without a screen: what the car's screen shows for a
// state, the buttons it has, the words spoken there, and the clocks that let the sound go.
//
// Two rules decide most of it. Apple's CarPlay addendum (3.1): the app may not require anyone to
// touch the iPhone while CarPlay is in use. And 3.11: no text or imagery in answer to a question,
// and the sound is held only while voice is in use. So the screen shows the state and nothing of
// the conversation, whatever stops the conversation is said aloud as something to do after the
// drive, and nothing is approved from the car (`VoiceManner.aside`).

/// How voice mode talks where it is open: on a screen he can look at and touch, or in the car.
public struct VoiceManner: Sendable, Equatable {
    /// Said once in place of a code block, and of a table.
    public var code: String
    public var table: String
    /// What is said when a command waits for approval, after which the conversation goes on in a
    /// chat beside it. Nil: voice mode waits until it is answered on screen.
    ///
    /// This is the one switch for approvals in the car: there is no other way to answer one there.
    public var aside: String?
    /// Said when a turn ended with an error (on a phone the error is on screen).
    public var failed: String?
    /// Read out an answer that came while nobody was listening (a subagent's report, an answer
    /// finished while the sound was away). On a phone it is on screen.
    public var hearsAll: Bool

    public static let phone = VoiceManner(
        code: OnScreen.code, table: OnScreen.table, aside: nil, failed: nil, hearsAll: false)
    public static let car = VoiceManner(
        code: CarWords.code, table: CarWords.table, aside: CarWords.aside, failed: CarWords.failed, hearsAll: true)
}

/// Every word spoken in the car that is Gary's own. None may send the driver to the phone:
/// `CarVoiceTests` holds them to it.
public enum CarWords {
    public static let code = "There is code in the answer. It is kept in the chat."
    public static let table = "There is a table in the answer. It is kept in the chat."
    public static let aside =
        "That needs your approval, so it waits until the drive is over. We can go on with something else."
    public static let failed = "Something went wrong with that one. You can ask me again."
    public static let notRead = "I could not read the answer aloud. It is kept in the chat, and you can ask me again."
    public static let notHeard = "I did not get that. Say it again."
    public static let notSent = "I could not send that. Say it again in a moment."
    public static let weak = "The connection is weak. I am still trying."
    public static let offline = "I have no connection right now. The button on the car's screen tries again."
    public static let noMicrophone =
        "I may not use the microphone yet, so we cannot talk on this drive. It can be allowed after the drive."
    public static let notSetUp = "Talking is not ready on this Gary. It can be looked at after the drive."

    static let all = [
        code, table, aside, failed, notRead, notHeard, notSent, weak, offline, noMicrophone, notSetUp,
    ]

    /// Told to the model with every message from the car, so its own words follow the same rule.
    public static let note =
        notePrefix
        + "The user is driving and talks with you through CarPlay. They cannot read or touch anything: never ask "
        + "them to look at, pick up, unlock or tap the phone or another screen, or to approve something there "
        + "now. What needs their approval or a screen waits until the drive is over: say so in a few words and "
        + "go on. Answer briefly, and do not read out code, long lists, addresses or ids."
}

/// What the car's screen shows: a state, never a word of the conversation.
public enum CarScreen: String, Sendable, CaseIterable {
    /// `hearing`: he is heard, or records by hand; the button is then the one that ends it.
    case starting, listening, hearing, thinking, speaking, paused, offline, noMicrophone, notSetUp

    public var title: String {
        switch self {
        case .starting: "One moment"
        case .listening, .hearing: "Listening"
        case .thinking: "Thinking"
        case .speaking: "Speaking"
        case .paused: "Paused"
        case .offline: "No connection"
        case .noMicrophone: "Microphone is off"
        case .notSetUp: "Voice is not ready"
        }
    }

    /// Whether its wave follows how loud the voice is.
    public var follows: Bool { self == .hearing || self == .speaking }

    /// The screens that share a template with this one.
    public var beside: [CarScreen] {
        switch self {
        case .starting, .listening, .thinking: [.starting, .listening, .thinking]
        case .hearing, .speaking: [self]
        case .paused, .offline, .noMicrophone, .notSetUp: [.paused, .offline, .noMicrophone, .notSetUp]
        }
    }

    /// What its template holds, which is five states at most (CarPlay ignores the rest): a voice has
    /// all five, from quiet to loud.
    public var faces: [CarFace] {
        beside.flatMap { screen in
            screen.follows ? (0..<CarFace.steps).map { CarFace(screen, $0) } : [CarFace(screen)]
        }
    }

    /// At most two, which is what the template holds.
    public var buttons: [CarButton] {
        switch self {
        // one large button that turns: Talk when he wants to say something, also while Gary thinks or
        // speaks, and Done when he has. He never has to: a message ends by itself too
        // `starting` has it too. A car with a knob presses what CarPlay's ring is on, and an app cannot
        // move the ring: it starts on a template's first button and stays with it. With End alone
        // here it was on End from then on, also while Gary listened and thought
        case .starting, .listening, .thinking, .speaking: [.talk, .end]
        case .hearing: [.done, .end]
        case .paused, .offline, .noMicrophone, .notSetUp: [.talk]
        }
    }

    /// The phase whose picture it wears; nil is a still, quiet one.
    public var picture: VoicePhase? {
        switch self {
        case .listening: .listening
        case .hearing: .hearing
        case .thinking, .starting: .thinking
        case .speaking: .speaking
        default: nil
        }
    }

    /// The line said when the conversation cannot go on because of this.
    public var line: String? {
        switch self {
        case .offline: CarWords.offline
        case .noMicrophone: CarWords.noMicrophone
        case .notSetUp: CarWords.notSetUp
        default: nil
        }
    }

    /// The screen for voice mode's state.
    public static func of(_ state: VoiceState) -> CarScreen {
        switch state.phase {
        case .off: .paused
        case .opening: .starting
        case .listening: .listening
        case .hearing: .hearing
        case .sending, .thinking: .thinking
        case .speaking: .speaking
        // never in the car (`VoiceManner.aside`); a phone's wait would be a pause there
        case .waiting: .paused
        case .failed:
            switch state.failure?.kind {
            case .connection?: .offline
            case .voice?: .notSetUp
            case .micRefused?: .noMicrophone
            default: .paused
            }
        }
    }
}

/// One state of the car's template: a screen, and how loud its voice is drawn.
public struct CarFace: Sendable, Hashable {
    public static let steps = 5
    public let screen: CarScreen
    /// 0 to `steps` - 1; 0 where nothing is followed.
    public let step: Int

    public init(_ screen: CarScreen, _ step: Int = 0) {
        self.screen = screen
        self.step = screen.follows ? max(0, min(CarFace.steps - 1, step)) : 0
    }

    public var id: String { "\(screen.rawValue)-\(step)" }

    /// How loud (0...1) the step is drawn.
    public var level: Double { [0.1, 0.3, 0.5, 0.72, 0.95][step] }
}

/// Which step a voice is at. CarPlay plays a loop for each and takes a change some three times a
/// second, so it follows the loudest of the last moment, and only a change that shows.
public struct CarLoudness: Sendable, Equatable {
    public static let pause = 0.3
    public private(set) var step = 0
    private var peak = 0.0
    private var last: Double?
    private var changed = -Double.infinity

    public init() {}

    public mutating func hear(_ level: Double, at now: Double) {
        let passed = last.map { max(0, now - $0) } ?? 0
        last = now
        peak = max(min(1, max(0, level)), peak - passed * 1.5)
        guard now - changed >= CarLoudness.pause else { return }
        let place = peak * Double(CarFace.steps)
        // past the middle of the next step, so a voice between two does not flutter
        guard abs(place - (Double(step) + 0.5)) > 0.7 else { return }
        step = max(0, min(CarFace.steps - 1, Int(place)))
        changed = now
    }
}

public enum CarButton: String, Sendable, CaseIterable {
    case talk, done, end

    public var title: String {
        switch self {
        case .talk: "Talk"
        case .done: "Done"
        case .end: "End"
        }
    }
}

/// The car's clocks, in seconds: when nobody has said anything the conversation pauses and gives
/// the sound back to the music; a long think gives it back too, until there is something to say;
/// and a connection that stays away is told once.
public struct CarClocks: Sendable, Equatable {
    public static let quiet = 25.0
    public static let long = 6.0
    public static let weak = 10.0
    /// A recording he started himself and forgot goes after this.
    public static let byHand = 60.0

    public enum Due: Sendable, Equatable {
        case pause, rest, weak
    }

    private var phase = VoicePhase.off
    private var since = 0.0
    private var away: Double?
    private var rested = false
    private var told = false

    public init() {}

    /// Ask a few times a second. Each answer comes once for each time it is true.
    public mutating func due(at now: Double, phase next: VoicePhase, reconnecting: Bool) -> Due? {
        if next != phase {
            phase = next
            since = now
            rested = false
        }
        if reconnecting {
            let from = away ?? now
            away = from
            if !told, now - from >= CarClocks.weak, phase == .thinking {
                told = true
                // the sound is taken for the line, and given back after another while
                since = now
                rested = false
                return .weak
            }
        } else {
            away = nil
            told = false
        }
        switch phase {
        case .listening where now - since >= CarClocks.quiet:
            since = now
            return .pause
        case .thinking where !rested && now - since >= CarClocks.long:
            rested = true
            return .rest
        default:
            return nil
        }
    }
}

/// The last of Gary's answers in a stored chat (no tool call in it), where a chat beside it can
/// begin while a turn runs there (docs/design/fork.md). Nil when there is none yet.
public func lastAnswer(_ messages: [StoredMessage]) -> Int? {
    messages.lastIndex { message in
        message.role == "assistant" && !message.content.isEmpty
            && !message.content.contains { $0.type == "tool_use" }
    }
}

/// `count` pictures that repeat without a jump, from `count + blend` drawn one after another: the
/// ones past the end are mixed into the beginning.
public func loopFrames(_ frames: [[UInt8]], count: Int) -> [[UInt8]] {
    let blend = frames.count - count
    guard count > 0, blend > 0, blend <= count else { return Array(frames.prefix(max(0, count))) }
    var out = Array(frames[..<count])
    for i in 0..<blend {
        let k = Double(i + 1) / Double(blend + 1)
        let tail = frames[count + i]
        for at in out[i].indices {
            out[i][at] = UInt8((Double(tail[at]) * (1 - k) + Double(out[i][at]) * k).rounded())
        }
    }
    return out
}
