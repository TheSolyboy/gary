import Foundation
import GaryKit
import Testing

// Voice mode in the car: what the screen shows, what is said there, and the loop with nobody to
// look at a screen (GaryKit's CarVoice.swift and the driver's `manner`). The microphone, the
// speaker and the chat are the fakes of VoiceModeTests.

@Suite("The car's screen and words")
struct CarScreenTests {
    @Test func nothingSaidInTheCarSendsHimToThePhone() {
        for line in [
            CarWords.code, CarWords.table, CarWords.aside, CarWords.failed, CarWords.notRead, CarWords.notHeard,
            CarWords.notSent, CarWords.weak, CarWords.offline, CarWords.noMicrophone, CarWords.notSetUp,
        ] {
            let low = line.lowercased().replacingOccurrences(of: "microphone", with: "")
            for word in ["phone", "on screen", "unlock", "pick up", "settings", "tap", "app "] {
                #expect(!low.contains(word), "\(line)")
            }
        }
        #expect(CarWords.aside.contains("until the drive is over"))
        #expect(CarWords.note.hasPrefix(notePrefix))
    }

    @Test func theScreenShowsAStateAndNeverTheConversation() {
        var state = VoiceState(phase: .speaking, heard: "SECRET", saying: "SECRET")
        for phase in [
            VoicePhase.off, .opening, .listening, .hearing, .sending, .thinking, .speaking, .waiting, .failed,
        ] {
            state.phase = phase
            let screen = CarScreen.of(state)
            #expect(!screen.title.contains("SECRET"))
            #expect(screen.buttons.count <= 2 && !screen.buttons.isEmpty)
        }
        #expect(CarScreen.of(VoiceState(phase: .hearing)) == .hearing)
        #expect(CarScreen.of(VoiceState(phase: .sending)) == .thinking)
        func failed(_ kind: VoiceFailureKind) -> CarScreen {
            .of(VoiceState(phase: .failed, failure: VoiceFailure(kind: kind, message: "x")))
        }
        #expect(failed(.paused) == .paused && failed(.noMic) == .paused)
        #expect(failed(.connection) == .offline && failed(.voice) == .notSetUp)
        #expect(failed(.micRefused) == .noMicrophone)
        // whatever stops it leaves a way on that is on the car's screen
        for screen in [CarScreen.paused, .offline, .noMicrophone, .notSetUp] { #expect(screen.buttons == [.talk]) }
    }

    @Test func eachTemplateHoldsNoMoreStatesThanCarPlayShows() {
        for screen in CarScreen.allCases {
            #expect(screen.faces.count <= 5 && screen.faces.contains(CarFace(screen)))
            #expect(Set(screen.faces.map(\.id)).count == screen.faces.count)
            for other in screen.beside { #expect(other.faces == screen.faces) }
        }
        // the first state of a template is what it shows until another is chosen
        #expect(CarScreen.listening.faces.first == CarFace(.starting))
        #expect(CarScreen.speaking.faces.map(\.step) == [0, 1, 2, 3, 4])
        #expect(CarFace(.thinking, 3) == CarFace(.thinking) && CarFace(.hearing, 9).step == 4)
    }

    /// CarPlay's ring (what a knob presses) stays with its button when a template changes its state.
    @Test func theRingIsNeverLeftOnEnd() {
        for screen in CarScreen.allCases {
            #expect(screen.buttons.first != .end)
            for other in screen.beside { #expect(other.buttons == screen.buttons, "\(screen) and \(other)") }
        }
    }

    @Test func theWaveFollowsTheVoiceInStepsCarPlayTakes() {
        var loudness = CarLoudness()
        var changes: [Double] = []
        var now = 100.0
        func hear(_ level: Double, for seconds: Double) {
            let end = now + seconds
            while now < end {
                let before = loudness.step
                loudness.hear(level, at: now)
                if loudness.step != before { changes.append(now) }
                now += 0.06
            }
        }
        hear(0.02, for: 1)
        #expect(loudness.step == 0)
        hear(0.95, for: 0.5)
        #expect(loudness.step == 4)
        hear(0, for: 2)
        #expect(loudness.step == 0)
        // a voice at the edge of two steps does not flutter
        changes = []
        for n in 0..<40 { hear(n % 2 == 0 ? 0.39 : 0.41, for: 0.06) }
        #expect(changes.count <= 1)
        changes = []
        for n in 0..<200 { hear(voiceDemoLevel(at: Double(n) * 0.06), for: 0.06) }
        #expect(changes.count > 5)
        for (a, b) in zip(changes, changes.dropFirst()) { #expect(b - a >= CarLoudness.pause - 0.001) }
    }

    @Test func noButtonApproves() {
        #expect(Set(CarScreen.allCases.flatMap(\.buttons)) == [.talk, .done, .end])
        #expect(Set(CarButton.allCases.map(\.title)) == ["Talk", "Done", "End"])
    }

    @Test func theLargeButtonTurnsBetweenTalkAndDone() {
        for screen in CarScreen.allCases {
            #expect(screen.buttons.first == (screen == .hearing ? .done : .talk), "\(screen)")
        }
    }

    @Test func theClocksPauseAQuietCarAndGiveTheMusicBack() {
        var clocks = CarClocks()
        #expect(clocks.due(at: 0, phase: .listening, reconnecting: false) == nil)
        #expect(clocks.due(at: 24, phase: .listening, reconnecting: false) == nil)
        #expect(clocks.due(at: 25, phase: .listening, reconnecting: false) == .pause)
        // talking starts it over
        clocks = CarClocks()
        _ = clocks.due(at: 0, phase: .listening, reconnecting: false)
        _ = clocks.due(at: 20, phase: .hearing, reconnecting: false)
        _ = clocks.due(at: 22, phase: .listening, reconnecting: false)
        #expect(clocks.due(at: 40, phase: .listening, reconnecting: false) == nil)
        // a long think: once
        _ = clocks.due(at: 50, phase: .thinking, reconnecting: false)
        #expect(clocks.due(at: 55, phase: .thinking, reconnecting: false) == nil)
        #expect(clocks.due(at: 56, phase: .thinking, reconnecting: false) == .rest)
        #expect(clocks.due(at: 60, phase: .thinking, reconnecting: false) == nil)
        // away for ten seconds: said once, then the music again; told again the next time
        #expect(clocks.due(at: 61, phase: .thinking, reconnecting: true) == nil)
        #expect(clocks.due(at: 71, phase: .thinking, reconnecting: true) == .weak)
        #expect(clocks.due(at: 72, phase: .thinking, reconnecting: true) == nil)
        #expect(clocks.due(at: 77, phase: .thinking, reconnecting: true) == .rest)
        #expect(clocks.due(at: 90, phase: .thinking, reconnecting: false) == nil)
        #expect(clocks.due(at: 91, phase: .thinking, reconnecting: true) == nil)
        #expect(clocks.due(at: 101, phase: .thinking, reconnecting: true) == .weak)
    }

    @Test func aForkIsMadeFromTheLastAnswerWithoutACall() {
        let call = StoredMessage(
            role: "assistant", content: [ContentBlock(type: "text", text: "Now."), ContentBlock(type: "tool_use")])
        let messages = [
            StoredMessage(role: "user", text: "a"), StoredMessage(role: "assistant", text: "b"),
            StoredMessage(role: "user", text: "delete it"), call,
        ]
        #expect(lastAnswer(messages) == 1)
        #expect(lastAnswer([messages[0], call]) == nil)
        #expect(lastAnswer([]) == nil)
    }

    @Test func aLoopEndsWhereItBegins() {
        let frames = (0..<8).map { [UInt8($0 * 10)] }
        let loop = loopFrames(frames, count: 6)
        #expect(loop.count == 6)
        // the first is mostly the one after the last; the rest are untouched
        #expect(loop[0][0] == 40 && loop[1][0] == 30)
        #expect(loop[2...].map { $0[0] } == [20, 30, 40, 50])
        #expect(loopFrames(frames, count: 8).count == 8)
    }

    @Test func theNoteGoesBeforeHisWordsAndIsNotShown() async throws {
        let transport = FakeTransport()
        transport.stream([.head(200), sseBytes("id: 1\nevent: stream_end\ndata: {\"type\": \"stream_end\"}\n\n")])
        for try await _ in makeClient(transport).turn("s1", text: "hi", voice: true, preface: [CarWords.note]) {}
        let body = try JSONDecoder().decode(JSONValue.self, from: try #require(transport.requests.last?.httpBody))
        #expect(body == ["text": "hi", "voice": true, "preface": [.string(CarWords.note)]])
        let stored = StoredMessage(
            role: "user",
            content: [ContentBlock(type: "text", text: CarWords.note), ContentBlock(type: "text", text: "hi")])
        let shown = Transcript.from(messages: [stored])
        #expect(shown.kinds == ["user"] && shown.text(at: 0) == "hi")
    }
}

@Suite("Voice mode, driven in the car")
@MainActor
struct CarDriverTests {
    /// A rig in the car's manner, open in an empty chat.
    private func car() async -> (Rig, Counter) {
        let r = await rig()
        let aside = Counter()
        r.driver.manner = .car
        r.driver.onAside = { aside.count += 1 }
        r.driver.begin(with: Transcript())
        return (r, aside)
    }

    @MainActor final class Counter { var count = 0 }

    private let approval = [
        WireEvent("tool_started", seq: 2, ["id": "t1", "name": "terminal", "summary": "rm -rf build-old"]),
        WireEvent("approval_needed", seq: 3, ["id": "t1", "reason": "deletes files"]),
    ]

    @Test func anApprovalIsToldAndTheConversationGoesOn() async {
        let (r, aside) = await car()
        await r.say()
        r.driver.follow(answer("I will delete the old builds.", extra: approval))
        #expect(r.driver.state.phase == .speaking)
        #expect(aside.count == 1)
        r.driver.begin(with: Transcript())  // the chat beside it
        r.speaker.play()
        r.speaker.done()
        #expect(r.speaker.said == ["I will delete the old builds.", CarWords.aside])
        r.speaker.play()
        r.speaker.done()
        // listening, with the command still waiting; nothing was answered
        #expect(r.driver.state.phase == .listening && r.hears())
        #expect(r.chat.answers.isEmpty && r.chat.interrupts == 0)
        // a spoken yes is only a message in the other chat
        r.chat.heard = "Yes, approve it"
        await r.say()
        #expect(r.chat.sent.last == "Yes, approve it")
        r.driver.follow(answer("Not from here. "))
        #expect(r.speaker.said.last == "Not from here.")
    }

    @Test func aSubagentsApprovalIsToldWhenNobodyTalks() async {
        let (r, aside) = await car()
        let waiting = answer("", extra: approval)
        // he is talking: not over him
        r.hear(-70, for: 400)
        r.talk(-20, for: 900)
        #expect(r.driver.state.phase == .hearing)
        r.driver.follow(waiting)
        #expect(aside.count == 0 && r.driver.state.phase == .hearing)
        r.chat.heard = ""  // a cough after all
        r.hear(-70, for: 1300)
        await r.driver.settled()
        #expect(aside.count == 1)
        #expect(r.speaker.said == [CarWords.aside])
    }

    @Test func anAnswerThatCameMeanwhileIsReadOutOnceAndOldOnesNever() async {
        let (r, _) = await car()
        let old = answer("An old answer.", running: false)
        r.driver.begin(with: old)
        #expect(!r.driver.hasNews)
        r.driver.follow(old)
        #expect(r.speaker.said.isEmpty && r.driver.state.phase == .listening)
        // a subagent's report, in a turn Gary starts himself, under the same message
        var report = old
        report.running = true
        r.driver.follow(report)
        report.apply(WireEvent("text_delta", seq: 9, ["text": " The helper is done."]))
        report.running = false
        r.driver.follow(report)
        #expect(r.speaker.said == ["The helper is done."])
        r.speaker.play()
        r.speaker.done()
        #expect(r.driver.state.phase == .listening && !r.driver.hasNews)
    }

    @Test func aCallInTheMiddleOfAnAnswerReadsItAgainAfter() async {
        let (r, _) = await car()
        await r.say()
        r.driver.follow(answer(""))
        r.driver.follow(answer("One. Two. Three.", running: false))
        r.speaker.play()
        r.driver.pause(VoiceWords.paused)
        #expect(r.mic.closed && r.driver.hasNews)
        r.driver.retry()
        await r.driver.settled()
        #expect(r.driver.state.phase == .speaking)
        #expect(r.speaker.said.first?.hasPrefix("One.") == true)
    }

    @Test func whatHeStoppedIsNotReadLater() async {
        let (r, _) = await car()
        await r.say()
        r.driver.follow(answer("One. Two. "))
        r.speaker.play()
        r.driver.interrupt()
        r.driver.follow(answer("One. Two. Three. "))
        r.driver.follow(answer("One. Two. Three. Four.", running: false))
        #expect(r.driver.state.phase == .listening && !r.driver.hasNews)
        #expect(!r.speaker.said.contains { $0.contains("Four") })
    }

    @Test func anErrorIsSaidAndAMessageNotSentDoesNotRepeatTheOldAnswer() async {
        let (r, _) = await car()
        await r.say()
        r.driver.follow(answer(""))
        var broken = answer("")
        broken.fail("HTTP 500")
        broken.running = false
        r.driver.follow(broken)
        #expect(r.speaker.said == [CarWords.failed])
        r.speaker.play()
        r.speaker.done()
        #expect(r.driver.state.phase == .listening)
        r.driver.begin(with: answer("An old answer.", running: false))
        r.chat.accept = false
        await r.say()
        #expect(r.driver.state.phase == .listening)
        #expect(r.speaker.said == [CarWords.failed])
    }

    @Test func codeIsInTheChatAndNotOnAScreen() async {
        let (r, _) = await car()
        await r.say()
        r.driver.follow(answer(""))
        r.driver.follow(answer("Run this:\n\n```sh\nls\n```\n", running: false))
        r.speaker.play()
        r.speaker.done()
        #expect(r.speaker.said.joined(separator: " ") == "Run this: " + CarWords.code)
    }

    @Test func thePhoneIsAsItWas() async {
        let r = await rig()
        await r.say()
        r.driver.follow(answer("I will delete the old builds.", extra: approval))
        #expect(r.driver.state.phase == .waiting && !r.driver.hasNews)
        #expect(VoiceManner.phone.aside == nil)
    }
}
