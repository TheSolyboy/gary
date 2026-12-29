import CoreGraphics
import Foundation
import GaryKit
import Testing

@testable import Gary

// The conversation in the car, with the app's own model, chat and voice mode, and no car: the
// microphone, the speaker and the iPhone's own voice are stand-ins. Those that need a Gary talk to
// the fake gary serve (ci/fake_daemon.py on 127.0.0.1:7517) and are left out when it is not there.

private let fake = "http://127.0.0.1:7517"

private func fakeIsUp() async -> Bool {
    var request = URLRequest(url: URL(string: fake + "/v1/health")!)
    request.timeoutInterval = 3
    return (try? await URLSession.shared.data(for: request)) != nil
}

private func tellFake(_ body: [String: Any]) async throws {
    var request = URLRequest(url: URL(string: fake + "/v1/_fake")!)
    request.httpMethod = "POST"
    request.setValue("Bearer ci-fake-token", forHTTPHeaderField: "Authorization")
    request.httpBody = try JSONSerialization.data(withJSONObject: body)
    _ = try await URLSession.shared.data(for: request)
}

@MainActor
private final class Lines: CarVoice {
    var said: [String] = []
    func say(_ line: String, own: Bool) { said.append(line) }
    func hush() {}
}

@MainActor
private final class Car {
    let app: AppModel
    let talk: CarTalk
    let lines = Lines()
    private(set) var mics: [FakeMic] = []
    private(set) var speakers: [FakeSpeaker] = []

    /// `refusals`: how many times the microphone cannot be had before it can.
    /// `drawn`: CarPlay shows his screen.
    init(mayHear: Bool = true, refusals: Int = 0, drawn: Bool = true) {
        let box = Box()
        box.refusals = refusals
        let voice = VoiceModeModel(
            mic: { try box.mic() }, speaker: { box.speaker($0) })
        app = AppModel(voice: voice)
        talk = CarTalk(app: app, local: lines, mayHear: { mayHear })
        box.car = self
        if drawn { talk.drew() }
    }

    @MainActor private final class Box {
        weak var car: Car?
        var refusals = 0
        func mic() throws -> any VoiceMicrophone {
            if refusals > 0 {
                refusals -= 1
                throw VoiceMicError(.noMic)
            }
            let mic = FakeMic()
            car?.mics.append(mic)
            return mic
        }
        func speaker(_ events: VoiceSpeakerEvents) -> any VoiceSpeaker {
            let speaker = FakeSpeaker(events)
            car?.speakers.append(speaker)
            return speaker
        }
    }

    func until(_ what: String, seconds: Double = 20, _ test: () -> Bool) async throws {
        let end = Date().addingTimeInterval(seconds)
        while !test() {
            try #require(Date() < end, "waited for: \(what), \(talk.screen), \(app.voice.state)")
            try await Task.sleep(for: .milliseconds(20))
        }
    }

    /// Say something: until he is heard, then Send on the car's screen.
    func speak(_ words: String) async throws {
        try await tellFake(["hear": words])
        try await until("listening") { talk.screen == .listening && app.voice.state.phase == .listening }
        let mic = try #require(mics.last)
        mic.level = -70
        try await Task.sleep(for: .milliseconds(500))
        var frame = 0
        try await until("hearing") {
            mic.level = frame % 8 < 6 ? -20 : -36
            frame += 1
            return app.voice.state.phase == .hearing
        }
        try await Task.sleep(for: .milliseconds(300))
        mic.level = -70
        talk.press(.done)
    }

    /// Play everything he is told, until he is listened to again.
    func playOut() async throws {
        try await until("listening after the answer") {
            if let speaker = speakers.last, speaker.active {
                if !speaker.queued.isEmpty { speaker.play() } else { speaker.done() }
            }
            return app.voice.state.phase == .listening
        }
    }

    var said: [String] { speakers.flatMap(\.said) }
    var microphonesClosed: Bool { mics.allSatisfy { $0.closed } }
}

@MainActor
@Suite("The conversation in the car", .serialized)
struct CarTalkTests {
    @Test func withoutTheMicrophoneHeIsToldAndNothingIsAsked() async {
        let car = Car(mayHear: false)
        car.talk.appear()
        await car.talk.settled()
        #expect(car.talk.screen == .noMicrophone)
        #expect(car.lines.said == [CarWords.noMicrophone])
        #expect(car.mics.isEmpty && !car.app.voice.on)
        car.talk.leave()
    }

    @Test func aGaryThatDoesNotAnswerIsSaidAloudAndTalkTriesAgain() async throws {
        let car = Car()
        // nothing listens there: it fails at once
        try? await car.app.connect(Connection(url: "http://127.0.0.1:1", token: "x"), save: false)
        car.talk.appear()
        await car.talk.settled()
        // not connected to any Gary, or one that is away, by what this simulator has kept
        #expect([.offline, .notSetUp].contains(car.talk.screen))
        let line = try #require(car.talk.screen.line)
        #expect(car.lines.said == [line])
        car.talk.press(.talk)
        await car.talk.settled()
        #expect(car.lines.said.count == 2)
        #expect(car.mics.isEmpty)
        car.talk.leave()
        #expect(car.talk.screen == .paused)
    }

    /// CarPlay refused the app's screen (it does after a crash) and says that Gary is in front.
    @Test(.enabled("the fake gary serve is running", { await fakeIsUp() }), .timeLimit(.minutes(2)))
    func behindAnEmptyScreenNothingListensOrSpeaks() async throws {
        try await tellFake(["voice": "on", "keep": true])
        let car = Car(drawn: false)
        try await car.app.connect(Connection(url: fake, token: "ci-fake-token"), save: false)
        car.talk.appear()
        await car.talk.settled()
        try await Task.sleep(for: .seconds(3))
        #expect(car.mics.isEmpty && !car.app.voice.on && car.lines.said.isEmpty)
        // away and back, and still nothing shows
        car.talk.disappear()
        car.talk.appear()
        try await Task.sleep(for: .seconds(1))
        #expect(car.mics.isEmpty && !car.app.voice.on)
        // it shows after all: he listens, as always
        car.talk.drew()
        try await car.until("listening") { car.talk.screen == .listening && !car.mics.isEmpty }
        // another app's turn, and back: that does not have to be drawn again
        car.talk.disappear()
        #expect(car.microphonesClosed)
        car.talk.appear()
        try await car.until("listening again") { car.talk.screen == .listening && !car.microphonesClosed }
        car.talk.leave()
        #expect(car.microphonesClosed)
        try await tellFake(["voice": "off", "keep": false])
    }

    @Test(.enabled("the fake gary serve is running", { await fakeIsUp() }), .timeLimit(.minutes(2)))
    func aNewScreenEndsTheConversationOfTheOldOne() async throws {
        try await tellFake(["voice": "on", "keep": true])
        let car = Car()
        let seat = CarSeat()
        seat.take(car.talk)
        try await car.app.connect(Connection(url: fake, token: "ci-fake-token"), save: false)
        car.talk.appear()
        try await car.until("listening") { car.talk.screen == .listening && !car.mics.isEmpty }
        let next = CarTalk(app: car.app, local: car.lines, mayHear: { true })
        seat.take(next)
        #expect(car.talk.chat == nil && car.talk.screen == .paused)
        #expect(car.microphonesClosed && !car.app.voice.on)
        next.drew()
        next.appear()
        try await car.until("listening again") { next.screen == .listening }
        seat.leave(car.talk)
        #expect(seat.talk === next && next.screen == .listening)
        seat.leave(next)
        #expect(seat.talk == nil && car.microphonesClosed)
        try await tellFake(["voice": "off", "keep": false])
    }

    @Test(.enabled("the fake gary serve is running", { await fakeIsUp() }), .timeLimit(.minutes(3)))
    func aDriveWithAnApprovalThatWaits() async throws {
        try await tellFake(["voice": "on", "keep": true, "orchestrators": "none"])
        let car = Car()
        do {
            try await drive(car)
        } catch {
            Issue.record(error)
        }
        car.talk.leave()
        try await tellFake([
            "voice": "off", "keep": false, "orchestrators": "reset", "hear": "What is in the backup folder?",
        ])
    }

    private func drive(_ car: Car) async throws {
        try await car.app.connect(Connection(url: fake, token: "ci-fake-token"), save: false)
        let talk = car.talk
        talk.appear()
        await talk.settled()
        // it listens at once
        try await car.speak("Read my notes")
        try await car.until("an answer") { car.said.contains { $0.contains("On it.") } }
        try await car.playOut()
        try await car.until("the whole answer") { car.said.joined(separator: " ").contains("Here is what I found.") }
        let first = try #require(talk.chat?.id)

        // the phone cannot open voice mode beside it
        let phone = ChatModel(app: car.app, route: .new(agent: nil))
        car.app.voice.open(in: phone, app: car.app)
        #expect(phone.voiceBlocked == VoiceModeModel.inCar)

        // an approval: told, not answered, and the conversation goes on in a chat beside it
        try await car.speak("Delete the old builds")
        try await car.until("the line about it") {
            if let speaker = car.speakers.last, !speaker.queued.isEmpty { speaker.play() }
            return car.said.contains { $0.contains(CarWords.aside) }
        }
        await talk.settled()
        try await car.playOut()
        let second = try #require(talk.chat)
        #expect(second.id != first)
        #expect(second.transcript.items.contains { $0.kind == "text" })
        #expect(second.transcript.pendingApprovals.isEmpty)
        try await car.speak("Read my notes again")
        try await car.until("an answer in the other chat") { second.transcript.running }
        #expect(car.app.voice.state.phase == .thinking || car.app.voice.state.phase == .speaking)
        try await car.playOut()

        // by hand, in noise: Talk, and nothing that sounds like speech until Done
        try await tellFake(["hear": "Read my notes by hand"])
        let asked = second.transcript.items.count { $0.isMessage }
        car.mics.last?.level = -30
        talk.press(.talk)
        #expect(talk.screen == .hearing && car.app.voice.state.holding)
        try await Task.sleep(for: .milliseconds(1300))
        #expect(talk.screen == .hearing, "it ended before Done")
        talk.press(.done)
        try await car.until("what he said by hand") { second.transcript.items.count { $0.isMessage } > asked }
        // and into Gary's answer: he stops, and the next recording runs
        try await car.until("an answer") { car.app.voice.state.phase == .speaking }
        talk.press(.talk)
        #expect(car.app.voice.state.holding && talk.screen == .hearing)
        // forgotten: it goes by itself
        talk.tick(at: ProcessInfo.processInfo.systemUptime + CarClocks.byHand + 1)
        #expect(!car.app.voice.state.holding)
        car.mics.last?.level = -70
        try await car.playOut()

        // Maps on the car's screen: the microphone goes; back: it listens again
        let microphones = car.mics.count
        talk.disappear()
        #expect(talk.screen == .paused)
        #expect(car.microphonesClosed)
        talk.appear()
        await talk.settled()
        try await car.until("listening again") { talk.screen == .listening }
        #expect(car.mics.count == microphones + 1 && talk.chat === second)

        // nobody talks: it pauses by itself, and Talk goes on
        let now = ProcessInfo.processInfo.systemUptime
        talk.tick(at: now)
        talk.tick(at: now + CarClocks.quiet + 1)
        #expect(talk.screen == .paused && car.microphonesClosed)
        talk.press(.talk)
        await talk.settled()
        try await car.until("listening after Talk") { talk.screen == .listening }

        // End: it stays quiet, also when the car shows it again
        talk.press(.end)
        #expect(talk.screen == .paused && car.microphonesClosed && !car.app.voice.on)
        talk.disappear()
        talk.appear()
        await talk.settled()
        #expect(talk.screen == .paused)
        #expect(car.lines.said.isEmpty)
    }

    @Test(.enabled("the fake gary serve is running", { await fakeIsUp() }), .timeLimit(.minutes(2)))
    func soundThatIsNotThereYetIsTriedAgainByItselfAndNotForever() async throws {
        try await tellFake(["voice": "on", "orchestrators": "none"])
        do {
            // CarPlay has just started: the sound comes a moment later, and nobody touches anything
            let soon = Car(refusals: 2)
            try await soon.app.connect(Connection(url: fake, token: "ci-fake-token"), save: false)
            soon.talk.appear()
            try await soon.until("listening by itself") { soon.talk.screen == .listening }
            #expect(soon.mics.count == 1)
            soon.talk.leave()
            // a call that lasts: it stops trying, and Talk is there
            let never = Car(refusals: 100)
            try await never.app.connect(Connection(url: fake, token: "ci-fake-token"), save: false)
            never.talk.appear()
            try await Task.sleep(for: .seconds(12))
            #expect(never.talk.screen == .paused && never.talk.screen.buttons == [.talk])
            #expect(never.mics.isEmpty && never.lines.said.isEmpty)
            never.talk.leave()
        } catch {
            Issue.record(error)
        }
        try await tellFake(["voice": "off", "orchestrators": "reset"])
    }

    @Test func aDroppedConnectionIsTriedAgainAndARefusalIsNot() async throws {
        let tries = Tries()
        let answer = try await CarVoiceHost.again(pause: .milliseconds(1)) {
            if await tries.next() < 3 { throw ApiError(.down, "away") }
            return 7
        }
        #expect(answer == 7)
        #expect(await tries.count == 3)
        await #expect(throws: ApiError.self) {
            try await CarVoiceHost.again(pause: .milliseconds(1)) { () async throws -> Int in
                _ = await tries.next()
                throw ApiError(.http, "no", status: 409)
            }
        }
        #expect(await tries.count == 4)
    }

    private actor Tries {
        var count = 0
        func next() -> Int {
            count += 1
            return count
        }
    }

    @Test func eachStateHasAPictureThatFitsTheTemplate() throws {
        for face in Set(CarScreen.allCases.flatMap(\.faces)) {
            let screen = face.screen
            let image = try #require(CarPictures(moving: true).image(for: face))
            #expect(image.size == CarPictures.size && image.size.width <= 150 && image.size.height <= 150)
            // CarPlay takes a loop of 0.3 to 5 seconds
            if screen.picture != nil {
                #expect(image.images?.count == CarPictures.count && image.duration == CarPictures.seconds)
            } else {
                #expect(image.images == nil)
            }
        }
        #expect(CarPictures(moving: false).image(for: CarFace(.speaking))?.images == nil)
    }

    /// The light of a state's picture, its tallest column (0 to 1), and by how many cells its left and
    /// right margins differ.
    private func look(_ screen: CarScreen, _ step: Int = 3) throws -> (colour: [Double], tall: Double, askew: Double) {
        let image = try #require(CarPictures(moving: true).image(for: CarFace(screen, step))?.images?.first?.cgImage)
        let w = image.width
        let h = image.height
        var data = [UInt8](repeating: 0, count: w * h * 4)
        let context = try #require(
            CGContext(
                data: &data, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
        context.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        var sum = [0.0, 0.0, 0.0]
        var lit = 0.0
        var rows = Set<Int>()
        var left = w
        var right = 0
        for y in 0..<h {
            for x in 0..<w where data[(y * w + x) * 4 + 3] > 60 {
                for c in 0..<3 { sum[c] += Double(data[(y * w + x) * 4 + c]) }
                lit += 1
                rows.insert(y)
                left = min(left, x)
                right = max(right, x)
            }
        }
        #expect(lit > 0)
        return (sum.map { $0 / max(1, lit) }, Double(rows.count) / Double(h), abs(Double(left - (w - 1 - right))) / (Double(w) / Double(CarPictures.across)))
    }

    @Test func aGlanceTellsWhoTalks() throws {
        let hearing = try look(.hearing)
        let listening = try look(.listening)
        let thinking = try look(.thinking)
        let speaking = try look(.speaking)
        // his voice is light, Gary's orange, a thought a dimmer orange and low
        #expect(hearing.colour[2] > 90 && speaking.colour[2] < 90 && thinking.colour[2] < 60)
        #expect(speaking.colour[0] > thinking.colour[0] + 20)
        #expect(try look(.hearing, 4).tall > 0.6 && look(.speaking, 4).tall > 0.6)
        #expect(listening.tall < hearing.tall && thinking.tall < speaking.tall / 2)
        #expect(try look(.speaking, 0).tall < look(.speaking, 2).tall)
        #expect(try look(.speaking, 2).tall < look(.speaking, 4).tall)
        for one in [hearing, listening, thinking, speaking] { #expect(one.askew <= 1, "\(one)") }
    }
}
